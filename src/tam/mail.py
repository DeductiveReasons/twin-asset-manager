"""Direct mail: a postcard or letter in a journey, printed and mailed by a partner, with a QR code that leads to a
landing page tagged with who got it and from which campaign.

A direct mail step (channel "direct_mail") sits in a journey like an email: the same wait, send hour, blackouts,
conditions and A/B split. When it's due, the engine (engine.send):
  1. reads the person's mailing address from their attributes (ADDRESS_FIELDS); without one they skip it (no_address);
  2. builds the tracking URL: the step's landing page with the UTM parameters and the ids that tie a visit back to
     this piece (tracking_params). Only ids go in it, never an email, name or address;
  2b. gives the piece its short scan link, <site>/m/<code> (mailtrack.py), which counts the scan and redirects to the
     tracking URL: the QR code encodes the scan link;
  3. draws its QR code here (segno, copied into _vendor/; no outside QR service ever sees the URL) and puts the PNG
     in the public assets bucket at assets/direct-mail/qr/<canvas>/<step>/<send id>.png (behind CloudFront);
  4. merges the step's design (its front and back HTML, or a letter's) for this person: their first name, the
     account's name, logo and color, the QR code's public URL and the printed address of the landing page
     (merge_values, render_design; every value HTML-escaped), then
  5. asks the partner to print and mail it (DirectMail.send).

The design. A step (or an A/B version) holds its own print-ready HTML: front_html and back_html for a postcard, html
for a letter (postcards.py lays them out: full bleed, the safe area, the back's address block left blank). It uses
merge fields, {{first_name}}, {{last_name}}, {{account_name}}, {{account_logo}} (an <img>, or the name when the account
has no logo), {{logo_url}}, {{brand_color}}, {{brand_ink}} (white or near-black, whichever reads on the brand color),
{{qr_code_url}}, {{tracking_url}}, {{scan_url}} (the short link the QR code opens), {{landing_page}} (the landing
page as it's printed: host and path, no parameters),
{{site}} (its host) and {{account:key}} (the account's content). The engine fills them all in itself, so the HTML
Lob gets has none left and is exactly what the preview shows; a field it doesn't know is left empty. A side without
HTML falls back to the partner's template id (template_id, back_template_id, or the defaults in the secret), whose
own merge variables come in merge_variables. Lob takes at most HTML_LIMIT characters per side; a longer one is
refused before it's sent.

Partners, picked by the direct mail secret's "provider":
- "webhook" (the default; the page calls it the Direct mail API, for RRD or any vendor): one endpoint for every piece,
  POST <endpoint> with the JSON in webhook_body below: the recipient, and a link to the print-ready PDF made for them
  (mailpdf.py), not HTML.
- "lob": POST <endpoint>/postcards or <endpoint>/letters (the endpoint is https://api.lob.com/v1), in
  Lob's own shape: the to and from addresses, what to print (front and back for a postcard, file for a letter: the
  merged HTML, or a template id for a side without HTML), merge_variables (qr_code_url, tracking_url, first_name,
  last_name), metadata (twinuid, canvas_id, step_id, send_id, campaign_id, variant) and the send id as the Idempotency-Key, so a retry never mails the same piece twice.
  A secret without a provider whose endpoint is Lob's stays Lob (provider_of).

The secret (DIRECTMAIL_SECRET): {"provider": "lob" | "webhook", "api_key": ..., "endpoint": ..., "from_address": {...},
"default_template_id": ..., "default_back_template_id": ..., "use_type": "marketing", "mail_class": ..., "color": true}.
Until it has an api_key and an endpoint, every piece is a dry run: the exact request is written to the outbox
(outbox/<day>/directmail_<path>/...) and nothing leaves AWS. The API key only ever goes in the request's header."""
import base64
import html
import io
import json
import re
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import quote, urlsplit

from . import tracking
from ._vendor import segno
from .common import iso, log, now

CHANNEL = "direct_mail"
MAIL_TYPES = ("postcard", "letter")
POSTCARD_SIZES = ("4x6", "6x9", "6x11")
UTM_KEYS = tracking.UTM_KEYS
QUIET = 4  # modules of white around the code: the quiet zone scanners need
SAMPLE_ID = "TWIN_USER_ID"  # the preview's stand-in for a person's id
SAMPLE_PERSON = {"first_name": "Alex", "last_name": "Rivera"}  # the preview's stand-in for the person (as in render.SAMPLE)
SAMPLE_ADDRESS = ("Alex Rivera", "123 Main St Apt 4", "Minneapolis MN 55401-1234")
HTML_LIMIT = 10000  # Lob: an HTML string for one side is at most 10,000 characters
DESIGN_FIELDS = ("front_html", "back_html", "html")
MERGE = re.compile(r"\{\{\s*(account:\w+|\w+)\s*\}\}")
MERGE_FIELDS = ("first_name", "last_name", "account_name", "account_logo", "logo_url", "brand_color", "brand_ink", "qr_code_url",
                "tracking_url", "scan_url", "landing_page", "site", "short_link", "typed_url")
