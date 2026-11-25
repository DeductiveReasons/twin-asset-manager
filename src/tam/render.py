"""Turns an email's blocks into the HTML Braze sends.

An email is a list of blocks: image (an asset from the asset manager, with alt text and an optional link), heading,
text, button, divider and spacer. The layout is a 600px table that works in every mail client, with an unsubscribe
footer. Text may hold Braze Liquid ({{${first_name} | default: 'there'}}); Braze fills it in at send time, and the
preview fills it with a sample person. An email can instead carry its own complete HTML (html_override).

Accounts. Rendered for a person in an account, the email gets the account's logo at the top, its brand color on
buttons left on "brand color", its footer when the email has none, and its content for {{account:key}} (in text and in
links: a button to {{account:landing_page_url}}?lid=... goes to each account's own page). The logo links to the
account's landing_page_url when it has one.

Text can be small print (size "small": footnotes, disclaimers), and an image can be shown at a set width in pixels
(a signature, an icon) instead of full width or with margins.

Link tracking (tracking.py): with it on, the email's http(s) links get UTM tags and the send's ids."""
import html
import re

from .common import Problem
from .tracking import tag_links

BLOCK_TYPES = ("image", "heading", "text", "button", "divider", "spacer")
SAMPLE = {"first_name": "Alex", "last_name": "Rivera", "email": "alex@example.com", "city": "Minneapolis"}
LIQUID = re.compile(r"\{\{\s*\$\{(\w+)\}\s*(?:\|\s*default:\s*['\"]([^'\"]*)['\"])?\s*\}\}")
ASSET_REF = re.compile(r"\{\{\s*asset:([\w-]+)\s*\}\}")  # in html_override: {{asset:ast_...}} becomes the image URL
ACCOUNT_REF = re.compile(r"\{\{\s*account:(\w+)\s*\}\}")  # {{account:key}}: the account's content (or its name)
DEFAULT_COLOR = "#4f46e5"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{title}</title></head>
<body style="margin:0;padding:0;background:{bg};font-family:Helvetica,Arial,sans-serif;color:#111827">
<span style="display:none;max-height:0;overflow:hidden;opacity:0">{preheader}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{bg}"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:#ffffff;border-radius:14px;overflow:hidden">
{header}{rows}
{footer}
</table></td></tr></table></body></html>"""
UNSUBSCRIBE = "{{${unsubscribe_url}}}"


def footer_rows(text, brand, own):
    """The footer. With a brand (SETTINGS / brand): social icons, then (own=True) unsubscribe, the privacy line and who
    sent it, as in Twin's 2025_Footer_v2; with own=False the sender (the Braze template) adds those three itself.
    Without a brand: the footer text and an unsubscribe link (own=True) or nothing (own=False)."""
    brand = brand or {}
    if not (brand.get("social") or brand.get("sent_by")):
        if not own:
            return ""
        return (f'<tr><td style="padding:20px 32px 28px;font-size:12px;line-height:1.5;color:#6b7280;border-top:1px solid #f3f4f6">'
                f'{text}<br><a href="{UNSUBSCRIBE}" style="color:#6b7280">Unsubscribe</a></td></tr>')
    icons = "".join(
        f'<td style="padding:0 0 0 {0 if i == 0 else 15}px">' + (f'<a href="{_esc(s["url"])}" target="_blank">' if s.get("url") else "")
        + f'<img src="{_esc(s["icon"])}" width="32" alt="{_esc(s["name"])}" style="display:block;height:auto;border:0">' + ("</a>" if s.get("url") else "") + "</td>"
        for i, s in enumerate(brand.get("social") or []))
    parts = [f'<table role="presentation" align="center" border="0" cellpadding="0" cellspacing="0" style="margin:0 auto 10px"><tr>{icons}</tr></table>'] if icons else []
    if text:
        parts.append(f'<p style="margin:0 0 8px">{text}</p>')
    if own:
        link = 'style="text-decoration:underline;color:#999"'
        parts.append(f'<p style="margin:0 0 8px"><a href="{UNSUBSCRIBE}" {link}>Unsubscribe</a></p>')
        policy = f'<a href="{_esc(brand["privacy_url"])}" {link}>view our policy</a>' if brand.get("privacy_url") else "view our policy"
        parts.append(f'<p style="margin:0 0 8px">We respect your right to privacy - {policy}</p>')
        if brand.get("sent_by"):
            parts.append(f'<p style="margin:0 0 10px">This email was sent by:<br>{_esc(brand["sent_by"])}</p>')
    return (f'<tr><td style="padding:10px 30px 18px;font-family:Arial,sans-serif;font-size:14px;line-height:1.4;color:#999;text-align:center">'
            + "".join(parts) + "</td></tr>")


def _esc(s):
    return html.escape(str(s or ""), quote=True)


ANY_LIQUID = re.compile(r"(\{\{.*?\}\}|\{%.*?%\})", re.S)


def _text(s):
    """Plain text with line breaks and **bold**. Liquid tags are kept exactly as written (escaping the quotes in
    default: 'there' would break them)."""
    parts = ANY_LIQUID.split(str(s or ""))
    out = "".join(p if i % 2 else _esc(p) for i, p in enumerate(parts)).replace("\n", "<br>")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)


def validate_blocks(blocks, strict=True):
    """strict (saving) also refuses an image with no image chosen; the preview shows a placeholder for it."""
    if not isinstance(blocks, list):
        raise Problem(400, "blocks must be a list")
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES:
            raise Problem(400, f"each block needs a type: one of {', '.join(BLOCK_TYPES)}")
        if strict and b["type"] == "button" and not re.match(r"^(https?://\S+|\{\{.+)$", str(b.get("url", "")).strip()):
            raise Problem(400, "Every button needs a link starting with https://")
        if strict and b["type"] == "image" and not b.get("asset_id"):
            raise Problem(400, "Choose an image for every image block (or remove the block).")
    return blocks


def account_text(account, preview):
    """{{account:key}} -> the account's content for key ({{account:name}} is its name)."""
    content = {**((account or {}).get("content") or {}), **({"name": account["name"]} if account else {})}

    def fill(m):
        if m.group(1) in content:
            return str(content[m.group(1)])
        return f"[account:{m.group(1)}]" if preview else ""
    return fill


