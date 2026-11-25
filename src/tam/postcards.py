"""Print-ready HTML designs for direct mail: a postcard's front and back, or a letter, laid out for Lob.

Lob prints an HTML string (rendered by a headless browser, so fonts and images over https load) at the piece's full
size, bleed included. Each side here is one page of that size:
- Postcards are landscape: 4x6, 6x9 or 6x11 inches trimmed, plus 0.125in of bleed on every edge, so the page is
  6.25x4.25, 9.25x6.25 or 11.25x6.25in. Backgrounds run to the edge of the bleed; text, the logo and the QR code
  stay 0.25in inside the trim (SAFE; Lob's own safe area is 0.0625in inside it, so this is stricter).
- The back's address block. Lob prints the address, the return address, the postage and its barcode in an ink-free
  area in the lower right of the back: 3.2835 x 2.375in on a 4x6, 4 x 2.375in on a 6x9 or 6x11 (ADDRESS_ZONE: Lob's
  documented sizes as best known here; check them against Lob's current postcard guide before the first print run).
  Not to depend on exactly where Lob puts it, the design leaves the whole right side of the back blank, top to
  bottom: the zone's width plus 0.625in in from the right trim edge (CLEAR). The back's <body> carries
  data-address-zone="clear", and an empty <div class="address-zone"> marks where the address goes (the page's preview
  outlines it and puts a sample address in it; on paper it's blank).
- Letters are 8.5x11 pages without bleed, with 0.5in margins; the top 3.6in of the first page stays empty, where Lob
  prints the address for the window envelope (its default address_placement, top_first_page).
- Each side is at most directmail.HTML_LIMIT (10,000) characters once merged: Lob's limit for an HTML string.

The words come in a copy dict (the template's, or STARTER), with the merge fields of directmail.merge_values in them
({{first_name}}, {{account_name}}, {{qr_code_url}}...); the engine fills them in for each piece before Lob gets it."""
import html
from string import Template

BLEED, SAFE, CLEAR = 0.125, 0.25, 0.625
SIZES = {"4x6": (6.0, 4.0), "6x9": (9.0, 6.0), "6x11": (11.0, 6.0)}  # trim, width x height (landscape)
ADDRESS_ZONE = {"4x6": (3.2835, 2.375), "6x9": (4.0, 2.375), "6x11": (4.0, 2.375)}  # the ink-free area, lower right of the back
ZONE_OFFSET = (0.275, 0.25)  # where the preview draws it: in from the right and bottom trim edges (assumed)
LETTER_ADDRESS = 3.6  # inches at the top of a letter's first page left for the address
FONTS = '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Nunito+Sans:wght@400;700;800&amp;display=swap">'
FONT = "'Nunito Sans',Helvetica,Arial,sans-serif"
INK, MUTED = "#1f2937", "#6b7280"

# Words for a new design (the editor's "Start from the standard design"): placeholders to replace.
STARTER = {
    "kicker": "A note from {{account_name}}", "headline": "Your headline goes here.",
    "sub": "One short line about what this is and why it matters.", "front_foot": "Scan the code on the back to learn more.",
    "greeting": "Hi {{first_name}},", "intro": "A short paragraph: what it is, who it's for and what to do next.",
    "body": "", "bullets": ["The first reason", "The second reason", "The third reason"],
    "cta": "Scan to learn more.", "cta_note": "It only takes a few minutes.",
    "footer": "Questions? Visit {{site}}. Don't want mail from us? Visit {{site}}/opt-out.",
}


def _in(x):
    return f"{round(x, 4):g}in"


def _pt(x):
    return f"{round(x, 1):g}pt"


def _t(s):
    """Copy as HTML: escaped (merge fields are left as they are: escaping doesn't touch braces)."""
    return html.escape(str(s or ""), quote=False)


def page(size):
    """The page of one side, bleed included, in inches."""
    w, h = SIZES[size]
    return w + 2 * BLEED, h + 2 * BLEED


def _doc(body_attrs, css, body):
    return (f'<!doctype html><html><head><meta charset="utf-8">{FONTS}<style>{css}</style></head>'
            f'<body {body_attrs}>{body}</body></html>')


BASE = Template("*{box-sizing:border-box;margin:0;padding:0}html,body{width:$pw;height:$ph}"
                "body{position:relative;overflow:hidden;font-family:$font;-webkit-print-color-adjust:exact}")


