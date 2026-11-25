"""Destinations: the downstream tools and partners assets are sent to.

A destination (dst_...) has a kind, a name, its settings, and (for the kinds that call out) an API key. The key is
kept apart from the record (ctx.secrets: Secrets Manager in AWS), is typed in on the page and never shown again:
the page only ever sees whether there is one and its last 4 characters. Without a key a destination is a dry run:
sending to it writes the exact request it would have made to the private files (outbox/...) and to the delivery's
record, and nothing leaves.

Kinds (KINDS), and what each takes:
- braze     Braze. An email becomes an email template (POST /templates/email/create, then .../update for the same
            template when it's sent again); a content block becomes a Braze Content Block (/content_blocks/create,
            .../update). Images stay where they are: the HTML points at their public addresses. Its tagging goes
            along as Braze tags (delivery.tagging): its own tags and, with tag_filing, its filing (customer stage,
            objective, lifecycle journey, program, journey). Braze has no API to make a tag, and refuses a request
            naming one it doesn't have: then the asset is sent without tags and the delivery says which to add.
- lob       Lob. A mail piece's sides become Lob HTML templates (POST /v1/templates; sent again, a new version of
            the same template, published), with {{first_name}} and {{last_name}} left as Lob merge variables.
- meta      Meta Ads. An ad's images (or one image) go into an ad account's image library (POST
            /act_<ad account>/adimages), each coming back with the image hash an ad creative is built from in Ads
            Manager. The key is a system user's access token with ads_management.
- webhook   Any tool or partner with an API that takes JSON (a print vendor, an agency, an automation such as Zapier
            or Workato, your own service): one POST per asset with the whole package (delivery.package).
- share     A package link: the asset as a ZIP (HTML, images, the proof PDF, a manifest) behind a link that works
            for a set number of days, for a partner without an API.

Where a key goes. An endpoint must be https; Braze's only a Braze REST address and Lob's only api.lob.com, so a kept
key can't be sent somewhere new; a webhook's host can change only with the key typed in again, and the host must be a
public one (not this network)."""
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .common import Problem, iso, log, new_id

ASSET_TYPES = ("email", "direct_mail", "ad", "image", "content_block")
TYPE_NAMES = {"email": "Emails", "direct_mail": "Direct mail", "ad": "Ads", "image": "Images", "content_block": "Content blocks"}
META_ENDPOINT = "https://graph.facebook.com"
AD_ACCOUNT = re.compile(r"^(act_)?[0-9]{5,20}$")
API_VERSION = re.compile(r"^v[0-9]{1,2}\.[0-9]$")
BRAZE_ENDPOINT = re.compile(r"^https://rest\.[a-z0-9-]+\.braze\.(com|eu)$")
LOB_ENDPOINT = "https://api.lob.com/v1"
KINDS = {
    "braze": {"name": "Braze", "accepts": ("email", "content_block"), "key": True,
              "about": "Emails become Braze email templates and content blocks become Braze Content Blocks, updated in place when sent again.",
              "fields": [("rest_endpoint", "endpoint", "REST endpoint", "https://rest.iad-01.braze.com"),
                         ("send_tags", "bool", "Send the asset's tags as Braze tags", True),
                         ("tag_filing", "bool", "Send its filing as Braze tags too: customer stage, objective, lifecycle journey, program, journey and campaign id", True),
                         ("link_blocks", "bool", "Build each email in Braze out of Content Blocks: its blocks go to Braze first and the template points at them, so a block changed once changes every email that uses it", True),
                         ("auto_sync", "bool", "Pipeline: when an approved email or a content block that Braze has changes here, send it again by itself", True),
                         ("auto_approved", "bool", "Pipeline: send an email to Braze as soon as it's approved", False)]},
    "lob": {"name": "Lob", "accepts": ("direct_mail",), "key": True,
            "about": "A mail piece's front and back (or a letter) become Lob HTML templates, a new published version each time it's sent again.",
            "fields": []},
    "meta": {"name": "Meta Ads", "accepts": ("ad", "image"), "key": True,
             "about": "An ad's images go into a Meta ad account's image library, ready to build the ad from in Ads Manager. Its words and tagged landing page are on the delivery to copy.",
             "fields": [("ad_account_id", "text", "Ad account id (the number in Ads Manager, with or without act_)", ""),
                        ("api_version", "text", "Graph API version (empty: v21.0; use a current one)", "")]},
    "webhook": {"name": "API endpoint", "accepts": ASSET_TYPES, "key": True,
                "about": "Any tool or partner that takes JSON: a print vendor, an agency, an automation (Zapier, Workato) or your own service. One POST per asset.",
                "fields": [("endpoint", "endpoint", "Endpoint", "https://partner.example.com/assets"),
                           ("auth_header", "text", "Header the key goes in (empty: Authorization: Bearer <key>)", "")]},
    "share": {"name": "Package link", "accepts": ASSET_TYPES, "key": False,
              "about": "For a partner without an API: the asset as a ZIP (HTML, images, the proof PDF, a manifest) behind a link that works for a set number of days.",
              "fields": [("days", "number", "Days the link works", 14)]},
}
HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,60}$")


