"""The two outside parties, one process each: ``vendor`` (a marketing vendor that receives people) and ``provider``
(a LiteLLM or Portkey style model provider with its own virtual key, in front of the model).

    python thirdparty.py vendor|provider
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testbed_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import stores  # noqa: E402
from testbed_common.config import BIND, LLM_BASE_URL, PORTS  # noqa: E402
from testbed_common.obs import log_event  # noqa: E402

VIRTUAL_KEY = "testbed-virtual-key"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    role = ""

    def log_message(self, *_: Any) -> None:
        return

    def _send(self, status: int, payload: str) -> None:
        body = payload.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self._send(200, '{"status": "ok"}') if self.path == "/health" else self._send(404, "{}")

    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        trace = self.headers.get("X-Trace-Id")
        if self.role == "vendor":
            purpose = json.loads(raw or b"{}").get("purpose")
            log_event("vendor", "contact_received", trace, purpose=purpose, bytes=len(raw))
            self._send(201, '{"accepted": true}')
            return
        # A governance layer's own headers must have been stripped before the provider.
        leaked = sorted(h for h in self.headers if h.lower().startswith("x-gov-"))
        if self.headers.get("Authorization") != f"Bearer {VIRTUAL_KEY}":
            log_event("provider", "refused", trace, reason="BAD_VIRTUAL_KEY", gov_headers=leaked)
            self._send(401, '{"error": "bad virtual key"}')
            return
        log_event("provider", "forwarded", trace, gov_headers=leaked)
        status, body = stores.http("POST", f"{LLM_BASE_URL}/chat/completions", trace or "", raw,
                                   {"Content-Type": "application/json"})
        self._send(status, body)


if __name__ == "__main__":
    Handler.role = sys.argv[1]
    if Handler.role not in ("vendor", "provider"):
        raise SystemExit("use: thirdparty.py vendor|provider")
    log_event(Handler.role, "listening", port=PORTS[Handler.role])
    ThreadingHTTPServer((BIND, PORTS[Handler.role]), Handler).serve_forever()
