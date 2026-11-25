"""Content blocks, the Marketing Engine's way (its contentblocks.py), with two kinds of id:

- content_block_id, cb_...: a reusable content block in the library, not tied to any email: a name, tags and one
  block's content (an image, heading, text, button...). Any number of emails can use it; changing it in the library
  changes every email that uses it.
- block_id, blk_...: one block's place in one email, linked to a content block.

Every block in every email comes from the library. Saving an email links each block to the library block with exactly
its content, or adds one (named from what it says); a block added that way that no email uses any more is taken out
again. A block keeps its id when the email is edited, so a block's history is one id.

Links. A button (or an image with a link) is one content block wherever it's used, even when each email tracks it
with its own ending (?lid=welcome-1): the library keeps the link without it, and each email's block keeps its own
ending (link_suffix), put back on when it's shown or sent.

Subject lines and preheaders are content blocks too (types subject and preheader, LINES): each distinct line is one
library block, and an email's line is the block with exactly its words. Changing a line in the library changes it in
every email that has it."""
import hashlib
import json
import re

from .common import Problem, iso, new_id
from .images import asset_url, clean_tags
from .render import validate_blocks

ID = re.compile(r"^blk_[0-9a-z]{6,32}$")
LINES = ("subject", "preheader")
CONTENT = ("type", "text", "level", "align", "size", "url", "color", "asset_id", "alt", "link", "width", "height")
LINK_FIELD = {"button": "url", "image": "link"}


def with_ids(blocks, fresh=False):
    """The blocks with an id each: their own when it's valid and not used twice, else a new one (all new: fresh)."""
    seen, out = set(), []
    for b in blocks or []:
        bid = b.get("id") if isinstance(b, dict) else None
        if fresh or not (isinstance(bid, str) and ID.match(bid)) or bid in seen:
            bid = new_id("blk")
        seen.add(bid)
        out.append({**b, "id": bid})
    return out


def content_hash(b):
    """The same for blocks that show the same thing: the same text, the same image, the same button to the same page."""
    t = b.get("type")
    if t == "image":
        key = b.get("asset_id") or ""
    elif t == "button":
        key = f"{str(b.get('text') or '').strip().lower()}|{split_link(b.get('url'))[0].strip().lower()}"
    elif t in ("heading", "text") + LINES:
        key = re.sub(r"\s+", " ", str(b.get("text") or "")).strip().lower()
    else:
        key = ""
    return hashlib.sha1(f"{t}:{key}".encode()).hexdigest()[:16]


def label(b):
    """A short line saying what the block is."""
    t = b.get("type")
    if t in ("heading", "text") + LINES:
        s = re.sub(r"\s+", " ", re.sub(r"\*\*", "", str(b.get("text") or ""))).strip()
        return s[:140] + ("…" if len(s) > 140 else "")
    if t == "button":
        return str(b.get("text") or "Button")
    if t == "image":
        return str(b.get("alt") or "Image")
    if t == "spacer":
        return f"{b.get('height') or 24}px space"
    return "Divider"


def line_block(t, text):
    return {"type": t, "text": text}


def lines_of(m):
    """An email's subject line and preheader: (type, words), the ones it has."""
    for t in LINES:
        text = str(m.get(t) or "").strip()
        if text:
            yield t, text


def _content(b):
    return {k: b[k] for k in CONTENT if k in b}


def library_map(ctx):
    """content_block_id -> its library record."""
    return {r["sk"]: r for r in ctx.repo.query("CBLOCK")}


def split_link(url):
    """(the link, its ending): https://x.example/join?lid=3 -> (https://x.example/join, ?lid=3)."""
    u = str(url or "")
    cut = [i for i in (u.find("?"), u.find("#")) if i >= 0]
    return (u[:min(cut)], u[min(cut):]) if cut else (u, "")


def join_link(base, suffix):
    if not suffix:
        return base
    if suffix.startswith("?") and "?" in base:
        return f"{base}&{suffix[1:]}"
    return base + suffix


def _shared(b):
    """What the library keeps for a block written in an email: its content, its link without this email's ending."""
    c = _content(b)
    f = LINK_FIELD.get(c.get("type"))
    if f and c.get(f):
        c[f] = split_link(c[f])[0]
    return c


def _suffix(b):
    f = LINK_FIELD.get(b.get("type"))
    return split_link(b.get(f))[1] if f else ""


def _shown(r, b):
    """A library block's content as one email shows it: with that email's link ending."""
    c = _content(r["block"])
    f = LINK_FIELD.get(c.get("type"))
    if f and b.get("link_suffix"):
        c[f] = join_link(c.get(f) or "", b["link_suffix"])
    return c


def resolve(blocks, lib):
    """The blocks as they're shown and sent: a linked block's content from the library, with its own link ending (it
    keeps its own id, and its own content if its library block has been deleted)."""
    out = []
    for b in blocks or []:
        r = lib.get(b.get("content_block_id")) if b.get("content_block_id") else None
        out.append({**_shown(r, b), "id": b.get("id"), "content_block_id": r["sk"], "content_block_name": r.get("name"),
                    **({"link_suffix": b["link_suffix"]} if b.get("link_suffix") else {})} if r else b)
    return out


