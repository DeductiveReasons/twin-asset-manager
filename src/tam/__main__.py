"""Twin Asset Manager on this computer.

    python manage.py serve           the page, at http://127.0.0.1:8795 (everything kept in .local/)
    python manage.py serve --empty   the same, without the sample assets
    python manage.py reset           throws away everything in .local/ (asks first)"""
import argparse
import json
import shutil
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import api, demo
from .common import Raw, local_context, plain

ROOT = Path(__file__).resolve().parent.parent.parent
DIST = ROOT / "ui" / "dist"
LOCAL = ROOT / ".local"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".json": "application/json",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


class Handler(BaseHTTPRequestHandler):
    ctx = None

    def log_message(self, *a):
        pass

    def _send(self, status, body, content_type, extra=None):
        body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, root, rel, fallback=None):
        f = (root / rel).resolve()
        if not f.is_file() or root.resolve() not in f.parents:
            f = fallback
        if not f or not f.is_file():
            return self._send(404, b"Not found.", "text/plain")
        self._send(200, f.read_bytes(), TYPES.get(f.suffix.lower(), "application/octet-stream"))

    def _api(self, method):
        url = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(url.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        body = None
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if method == "PUT" and path.startswith("/local-upload/"):  # the browser putting an image where S3 would take it
            key = path[len("/local-upload/"):]
            if not key.startswith("assets/") or ".." in key:
                return self._send(400, b"No.", "text/plain")
            self.ctx.assets.put(key, raw)
            return self._send(200, b"{}", "application/json")
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                return self._send(400, b'{"error": "That isn\'t JSON."}', "application/json")
        if method != "GET" and self.headers.get("X-Requested-With") != "tam":  # only the page itself changes things, not another site open in the browser
            return self._send(403, b'{"error": "Not from the page."}', "application/json")
        try:
            status, out = api.handle(self.ctx, method, path, query, body)
        except Exception as err:  # a bug: say so on the page
            status, out = 500, {"error": f"{type(err).__name__}: {str(err)[:300]}"}
        if isinstance(out, Raw):
            headers = dict(out.headers)
            return self._send(out.status, out.body, headers.pop("Content-Type", "text/plain"), headers)
        self._send(status, json.dumps(out, default=plain).encode("utf-8"), "application/json")

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path.startswith("/api/") or path.startswith("/p/"):
            return self._api("GET")
        if path.startswith("/assets/") and not (DIST / path.lstrip("/")).is_file():  # an image, where CloudFront would serve it from
            return self._file(LOCAL / "public", path.lstrip("/"))
        if not (DIST / "index.html").is_file():
            return self._send(200, b"<p>The page isn't built yet: <code>cd ui && npm install && npm run build</code>, then reload.</p>", "text/html; charset=utf-8")
        self._file(DIST, path.lstrip("/") or "index.html", DIST / "index.html")

    def do_POST(self):
        self._api("POST")

    def do_PATCH(self):
        self._api("PATCH")

    def do_DELETE(self):
        self._api("DELETE")

    def do_PUT(self):
        self._api("PUT")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python manage.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("serve", "reset"))
    ap.add_argument("--empty", action="store_true", help="don't make the sample assets")
    ap.add_argument("--port", type=int, default=8795)
    args = ap.parse_args(argv)
    if args.command == "reset":
        if LOCAL.exists() and input(f"Delete everything in {LOCAL}? (yes) ").strip().lower() == "yes":
            shutil.rmtree(LOCAL)
            print("Gone.")
        return 0
    ctx = local_context(LOCAL, f"http://127.0.0.1:{args.port}")
    if not args.empty and demo.seed(ctx):
        print("Made the sample assets.")
    Handler.ctx = ctx
    print(f"Twin Asset Manager: http://127.0.0.1:{args.port}", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
