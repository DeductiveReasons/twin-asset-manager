"""Messages: the emails and direct mail pieces themselves, each one an asset with an id (msg_...), a version, a
status, its filing (tags.py) and its tags. Built the way the Marketing Engine builds a journey's steps, but on their
own: nothing here sends to people. A message is made here, then sent to the tools and partners that will (delivery.py).

An email: subject, preheader, blocks (each from the content block library: blocks.py), a header and a footer from the
brand kit (kit.py), or its own complete HTML; with UTM tags on its links when link tracking is on (tracking.py: the
tags only, since who gets it isn't known here). Braze Liquid ({{${first_name}}}, the unsubscribe link) is left as
written for the tool that sends it.

A mail piece: a postcard (4x6, 6x9, 6x11) or a letter, as print-ready HTML (postcards.py lays out the standard
design), a landing page its QR code opens (tagged the same way), and the words of its print-ready PDF (mailpdf.py).
{{first_name}} and {{last_name}} are left for the print partner to fill in per person; everything else (the brand's
name, logo and color, the QR code, the landing page) is filled in here.

An ad: the creative for a paid placement. One or more images, each for a placement (square, landscape, portrait,
story), the words that go with them (primary text, headline, description, call to action), the platform it's for and
the landing page it opens, tagged like a mail piece's. Nothing here buys or runs an ad: the creative is made and
filed here, then sent to wherever ads are built (delivery.py).

Versions. Changing what a message says or shows makes a new version (v2, v3...), and the version before is kept
(MSGVER#<id>) and can be put back. Changing its name, status, filing or tags doesn't. Each destination remembers the
version it was last sent, so one that has an older version shows as out of date."""
import base64
import re

from . import blocks as blockslib
from . import kit as kitlib
from . import mail, mailpdf, postcards, render, tags, tracking
from .common import Problem, iso, new_id
from .images import asset_url, clean_tags

CHANNELS = ("email", "direct_mail", "ad")
STATUSES = ("draft", "in_review", "approved", "archived")
EMAIL_CONTENT = ("subject", "preheader", "blocks", "footer", "html_override", "header_id", "footer_id", "link_tracking")
MAIL_CONTENT = ("mail_type", "size", "front_html", "back_html", "html", "template_id", "back_template_id", "landing_url", "utm", "creative", "print_copy")
AD_CONTENT = ("platform", "headline", "primary_text", "link_description", "cta", "landing_url", "utm", "images")
# platform -> (its name, utm_source, utm_medium, and the most characters it shows of the headline, primary text and description)
AD_PLATFORMS = {"meta": ("Meta (Facebook and Instagram)", "meta", "paid_social", 40, 125, 30), "google": ("Google Ads", "google", "cpc", 30, 90, 90),
                "linkedin": ("LinkedIn", "linkedin", "paid_social", 70, 150, 100), "display": ("Display and programmatic", "display", "display", 30, 90, 90),
                "other": ("Other", "paid", "paid", 0, 0, 0)}
AD_CTAS = ("", "Learn more", "Sign up", "Get started", "Check eligibility", "Apply now", "Book now", "Contact us", "Download")
# a placement -> its shape, width over height
AD_PLACEMENTS = {"square": ("Square 1:1", 1.0), "landscape": ("Landscape 1.91:1", 1.91), "portrait": ("Portrait 4:5", 0.8), "story": ("Story 9:16", 0.5625), "other": ("Other", 0)}
UTM_KEYS = tracking.UTM_KEYS
MAX_HTML = 200_000
STARTER_BLOCKS = [
    {"type": "heading", "text": "A clear headline", "level": 1},
    {"type": "text", "text": "Hi {{${first_name} | default: 'there'}},\n\nWrite your message here."},
    {"type": "button", "text": "Get started", "url": "https://www.twinhealth.com", "color": ""},
]


def is_mail(m):
    return (m or {}).get("channel") == "direct_mail"


def is_ad(m):
    return (m or {}).get("channel") == "ad"


def content_keys(m):
    return MAIL_CONTENT if is_mail(m) else AD_CONTENT if is_ad(m) else EMAIL_CONTENT


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")[:60]