def exact_key(b):
    """The same for blocks with exactly the same content (fields left empty don't count)."""
    c = {k: v for k, v in _content(b).items() if v not in ("", None) or k == "type"}
    return json.dumps(c, sort_keys=True, default=str)


def auto_name(b):
    return f"{str(b.get('type') or 'block').capitalize()}: {label(b)[:70]}"


def _by_content(lib):
    """content -> its content block: one a person made or named first, then the oldest."""
    out = {}
    for r in sorted(lib.values(), key=lambda r: (bool(r.get("auto")), r.get("created_at") or "")):
        out.setdefault(exact_key(r.get("block") or {}), r["sk"])
    return out


def _library_block(ctx, lib, by_content, content, tags=()):
    """The content block with exactly this content, added if there's none."""
    key = exact_key(content)
    if key in by_content:
        return by_content[key]
    cb = new_id("cb")
    t = iso(ctx.clock())
    rec = {"pk": "CBLOCK", "sk": cb, "id": cb, "name": auto_name(content), "block": content, "tags": clean_tags(tags), "version": 1,
           "auto": True, "created_at": t, "created_by": ctx.user, "updated_at": t}
    ctx.repo.put(rec)
    lib[cb] = rec
    by_content[key] = cb
    return cb


def link_check(ctx, blocks, lib=None):
    """On save: every block comes from the library. A linked block must link to a content block that exists, and
    keeps a copy of its content (what it says if the library block is ever deleted); any other block is linked to
    the library block with exactly its content, or one is added for it."""
    lib = lib if lib is not None else library_map(ctx)
    by_content = _by_content(lib)
    out = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        b = {k: v for k, v in b.items() if k != "content_block_name"}  # the editor shows it; it's not saved
        cb = b.get("content_block_id")
        if cb and cb not in lib:
            raise Problem(400, f"There's no content block {cb} in the library. Choose another one, or change it in this email only.")
        if not cb:
            validate_blocks([b])
            b = {k: v for k, v in b.items() if k != "link_suffix"}
            b["link_suffix"] = _suffix(b)
            cb = _library_block(ctx, lib, by_content, _shared(b))
        out.append({**{k: v for k, v in b.items() if k != "link_suffix"}, **_shown(lib[cb], b), "content_block_id": cb,
                    **({"link_suffix": b["link_suffix"]} if b.get("link_suffix") else {})})
    return out


def link_lines(ctx, m):
    """An email's subject line and preheader each have their library block (added if there's none)."""
    lib = library_map(ctx)
    by_content = _by_content(lib)
    for t, text in lines_of(m):
        _library_block(ctx, lib, by_content, line_block(t, text))


def _emails(ctx):
    return [m for m in ctx.repo.query("MSG") if (m.get("channel") or "email") == "email"]


def usage(ctx):
    """content_block_id -> the emails that use it: [{message_id, name, subject, block_id}]."""
    lib = library_map(ctx)
    by_content = _by_content(lib)
    out = {}
    for m in _emails(ctx):
        where = {"message_id": m["sk"], "name": m.get("name") or "", "subject": m.get("subject") or "", "status": m.get("status")}
        for b in m.get("blocks") or []:
            if b.get("content_block_id") in lib:
                out.setdefault(b["content_block_id"], []).append({**where, "block_id": b.get("id")})
        for t, text in lines_of(m):
            cb = by_content.get(exact_key(line_block(t, text)))
            if cb:
                out.setdefault(cb, []).append({**where, "block_id": f"{m['sk']}-{t}"})
    return out


def prune(ctx):
    """Takes out of the library the blocks it added itself (never named or changed by a person) that no email uses."""
    used = set(usage(ctx))
    gone = [r["sk"] for r in ctx.repo.query("CBLOCK") if r.get("auto") and r["sk"] not in used]
    for cb in gone:
        ctx.repo.delete("CBLOCK", cb)
    return len(gone)


def _fields(body, partial):
    out = {}
    if not partial or "name" in body:
        out["name"] = str(body.get("name") or "").strip()[:120]
        if not out["name"]:
            raise Problem(400, "Give the content block a name.")
    if not partial or "block" in body:
        b = body.get("block")
        if not isinstance(b, dict):
            raise Problem(400, "block is the content: {type, text, url, asset_id...}")
        b = _content(b)
        if b.get("type") in LINES:  # a subject line or preheader: its words, nothing else
            text = re.sub(r"\s+", " ", str(b.get("text") or "")).strip()[:200]
            if not text:
                raise Problem(400, f"Write the {'subject line' if b['type'] == 'subject' else 'preheader'}.")
            b = line_block(b["type"], text)
        else:
            validate_blocks([b])
        out["block"] = b
    if not partial or "tags" in body:
        out["tags"] = clean_tags(body.get("tags"))
    return out


def _no_twin(ctx, block, cb=None):
    """One content block per content: refuses content another content block already has."""
    key = exact_key(block)
    twin = next((r for r in ctx.repo.query("CBLOCK") if r["sk"] != cb and exact_key(r.get("block") or {}) == key), None)
    if twin:
        raise Problem(409, f"The content block \"{twin.get('name')}\" ({twin['sk']}) already has exactly this content. Use that one instead.")