def _logo(url, alt, max_w=300):
    return (f'<img src="{_esc(url)}" alt="{_esc(alt)}" height="40" '
            f'style="display:block;height:40px;width:auto;max-width:{max_w}px;border:0">')


def header(account, asset_url, cfg=None):
    """The top of the email (brandkit.py). Co-branded (cfg None, or kind cobranded): the account's logo and brand
    color (with show_twin_logo, the Twin logo beside it). Twin Health (kind twin): the Twin logo only, for everyone."""
    cfg = cfg or {}
    if cfg.get("kind") == "none":  # the email took its header out
        return ""
    link = ((account or {}).get("content") or {}).get("landing_page_url") or cfg.get("link") or ""
    wrap = (lambda img: f'<a href="{_esc(link.strip())}">{img}</a>') if link.strip() else (lambda img: img)  # noqa: E731
    twin = asset_url(cfg.get("logo_asset_id")) if cfg.get("logo_asset_id") else None
    if cfg.get("kind") == "twin":
        if not twin:
            return ""
        return f'<tr><td align="center" style="padding:20px 32px 12px">{wrap(_logo(twin, "Twin Health"))}</td></tr>\n'
    if not account:
        return ""
    brand = account.get("brand_color") or ""
    top = f"border-top:5px solid {brand};" if brand else ""
    logo = asset_url(account.get("logo_asset_id")) if account.get("logo_asset_id") else None
    if not logo:
        return f'<tr><td style="{top}font-size:0;line-height:0;height:5px">&nbsp;</td></tr>\n' if top else ""
    if cfg.get("show_twin_logo") and twin and account.get("logo_asset_id") != cfg.get("logo_asset_id"):
        both = (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 auto"><tr>'
                f'<td style="padding-right:16px">{_logo(twin, "Twin Health", 200)}</td>'
                f'<td style="border-left:1px solid #e5e7eb;padding-left:16px">{_logo(logo, account.get("name"), 200)}</td></tr></table>')
        return f'<tr><td align="center" style="{top}padding:20px 32px 12px">{wrap(both)}</td></tr>\n'
    return f'<tr><td align="center" style="{top}padding:20px 32px 12px">{wrap(_logo(logo, account.get("name")))}</td></tr>\n'