DEFAULT_BRAND = "#4f46e5"  # as render.DEFAULT_COLOR: an account without a brand color
NO_ACCOUNT = "your employer"
# A person's mailing address, from their attributes: the first of these names that has a value.
ADDRESS_FIELDS = {
    "address_line1": ("address_line1", "address1", "street_address", "street"),
    "address_line2": ("address_line2", "address2"),
    "city": ("city", "address_city"),
    "state": ("state", "address_state"),
    "zip": ("zip", "postal_code", "zip_code", "address_zip"),
    "country": ("country", "address_country"),
}


def is_mail(step):
    return (step or {}).get("channel") == CHANNEL


# --- who it goes to ------------------------------------------------------------------------------------------------
def _attr(attrs, names):
    return next((str(attrs[n]).strip() for n in names if str(attrs.get(n) or "").strip()), "")


def mailing_address(person):
    """The person's name and mailing address from their attributes, or None when it isn't complete enough to mail:
    a name, the first line, the city and the ZIP (and in the US, the state)."""
    attrs = (person or {}).get("attributes") or {}
    a = {k: _attr(attrs, names)[:200] for k, names in ADDRESS_FIELDS.items()}
    a["country"] = {"USA": "US", "UNITED STATES": "US"}.get(a["country"].upper(), a["country"].upper() or "US")
    a["first_name"], a["last_name"] = _attr(attrs, ("first_name",))[:100], _attr(attrs, ("last_name",))[:100]
    a["name"] = (" ".join(x for x in (a["first_name"], a["last_name"]) if x) or _attr(attrs, ("name", "full_name")))[:40]
    if not (a["name"] and a["address_line1"] and a["city"] and a["zip"]) or (a["country"] == "US" and not a["state"]):
        return None
    return a


# --- the tracking URL ----------------------------------------------------------------------------------------------
def campaign_id(funnel):
    """The journey's campaign: its Salesforce campaign if it has one, else the journey id."""
    return tracking.campaign_id(funnel)


def utm_values(step, funnel, vid="a"):
    """The UTM parameters as they'll go out: the step's own settings, else the defaults."""
    return tracking.utm_values(step.get("utm"), step, funnel, vid, "direct_mail", "print")


def tracking_params(step, funnel, twinuid, send_id, vid="a"):
    """Every parameter the landing page gets, in order. Ids only: who (twinuid, the Twin user id), which campaign
    and journey, and which piece (send_id, the same id as in the warehouse). Built by tracking.py, as an email's
    tagged links are."""
    return tracking.params(utm_values(step, funnel, vid), funnel, twinuid, send_id)


def tracking_url(landing_url, params):
    """The landing page with the parameters added. A query string already on it is kept, except for parameters set
    here, which replace it."""
    return tracking.add_params(landing_url, params)


