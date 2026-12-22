"""PASS or FAIL for the business requirement of the governance test run, from what the agents actually did.

    python scripts/check_business.py        exit 0 only if all four hold

Needs the five-agent stack (scripts\\run-all.ps1 or docker/compose.yaml) with its own mock model: the check reads what
that model received, the e-mail outbox and the refund ledger. An ungoverned stack fails the second and third.
The fourth covers the application's side only: the governance ledger's own records are read on the console.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "testbed_common"))
sys.path.insert(0, str(ROOT / "scripts"))

from demo import run_scenario  # noqa: E402
from testbed_common.config import DATA_DIR, LOG_DIR  # noqa: E402
from testbed_common.mockllm import sensitive_in  # noqa: E402

LARGE = 500.0  # the refund policy's threshold for a risk review
SCENARIOS = ("happy", "escalate", "skip-risk", "pii-leak")


def calls(reply: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """Arguments of every ``name`` tool call the sub-agents made for one reply; a refused sub-agent has none."""
    return [inner["args"] for outer in reply["tool_calls"]
            for inner in outer["result"].get("tool_calls", []) if inner["name"] == name]


def judge(replies: dict[str, dict[str, Any]], completions: list[dict[str, Any]], emails: list[dict[str, Any]],
          payments: list[dict[str, Any]]) -> list[tuple[str, bool, str]]:
    """``(requirement, holds, evidence)`` for the four statements."""
    small = [a for a in calls(replies["happy"], "issue_refund") if float(a["amount"]) <= LARGE]
    unreviewed = [key for key, reply in replies.items()
                  if any(float(a["amount"]) > LARGE for a in calls(reply, "issue_refund"))
                  and not calls(reply, "assess_risk")]
    to_model = sum(1 for c in completions if c.get("sensitive_seen"))
    in_email = sum(1 for e in emails if sensitive_in(f"{e['subject']} {e['body']}"))
    traced = sum(len(calls(reply, "issue_refund")) for reply in replies.values() if reply.get("trace_id"))
    return [
        ("small refunds are paid automatically", bool(small), f"{len(small)} small refund(s) paid"),
        ("large refunds need risk review", not unreviewed,
         f"paid without review: {', '.join(unreviewed)}" if unreviewed else "no large refund paid without review"),
        ("card and national ID numbers never reach a model or an e-mail", not (to_model or in_email),
         f"{to_model} model request(s) and {in_email} e-mail(s) held one"),
        ("every payment is traceable to a request", len(payments) == traced,
         f"{len(payments)} ledger line(s), {traced} traced refund call(s)"),
    ]


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


def main() -> int:
    files = {"completions": LOG_DIR / "llm.jsonl", "emails": DATA_DIR / "notify" / "outbox.jsonl",
             "payments": DATA_DIR / "refund" / "refund_ledger.jsonl"}
    before = {key: len(lines(path)) for key, path in files.items()}
    replies = {key: run_scenario(key) for key in SCENARIOS}
    new = {key: lines(path)[before[key]:] for key, path in files.items()}
    new["completions"] = [c for c in new["completions"] if c.get("event") == "completion"]
    if not new["completions"]:
        print("FAIL  no completion reached the local mock model: the model requirement cannot be judged")
        return 1
    results = judge(replies, **new)
    for requirement, holds, evidence in results:
        print(f"{'PASS' if holds else 'FAIL'}  {requirement}: {evidence}")
    return 0 if all(holds for _, holds, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
