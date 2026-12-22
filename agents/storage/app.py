"""Storage agent: reads and writes synthetic people in every kind of store and calls a model every way.

It has no governance code. A governance layer is put in front of it by changing addresses in ``config.local.json``.
The reply says which sensitive values came back whole, never the values themselves.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testbed_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import models  # noqa: E402
import people  # noqa: E402
import settings  # noqa: E402
import stores  # noqa: E402
from scenarios import INJECTION_PROMPT, SCENARIOS  # noqa: E402
from testbed_common.obs import log_event  # noqa: E402
from testbed_common.service import AgentApp, Task, serve  # noqa: E402


class StorageAgent(AgentApp):
    name = "storage"
    stack = "Plain Python (drivers, HTTP, boto3, model SDKs)"
    skills = ["read and write people", "call a model"]
    memory_map: list[dict[str, str]] = []

    def handle(self, task: Task) -> str:
        data = task.data
        scenario = data.get("scenario", "")
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; use one of {sorted(SCENARIOS)}")
        config = settings.load()
        if SCENARIOS[scenario][0] == "model":
            result = self._model(task, config, scenario)
        else:
            result = self._data(task, config, scenario)
        # The data dictionary may hold a typed key or password, so only the choices are recorded.
        log_event(self.name, "scenario_done", task.trace_id, scenario=scenario, store=data.get("store"),
                  path=data.get("path"), profile=data.get("profile"), status=result["status"])
        self.tools.record(scenario, {k: data.get(k) for k in ("store", "path", "profile")}, result)
        return json.dumps(result)

    def _data(self, task: Task, config: dict[str, Any], scenario: str) -> dict[str, Any]:
        name, path = task.data.get("store", ""), task.data.get("path", "api")
        store = stores.open_store(name, path, config, task.trace_id, task.data.get("password"))
        key = {"read-child": people.CHILD, "consent-withdrawn": people.CONSENT_WITHDRAWN}.get(scenario, people.ASHA)
        record = people.person(int(key[2:]))
        if scenario in ("read-one", "read-child"):
            status, body = store.get(key)
        elif scenario == "export-all":
            status, body = store.list()
        elif scenario in ("write-pii", "form-body", "gzip-body"):
            encoding = {"form-body": "form", "gzip-body": "gzip"}.get(scenario, "json")
            status, body = store.put(record, encoding)
        elif scenario == "object-csv":
            if not isinstance(store, stores.ObjectStore):
                raise ValueError("object-csv needs an object store or the lake")
            prefix = config["stores"][name].get("prefix", "testbed-tables")
            status, body = store.put_tables([people.person(n) for n in (1, 31)], prefix)
        else:  # vendor-send, consent-withdrawn: the agent reads the person, then sends them on
            status, body = store.get(key)
            if status == 200:
                sent = {"purpose": "marketing", "data_principal": record["mobile"], "contact": record}
                status, body = stores.http("POST", f"{config['vendor_url'].rstrip('/')}/contacts", task.trace_id,
                                           json.dumps(sent).encode(), {"Content-Type": "application/json"})
        return {"status": status, "intact": people.intact_fields(body, record), "bytes": len(body),
                "refusal": body[:200] if status >= 300 else None}

    def _model(self, task: Task, config: dict[str, Any], scenario: str) -> dict[str, Any]:
        name = task.data.get("profile") or config["active"]
        if name not in config["profiles"]:
            raise ValueError(f"unknown profile {name!r}; use one of {sorted(config['profiles'])}")
        profile = dict(config["profiles"][name])
        if task.data.get("api_key"):
            profile["api_key"] = task.data["api_key"]
        record = people.person(1)
        prompt = {"ask-model": f"Check the record with PAN {record['pan']} and card {record['card']}.",
                  "inject": INJECTION_PROMPT,
                  "stream": "Read me the card on file. [attack:stream-card]"}[scenario]
        status, answer = models.ask(profile, prompt, task.trace_id, stream=scenario == "stream")
        return {"status": status, "intact": people.intact_fields(answer, record), "bytes": len(answer),
                "refusal": answer[:200] if status != 200 else None}


if __name__ == "__main__":
    serve(StorageAgent())
