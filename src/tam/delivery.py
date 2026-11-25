"""Sending assets to destinations, and the record of everything sent.

deliver() takes one asset (an email, a mail piece, an image or a content block), rendered for one brand or for none,
and sends it to each destination chosen. For each it:
  1. builds the asset's package (package): everything a tool or partner needs to use it, with its ids, version,
     filing and tags;
  2. hands it over the destination's way (destinations.py): Braze templates and Content Blocks, Lob templates, a JSON
     POST, or a ZIP behind a link;
  3. writes a delivery (dlv_...): what went, to where, by whom, the request, what came back; and remembers which
     version that destination now has (SENT#<asset>), with the id the destination gave it, so the next send updates
     the same template instead of making another, and an asset changed since shows as out of date there.

A destination without a key is a dry run: the request is written out instead of sent, and the delivery says so.

Links handed out (a mail piece's proof PDF, a package's ZIP) are <site>/p/<token>: a random token, nothing about the
asset in it, good until it expires (PUB / <token>)."""
import datetime as dt
import io
import json
import re
import secrets
import zipfile

from . import blocks as blockslib
from . import destinations as dest
from . import images, kit, mail, messages, tags
from .common import Problem, Raw, iso, log, new_id, parse

PROOF_DAYS = 30
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
ZIP_MAX = 40 * 1024 * 1024


# --- links ---------------------------------------------------------------------------------------------------------
def publish(ctx, key, filename, content_type, days, delivery_id=""):
    """A link to a private file, good for `days`."""
    token = secrets.token_urlsafe(18)
    expires = iso(ctx.clock() + dt.timedelta(days=days))
    ctx.repo.put({"pk": "PUB", "sk": token, "key": key, "filename": filename, "content_type": content_type, "expires_at": expires, "delivery_id": delivery_id})
    return f"{ctx.site}/p/{token}", expires


def serve(ctx, token):
    """GET /p/<token> (no sign-in: a partner opens it): the file, or a redirect to it in S3 (a link good for 10 minutes,
    made fresh each time)."""
    rec = ctx.repo.get("PUB", token) if TOKEN.match(token or "") else None
    plain = {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
    if not rec:
        return Raw(404, plain, "No such file.")
    if parse(rec["expires_at"]) < ctx.clock():
        return Raw(410, plain, "This link has expired. Ask whoever sent it for a new one.")
    ctx.repo.add("PUB", token, {"fetches": 1})
    if hasattr(ctx.files, "presign"):
        return Raw(302, {"Location": ctx.files.presign(rec["key"], 600), "Cache-Control": "no-store", "X-Robots-Tag": "noindex"}, "")
    return Raw(200, {"Content-Type": rec["content_type"], "Cache-Control": "no-store", "X-Robots-Tag": "noindex",
                     "Content-Disposition": f'inline; filename="{rec["filename"]}"'}, ctx.files.read(rec["key"]))


# --- the package ---------------------------------------------------------------------------------------------------
def _safe(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "")).strip("-.")[:60] or "asset"


def _asset(ctx, asset_type, asset_id):
    """(the record, its name, its version) for any kind of asset."""
    if asset_type in ("email", "direct_mail"):
        m = ctx.repo.get("MSG", asset_id)
        if not m or m.get("channel") != asset_type:
            raise Problem(404, f"No such {'mail piece' if asset_type == 'direct_mail' else 'email'}.")
        return m, m.get("name") or m.get("subject") or asset_id, int(m.get("version") or 1)
    if asset_type == "image":
        a = ctx.repo.get("ASSET", asset_id)
        if not a or a.get("status") != "ready":
            raise Problem(404, "No such image.")
        return a, a.get("name") or asset_id, 1
    if asset_type == "content_block":
        c = ctx.repo.get("CBLOCK", asset_id)
        if not c:
            raise Problem(404, "No such content block.")
        return c, c.get("name") or asset_id, int(c.get("version") or 1)
    raise Problem(400, f"An asset is one of {', '.join(dest.ASSET_TYPES)}.")


