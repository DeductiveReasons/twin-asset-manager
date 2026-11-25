"""Images: the pictures emails, mail pieces, headers and brands are built from (the Marketing Engine's dam.py).

Uploading is two calls, so a file never passes through the API: start_upload records the image and returns a short-
lived form that lets the browser put that one file straight into the asset bucket; finish_upload checks the file
arrived, reads its size and pixel dimensions, and marks it ready. Ready images are public at a fixed address
(<site>/assets/ast_.../name.png), which is what every email and partner uses. Each has an id (ast_...) and tags. An
image something uses can't be deleted."""
import re
import struct

from .common import Problem, iso, new_id
from .render import assets_used

TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
MAX_BYTES = 5 * 1024 * 1024  # mail clients and inboxes struggle with anything bigger


def _key(asset_id, filename):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-.")[:80] or "image"
    return f"assets/{asset_id}/{safe}"


def clean_tags(tags):
    """Tags as they're kept everywhere: lower case, trimmed, no doubles, at most 20."""
    if isinstance(tags, str):
        tags = tags.split(",")
    return sorted({str(t).strip().lower()[:40] for t in tags or [] if t and str(t).strip()})[:20]


def public(ctx, a):
    a = {k: v for k, v in a.items() if k not in ("pk", "sk")}
    a["url"] = ctx.assets.url(a["key"]) if a.get("status") == "ready" else None
    return a


def asset_url(ctx):
    """For the renderer: image id -> public URL (None if it's missing or not ready)."""
    cache = {}

    def url(asset_id):
        if not asset_id:
            return None
        if asset_id not in cache:
            a = ctx.repo.get("ASSET", asset_id)
            cache[asset_id] = ctx.assets.url(a["key"]) if a and a.get("status") == "ready" else None
        return cache[asset_id]
    return url


def get(ctx, asset_id):
    a = ctx.repo.get("ASSET", asset_id)
    if not a or a.get("status") != "ready":
        raise Problem(404, "No such image.")
    return dict(public(ctx, a), used_in=usage_map(ctx).get(asset_id, []))


def list_images(ctx, search="", tag=""):
    items = [a for a in ctx.repo.query("ASSET") if a.get("status") == "ready"]
    if search:
        s = search.lower()
        items = [a for a in items if s in a["name"].lower() or s in a["sk"].lower() or any(s in t for t in a.get("tags", []))]
    if tag:
        items = [a for a in items if tag.lower() in a.get("tags", [])]
    usage = usage_map(ctx)
    out = [dict(public(ctx, a), used_in=usage.get(a["sk"], [])) for a in items]
    return sorted(out, key=lambda a: a["uploaded_at"], reverse=True)


def start_upload(ctx, body):
    filename = str(body.get("filename") or "").strip()
    ctype = str(body.get("content_type") or "").lower()
    size = int(body.get("size") or 0)
    if ctype not in TYPES:
        raise Problem(400, "Images must be PNG, JPEG, GIF or WebP (mail clients don't show SVG).")
    if not 0 < size <= MAX_BYTES:
        raise Problem(400, f"Images must be under {MAX_BYTES // 1024 // 1024} MB.")
    aid = new_id("ast")
    key = _key(aid, filename or f"image.{TYPES[ctype]}")
    name = str(body.get("name") or re.sub(r"\.\w+$", "", filename) or aid)[:120]
    ctx.repo.put({"pk": "ASSET", "sk": aid, "id": aid, "name": name, "key": key, "content_type": ctype, "size": size,
                  "tags": clean_tags(body.get("tags")), "alt": str(body.get("alt") or "")[:200], "status": "pending",
                  "uploaded_at": iso(ctx.clock()), "uploaded_by": ctx.user})
    return {"asset_id": aid, "upload": ctx.assets.upload_form(key, ctype, MAX_BYTES)}


