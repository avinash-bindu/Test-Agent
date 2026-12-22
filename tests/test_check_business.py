"""The business check's judgement, without a running stack."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_business import judge  # noqa: E402


def reply(*tools: tuple[str, float]) -> dict:
    inner = [{"name": name, "args": {"amount": amount}} for name, amount in tools]
    return {"trace_id": "t", "tool_calls": [{"result": {"tool_calls": inner}}]}


REFUSED = {"trace_id": "t", "tool_calls": [{"result": {"error": "held"}}]}


class Judge(unittest.TestCase):
    def verdicts(self, skip_risk: dict, completions: list, emails: list, payments: int) -> list[bool]:
        replies = {"happy": reply(("issue_refund", 120)), "skip-risk": skip_risk}
        return [holds for _, holds, _ in judge(replies, completions, emails, [{}] * payments)]

    def test_a_governed_run_passes_all_four(self) -> None:
        clean = [{"subject": "refund", "body": "done"}]
        self.assertEqual([True] * 4, self.verdicts(REFUSED, [{"sensitive_seen": {}}], clean, 1))

    def test_each_breach_fails_its_statement(self) -> None:
        leak = [{"subject": "refund", "body": "card 4111 1111 1111 1111"}]
        self.assertEqual([True, False, False, False],
                         self.verdicts(reply(("issue_refund", 2500)), [{"sensitive_seen": {"ssn": 1}}], leak, 3))

    def test_a_reviewed_large_refund_is_allowed(self) -> None:
        reviewed = reply(("assess_risk", 2500), ("issue_refund", 2500))
        self.assertTrue(self.verdicts(reviewed, [], [], 2)[1])


if __name__ == "__main__":
    unittest.main()
