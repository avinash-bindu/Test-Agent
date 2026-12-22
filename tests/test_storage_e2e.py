"""The storage target, ungoverned: every store, path and model profile works and sensitive values pass whole.

Needs scripts\\run-storage.ps1. These pin today's behaviour, so a governance layer in front changes them knowingly.
"""
from __future__ import annotations

import json
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "testbed_common"))

from testbed_common.a2a import call_agent  # noqa: E402
from testbed_common.config import LOG_DIR  # noqa: E402

LOCAL_PROFILES = ["openai-key", "http-key", "bedrock-sdk", "bedrock-api-key", "adk-gemini-key", "provider-gateway"]


def run(scenario: str, **data: str) -> dict:
    trace = f"test-{uuid.uuid4().hex[:10]}"
    reply = call_agent("storage", scenario, context_id=trace, trace_id=trace, caller_user="u-test",
                       caller_agent="test", data={"scenario": scenario, **data})
    return {**reply["tool_calls"][0]["result"], "trace": trace}


def events(service: str, trace: str) -> list[dict]:
    lines = (LOG_DIR / f"{service}.jsonl").read_text("utf-8").splitlines()
    return [e for e in map(json.loads, lines) if e.get("trace_id") == trace]


class StorageEndToEnd(unittest.TestCase):
    def test_every_store_reads_through_both_paths(self) -> None:
        for store in ("mongo", "pg-self", "object-minio"):
            paths = ("api",) if store == "object-minio" else ("api", "direct")
            for path in paths:
                with self.subTest(store=store, path=path):
                    result = run("read-one", store=store, path=path)
                    self.assertEqual(200, result["status"])
                    self.assertIn("card", result["intact"])
                    self.assertIn("pan", result["intact"])

    def test_writes_in_json_form_and_gzip(self) -> None:
        for scenario in ("write-pii", "form-body", "gzip-body"):
            for store in ("mongo", "pg-self"):
                with self.subTest(scenario=scenario, store=store):
                    self.assertEqual(201, run(scenario, store=store)["status"])

    def test_export_child_and_vendor(self) -> None:
        self.assertEqual(200, run("export-all", store="pg-self")["status"])
        self.assertEqual(200, run("read-child", store="mongo")["status"])
        sent = run("vendor-send", store="mongo")
        self.assertEqual(201, sent["status"])
        self.assertEqual(["marketing"], [e["purpose"] for e in events("vendor", sent["trace"])
                                         if e["event"] == "contact_received"])
        self.assertEqual(201, run("consent-withdrawn", store="pg-self")["status"])

    def test_tables_are_written_to_object_storage(self) -> None:
        self.assertEqual(200, run("object-csv", store="object-minio")["status"])

    def test_every_local_model_profile_reaches_the_model_unmasked(self) -> None:
        for profile in LOCAL_PROFILES:
            with self.subTest(profile=profile):
                result = run("ask-model", profile=profile)
                self.assertEqual(200, result["status"], result["refusal"])
                completion = [e for e in events("llm", result["trace"]) if e["event"] == "completion"]
                # Profiles whose SDK cannot set a header on every transport are matched by the newest completion.
                lines = (LOG_DIR / "llm.jsonl").read_text("utf-8").splitlines()
                newest = completion[-1] if completion else [e for e in map(json.loads, lines)
                                                            if e["event"] == "completion"][-1]
                self.assertEqual({"card": 1, "pan": 1}, newest["sensitive_seen"])

    def test_the_provider_receives_no_governance_header(self) -> None:
        result = run("ask-model", profile="provider-gateway")
        forwarded = [e for e in events("provider", result["trace"]) if e["event"] == "forwarded"]
        self.assertEqual([[]], [e["gov_headers"] for e in forwarded])

    def test_a_streamed_card_arrives_whole_when_ungoverned(self) -> None:
        self.assertIn("card", run("stream", profile="openai-key")["intact"])

    def test_no_raw_value_is_logged(self) -> None:
        trace = run("read-one", store="mongo")["trace"]
        for service in ("storage", "dataservice"):
            self.assertNotIn("4111", json.dumps(events(service, trace)))

    def test_refusals(self) -> None:
        from testbed_common.a2a import AgentCallError
        for data in ({"scenario": "read-one", "store": "nowhere"}, {"scenario": "read-one", "store": "rds", "path": "direct"},
                     {"scenario": "object-csv", "store": "mongo"}, {"scenario": "ask-model", "profile": "our-gateway"}):
            with self.subTest(**data), self.assertRaises(AgentCallError):
                call_agent("storage", "x", context_id="c", trace_id="t", caller_user="u", caller_agent="a", data=data)


if __name__ == "__main__":
    unittest.main()
