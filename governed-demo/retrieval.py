"""Document retrieval over plain HTTP: GET /documents?q=words returns the best matching synthetic documents."""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DOCUMENTS = json.loads(Path(__file__).with_name("data.json").read_text(encoding="utf-8"))["documents"]


def search(question, limit=3):
    words = set(question.lower().split())
    scored = [(len(words & set(d["text"].lower().split())), d) for d in DOCUMENTS]
    return [d for score, d in sorted(scored, key=lambda s: -s[0]) if score][:limit]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/documents":
            self.send_error(404)
            return
        body = json.dumps({"documents": search(parse_qs(url.query).get("q", [""])[0])}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8088), Handler).serve_forever()
