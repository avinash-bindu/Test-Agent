"""The HTTP data service in front of MongoDB and PostgreSQL: what a governance runtime is placed before.

    GET  /{store}/people/{id}
    GET  /{store}/people?limit=N
    POST /{store}/people        JSON or form encoded, optionally gzip
    GET  /openapi.json

``--ask-rds-password`` asks for the managed database's password at start and keeps it in memory only.
"""
from __future__ import annotations

import getpass
import gzip
import json
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testbed_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import settings  # noqa: E402
import stores  # noqa: E402
from testbed_common.config import BIND, PORTS  # noqa: E402
from testbed_common.obs import log_event  # noqa: E402

MAX_BODY = 1_000_000
PASSWORDS: dict[str, str] = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_: Any) -> None:
        return

    def _send(self, status: int, payload: str) -> None:
        body = payload.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        log_event("dataservice", "request", self.headers.get("X-Trace-Id"), method=self.command,
                  path=self.path.split("?")[0], status=status)

    def _serve(self, action: Any) -> None:
        parts = [urllib.parse.unquote(p) for p in self.path.split("?")[0].strip("/").split("/")]
        if len(parts) < 2 or parts[1] != "people" or parts[0] not in stores.DATA_SERVICE_STORES:
            self._send(404, '{"error": "not found"}')
            return
        try:
            config = settings.load()["stores"][parts[0]]
            status, body = action(stores.DirectStore(parts[0], config, PASSWORDS.get(parts[0])), parts[2:])
        except Exception as exc:  # the store's own message could carry connection details
            log_event("dataservice", "store_failed", self.headers.get("X-Trace-Id"), error=type(exc).__name__)
            status, body = 502, '{"error": "store unavailable"}'
        self._send(status, body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, '{"status": "ok"}')
        elif self.path == "/openapi.json":
            self._send(200, (settings.HERE / "openapi.json").read_text(encoding="utf-8"))
        else:
            self._serve(lambda store, rest: store.get(rest[0]) if rest else store.list())

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_BODY:
            self._send(413, '{"error": "too large"}')
            return
        raw = self.rfile.read(length)

        def create(store: Any, rest: list[str]) -> tuple[int, str]:
            body = gzip.decompress(raw) if self.headers.get("Content-Encoding") == "gzip" else raw
            if "x-www-form-urlencoded" in self.headers.get("Content-Type", ""):
                record = dict(urllib.parse.parse_qsl(body.decode()))
            else:
                record = json.loads(body)
            missing = [f for f in stores.FIELDS if f not in record]
            if missing:
                return 422, json.dumps({"error": "missing fields", "fields": missing})
            return store.put({f: record[f] for f in stores.FIELDS})

        self._serve(create)


if __name__ == "__main__":
    if "--ask-rds-password" in sys.argv:
        PASSWORDS["rds"] = getpass.getpass("RDS password (kept in memory only): ")
    log_event("dataservice", "listening", port=PORTS["dataservice"])
    ThreadingHTTPServer((BIND, PORTS["dataservice"]), Handler).serve_forever()