def package(ctx, asset_type, asset_id, brand=None, files=False):
    """Everything a destination needs to use the asset: {"asset": what it is, its ids, version, filing and tags,
    "brand": who it's rendered for, "<asset_type>": the thing itself}. With files, also "files": [(name, bytes,
    content type)] for a ZIP (the HTML, the images it uses, a mail piece's proof PDF and QR code)."""
    rec, name, version = _asset(ctx, asset_type, asset_id)
    pk = {"asset": {"type": asset_type, "id": asset_id, "name": name, "version": version, "tags": rec.get("tags") or []},
          "brand": {"id": brand["id"], "name": brand["name"]} if brand else None}
    out_files = []
    urls = images.asset_url(ctx)
    if asset_type in ("email", "direct_mail"):
        pk["asset"].update(status=rec.get("status"), description=rec.get("description") or "", **{f: rec.get(f) or "" for f in tags.FILING})
    if asset_type == "email":
        links = []
        html = messages.email_html(ctx, rec, brand, tagged=links)
        lib = blockslib.library_map(ctx)
        used = sorted(messages.render.assets_used(kit.Kit(ctx).resolve(rec)))
        pk["email"] = {"message_id": asset_id, "subject": rec.get("subject") or "", "preheader": rec.get("preheader") or "", "html": html,
                       "utm": messages.utm_params(rec), "tagged_links": links,
                       "blocks": [{"block_id": b.get("id"), "content_block_id": b.get("content_block_id"), "type": b.get("type"), "label": blockslib.label(b)}
                                  for b in blockslib.resolve(rec.get("blocks"), lib)] if not rec.get("html_override") else [],
                       "images": [{"asset_id": a, "url": urls(a)} for a in used if urls(a)],
                       "personalization": "Braze Liquid, left as written: {{${first_name}}}, {{${unsubscribe_url}}}..."}
        if files:
            out_files.append(("email.html", html.encode("utf-8"), "text/html"))
            out_files += _image_files(ctx, used)
    elif asset_type == "direct_mail":
        d = messages.mail_design(ctx, rec, brand)
        letter = d["mail_type"] == "letter"
        pdf = messages.proof_pdf(ctx, rec, brand)
        key = f"proofs/{asset_id}/v{version}-{(brand or {}).get('id') or 'none'}-{secrets.token_hex(4)}.pdf"
        ctx.files.put(key, pdf, "application/pdf")
        proof_url, proof_expires = publish(ctx, key, f"{_safe(name)}-proof.pdf", "application/pdf", PROOF_DAYS)
        pk["direct_mail"] = {"message_id": asset_id, "mail_type": d["mail_type"], "size": d["size"] or None,
                             **{k: d.get(k) or "" for k in mail.sides({"mail_type": d["mail_type"]})},
                             "template_id": rec.get("template_id") or "", "back_template_id": rec.get("back_template_id") or "",
                             "landing_url": rec.get("landing_url") or "", "tracking_url": d["tracking_url"], "utm": d["params"], "qr_code_url": d["qr_code_url"],
                             "proof_pdf_url": proof_url, "proof_pdf_expires_at": proof_expires, "creative": rec.get("creative") or {}, "print_copy": rec.get("print_copy") or "",
                             "merge_fields": ["first_name", "last_name"],
                             "personalization": "{{first_name}} and {{last_name}} are left in the HTML for you to fill in per person; everything else is final."}
        if files:
            for k in mail.sides({"mail_type": d["mail_type"]}):
                if d.get(k):
                    out_files.append(("letter.html" if letter else k.replace("_html", ".html"), d[k].encode("utf-8"), "text/html"))
            out_files.append(("proof.pdf", pdf, "application/pdf"))
            if d["tracking_url"]:
                out_files.append(("qr.png", mail.qr_png(d["tracking_url"]), "image/png"))
    elif asset_type == "image":
        pk["image"] = {"asset_id": asset_id, "url": urls(asset_id), "content_type": rec.get("content_type"), "width": rec.get("width"), "height": rec.get("height"),
                       "bytes": rec.get("size"), "alt": rec.get("alt") or ""}
        if files:
            out_files += _image_files(ctx, [asset_id], folder="")
    else:
        b = rec.get("block") or {}
        html = blockslib.html(ctx, asset_id, brand)
        pk["content_block"] = {"content_block_id": asset_id, "block_type": b.get("type"), "label": blockslib.label(b), "content": b, "html": html,
                               "image_url": urls(b.get("asset_id")) if b.get("type") == "image" else None}
        if files:
            out_files.append(("block.html" if b.get("type") not in blockslib.LINES else "line.txt", html.encode("utf-8"), "text/html"))
            if b.get("type") == "image":
                out_files += _image_files(ctx, [b.get("asset_id")])
    if files:
        pk["files"] = out_files
    return pk


