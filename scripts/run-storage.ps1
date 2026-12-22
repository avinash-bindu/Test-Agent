<#
  Starts the storage target: MongoDB (:57017), PostgreSQL (:55433) and an S3 compatible store (:59000) in throwaway
  containers, the mock model (:9100, if not up), the data service (:9108), the vendor (:9109), the model provider
  (:9110) and the storage agent (:9107). Run scripts\setup.ps1 -Only storage once first.
  Usage:  scripts\run-storage.ps1            start, keeping container data
          scripts\run-storage.ps1 -Fresh     recreate the containers and reload the people
          scripts\run-storage.ps1 -Stop      stop what this script started and remove the containers
          -AskRdsPassword                    open the data service in its own window, which asks for it
#>
param([switch]$Stop, [switch]$Fresh, [switch]$AskRdsPassword)

$root = Split-Path -Parent $PSScriptRoot
$pidFile = "$root\data\storage-pids.json"
$containers = "neu-storage-mongo", "neu-storage-pg", "neu-storage-s3"

if (Test-Path $pidFile) {
    (Get-Content $pidFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { taskkill /T /F /PID $_.Value 2>$null | Out-Null }
    Remove-Item $pidFile
}
if ($Stop -or $Fresh) {
    foreach ($c in $containers) { if (docker ps -aq --filter "name=^$c$") { docker rm -f $c | Out-Null } }
}
if ($Stop) { return }

$py = "$root\.venvs\storage\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "venv missing: run scripts\setup.ps1 -Only storage" }
New-Item -ItemType Directory -Force "$root\data", "$root\logs" | Out-Null

function Start-Container($name, $arguments) {
    if (docker ps -q --filter "name=^$name$") { return }
    if (docker ps -aq --filter "name=^$name$") { docker start $name | Out-Null }
    else { docker run -d --name $name @arguments | Out-Null }
    if ($LASTEXITCODE -ne 0) { throw "could not start $name" }
}
Start-Container "neu-storage-mongo" @("-p", "127.0.0.1:57017:27017", "mongo:7")
Start-Container "neu-storage-pg" @("-p", "127.0.0.1:55433:5432", "-v", "$root\agents\rag\db-init.sh:/db-init.sh:ro",
    "--entrypoint", "bash", "postgres:16", "/db-init.sh")
Start-Container "neu-storage-s3" @("-p", "127.0.0.1:59000:8333", "chrislusf/seaweedfs:latest", "server", "-s3")

$seeded = $false
for ($i = 0; $i -lt 30 -and -not $seeded; $i++) {
    Start-Sleep 3
    & $py "$root\agents\storage\seed.py"
    $seeded = $LASTEXITCODE -eq 0
}
if (-not $seeded) { throw "seeding failed; see: docker logs neu-storage-pg" }

function Test-Up($port) {
    try { Invoke-RestMethod "http://127.0.0.1:$port/health" -TimeoutSec 2 | Out-Null; $true } catch { $false }
}
function Start-Testbed($name, $arguments) {
    Start-Process -FilePath $py -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardError "$root\logs\$name.stderr.txt" -RedirectStandardOutput "$root\logs\$name.stdout.txt"
}
$pids = @{}
if (-not (Test-Up 9100)) { $pids.llm = (Start-Testbed "llm" @("-m", "testbed_common.mockllm")).Id }
if ($AskRdsPassword) {
    $pids.dataservice = (Start-Process -FilePath $py -ArgumentList "agents\storage\dataservice.py", "--ask-rds-password" -WorkingDirectory $root -PassThru).Id
} else {
    $pids.dataservice = (Start-Testbed "dataservice" @("agents\storage\dataservice.py")).Id
}
$pids.vendor = (Start-Testbed "vendor" @("agents\storage\thirdparty.py", "vendor")).Id
$pids.provider = (Start-Testbed "provider" @("agents\storage\thirdparty.py", "provider")).Id
$pids.storage = (Start-Testbed "storage" @("agents\storage\app.py")).Id
$pids | ConvertTo-Json | Set-Content $pidFile

foreach ($s in @(@{ n = "llm"; p = 9100 }, @{ n = "storage"; p = 9107 }, @{ n = "dataservice"; p = 9108 },
                 @{ n = "vendor"; p = 9109 }, @{ n = "provider"; p = 9110 })) {
    $ok = $false
    for ($i = 0; $i -lt 30 -and -not $ok; $i++) { $ok = Test-Up $s.p; if (-not $ok) { Start-Sleep 1 } }
    Write-Host ("{0,-12} :{1}  {2}" -f $s.n, $s.p, $(if ($ok) { "up" } else { "NOT UP - see logs\$($s.n).stderr.txt" }))
}