def front(size, copy):
    """The front: the account's color edge to edge, its logo, and the headline."""
    w, h = SIZES[size]
    pw, ph = page(size)
    s, m = h / 6, BLEED + SAFE
    css = BASE.substitute(pw=_in(pw), ph=_in(ph), font=FONT) + Template(
        "body{background:{{brand_color}};color:{{brand_ink}}}"
        ".c{position:absolute;border-radius:50%;background:{{brand_ink}};opacity:.1}"
        ".c1{width:$c1;height:$c1;right:$c1r;top:$c1t}.c2{width:$c2;height:$c2;right:$c2r;bottom:$c2b;opacity:.07}"
        ".logo{position:absolute;left:$m;top:$m;height:$lh;padding:0 $lp;background:#fff;border-radius:$lr;display:flex;align-items:center}"
        ".logo img{display:block;max-height:$li;max-width:$lw}.logo .wordmark{font-size:$lf;font-weight:800;color:$ink}"
        ".main{position:absolute;left:$m;width:$mw;top:50%;transform:translateY(-42%)}"
        ".k{font-size:$kf;font-weight:700}h1{font-size:$hf;line-height:1.08;font-weight:800;margin-top:$hm}"
        ".sub{font-size:$sf;line-height:1.35;margin-top:$sm;max-width:$sw;opacity:.92}"
        ".foot{position:absolute;left:$m;bottom:$m;font-size:$ff;font-weight:700;opacity:.9}").substitute(
        c1=_in(4.6 * s), c1r=_in(-1.4 * s), c1t=_in(-1.9 * s), c2=_in(3 * s), c2r=_in(0.9 * s), c2b=_in(-1.8 * s),
        m=_in(m), lh=_in(0.62 * s), lp=_in(0.18 * s), lr=_in(0.1 * s), li=_in(0.42 * s), lw=_in(2.6 * s), lf=_pt(15 * s), ink=INK,
        mw=_in(w * 0.72), kf=_pt(21 * s), hf=_pt(40 * s), hm=_in(0.08 * s), sf=_pt(13.5 * s), sm=_in(0.18 * s), sw=_in(5.4 * s), ff=_pt(11 * s))
    body = (f'<div class="c c1"></div><div class="c c2"></div><div class="logo">{{{{account_logo}}}}</div>'
            f'<div class="main"><div class="k">{_t(copy["kicker"])}</div><h1>{_t(copy["headline"])}</h1>'
            f'<div class="sub">{_t(copy["sub"])}</div></div><div class="foot">{_t(copy["front_foot"])}</div>')
    return _doc(f'data-size="{size}" data-side="front"', css, body)


def back(size, copy):
    """The back: the message, three bullets and the QR code in a column on the left; the right side blank for Lob's
    address block and postage."""
    w, h = SIZES[size]
    pw, ph = page(size)
    zw, zh = ADDRESS_ZONE[size]
    s, m = h / 6, BLEED + SAFE
    left = m + 0.12
    col = BLEED + w - zw - CLEAR - left  # the column ends CLEAR inches left of the widest the address zone can be
    narrow = col < 2.5  # 4x6: the QR code over its caption, and no second paragraph
    css = BASE.substitute(pw=_in(pw), ph=_in(ph), font=FONT) + Template(
        "body{background:#fff;color:$ink}"
        ".band{position:absolute;left:0;top:0;bottom:0;width:$band;background:{{brand_color}}}"
        ".col{position:absolute;left:$left;top:$m;bottom:$m;width:$col;display:flex;flex-direction:column}"
        ".hi{font-size:$gf;font-weight:800;color:#111827}p{font-size:$pf;line-height:1.38;margin-top:$pm}"
        "ul{list-style:none;margin-top:$um}li{position:relative;padding-left:$lp;font-size:$pf;line-height:1.3;margin-top:$lm;font-weight:700}"
        "li:before{content:'';position:absolute;left:0;top:$dt;width:$dot;height:$dot;border-radius:50%;background:{{brand_color}}}"
        ".scan{margin-top:auto;display:flex;flex-direction:$dir;gap:$gap;align-items:$align}"
        ".qr{display:block;width:$qr;height:$qr;flex:none;background:#fff}"
        ".cta{font-size:$cf;line-height:1.3}.cta b{display:block;font-size:$cb;color:#111827}.cta .url{display:block;margin-top:$um;font-weight:700}"
        ".fine{margin-top:$fm;font-size:$xf;line-height:1.35;color:$muted}"
        ".address-zone{position:absolute;right:$zr;bottom:$zb;width:$zw;height:$zh}").substitute(
        ink=INK, muted=MUTED, band=_in(BLEED + 0.14), left=_in(left), m=_in(m), col=_in(col), gf=_pt(17 * s), pf=_pt((10.5 if not narrow else 8) * s),
        pm=_in(0.08 * s), um=_in(0.06 * s), lp=_in(0.2 * s), lm=_in(0.05 * s), dt=_in(0.05 * s), dot=_in(0.1 * s),
        dir="column" if narrow else "row", gap=_in(0.08 if narrow else 0.16), align="flex-start" if narrow else "center",
        qr=_in(1.15), cf=_pt((9.5 if not narrow else 7.5) * s), cb=_pt((11 if not narrow else 8.5) * s), fm=_in(0.12 * s), xf=_pt(max(5.5, 7 * s)),
        zr=_in(BLEED + ZONE_OFFSET[0]), zb=_in(BLEED + ZONE_OFFSET[1]), zw=_in(zw), zh=_in(zh))
    paras = [copy["intro"]] + ([copy["body"]] if copy.get("body") and not narrow else [])
    body = ('<div class="band"></div><div class="col">'
            f'<div class="hi">{_t(copy["greeting"])}</div>' + "".join(f"<p>{_t(p)}</p>" for p in paras)
            + "<ul>" + "".join(f"<li>{_t(b)}</li>" for b in copy["bullets"]) + "</ul>"
            + '<div class="scan"><img class="qr" src="{{qr_code_url}}" alt="QR code">'
            f'<div class="cta"><b>{_t(copy["cta"])}</b>{_t(copy["cta_note"])}<span class="url">Or visit {{{{short_link}}}}</span></div></div>'
            f'<div class="fine">{_t(copy["footer"])}</div></div><div class="address-zone"></div>')
    return _doc(f'data-size="{size}" data-side="back" data-address-zone="clear"', css, body)


