"""The asset manager end to end, through the same routes the page calls: python -m unittest discover tests"""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ["TAM_QUIET"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tam import api, demo, destinations  # noqa: E402
from tam.common import Context, FileSecrets, LocalBlobs, MemoryRepo, Raw  # noqa: E402


class Clock:
    def __init__(self):
        self.t = dt.datetime(2026, 11, 25, 15, 0, tzinfo=dt.timezone.utc)

    def __call__(self):
        self.t += dt.timedelta(seconds=1)  # every call a second later, so records made in order sort in order
        return self.t


class Net:
    """Stands in for the network: remembers each request and answers like the destination would."""

    def __init__(self):
        self.calls, self.fail, self.braze_tags = [], None, None  # braze_tags: the tags Braze has (None: any)
        self.braze_blocks = {}  # Content Blocks Braze has already, {name: id}

    def __call__(self, method, url, headers, body):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.fail and self.fail in url:
            return 400, {"message": "no such template"}
        if self.braze_tags is not None and "braze.com" in url and set((body or {}).get("tags") or []) - set(self.braze_tags):
            return 400, {"message": "Tags could not be found"}
        if "graph.facebook.com" in url and url.endswith("/adimages"):
            return 200, {"images": {body["name"]: {"hash": f"hash{len(self.calls)}", "url": "https://scontent.example/x.png"}}}
        if url.endswith("/templates/email/create"):
            return 201, {"email_template_id": f"tpl_{len(self.calls)}", "message": "success"}
        if "/content_blocks/list" in url:
            return 200, {"content_blocks": [{"name": n, "content_block_id": i} for n, i in self.braze_blocks.items()]}
        if url.endswith("/content_blocks/create"):
            if body["name"] in self.braze_blocks:
                return 400, {"message": "Content Block name already exists"}
            return 201, {"content_block_id": f"bcb_{len(self.calls)}", "message": "success"}
        if "api.lob.com" in url and url.endswith("/templates"):
            return 200, {"id": f"tmpl_{len(self.calls)}"}
        if "api.lob.com" in url and url.endswith("/versions"):
            return 200, {"id": f"vrsn_{len(self.calls)}"}
        return 200, {"message": "success", "id": "partner_1"}


class Base(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.clock = Clock()
        self.ctx = Context(MemoryRepo(), LocalBlobs(root / "public", "https://assets.test"), LocalBlobs(root / "files", "https://assets.test"), FileSecrets(),
                           clock=self.clock, site="https://assets.test", user="tester@example.com")
        self.net = self.ctx.http = Net()

    def call(self, method, path, body=None, query=None, status=200):
        got, out = api.handle(self.ctx, method, path, query, body)
        self.assertEqual(got, status, out)
        return out

    def email(self, **more):
        return self.call("POST", "/api/messages", {"channel": "email", "name": "Welcome", "subject": "Welcome to Twin", "preheader": "Start here", **more})

    def dest(self, kind, key="key-1234567890abcd", **settings):
        return self.call("POST", "/api/destinations", {"kind": kind, "name": kind, "settings": settings, **({"api_key": key} if key else {})})

    def send(self, asset_type, asset_id, *dest_ids, brand="", status=200):
        out = self.call("POST", "/api/deliveries", {"asset_type": asset_type, "asset_id": asset_id, "destination_ids": list(dest_ids), "brand_id": brand}, status=status)
        return out["deliveries"] if status == 200 else out


class Messages(Base):
    def test_an_email_is_built_from_the_library_and_versioned(self):
        m = self.email()
        self.assertEqual((m["version"], m["status"], len(m["blocks"])), (1, "draft", 3))
        self.assertTrue(all(b["id"].startswith("blk_") and b["content_block_id"].startswith("cb_") for b in m["blocks"]))
        lib = self.call("GET", "/api/content-blocks")["blocks"]
        self.assertEqual({b["block_type"] for b in lib}, {"heading", "text", "button", "subject", "preheader"})  # the subject line and preheader are blocks too
        # filing and tags: no new version; a name not in the taxonomy yet is added to it
        m2 = self.call("PATCH", f"/api/messages/{m['id']}", {"stage": "Member Acquisition", "journey": "T2D New leads", "tags": "Welcome, t2d ,welcome", "status": "approved"})
        self.assertEqual((m2["version"], m2["tags"], m2["status"]), (1, ["t2d", "welcome"], "approved"))
        self.assertIn("T2D New leads", self.call("GET", "/api/me")["taxonomy"]["journeys"])
        # a change to what it says: a new version, with the one before kept and able to come back
        m3 = self.call("PATCH", f"/api/messages/{m['id']}", {"subject": "Welcome aboard"})
        self.assertEqual(m3["version"], 2)
        self.assertEqual([v["version"] for v in self.call("GET", f"/api/messages/{m['id']}/versions")["versions"]], [2, 1])
        m4 = self.call("POST", f"/api/messages/{m['id']}/restore", {"version": 1})
        self.assertEqual((m4["version"], m4["subject"]), (3, "Welcome to Twin"))
        # the old subject line's block, which no email uses any more, is gone from the library
        self.assertNotIn("Welcome aboard", [b["block"].get("text") for b in self.call("GET", "/api/content-blocks")["blocks"]])

    def test_a_content_block_changed_in_the_library_changes_every_email_that_uses_it(self):
        cta = self.call("POST", "/api/content-blocks", {"name": "CTA", "tags": "cta", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        linked = {**cta["block"], "content_block_id": cta["content_block_id"]}
        a = self.email(blocks=[{"type": "heading", "text": "One"}, linked])
        b = self.email(name="Second", subject="Second", blocks=[{"type": "heading", "text": "Two"}, {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join?lid=2"}])  # written in the email, with its own link ending
        self.assertEqual(self.call("GET", f"/api/content-blocks/{cta['content_block_id']}")["emails"], 2)
        self.assertEqual(b["blocks"][1]["url"], "https://www.twinhealth.com/join?lid=2")  # one block, each email's own link ending
        self.call("DELETE", f"/api/content-blocks/{cta['content_block_id']}", status=409)  # in use
        self.call("POST", "/api/content-blocks", {"name": "Twin", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}}, status=409)  # one block per content
        self.call("PATCH", f"/api/content-blocks/{cta['content_block_id']}", {"block": {"type": "button", "text": "Join today", "url": "https://www.twinhealth.com/join"}})
        a2, b2 = self.call("GET", f"/api/messages/{a['id']}"), self.call("GET", f"/api/messages/{b['id']}")
        self.assertEqual((a2["version"], b2["version"], a2["blocks"][1]["text"], b2["blocks"][1]["url"]), (2, 2, "Join today", "https://www.twinhealth.com/join?lid=2"))
        html = self.call("POST", "/api/preview", {"channel": "email", "id": a["id"], **{k: a2[k] for k in ("subject", "preheader", "blocks")}})["html"]
        self.assertIn("Join today", html)
        self.assertIn("{{${unsubscribe_url}}}", self.call("POST", "/api/preview", {"channel": "email", "blocks": a2["blocks"], "raw": True})["html"])  # Liquid is left for the sender

    def test_links_get_utm_tags_and_a_brand_fills_its_content(self):
        brand = self.call("POST", "/api/kit/brand", {"name": "Northwind", "brand_color": "#0d9488", "content": {"landing_page_url": "https://www.twinhealth.com/northwind"}})
        m = self.email(journey="T2D New leads", link_tracking={"enabled": True}, blocks=[
            {"type": "text", "text": "From {{account:name}}"}, {"type": "button", "text": "Go", "url": "{{account:landing_page_url}}"}])
        out = self.call("POST", "/api/preview", {"channel": "email", "id": m["id"], "brand_id": brand["id"], "journey": "T2D New leads", **{k: m[k] for k in ("subject", "blocks", "link_tracking")}})
        self.assertIn("From Northwind", out["html"])
        self.assertIn("background:#0d9488", out["html"])  # a button left on "brand" takes the brand's color
        self.assertEqual(out["tracking"]["links"], [f"https://www.twinhealth.com/northwind?utm_source=email&utm_medium=email&utm_campaign=t2d-new-leads&utm_content={m['id']}"])
        self.assertNotIn("utm_source", out["html"].split("Unsubscribe")[0].rsplit("<a", 1)[1])  # the unsubscribe link is never tagged

    def test_a_mail_piece_keeps_the_persons_name_for_the_partner(self):
        m = self.call("POST", "/api/messages", {"channel": "direct_mail", "name": "Postcard", "mail_type": "postcard", "size": "6x9", "landing_url": "https://www.twinhealth.com/start"})
        self.assertIn("{{first_name}}", m["back_html"])
        self.assertEqual([c["level"] for c in m["checks"]], ["warn"])  # only: not approved yet
        seen = self.call("POST", "/api/preview", {"channel": "direct_mail", "id": m["id"], **{k: m[k] for k in ("mail_type", "size", "front_html", "back_html", "landing_url", "utm")}})
        self.assertIn("Hi Alex,", seen["back_html"])  # the page's preview: a sample person
        self.assertEqual(seen["tracking_url"], f"https://www.twinhealth.com/start?utm_source=direct_mail&utm_medium=print&utm_campaign={m['id']}&utm_content={m['id']}")
        pdf = self.call("POST", "/api/preview", {"channel": "direct_mail", "id": m["id"], "pdf": True, **{k: m[k] for k in ("mail_type", "size", "front_html", "back_html", "landing_url")}})["pdf"]
        self.assertTrue(pdf.startswith("data:application/pdf;base64,JVBERi0"))
        self.call("PATCH", f"/api/messages/{m['id']}", {"landing_url": "http://not-https.example"}, status=400)
        hook = self.dest("webhook", endpoint="https://partner.example.com/assets")
        d = self.send("direct_mail", m["id"], hook["id"])[0]
        sent = self.net.calls[-1]["body"]["direct_mail"]
        self.assertEqual(d["status"], "sent")
        self.assertIn("Hi {{first_name}},", sent["back_html"])  # left for the partner to fill in per person
        self.assertNotIn("{{qr_code_url}}", sent["back_html"])
        self.assertTrue(sent["qr_code_url"].startswith("https://assets.test/assets/qr/") and sent["proof_pdf_url"].startswith("https://assets.test/p/"))
        proof = self.call("GET", "/p/" + sent["proof_pdf_url"].rsplit("/", 1)[1])
        self.assertTrue(isinstance(proof, Raw) and proof.body.startswith(b"%PDF"))


class Deliveries(Base):
    def test_a_destination_without_a_key_is_a_dry_run(self):
        m = self.email()
        braze = self.dest("braze", key="", rest_endpoint="https://rest.iad-01.braze.com")
        self.assertFalse(braze["live"])
        out = self.send("email", m["id"], braze["id"])
        d = out[-1]
        self.assertEqual(([x["asset_type"] for x in out], d["status"], self.net.calls), (["content_block"] * 3 + ["email"], "dry_run", []))
        self.assertEqual(d["requests"][0]["url"], "https://rest.iad-01.braze.com/templates/email/create")
        self.assertEqual(len(self.send("email", m["id"], braze["id"])), 1)  # the blocks are as they were: only the email again
        got = self.call("GET", f"/api/messages/{m['id']}")
        self.assertEqual([(s["status"], s["current"]) for s in got["sent_to"]], [("dry_run", True)])

    def test_braze_gets_a_template_then_updates_the_same_one(self):
        m = self.email(tags="welcome")
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com")
        self.assertEqual((braze["live"], braze["api_key"]), (True, {"set": True, "last4": "abcd"}))
        self.assertNotIn("key-1234567890abcd", json.dumps(self.call("GET", "/api/destinations")))  # the key never comes back
        d = self.send("email", m["id"], braze["id"])[-1]
        first = self.net.calls[-1]
        self.assertEqual([c["url"].rsplit("/", 2)[1] for c in self.net.calls], ["content_blocks"] * 3 + ["email"])  # its blocks first, then the template
        self.assertEqual((d["status"], first["url"], first["headers"]["Authorization"]), ("sent", "https://rest.iad-01.braze.com/templates/email/create", "Bearer key-1234567890abcd"))
        self.assertEqual((first["body"]["template_name"], first["body"]["subject"], first["body"]["tags"]), ("Welcome", "Welcome to Twin", ["welcome"]))
        self.assertIn("Unsubscribe", first["body"]["body"])
        self.assertEqual(first["body"]["body"].count("{{content_blocks.${"), 3)  # built out of its three blocks, not their HTML
        self.assertNotIn("Get started", first["body"]["body"])
        tpl = d["remote"]["email_template_id"]
        # changed here since: that destination is out of date, and the home page says so
        self.call("PATCH", f"/api/messages/{m['id']}", {"subject": "Welcome aboard"})
        stale = self.call("GET", "/api/overview")["out_of_date"]
        self.assertEqual([(s["asset_id"], s["version"], s["asset_version"]) for s in stale], [(m["id"], 1, 2)])
        n = len(self.net.calls)
        d2 = self.send("email", m["id"], braze["id"])[-1]
        again = self.net.calls[-1]
        self.assertEqual(len(self.net.calls), n + 1)  # the blocks haven't changed: only the template goes
        self.assertEqual((again["url"].rsplit("/", 1)[1], again["body"]["email_template_id"], again["body"]["subject"]), ("update", tpl, "Welcome aboard"))
        self.assertEqual((d2["remote"]["email_template_id"], self.call("GET", "/api/overview")["out_of_date"]), (tpl, []))
        # a brand is its own copy there; a template Braze no longer has is made again
        brand = self.call("POST", "/api/kit/brand", {"name": "Northwind"})
        d3 = self.send("email", m["id"], braze["id"], brand=brand["id"])[-1]
        self.assertEqual((self.net.calls[-1]["url"].rsplit("/", 1)[1], self.net.calls[-1]["body"]["template_name"]), ("create", "Welcome [Northwind]"))
        self.assertNotEqual(d3["remote"]["email_template_id"], tpl)
        self.net.fail = "/update"
        d4 = self.send("email", m["id"], braze["id"])[-1]
        self.assertEqual((d4["status"], self.net.calls[-1]["url"].rsplit("/", 1)[1]), ("sent", "create"))
        self.assertIn("made again", d4["detail"])
        self.assertEqual(len(self.call("GET", "/api/deliveries", query={"asset_id": m["id"]})["deliveries"]), 4)

    def test_braze_gets_the_tagging_and_an_emails_content_blocks(self):
        cta = self.call("POST", "/api/content-blocks", {"name": "CTA: Join", "tags": "cta", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        m = self.email(tags="Welcome", stage="Member Acquisition", objective="Registration", lifecycle="New leads", program="T2D", journey="T2D New leads",
                       blocks=[{"type": "heading", "text": "Hello"}, {**cta["block"], "content_block_id": cta["content_block_id"]}, {"type": "divider"}])
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com", link_blocks=False)  # each email as whole HTML
        filed = ["Member Acquisition", "Registration", "New leads", "T2D", "T2D New leads"]
        pre = self.call("GET", "/api/deliveries/preview", query={"asset_type": "email", "asset_id": m["id"]})
        self.assertEqual((pre["tagging"], pre["blocks"]), (["welcome"] + filed, {"named": 1, "all": 4}))  # all: the subject line, the preheader, the heading and the button
        # the email with its named content blocks: the block first, filed as the email is, then the email
        out = self.send_with(m["id"], braze["id"], blocks="named")
        self.assertEqual([(d["asset_type"], d["status"], d["tags_sent"]) for d in out], [("content_block", "sent", ["cta"] + filed), ("email", "sent", ["welcome"] + filed)])
        block, email = self.net.calls[-2]["body"], self.net.calls[-1]["body"]
        self.assertEqual((block["name"], block["tags"], email["tags"]), (f"CTA_Join_{cta['content_block_id'][-6:]}", ["cta"] + filed, ["welcome"] + filed))
        self.assertIn(f"In {m['id']}", block["description"])
        self.assertIn("Join</a>", email["body"])  # whole HTML: the button itself, not a pointer to it
        self.assertEqual(out[0]["sent_with"], m["id"])
        self.assertEqual(len(self.send_with(m["id"], braze["id"], blocks="all")), 5)
        # a tag Braze doesn't have: it goes without tags, and says which to add
        self.net.braze_tags = ["welcome"]
        d = self.send("email", m["id"], braze["id"])[0]
        self.assertEqual((d["status"], d["tags_sent"], d["tags_dropped"], "tags" in self.net.calls[-1]["body"]), ("sent", [], ["welcome"] + filed, False))
        self.assertIn("Add them in Braze", d["detail"])
        self.assertEqual(self.call("GET", f"/api/messages/{m['id']}")["sent_to"][0]["tags_dropped"], ["welcome"] + filed)
        # only its own tags, or none, by the destination's settings
        self.call("PATCH", f"/api/destinations/{braze['id']}", {"settings": {"tag_filing": False}})
        self.assertEqual(self.send("email", m["id"], braze["id"])[0]["tags_sent"], ["welcome"])
        self.call("PATCH", f"/api/destinations/{braze['id']}", {"settings": {"send_tags": False}})
        self.assertEqual((self.send("email", m["id"], braze["id"])[0]["tags_sent"], "tags" in self.net.calls[-1]["body"]), ([], False))

    def test_braze_emails_are_built_out_of_content_blocks_and_kept_in_sync(self):
        cta = self.call("POST", "/api/content-blocks", {"name": "CTA: Join", "tags": "cta", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        linked = {**cta["block"], "content_block_id": cta["content_block_id"]}
        a = self.email(name="A", subject="A", campaign_id="CMP-001", link_tracking={"enabled": True}, blocks=[{"type": "heading", "text": "One"}, linked])
        b = self.email(name="B", subject="B", campaign_id="CMP-002", link_tracking={"enabled": True}, blocks=[{"type": "heading", "text": "Two"}, linked, {"type": "divider"}])
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com")
        name = f"CTA_Join_{cta['content_block_id'][-6:]}"
        out = self.send("email", a["id"], braze["id"])
        self.assertEqual([(d["asset_type"], d["status"]) for d in out], [("content_block", "sent"), ("content_block", "sent"), ("email", "sent")])
        block, tpl = self.net.calls[-2]["body"], self.net.calls[-1]["body"]
        # the block: one row, its link ending with whichever email's tags; found under both emails' campaign ids
        self.assertEqual((block["name"], block["content"][:3], block["tags"]), (name, "<tr", ["cta", "CMP-001", "CMP-002"]))
        self.assertIn('href="https://www.twinhealth.com/join{%% if tam_utm != blank %%}?{{tam_utm}}&amp;utm_content={{tam_utm_content}}.%s{%% endif %%}"' % cta["content_block_id"], block["content"])
        self.assertIn("In CMP-001, CMP-002", block["description"])
        # the template: points at its blocks, and sets this email's own tags for their links
        self.assertIn("{{content_blocks.${%s}}}" % name, tpl["body"])
        self.assertNotIn(">Join</a>", tpl["body"])
        self.assertIn('{%% assign tam_utm = "utm_source=email&amp;utm_medium=email&amp;utm_campaign=CMP-001&amp;utm_id=CMP-001" %%}{%% assign tam_utm_content = "%s" %%}' % a["id"], tpl["body"])
        self.assertEqual((tpl["tags"], "Built out of 2 Content Blocks." in out[-1]["detail"]), (["CMP-001"], True))
        # the second email: the shared block is in Braze already, so only its own heading and its template go
        del self.net.calls[:]
        self.assertEqual([d["asset_name"] for d in self.send("email", b["id"], braze["id"])], ["Heading: Two", "B"])
        self.assertIn("utm_campaign=CMP-002", self.net.calls[-1]["body"]["body"])
        self.assertIn("<hr", self.net.calls[-1]["body"]["body"])  # a divider isn't a Content Block: it stays in the template
        # the pipeline: both approved; the block changes once here, and Braze gets the block and both templates by itself
        for m in (a, b):
            self.call("PATCH", f"/api/messages/{m['id']}", {"status": "approved"})
        del self.net.calls[:]
        self.call("PATCH", f"/api/content-blocks/{cta['content_block_id']}", {"block": {"type": "button", "text": "Join today", "url": "https://www.twinhealth.com/join"}})
        self.assertEqual([c["url"].replace("https://rest.iad-01.braze.com", "") for c in self.net.calls], ["/content_blocks/update", "/templates/email/update", "/templates/email/update"])
        self.assertEqual((self.net.calls[0]["body"]["name"], "Join today" in self.net.calls[0]["body"]["content"]), (name, True))  # the same name: the templates still find it
        self.assertEqual(self.call("GET", "/api/overview")["out_of_date"], [])
        rows = self.call("GET", "/api/deliveries", query={"asset_id": a["id"]})["deliveries"]
        self.assertEqual((rows[0]["note"], rows[0]["asset_version"]), ("Pipeline: Its content block changed", 2))
        # an approved email edited: it goes again; a draft doesn't, until Sync now
        del self.net.calls[:]
        self.call("PATCH", f"/api/messages/{a['id']}", {"subject": "A, again"})
        self.assertEqual([c["body"].get("subject") for c in self.net.calls], ["A, again"])
        self.call("PATCH", f"/api/messages/{b['id']}", {"status": "draft"})
        self.call("PATCH", f"/api/messages/{b['id']}", {"subject": "B, again"})
        self.assertEqual((len(self.net.calls), len(self.call("GET", "/api/overview")["out_of_date"])), (1, 1))
        got = self.call("POST", f"/api/destinations/{braze['id']}/sync")
        self.assertEqual(([(d["asset_name"], d["status"]) for d in got["deliveries"]], got["left"], self.net.calls[-1]["body"]["subject"]), ([("B", "sent")], 0, "B, again"))
        # with the setting on, an email goes the moment it's approved; with the pipeline off, nothing goes by itself
        self.call("PATCH", f"/api/destinations/{braze['id']}", {"settings": {"auto_approved": True}})
        c = self.email(name="C", subject="C", blocks=[linked])
        del self.net.calls[:]
        self.call("PATCH", f"/api/messages/{c['id']}", {"status": "approved"})
        self.assertEqual([x["url"].rsplit("/", 1)[1] for x in self.net.calls], ["create"])  # its one block is there already
        self.call("PATCH", f"/api/destinations/{braze['id']}", {"settings": {"auto_sync": False, "auto_approved": False}})
        self.call("PATCH", f"/api/messages/{c['id']}", {"subject": "C, again"})
        self.assertEqual(len(self.net.calls), 1)

    def test_a_content_block_braze_already_has_is_taken_over(self):
        cb = self.call("POST", "/api/content-blocks", {"name": "CTA: Join", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com")
        name = f"CTA_Join_{cb['content_block_id'][-6:]}"
        self.net.braze_blocks[name] = "bcb_there"
        d = self.send("content_block", cb["content_block_id"], braze["id"])[0]
        self.assertEqual([c["url"].rsplit("/", 1)[1].split("?")[0] for c in self.net.calls], ["create", "list", "update"])
        self.assertEqual((d["status"], d["remote"]["content_block_id"], self.net.calls[-1]["body"]["content_block_id"]), ("sent", "bcb_there", "bcb_there"))
        self.assertIn("had a Content Block of this name already", d["detail"])

    def send_with(self, mid, *dest_ids, **more):
        return self.call("POST", "/api/deliveries", {"asset_type": "email", "asset_id": mid, "destination_ids": list(dest_ids), **more})["deliveries"]

    def test_an_ad_goes_to_meta_an_endpoint_and_a_package(self):
        from tam import images
        sq = images.add(self.ctx, "Square", demo.hero((79, 70, 229), (165, 180, 252), 80, 80), tags=["ad"])
        wide = images.add(self.ctx, "Wide", demo.hero((79, 70, 229), (165, 180, 252), 191, 100))
        self.call("POST", "/api/messages", {"channel": "ad", "name": "Empty"})
        ad = self.call("POST", "/api/messages", {"channel": "ad", "name": "Eligible", "platform": "meta", "headline": "You may be eligible", "primary_text": "From {{account:name}}",
                                                 "cta": "Check eligibility", "landing_url": "https://www.twinhealth.com/start", "journey": "T2D New leads", "tags": "paid",
                                                 "images": [{"asset_id": sq}, {"asset_id": wide}, {"asset_id": sq}]})
        self.assertEqual([(i["asset_id"], i["placement"]) for i in ad["images"]], [(sq, "square"), (wide, "landscape")])  # each fits its shape; no doubles
        self.assertEqual(ad["tracking"], {"utm_source": "meta", "utm_medium": "paid_social", "utm_campaign": "t2d-new-leads", "utm_content": ad["id"]})
        self.call("POST", "/api/messages", {"channel": "ad", "name": "Bad", "cta": "Buy now"}, status=400)
        long = self.call("PATCH", f"/api/messages/{ad['id']}", {"headline": "x" * 60})
        self.assertEqual((long["version"], [c["text"][:28] for c in long["checks"] if "characters" in c["text"]]), (2, ["The headline is 60 character"]))
        brand = self.call("POST", "/api/kit/brand", {"name": "Northwind"})
        seen = self.call("POST", "/api/preview", {"channel": "ad", "id": ad["id"], "brand_id": brand["id"], **{k: long[k] for k in ("platform", "primary_text", "headline", "cta", "landing_url", "images")}})
        self.assertIn("From Northwind", seen["html"])
        self.assertTrue(seen["tracking_url"].startswith("https://www.twinhealth.com/start?utm_source=meta&utm_medium=paid_social"))
        self.assertEqual(self.call("GET", f"/api/images/{sq}")["used_in"], [{"kind": "ad", "id": ad["id"], "name": "Eligible"}])
        # Meta: each image into the ad account's library, its hash kept
        meta = self.call("POST", "/api/destinations", {"kind": "meta", "name": "Meta", "api_key": "token-1234567890abcd"})
        self.assertFalse(meta["live"])  # no ad account yet
        self.call("PATCH", f"/api/destinations/{meta['id']}", {"settings": {"ad_account_id": "12 34"}}, status=400)
        meta = self.call("PATCH", f"/api/destinations/{meta['id']}", {"settings": {"ad_account_id": "1234567890"}, "api_key": "token-1234567890abcd"})
        self.assertEqual((meta["live"], meta["endpoint"]), (True, "https://graph.facebook.com/v21.0/act_1234567890"))
        hook, share = self.dest("webhook", endpoint="https://partner.example.com/assets"), self.dest("share", key="")
        out = self.call("POST", "/api/deliveries", {"asset_type": "ad", "asset_id": ad["id"], "destination_ids": [meta["id"], hook["id"], share["id"]], "brand_id": brand["id"]})["deliveries"]
        self.assertEqual([d["status"] for d in out], ["sent"] * 3, [d["detail"] for d in out])
        ups = [c for c in self.net.calls if c["url"].endswith("/adimages")]
        self.assertEqual((len(ups), ups[0]["url"], ups[0]["headers"]["Authorization"]), (2, "https://graph.facebook.com/v21.0/act_1234567890/adimages", "Bearer token-1234567890abcd"))
        import base64
        self.assertEqual(base64.b64decode(ups[0]["body"]["bytes"])[:4], b"\x89PNG")
        self.assertEqual(sorted(out[0]["remote"]), sorted([f"image hash {sq}", f"image hash {wide}"]))
        self.assertLess(len(json.dumps(out[0]["requests"])), 6000)  # the record keeps the request without the whole picture
        sent = next(c for c in self.net.calls if "partner.example.com" in c["url"])["body"]
        self.assertEqual((sent["asset"]["type"], sent["ad"]["primary_text"], sent["ad"]["cta"], [i["placement"] for i in sent["ad"]["images"]]),
                         ("ad", "From Northwind", "Check eligibility", ["square", "landscape"]))
        self.assertEqual(sent["asset"]["tagging"], ["paid", "T2D New leads"])
        z = zipfile.ZipFile(io.BytesIO(self.call("GET", "/p/" + out[2]["link"].rsplit("/", 1)[1]).body))
        self.assertEqual(sorted(n.split("/")[0] for n in z.namelist()), ["ad.txt", "images", "images", "manifest.json"])
        self.assertEqual(self.send("ad", self.call("GET", "/api/messages", query={"search": "Empty"})["messages"][0]["id"], share["id"], status=409)["error"][:22], "Not ready to send: No ")
        self.assertEqual(self.send("image", sq, meta["id"])[0]["status"], "sent")  # one image on its own

    def test_a_content_block_and_an_image_go_on_their_own(self):
        cb = self.call("POST", "/api/content-blocks", {"name": "CTA: Join now!", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com", send_tags=True)
        d = self.send("content_block", cb["content_block_id"], braze["id"])[0]
        body = self.net.calls[-1]["body"]
        self.assertEqual((d["status"], body["name"], body["state"]), ("sent", f"CTA_Join_now_{cb['content_block_id'][-6:]}", "active"))
        self.assertIn("https://www.twinhealth.com/join", body["content"])
        from tam import images
        aid = images.add(self.ctx, "Hero", demo.hero((79, 70, 229), (165, 180, 252), 60, 30), tags=["Hero", "t2d"])
        self.assertEqual(self.send("image", aid, braze["id"])[0]["status"], "failed")  # Braze takes emails and content blocks
        share = self.dest("share", key="", days=3)
        d = self.send("image", aid, share["id"])[0]
        z = zipfile.ZipFile(io.BytesIO(self.call("GET", "/p/" + d["link"].rsplit("/", 1)[1]).body))
        self.assertEqual(len(z.namelist()), 2)
        self.assertEqual(json.loads(z.read("manifest.json"))["asset"]["tags"], ["hero", "t2d"])
        self.clock.t += dt.timedelta(days=4)
        self.assertEqual(self.call("GET", "/p/" + d["link"].rsplit("/", 1)[1]).status, 410)  # the link has expired
        self.call("PATCH", f"/api/images/{aid}", {"tags": "hero"})
        self.call("POST", "/api/kit/brand", {"name": "B", "logo_asset_id": aid})
        self.call("DELETE", f"/api/images/{aid}", status=409)  # a brand uses it

    def test_lob_gets_templates_then_new_published_versions(self):
        m = self.call("POST", "/api/messages", {"channel": "direct_mail", "name": "Postcard", "mail_type": "postcard", "size": "4x6", "landing_url": "https://www.twinhealth.com/start"})
        lob = self.dest("lob", key="test_1234567890abcdef")
        d = self.send("direct_mail", m["id"], lob["id"])[0]
        self.assertEqual(d["status"], "sent", d["detail"])
        self.assertEqual([c["url"] for c in self.net.calls], ["https://api.lob.com/v1/templates"] * 2)
        self.assertTrue(self.net.calls[0]["headers"]["Authorization"].startswith("Basic "))
        self.assertEqual(set(d["remote"]), {"front", "back"})
        self.call("PATCH", f"/api/messages/{m['id']}", {"creative": {"headline": "New"}, "front_html": m["front_html"].replace("Your headline goes here.", "A new headline.")})
        del self.net.calls[:]
        d2 = self.send("direct_mail", m["id"], lob["id"])[0]
        urls = [c["url"].replace("https://api.lob.com/v1", "") for c in self.net.calls]
        self.assertEqual(urls, [f"/templates/{d['remote']['front']}/versions", f"/templates/{d['remote']['front']}", f"/templates/{d['remote']['back']}/versions", f"/templates/{d['remote']['back']}"])
        self.assertIn("published_version", self.net.calls[1]["body"])
        self.assertEqual(d2["remote"], d["remote"])

    def test_what_isnt_ready_isnt_sent_and_keys_stay_where_they_were_meant_to_go(self):
        m = self.email(subject="", name="No subject")
        hook = self.dest("webhook", endpoint="https://partner.example.com/assets")
        self.assertIn("No subject line", self.send("email", m["id"], hook["id"], status=409)["error"])
        self.call("PATCH", f"/api/destinations/{hook['id']}", {"settings": {"endpoint": "https://elsewhere.example.com/x"}}, status=400)  # a new host needs the key again
        self.call("PATCH", f"/api/destinations/{hook['id']}", {"settings": {"endpoint": "https://elsewhere.example.com/x"}, "api_key": "another-key-123456"})
        self.call("POST", "/api/destinations", {"kind": "braze", "settings": {"rest_endpoint": "https://evil.example.com"}}, status=400)
        self.call("POST", "/api/destinations", {"kind": "webhook", "settings": {"endpoint": "http://partner.example.com"}}, status=400)
        self.assertFalse(destinations.public_host("localhost"))
        self.assertFalse(destinations.public_host("169.254.169.254"))
        gone = self.call("PATCH", f"/api/destinations/{hook['id']}", {"clear_api_key": True})
        self.assertEqual((gone["live"], gone["api_key"]["set"]), (False, False))


class Samples(Base):
    def test_the_sample_assets_are_made_once_and_everything_in_them_can_be_sent(self):
        self.assertTrue(demo.seed(self.ctx))
        self.assertFalse(demo.seed(self.ctx))
        msgs = self.call("GET", "/api/messages")["messages"]
        self.assertEqual(sorted(m["channel"] for m in msgs), ["ad"] + ["direct_mail"] * 2 + ["email"] * 3)
        self.assertEqual(len(self.call("GET", "/api/messages", query={"lifecycle": "New leads", "channel": "email"})["messages"]), 2)
        self.assertEqual(len(self.call("GET", "/api/messages", query={"tag": "postcard"})["messages"]), 1)
        dests = {d["kind"]: d for d in self.call("GET", "/api/destinations")["destinations"]}
        brand = self.call("GET", "/api/me")["brands"][0]["id"]
        for m in msgs:
            for d in self.send(m["channel"], m["id"], dests["share"]["id"], dests["webhook"]["id"], brand=brand):
                self.assertIn(d["status"], ("sent", "dry_run"), d["detail"])
        tags = {t["tag"]: t for t in self.call("GET", "/api/tags")["tags"]}
        self.assertEqual((tags["sample"]["emails"], tags["sample"]["direct_mail"], tags["sample"]["ads"], tags["sample"]["images"]), (3, 2, 1, 7))
        kit = self.call("GET", "/api/kit")
        self.assertEqual((len(kit["headers"]), len(kit["footers"]), len(kit["brands"]), kit["headers"][0]["emails"]), (2, 1, 2, 3))


if __name__ == "__main__":
    unittest.main()