# --- tracking ------------------------------------------------------------------------------------------------------
def utm_params(m):
    """The UTM tags a message's links (an email) or its QR code's landing page (a mail piece) get: its own settings,
    else the defaults (source and medium by channel, the campaign its campaign id or else its journey, the content
    its message id), and utm_id when it has a campaign id. None for an email with link tracking off. Only tags: never
    anything about a person."""
    if is_mail(m):
        u, source, medium = m.get("utm") or {}, "direct_mail", "print"
    elif is_ad(m):
        p = AD_PLATFORMS.get(m.get("platform")) or AD_PLATFORMS["other"]
        u, source, medium = m.get("utm") or {}, p[1], p[2]
    else:
        u = m.get("link_tracking") or {}
        if not u.get("enabled"):
            return None
        source, medium = "email", "email"
    mid = m.get("sk") or m.get("id") or "msg_new"
    out = {"utm_source": u.get("source") or source, "utm_medium": u.get("medium") or medium,
           "utm_campaign": u.get("campaign") or str(m.get("campaign_id") or "").strip() or slug(m.get("journey")) or mid, "utm_content": u.get("content") or mid,
           "utm_term": u.get("term") or "", "utm_id": str(m.get("campaign_id") or "").strip()}
    return {k: v for k, v in out.items() if v}


def _utm(v):
    v = v if isinstance(v, dict) else {}
    out = {k: str(v.get(k) or "").strip()[:120] for k in UTM_KEYS}
    for k, x in out.items():
        if re.search(r"[\s&=?#]", x):
            raise Problem(400, f"The UTM {k} can't have spaces or & = ? # in it.")
    return out


# --- checking what comes in ----------------------------------------------------------------------------------------
def _email_fields(ctx, body, partial):
    out = {}
    if not partial or "subject" in body:
        out["subject"] = re.sub(r"\s+", " ", str(body.get("subject") or "")).strip()[:200]
    if not partial or "preheader" in body:
        out["preheader"] = re.sub(r"\s+", " ", str(body.get("preheader") or "")).strip()[:200]
    if not partial or "html_override" in body:
        out["html_override"] = str(body.get("html_override") or "")
        if len(out["html_override"]) > MAX_HTML:
            raise Problem(400, f"The HTML is over {MAX_HTML:,} characters.")
    if not partial or "blocks" in body:
        out["blocks"] = blockslib.with_ids(blockslib.link_check(ctx, render.validate_blocks(body.get("blocks") or [], strict=False)))
    if not partial or "footer" in body:
        out["footer"] = str(body.get("footer") or "").strip()[:500]
    out.update(kitlib.check_choice(ctx, body if partial else {"header_id": body.get("header_id"), "footer_id": body.get("footer_id")}))
    if not partial or "link_tracking" in body:
        lt = body.get("link_tracking") if isinstance(body.get("link_tracking"), dict) else {}
        out["link_tracking"] = {"enabled": bool(lt.get("enabled")), **_utm(lt)}
    return out


def _mail_fields(ctx, body, partial):
    out = {}
    if not partial or "mail_type" in body:
        out["mail_type"] = body.get("mail_type") or "postcard"
        if out["mail_type"] not in mail.MAIL_TYPES:
            raise Problem(400, "A mail piece is a postcard or a letter.")
    if not partial or "size" in body:
        out["size"] = body.get("size") or "6x9"
        if out["size"] not in mail.POSTCARD_SIZES:
            raise Problem(400, f"A postcard is {', '.join(mail.POSTCARD_SIZES)}.")
    for k in mail.DESIGN_FIELDS:
        if not partial or k in body:
            out[k] = str(body.get(k) or "")
            if len(out[k]) > MAX_HTML:
                raise Problem(400, f"The {k.replace('_html', '')} HTML is over {MAX_HTML:,} characters.")
    for k in ("template_id", "back_template_id"):
        if not partial or k in body:
            out[k] = str(body.get(k) or "").strip()[:120]
    if not partial or "landing_url" in body:
        out["landing_url"] = str(body.get("landing_url") or "").strip()[:500]
        if out["landing_url"] and not mail.valid_landing_url(out["landing_url"]):
            raise Problem(400, "The landing page is a full https:// address (the QR code on paper can't be fixed once it's printed).")
    if not partial or "utm" in body:
        out["utm"] = _utm(body.get("utm"))
    if not partial or "creative" in body:
        c = body.get("creative") if isinstance(body.get("creative"), dict) else {}
        aid = str(c.get("image_asset_id") or "").strip()
        a = ctx.repo.get("ASSET", aid) if aid else None
        if aid and not (a and a.get("status") == "ready"):
            raise Problem(400, "The front image is one of the images (its id, ast_...).")
        if a and a.get("content_type") not in ("image/png", "image/jpeg"):
            raise Problem(400, "The front image of a printed piece is a PNG or a JPEG.")
        out["creative"] = {"headline": str(c.get("headline") or "").strip()[:200], "offer_code": str(c.get("offer_code") or "").strip()[:40], "image_asset_id": aid}
    if not partial or "print_copy" in body:
        out["print_copy"] = str(body.get("print_copy") or "")[:5000]
    return out