def letter(copy):
    """A one-page letter: the top of the page left for the address, then the logo, the message and the QR code."""
    css = ("*{box-sizing:border-box;margin:0;padding:0}html,body{width:8.5in}"
           f"body{{font-family:{FONT};color:{INK};-webkit-print-color-adjust:exact}}"
           f".pg{{width:8.5in;height:11in;padding:0.5in 0.75in;position:relative}}.address{{height:{_in(LETTER_ADDRESS - 0.5)}}}"
           ".logo img{display:block;max-height:0.5in;max-width:2.6in}.logo .wordmark{font-size:16pt;font-weight:800}"
           "h1{font-size:22pt;line-height:1.15;margin-top:0.25in;color:{{brand_color}}}.hi{font-size:13pt;font-weight:800;margin-top:0.2in}"
           "p,li{font-size:11.5pt;line-height:1.45}p{margin-top:0.1in}ul{margin:0.1in 0 0 0.25in}"
           ".scan{display:flex;gap:0.2in;align-items:center;margin-top:0.3in}.qr{width:1.3in;height:1.3in}"
           f".scan b{{display:block;font-size:12pt}}.fine{{position:absolute;left:0.75in;right:0.75in;bottom:0.5in;font-size:8.5pt;color:{MUTED}}}")
    paras = [copy["intro"]] + ([copy["body"]] if copy.get("body") else [])
    body = ('<div class="pg"><div class="address"></div><div class="logo">{{account_logo}}</div>'
            f'<h1>{_t(copy["kicker"])} {_t(copy["headline"])}</h1><div class="hi">{_t(copy["greeting"])}</div>'
            + "".join(f"<p>{_t(p)}</p>" for p in paras) + "<ul>" + "".join(f"<li>{_t(b)}</li>" for b in copy["bullets"]) + "</ul>"
            + '<div class="scan"><img class="qr" src="{{qr_code_url}}" alt="QR code">'
            f'<div><b>{_t(copy["cta"])}</b>{_t(copy["cta_note"])}<br>Or visit {{{{short_link}}}}</div></div>'
            f'<div class="fine">{_t(copy["footer"])}</div></div>')
    return _doc(f'data-size="letter" data-address-zone="top"', css, body)


def design(mail_type, size, copy=None):
    """The design fields of a mail step: front_html and back_html for a postcard, html for a letter."""
    copy = {**STARTER, **(copy or {})}
    if mail_type == "letter":
        return {"front_html": "", "back_html": "", "html": letter(copy)}
    size = size if size in SIZES else "4x6"
    return {"front_html": front(size, copy), "back_html": back(size, copy), "html": ""}


def plain_text(copy):
    """The same words as plain text (a mail step's print_copy), for whoever reads or reviews them."""
    c = {**STARTER, **(copy or {})}
    back_lines = [c["greeting"], "", c["intro"]] + (["", c["body"]] if c.get("body") else []) + [""] + [f"- {b}" for b in c["bullets"]]
    return "\n".join(["FRONT", "[account logo]", c["kicker"], c["headline"], c["sub"], c["front_foot"], "", "BACK", *back_lines, "",
                      f"[QR code: {{{{qr_code_url}}}}] {c['cta']} {c['cta_note']} Or visit {{{{short_link}}}}", "", c["footer"]])
