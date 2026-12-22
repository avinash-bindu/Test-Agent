"""Run one storage or model scenario and print what the application saw, beside what the runbook expects.

    python scripts/storage_demo.py --list
    python scripts/storage_demo.py --store mongo --path api --scenario read-one --mode monitor
    python scripts/storage_demo.py --profile openai-key --scenario ask-model --mode enforce

``--mode`` only selects the expectation shown: the mode itself is set on the console. The script can tell what reached
the application and, with the local mock model, what reached the model. Whether a call was RECORDED or LISTED is read
from the ledger and the console. Needs scripts\\run-storage.ps1.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "testbed_common"))
sys.path.insert(0, str(ROOT / "agents" / "storage"))

import settings  # noqa: E402
import stores  # noqa: E402
from scenarios import DIRECT_EXPECTS, SCENARIOS  # noqa: E402
from testbed_common.a2a import call_agent  # noqa: E402
from testbed_common.config import LOG_DIR  # noqa: E402


def model_saw(trace_id: str) -> str:
    """What the local mock model recorded for this trace."""
    log = LOG_DIR / "llm.jsonl"
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()] if log.exists() else []
    seen = [e["sensitive_seen"] for e in events if e.get("event") == "completion" and "sensitive_seen" in e][-1:]
    if not seen:
        return "no completion logged by the local mock"
    return f"the mock model's last completion held: {seen[0] or 'no card or ID numbers'}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--store", choices=stores.STORES)
    parser.add_argument("--path", choices=("api", "direct"), default="api")
    parser.add_argument("--profile")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS))
    parser.add_argument("--mode", choices=("monitor", "enforce"), default="monitor")
    parser.add_argument("--ask-key", action="store_true", help="type a provider key for this run; it is not saved")
    args = parser.parse_args()
    config = settings.load()
    if args.list:
        print("stores:   " + ", ".join(stores.STORES))
        print("paths:    api, direct (direct: " + ", ".join(stores.DATA_SERVICE_STORES) + ")")
        print("profiles: " + ", ".join(config["profiles"]))
        print("scenarios: " + ", ".join(SCENARIOS))
        return 0
    if not args.scenario:
        parser.error("--scenario is required")
    kind, monitor, enforce = SCENARIOS[args.scenario]
    if kind == "data" and not args.store:
        parser.error("this scenario needs --store")
    data = {"scenario": args.scenario, "store": args.store, "path": args.path, "profile": args.profile}
    if args.ask_key:
        data["api_key"] = getpass.getpass("API key (not saved): ")
    if args.path == "direct" and args.store == "rds":
        data["password"] = getpass.getpass("RDS password (not saved): ")
    trace = f"storage-{args.scenario}-{uuid.uuid4().hex[:8]}"
    reply = call_agent("storage", args.scenario, context_id=trace, trace_id=trace, caller_user="u-tester",
                       caller_agent="storage-demo", data=data)
    result = reply["tool_calls"][0]["result"]
    expected = DIRECT_EXPECTS if args.path == "direct" and kind == "data" else (monitor if args.mode == "monitor" else enforce)
    print(f"trace     {trace}")
    print(f"status    {result['status']}")
    print(f"whole     {', '.join(result['intact']) or 'no sensitive value came back whole'}")
    if result["refusal"]:
        print(f"refusal   {result['refusal']}")
    if kind == "model":
        print(f"model     {model_saw(trace)}")
    print(f"expected  ({args.mode}) {expected}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