def placement_for(w, h):
    """The placement an image's shape fits best."""
    if not w or not h:
        return "other"
    return min((k for k in AD_PLACEMENTS if k != "other"), key=lambda k: abs(AD_PLACEMENTS[k][1] - w / h))


def _ad_fields(ctx, body, partial):
    out = {}
    if not partial or "platform" in body:
        out["platform"] = body.get("platform") or "meta"
        if out["platform"] not in AD_PLATFORMS:
            raise Problem(400, f"The platform is one of {', '.join(AD_PLATFORMS)}.")
    for k, n in (("headline", 200), ("primary_text", 2000), ("link_description", 300)):
        if not partial or k in body:
            out[k] = str(body.get(k) or "").strip()[:n]
    if not partial or "cta" in body:
        out["cta"] = str(body.get("cta") or "").strip()
        if out["cta"] not in AD_CTAS:
            raise Problem(400, f"The call to action is one of: {', '.join(c for c in AD_CTAS if c)}.")
    if not partial or "landing_url" in body:
        out["landing_url"] = str(body.get("landing_url") or "").strip()[:500]
        if out["landing_url"] and not mail.valid_landing_url(out["landing_url"]) and "{{" not in out["landing_url"]:
            raise Problem(400, "The landing page is a full https:// address.")
    if not partial or "utm" in body:
        out["utm"] = _utm(body.get("utm"))
    if not partial or "images" in body:
        imgs, seen = [], set()
        for i in (body.get("images") or [])[:12]:
            aid = str((i or {}).get("asset_id") or "").strip()
            a = ctx.repo.get("ASSET", aid) if aid else None
            if not (a and a.get("status") == "ready"):
                raise Problem(400, "Each of an ad's images is one of the images (its id, ast_...).")
            if aid in seen:
                continue
            seen.add(aid)
            p = (i or {}).get("placement")
            imgs.append({"asset_id": aid, "placement": p if p in AD_PLACEMENTS else placement_for(a.get("width"), a.get("height"))})
        out["images"] = imgs
    return out


def _fields(ctx, m, body, partial):
    return _mail_fields(ctx, body, partial) if is_mail(m) else _ad_fields(ctx, body, partial) if is_ad(m) else _email_fields(ctx, body, partial)


def _meta_fields(ctx, body, partial):
    out = {}
    if not partial or "name" in body:
        out["name"] = str(body.get("name") or "").strip()[:120]
    if not partial or "description" in body:
        out["description"] = str(body.get("description") or "").strip()[:500]
    if "status" in body:
        if body["status"] not in STATUSES:
            raise Problem(400, f"The status is one of {', '.join(STATUSES)}.")
        out["status"] = body["status"]
    if not partial or "tags" in body:
        out["tags"] = clean_tags(body.get("tags"))
    out.update(tags.filing(ctx, body, partial))
    return out


# --- records -------------------------------------------------------------------------------------------------------
def _snapshot(ctx, m, note):
    ctx.repo.put({"pk": f"MSGVER#{m['sk']}", "sk": f"v{int(m['version']):05d}", "version": m["version"], "at": iso(ctx.clock()), "by": ctx.user, "note": note,
                  "content": {k: m.get(k) for k in content_keys(m)}})


def _load(ctx, mid):
    m = ctx.repo.get("MSG", mid)
    if not m:
        raise Problem(404, "No such message.")
    return m


