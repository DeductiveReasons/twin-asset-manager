"""The brand kit: headers, footers and brands, each named, with an id, and chosen per email (the Marketing Engine's
brandkit.py, with its accounts as brands).

A header (hdr_...) is what's at the top of an email:
- co-branded ("cobranded"): the brand's logo, so each partner's people see their partner's brand; with show_twin_logo,
  the Twin logo goes beside it;
- Twin Health ("twin"): only the Twin logo (logo_asset_id), the same for every brand.
A footer (ftr_...) is what's at the bottom: background, social icons, the privacy line, who sent it, and footer text
for emails that have none of their own. One header and one footer are the default, used by every email that hasn't
chosen one.

A brand (brd_...) is who a piece is rendered for: a partner's name, logo, color, landing page and its own content
({{account:key}} in an email or a mail piece, as in the Marketing Engine). An asset is previewed and sent to a
destination for one brand, or for none."""
import re

from .common import Problem, iso, new_id

KINDS = ("cobranded", "twin")
NONE = "none"  # an email's header_id or footer_id when it has taken its header or footer out
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def ensure_defaults(ctx):
    """Makes the default header and footer (and a Twin Health header) the first time."""
    t = iso(ctx.clock())
    if not ctx.repo.query("HEADER", 1):
        ctx.repo.put({"pk": "HEADER", "sk": "hdr_cobranded", "id": "hdr_cobranded", "name": "Co-branded (brand logo)", "kind": "cobranded",
                      "logo_asset_id": "", "show_twin_logo": False, "link": "", "is_default": True, "created_at": t})
        ctx.repo.put({"pk": "HEADER", "sk": "hdr_twin", "id": "hdr_twin", "name": "Twin Health logo", "kind": "twin",
                      "logo_asset_id": "", "show_twin_logo": False, "link": "", "is_default": False, "created_at": t})
    if not ctx.repo.query("FOOTER", 1):
        ctx.repo.put({"pk": "FOOTER", "sk": "ftr_default", "id": "ftr_default", "name": "Twin Health footer", "is_default": True, "created_at": t,
                      "text": "", "background": "", "social": [], "privacy_url": "", "sent_by": ""})


def _clean(r):
    return {k: v for k, v in r.items() if k not in ("pk", "sk")}


def headers(ctx):
    ensure_defaults(ctx)
    return sorted((_clean(h) for h in ctx.repo.query("HEADER")), key=lambda h: (not h.get("is_default"), h.get("created_at") or "", h["name"]))


def footers(ctx):
    ensure_defaults(ctx)
    return sorted((_clean(f) for f in ctx.repo.query("FOOTER")), key=lambda f: (not f.get("is_default"), f.get("created_at") or "", f["name"]))


def brands(ctx):
    return sorted((_clean(b) for b in ctx.repo.query("BRAND")), key=lambda b: b["name"].lower())


def brand(ctx, bid):
    """The brand a piece is rendered for (None for no brand); 400 when the id isn't one."""
    if not bid:
        return None
    b = ctx.repo.get("BRAND", bid)
    if not b:
        raise Problem(400, f"There's no brand {bid}.")
    return _clean(b)


class Kit:
    """Every header and footer, to pick each email's: header(email) and footer(email) give its own choice, or the
    default when it has none (or chose one that's since been deleted)."""

    def __init__(self, ctx):
        from .blocks import library_map
        self.library = library_map(ctx)
        self.headers = {h["id"]: h for h in headers(ctx)}
        self.footers = {f["id"]: f for f in footers(ctx)}
        self.default_header = next((h for h in self.headers.values() if h.get("is_default")), None)
        self.default_footer = next((f for f in self.footers.values() if f.get("is_default")), None)

    def resolve(self, email):
        """The email with its linked content blocks filled in from the library."""
        from .blocks import resolve
        return {**email, "blocks": resolve(email.get("blocks"), self.library)}

    def header(self, email):
        hid = str((email or {}).get("header_id") or "")
        return {"kind": "none"} if hid == NONE else self.headers.get(hid) or self.default_header

    def footer(self, email):
        fid = str((email or {}).get("footer_id") or "")
        return None if fid == NONE else self.footers.get(fid) or self.default_footer


