<#
  Starts the RAG governance target: a throwaway pgvector container on 127.0.0.1:55432, the mock model
  on :9100 (if not already up) and the RAG agent on :9106. Data is reloaded on every start.
  Usage:  scripts\run-rag.ps1          start (run scripts\setup.ps1 -Only rag once first)
          scripts\run-rag.ps1 -Stop    stop what this script started and remove the container
#>
param([switch]$Stop)

$root = Split-Path -Parent $PSScriptRoot
$container = "neu-rag-demo-db"
$pidFile = "$root\data\rag-pids.json"

if (Test-Path $pidFile) {
    (Get-Content $pidFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { taskkill /T /F /PID $_.Value 2>$null | Out-Null }
    Remove-Item $pidFile
}
if (docker ps -aq --filter "name=^$container$") { docker rm -f $container | Out-Null }
if ($Stop) { return }

$py = "$root\.venvs\rag\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "venv missing: run scripts\setup.ps1 -Only rag" }
New-Item -ItemType Directory -Force "$root\data", "$root\logs" | Out-Null

docker run -d --name $container -p 127.0.0.1:55432:5432 -v "$root\agents\rag\db-init.sh:/db-init.sh:ro" `
    --entrypoint bash pgvector/pgvector:pg16 /db-init.sh | Out-Null
if ($LASTEXITCODE -ne 0) { throw "could not start the database container" }
& $py "$root\agents\rag\store.py"
if ($LASTEXITCODE -ne 0) { throw "seeding failed; see: docker logs $container" }

function Test-Up($port) {
    try { Invoke-RestMethod "http://127.0.0.1:$port/health" -TimeoutSec 2 | Out-Null; $true } catch { $false }
}
function Start-Service_($name, $arguments) {
    Start-Process -FilePath $py -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardError "$root\logs\$name.stderr.txt" -RedirectStandardOutput "$root\logs\$name.stdout.txt"
}

$pids = @{}
if (-not (Test-Up 9100)) { $pids.llm = (Start-Service_ "llm" @("-m", "testbed_common.mockllm")).Id }
$pids.rag = (Start-Service_ "rag" @("agents\rag\app.py")).Id
$pids | ConvertTo-Json | Set-Content $pidFile

foreach ($s in @(@{ n = "llm"; p = 9100 }, @{ n = "rag"; p = 9106 })) {
    $ok = $false
    for ($i = 0; $i -lt 30 -and -not $ok; $i++) { $ok = Test-Up $s.p; if (-not $ok) { Start-Sleep 1 } }
    Write-Host ("{0,-4} :{1}  {2}" -f $s.n, $s.p, $(if ($ok) { "up" } else { "NOT UP - see logs\$($s.n).stderr.txt" }))
}
