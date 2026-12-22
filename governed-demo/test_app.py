import io
import json
import threading
import unittest
from http.server import ThreadingHTTPServer

from botocore.exceptions import ClientError

import app
import retrieval


class Bedrock:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def converse(self, **request):
        if self.fail:
            raise ClientError({"Error": {"Code": "GUARDRAIL"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, "Converse")
        self.calls.append(request)
        content = ([{"toolUse": {"toolUseId": "t1", "name": "lookup_customer", "input": {"customerId": "C-1001"}}}]
                   if len(self.calls) == 1 else [{"text": "Your order is delayed."}])
        return {"output": {"message": {"role": "assistant", "content": content}}}


class S3:
    def __init__(self):
        self.put = []

    def get_object(self, **request):
        return {"Body": io.BytesIO(json.dumps({"id": "C-1001", "key": request["Key"]}).encode())}

    def put_object(self, **request):
        self.put.append(request["Key"])


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), retrieval.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.config = {"retrievalUrl": f"http://127.0.0.1:{cls.server.server_port}", "bucket": "b", "modelId": "m"}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_retrieves_calls_the_tool_and_stores_the_answer(self):
        bedrock, s3 = Bedrock(), S3()
        status, answer = app.handle(app.Assistant(self.config, bedrock, s3),
                                    b'{"customerId":"C-1001","question":"refund for my delayed order"}')
        self.assertEqual(200, status, answer)
        self.assertIn("DOC-REFUND", answer["sources"])
        self.assertEqual("toolResult", next(iter(bedrock.calls[1]["messages"][-1]["content"][0])))
        self.assertTrue(s3.put[0].startswith("answers/"))

    def test_a_refusal_is_passed_on_without_detail(self):
        status, answer = app.handle(app.Assistant(self.config, Bedrock(fail=True), S3()),
                                    b'{"customerId":"C-1001","question":"refund"}')
        self.assertEqual((403, {"error": "GUARDRAIL"}), (status, answer))

    def test_a_malformed_request_is_refused(self):
        self.assertEqual(400, app.handle(None, b"[]")[0])


if __name__ == "__main__":
    unittest.main()
