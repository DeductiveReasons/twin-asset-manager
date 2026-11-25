"""The routes the page calls. handle() takes a request and returns (status, what to send back): a dict (sent as JSON)
or a Raw (a file or a redirect: the public links). Who's asking is ctx.user: the person signed in (AWS), or "local"."""
import re

from . import blocks, delivery, destinations, images, kit, messages, tags
from .common import Problem, Raw

ROUTES = []


def route(method, pattern, public=False):
    def add(fn):
        ROUTES.append((method, re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$"), fn, public))
        return fn
    return add


def is_public(method, path):
    return any(public and m == method and rx.match(path) for m, rx, _, public in ROUTES)


def handle(ctx, method, path, query=None, body=None):
    for m, rx, fn, _ in ROUTES:
        hit = rx.match(path) if m == method else None
        if hit:
            try:
                return 200, fn(ctx, {"query": query or {}, "body": body if isinstance(body, dict) else {}}, **hit.groupdict())
            except Problem as err:
                return err.status, {"error": err.message}
    return 404, {"error": "No such address."}


@route("GET", "/api/me")
def me(ctx, req):
    return {"user": ctx.user, "site": ctx.site, "statuses": messages.STATUSES, "channels": messages.CHANNELS, "taxonomy": tags.get_taxonomy(ctx),
            "filing": [{"field": f, "list": lst, "label": label} for f, (lst, label) in tags.FILING.items()],
            "asset_types": [{"type": t, "name": destinations.TYPE_NAMES[t]} for t in destinations.ASSET_TYPES], "brands": kit.brands(ctx),
            "ad": {"platforms": [{"id": k, "name": v[0], "limits": {"headline": v[3], "primary_text": v[4], "description": v[5]}} for k, v in messages.AD_PLATFORMS.items()],
                   "ctas": [c for c in messages.AD_CTAS if c], "placements": [{"id": k, "name": v[0]} for k, v in messages.AD_PLACEMENTS.items()]}}


@route("GET", "/api/overview")
def overview(ctx, req):
    msgs = ctx.repo.query("MSG")
    stale = delivery.out_of_date(ctx)
    return {"emails": sum(1 for m in msgs if m.get("channel") == "email" and m.get("status") != "archived"),
            "direct_mail": sum(1 for m in msgs if m.get("channel") == "direct_mail" and m.get("status") != "archived"),
            "ads": sum(1 for m in msgs if m.get("channel") == "ad" and m.get("status") != "archived"),
            "approved": sum(1 for m in msgs if m.get("status") == "approved"), "in_review": sum(1 for m in msgs if m.get("status") == "in_review"),
            "images": sum(1 for a in ctx.repo.query("ASSET") if a.get("status") == "ready"), "content_blocks": len(ctx.repo.query("CBLOCK")),
            "destinations": len(ctx.repo.query("DEST")), "deliveries": len(ctx.repo.query("DELIVERY")), "out_of_date": stale}


# --- messages ------------------------------------------------------------------------------------------------------
@route("GET", "/api/messages")
def msg_list(ctx, req):
    return {"messages": messages.list_messages(ctx, req["query"])}


@route("POST", "/api/messages")
def msg_create(ctx, req):
    return messages.create(ctx, req["body"])


@route("POST", "/api/preview")
def msg_preview(ctx, req):
    return messages.preview(ctx, req["body"])


@route("GET", "/api/messages/{mid}")
def msg_get(ctx, req, mid):
    return messages.get(ctx, mid)


@route("PATCH", "/api/messages/{mid}")
def msg_update(ctx, req, mid):
    return messages.update(ctx, mid, req["body"])


@route("DELETE", "/api/messages/{mid}")
def msg_delete(ctx, req, mid):
    return messages.delete(ctx, mid)


@route("POST", "/api/messages/{mid}/copy")
def msg_copy(ctx, req, mid):
    return messages.copy(ctx, mid)


@route("GET", "/api/messages/{mid}/versions")
def msg_versions(ctx, req, mid):
    return {"versions": messages.versions(ctx, mid)}


@route("POST", "/api/messages/{mid}/restore")
def msg_restore(ctx, req, mid):
    return messages.restore(ctx, mid, req["body"].get("version"))


# --- images --------------------------------------------------------------------------------------------------------
@route("GET", "/api/images")
def img_list(ctx, req):
    return {"images": images.list_images(ctx, req["query"].get("search") or "", req["query"].get("tag") or "")}


@route("POST", "/api/images")
def img_start(ctx, req):
    return images.start_upload(ctx, req["body"])


@route("POST", "/api/images/{aid}/finish")
def img_finish(ctx, req, aid):
    return images.finish_upload(ctx, aid)


@route("GET", "/api/images/{aid}")
def img_get(ctx, req, aid):
    return {**images.get(ctx, aid), "sent_to": delivery.sent_to(ctx, aid, 1)}


@route("PATCH", "/api/images/{aid}")
def img_update(ctx, req, aid):
    return images.update(ctx, aid, req["body"])


@route("DELETE", "/api/images/{aid}")
def img_delete(ctx, req, aid):
    return images.delete(ctx, aid)


# --- content blocks ------------------------------------------------------------------------------------------------
@route("GET", "/api/content-blocks")
def cb_list(ctx, req):
    q = req["query"]
    return {"blocks": blocks.list_library(ctx, q.get("search") or "", q.get("type") or "", q.get("tag") or "")}


@route("POST", "/api/content-blocks")
def cb_create(ctx, req):
    return blocks.create(ctx, req["body"])


@route("GET", "/api/content-blocks/{cb}")
def cb_get(ctx, req, cb):
    x = blocks.get(ctx, cb)
    return {**x, "sent_to": delivery.sent_to(ctx, cb, x["version"])}


@route("PATCH", "/api/content-blocks/{cb}")
def cb_update(ctx, req, cb):
    return blocks.update(ctx, cb, req["body"])


@route("DELETE", "/api/content-blocks/{cb}")
def cb_delete(ctx, req, cb):
    return blocks.delete(ctx, cb)


# --- the brand kit -------------------------------------------------------------------------------------------------
@route("GET", "/api/kit")
def kit_list(ctx, req):
    return kit.listing(ctx)


@route("POST", "/api/kit/{kind}")
def kit_create(ctx, req, kind):
    return kit.create(ctx, kind, req["body"])


@route("PATCH", "/api/kit/{kind}/{xid}")
def kit_update(ctx, req, kind, xid):
    return kit.update(ctx, kind, xid, req["body"])


@route("DELETE", "/api/kit/{kind}/{xid}")
def kit_delete(ctx, req, kind, xid):
    return kit.delete(ctx, kind, xid)


# --- tags ----------------------------------------------------------------------------------------------------------
@route("GET", "/api/tags")
def tag_index(ctx, req):
    return tags.index(ctx)


@route("POST", "/api/taxonomy")
def taxonomy_set(ctx, req):
    return tags.set_taxonomy(ctx, req["body"])


# --- destinations and deliveries -----------------------------------------------------------------------------------
@route("GET", "/api/destinations")
def dest_list(ctx, req):
    return {"destinations": destinations.list_destinations(ctx), "kinds": destinations.kinds()}


@route("POST", "/api/destinations")
def dest_create(ctx, req):
    return destinations.create(ctx, req["body"])


@route("PATCH", "/api/destinations/{did}")
def dest_update(ctx, req, did):
    return destinations.update(ctx, did, req["body"])


@route("DELETE", "/api/destinations/{did}")
def dest_delete(ctx, req, did):
    return destinations.delete(ctx, did)


@route("POST", "/api/destinations/{did}/test")
def dest_test(ctx, req, did):
    return destinations.test(ctx, did)


@route("POST", "/api/destinations/{did}/sync")
def dest_sync(ctx, req, did):
    return delivery.sync_all(ctx, did)


@route("GET", "/api/deliveries")
def dlv_list(ctx, req):
    return {"deliveries": delivery.list_deliveries(ctx, req["query"])}


@route("GET", "/api/deliveries/preview")
def dlv_preview(ctx, req):
    return delivery.preview(ctx, req["query"].get("asset_type"), req["query"].get("asset_id") or "")


@route("POST", "/api/deliveries")
def dlv_send(ctx, req):
    return delivery.deliver(ctx, req["body"])


@route("GET", "/p/{token}", public=True)
def public_file(ctx, req, token):
    return delivery.serve(ctx, token)


__all__ = ["handle", "is_public", "Raw"]