def create(ctx, body):
    body = body if isinstance(body, dict) else {}
    channel = body.get("channel") or "email"
    if channel not in CHANNELS:
        raise Problem(400, "A message is an email, direct_mail or an ad.")
    if channel == "email":
        if "blocks" not in body and not body.get("html_override"):
            body = {**body, "blocks": [dict(b) for b in STARTER_BLOCKS]}
        content = _email_fields(ctx, body, False)
    elif channel == "ad":
        content = _ad_fields(ctx, body, False)
    else:
        if body.get("starter", True) and not any(body.get(k) for k in mail.DESIGN_FIELDS + ("template_id",)):
            body = {**body, **postcards.design(body.get("mail_type") or "postcard", body.get("size") or "6x9")}
        content = _mail_fields(ctx, body, False)
    meta = _meta_fields(ctx, body, False)
    mid = new_id("msg")
    t = iso(ctx.clock())
    m = {"pk": "MSG", "sk": mid, "id": mid, "channel": channel, "status": "draft", **meta, **content, "version": 1,
         "created_at": t, "created_by": ctx.user, "updated_at": t, "updated_by": ctx.user}
    m["name"] = m.get("name") or content.get("subject") or content.get("headline") or {"email": "New email", "ad": "New ad"}.get(channel, "New mail piece")
    ctx.repo.put(m)
    _snapshot(ctx, m, "Created")
    if channel == "email":
        blockslib.link_lines(ctx, m)
    return get(ctx, mid)


def bump(ctx, m, fields, note):
    """A change to what the message says: the next version, with the one before kept."""
    version = int(m.get("version") or 1) + 1
    fields = {**fields, "version": version, "updated_at": iso(ctx.clock()), "updated_by": ctx.user}
    ctx.repo.update("MSG", m["sk"], fields)
    _snapshot(ctx, {**m, **fields}, note)
    return version


def update(ctx, mid, body):
    m = _load(ctx, mid)
    body = body if isinstance(body, dict) else {}
    content = _fields(ctx, m, body, True)
    meta = _meta_fields(ctx, body, True)
    changed = {k: v for k, v in content.items() if _plain(v) != _plain(m.get(k))}
    if changed:
        bump(ctx, m, {**meta, **changed}, str(body.get("note") or "").strip()[:200] or "Edited")
        if m["channel"] == "email":
            blockslib.link_lines(ctx, {**m, **changed})
            blockslib.prune(ctx)
    elif meta:
        ctx.repo.update("MSG", mid, {**meta, "updated_at": iso(ctx.clock()), "updated_by": ctx.user})
    now = ctx.repo.get("MSG", mid)
    if now.get("status") == "approved" and (changed or m.get("status") != "approved"):
        from .delivery import pipeline
        pipeline(ctx, mid, "Edited" if m.get("status") == "approved" else "Approved")
    return get(ctx, mid)


def _plain(v):
    """Blocks compared without the names the editor shows."""
    if isinstance(v, list):
        return [{k: x for k, x in b.items() if k != "content_block_name"} if isinstance(b, dict) else b for b in v]
    return v


def copy(ctx, mid):
    m = _load(ctx, mid)
    body = {k: m.get(k) for k in content_keys(m) + ("description", "tags") + tuple(tags.FILING)}
    if m["channel"] == "email":
        body["blocks"] = blockslib.with_ids(m.get("blocks"), fresh=True)
    return create(ctx, {**body, "channel": m["channel"], "name": f"{m.get('name')} (copy)", "starter": False})


def delete(ctx, mid):
    m = _load(ctx, mid)
    for v in ctx.repo.query(f"MSGVER#{mid}"):
        ctx.repo.delete(v["pk"], v["sk"])
    ctx.repo.delete("MSG", mid)
    if m["channel"] == "email":
        blockslib.prune(ctx)
    return {"deleted": mid}


def versions(ctx, mid):
    _load(ctx, mid)
    return [{k: v.get(k) for k in ("version", "at", "by", "note")} for v in reversed(ctx.repo.query(f"MSGVER#{mid}"))]


def restore(ctx, mid, version):
    """Puts an earlier version's content back, as a new version."""
    m = _load(ctx, mid)
    v = ctx.repo.get(f"MSGVER#{mid}", f"v{int(version):05d}") if str(version).isdigit() else None
    if not v:
        raise Problem(404, "No such version.")
    return update(ctx, mid, {**v["content"], "note": f"Put back version {v['version']}"}) if any(_plain(v["content"].get(k)) != _plain(m.get(k)) for k in content_keys(m)) else get(ctx, mid)


