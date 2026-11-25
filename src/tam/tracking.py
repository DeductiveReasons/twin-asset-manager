"""UTM tags and the ids that tie a visit back to one send. Direct mail (directmail.py: the QR code's tracking URL) and
emails (link tracking, below) build the same query string here, in the same order: utm_source, utm_medium,
utm_campaign, utm_content, utm_term (only if set), then utm_id, twinuid, campaign_id, canvas_id and send_id. Ids only:
never an email, name or address.

Link tracking on an email. An email step's link_tracking ({"enabled", "source", "medium", "campaign", "content",
"term", "ids"}) is off unless enabled; off, the email's HTML is exactly as before. On, at send time every http(s)
link in the rendered email (buttons, text and image links, the logo, the footer's links; the href of an <a> or
<area>, in blocks or in custom HTML) gets the parameters. Never touched: mailto:, tel: and other non-web links,
#anchors, any link with Braze Liquid or template syntax in it ({{ }}, {% %}: the unsubscribe and preferences links
among them), a link with "unsubscribe" in it, and every src (images are never tagged). A/B versions use the step's
setting, with the version in utm_content (eml_x-b) by default.

A link's own query string and fragment are kept as written. A parameter of ours with the same name as one already
on the link replaces it (as direct mail's landing page), except a utm_ parameter the link sets itself (with a
value): the link's own value wins, so one link can be tagged differently on purpose."""
import html
import re
from urllib.parse import parse_qsl, quote, unquote_plus, urlencode, urlsplit, urlunsplit

UTM_KEYS = ("source", "medium", "campaign", "content", "term")
EMAIL_SOURCE, EMAIL_MEDIUM = "email", "email"
SAMPLE_SEND_ID = "snd_preview"


def campaign_id(funnel):
    """The journey's campaign: its Salesforce campaign if it has one, else the journey id."""
    return funnel.get("sfdc_campaign_id") or funnel.get("sk") or funnel.get("id") or ""


def utm_values(utm, step, funnel, vid="a", source="", medium=""):
    """The UTM parameters as they'll go out: the settings in utm, else the defaults (source, medium, the campaign id,
    the message id: the step id, plus -<version> in an A/B test). Content set to the message id itself (the editor
    fills it in) is the default too, so A/B versions still get their -<version>."""
    u = utm or {}
    sid = step.get("sk") or step.get("id") or ""
    content = f"{sid}-{vid}" if step.get("variants") or vid != "a" else sid
    if u.get("content") == sid:
        u = {**u, "content": ""}
    return {"utm_source": u.get("source") or source, "utm_medium": u.get("medium") or medium,
            "utm_campaign": u.get("campaign") or campaign_id(funnel), "utm_content": u.get("content") or content,
            "utm_term": u.get("term") or ""}


def params(utm, funnel, twinuid, send_id, ids=True):
    """Every parameter, in order: the UTM values that are set, then (ids) who (twinuid, the Twin user id), which
    campaign and journey, and which send (send_id, the same id as in the warehouse)."""
    p = {k: v for k, v in utm.items() if v}
    if ids:
        cid = campaign_id(funnel)
        p.update(utm_id=cid, twinuid=str(twinuid), campaign_id=cid, canvas_id=funnel.get("sk") or funnel.get("id") or "", send_id=send_id)
    return p


def add_params(url, p, own_utm_wins=False, raw=False):
    """The URL with the parameters added. A query string already on it is kept, except for parameters set here, which
    replace it; with own_utm_wins, a utm_ parameter the URL already sets (with a value) keeps its value. raw keeps
    the kept parameters exactly as written (an email's links); otherwise they're encoded again (direct mail)."""
    parts = urlsplit(str(url or "").strip())
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if own_utm_wins:
        mine = {k for k, v in pairs if k.startswith("utm_") and v}
        p = {k: v for k, v in p.items() if k not in mine}
    if raw:
        segs = [s for s in parts.query.split("&") if s]
        kept = [s for s in segs if unquote_plus(s.split("=", 1)[0]) not in p]
        query = "&".join(kept + ([urlencode(list(p.items()), quote_via=quote)] if p else []))
    else:
        kept = [(k, v) for k, v in pairs if k not in p]
        query = urlencode(kept + list(p.items()), quote_via=quote)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", query, parts.fragment))


# --- an email's links ----------------------------------------------------------------------------------------------
TEMPLATE_SYNTAX = re.compile(r"\{\{|\}\}|\{%|%\}|%7B%7B|%7B%25", re.I)


def taggable(url):
    """A link that gets the parameters: a full http(s) address with a host, no spaces and no Liquid or template
    syntax (Braze fills those in itself: tagging them would break them), and not an unsubscribe link."""
    url = str(url or "").strip()
    if not url or TEMPLATE_SYNTAX.search(url) or "unsubscribe" in url.lower() or any(c.isspace() for c in url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(host)


def needs_checking(url):
    """A link the launch checklist looks at: not empty, not mailto:/tel:/sms:, an #anchor or one with template
    syntax (or an {{account:...}} reference, filled in per account)."""
    url = str(url or "").strip()
    return bool(url) and not url.startswith("#") and not TEMPLATE_SYNTAX.search(url) and not re.match(r"(mailto|tel|sms):", url, re.I)


def link_settings(step):
    """The step's link tracking when it's on, else None."""
    t = (step or {}).get("link_tracking") or {}
    return t if t.get("enabled") else None


def link_params(step, funnel, twinuid, send_id, vid="a"):
    """The parameters for an email's links (link_tracking on), or None when it's off."""
    t = link_settings(step)
    if not t:
        return None
    return params(utm_values(t, step, funnel or {}, vid, EMAIL_SOURCE, EMAIL_MEDIUM), funnel or {}, twinuid, send_id,
                  ids=t.get("ids", True) is not False)


A_TAG = re.compile(r"<(?:a|area)\b[^>]*>", re.I)
HREF = re.compile(r"""(\shref\s*=\s*)(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""", re.I)
ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def _unescape(s):
    """An attribute's value as the browser reads it: only character references with their semicolon (so the &region
    in ?a=1&region=us stays as it is, as it does in a browser)."""
    return ENTITY.sub(lambda m: html.unescape(m.group(0)), s)


def tag_links(text, p, found=None):
    """The HTML with p added to the href of every taggable <a> and <area>. Everything else is left exactly as it was.
    found (a list) gets each tagged URL."""
    if not p:
        return text

    def href(m):
        value = m.group(2) if m.group(2) is not None else m.group(3) if m.group(3) is not None else m.group(4)
        url = _unescape(value)
        if not taggable(url):
            return m.group(0)
        new = add_params(url.strip(), p, own_utm_wins=True, raw=True)
        if found is not None:
            found.append(new)
        if m.group(3) is not None:
            return f"{m.group(1)}'{html.escape(new, quote=True)}'"
        return f'{m.group(1)}"{html.escape(new, quote=True)}"'

    return A_TAG.sub(lambda t: HREF.sub(href, t.group(0), count=1), text or "")


def hrefs(text):
    """Every <a>/<area> href in the HTML, as the browser reads it."""
    out = []
    for t in A_TAG.finditer(text or ""):
        m = HREF.search(t.group(0))
        if m:
            out.append(_unescape(next(g for g in m.groups()[1:] if g is not None)))
    return out
