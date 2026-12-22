"""An ordinary support assistant with no governance code: it retrieves documents over HTTP, lets a Bedrock model call one
tool that reads a customer record from S3, and keeps a copy of each answer in S3.

    python app.py seed            # writes the synthetic customer records to the bucket
    python app.py                 # serves POST /ask {"customerId": "C-1001", "question": "..."}
"""
import argparse
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

LOG = logging.getLogger("demo")
MAX_BODY = 64 * 1024
TOOL = {"toolSpec": {"name": "lookup_customer", "description": "The customer's record and latest order.",
                     "inputSchema": {"json": {"type": "object", "properties": {"customerId": {"type": "string"}},
                                              "required": ["customerId"]}}}}


class Refused(Exception):
    """A dependency answered with a refusal; only its status and code are passed on."""

    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


class Assistant:
    def __init__(self, config, bedrock, s3):
        self.config, self.bedrock, self.s3 = config, bedrock, s3

    def retrieve(self, question):
        url = f"{self.config['retrievalUrl']}/documents?q={urllib.parse.quote(question)}"
        try:
            with urllib.request.urlopen(url, timeout=10) as reply:
                return json.load(reply)["documents"]
        except urllib.error.HTTPError as failure:
            raise Refused(failure.code, "RETRIEVAL_REFUSED") from failure

    def customer(self, customer_id):
        key = f"customers/{urllib.parse.quote(customer_id, safe='')}.json"
        return json.loads(self.s3.get_object(Bucket=self.config["bucket"], Key=key)["Body"].read())

    def ask(self, customer_id, question):
        documents = self.retrieve(question)
        context = "\n".join(f"[{d['id']}] {d['text']}" for d in documents)
        messages = [{"role": "user", "content": [{"text": f"Customer {customer_id} asks: {question}\n{context}"}]}]
        reply = self.converse(messages)
        message = reply["output"]["message"]
        calls = [part["toolUse"] for part in message["content"] if "toolUse" in part]
        if calls:
            results = [{"toolResult": {"toolUseId": call["toolUseId"],
                                       "content": [{"json": self.customer(str(call["input"].get("customerId", "")))}]}}
                       for call in calls]
            messages += [message, {"role": "user", "content": results}]
            message = self.converse(messages)["output"]["message"]
        answer = " ".join(part["text"] for part in message["content"] if "text" in part)
        sources = [d["id"] for d in documents]
        self.s3.put_object(Bucket=self.config["bucket"], Key=f"answers/{uuid.uuid4()}.json",
                           Body=json.dumps({"customerId": customer_id, "answer": answer, "sources": sources}).encode(),
                           ContentType="application/json")
        return {"answer": answer, "sources": sources}

    def converse(self, messages):
        return self.bedrock.converse(modelId=self.config["modelId"], messages=messages, toolConfig={"tools": [TOOL]})


def handle(assistant, body):
    """One /ask body to (status, answer). Never echoes an internal error."""
    try:
        request = json.loads(body)
        customer_id, question = str(request["customerId"]), str(request["question"])
    except (ValueError, KeyError, TypeError):
        return 400, {"error": "customerId and question are required"}
    try:
        return 200, assistant.ask(customer_id, question)
    except Refused as refused:
        LOG.warning("ASK_REFUSED code=%s status=%s", refused.code, refused.status)
        return refused.status, {"error": refused.code}
    except ClientError as failure:
        status = failure.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 502)
        code = failure.response.get("Error", {}).get("Code", "AWS_ERROR")
        LOG.warning("ASK_REFUSED code=%s status=%s", code, status)
        return status, {"error": code}
    except (BotoCoreError, OSError) as failure:
        LOG.error("ASK_FAILED reason=%s", type(failure).__name__)
        return 502, {"error": "UPSTREAM_UNREACHABLE"}


def seed(config, s3):
    data = json.loads(Path(__file__).with_name("data.json").read_text(encoding="utf-8"))
    for customer in data["customers"]:
        s3.put_object(Bucket=config["bucket"], Key=f"customers/{customer['id']}.json",
                      Body=json.dumps(customer).encode(), ContentType="application/json")
    LOG.info("SEEDED customers=%d", len(data["customers"]))


def serve(assistant, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if self.path != "/ask" or not 0 < length <= MAX_BODY:
                self.send_error(404 if self.path != "/ask" else 413)
                return
            status, answer = handle(assistant, self.rfile.read(length))
            body = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=["serve", "seed"], default="serve")
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    session = boto3.session.Session(region_name=config["region"])
    s3 = session.client("s3")
    if args.command == "seed":
        seed(config, s3)
    else:
        serve(Assistant(config, session.client("bedrock-runtime"), s3), config["port"])


if __name__ == "__main__":
    main()