def summary(ctx, m, sent=None):
    out = {k: m.get(k) for k in ("id", "channel", "name", "description", "status", "version", "tags", "created_at", "created_by", "updated_at", "updated_by") + tuple(tags.FILING)}
    out["tags"] = out["tags"] or []
    if is_mail(m):
        out.update(mail_type=m.get("mail_type"), size=m.get("size") if m.get("mail_type") != "letter" else "", landing_url=m.get("landing_url"))
    elif is_ad(m):
        first = (m.get("images") or [{}])[0].get("asset_id")
        out.update(platform=m.get("platform"), platform_name=AD_PLATFORMS.get(m.get("platform"), AD_PLATFORMS["other"])[0], headline=m.get("headline"),
                   image_count=len(m.get("images") or []), thumb=asset_url(ctx)(first), landing_url=m.get("landing_url"))
    else:
        out.update(subject=m.get("subject"), preheader=m.get("preheader"), blocks=len(m.get("blocks") or []), custom_html=bool(m.get("html_override")))
    from .delivery import sent_to
    out["sent_to"] = sent_to(ctx, m["sk"], m.get("version")) if sent is None else sent
    return out


def list_messages(ctx, q=None):
    q = {k: str(v).strip() for k, v in (q or {}).items() if str(v or "").strip()}
    items = ctx.repo.query("MSG")
    if q.get("channel"):
        items = [m for m in items if m.get("channel") == q["channel"]]
    if q.get("status"):
        items = [m for m in items if m.get("status") == q["status"]]
    else:
        items = [m for m in items if m.get("status") != "archived"]
    for f in tags.FILING:
        if q.get(f):
            items = [m for m in items if m.get(f) == q[f]]
    if q.get("tag"):
        items = [m for m in items if q["tag"].lower() in (m.get("tags") or [])]
    if q.get("search"):
        s = q["search"].lower()
        items = [m for m in items if s in " ".join(str(m.get(k) or "") for k in ("sk", "name", "subject", "preheader", "description", "journey", "headline", "primary_text")).lower()
                 or any(s in t for t in m.get("tags") or [])]
    return sorted((summary(ctx, m) for m in items), key=lambda m: m["updated_at"], reverse=True)


def get(ctx, mid, brand_id=""):
    m = _load(ctx, mid)
    out = {**summary(ctx, m), **{k: m.get(k) for k in content_keys(m)}}
    if m["channel"] == "email":
        out["blocks"] = blockslib.resolve(m.get("blocks"), blockslib.library_map(ctx))
    out["checks"] = checks(ctx, m)
    out["tracking"] = utm_params(m)
    return out


def checks(ctx, m):
    """What would make this message a poor thing to send on: [{level: "stop" | "warn", text}]. A stop keeps it from
    being sent to a destination."""
    out = []
    if is_ad(m):
        name, _, _, n_head, n_text, n_desc = AD_PLATFORMS.get(m.get("platform")) or AD_PLATFORMS["other"]
        if not m.get("images"):
            out.append({"level": "stop", "text": "No image: an ad needs at least one."})
        if not m.get("headline"):
            out.append({"level": "warn", "text": "No headline."})
        if not m.get("landing_url"):
            out.append({"level": "warn", "text": "No landing page: the ad has nowhere to go."})
        for k, n, what in (("headline", n_head, "headline"), ("primary_text", n_text, "primary text"), ("link_description", n_desc, "description")):
            if n and len(m.get(k) or "") > n:
                out.append({"level": "warn", "text": f"The {what} is {len(m[k])} characters; {name} shows about {n} before cutting it off."})
    elif is_mail(m):
        design = mail.design_of(m)
        for side in mail.sides(design):
            if not design[side] and not (m.get("template_id") if side != "back_html" else m.get("back_template_id") or m.get("template_id")):
                out.append({"level": "stop", "text": f"The {side.replace('_html', '').replace('html', 'letter')} has no design and no partner template id."})
        if not m.get("landing_url"):
            out.append({"level": "warn", "text": "No landing page: the QR code has nowhere to go."})
        unknown = mail.unknown_fields("".join(design[k] for k in mail.sides(design)))
        if unknown:
            out.append({"level": "warn", "text": "Merge fields nobody fills in (they'd print empty): " + ", ".join("{{%s}}" % f for f in unknown)})
    else:
        if not m.get("subject"):
            out.append({"level": "stop", "text": "No subject line."})
        if not m.get("html_override"):
            if not m.get("blocks"):
                out.append({"level": "stop", "text": "No content: add a block."})
            try:
                render.validate_blocks(blockslib.resolve(m.get("blocks"), blockslib.library_map(ctx)))
            except Problem as err:
                out.append({"level": "stop", "text": err.message})
            if any(b.get("type") == "image" and b.get("asset_id") and not str(b.get("alt") or "").strip() for b in m.get("blocks") or []):
                out.append({"level": "warn", "text": "An image has no alt text."})
        if not m.get("preheader"):
            out.append({"level": "warn", "text": "No preheader: the inbox shows the first words of the email instead."})
    if m.get("status") != "approved":
        out.append({"level": "warn", "text": f"Not approved yet (it's {str(m.get('status') or 'draft').replace('_', ' ')})."})
    return out


