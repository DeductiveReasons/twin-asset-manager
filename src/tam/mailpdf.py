"""Print-ready PDFs for direct mail: one per person, made when the piece is sent, that the partner loads and prints.

Each piece gets its own PDF, built here in plain Python (no browser, nothing outside AWS sees it):
- a postcard: two pages, front and back, each the trimmed size plus BLEED on every edge (6.25 x 4.25in for a 4x6, as
  postcards.py lays out the HTML); a letter: one 8.5 x 11 page, the top LETTER_ADDRESS inches left for the window;
- the back of a postcard keeps its right side blank for the partner's address block and postage (postcards.CLEAR and
  ADDRESS_ZONE); nothing is printed there;
- the QR code is drawn as vector squares (sharp at any size), and opens the piece's scan link; under it, the short
  link people type (mailtrack: {{short_link}}), so typed visits are counted apart from scans;
- the words are the step's creative (creative_of): the headline, the message, the offer code... with the person's
  first name and the account's name merged in; the front's image (the creative's image, or the full-bleed image of a
  design made from a picture) runs edge to edge.

Fonts are the PDF's standard Helvetica (every printer has it; nothing to embed), text in Windows-1252. Images: a JPEG
goes in as it is; a PNG is decoded here (an RGB or gray PNG without transparency goes in as it is too). An image is
read once per copy of the function (IMAGE_CACHE).

The file is put in the private data bucket (print/<journey>/<step>/<token>.pdf: a random token, nothing about the
person in its name), and the partner gets its address, <site>/v1/print/<token>, which sends it on to the file
(a link to S3 good for an hour, made fresh on each visit, so the address never expires before the partner prints)."""
import re
import secrets
import struct
import zlib

from . import postcards
from ._vendor import segno
from .common import log

BLEED = postcards.BLEED
LETTER_ADDRESS = postcards.LETTER_ADDRESS
IMAGE_CACHE = {}  # key -> (PDF image object dict, stream, alpha stream or None, w, h)
IMAGE_CACHE_MAX = 12
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

# Helvetica and Helvetica-Bold widths (per 1000 of the font size), characters 32 to 126
_HV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611,
    722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_HVB = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611,
    722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]