def row(b, asset_url, brand=None):
    t = b["type"]
    align = b.get("align") if b.get("align") in ("left", "center", "right") else ("center" if t in ("image", "button") else "left")
    if t == "image":
        url = asset_url(b.get("asset_id"))
        if not url:
            return '<tr><td style="padding:16px 32px;color:#9ca3af;font-size:13px;text-align:center">[image missing from the asset manager]</td></tr>'
        if str(b.get("width", "")).isdigit():  # a set width: a signature, an icon
            w = max(16, min(536, int(b["width"])))
            img = f'<img src="{_esc(url)}" alt="{_esc(b.get("alt"))}" width="{w}" style="display:block;width:{w}px;max-width:100%;height:auto;border:0">'
            if b.get("link"):
                img = f'<a href="{_esc(b["link"])}">{img}</a>'
            return f'<tr><td align="{b.get("align") or "left"}" style="padding:8px 32px">{img}</td></tr>'
        full = b.get("width", "full") == "full"
        img = (f'<img src="{_esc(url)}" alt="{_esc(b.get("alt"))}" width="{600 if full else 536}" '
               f'style="display:block;width:100%;max-width:{600 if full else 536}px;height:auto;border:0{";border-radius:10px" if not full else ""}">')
        if b.get("link"):
            img = f'<a href="{_esc(b["link"])}">{img}</a>'
        return f'<tr><td align="{align}" style="padding:{"0" if full else "16px 32px"}">{img}</td></tr>'
    if t == "heading":
        size = {"1": 28, "2": 22, "3": 18}.get(str(b.get("level", 1)), 28)
        return f'<tr><td style="padding:24px 32px 4px;text-align:{align}"><h1 style="margin:0;font-size:{size}px;line-height:1.25;color:#111827">{_text(b.get("text"))}</h1></td></tr>'
    if t == "text":
        if b.get("size") == "small":  # footnotes, eligibility statements: centered small print, as in the brand footer
            if not str(b.get("text") or "").strip():
                return ""
            return f'<tr><td style="padding:6px 60px;font-family:Arial,sans-serif;font-size:11px;line-height:1.4;color:#373049;text-align:center">{_text(b.get("text"))}</td></tr>'
        return f'<tr><td style="padding:12px 32px;font-size:16px;line-height:1.6;color:#374151;text-align:{align}">{_text(b.get("text"))}</td></tr>'
    if t == "button":
        color = b.get("color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(b.get("color", ""))) else (brand or DEFAULT_COLOR)
        return (f'<tr><td align="{align}" style="padding:20px 32px"><a href="{_esc(b["url"])}" style="display:inline-block;background:{color};'
                f'color:#ffffff;text-decoration:none;font-weight:bold;font-size:16px;padding:14px 28px;border-radius:10px">{_esc(b.get("text") or "Learn more")}</a></td></tr>')
    if t == "divider":
        return '<tr><td style="padding:12px 32px"><hr style="border:0;border-top:1px solid #e5e7eb;margin:0"></td></tr>'
    return f'<tr><td style="height:{int(b.get("height") or 24)}px;line-height:0;font-size:0">&nbsp;</td></tr>'


def render(email, asset_url, preview=False, account=None, person=None, own_footer=True, brand=None, links=None, tagged=None, header_cfg=None):
    """The email's HTML, for a person in `account` (or none). preview=True fills Liquid with a sample person.
    person (a dict of their attributes) fills Liquid with theirs and leaves no Liquid at all, for a sender that
    doesn't evaluate it (the Braze trigger template); own_footer=False leaves out the footer and unsubscribe link,
    for a sender that adds its own. links: the link tracking parameters (tracking.link_params), added to every
    http(s) link before any Liquid is filled in, so a link with Liquid in it is never tagged; None (tracking off)
    leaves the HTML exactly as it was. tagged (a list) gets each tagged link. brand is the email's footer and
    header_cfg its header (brandkit.py); without them, the account's logo and no brand footer."""
    fill = account_text(account, preview)
    if email.get("html_override"):
        out = ASSET_REF.sub(lambda m: asset_url(m.group(1)) or "", email["html_override"])
        out = ACCOUNT_REF.sub(lambda m: _esc(fill(m)), out)
    else:
        blocks = [{k: ACCOUNT_REF.sub(fill, v) if k in ("text", "url", "link") and isinstance(v, str) else v for k, v in b.items()}
                  for b in email.get("blocks") or []]
        color = (account or {}).get("brand_color") or None
        rows = "\n".join(row(b, asset_url, color) for b in blocks)
        branded = bool(brand and (brand.get("social") or brand.get("sent_by")))
        footer = (email.get("footer") or (account or {}).get("footer") or (brand or {}).get("text")
                  or ("" if branded else "You're getting this email because you signed up with us."))
        if branded and brand.get("sent_by") and footer.strip() == brand["sent_by"].strip():
            footer = ""  # the brand footer already says who sent it
        out = PAGE.format(title=_esc(email.get("subject")), preheader=_esc(email.get("preheader")), rows=rows, bg=(brand or {}).get("background") or "#f3f4f6",
                          header=header(account, asset_url, header_cfg), footer=footer_rows(_text(ACCOUNT_REF.sub(fill, footer)), brand, own_footer))
    if links:
        out = tag_links(out, links, tagged)
    if preview:
        out = LIQUID.sub(lambda m: SAMPLE.get(m.group(1)) or m.group(2) or f"[{m.group(1)}]", out)
    elif person is not None:
        out = LIQUID.sub(lambda m: _esc(person.get(m.group(1)) or m.group(2) or ""), out)
        out = ANY_LIQUID.sub("", out)
    return out


def render_part(part, asset_url, account=None, brand=None, header_cfg=None, preview=True, blocks=None):
    """Only the header, only the footer, or only some blocks, as they show in an email (the asset manager's previews)."""
    fill = account_text(account, preview)
    if part == "blocks":
        bl = [{k: ACCOUNT_REF.sub(fill, v) if k in ("text", "url", "link") and isinstance(v, str) else v for k, v in b.items()} for b in blocks or []]
        rows = "\n".join(row(b, asset_url, (account or {}).get("brand_color") or None) for b in bl) or '<tr><td style="padding:18px">&nbsp;</td></tr>'
    elif part == "header":
        rows = header(account, asset_url, header_cfg) or '<tr><td style="padding:18px;color:#9ca3af;font-size:13px;text-align:center">No logo to show</td></tr>'
    else:
        footer = (account or {}).get("footer") or (brand or {}).get("text") or ""
        if brand and brand.get("sent_by") and footer.strip() == brand["sent_by"].strip():
            footer = ""
        rows = footer_rows(_text(ACCOUNT_REF.sub(fill, footer)), brand, True)
    out = (f'<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;padding:12px;background:{(brand or {}).get("background") or "#f3f4f6"};'
           f'font-family:Helvetica,Arial,sans-serif"><table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;'
           f'margin:0 auto;background:#ffffff;border-radius:14px;overflow:hidden">{rows}</table></body></html>')
    return LIQUID.sub(lambda m: SAMPLE.get(m.group(1)) or m.group(2) or f"[{m.group(1)}]", out) if preview else out


def assets_used(email):
    ids = {b.get("asset_id") for b in email.get("blocks") or [] if b.get("type") == "image" and b.get("asset_id")}
    ids |= set(ASSET_REF.findall(email.get("html_override") or ""))
    return ids