# --- what it looks like --------------------------------------------------------------------------------------------
def email_html(ctx, m, brand=None, preview=False, tagged=None):
    """The email's HTML for a brand (or none). preview fills Liquid with a sample person; otherwise it's left for the
    tool that sends it."""
    k = kitlib.Kit(ctx)
    return render.render(k.resolve(m), asset_url(ctx), preview=preview, account=brand, own_footer=True, brand=k.footer(m), links=utm_params(m),
                         tagged=tagged, header_cfg=k.header(m))


def _logo_url(ctx, brand):
    return asset_url(ctx)((brand or {}).get("logo_asset_id")) or ""


BLANK_QR = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'%3E%3Crect width='10' height='10' fill='%23e5e7eb'/%3E%3C/svg%3E"


def tracking_url(m):
    """The mail piece's landing page with its UTM tags ("" without a valid landing page)."""
    landing = m.get("landing_url")
    return tracking.add_params(landing, utm_params(m)) if mail.valid_landing_url(landing) else ""


def qr_key(m):
    return f"assets/qr/{m.get('sk') or m.get('id')}/v{m.get('version') or 1}.png"


def mail_design(ctx, m, brand=None, preview=False):
    """A mail piece's sides as HTML for a brand: {front_html, back_html} or {html}, plus tracking_url, qr_code_url,
    params, lengths and unknown_fields. preview: for the page (a sample person, the address block outlined, the QR
    code drawn in place). Otherwise as a partner gets it: {{first_name}} and {{last_name}} left in for them to fill
    in per person, and the QR code a PNG at a public address (made here, the first time this version is asked for)."""
    design = mail.design_of(m)
    landing, url = m.get("landing_url"), tracking_url(m)
    out = {"tracking_url": url, "params": utm_params(m), "mail_type": design["mail_type"], "size": design["size"] if design["mail_type"] != "letter" else ""}
    if preview:
        qr = mail.qr_svg_data_uri(url) if url else BLANK_QR
        if not url:
            out["error"] = "Add the landing page (a full https:// address) to see the QR code."
    else:
        qr = ""
        if url:
            key = qr_key(m)
            if not ctx.assets.head(key):
                ctx.assets.put(key, mail.qr_png(url), "image/png")
            qr = ctx.assets.url(key)
    out["qr_code_url"] = qr if not qr.startswith("data:") else ""
    values = mail.merge_values(mail.SAMPLE_PERSON, brand, _logo_url(ctx, brand), qr, url, landing)
    if not preview:
        values.update(first_name="{{first_name}}", last_name="{{last_name}}")
    for k in mail.sides(design):
        if design[k]:
            out[k] = mail.render_design(design[k], values, preview=preview)
    out["lengths"] = {k: len(out[k]) for k in mail.sides(design) if k in out}
    out.update(limit=mail.HTML_LIMIT, unknown_fields=mail.unknown_fields("".join(design[k] for k in mail.sides(design))))
    return out


