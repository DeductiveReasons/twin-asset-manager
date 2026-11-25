"""The asset manager on AWS: one Lambda function behind API Gateway (infra/), the page on S3 and CloudFront.

Every /api call is signed in with Cognito, checked by API Gateway before the function runs; who's asking comes from the
token. /p/<token> (a package or a proof PDF handed to a partner) needs no sign-in: the token is the key. Records are in
DynamoDB, images in the asset bucket (public through CloudFront at /assets/), packages, proofs and dry runs in the
private data bucket, and the destinations' API keys in one Secrets Manager secret."""
import base64
import json
import urllib.parse

from . import api, demo
from .common import Raw, aws_context, plain

_ctx = None
_seeded = False


def context():
    global _ctx
    if _ctx is None:
        _ctx = aws_context()
    return _ctx


def _response(status, out):
    if isinstance(out, Raw):
        headers = {"Content-Type": "text/plain; charset=utf-8", **out.headers}
        if isinstance(out.body, bytes):
            return {"statusCode": out.status, "headers": headers, "body": base64.b64encode(out.body).decode(), "isBase64Encoded": True}
        return {"statusCode": out.status, "headers": headers, "body": out.body}
    return {"statusCode": status, "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"}, "body": json.dumps(out, default=plain)}


def api_handler(event, context_=None):
    global _seeded
    http = (event.get("requestContext") or {}).get("http") or {}
    method, path = http.get("method") or "GET", urllib.parse.unquote(event.get("rawPath") or "/")
    claims = (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}
    user = (claims.get("email") or claims.get("cognito:username") or "").lower()
    if not user and not api.is_public(method, path):  # API Gateway lets only the public routes through unsigned; this is the second lock
        return _response(401, {"error": "Sign in first."})
    body = None
    if event.get("body"):
        raw = base64.b64decode(event["body"]) if event.get("isBase64Encoded") else event["body"]
        try:
            body = json.loads(raw)
        except ValueError:
            return _response(400, {"error": "That isn't JSON."})
    ctx = context()
    ctx.user = user or "a partner's link"
    try:
        if not _seeded and user:
            demo.seed(ctx)  # the sample assets, the first time anyone opens it
            _seeded = True
        status, out = api.handle(ctx, method, path, event.get("queryStringParameters") or {}, body)
    except Exception as err:  # a bug: say so on the page
        print(json.dumps({"event": "api_failed", "path": path, "error": repr(err)[:500]}))
        status, out = 500, {"error": f"{type(err).__name__}: {str(err)[:300]}"}
    return _response(status, out)