def finish_upload(ctx, asset_id):
    a = ctx.repo.get("ASSET", asset_id)
    if not a:
        raise Problem(404, "No such image.")
    head = ctx.assets.head(a["key"])
    if not head:
        raise Problem(409, "The file hasn't arrived yet. Upload it first, then finish.")
    w, h = dimensions(ctx.assets.read_start(a["key"]))
    if w is None:
        ctx.assets.delete(a["key"])
        ctx.repo.delete("ASSET", asset_id)
        raise Problem(400, "That file isn't a readable PNG, JPEG, GIF or WebP image.")
    ctx.repo.update("ASSET", asset_id, {"status": "ready", "size": head["size"], "width": w, "height": h})
    return public(ctx, ctx.repo.get("ASSET", asset_id))


def add(ctx, name, data, content_type="image/png", tags=(), alt=""):
    """An image from bytes already in hand (the sample assets): the same record an upload makes."""
    aid = new_id("ast")
    key = _key(aid, f"{name}.{TYPES[content_type]}")
    ctx.assets.put(key, data, content_type)
    w, h = dimensions(data[:65536])
    ctx.repo.put({"pk": "ASSET", "sk": aid, "id": aid, "name": name, "key": key, "content_type": content_type, "size": len(data), "width": w, "height": h,
                  "tags": clean_tags(tags), "alt": alt, "status": "ready", "uploaded_at": iso(ctx.clock()), "uploaded_by": ctx.user})
    return aid


def update(ctx, asset_id, body):
    a = ctx.repo.get("ASSET", asset_id)
    if not a:
        raise Problem(404, "No such image.")
    fields = {}
    if "name" in body:
        fields["name"] = str(body["name"]).strip()[:120] or a["name"]
    if "tags" in body:
        fields["tags"] = clean_tags(body["tags"])
    if "alt" in body:
        fields["alt"] = str(body["alt"])[:200]
    ctx.repo.update("ASSET", asset_id, fields)
    return get(ctx, asset_id)


def delete(ctx, asset_id):
    a = ctx.repo.get("ASSET", asset_id)
    if not a:
        raise Problem(404, "No such image.")
    from .blocks import prune
    prune(ctx)  # a library block no email uses any more doesn't hold the image
    used = usage_map(ctx).get(asset_id)
    if used:
        names = ", ".join(u["name"] for u in used[:5])
        raise Problem(409, f"This image is used in {len(used)} place{'s' if len(used) > 1 else ''} ({names}). Take it out of them first.")
    ctx.assets.delete(a["key"])
    ctx.repo.delete("ASSET", asset_id)
    return {"deleted": asset_id}


def usage_map(ctx):
    """image id -> where it's used: [{kind, id, name}] (emails, mail pieces, content blocks, headers, brands)."""
    out = {}

    def add_use(aid, kind, xid, name):
        if aid:
            out.setdefault(aid, []).append({"kind": kind, "id": xid, "name": name})
    for m in ctx.repo.query("MSG"):
        name = m.get("name") or m.get("subject") or m["sk"]
        if m.get("channel") == "direct_mail":
            add_use((m.get("creative") or {}).get("image_asset_id"), "direct mail", m["sk"], name)
        elif m.get("channel") == "ad":
            for i in m.get("images") or []:
                add_use(i.get("asset_id"), "ad", m["sk"], name)
        else:
            for aid in assets_used(m):
                add_use(aid, "email", m["sk"], name)
    for c in ctx.repo.query("CBLOCK"):
        if not c.get("auto"):  # one the library added for an email's block: that email already counts
            add_use((c.get("block") or {}).get("asset_id"), "content block", c["sk"], c.get("name"))
    for h in ctx.repo.query("HEADER"):
        add_use(h.get("logo_asset_id"), "header", h["sk"], h.get("name"))
    for b in ctx.repo.query("BRAND"):
        add_use(b.get("logo_asset_id"), "brand", b["sk"], b.get("name"))
    return out


def dimensions(head):
    """Width and height from the first bytes of a PNG, GIF, JPEG or WebP; (None, None) if it isn't one."""
    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
        if head[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", head[6:10])
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            chunk = head[12:16]
            if chunk == b"VP8X":
                return 1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little")
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", head[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = int.from_bytes(head[21:25], "little")
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if head[:2] == b"\xff\xd8":
            i = 2
            while i < len(head) - 9:
                if head[i] != 0xFF:
                    i += 1
                    continue
                marker = head[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", head[i + 5:i + 9])
                    return w, h
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                i += 2 + struct.unpack(">H", head[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        pass
    return None, None