def text_width(s, size, bold=False):
    w = _HVB if bold else _HV
    return sum(w[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in s) * size / 1000


def wrap(s, size, width, bold=False):
    """The text in lines no wider than width (points); a word longer than a line is put on its own."""
    out = []
    for para in str(s or "").split("\n"):
        line = ""
        for word in para.split():
            cand = f"{line} {word}" if line else word
            if line and text_width(cand, size, bold) > width:
                out.append(line)
                line = word
            else:
                line = cand
        out.append(line)
    return out


def _color(hex_):
    h = str(hex_ or "#000000").lstrip("#")
    h = h if re.fullmatch(r"[0-9a-fA-F]{6}", h) else "000000"
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _pdf_text(s):
    b = str(s).encode("cp1252", "replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


# --- images --------------------------------------------------------------------------------------------------------
def _jpeg(data):
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            comps = data[i + 9]
            cs = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}.get(comps, "/DeviceRGB")
            extra = "/Decode [1 0 1 0 1 0 1 0]" if comps == 4 else ""
            return {"head": f"/Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent 8 /Filter /DCTDecode {extra}", "w": w, "h": h}, data, None
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    raise ValueError("Not a JPEG this can read.")


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def _png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG.")
    i, idat, pal, trns = 8, [], None, None
    w = h = depth = ctype = interlace = 0
    while i < len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        chunk = data[i + 8:i + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            pal = chunk
        elif kind == b"tRNS":
            trns = chunk
        elif kind == b"IDAT":
            idat.append(chunk)
        i += 12 + n
    raw = b"".join(idat)
    if depth == 8 and not interlace and ctype in (0, 2) and not trns:  # as it is: the PDF reader undoes the PNG filters
        colors = 3 if ctype == 2 else 1
        cs = "/DeviceRGB" if ctype == 2 else "/DeviceGray"
        return {"head": f"/Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent 8 /Filter /FlateDecode "
                        f"/DecodeParms << /Predictor 15 /Colors {colors} /BitsPerComponent 8 /Columns {w} >>", "w": w, "h": h}, raw, None
    if interlace or depth not in (8,) and not (ctype == 3 and depth in (1, 2, 4, 8)):
        raise ValueError("This PNG (interlaced, or 16-bit) can't go in a mail PDF: save it as a JPEG or an 8-bit PNG.")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = (w * bpp * depth + 7) // 8
    px = zlib.decompress(raw)
    rows, prev, pos = [], bytearray(stride), 0
    step = max(1, bpp * depth // 8)
    for _ in range(h):
        f, line = px[pos], bytearray(px[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if f == 1:
            for x in range(step, stride):
                line[x] = (line[x] + line[x - step]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                line[x] = (line[x] + ((line[x - step] if x >= step else 0) + prev[x]) // 2) & 255
        elif f == 4:
            for x in range(stride):
                line[x] = (line[x] + _paeth(line[x - step] if x >= step else 0, prev[x], prev[x - step] if x >= step else 0)) & 255
        rows.append(bytes(line))
        prev = line
    rgb, alpha = bytearray(), bytearray()
    for line in rows:
        if ctype == 3:
            idx = line if depth == 8 else [(line[k // (8 // depth)] >> (8 - depth * (k % (8 // depth) + 1))) & ((1 << depth) - 1) for k in range(w)]
            for k in idx[:w]:
                rgb += pal[3 * k:3 * k + 3]
                alpha.append(trns[k] if trns and k < len(trns) else 255)
        elif ctype == 6:
            for x in range(0, w * 4, 4):
                rgb += line[x:x + 3]
                alpha.append(line[x + 3])
        elif ctype == 4:
            for x in range(0, w * 2, 2):
                rgb += bytes((line[x],) * 3)
                alpha.append(line[x + 1])
        else:  # gray or RGB with a transparent color (tRNS)
            rgb += line if ctype == 2 else bytes(v for g in line for v in (g, g, g))
            alpha += b"\xff" * w
    has_alpha = any(a != 255 for a in alpha)
    head = f"/Width {w} /Height {h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode"
    return {"head": head, "w": w, "h": h}, zlib.compress(bytes(rgb), 6), zlib.compress(bytes(alpha), 6) if has_alpha else None


def load_image(data, cache_key=None):
    """(info {head, w, h}, stream, alpha stream or None) for a JPEG or PNG; cached by cache_key."""
    if cache_key and cache_key in IMAGE_CACHE:
        return IMAGE_CACHE[cache_key]
    out = _jpeg(data) if data[:2] == b"\xff\xd8" else _png(data)
    if cache_key:
        if len(IMAGE_CACHE) >= IMAGE_CACHE_MAX:
            IMAGE_CACHE.pop(next(iter(IMAGE_CACHE)))
        IMAGE_CACHE[cache_key] = out
    return out


# --- the document --------------------------------------------------------------------------------------------------
class Page:
    """One page, drawn in inches from the top left (PDF's own origin is the bottom left, in points)."""

    def __init__(self, doc, w, h):
        self.doc, self.w, self.h, self.ops, self.images = doc, w, h, [], {}

    def _y(self, y):
        return (self.h - y) * 72

    def rect(self, x, y, w, h, color):
        r, g, b = _color(color)
        self.ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg {x * 72:.2f} {self._y(y + h):.2f} {w * 72:.2f} {h * 72:.2f} re f")

    def circle(self, cx, cy, rad, color, opacity=None):
        r, g, b = _color(color)
        k = 0.5523 * rad * 72
        X, Y, R = cx * 72, self._y(cy), rad * 72
        gs = f"/{self.doc.alpha(opacity)} gs " if opacity is not None else ""
        self.ops.append(f"q {gs}{r:.3f} {g:.3f} {b:.3f} rg {X + R:.2f} {Y:.2f} m {X + R:.2f} {Y + k:.2f} {X + k:.2f} {Y + R:.2f} {X:.2f} {Y + R:.2f} c "
                        f"{X - k:.2f} {Y + R:.2f} {X - R:.2f} {Y + k:.2f} {X - R:.2f} {Y:.2f} c {X - R:.2f} {Y - k:.2f} {X - k:.2f} {Y - R:.2f} {X:.2f} {Y - R:.2f} c "
                        f"{X + k:.2f} {Y - R:.2f} {X + R:.2f} {Y - k:.2f} {X + R:.2f} {Y:.2f} c f Q")

    def text(self, x, y, s, size, color="#111827", bold=False, width=None, leading=1.3, align="left", max_lines=None):
        """Text whose first line's top is at y (inches); wrapped to width. Returns the y under the last line."""
        lines = wrap(s, size, width * 72, bold) if width else str(s or "").split("\n")
        if max_lines:
            lines = lines[:max_lines]
        r, g, b = _color(color)
        font = "F2" if bold else "F1"
        lh = size * leading / 72
        for k, line in enumerate(lines):
            base = y + k * lh + size * 0.8 / 72  # the baseline: the cap height under the top
            dx = 0
            if align == "center" and width:
                dx = (width * 72 - text_width(line, size, bold)) / 2
            self.ops.append(f"BT /{font} {size:.2f} Tf {r:.3f} {g:.3f} {b:.3f} rg {x * 72 + dx:.2f} {self._y(base):.2f} Td ("
                            + _pdf_text(line).decode("latin-1") + ") Tj ET")
        return y + len(lines) * lh

    def image(self, img, x, y, w, h, fit="cover"):
        """An image (load_image's) in the box: cover crops it to fill the box, contain fits it whole."""
        info = img[0]
        name = self.doc.image(img)
        self.images[name] = True
        iw, ih = info["w"], info["h"]
        s = max(w / iw, h / ih) if fit == "cover" else min(w / iw, h / ih)
        dw, dh = iw * s, ih * s
        dx, dy = x + (w - dw) / 2, y + (h - dh) / 2
        self.ops.append(f"q {x * 72:.2f} {self._y(y + h):.2f} {w * 72:.2f} {h * 72:.2f} re W n "
                        f"{dw * 72:.3f} 0 0 {dh * 72:.3f} {dx * 72:.3f} {self._y(dy + dh):.3f} cm /{name} Do Q")

    def qr(self, url, x, y, size):
        """The QR code, black squares on white, its quiet zone inside size."""
        q = segno.make_qr(url, error="m")
        m = [list(row) for row in q.matrix]
        n = len(m) + 8
        u = size / n
        self.rect(x, y, size, size, "#ffffff")
        cells = []
        for r, row in enumerate(m):
            c = 0
            while c < len(row):
                if row[c]:
                    start = c
                    while c < len(row) and row[c]:
                        c += 1
                    cells.append(f"{(x + (start + 4) * u) * 72:.3f} {self._y(y + (r + 5) * u):.3f} {(c - start) * u * 72:.3f} {u * 72:.3f} re")
                else:
                    c += 1
        self.ops.append("0 0 0 rg " + " ".join(cells) + " f")


class Document:
    def __init__(self):
        self.pages, self._images, self._alphas = [], [], {}

    def page(self, w, h):
        p = Page(self, w, h)
        self.pages.append(p)
        return p

    def image(self, img):
        for k, (x, _) in enumerate(self._images):
            if x is img:
                return f"Im{k}"
        self._images.append((img, None))
        return f"Im{len(self._images) - 1}"

    def alpha(self, a):
        name = f"GA{int(round(a * 100))}"
        self._alphas[name] = a
        return name

    def bytes(self):
        objs = []  # each object's bytes; ids start at 1

        def add(b):
            objs.append(b if isinstance(b, bytes) else b.encode("latin-1"))
            return len(objs)

        def stream(head, data):
            return add(f"<< {head} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream")

        f1 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        ims = []
        for img, _ in self._images:
            info, data, alpha = img
            smask = ""
            if alpha is not None:
                a = stream(f"/Type /XObject /Subtype /Image /Width {info['w']} /Height {info['h']} /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode", alpha)
                smask = f" /SMask {a} 0 R"
            ims.append(stream(f"/Type /XObject /Subtype /Image {info['head']}{smask}", data))
        gs = " ".join(f"/{k} << /Type /ExtGState /ca {v:.2f} /CA {v:.2f} >>" for k, v in self._alphas.items())
        xo = " ".join(f"/Im{k} {o} 0 R" for k, o in enumerate(ims))
        res = add(f"<< /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> /XObject << {xo} >> /ExtGState << {gs} >> >>")
        pages_id = len(objs) + 1 + 2 * len(self.pages)
        kids = []
        for p in self.pages:
            c = stream("/Filter /FlateDecode", zlib.compress("\n".join(p.ops).encode("latin-1"), 6))
            kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {p.w * 72:.2f} {p.h * 72:.2f}] /Resources {res} 0 R /Contents {c} 0 R >>"))
        add(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>")
        cat = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offs = []
        for k, o in enumerate(objs, 1):
            offs.append(len(out))
            out += f"{k} 0 obj\n".encode() + o + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
        out += f"trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        return bytes(out)


# --- what's printed ------------------------------------------------------------------------------------------------
class _Text:
    """Collects the words of a standard design (postcards.front, back, letter) by where they sit."""

    def __init__(self, html):
        from html.parser import HTMLParser
        self.found = {}
        stack = []
        found = self.found

        class P(HTMLParser):
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == "img" and "image" not in found and a.get("src", "").startswith("http") and "{{" not in a.get("src", ""):
                    found["image"] = a["src"]
                if tag not in ("br", "img", "meta", "link"):
                    stack.append((tag, (a.get("class") or "").split()))

            def handle_endtag(self, tag):
                if stack:
                    stack.pop()

            def handle_data(self, data):
                d = data.strip()
                if not d or not stack:
                    return
                tag, cls = stack[-1]
                key = "h1" if tag == "h1" else "p" if tag == "p" else "li" if tag == "li" else "b" if tag == "b" else (cls[0] if cls else tag)
                found.setdefault(key, []).append(d)

        try:
            P().feed(html or "")
        except Exception as err:  # a design this can't read: the starter words
            log("mailpdf_read_failed", error=repr(err)[:200])


def copy_from_design(design):
    """The words (and the front's image) of a design: the standard design's parts, or a picture's image."""
    front, back = _Text(design.get("front_html") or design.get("html") or "").found, _Text(design.get("back_html") or "").found
    letter = design.get("mail_type") == "letter"
    if letter:
        back = front
    out = {}
    one = lambda d, k: " ".join(d.get(k) or []) or None  # noqa: E731
    out["kicker"], out["headline"], out["sub"], out["front_foot"] = one(front, "k"), one(front, "h1"), one(front, "sub"), one(front, "foot")
    out["greeting"], out["cta"] = one(back, "hi"), (back.get("b") or [None])[0]
    paras = back.get("p") or []
    if paras:
        out["intro"], out["body"] = paras[0], " ".join(paras[1:])
    if back.get("li"):
        out["bullets"] = back["li"][:4]
    if back.get("fine"):
        out["footer"] = " ".join(back["fine"])
    if front.get("image") and not out["headline"]:
        out["image_url"] = front["image"]
    if _Text(design.get("back_html") or "").found.get("image"):
        out["back_image_url"] = _Text(design.get("back_html") or "").found["image"]
    return {k: v for k, v in out.items() if v}


def creative_of(step, design, version=None):
    """What a piece prints: the step's (or the version's) creative, else the words read from its design, else the
    standard words. {headline, kicker, sub, front_foot, greeting, intro, body, bullets, cta, cta_note, footer,
    offer_code, image_asset_id or image_url, back_image_url, template_id}."""
    own = (version or {}).get("creative") if version is not None and version is not step else None
    c = dict(own or step.get("creative") or {})
    read = copy_from_design(design) if any(design.get(k) for k in ("front_html", "back_html", "html")) else {}
    out = {**postcards.STARTER, **read, **{k: v for k, v in c.items() if v not in (None, "", [])}}
    if c.get("image_asset_id"):
        out.pop("image_url", None)
    return out


def merge(text, values):
    """{{first_name}}, {{account_name}}... in plain text (values: directmail.merge_values unescaped)."""
    return re.sub(r"\{\{\s*(account:\w+|\w+)\s*\}\}", lambda m: str(values.get(m.group(1), "")), str(text or ""))


def build(design, creative, values, images, qr_url, short_link):
    """The piece's PDF. design: directmail.design_of; creative: creative_of; values: plain merge values (first_name,
    account_name, brand_color, brand_ink, site...); images: {"front": load_image or None, "back": ..., "logo": ...};
    qr_url: what the QR code opens (the scan link); short_link: the link as printed (host/m/CODE)."""
    c = {k: (merge(v, values) if isinstance(v, str) else [merge(x, values) for x in v] if isinstance(v, list) else v) for k, v in creative.items()}
    brand, ink = values.get("brand_color") or "#4f46e5", values.get("brand_ink") or "#ffffff"
    doc = Document()
    offer = str(c.get("offer_code") or "").strip()
    if design.get("mail_type") == "letter":
        _letter(doc, c, brand, images, qr_url, short_link, offer, values)
        return doc.bytes()
    size = design.get("size") if design.get("size") in postcards.SIZES else "4x6"
    tw, th = postcards.SIZES[size]
    pw, ph = tw + 2 * BLEED, th + 2 * BLEED
    s, m = th / 6, BLEED + postcards.SAFE
    # the front
    f = doc.page(pw, ph)
    if images.get("front"):
        f.image(images["front"], 0, 0, pw, ph, "cover")
        if c.get("headline") and (creative.get("headline") or not c.get("image_url")):  # its own headline on the picture: a band at the foot
            lines = wrap(c["headline"], 22 * s, (pw - 2 * m) * 72, True)[:2]
            band = 0.25 * s + len(lines) * 22 * s * 1.15 / 72
            f.rect(0, ph - BLEED - band - 0.2 * s, pw, band + 0.2 * s + BLEED, brand)
            f.text(m, ph - BLEED - band - 0.05 * s, "\n".join(lines), 22 * s, ink, True, leading=1.15)
    else:
        f.rect(0, 0, pw, ph, brand)
        f.circle(pw + 0.9 * s, -0.5 * s, 2.3 * s, ink, 0.1)
        f.circle(pw - 2.4 * s, ph + 0.3 * s, 1.5 * s, ink, 0.07)
        y = m
        if images.get("logo"):
            f.rect(m, m, 2.2 * s, 0.62 * s, "#ffffff")
            f.image(images["logo"], m + 0.12 * s, m + 0.1 * s, 2.2 * s - 0.24 * s, 0.42 * s, "contain")
        else:
            f.text(m, m + 0.1 * s, values.get("account_name") or "", 15 * s, ink, True, width=tw * 0.7)
        y = ph * 0.34
        y = f.text(m, y, c.get("kicker") or "", 21 * s, ink, True, width=tw * 0.72, max_lines=2)
        y = f.text(m, y + 0.06 * s, c.get("headline") or "", 40 * s, ink, True, width=tw * 0.72, leading=1.08, max_lines=3)
        f.text(m, y + 0.15 * s, c.get("sub") or "", 13.5 * s, ink, width=min(tw * 0.72, 5.4 * s), max_lines=3)
        f.text(m, ph - m - 0.2 * s, c.get("front_foot") or "", 11 * s, ink, True, width=tw * 0.8, max_lines=1)
    # the back: the message on the left; the right side blank for the address block and postage
    b = doc.page(pw, ph)
    zw, _ = postcards.ADDRESS_ZONE[size]
    left = m + 0.12
    col = BLEED + tw - zw - postcards.CLEAR - left
    narrow = col < 2.5
    if images.get("back"):
        b.image(images["back"], 0, 0, pw, ph, "cover")
        b.rect(BLEED + tw - zw - postcards.CLEAR, 0, zw + postcards.CLEAR + BLEED, ph, "#ffffff")  # ink-free for the address
        b.rect(left - 0.1, ph - m - 1.6, col + 0.2, 1.6, "#ffffff")
    else:
        b.rect(0, 0, pw, ph, "#ffffff")
        b.rect(0, 0, BLEED + 0.14, ph, brand)
        pf = (10.5 if not narrow else 8) * s
        y = b.text(left, m, c.get("greeting") or "", 17 * s, "#111827", True, width=col, max_lines=1)
        paras = [c.get("intro")] + ([c.get("body")] if c.get("body") and not narrow else [])
        for p in paras:
            y = b.text(left, y + 0.08 * s, p or "", pf, "#1f2937", width=col, leading=1.38, max_lines=6)
        y += 0.06 * s
        for item in (c.get("bullets") or [])[:4]:
            b.circle(left + 0.05 * s, y + 0.1 * s, 0.05 * s, brand)
            y = b.text(left + 0.2 * s, y + 0.05 * s, item, pf, "#1f2937", True, width=col - 0.2 * s, max_lines=2)
    qr = 1.15
    qy = ph - m - qr - (0.42 if offer else 0.25)
    b.qr(qr_url, left, qy, qr)
    tx, tw2 = (left, col) if narrow else (left + qr + 0.16, col - qr - 0.16)
    ty = qy + qr + 0.05 if narrow else qy + 0.1
    if not narrow:
        ty = b.text(tx, ty, c.get("cta") or "", (11 if not narrow else 8.5) * s, "#111827", True, width=tw2, max_lines=2)
        ty = b.text(tx, ty, c.get("cta_note") or "", 9.5 * s, "#1f2937", width=tw2, max_lines=2)
    ty = b.text(tx, ty + 0.04, f"Or visit {short_link}", (9.5 if not narrow else 7.5) * s, "#111827", True, width=tw2, max_lines=2)
    if offer:
        b.text(tx, ty + 0.04, f"Use code {offer}", 9.5 * s, brand if brand.lower() != "#ffffff" else "#111827", True, width=tw2, max_lines=1)
    b.text(left, ph - m - 0.18, c.get("footer") or "", max(5.5, 7 * s), "#6b7280", width=col, leading=1.35, max_lines=2)
    return doc.bytes()


def _letter(doc, c, brand, images, qr_url, short_link, offer, values):
    p = doc.page(8.5, 11)
    x, w = 0.75, 7.0
    y = LETTER_ADDRESS
    if images.get("logo"):
        p.image(images["logo"], x, y, 2.6, 0.5, "contain")
        y += 0.6
    else:
        y = p.text(x, y, values.get("account_name") or "", 16, "#1f2937", True, width=w) + 0.1
    y = p.text(x, y + 0.15, f"{c.get('kicker') or ''} {c.get('headline') or ''}".strip(), 22, brand, True, width=w, leading=1.15, max_lines=3)
    y = p.text(x, y + 0.2, c.get("greeting") or "", 13, "#1f2937", True, width=w)
    for para in [c.get("intro")] + ([c.get("body")] if c.get("body") else []):
        y = p.text(x, y + 0.1, para or "", 11.5, "#1f2937", width=w, leading=1.45)
    for item in (c.get("bullets") or [])[:5]:
        p.circle(x + 0.1, y + 0.16, 0.04, brand)
        y = p.text(x + 0.25, y + 0.05, item, 11.5, "#1f2937", width=w - 0.25, leading=1.45)
    if images.get("front") and y < 6.5:
        p.image(images["front"], x, y + 0.2, w, min(3.0, 9.0 - y), "contain")
        y += min(3.2, 9.2 - y)
    y = min(max(y + 0.3, 7.0), 8.6)
    p.qr(qr_url, x, y, 1.3)
    ty = p.text(x + 1.5, y + 0.15, c.get("cta") or "", 12, "#111827", True, width=w - 1.5)
    ty = p.text(x + 1.5, ty, c.get("cta_note") or "", 11, "#1f2937", width=w - 1.5)
    ty = p.text(x + 1.5, ty + 0.05, f"Or visit {short_link}", 11, "#111827", True, width=w - 1.5)
    if offer:
        p.text(x + 1.5, ty + 0.05, f"Use code {offer}", 11, brand, True, width=w - 1.5)
    p.text(x, 10.2, c.get("footer") or "", 8.5, "#6b7280", width=w, max_lines=2)
