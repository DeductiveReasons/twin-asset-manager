"""Sample assets, so a new asset manager isn't empty: two brands, a few images (drawn here), headers and a footer, three
emails and two mail pieces filed under Member Acquisition > Registration, and three destinations (Braze and a print
partner's API, both dry runs until they're given a key, and a package link). Everything is tagged "sample". Made once,
the first time the asset manager is opened with nothing in it (SETTINGS / seeded). Sample ads (two images, an ad and
a Meta Ads destination) came later, so they're made on their own, once, wherever the first samples are
(SETTINGS / seeded_ads)."""
import struct
import zlib

from . import blocks, destinations, images, kit, messages, postcards
from .common import iso


def _png(w, h, pixel):
    """A PNG from pixel(x, y) -> (r, g, b)."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(pixel(x, y))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def hero(c1, c2, w=600, h=250):
    """A soft two-color picture with two circles, for the top of an email or the front of a postcard."""
    def px(x, y):
        base = _mix(c1, c2, (x / w) * 0.7 + (y / h) * 0.3)
        for cx, cy, r, lift in ((w * 0.82, h * 0.2, h * 0.75, 0.16), (w * 0.62, h * 1.05, h * 0.5, 0.1)):
            if (x - cx) ** 2 + (y - cy) ** 2 < r * r:
                base = _mix(base, (255, 255, 255), lift)
        return base
    return _png(w, h, px)


def logo(c1, c2, w=240, h=80):
    """Two overlapping circles on white: a stand-in logo."""
    def px(x, y):
        a = (x - w * 0.4) ** 2 + (y - h / 2) ** 2 < (h * 0.36) ** 2
        b = (x - w * 0.6) ** 2 + (y - h / 2) ** 2 < (h * 0.36) ** 2
        return _mix(c1, c2, 0.5) if a and b else c1 if a else c2 if b else (255, 255, 255)
    return _png(w, h, px)


def seed(ctx):
    """Makes the sample assets, once. Returns whether it made any."""
    made = False
    user, ctx.user = ctx.user, "sample assets"
    try:
        if not (ctx.repo.get("SETTINGS", "seeded") or ctx.repo.query("MSG", 1) or ctx.repo.query("ASSET", 1)):
            ctx.repo.put({"pk": "SETTINGS", "sk": "seeded", "at": iso(ctx.clock())})
            _seed(ctx)
            made = True
        if ctx.repo.get("SETTINGS", "seeded") and not ctx.repo.get("SETTINGS", "seeded_ads"):
            ctx.repo.put({"pk": "SETTINGS", "sk": "seeded_ads", "at": iso(ctx.clock())})
            _seed_ads(ctx)
            made = True
    finally:
        ctx.user = user
    return made


def _seed_ads(ctx):
    indigo, lilac = (79, 70, 229), (165, 180, 252)
    square = images.add(ctx, "Ad square: You may be eligible", hero(indigo, lilac, 540, 540), tags=["sample", "ad", "square"], alt="You may be eligible for Twin")
    wide = images.add(ctx, "Ad landscape: You may be eligible", hero(indigo, lilac, 600, 314), tags=["sample", "ad", "landscape"], alt="You may be eligible for Twin")
    messages.create(ctx, {
        "channel": "ad", "name": "New leads ad: You may be eligible", "platform": "meta", "stage": "Member Acquisition", "objective": "Registration", "lifecycle": "New leads",
        "program": "T2D", "journey": "T2D New leads: Low acuity", "tags": ["sample", "paid-social"], "headline": "You may be eligible for Twin",
        "primary_text": "Lower your blood sugar with a plan built around your own body. Available at no cost through {{account:name}}.",
        "link_description": "Check in two minutes", "cta": "Check eligibility", "landing_url": "https://www.twinhealth.com/start",
        "images": [{"asset_id": square}, {"asset_id": wide}]})
    destinations.create(ctx, {"kind": "meta", "name": "Meta Ads", "notes": "A dry run until it has the ad account id and a system user's access token (ads_management)."})


def _seed(ctx):
    indigo, lilac, teal, mint, amber = (79, 70, 229), (165, 180, 252), (13, 148, 136), (153, 246, 228), (217, 119, 6)
    twin_logo = images.add(ctx, "Twin Health logo", logo(indigo, lilac), tags=["sample", "logo"], alt="Twin Health")
    acme_logo = images.add(ctx, "Northwind Health Plan logo", logo(teal, mint), tags=["sample", "logo", "partner"], alt="Northwind Health Plan")
    hero_a = images.add(ctx, "Hero: a fresh start", hero(indigo, lilac), tags=["sample", "hero", "registration"], alt="A fresh start with Twin")
    hero_b = images.add(ctx, "Hero: your results", hero(teal, mint), tags=["sample", "hero", "t2d"], alt="See what your numbers could look like")
    hero_c = images.add(ctx, "Postcard front", hero(amber, (254, 243, 199), 900, 600), tags=["sample", "print"], alt="Postcard front")

    kit.ensure_defaults(ctx)
    for hid in ("hdr_cobranded", "hdr_twin"):
        ctx.repo.update("HEADER", hid, {"logo_asset_id": twin_logo})
    ctx.repo.update("FOOTER", "ftr_default", {"background": "#f3f4f6", "privacy_url": "https://www.twinhealth.com/privacy",
                                              "sent_by": "Twin Health, 2525 Charleston Rd, Mountain View, CA 94043"})
    kit.create(ctx, "brand", {"name": "Twin Health", "brand_color": "#4f46e5", "logo_asset_id": twin_logo, "tags": ["sample"],
                              "content": {"landing_page_url": "https://www.twinhealth.com/start", "support_phone": "1-800-555-0100"}})
    kit.create(ctx, "brand", {"name": "Northwind Health Plan", "brand_color": "#0d9488", "logo_asset_id": acme_logo, "tags": ["sample", "partner"],
                              "content": {"landing_page_url": "https://www.twinhealth.com/northwind", "support_phone": "1-800-555-0199"}})

    cta = blocks.create(ctx, {"name": "CTA: Check my eligibility", "tags": ["sample", "cta", "registration"],
                              "block": {"type": "button", "text": "Check my eligibility", "url": "{{account:landing_page_url}}", "color": ""}})
    fine = blocks.create(ctx, {"name": "Fine print: no cost to you", "tags": ["sample", "legal"],
                               "block": {"type": "text", "size": "small", "text": "Twin is available at no cost to eligible members of {{account:name}}. Questions? Call {{account:support_phone}}."}})

    def linked(x):
        return {**x["block"], "content_block_id": x["content_block_id"]}
    filing = {"stage": "Member Acquisition", "objective": "Registration", "program": "T2D"}
    tracking = {"enabled": True, "source": "", "medium": "", "campaign": "", "content": "", "term": ""}
    e1 = messages.create(ctx, {
        "channel": "email", "name": "New leads 1: You're eligible", "subject": "{{${first_name} | default: 'Hi'}}, you're eligible for Twin", "preheader": "A program built around your own numbers.",
        **filing, "lifecycle": "New leads", "journey": "T2D New leads: Low acuity", "campaign_id": "T2D-NL-LOW-01", "tags": ["sample", "welcome"], "link_tracking": tracking,
        "blocks": [{"type": "image", "asset_id": hero_a, "alt": "A fresh start with Twin", "width": "full", "link": ""},
                   {"type": "heading", "text": "You're eligible for Twin", "level": 1},
                   {"type": "text", "text": "Hi {{${first_name} | default: 'there'}},\n\n{{account:name}} has partnered with Twin Health to help you take control of your blood sugar, with a care team and a plan built around your own body."},
                   linked(cta), linked(fine)]})
    e2 = messages.create(ctx, {
        "channel": "email", "name": "New leads 2: How it works", "subject": "How Twin works, in three steps", "preheader": "Sensors, a plan made for you, and a care team.",
        **filing, "lifecycle": "New leads", "journey": "T2D New leads: Low acuity", "campaign_id": "T2D-NL-LOW-02", "tags": ["sample", "education"], "link_tracking": tracking,
        "blocks": [{"type": "image", "asset_id": hero_b, "alt": "See what your numbers could look like", "width": "full", "link": ""},
                   {"type": "heading", "text": "Three steps to a healthier metabolism", "level": 1},
                   {"type": "text", "text": "**1. Sensors** show how your body responds to food, sleep and activity.\n**2. Your plan** is built from those numbers.\n**3. Your care team** helps you stick with it."},
                   linked(cta), linked(fine)]})
    messages.create(ctx, {
        "channel": "email", "name": "Aged leads: Still interested?", "subject": "Still thinking about Twin?", "preheader": "Your spot is open. It takes five minutes.",
        **filing, "lifecycle": "Aged leads", "journey": "T2D Aged leads: Low acuity", "campaign_id": "T2D-AL-LOW-01", "tags": ["sample", "nudge"], "link_tracking": tracking,
        "blocks": [{"type": "heading", "text": "Your spot is still open", "level": 1},
                   {"type": "text", "text": "Hi {{${first_name} | default: 'there'}},\n\nYou looked at Twin a while ago. Registering takes about five minutes, and it's covered by {{account:name}}."},
                   linked(cta), linked(fine)]})
    m1 = messages.create(ctx, {
        "channel": "direct_mail", "name": "New leads postcard: You're eligible", "mail_type": "postcard", "size": "6x9", **filing, "lifecycle": "New leads",
        "journey": "T2D New leads: Low acuity", "tags": ["sample", "postcard"], "landing_url": "https://www.twinhealth.com/start",
        "creative": {"headline": "{{first_name}}, you're eligible for Twin", "offer_code": "", "image_asset_id": ""},
        **postcards.design("postcard", "6x9", {
            "kicker": "A benefit from {{account_name}}", "headline": "You're eligible for Twin.", "sub": "A program built around your own numbers, at no cost to you.",
            "intro": "Twin helps people with type 2 diabetes lower their blood sugar with a plan made for their own body.",
            "bullets": ["Sensors that show how your body responds", "A plan built from your numbers", "A care team that knows you"], "cta": "Scan to check your eligibility."})})
    messages.create(ctx, {
        "channel": "direct_mail", "name": "Lost leads letter: We saved your place", "mail_type": "letter", **filing, "lifecycle": "Lost leads", "journey": "T2D Lost leads: High acuity",
        "tags": ["sample", "letter"], "landing_url": "https://www.twinhealth.com/start", "creative": {"headline": "", "offer_code": "", "image_asset_id": hero_c},
        **postcards.design("letter", "", {
            "kicker": "{{first_name}},", "headline": "we saved your place.", "intro": "A while ago you started to register for Twin and didn't finish. Your place is still here.",
            "bullets": ["No cost to you through {{account_name}}", "Five minutes to finish registering"], "cta": "Scan to pick up where you left off."})})
    for mid in (e1["id"], e2["id"], m1["id"]):
        messages.update(ctx, mid, {"status": "approved"})

    destinations.create(ctx, {"kind": "braze", "name": "Braze", "settings": {"rest_endpoint": "https://rest.iad-01.braze.com"},
                              "notes": "A dry run until it has an API key (Braze: Settings > APIs and Identifiers; it needs templates.email.create, .update and .list, "
                                       "and content_blocks.create, .update and .list). Tags must be in Braze already (Settings > Tags): the Tags page here lists them."})
    destinations.create(ctx, {"kind": "webhook", "name": "Print partner API", "notes": "A dry run until it has the partner's endpoint and key."})
    destinations.create(ctx, {"kind": "share", "name": "Agency package link", "settings": {"days": 14}})
