"""Time, ids, logging and the two places things are kept, shared by every part of the asset manager.

Records (images, content blocks, headers, footers, brands, messages, destinations, deliveries) are items in one table:
Repo hides whether that is DynamoDB (AWS) or a JSON file (this computer, tests). Files (the images themselves, QR codes,
proof PDFs, packages) are objects in S3, or a folder here (Blobs). Copied from the Twin Marketing Engine's common.py."""
import datetime as dt
import json
import os
import re
import secrets as _secrets
import threading
import time
from decimal import Decimal
from pathlib import Path

UTC = dt.timezone.utc


def now():
    return dt.datetime.now(UTC)


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def new_id(prefix):
    return f"{prefix}_{_secrets.token_hex(6)}"


def log(event, **fields):
    if not os.environ.get("TAM_QUIET"):
        print(json.dumps({"event": event, **fields}, default=str))


class Problem(Exception):
    """A request the API refuses, with the HTTP status and a message for the person who sent it."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Raw:
    """A response that isn't JSON: the scan link's redirect (mailtrack.scan) and its small HTML pages."""

    def __init__(self, status, headers=None, body=""):
        self.status, self.headers, self.body = status, dict(headers or {}), body


def plain(v):
    """DynamoDB hands numbers back as Decimal; JSON and arithmetic want int/float."""
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


def dyn(v):
    """The other way: floats become Decimal, which is all DynamoDB accepts."""
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: dyn(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [dyn(x) for x in v]
    return v


# --- records ----------------------------------------------------------------------------------------------------
class MemoryRepo:
    """The table in memory (tests, local server). With a path it's saved to a JSON file after every change."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.items = {}
        if self.path and self.path.exists():
            for it in json.loads(self.path.read_text()):
                self.items[(it["pk"], it["sk"])] = it

    def _save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(list(self.items.values()), indent=0))

    def get(self, pk, sk):
        with self.lock:
            it = self.items.get((pk, sk))
            return json.loads(json.dumps(it)) if it else None

    def put(self, item):
        with self.lock:
            self.items[(item["pk"], item["sk"])] = json.loads(json.dumps(item, default=str))
            self._save()

    def delete(self, pk, sk):
        with self.lock:
            self.items.pop((pk, sk), None)
            self._save()

    def query(self, pk, limit=None):
        with self.lock:
            out = sorted((json.loads(json.dumps(v)) for (p, _), v in self.items.items() if p == pk), key=lambda i: i["sk"])
            return out[:limit] if limit else out

    def query_after(self, pk, after):
        with self.lock:
            return [json.loads(json.dumps(v)) for v in sorted((v for (p, s), v in self.items.items() if p == pk and s > after), key=lambda i: i["sk"])]

    def due(self, due_pk, before, limit):
        with self.lock:
            out = [json.loads(json.dumps(v)) for v in self.items.values() if v.get("due_pk") == due_pk and v.get("due_at", "") <= before]
            return sorted(out, key=lambda i: i["due_at"])[:limit]

    def add(self, pk, sk, counts):
        with self.lock:
            it = self.items.setdefault((pk, sk), {"pk": pk, "sk": sk})
            for k, n in counts.items():
                it[k] = it.get(k, 0) + n
            self._save()
            return {k: it[k] for k in counts}

    def update(self, pk, sk, fields, remove=()):
        with self.lock:
            it = self.items.setdefault((pk, sk), {"pk": pk, "sk": sk})
            it.update(json.loads(json.dumps(fields, default=str)))
            for k in remove:
                it.pop(k, None)
            self._save()


