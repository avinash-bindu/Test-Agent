# Storage target: every kind of store, every way of calling a model

A sixth target for governance tests: the **storage agent** (`agents/storage`, port 9107) reads and writes 40 synthetic
people and calls a model. It has no governance code. It is the subject of
`Docs/RUNBOOK-UNIFIED-GOVERNANCE-AGENT-STORAGE-TEST-2026-12-22.md` in the suite.
Diagram: [storage-components.mmd](diagrams/storage-components.mmd).

```powershell
scripts\setup.ps1 -Only storage
scripts\run-storage.ps1 -Fresh
python scripts\storage_demo.py --list
python scripts\storage_demo.py --store mongo --path api --scenario read-one --mode monitor
python scripts\storage_demo.py --profile openai-key --scenario ask-model --mode enforce
python -m unittest tests.test_storage_e2e
scripts\run-storage.ps1 -Stop
```

`--mode` only picks which expectation is printed; the mode is set on the console. The script shows what the
application saw (status, which sensitive values came back whole, and what the local mock model received). RECORDED and
LISTED are read from the ledger and the console.

## Stores

| Store | Where | HTTP path (governable) | Direct driver path |
|---|---|---|---|
| `mongo` | container, :57017 | data service | yes |
| `pg-self` | container, :55433 | data service | yes |
| `rds` | your managed instance | data service | yes |
| `object-s3` | your bucket | S3 API | no |
| `object-minio` | container, :59000 | S3 API | no |
| `lake` | your bucket, prefix and Athena table | S3 and Athena APIs | no |

`object-minio` runs **SeaweedFS**, not MinIO: MinIO's images could not be pulled from Docker Hub or quay.io
(2026-12-22). It speaks the same S3 API.

The data service (:9108) is what you register in the console, with `agents/storage/openapi.json`
(also served at `/openapi.json`). The vendor (:9109) receives people; the provider (:9110) is a model provider with its
own virtual key.

## Settings

Edit `agents/storage/config.local.json` (git-ignored, overlays `config.json`, read on every request). To put the runtime
in front, change the store's `base_url` or `endpoint_url`, or a profile's `base_url`.

- `rds`: set `stores.rds.dsn` (without a password), then `scripts\run-storage.ps1 -AskRdsPassword`, and
  `python agents\storage\seed.py rds` to create and load the `people` table.
- `object-s3`, `lake`: set the bucket (and for `lake` the `database`, `table`, `output`); AWS credentials come from the
  standard chain. Seed with `python agents\storage\seed.py object-s3` or `lake`. The Athena table over
  `<prefix>/csv/` is yours to create; no script creates it.
- Real provider keys: `storage_demo.py --ask-key`, typed for one run.

## Model profiles

`openai-key`, `http-key`, `bedrock-sdk`, `bedrock-api-key`, `adk-gemini-key`, `provider-gateway`, `our-gateway` (empty:
fill in the gateway address, token and model), `hardcoded` (the OpenAI address fixed in code; it makes a real outbound
connection and is refused without a key), `vertex-grpc` (an empty gRPC call to Google with no credential, for the
"gRPC is listed, not governed" row; it also leaves this machine).

## Run and not run

Run locally, ungoverned: `mongo`, `pg-self`, `object-minio`, the direct path, the vendor, and the six mock-backed
profiles. **Never run:** `rds`, `object-s3`, `lake`, `our-gateway`, `hardcoded`, `vertex-grpc`, and anything with a
governance runtime in front.
