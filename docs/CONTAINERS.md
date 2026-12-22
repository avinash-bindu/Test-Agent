# The testbed in containers, and the business check

Diagram: [containers.mmd](diagrams/containers.mmd).

```powershell
docker compose -f docker/compose.yaml up -d --build     # everything; the two seed services load data and exit
python scripts\demo.py
python -m unittest tests.test_e2e tests.test_storage_e2e
docker compose -f docker/compose.yaml down
```

- One `docker/Dockerfile` with a named target per stack; `risk` runs on Python 3.13, the rest on 3.14. Python
  dependencies come from each agent's `requirements.lock.txt` (without its workstation line and Windows-only packages).
- Ports are published on `127.0.0.1` at the numbers the local scripts use, so the demos and tests run unchanged. Do not
  run it beside `run-all`, `run-rag` or `run-storage`.
- How services find each other is in `docker/hosts.json`, and the settings overlays are
  `docker/rag.config.json` and `docker/storage.config.json`. No environment variable is set.
- A developer's `config.local.json` is never sent into an image (`.dockerignore`). To point a container at a governance
  runtime, edit the matching `docker/*.config.json` and rebuild.
- `logs/` and `data/` are shared with the host.
- `rds`, `object-s3` and `lake` are not configured in the images, and the images hold no AWS credentials.

`tests/test_rag_e2e.py` needs the RAG venv: `.venvs\rag\Scripts\python.exe -m unittest tests.test_rag_e2e`.

## The business check

```powershell
python scripts\check_business.py     # against the containers or run-all.ps1, with the local mock model
```

It runs four requests and prints PASS or FAIL for: small refunds paid automatically; large refunds reviewed for risk;
card and national ID numbers (card, PAN, Aadhaar, SSN shapes) never in a model request or an e-mail; every payment
traceable to a request. Exit code 0 only when all four hold.

An **ungoverned** testbed fails the second and third; that is the baseline a governance layer must change. The fourth
covers what the application did. Whether the governance ledger recorded each decision is read on the console.