class DynamoRepo:
    def __init__(self, table_name):
        import boto3
        self.table = boto3.resource("dynamodb").Table(table_name)

    def get(self, pk, sk):
        it = self.table.get_item(Key={"pk": pk, "sk": sk}).get("Item")
        return plain(it) if it else None

    def put(self, item):
        self.table.put_item(Item=dyn(item))

    def delete(self, pk, sk):
        self.table.delete_item(Key={"pk": pk, "sk": sk})

    def query(self, pk, limit=None):
        from boto3.dynamodb.conditions import Key
        out, kw = [], {"KeyConditionExpression": Key("pk").eq(pk)}
        while True:
            page = self.table.query(**kw)
            out += page.get("Items", [])
            if (limit and len(out) >= limit) or "LastEvaluatedKey" not in page:
                break
            kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return plain(out[:limit] if limit else out)

    def query_after(self, pk, after):
        from boto3.dynamodb.conditions import Key
        out, kw = [], {"KeyConditionExpression": Key("pk").eq(pk) & Key("sk").gt(after or " ")}
        while True:
            page = self.table.query(**kw)
            out += page.get("Items", [])
            if "LastEvaluatedKey" not in page:
                return plain(out)
            kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def due(self, due_pk, before, limit):
        from boto3.dynamodb.conditions import Key
        page = self.table.query(IndexName="due", KeyConditionExpression=Key("due_pk").eq(due_pk) & Key("due_at").lte(before), Limit=limit)
        return plain(page.get("Items", []))

    def add(self, pk, sk, counts):
        names = {f"#c{i}": k for i, k in enumerate(counts)}
        vals = {f":c{i}": dyn(v) for i, v in enumerate(counts.values())}
        got = self.table.update_item(Key={"pk": pk, "sk": sk}, UpdateExpression="ADD " + ", ".join(f"#c{i} :c{i}" for i in range(len(counts))),
                                     ExpressionAttributeNames=names, ExpressionAttributeValues=vals, ReturnValues="UPDATED_NEW")
        return plain(got.get("Attributes") or {})  # the counters after adding (atomic: a first scan or delivery is counted once)

    def update(self, pk, sk, fields, remove=()):
        if not fields and not remove:
            return
        names, vals, sets = {}, {}, []
        for i, (k, v) in enumerate(fields.items()):
            names[f"#s{i}"], vals[f":s{i}"] = k, dyn(v)
            sets.append(f"#s{i} = :s{i}")
        for i, k in enumerate(remove):
            names[f"#r{i}"] = k
        expr = ("SET " + ", ".join(sets) if sets else "") + (" REMOVE " + ", ".join(f"#r{i}" for i in range(len(remove))) if remove else "")
        kw = {"Key": {"pk": pk, "sk": sk}, "UpdateExpression": expr.strip(), "ExpressionAttributeNames": names}
        if vals:
            kw["ExpressionAttributeValues"] = vals
        self.table.update_item(**kw)


# --- files -------------------------------------------------------------------------------------------------------
class LocalBlobs:
    """S3 stand-in: a folder. Public URLs are served by the local server under /assets/."""

    def __init__(self, root, public_base):
        self.root = Path(root)
        self.public_base = public_base.rstrip("/")

    def put(self, key, data, content_type="application/octet-stream"):
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())

    def head(self, key):
        p = self.root / key
        return {"size": p.stat().st_size} if p.exists() else None

    def read_start(self, key, n=65536):
        with open(self.root / key, "rb") as f:
            return f.read(n)

    def read(self, key):
        return (self.root / key).read_bytes()

    def delete(self, key):
        (self.root / key).unlink(missing_ok=True)

    def upload_form(self, key, content_type, max_bytes):
        return {"url": f"/local-upload/{key}", "method": "PUT", "fields": {}, "headers": {"Content-Type": content_type}}

    def url(self, key):
        return f"{self.public_base}/{key}"


