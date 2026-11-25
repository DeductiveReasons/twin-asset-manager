"""The Lambda handler, with the local stores standing in for DynamoDB and S3."""
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["TAM_QUIET"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tam import aws  # noqa: E402
from tam.common import local_context  # noqa: E402


def event(method, path, body=None, user="eric@example.com", query=None):
    e = {"rawPath": path, "requestContext": {"http": {"method": method}}, "queryStringParameters": query}
    if user:
        e["requestContext"]["authorizer"] = {"jwt": {"claims": {"email": user}}}
    if body is not None:
        e["body"] = json.dumps(body)
    return e


class Handler(unittest.TestCase):
    def setUp(self):
        aws._ctx, aws._seeded = local_context(tempfile.mkdtemp(), "https://assets.test"), False

    def call(self, *a, **kw):
        r = aws.api_handler(event(*a, **kw))
        return r["statusCode"], (json.loads(r["body"]) if r["headers"]["Content-Type"].startswith("application/json") else r)

    def test_signed_in_calls_work_and_say_who_made_each_change(self):
        status, me = self.call("GET", "/api/me")
        self.assertEqual((status, me["user"], len(me["brands"])), (200, "eric@example.com", 2))  # the sample assets were made on the first call
        status, m = self.call("POST", "/api/messages", {"channel": "email", "name": "Hello", "subject": "Hello"}, user="Joy@Example.com")
        self.assertEqual((status, m["created_by"]), (200, "joy@example.com"))
        self.assertEqual(self.call("GET", "/api/messages", query={"search": "hello"})[1]["messages"][0]["id"], m["id"])
        self.assertEqual(self.call("POST", "/api/messages", {"channel": "fax"})[0], 400)

    def test_only_a_partners_link_works_without_signing_in(self):
        self.assertEqual(self.call("GET", "/api/messages", user=None)[0], 401)
        self.assertEqual(self.call("POST", "/api/deliveries", {}, user=None)[0], 401)
        _, msgs = self.call("GET", "/api/messages", query={"channel": "direct_mail"})
        _, dests = self.call("GET", "/api/destinations")
        share = next(d for d in dests["destinations"] if d["kind"] == "share")
        _, out = self.call("POST", "/api/deliveries", {"asset_type": "direct_mail", "asset_id": msgs["messages"][0]["id"], "destination_ids": [share["id"]]})
        token = out["deliveries"][0]["link"].rsplit("/", 1)[1]
        status, r = self.call("GET", f"/p/{token}", user=None)
        self.assertEqual((status, r["headers"]["Content-Type"], r["isBase64Encoded"]), (200, "application/zip", True))
        self.assertEqual(base64.b64decode(r["body"])[:2], b"PK")
        self.assertEqual(self.call("GET", "/p/" + "x" * 24, user=None)[0], 404)


if __name__ == "__main__":
    unittest.main()
