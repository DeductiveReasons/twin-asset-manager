"""Tagging: how every asset is filed and found.

Two things, as in the Marketing Engine:
- Filing (emails, mail pieces and ads): Customer stage > Objective > Lifecycle journey, plus the program, the journey
  the message belongs to and its campaign id (the campaign it runs in: the default utm_campaign and utm_id of its
  links, and a tag wherever it's sent). The lists to choose from are the taxonomy (SETTINGS / taxonomy), changed on the Tags page.
- Tags: free words on anything (images, content blocks, emails, mail pieces, brands), lower case, at most 20 each.

index() adds both up across every kind of asset, so the Tags page shows each tag and filing value with how many
assets carry it, and anything can be found by it."""
from .common import Problem

STAGES = ["Member Acquisition", "Enrollment", "Member"]
OBJECTIVES = ["Registration", "Meeting sign-up", "Enrollment", "First visit", "Engagement", "Retention"]
LIFECYCLES = ["New leads", "Aged leads", "Lost leads"]
PROGRAMS = ["T2D", "PreD", "HW"]
DEFAULT_TAXONOMY = {"stages": STAGES, "objectives": OBJECTIVES, "lifecycles": LIFECYCLES, "programs": PROGRAMS, "journeys": [], "campaigns": []}
# a message's filing field -> the taxonomy list it's chosen from, and what the page calls it
FILING = {"stage": ("stages", "Customer stage"), "objective": ("objectives", "Objective"), "lifecycle": ("lifecycles", "Lifecycle journey"),
          "program": ("programs", "Program"), "journey": ("journeys", "Journey"), "campaign_id": ("campaigns", "Campaign id")}


def get_taxonomy(ctx):
    t = ctx.repo.get("SETTINGS", "taxonomy") or {}
    return {k: t.get(k, list(v)) for k, v in DEFAULT_TAXONOMY.items()}


def set_taxonomy(ctx, body):
    now = get_taxonomy(ctx)
    out = {}
    for k in DEFAULT_TAXONOMY:
        v = body.get(k, now[k])
        if isinstance(v, str):
            v = v.split(",")
        if not isinstance(v, list):
            raise Problem(400, f"{k} is a list of names.")
        out[k] = list(dict.fromkeys(str(x).strip()[:80] for x in v if str(x).strip()))[:60]
    ctx.repo.put({"pk": "SETTINGS", "sk": "taxonomy", **out})
    return out


def filing(ctx, body, partial):
    """A message's filing fields from a request: each empty or any name (one not in the taxonomy yet is added to it,
    so a journey typed in once is offered the next time)."""
    out, tax, grew = {}, None, False
    for field, (lst, _) in FILING.items():
        if partial and field not in body:
            continue
        v = str(body.get(field) or "").strip()[:80]
        out[field] = v
        if v:
            tax = tax or get_taxonomy(ctx)
            if v not in tax[lst]:
                tax[lst] = tax[lst] + [v]
                grew = True
    if grew:
        ctx.repo.put({"pk": "SETTINGS", "sk": "taxonomy", **tax})
    return out


def index(ctx):
    """Every tag and every filing value in use, with how many assets of each kind carry it."""
    tags, filed = {}, {f: {} for f in FILING}

    def count(tag, kind):
        t = tags.setdefault(tag, {"tag": tag, "total": 0, "images": 0, "content_blocks": 0, "emails": 0, "direct_mail": 0, "ads": 0, "brands": 0})
        t[kind] += 1
        t["total"] += 1
    for a in ctx.repo.query("ASSET"):
        if a.get("status") == "ready":
            for t in a.get("tags") or []:
                count(t, "images")
    for c in ctx.repo.query("CBLOCK"):
        for t in c.get("tags") or []:
            count(t, "content_blocks")
    for b in ctx.repo.query("BRAND"):
        for t in b.get("tags") or []:
            count(t, "brands")
    for m in ctx.repo.query("MSG"):
        kind = {"direct_mail": "direct_mail", "ad": "ads"}.get(m.get("channel"), "emails")
        for t in m.get("tags") or []:
            count(t, kind)
        for f in FILING:
            if m.get(f):
                filed[f][m[f]] = filed[f].get(m[f], 0) + 1
    tax = get_taxonomy(ctx)
    return {"tags": sorted(tags.values(), key=lambda t: (-t["total"], t["tag"])), "taxonomy": tax,
            "filing": [{"field": f, "list": lst, "label": label, "values": [{"value": v, "messages": filed[f].get(v, 0)} for v in tax[lst]]}
                       for f, (lst, label) in FILING.items()]}