def usage(ctx):
    """header or footer id -> the emails that chose it."""
    out = {}
    for m in ctx.repo.query("MSG"):
        for k in ("header_id", "footer_id"):
            if m.get(k):
                out.setdefault(m[k], []).append({"message_id": m["sk"], "name": m.get("name") or m.get("subject") or ""})
    return out


def listing(ctx):
    used = usage(ctx)
    n_emails = sum(1 for m in ctx.repo.query("MSG") if (m.get("channel") or "email") == "email")
    out = {"headers": headers(ctx), "footers": footers(ctx), "brands": brands(ctx)}
    for kind in ("headers", "footers"):
        chosen = sum(len(used.get(x["id"], [])) for x in out[kind])
        for x in out[kind]:
            x["used_in"] = used.get(x["id"], [])
            x["emails"] = len(x["used_in"]) + (n_emails - chosen if x.get("is_default") else 0)  # the default: every email that didn't choose
    return out


def _logo(ctx, aid):
    aid = str(aid or "").strip()
    a = ctx.repo.get("ASSET", aid) if aid else None
    if aid and not (a and a.get("status") == "ready"):
        raise Problem(400, "Choose the logo from the images.")
    return aid


def _https(v, what):
    v = str(v or "").strip()
    if v and not v.startswith("https://"):
        raise Problem(400, f"{what} must start with https://")
    return v


def _header_fields(ctx, body, partial):
    out = {}
    if not partial or "name" in body:
        out["name"] = str(body.get("name") or "").strip()[:80]
        if not out["name"]:
            raise Problem(400, "Give the header a name.")
    if not partial or "kind" in body:
        out["kind"] = body.get("kind") or "cobranded"
        if out["kind"] not in KINDS:
            raise Problem(400, "A header is cobranded (the brand's logo) or twin (the Twin logo).")
    if not partial or "logo_asset_id" in body:
        out["logo_asset_id"] = _logo(ctx, body.get("logo_asset_id"))
    if not partial or "show_twin_logo" in body:
        out["show_twin_logo"] = bool(body.get("show_twin_logo"))
    if not partial or "link" in body:
        out["link"] = _https(body.get("link"), "The logo's link")
    return out


def _footer_fields(body, partial):
    out = {}
    if not partial or "name" in body:
        out["name"] = str(body.get("name") or "").strip()[:80]
        if not out["name"]:
            raise Problem(400, "Give the footer a name.")
    if not partial or "background" in body:
        out["background"] = str(body.get("background") or "").strip()
        if out["background"] and not COLOR.match(out["background"]):
            raise Problem(400, "The background is a hex color like #ebeef4.")
    if not partial or "social" in body:
        social = []
        for s in body.get("social") or []:
            name, url, icon = str(s.get("name") or "").strip()[:40], _https(s.get("url"), "Footer links"), _https(s.get("icon"), "Footer icons")
            if name and icon:
                social.append({"name": name, "url": url, "icon": icon})
        out["social"] = social[:6]
    if not partial or "privacy_url" in body:
        out["privacy_url"] = _https(body.get("privacy_url"), "The privacy policy link")
    if not partial or "sent_by" in body:
        out["sent_by"] = str(body.get("sent_by") or "").strip()[:300]
    if not partial or "text" in body:
        out["text"] = str(body.get("text") or "").strip()[:500]
    return out


