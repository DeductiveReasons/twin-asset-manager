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

Tagging goes with every asset (tagging): its own tags and its filing. A content block has no filing of its own: it
takes the filing of every email that uses it, so it's found under each of their campaign ids, journeys and stages.

Braze, built out of Content Blocks (the destination's link_blocks). An email's blocks go to Braze first, each as a
Content Block (a table row, named once and for good: its name and the end of its id), and the email's template is its
header and footer around {{content_blocks.${NAME}}} for each block, not the blocks' HTML. So a block changed here is
changed once in Braze and every email there that uses it follows. A block is shared, but each email's links carry
that email's own tags: the template begins {% assign tam_utm = "utm_source=...&utm_campaign=<its campaign id>&..." %}
and {% assign tam_utm_content = "<its message id>" %}, and every link in a block ends
?{{tam_utm}}&utm_content={{tam_utm_content}}.<the block's id>, which Braze fills in as each email is sent: a click
says which email and which block. (An email's own ending on a
shared link, ?lid=..., doesn't carry over: the block's link is the library's.)

The pipeline (pipeline, sync). With auto_sync, an approved email or a content block that a destination already has is
sent there again when it changes; with auto_approved, an email goes the moment it's approved. Each is a delivery in
the record like any other, by whoever made the change. sync_all sends a destination everything it has an older
version of.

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
from urllib.parse import quote

from . import images, kit, mail, messages, render, tags, tracking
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
    if asset_type in messages.CHANNELS:
        m = ctx.repo.get("MSG", asset_id)
        if not m or m.get("channel") != asset_type:
            raise Problem(404, f"No such {'mail piece' if asset_type == 'direct_mail' else asset_type}.")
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


def filing_of(rec):
    """A message's filing, the fields it has: {stage, objective, lifecycle, program, journey}."""
    return {f: rec[f] for f in tags.FILING if rec.get(f)}


def block_users(ctx, cb):
    """The emails a content block is in, once each: their records, the oldest first."""
    found = [m for m in (ctx.repo.get("MSG", mid) for mid in dict.fromkeys(u["message_id"] for u in blockslib.usage(ctx).get(cb, []))) if m]
    return sorted(found, key=lambda m: (m.get("created_at") or "", m["sk"]))  # the oldest first, so the order stays the same from one send to the next


def tagging(rec, filed=None, with_filing=True):
    """The names an asset is tagged with at a destination, in order, no doubles (whatever the letter case): its own
    tags, then its filing. filed: the filing values, when they aren't the record's own (a content block's: those of
    the emails it's in)."""
    out, seen = [], set()
    filed = list(filed) if filed is not None else list(filing_of(rec).values())
    for t in list(rec.get("tags") or []) + (filed if with_filing else []):
        t = str(t).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def email_blocks(ctx, m, which="all"):
    """The content blocks an email is built from, once each, as library records: its subject line and preheader, then
    its blocks in order (dividers and spacers aside). which "named": only the ones a person made or named; "body":
    only the blocks of its body (what a template in Braze is built out of)."""
    lib = blockslib.library_map(ctx)
    by_content = blockslib._by_content(lib)
    ids = [] if which == "body" else [by_content.get(blockslib.exact_key(blockslib.line_block(t, text))) for t, text in blockslib.lines_of(m)]
    ids += [b.get("content_block_id") for b in m.get("blocks") or [] if not m.get("html_override")]
    out = []
    for cb in dict.fromkeys(i for i in ids if i in lib):
        r = lib[cb]
        if (r.get("block") or {}).get("type") in ("divider", "spacer") or (which == "named" and r.get("auto")):
            continue
        out.append(r)
    return out


UTM_VAR = "tam_utm"  # the Liquid variable an email's template sets and its Content Blocks' links end with
UTM_CONTENT_VAR = "tam_utm_content"  # and the email's utm_content, which each block's link adds its own id to


def _utm_var(url, block_id=""):
    """A link with the email's tags to come, and this block's id in its utm_content:
    https://x/y -> https://x/y?{{tam_utm}}&utm_content={{tam_utm_content}}.cb_... Only when the email sets the tags
    (link tracking off: the link is as it was). A link that isn't tagged, such as mailto: or one with Liquid in it,
    is left as it is."""
    url = str(url or "")
    if not tracking.taggable(url):
        return url
    base, sep, frag = url.partition("#")
    content = f"&utm_content={{{{{UTM_CONTENT_VAR}}}}}" + (f".{block_id}" if block_id else "")
    return f"{base}{{% if {UTM_VAR} != blank %}}{'&' if '?' in base else '?'}{{{{{UTM_VAR}}}}}{content}{{% endif %}}{sep}{frag}"


def _filled(b, brand):
    """A block with the brand's content in its words and links."""
    fill = render.account_text(brand, False)
    return {k: render.ACCOUNT_REF.sub(fill, v) if k in ("text", "url", "link") and isinstance(v, str) else v for k, v in b.items()}


def braze_block_html(ctx, rec, brand=None):
    """A content block as a Braze Content Block an email template points at: its row of the email's table, its link
    ending with the tags of whichever email it's in."""
    b = _filled(rec.get("block") or {}, brand)
    if b.get("type") in blockslib.LINES:
        return str(b.get("text") or "")
    f = blockslib.LINK_FIELD.get(b.get("type"))
    if f and b.get(f):
        b[f] = _utm_var(b[f], rec.get("sk") or rec.get("id") or "")
    return render.row(b, images.asset_url(ctx), (brand or {}).get("brand_color") or None)


def braze_linked_html(ctx, m, brand, names):
    """An email's HTML for Braze, built out of Content Blocks: each block in names ({content block id: its name in
    Braze}) is {{content_blocks.${NAME}}} in place of its row, and the template sets the tags its blocks' links end
    with. Returns (the HTML, how many blocks it points at)."""
    k = kit.Kit(ctx)
    email = k.resolve(m)
    urls, color = images.asset_url(ctx), (brand or {}).get("brand_color") or None
    html = render.render(email, urls, account=brand, own_footer=True, brand=k.footer(m), links=None, header_cfg=k.header(m))
    n = 0
    for b in email.get("blocks") or []:
        name = names.get(b.get("content_block_id"))
        row = render.row(_filled(b, brand), urls, color) if name else ""
        if row and row in html:
            html = html.replace(row, "{{content_blocks.${%s}}}" % name)
            n += 1
    p = messages.utm_params(m)
    # utm_content goes in its own variable: a block's link adds the block's id to it
    value = "&amp;".join(f"{key}={quote(str(v), safe='')}" for key, v in (p or {}).items() if key != "utm_content")
    content = quote(str((p or {}).get("utm_content") or ""), safe="")
    assigns = '{%% assign %s = "%s" %%}{%% assign %s = "%s" %%}' % (UTM_VAR, value, UTM_CONTENT_VAR, content)
    html = re.sub(r"(<body[^>]*>)", lambda x: x.group(1) + assigns, html, count=1)
    return (tracking.tag_links(html, p) if p else html), n  # the header's and footer's own links


def package(ctx, asset_type, asset_id, brand=None, files=False, braze_rows=False, linked=None):
    """Everything a destination needs to use the asset: {"asset": what it is, its ids, version, filing and tags,
    "brand": who it's rendered for, "<asset_type>": the thing itself}. With files, also "files": [(name, bytes,
    content type)] for a ZIP (the HTML, the images it uses, a mail piece's proof PDF and QR code). For Braze built
    out of Content Blocks: braze_rows (a content block as a row a template points at) and linked (an email pointing
    at its blocks: {content block id: its name in Braze})."""
    rec, name, version = _asset(ctx, asset_type, asset_id)
    filed, users = filing_of(rec), []
    if asset_type == "content_block":  # filed as every email it's in
        users = block_users(ctx, asset_id)
    values = list(filed.values()) + [v for m in users for v in filing_of(m).values()]
    pk = {"asset": {"type": asset_type, "id": asset_id, "name": name, "version": version, "tags": rec.get("tags") or [], "filing": filed,
                    "filed_under": tagging({}, values), "tagging": tagging(rec, values)},
          "brand": {"id": brand["id"], "name": brand["name"]} if brand else None}
    if asset_type == "content_block":
        pk["asset"]["used_in"] = [{"message_id": m["sk"], "name": m.get("name") or "", "campaign_id": m.get("campaign_id") or ""} for m in users]
    out_files = []
    urls = images.asset_url(ctx)
    if asset_type in messages.CHANNELS:
        pk["asset"].update(status=rec.get("status"), description=rec.get("description") or "", **{f: rec.get(f) or "" for f in tags.FILING})
    if asset_type == "email":
        links, pointed = [], 0
        if linked is not None and not rec.get("html_override"):
            html, pointed = braze_linked_html(ctx, rec, brand, linked)
        else:
            html = messages.email_html(ctx, rec, brand, tagged=links)
        lib = blockslib.library_map(ctx)
        used = sorted(messages.render.assets_used(kit.Kit(ctx).resolve(rec)))
        pk["email"] = {"message_id": asset_id, "subject": rec.get("subject") or "", "preheader": rec.get("preheader") or "", "html": html,
                       "utm": messages.utm_params(rec), "tagged_links": links, "content_blocks_pointed_at": pointed,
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
    elif asset_type == "ad":
        c = messages.ad_creative(ctx, rec, brand)
        pk["ad"] = {"message_id": asset_id, **c}
        if files:
            copy = [f"{k.replace('_', ' ').capitalize()}: {c[k]}" for k in ("platform_name", "headline", "primary_text", "description", "cta", "landing_url", "tracking_url") if c.get(k)]
            out_files.append(("ad.txt", "\n".join(copy + [""] + [f"{i['placement_name']}: images/{i['asset_id']}-... ({i['width']}x{i['height']})" for i in c["images"]]).encode("utf-8"), "text/plain"))
            out_files += _image_files(ctx, [i["asset_id"] for i in c["images"]])
    elif asset_type == "image":
        pk["image"] = {"asset_id": asset_id, "url": urls(asset_id), "content_type": rec.get("content_type"), "width": rec.get("width"), "height": rec.get("height"),
                       "bytes": rec.get("size"), "alt": rec.get("alt") or ""}
        if files:
            out_files += _image_files(ctx, [asset_id], folder="")
    else:
        b = rec.get("block") or {}
        html = braze_block_html(ctx, rec, brand) if braze_rows else blockslib.html(ctx, asset_id, brand)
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
    names = braze_tags(d, a) if kind == "braze" else []
    send_tags = {"tags": names} if names else {}
    if kind == "braze" and t == "email":
        e = pk["email"]
        body = {"template_name": label[:100], "subject": e["subject"], "body": e["html"], "preheader": e["preheader"], **send_tags}
        if remote.get("email_template_id"):
            return [("POST", "/templates/email/update", {"email_template_id": remote["email_template_id"], **body}, "template")]
        return [("POST", "/templates/email/create", body, "template")]
    if kind == "braze" and t == "content_block":
        c = pk["content_block"]
        # named once and for good (templates point at it by name): its name here and the end of its id
        remote["name"] = remote.get("name") or f"{_braze_name(label)[:80]}_{a['id'][-6:]}"
        used = ", ".join(u["campaign_id"] or u["message_id"] for u in a.get("used_in") or [])
        about = [f"{a['id']} v{a['version']} from the Twin Asset Manager: {a['name']}", used and f"In {used}"]
        body = {"name": remote["name"], "description": ". ".join(x for x in about if x)[:250], "content": c["html"], "state": "active", **send_tags}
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
    if kind == "meta" and t in ("ad", "image"):
        import base64
        ids = [i["asset_id"] for i in pk["ad"]["images"]] if t == "ad" else [a["id"]]
        out = []
        for aid in ids:  # each image into the ad account's library; its hash comes back
            img = ctx.repo.get("ASSET", aid)
            out.append(("POST", "/adimages", {"name": img["key"].rsplit("/", 1)[-1], "bytes": base64.b64encode(ctx.assets.read(img["key"])).decode()}, f"image:{aid}"))
        return out
    if kind == "webhook":
        return [("POST", "", {"event": "asset.delivered", **{k: v for k, v in pk.items() if k != "files"}}, "asset")]
    raise dest.Refused(f"{dest.KINDS[kind]['name']} doesn't take {dest.TYPE_NAMES[t].lower()}.")


def braze_tags(d, asset):
    """The Braze tags an asset goes with, by the destination's settings: its own tags (send_tags), and its filing
    (tag_filing). asset: a package's "asset"."""
    if not dest.setting(d, "send_tags"):
        return []
    return tagging({"tags": asset.get("tags")}, asset.get("filed_under") or [], with_filing=dest.setting(d, "tag_filing") is not False)


def _trim(v, n=1500):
    """A request as the record keeps it: long HTML cut short."""
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + f"… ({len(v):,} characters)"
    if isinstance(v, dict):
        return {k: _trim(x, n) for k, x in v.items()}
    if isinstance(v, list):
        return [_trim(x, n) for x in v[:50]]
    return v


def built_of_blocks(d, asset_type="email", rec=None):
    """Whether this destination builds emails out of Content Blocks (Braze, with link_blocks), for this asset."""
    return d["kind"] == "braze" and bool(dest.setting(d, "link_blocks")) and asset_type in ("email", "content_block") and not (rec or {}).get("html_override")


def _send_one(ctx, d, asset_type, asset_id, brand, linked=None):
    """Sends to one destination. Returns the delivery's fields: status, detail, remote, requests, link, and for Braze
    tags_sent and tags_dropped (the tags it went with, and the ones Braze doesn't have yet). linked: an email built
    out of Content Blocks, {content block id: its name in Braze}."""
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
    pk = package(ctx, asset_type, asset_id, brand, braze_rows=built_of_blocks(d, asset_type), linked=linked)
    reqs = requests_for(ctx, d, pk, remote)
    names = braze_tags(d, pk["asset"]) if d["kind"] == "braze" else []
    base = dest.endpoint_of(d) or "(no endpoint yet)"
    shown = [{"method": m, "url": base + path, "body": _trim(body)} for m, path, body, _ in reqs]
    if not dest.is_live(ctx, d):
        key = f"outbox/{iso(ctx.clock())[:10]}/{d['sk']}/{new_id('req')}.json"
        ctx.files.put(key, json.dumps([{"method": m, "url": base + path, "body": body} for m, path, body, _ in reqs], indent=1), "application/json")
        return {"status": "dry_run", "detail": f"Dry run: {d['name']} has no API key, so the request was written out instead of sent ({key}).",
                "remote": remote, "requests": shown, "package": pk, "tags_sent": names, "tags_dropped": []}
    said, dropped = [], []
    for method, path, body, what in reqs:
        if d["kind"] == "braze":
            got, body, dropped = _braze_call(ctx, d, path, body, what, remote, said)
            names = body.get("tags") or []
        else:
            got = dest.call(ctx, d, method, path, body)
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
        elif d["kind"] == "meta":
            for v in (got.get("images") or {}).values():
                if isinstance(v, dict) and v.get("hash"):
                    remote[f"image hash {what.split(':', 1)[1]}"] = v["hash"]
        elif got.get("id"):
            remote["id"] = str(got["id"])[:120]
    ids = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in remote.items())
    detail = {"braze": "Updated in Braze" if last.get("remote") and not said else "Created in Braze", "lob": "Lob templates " + ("updated" if last.get("remote") else "created"),
              "meta": f"{len(reqs)} image{'s' if len(reqs) != 1 else ''} put in the Meta ad account's image library", "webhook": f"Posted to {dest._host(base)}"}[d["kind"]]
    if d["kind"] == "braze" and names:
        said.insert(0, f"Tagged {', '.join(names)}.")
    if linked is not None and asset_type == "email":
        said.insert(0, f"Built out of {pk['email']['content_blocks_pointed_at']} Content Blocks.")
    return {"status": "sent", "detail": " ".join([f"{detail}{': ' + ids if ids else ''}."] + said), "remote": remote, "requests": shown, "package": pk,
            "tags_sent": names, "tags_dropped": dropped}


def _braze_call(ctx, d, path, body, what, remote, said):
    """One Braze request, with the three things that can be put right here. A template or block Braze no longer has (an
    update refused) is made again. A Content Block Braze has under this name already (made there by hand, or by a send
    this record doesn't know of) is taken over: updated in place, so nothing is made twice. Tags Braze doesn't have
    (it has no API to make one, and refuses the whole request) are left off: the asset goes without them, and the
    delivery says which to add in Braze. Returns (Braze's answer, the body that went, the tags left off)."""
    dropped = []
    for _ in range(4):
        try:
            return dest.call(ctx, d, "POST", path, body), body, dropped
        except dest.Refused as err:
            if body.get("tags") and "tag" in str(err).lower():
                dropped, body = body["tags"], {k: v for k, v in body.items() if k != "tags"}
                said.append(f"Braze doesn't have all of these tags yet, so it went without tags: {', '.join(dropped)}. Add them in Braze (Settings > Tags), then send it again.")
            elif path.endswith("/update"):
                path = "/templates/email/create" if what == "template" else "/content_blocks/create"
                body = {k: v for k, v in body.items() if k not in ("email_template_id", "content_block_id")}
                said.append(f"Braze no longer had it ({str(err)[:80]}), so it was made again.")
                remote.pop("email_template_id", None), remote.pop("content_block_id", None)
            elif what == "block" and path.endswith("/create") and (there := _braze_block_named(ctx, d, body.get("name"))):
                path, body = "/content_blocks/update", {"content_block_id": there, **body}
                remote["content_block_id"] = there
                said.append("Braze had a Content Block of this name already, so that one was updated.")
            else:
                raise
    return dest.call(ctx, d, "POST", path, body), body, dropped


def _braze_block_named(ctx, d, name):
    """The id of the Content Block Braze has under this name, or None."""
    for page in range(20):
        try:
            got = dest.call(ctx, d, "GET", f"/content_blocks/list?limit=1000&offset={page * 1000}")
        except dest.Refused:
            return None
        rows = got.get("content_blocks") or []
        for row in rows:
            if row.get("name") == name:
                return row.get("content_block_id")
        if len(rows) < 1000:
            return None
    return None


def _deliver_one(ctx, d, asset_type, asset_id, brand, note, along="", linked=None, fail=""):
    """One asset to one destination, written to the record whatever happens. along: the email it's sent along with;
    linked: an email built out of Content Blocks; fail: why it can't go (written down as a failed delivery)."""
    _, name, version = _asset(ctx, asset_type, asset_id)
    t = iso(ctx.clock())
    row = {"id": new_id("dlv"), "at": t, "by": ctx.user, "asset_type": asset_type, "asset_id": asset_id, "asset_name": name, "asset_version": version,
           "destination_id": d["sk"], "destination_name": d["name"], "kind": d["kind"], "brand_id": (brand or {}).get("id") or "",
           "brand_name": (brand or {}).get("name") or "", "note": note, "sent_with": along}
    try:
        if asset_type not in dest.KINDS[d["kind"]]["accepts"]:
            raise dest.Refused(f"{dest.KINDS[d['kind']]['name']} doesn't take {dest.TYPE_NAMES[asset_type].lower()}.")
        if fail:
            raise dest.Refused(fail)
        got = _send_one(ctx, d, asset_type, asset_id, brand, linked)
        got.pop("package", None)
        row.update(got)
    except dest.Refused as err:
        row.update(status="failed", detail=str(err), remote={}, requests=[])
    except Problem as err:
        row.update(status="failed", detail=err.message, remote={}, requests=[])
    ctx.repo.put({"pk": "DELIVERY", "sk": f"{t}#{row['id']}", **row})
    if row["status"] != "failed":
        ctx.repo.put({"pk": f"SENT#{asset_id}", "sk": f"{d['sk']}#{row['brand_id'] or '-'}", "destination_id": d["sk"], "brand_id": row["brand_id"], "brand_name": row["brand_name"],
                      "version": version, "at": t, "by": ctx.user, "status": row["status"], "remote": row.get("remote") or {}, "delivery_id": row["id"], "link": row.get("link") or "",
                      "tags_sent": row.get("tags_sent") or [], "tags_dropped": row.get("tags_dropped") or []})
    log("delivery", id=row["id"], asset=asset_id, destination=d["sk"], status=row["status"], by=ctx.user)
    return row


def package_tagging(ctx, asset_type, asset_id, rec):
    values = list(filing_of(rec).values()) + ([v for m in block_users(ctx, asset_id) for v in filing_of(m).values()] if asset_type == "content_block" else [])
    return tagging(rec, values)


def _has_current(ctx, d, r, brand):
    """Whether the destination already has this version of a content block (really has it, if it's connected now):
    its name there, or None."""
    s = ctx.repo.get(f"SENT#{r['sk']}", f"{d['sk']}#{(brand or {}).get('id') or '-'}") or {}
    name = (s.get("remote") or {}).get("name")
    same = int(s.get("version") or 0) == int(r.get("version") or 1) and (s.get("status") == "sent" or not dest.is_live(ctx, d))
    return name if name and same else None


def _to_destination(ctx, d, asset_type, asset_id, rec, brand, note, which=""):
    """One asset to one destination, with what goes along. An email built out of Content Blocks (Braze): its body's
    blocks first, the ones Braze doesn't have this version of, then the template pointing at them. Otherwise which
    ("named" or "all") takes an email's content blocks along. Returns the deliveries."""
    out, linked = [], None
    if asset_type == "email" and built_of_blocks(d, "email", rec):
        linked, failed = {}, ""
        for r in email_blocks(ctx, rec, "body"):
            name = _has_current(ctx, d, r, brand)
            if not name:
                row = _deliver_one(ctx, d, "content_block", r["sk"], brand, note, along=asset_id)
                out.append(row)
                name = (row.get("remote") or {}).get("name")
                failed = failed or (row["status"] == "failed" and f"Not sent: its content block {r.get('name')} didn't get to Braze ({row['detail'][:160]})")
            linked[r["sk"]] = name
        if which == "all":  # its subject line and preheader as Content Blocks too, on request
            for r in email_blocks(ctx, rec, "all"):
                if r["sk"] not in linked and not _has_current(ctx, d, r, brand):
                    out.append(_deliver_one(ctx, d, "content_block", r["sk"], brand, note, along=asset_id))
        return out + [_deliver_one(ctx, d, "email", asset_id, brand, note, linked=linked, fail=failed or "")]
    if which and asset_type == "email" and "content_block" in dest.KINDS[d["kind"]]["accepts"] and d["kind"] != "share":  # a package link already has the whole email
        out += [_deliver_one(ctx, d, "content_block", r["sk"], brand, note, along=asset_id) for r in email_blocks(ctx, rec, which)]
    return out + [_deliver_one(ctx, d, asset_type, asset_id, brand, note)]


def sync(ctx, asset_type, asset_id, why, everywhere=False):
    """The pipeline: sends the asset again to each destination that has an older version of it and keeps itself in
    sync (auto_sync; everywhere: whatever its setting). A message only goes by itself once it's approved and has
    nothing stopping it. Returns the deliveries. Never raises: a change is saved whether or not it could be sent on."""
    out = []
    try:
        rec, _, version = _asset(ctx, asset_type, asset_id)
        if asset_type in messages.CHANNELS and (any(c["level"] == "stop" for c in messages.checks(ctx, rec)) or (rec.get("status") != "approved" and not everywhere)):
            return out
        for s in ctx.repo.query(f"SENT#{asset_id}"):
            d = ctx.repo.get("DEST", s["destination_id"])
            if not d or int(s.get("version") or 0) == version or not (everywhere or dest.setting(d, "auto_sync")):
                continue
            brand = ctx.repo.get("BRAND", s["brand_id"]) if s.get("brand_id") else None
            if s.get("brand_id") and not brand:
                continue
            out += _to_destination(ctx, d, asset_type, asset_id, rec, brand and {k: v for k, v in brand.items() if k not in ("pk", "sk")}, f"Pipeline: {why}")
    except Exception as err:  # the change itself is saved; this is written down
        log("pipeline_failed", asset=asset_id, error=repr(err)[:300])
    return out


def pipeline(ctx, mid, why):
    """An approved message changed, or was just approved: it goes again wherever it's kept in sync, and (an email
    just approved) to each destination that takes emails as soon as they're approved (auto_approved)."""
    m = ctx.repo.get("MSG", mid)
    if not m or m.get("status") != "approved":
        return []
    out = sync(ctx, m["channel"], mid, why)
    try:
        if not any(c["level"] == "stop" for c in messages.checks(ctx, m)):
            for d in ctx.repo.query("DEST"):
                if dest.setting(d, "auto_approved") and m["channel"] in dest.KINDS[d["kind"]]["accepts"] and not ctx.repo.get(f"SENT#{mid}", f"{d['sk']}#-"):
                    out += _to_destination(ctx, d, m["channel"], mid, m, None, f"Pipeline: {why}")
    except Exception as err:
        log("pipeline_failed", asset=mid, error=repr(err)[:300])
    return out


def sync_all(ctx, did, limit=10):
    """Sends a destination everything it has an older version of (at most `limit` assets a call: more are left for
    the next). Returns {"deliveries", "left"}."""
    dest.load(ctx, did)
    stale = list(dict.fromkeys((o["asset_type"], o["asset_id"]) for o in out_of_date(ctx) if o["destination_id"] == did))
    out = []
    for asset_type, asset_id in stale[:limit]:
        out += [r for r in sync(ctx, asset_type, asset_id, "Sync now", everywhere=True) if r["destination_id"] == did]
    return {"deliveries": out, "left": max(0, len(stale) - limit)}


def preview(ctx, asset_type, asset_id):
    """Before sending: the tagging the asset goes with, and (an email) how many content blocks it's built from."""
    rec, _, _ = _asset(ctx, asset_type, asset_id)
    out = {"tags": rec.get("tags") or [], "filing": filing_of(rec), "tagging": package_tagging(ctx, asset_type, asset_id, rec)}
    if asset_type == "email":
        out["blocks"] = {"named": len(email_blocks(ctx, rec, "named")), "all": len(email_blocks(ctx, rec, "all"))}
    return out


def deliver(ctx, body):
    """Sends one asset to one or more destinations. body: {asset_type, asset_id, destination_ids: [...], brand_id,
    note, blocks}. blocks (an email): "named" or "all" also sends the content blocks it's built from (the ones a
    person named, or every one) to each destination that takes content blocks, filed as the email is. Returns
    {"deliveries": [...]}: one per asset and destination, sent, a dry run or failed (one failing doesn't stop the
    others)."""
    body = body if isinstance(body, dict) else {}
    asset_type, asset_id = body.get("asset_type"), str(body.get("asset_id") or "")
    rec, name, version = _asset(ctx, asset_type, asset_id)
    ids = body.get("destination_ids") or []
    if not isinstance(ids, list) or not ids:
        raise Problem(400, "Choose at least one destination.")
    brand = kit.brand(ctx, body.get("brand_id"))
    if asset_type in messages.CHANNELS:
        stops = [c["text"] for c in messages.checks(ctx, rec) if c["level"] == "stop"]
        if stops:
            raise Problem(409, "Not ready to send: " + " ".join(stops))
    which = body.get("blocks") if asset_type == "email" and body.get("blocks") in ("named", "all") else ""
    note = str(body.get("note") or "").strip()[:300]
    out = []
    for d in [dest.load(ctx, str(did)) for did in ids[:20]]:
        out += _to_destination(ctx, d, asset_type, asset_id, rec, brand, note, which)
    return {"deliveries": out}


def sent_to(ctx, asset_id, version):
    """Where an asset has gone: one line per destination (and brand), with whether that's the version it has now."""
    names = {d["sk"]: d for d in ctx.repo.query("DEST")}
    out = []
    for s in ctx.repo.query(f"SENT#{asset_id}"):
        d = names.get(s["destination_id"])
        out.append({"destination_id": s["destination_id"], "destination_name": d["name"] if d else "(a deleted destination)", "kind": d["kind"] if d else "",
                    "brand_id": s.get("brand_id") or "", "brand_name": s.get("brand_name") or "", "version": s.get("version"), "at": s.get("at"), "by": s.get("by"),
                    "status": s.get("status"), "remote": s.get("remote") or {}, "link": s.get("link") or "", "current": int(s.get("version") or 0) == int(version or 1),
                    "tags_sent": s.get("tags_sent") or [], "tags_dropped": s.get("tags_dropped") or []})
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
    versions = {m["sk"]: (m, m.get("channel") or "email") for m in ctx.repo.query("MSG")}
    versions.update({c["sk"]: (c, "content_block") for c in ctx.repo.query("CBLOCK")})
    out = []
    for aid, (rec, kind) in versions.items():
        for s in sent_to(ctx, aid, rec.get("version")):
            if not s["current"] and s["kind"]:
                out.append({"asset_type": kind, "asset_id": aid, "asset_name": rec.get("name") or rec.get("subject") or aid, "asset_version": int(rec.get("version") or 1), **s})
    return out