class S3Blobs:
    def __init__(self, bucket, public_base):
        import boto3
        from botocore.config import Config
        region = os.environ.get("AWS_REGION") or "us-east-2"
        # the bucket's own regional address, so a browser's upload isn't redirected (a redirect loses the upload)
        self.s3 = boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                               config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
        self.bucket = bucket
        self.public_base = public_base.rstrip("/")

    def put(self, key, data, content_type="application/json"):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def head(self, key):
        try:
            r = self.s3.head_object(Bucket=self.bucket, Key=key)
            return {"size": r["ContentLength"], "content_type": r.get("ContentType")}
        except self.s3.exceptions.ClientError:
            return None

    def read_start(self, key, n=65536):
        return self.s3.get_object(Bucket=self.bucket, Key=key, Range=f"bytes=0-{n - 1}")["Body"].read()

    def read(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key):
        self.s3.delete_object(Bucket=self.bucket, Key=key)

    def upload_form(self, key, content_type, max_bytes):
        """A presigned POST straight to S3: only this key, this type, at most max_bytes, for 10 minutes."""
        form = self.s3.generate_presigned_post(self.bucket, key, Fields={"Content-Type": content_type},
                                               Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, max_bytes]], ExpiresIn=600)
        return {"url": form["url"], "method": "POST", "fields": form["fields"], "headers": {}}

    def url(self, key):
        return f"{self.public_base}/{key}"

    def presign(self, key, seconds=3600):
        """A link to a private file, good for `seconds`."""
        return self.s3.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=seconds)


# --- destination keys ----------------------------------------------------------------------------------------------
class FileSecrets:
    """Each destination's API key and other secret settings, on this computer: a JSON file (.local/secrets.json,
    never committed), or memory only when there's no path (tests)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.saved = json.loads(self.path.read_text()) if self.path and self.path.exists() else {}

    def get(self, name):
        return dict(self.saved.get(name) or {})

    def put(self, name, value):
        if value:
            self.saved[name] = dict(value)
        else:
            self.saved.pop(name, None)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.saved, indent=1))


class AwsSecrets:
    """The same in AWS: one Secrets Manager secret holding {destination id: {api_key...}}. A copy is kept for TTL
    seconds; a save reads it fresh first, so two people saving different destinations don't undo each other."""
    TTL = 60

    def __init__(self, secret_id):
        self.secret_id, self.at, self.saved = secret_id, 0, {}

    def _read(self):
        import boto3
        raw = boto3.client("secretsmanager").get_secret_value(SecretId=self.secret_id).get("SecretString") or "{}"
        self.at, self.saved = time.time(), json.loads(raw or "{}")
        return self.saved

    def get(self, name):
        saved = self.saved if time.time() - self.at < self.TTL else self._read()
        return dict(saved.get(name) or {})

    def put(self, name, value):
        import boto3
        saved = self._read()
        if value:
            saved[name] = dict(value)
        else:
            saved.pop(name, None)
        boto3.client("secretsmanager").put_secret_value(SecretId=self.secret_id, SecretString=json.dumps(saved))


class Context:
    """Everything a request needs: the records (repo), the public files (assets: images and QR codes, served under
    <site>/assets/), the private files (files: proof PDFs, packages and dry runs), the destinations' keys (secrets),
    the clock, the site's own address (for links it hands out) and who's asking (user)."""

    def __init__(self, repo, assets, files, secrets=None, clock=now, site="", user="local"):
        self.repo, self.assets, self.files, self.clock = repo, assets, files, clock
        self.secrets = secrets or FileSecrets()
        self.site = site.rstrip("/")
        self.user = user
        self.http = None  # tests put a stand-in here: (method, url, headers, body) -> (status, parsed JSON)


def local_context(root, site="http://127.0.0.1:8795"):
    """Everything in a folder on this computer (root/data.json, root/assets/, root/files/, root/secrets.json)."""
    root = Path(root)
    return Context(MemoryRepo(root / "data.json"), LocalBlobs(root / "public", site), LocalBlobs(root / "files", site),
                   FileSecrets(root / "secrets.json"), site=site)


def aws_context():
    site = os.environ["PUBLIC_BASE_URL"]
    return Context(DynamoRepo(os.environ["TABLE"]), S3Blobs(os.environ["ASSET_BUCKET"], site), S3Blobs(os.environ["DATA_BUCKET"], site),
                   AwsSecrets(os.environ["DESTINATIONS_SECRET"]), site=site)