def _brand_fields(ctx, body, partial):
    out = {}
    if not partial or "name" in body:
        out["name"] = str(body.get("name") or "").strip()[:80]
        if not out["name"]:
            raise Problem(400, "Give the brand a name.")
    if not partial or "brand_color" in body:
        out["brand_color"] = str(body.get("brand_color") or "").strip()
        if out["brand_color"] and not COLOR.match(out["brand_color"]):
            raise Problem(400, "The brand color is a hex color like #4f46e5.")
    if not partial or "logo_asset_id" in body:
        out["logo_asset_id"] = _logo(ctx, body.get("logo_asset_id"))
    if not partial or "footer" in body:
        out["footer"] = str(body.get("footer") or "").strip()[:500]
    if not partial or "content" in body:
        content = body.get("content") or {}
        if not isinstance(content, dict):
            raise Problem(400, "A brand's content is {key: words}.")
        clean = {}
        for k, v in list(content.items())[:40]:
            k = str(k).strip().lower()
            if not KEY.match(k):
                raise Problem(400, f"'{k}' isn't a content key: lower-case letters, numbers and _ (like landing_page_url).")
            if str(v or "").strip():
                clean[k] = str(v).strip()[:1000]
        out["content"] = clean
    if not partial or "tags" in body:
        from .images import clean_tags
        out["tags"] = clean_tags(body.get("tags"))
    return out


TABLES = {"header": ("HEADER", "hdr"), "footer": ("FOOTER", "ftr"), "brand": ("BRAND", "brd")}


def _table(kind):
    if kind not in TABLES:
        raise Problem(404, "That's a header, a footer or a brand.")
    return TABLES[kind]


def _check(ctx, kind, body, partial):
    return _header_fields(ctx, body, partial) if kind == "header" else _footer_fields(body, partial) if kind == "footer" else _brand_fields(ctx, body, partial)


def create(ctx, kind, body):
    pk, prefix = _table(kind)
    ensure_defaults(ctx)
    fields = _check(ctx, kind, body, False)
    xid = new_id(prefix)
    ctx.repo.put({"pk": pk, "sk": xid, "id": xid, **fields, **({} if kind == "brand" else {"is_default": False}), "created_at": iso(ctx.clock()), "created_by": ctx.user})
    if kind != "brand" and body.get("is_default"):
        make_default(ctx, kind, xid)
    return _clean(ctx.repo.get(pk, xid))


def update(ctx, kind, xid, body):
    pk, _ = _table(kind)
    if not ctx.repo.get(pk, xid):
        raise Problem(404, f"No such {kind}.")
    fields = _check(ctx, kind, body, True)
    fields["updated_at"] = iso(ctx.clock())
    ctx.repo.update(pk, xid, fields)
    if kind != "brand" and body.get("is_default"):
        make_default(ctx, kind, xid)
    return _clean(ctx.repo.get(pk, xid))


def make_default(ctx, kind, xid):
    pk, _ = _table(kind)
    for r in ctx.repo.query(pk):
        if bool(r.get("is_default")) != (r["sk"] == xid):
            ctx.repo.update(pk, r["sk"], {"is_default": r["sk"] == xid})


def delete(ctx, kind, xid):
    pk, _ = _table(kind)
    r = ctx.repo.get(pk, xid)
    if not r:
        raise Problem(404, f"No such {kind}.")
    if r.get("is_default"):
        raise Problem(409, f"This is the default {kind}. Make another one the default first.")
    used = usage(ctx).get(xid) if kind != "brand" else None
    if used:
        names = ", ".join(u["name"] for u in used[:5])
        raise Problem(409, f"{len(used)} email{'s' if len(used) > 1 else ''} use this {kind} ({names}). Choose another one for them first.")
    ctx.repo.delete(pk, xid)
    return {"deleted": xid}


def check_choice(ctx, body):
    """An email's header_id and footer_id: one that exists, empty for the default, or none (taken out)."""
    out = {}
    for key, pk, what in (("header_id", "HEADER", "header"), ("footer_id", "FOOTER", "footer")):
        if key in body:
            v = str(body.get(key) or "").strip()
            if v and v != NONE and not ctx.repo.get(pk, v):
                raise Problem(400, f"There's no {what} {v}. Choose one from the brand kit.")
            out[key] = v
    return out