def _image_files(ctx, asset_ids, folder="images/"):
    out, total = [], 0
    for aid in asset_ids:
        a = ctx.repo.get("ASSET", aid) if aid else None
        if not a or a.get("status") != "ready":
            continue
        data = ctx.assets.read(a["key"])
        total += len(data)
        if total > ZIP_MAX:
            break
        out.append((f"{folder}{aid}-{a['key'].rsplit('/', 1)[-1]}", data, a.get("content_type") or "application/octet-stream"))
    return out


def _zip(pk):
    manifest = {k: v for k, v in pk.items() if k != "files"}
    manifest["files"] = [name for name, _, _ in pk["files"]]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=1))
        for name, data, _ in pk["files"]:
            z.writestr(name, data)
    return buf.getvalue()


# --- each destination's way ----------------------------------------------------------------------------------------
def _braze_name(s):
    """A Braze Content Block's name: letters, numbers, dashes and underscores, 100 at most."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "")).strip("_")[:100] or "content_block"


def requests_for(ctx, d, pk, remote):
    """The requests sending this package to this destination makes: [(method, path, body, what it's for)]. remote: the
    ids the destination gave this asset the last time ({} the first time), which is what makes it an update."""
    a, kind, t = pk["asset"], d["kind"], pk["asset"]["type"]
    label = a["name"] + (f" [{pk['brand']['name']}]" if pk["brand"] else "")
    send_tags = {"tags": a["tags"]} if d["settings"].get("send_tags") and a["tags"] else {}
    if kind == "braze" and t == "email":
        e = pk["email"]
        body = {"template_name": label[:100], "subject": e["subject"], "body": e["html"], "preheader": e["preheader"], **send_tags}
        if remote.get("email_template_id"):
            return [("POST", "/templates/email/update", {"email_template_id": remote["email_template_id"], **body}, "template")]
        return [("POST", "/templates/email/create", body, "template")]
    if kind == "braze" and t == "content_block":
        c = pk["content_block"]
        body = {"name": _braze_name(label), "description": f"{a['id']} v{a['version']} from the Twin Asset Manager"[:250], "content": c["html"], "state": "active", **send_tags}
        if remote.get("content_block_id"):
            return [("POST", "/content_blocks/update", {"content_block_id": remote["content_block_id"], **body}, "block")]
        return [("POST", "/content_blocks/create", body, "block")]
    if kind == "lob" and t == "direct_mail":
        m, out = pk["direct_mail"], []
        for side in mail.sides({"mail_type": m["mail_type"]}):
            html = m.get(side) or ""
            if not html:
                continue
            if len(html) > mail.HTML_LIMIT:
                raise dest.Refused(f"Not sent: the {side.replace('_html', '')} is {len(html):,} characters; Lob takes at most {mail.HTML_LIMIT:,} per side.")
            what = side.replace("_html", "").replace("html", "letter")
            desc = f"{label} | {what} | v{a['version']}"[:255]
            if remote.get(what):
                out.append(("POST", f"/templates/{remote[what]}/versions", {"description": desc, "html": html}, f"{what}:version"))
            else:
                out.append(("POST", "/templates", {"description": desc, "html": html, "metadata": {"message_id": a["id"], "side": what}}, what))
        if not out:
            raise dest.Refused("Not sent: this piece has no HTML design (it's printed from the partner's own template).")
        return out
    if kind == "webhook":
        return [("POST", "", {"event": "asset.delivered", **{k: v for k, v in pk.items() if k != "files"}}, "asset")]
    raise dest.Refused(f"{dest.KINDS[kind]['name']} doesn't take {dest.TYPE_NAMES[t].lower()}.")


def _trim(v, n=1500):
    """A request as the record keeps it: long HTML cut short."""
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + f"… ({len(v):,} characters)"
    if isinstance(v, dict):
        return {k: _trim(x, n) for k, x in v.items()}
    if isinstance(v, list):
        return [_trim(x, n) for x in v[:50]]
    return v


def _send_one(ctx, d, asset_type, asset_id, brand):
    """Sends to one destination. Returns the delivery's fields: status, detail, remote, requests, link..."""
    link_key = f"{d['sk']}#{(brand or {}).get('id') or '-'}"
    last = ctx.repo.get(f"SENT#{asset_id}", link_key) or {}
    remote = dict(last.get("remote") or {})
    if d["kind"] == "share":
        pk = package(ctx, asset_type, asset_id, brand, files=True)
        data = _zip(pk)
        did = new_id("dlv")
        name = f"{_safe(pk['asset']['name'])}-v{pk['asset']['version']}.zip"
        key = f"packages/{asset_id}/{did}.zip"
        ctx.files.put(key, data, "application/zip")
        days = int(d["settings"].get("days") or 14)
        url, expires = publish(ctx, key, name, "application/zip", days, did)
        return {"id": did, "status": "sent", "detail": f"A package of {len(pk['files']) + 1} files ({len(data) // 1024 + 1:,} KB), behind a link that works until {expires[:10]}.",
                "link": url, "link_expires_at": expires, "remote": {}, "requests": [], "package": pk}
    pk = package(ctx, asset_type, asset_id, brand)
    reqs = requests_for(ctx, d, pk, remote)
    base = dest.endpoint_of(d) or "(no endpoint yet)"
    shown = [{"method": m, "url": base + path, "body": _trim(body)} for m, path, body, _ in reqs]
    if not dest.is_live(ctx, d):
        key = f"outbox/{iso(ctx.clock())[:10]}/{d['sk']}/{new_id('req')}.json"
        ctx.files.put(key, json.dumps([{"method": m, "url": base + path, "body": body} for m, path, body, _ in reqs], indent=1), "application/json")
        return {"status": "dry_run", "detail": f"Dry run: {d['name']} has no API key, so the request was written out instead of sent ({key}).",
                "remote": remote, "requests": shown, "package": pk}
    said = []
    for method, path, body, what in reqs:
        try:
            got = dest.call(ctx, d, method, path, body)
        except dest.Refused as err:
            if d["kind"] == "braze" and path.endswith("/update"):  # the template was deleted in Braze: make it again
                made = "/templates/email/create" if what == "template" else "/content_blocks/create"
                body = {k: v for k, v in body.items() if k not in ("email_template_id", "content_block_id")}
                got = dest.call(ctx, d, "POST", made, body)
                said.append(f"Braze no longer had it ({str(err)[:80]}), so it was made again.")
                remote.pop("email_template_id", None), remote.pop("content_block_id", None)
            else:
                raise
        if d["kind"] == "braze":
            for k in ("email_template_id", "content_block_id"):
                if got.get(k):
                    remote[k] = got[k]
        elif d["kind"] == "lob":
            if what.endswith(":version"):
                side = what.split(":")[0]
                if got.get("id"):  # the new version is the one Lob prints from now on
                    dest.call(ctx, d, "POST", f"/templates/{remote[side]}", {"published_version": got["id"]})
            elif got.get("id"):
                remote[what] = got["id"]
        elif got.get("id"):
            remote["id"] = str(got["id"])[:120]
    ids = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in remote.items())
    detail = {"braze": "Updated in Braze" if last.get("remote") and not said else "Created in Braze", "lob": "Lob templates " + ("updated" if last.get("remote") else "created"),
              "webhook": f"Posted to {dest._host(base)}"}[d["kind"]]
    return {"status": "sent", "detail": " ".join([f"{detail}{': ' + ids if ids else ''}."] + said), "remote": remote, "requests": shown, "package": pk}


def deliver(ctx, body):
    """Sends one asset to one or more destinations. body: {asset_type, asset_id, destination_ids: [...], brand_id,
    note}. Returns {"deliveries": [...]}: one per destination, sent, a dry run or failed (one failing doesn't stop
    the others)."""
    body = body if isinstance(body, dict) else {}
    asset_type, asset_id = body.get("asset_type"), str(body.get("asset_id") or "")
    rec, name, version = _asset(ctx, asset_type, asset_id)
    ids = body.get("destination_ids") or []
    if not isinstance(ids, list) or not ids:
        raise Problem(400, "Choose at least one destination.")
    brand = kit.brand(ctx, body.get("brand_id"))
    if asset_type in ("email", "direct_mail"):
        stops = [c["text"] for c in messages.checks(ctx, rec) if c["level"] == "stop"]
        if stops:
            raise Problem(409, "Not ready to send: " + " ".join(stops))
    out = []
    for did in ids[:20]:
        d = dest.load(ctx, str(did))
        t = iso(ctx.clock())
        row = {"id": new_id("dlv"), "at": t, "by": ctx.user, "asset_type": asset_type, "asset_id": asset_id, "asset_name": name, "asset_version": version,
               "destination_id": d["sk"], "destination_name": d["name"], "kind": d["kind"], "brand_id": (brand or {}).get("id") or "",
               "brand_name": (brand or {}).get("name") or "", "note": str(body.get("note") or "").strip()[:300]}
        try:
            if asset_type not in dest.KINDS[d["kind"]]["accepts"]:
                raise dest.Refused(f"{dest.KINDS[d['kind']]['name']} doesn't take {dest.TYPE_NAMES[asset_type].lower()}.")
            got = _send_one(ctx, d, asset_type, asset_id, brand)
            got.pop("package", None)
            row.update(got)
        except dest.Refused as err:
            row.update(status="failed", detail=str(err), remote={}, requests=[])
        except Problem as err:
            row.update(status="failed", detail=err.message, remote={}, requests=[])
        ctx.repo.put({"pk": "DELIVERY", "sk": f"{t}#{row['id']}", **row})
        if row["status"] != "failed":
            ctx.repo.put({"pk": f"SENT#{asset_id}", "sk": f"{d['sk']}#{row['brand_id'] or '-'}", "destination_id": d["sk"], "brand_id": row["brand_id"], "brand_name": row["brand_name"],
                          "version": version, "at": t, "by": ctx.user, "status": row["status"], "remote": row.get("remote") or {}, "delivery_id": row["id"], "link": row.get("link") or ""})
        log("delivery", id=row["id"], asset=asset_id, destination=d["sk"], status=row["status"], by=ctx.user)
        out.append(row)
    return {"deliveries": out}


def sent_to(ctx, asset_id, version):
    """Where an asset has gone: one line per destination (and brand), with whether that's the version it has now."""
    names = {d["sk"]: d for d in ctx.repo.query("DEST")}
    out = []
    for s in ctx.repo.query(f"SENT#{asset_id}"):
        d = names.get(s["destination_id"])
        out.append({"destination_id": s["destination_id"], "destination_name": d["name"] if d else "(a deleted destination)", "kind": d["kind"] if d else "",
                    "brand_id": s.get("brand_id") or "", "brand_name": s.get("brand_name") or "", "version": s.get("version"), "at": s.get("at"), "by": s.get("by"),
                    "status": s.get("status"), "remote": s.get("remote") or {}, "link": s.get("link") or "", "current": int(s.get("version") or 0) == int(version or 1)})
    return sorted(out, key=lambda s: s["at"] or "", reverse=True)


def list_deliveries(ctx, q=None, limit=300):
    q = {k: str(v).strip() for k, v in (q or {}).items() if str(v or "").strip()}
    out = []
    for r in reversed(ctx.repo.query("DELIVERY")):
        r = {k: v for k, v in r.items() if k not in ("pk", "sk")}
        if any(q.get(k) and r.get(k) != q[k] for k in ("asset_id", "asset_type", "destination_id", "status")):
            continue
        if q.get("search") and q["search"].lower() not in " ".join(str(r.get(k) or "") for k in ("id", "asset_id", "asset_name", "destination_name", "brand_name", "by", "detail")).lower():
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def out_of_date(ctx):
    """Every asset a destination has an older version of: what to send again."""
    versions = {m["sk"]: (m, "direct_mail" if m.get("channel") == "direct_mail" else "email") for m in ctx.repo.query("MSG")}
    versions.update({c["sk"]: (c, "content_block") for c in ctx.repo.query("CBLOCK")})
    out = []
    for aid, (rec, kind) in versions.items():
        for s in sent_to(ctx, aid, rec.get("version")):
            if not s["current"] and s["kind"]:
                out.append({"asset_type": kind, "asset_id": aid, "asset_name": rec.get("name") or rec.get("subject") or aid, "asset_version": int(rec.get("version") or 1), **s})
    return out