def ad_creative(ctx, m, brand=None, preview=False):
    """An ad as it goes out for a brand: its words and landing page with the brand's content filled in
    ({{account:key}}), the tagged landing page, and each image with its public address, size and placement."""
    fill = render.account_text(brand, preview)
    words = {k: render.ACCOUNT_REF.sub(fill, str(m.get(f) or "")) for k, f in (("headline", "headline"), ("primary_text", "primary_text"), ("description", "link_description"),
                                                                                   ("landing_url", "landing_url"))}
    landing = words["landing_url"]
    url = tracking.add_params(landing, utm_params(m)) if mail.valid_landing_url(landing) else ""
    urls, imgs = asset_url(ctx), []
    for i in m.get("images") or []:
        a = ctx.repo.get("ASSET", i.get("asset_id")) or {}
        if urls(i.get("asset_id")):
            imgs.append({"asset_id": i["asset_id"], "name": a.get("name"), "url": urls(i["asset_id"]), "placement": i.get("placement") or "other",
                         "placement_name": AD_PLACEMENTS.get(i.get("placement"), AD_PLACEMENTS["other"])[0], "width": a.get("width"), "height": a.get("height"),
                         "content_type": a.get("content_type"), "alt": a.get("alt") or ""})
    platform = m.get("platform") if m.get("platform") in AD_PLATFORMS else "other"
    return {**words, "platform": platform, "platform_name": AD_PLATFORMS[platform][0], "cta": m.get("cta") or "", "tracking_url": url, "utm": utm_params(m), "images": imgs}


def ad_html(ctx, m, brand=None):
    """The page's picture of an ad: each image as a feed card, with the words around it. A likeness, not any one
    platform's exact layout."""
    import html as h
    c = ad_creative(ctx, m, brand, preview=True)
    who = h.escape((brand or {}).get("name") or "Twin Health")
    logo = _logo_url(ctx, brand)
    site = h.escape(mail.landing_page(c["landing_url"]).split("/", 1)[0] or "your landing page")
    text = h.escape(c["primary_text"]).replace("\n", "<br>")
    cards = "".join(
        f'<div class="card"><div class="top">{f"""<img src="{h.escape(logo)}" alt="">""" if logo else ""}<div><b>{who}</b><span>Sponsored</span></div></div>'
        + (f'<p>{text}</p>' if text else "")
        + f'<img class="pic" src="{h.escape(i["url"])}" alt="{h.escape(i["alt"])}">'
        f'<div class="bar"><div><small>{site}</small><b>{h.escape(c["headline"]) or "Your headline"}</b><span>{h.escape(c["description"])}</span></div>'
        + (f'<a>{h.escape(c["cta"])}</a>' if c["cta"] else "") + "</div></div>"
        f'<div class="cap">{h.escape(i["placement_name"])} &middot; {i["width"]}&times;{i["height"]} &middot; {h.escape(i["name"] or "")}</div>' for i in c["images"])
    return ('<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;padding:16px;background:#f3f4f6;font-family:Helvetica,Arial,sans-serif;color:#111827}'
            '.card{max-width:420px;margin:0 auto;background:#fff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden}.top{display:flex;gap:10px;align-items:center;padding:10px 12px}'
            '.top img{height:28px;max-width:90px}.top b{display:block;font-size:13px}.top span{font-size:11px;color:#6b7280}p{margin:0;padding:0 12px 10px;font-size:14px;line-height:1.4}'
            '.pic{display:block;width:100%;height:auto}.bar{display:flex;gap:10px;align-items:center;padding:10px 12px;background:#f9fafb}.bar div{flex:1;min-width:0}'
            '.bar small{display:block;font-size:11px;color:#6b7280;text-transform:uppercase}.bar b{display:block;font-size:15px}.bar span{font-size:12px;color:#6b7280}'
            '.bar a{flex:none;font-size:13px;font-weight:bold;background:#e5e7eb;border-radius:6px;padding:8px 12px}.cap{max-width:420px;margin:6px auto 22px;font-size:11px;color:#6b7280;text-align:center}'
            '.none{max-width:420px;margin:40px auto;text-align:center;color:#6b7280;font-size:13px}</style></head><body>'
            + (cards or '<div class="none">Add an image to see the ad.</div>') + "</body></html>")


def _pdf_image(ctx, asset_id):
    a = ctx.repo.get("ASSET", asset_id) if asset_id else None
    if not a or a.get("status") != "ready" or a.get("content_type") not in ("image/png", "image/jpeg"):
        return None
    try:
        return mailpdf.load_image(ctx.assets.read(a["key"]), cache_key=a["key"])
    except Exception:  # a picture the PDF writer can't read: the piece is drawn without it
        return None