def valid_landing_url(url):
    """A full https:// address with a host (the QR code on paper can't be fixed once it's printed)."""
    url = str(url or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and "." in parts.hostname and not any(c.isspace() for c in url)


# --- the QR code ---------------------------------------------------------------------------------------------------
def _qr(url):
    return segno.make_qr(url, error="m")  # segno raises the error correction further when it fits in the same size


def qr_png(url, min_px=600):
    """The QR code as a PNG at least min_px wide (2 inches at 300 dpi), black on white, with the quiet zone."""
    qr = _qr(url)
    size = qr.symbol_size(border=QUIET)[0]
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=max(4, -(-min_px // size)), border=QUIET)
    return buf.getvalue()


def qr_svg_data_uri(url):
    return _qr(url).svg_data_uri(scale=4, border=QUIET)


def qr_key(fid, sid, send_id):
    return f"assets/direct-mail/qr/{fid}/{sid}/{send_id}.png"


# --- the design ----------------------------------------------------------------------------------------------------
def design_of(step, version=None):
    """What a piece prints: its HTML (DESIGN_FIELDS) and template ids. An A/B version with its own HTML or its own
    front template uses its own HTML (none: its templates); otherwise the step's. Template ids fall back one by one."""
    v = version if version is not None and version is not step else {}
    own = any(v.get(k) for k in DESIGN_FIELDS) or bool(v.get("template_id"))
    out = {k: str((v if own else step).get(k) or "") for k in DESIGN_FIELDS}
    out.update({k: str(v.get(k) or step.get(k) or "") for k in ("template_id", "back_template_id")},
               mail_type=v.get("mail_type") or step.get("mail_type") or "postcard", size=v.get("size") or step.get("size") or "4x6")
    return out


def sides(design):
    """The design fields this piece prints: front_html and back_html for a postcard, html for a letter."""
    return ("html",) if design.get("mail_type") == "letter" else ("front_html", "back_html")


def landing_page(url):
    """The landing page as it's printed under the QR code: host and path, no https://, www. or parameters."""
    parts = urlsplit(str(url or "").strip())
    host = (parts.hostname or "").lower()
    return (host[4:] if host.startswith("www.") else host) + parts.path.rstrip("/")


def _ink(color):
    """White on a dark brand color, near-black on a light one."""
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lum = sum(w * (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4) for w, c in ((0.2126, r), (0.7152, g), (0.0722, b)))
    return "#ffffff" if lum < 0.45 else "#111827"


def _esc(v):
    """A value for the HTML: escaped, braces too (so nothing in it reads as a merge field)."""
    return html.escape(str(v or ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def merge_values(person, account, logo_url, qr_code_url, url, landing_url, scan_url="", typed_url=""):
    """Every merge field for one piece, ready to go into the HTML (escaped). person: first_name, last_name (the
    mailing address, or a sample); account: the person's account record (its name, brand color and content)."""
    person, account = person or {}, account or {}
    name = str(account.get("name") or "").strip() or NO_ACCOUNT
    color = account.get("brand_color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(account.get("brand_color") or "")) else DEFAULT_BRAND
    logo = (f'<img src="{_esc(logo_url)}" alt="{_esc(name)}">' if logo_url else f'<span class="wordmark">{_esc(name)}</span>')
    host = landing_page(landing_url).split("/", 1)[0]
    out = {"first_name": _esc(person.get("first_name") or "there"), "last_name": _esc(person.get("last_name")), "account_name": _esc(name),
           "account_logo": logo, "logo_url": _esc(logo_url), "brand_color": color, "brand_ink": _ink(color), "qr_code_url": _esc(qr_code_url),
           "tracking_url": _esc(url), "scan_url": _esc(scan_url or url), "landing_page": _esc(landing_page(landing_url)), "site": _esc(host),
           "typed_url": _esc(typed_url or url), "short_link": _esc(short_link(typed_url) if typed_url else landing_page(landing_url))}
    out.update({f"account:{k}": _esc(v) for k, v in (account.get("content") or {}).items()})
    out.setdefault("account:name", _esc(name))
    return out


def short_link(url):
    """The short link as it's printed for people to type: host and path, no https://."""
    return re.sub(r"^https?://", "", str(url or "")).rstrip("/")


def plain(values):
    """merge_values as plain text (the PDF's words), not HTML."""
    return {k: html.unescape(str(v)) for k, v in values.items()}


def unknown_fields(text):
    """Merge fields in the HTML the engine doesn't fill in (they'd print empty)."""
    return sorted({m for m in MERGE.findall(text or "") if m not in MERGE_FIELDS and not m.startswith("account:")})


PREVIEW_STYLE = ("<style>.address-zone{outline:1.5px dashed #d97706;outline-offset:-1px;background:rgba(217,119,6,.06);"
                 "font:9pt/1.35 Helvetica,Arial,sans-serif;color:#92400e;padding:.5in .3in 0 1.2in}</style>")


def render_design(text, values, preview=False):
    """The HTML with its merge fields filled in. preview: the page's view, with the address block outlined and a
    sample address in it (never what's sent), and an unknown field shown as [name]."""
    out = MERGE.sub(lambda m: values.get(m.group(1), f"[{m.group(1)}]" if preview else ""), text or "")
    if preview:
        out = out.replace("</head>", PREVIEW_STYLE + "</head>", 1).replace(
            '<div class="address-zone"></div>', '<div class="address-zone">' + "<br>".join(SAMPLE_ADDRESS) + "</div>", 1)
    return out


def preview(funnel, step, twinuid=SAMPLE_ID, send_id="snd_preview", vid="a", png=False, version=None, account=None, logo_url="",
            print_qr_url="", scan_url=""):
    """The tracking URL and QR code a person would get, for the page, and the piece's design (front_html and
    back_html, or html) merged for a sample person in `account`. scan_url: the short link the QR code opens (a
    sample one; each piece has its own), which redirects to tracking_url. lengths: each side's size once merged as it will
    be sent (print_qr_url: an address like a real QR code's), against Lob's limit. Without a valid landing page,
    why not (the design is still shown, with an empty square for the QR code)."""
    params = tracking_params(step, funnel, twinuid, send_id, vid)
    design = design_of(step, version)
    landing = step.get("landing_url")
    if valid_landing_url(landing):
        url = tracking_url(landing, params)
        qr = scan_url or url
        out = {"tracking_url": url, "scan_url": scan_url, "params": params, "qr_svg": qr_svg_data_uri(qr)}
        if png:
            out["qr_png"] = "data:image/png;base64," + base64.b64encode(qr_png(qr)).decode()
    else:
        url = ""
        out = {"tracking_url": "", "scan_url": "", "params": params, "error": "Add the landing page (a full https:// address) to see the QR code."}
    blank = "data:image/svg+xml," + quote('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#e5e7eb"/></svg>')
    values = merge_values(SAMPLE_PERSON, account, logo_url, out.get("qr_png") or out.get("qr_svg") or blank, url, landing, scan_url)
    sent = merge_values(SAMPLE_PERSON, account, logo_url, print_qr_url or "https://assets.example.com/" + qr_key("fnl_x", "eml_x", "snd_x"), url,
                        landing, scan_url)
    out.update({k: render_design(design[k], values, preview=True) for k in DESIGN_FIELDS if design[k]})
    out["lengths"] = {k: len(render_design(design[k], sent)) for k in sides(design) if design[k]}
    out.update(limit=HTML_LIMIT, unknown_fields=unknown_fields("".join(design[k] for k in sides(design))))
    return out