class Refused(RuntimeError):
    """The destination refused what was sent (or it couldn't be sent as it is)."""


def masked(key):
    key = str(key or "")
    return {"set": bool(key), "last4": key[-4:] if len(key) >= 12 else ""}


def _host(url):
    try:
        return (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def _endpoint(kind, v):
    v = str(v or "").strip().rstrip("/")
    if not v:
        return ""
    parts = urlsplit(v)
    if parts.scheme != "https" or not parts.hostname or "." not in parts.hostname or any(c.isspace() for c in v) or parts.username or parts.password:
        raise Problem(400, "The endpoint is a full https:// address.")
    if kind == "braze" and not BRAZE_ENDPOINT.match(v):
        raise Problem(400, "The Braze REST endpoint looks like https://rest.iad-01.braze.com (Settings > APIs and Identifiers in Braze).")
    return v[:300]


def public_host(host):
    """Whether the host's addresses are all public ones: a key is never sent to this network, this machine or a
    cloud's own metadata address."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


def _settings(kind, given, current=None):
    out = dict(current or {})
    known = {k: (t, default) for k, t, _, default in KINDS[kind]["fields"]}
    unknown = [k for k in given if k not in known]
    if unknown:
        raise Problem(400, f"Not a {KINDS[kind]['name']} setting: {', '.join(sorted(unknown))[:200]}.")
    for k, v in given.items():
        t, _ = known[k]
        if t == "bool":
            out[k] = bool(v)
        elif t == "number":
            try:
                out[k] = max(1, min(365, int(v)))
            except (TypeError, ValueError):
                raise Problem(400, f"{k} is a number.") from None
        elif t == "endpoint":
            out[k] = _endpoint(kind, v)
        else:
            out[k] = str(v or "").strip()[:200]
            if k == "auth_header" and out[k] and not HEADER_NAME.match(out[k]):
                raise Problem(400, "The header's name is letters, numbers and dashes (like X-Api-Key).")
            if k == "ad_account_id" and out[k]:
                if not AD_ACCOUNT.match(out[k]):
                    raise Problem(400, "The ad account id is the number in Ads Manager's address (act=1234567890).")
                out[k] = out[k] if out[k].startswith("act_") else f"act_{out[k]}"
            if k == "api_version" and out[k] and not API_VERSION.match(out[k]):
                raise Problem(400, "The Graph API version looks like v21.0.")
    for k, (_, default) in known.items():
        out.setdefault(k, default if not isinstance(default, str) or not default.startswith("https://") else "")
    return out


def setting(d, key):
    """A destination's setting, or its kind's default when it was made before the setting existed."""
    s = d.get("settings") or {}
    if key in s:
        return s[key]
    return next((default for k, _, _, default in KINDS[d["kind"]]["fields"] if k == key), None)


def endpoint_of(d):
    if d["kind"] == "meta":  # an address only once it knows which ad account
        s = d.get("settings") or {}
        return f"{META_ENDPOINT}/{s.get('api_version') or 'v21.0'}/{s['ad_account_id']}" if s.get("ad_account_id") else ""
    return LOB_ENDPOINT if d["kind"] == "lob" else d["settings"].get("rest_endpoint" if d["kind"] == "braze" else "endpoint") or ""


def is_live(ctx, d):
    """Whether sending to it really calls out: a share link always does its work; the others need a key and an endpoint."""
    if d["kind"] == "share":
        return True
    return bool(ctx.secrets.get(d["sk"] if "sk" in d else d["id"]).get("api_key") and endpoint_of(d))


def out(ctx, d):
    spec = KINDS[d["kind"]]
    o = {k: v for k, v in d.items() if k not in ("pk", "sk")}
    o.update(kind_name=spec["name"], about=spec["about"], accepts=list(spec["accepts"]), needs_key=spec["key"], live=is_live(ctx, d),
             api_key=masked(ctx.secrets.get(d["sk"]).get("api_key")) if spec["key"] else None, endpoint=endpoint_of(d),
             fields=[{"key": k, "kind": t, "label": label, "placeholder": default if isinstance(default, str) else ""} for k, t, label, default in spec["fields"]])
    return o


def kinds():
    return [{"kind": k, "name": v["name"], "about": v["about"], "accepts": list(v["accepts"]), "needs_key": v["key"],
             "fields": [{"key": f, "kind": t, "label": label, "placeholder": default if isinstance(default, str) else "", "default": default} for f, t, label, default in v["fields"]]}
            for k, v in KINDS.items()]


def load(ctx, did):
    d = ctx.repo.get("DEST", did)
    if not d:
        raise Problem(404, "No such destination.")
    return d


def list_destinations(ctx):
    return sorted((out(ctx, d) for d in ctx.repo.query("DEST")), key=lambda d: d["name"].lower())


def _key(v):
    v = str(v).strip()
    if len(v) < 8 or len(v) > 400 or any(c.isspace() for c in v):
        raise Problem(400, "That doesn't look like an API key (8 to 400 characters, no spaces).")
    return v


def create(ctx, body):
    body = body if isinstance(body, dict) else {}
    kind = body.get("kind")
    if kind not in KINDS:
        raise Problem(400, f"A destination is one of {', '.join(KINDS)}.")
    name = str(body.get("name") or "").strip()[:80] or KINDS[kind]["name"]
    did = new_id("dst")
    t = iso(ctx.clock())
    ctx.repo.put({"pk": "DEST", "sk": did, "id": did, "kind": kind, "name": name, "notes": str(body.get("notes") or "").strip()[:500],
                  "settings": _settings(kind, body.get("settings") or {}), "created_at": t, "created_by": ctx.user, "updated_at": t})
    if KINDS[kind]["key"] and body.get("api_key"):
        ctx.secrets.put(did, {"api_key": _key(body["api_key"])})
    log("destination_added", id=did, kind=kind, by=ctx.user)
    return out(ctx, ctx.repo.get("DEST", did))


def update(ctx, did, body):
    d = load(ctx, did)
    body = body if isinstance(body, dict) else {}
    fields = {"updated_at": iso(ctx.clock())}
    if "name" in body:
        fields["name"] = str(body.get("name") or "").strip()[:80] or d["name"]
    if "notes" in body:
        fields["notes"] = str(body.get("notes") or "").strip()[:500]
    before = _host(endpoint_of(d))
    if "settings" in body:
        fields["settings"] = _settings(d["kind"], body.get("settings") or {}, d.get("settings"))
    after = _host(endpoint_of({**d, **fields}))
    secret = ctx.secrets.get(did)
    if body.get("api_key"):
        secret = {**secret, "api_key": _key(body["api_key"])}
    elif body.get("clear_api_key"):
        secret = {k: v for k, v in secret.items() if k != "api_key"}
    elif secret.get("api_key") and after != before:
        raise Problem(400, "The endpoint's address changed: type the API key in again, so the saved key only goes where it was meant to.")
    if secret != ctx.secrets.get(did):
        ctx.secrets.put(did, secret)
    ctx.repo.update("DEST", did, fields)
    log("destination_saved", id=did, changed=sorted(k for k in body if k != "api_key") + (["api_key"] if body.get("api_key") or body.get("clear_api_key") else []), by=ctx.user)
    return out(ctx, ctx.repo.get("DEST", did))


def delete(ctx, did):
    load(ctx, did)
    ctx.secrets.put(did, None)
    ctx.repo.delete("DEST", did)
    return {"deleted": did}


# --- calling out ---------------------------------------------------------------------------------------------------
HTTP_MEANING = {400: "it refused the request", 401: "the API key is invalid", 403: "the API key isn't allowed to do this", 404: "the address or the id wasn't found",
                422: "it refused what was sent", 429: "it's limiting how fast requests can come"}


def call(ctx, d, method, path, body=None):
    """One request to the destination, with its key. Returns the parsed JSON. Raises Refused with what went wrong
    (never the key). ctx.http, when set, stands in for the network (tests)."""
    key = ctx.secrets.get(d["sk"]).get("api_key") or ""
    base = endpoint_of(d)
    url = base + path
    headers = {"Content-Type": "application/json", "User-Agent": "twin-asset-manager/1.0"}
    if d["kind"] == "lob":
        import base64
        headers["Authorization"] = "Basic " + base64.b64encode(f"{key}:".encode()).decode()
    elif d["kind"] == "webhook" and d["settings"].get("auth_header"):
        headers[d["settings"]["auth_header"]] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    if ctx.http:
        status, parsed = ctx.http(method, url, headers, body)
    else:
        if not public_host(_host(url)):
            raise Refused("Not sent: the endpoint's host isn't a public address.")
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise Refused(f"Couldn't reach {_host(url)}: {str(getattr(e, 'reason', e))[:200]}") from None
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            parsed = {"text": raw.decode(errors="replace")[:300]}
    if status >= 300:
        said = parsed.get("message") or parsed.get("error") or parsed.get("errors") or parsed.get("text") or "" if isinstance(parsed, dict) else parsed
        if isinstance(said, dict):
            said = said.get("message") or json.dumps(said)
        raise Refused(f"{KINDS[d['kind']]['name']} answered {status}: {HTTP_MEANING.get(status, 'it failed')}. {str(said)[:300]}".strip())
    return parsed if isinstance(parsed, dict) else {"result": parsed}


def test(ctx, did):
    """Checks the destination answers with its key, without sending an asset."""
    d = load(ctx, did)
    if d["kind"] == "share":
        return {"ok": True, "message": "Nothing to connect to: a package link is made here."}
    if not is_live(ctx, d):
        return {"ok": False, "message": "No API key yet: sending to it is a dry run."}
    try:
        if d["kind"] == "braze":
            got = call(ctx, d, "GET", "/templates/email/list?limit=1")
            return {"ok": True, "message": f"Braze answered: {got.get('count', 0)} email template(s) seen."}
        if d["kind"] == "lob":
            call(ctx, d, "GET", "/templates?limit=1")
            return {"ok": True, "message": "Lob answered."}
        if d["kind"] == "meta":
            got = call(ctx, d, "GET", "?fields=name,account_status")
            return {"ok": True, "message": f"Meta answered: ad account {got.get('name') or d['settings'].get('ad_account_id')}."}
        call(ctx, d, "POST", "", {"event": "ping", "sent_at": iso(ctx.clock()), "from": "Twin Asset Manager"})
        return {"ok": True, "message": "The endpoint took a ping (event: ping)."}
    except Refused as err:
        return {"ok": False, "message": str(err)}