def proof_pdf(ctx, m, brand=None):
    """The mail piece's print-ready PDF for a sample person (the proof a partner or a reviewer looks at)."""
    design = mail.design_of(m)
    creative = mailpdf.creative_of(m, design)
    landing, url = m.get("landing_url"), tracking_url(m)
    values = mail.plain(mail.merge_values(mail.SAMPLE_PERSON, brand, _logo_url(ctx, brand), "", url, landing))
    images = {"front": _pdf_image(ctx, creative.get("image_asset_id")), "logo": _pdf_image(ctx, (brand or {}).get("logo_asset_id"))}
    return mailpdf.build(design, creative, values, {k: v for k, v in images.items() if v}, url or "https://www.twinhealth.com", mail.landing_page(landing) or "twinhealth.com")


def preview(ctx, body):
    """What the editor shows as it's typed, without saving anything. body: the message's fields as they are in the
    editor, with channel, id (when it's saved already), brand_id, and for a mail piece starter (the standard design
    for its type and size) or pdf (the proof, as a data: address)."""
    body = body if isinstance(body, dict) else {}
    brand = kitlib.brand(ctx, body.get("brand_id"))
    saved = ctx.repo.get("MSG", str(body.get("id"))) if body.get("id") else None
    base = {"sk": (saved or {}).get("sk") or "msg_new", "version": (saved or {}).get("version") or 1, "journey": body.get("journey", (saved or {}).get("journey")),
            "campaign_id": body.get("campaign_id", (saved or {}).get("campaign_id"))}
    if (body.get("channel") or (saved or {}).get("channel")) == "ad":
        imgs = [i for i in body.get("images") or [] if isinstance(i, dict) and ctx.repo.get("ASSET", str(i.get("asset_id") or ""))]
        m = {**base, "channel": "ad", **{k: body.get(k) for k in AD_CONTENT}, "images": imgs}
        c = ad_creative(ctx, m, brand, preview=True)
        return {"html": ad_html(ctx, m, brand), "tracking_url": c["tracking_url"], "params": c["utm"]}
    if (body.get("channel") or (saved or {}).get("channel")) == "direct_mail":
        if body.get("starter"):
            mt = body.get("mail_type") if body.get("mail_type") in mail.MAIL_TYPES else "postcard"
            return {"starter": postcards.design(mt, body.get("size") if body.get("size") in mail.POSTCARD_SIZES else "6x9")}
        m = {**base, "channel": "direct_mail", **{k: body.get(k) for k in MAIL_CONTENT}}
        if m.get("landing_url") and not mail.valid_landing_url(m["landing_url"]):
            m["landing_url"] = ""
        if body.get("pdf"):
            return {"pdf": "data:application/pdf;base64," + base64.b64encode(proof_pdf(ctx, m, brand)).decode()}
        return mail_design(ctx, m, brand, preview=True)
    if body.get("part") == "blocks":  # a content block on its own (the library's cards)
        return {"html": render.render_part("blocks", asset_url(ctx), account=brand, blocks=render.validate_blocks(body.get("blocks") or [], strict=False))}
    if body.get("part") in ("header", "footer"):
        cfg = body.get("config") if isinstance(body.get("config"), dict) else {}
        return {"html": render.render_part(body["part"], asset_url(ctx), account=brand, brand=cfg if body["part"] == "footer" else None,
                                           header_cfg=cfg if body["part"] == "header" else None)}
    lt = body.get("link_tracking") if isinstance(body.get("link_tracking"), dict) else {}
    m = {**base, "channel": "email", "subject": body.get("subject"), "preheader": body.get("preheader"), "footer": body.get("footer"),
         "html_override": body.get("html_override"), "header_id": body.get("header_id"), "footer_id": body.get("footer_id"), "link_tracking": lt,
         "blocks": render.validate_blocks(body.get("blocks") or [], strict=False)}
    tagged = []
    html = email_html(ctx, m, brand, preview=not body.get("raw"), tagged=tagged)
    return {"html": html, "tracking": {"params": utm_params(m), "links": tagged} if utm_params(m) else None}