def create(ctx, body):
    fields = _fields(body, False)
    _no_twin(ctx, fields["block"])
    cb = new_id("cb")
    t = iso(ctx.clock())
    ctx.repo.put({"pk": "CBLOCK", "sk": cb, "id": cb, **fields, "version": 1, "created_at": t, "created_by": ctx.user, "updated_at": t})
    return out(ctx, ctx.repo.get("CBLOCK", cb))


def update(ctx, cb, body):
    r = ctx.repo.get("CBLOCK", cb)
    if not r:
        raise Problem(404, "No such content block.")
    fields = _fields(body, True)
    old = r.get("block") or {}
    if "block" in fields and fields["block"] != old:
        _no_twin(ctx, fields["block"], cb)
        fields["version"] = int(r.get("version") or 1) + 1
        if old.get("type") in LINES:
            if fields["block"].get("type") != old["type"]:
                raise Problem(400, "A subject line stays a subject line, and a preheader a preheader.")
            _reword_line(ctx, old["type"], old.get("text"), fields["block"]["text"])  # every email that has it says the new words
    fields.update(auto=False, updated_at=iso(ctx.clock()), updated_by=ctx.user)
    ctx.repo.update("CBLOCK", cb, fields)
    if "block" in fields and fields["block"] != old:
        _touch_users(ctx, cb)
    return out(ctx, ctx.repo.get("CBLOCK", cb))


def _reword_line(ctx, t, old, new):
    for m in _emails(ctx):
        if str(m.get(t) or "").strip() == old:
            from .delivery import pipeline
            from .messages import bump
            bump(ctx, m, {t: new}, f"The {'subject line' if t == 'subject' else 'preheader'} changed in the library")
            pipeline(ctx, m["sk"], "Its content block changed")


def _touch_users(ctx, cb):
    """A content block changed: every email that uses it is a new version (what it sends changed), so a destination
    that has the old one shows as out of date."""
    from .delivery import pipeline, sync
    from .messages import bump
    for m in _emails(ctx):
        if any(b.get("content_block_id") == cb for b in m.get("blocks") or []):
            bump(ctx, m, {}, f"Content block {cb} changed in the library")
            pipeline(ctx, m["sk"], "Its content block changed")
    sync(ctx, "content_block", cb, "Edited")  # wherever it's kept in sync and no email took it along


def delete(ctx, cb):
    r = ctx.repo.get("CBLOCK", cb)
    if not r:
        raise Problem(404, "No such content block.")
    used = usage(ctx).get(cb) or []
    if used:
        names = ", ".join(u["name"] or u["subject"] for u in used[:5])
        raise Problem(409, f"{len(used)} email{'s' if len(used) > 1 else ''} use this content block ({names}). Unlink it there first.")
    ctx.repo.delete("CBLOCK", cb)
    return {"deleted": cb}


def out(ctx, r, used=None, urls=None):
    urls = urls or asset_url(ctx)
    b = r.get("block") or {}
    used = used if used is not None else usage(ctx).get(r["sk"], [])
    return {"content_block_id": r["sk"], "name": r.get("name"), "block": b, "block_type": b.get("type"), "label": label(b),
            "image_url": urls(b.get("asset_id")) if b.get("type") == "image" else None, "content_hash": content_hash(b), "tags": r.get("tags") or [],
            "version": int(r.get("version") or 1), "auto": bool(r.get("auto")), "created_at": r.get("created_at"), "created_by": r.get("created_by"),
            "updated_at": r.get("updated_at"), "emails": len({u["message_id"] for u in used}), "used_in": used}


def get(ctx, cb):
    r = ctx.repo.get("CBLOCK", cb)
    if not r:
        raise Problem(404, "No such content block.")
    return out(ctx, r)


def list_library(ctx, search="", block_type="", tag=""):
    urls, used = asset_url(ctx), usage(ctx)
    items = [out(ctx, r, used.get(r["sk"], []), urls) for r in ctx.repo.query("CBLOCK")]
    if block_type:
        items = [x for x in items if x["block_type"] == block_type]
    if tag:
        items = [x for x in items if tag.lower() in x["tags"]]
    if search:
        q = search.lower().strip()
        items = [x for x in items if q in " ".join(str(v) for v in (x["content_block_id"], x["name"], x["label"], " ".join(x["tags"]),
                                                                   x["block"].get("url"), x["block"].get("asset_id"))).lower()]
    return sorted(items, key=lambda x: x.get("updated_at") or "", reverse=True)


def html(ctx, cb, brand=None):
    """One content block as HTML on its own (what a destination gets for it): the row an email would show."""
    from .render import row
    r = ctx.repo.get("CBLOCK", cb)
    if not r:
        raise Problem(404, "No such content block.")
    b = r.get("block") or {}
    if b.get("type") in LINES:
        return str(b.get("text") or "")
    return ('<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;font-family:Helvetica,Arial,sans-serif">'
            + row(b, asset_url(ctx), (brand or {}).get("brand_color") or None) + "</table>")
