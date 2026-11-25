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
        self.calls, self.fail = [], None

    def __call__(self, method, url, headers, body):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.fail and self.fail in url:
            return 400, {"message": "no such template"}
        if url.endswith("/templates/email/create"):
            return 201, {"email_template_id": f"tpl_{len(self.calls)}", "message": "success"}
        if url.endswith("/content_blocks/create"):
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
        d = self.send("email", m["id"], braze["id"])[0]
        self.assertEqual((d["status"], self.net.calls), ("dry_run", []))
        self.assertEqual(d["requests"][0]["url"], "https://rest.iad-01.braze.com/templates/email/create")
        got = self.call("GET", f"/api/messages/{m['id']}")
        self.assertEqual([(s["status"], s["current"]) for s in got["sent_to"]], [("dry_run", True)])

    def test_braze_gets_a_template_then_updates_the_same_one(self):
        m = self.email(tags="welcome")
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com")
        self.assertEqual((braze["live"], braze["api_key"]), (True, {"set": True, "last4": "abcd"}))
        self.assertNotIn("key-1234567890abcd", json.dumps(self.call("GET", "/api/destinations")))  # the key never comes back
        d = self.send("email", m["id"], braze["id"])[0]
        first = self.net.calls[-1]
        self.assertEqual((d["status"], first["url"], first["headers"]["Authorization"]), ("sent", "https://rest.iad-01.braze.com/templates/email/create", "Bearer key-1234567890abcd"))
        self.assertEqual((first["body"]["template_name"], first["body"]["subject"], "tags" in first["body"]), ("Welcome", "Welcome to Twin", False))
        self.assertIn("Unsubscribe", first["body"]["body"])
        tpl = d["remote"]["email_template_id"]
        # changed here since: that destination is out of date, and the home page says so
        self.call("PATCH", f"/api/messages/{m['id']}", {"subject": "Welcome aboard"})
        stale = self.call("GET", "/api/overview")["out_of_date"]
        self.assertEqual([(s["asset_id"], s["version"], s["asset_version"]) for s in stale], [(m["id"], 1, 2)])
        d2 = self.send("email", m["id"], braze["id"])[0]
        again = self.net.calls[-1]
        self.assertEqual((again["url"].rsplit("/", 1)[1], again["body"]["email_template_id"], again["body"]["subject"]), ("update", tpl, "Welcome aboard"))
        self.assertEqual((d2["remote"]["email_template_id"], self.call("GET", "/api/overview")["out_of_date"]), (tpl, []))
        # a brand is its own copy there; a template Braze no longer has is made again
        brand = self.call("POST", "/api/kit/brand", {"name": "Northwind"})
        d3 = self.send("email", m["id"], braze["id"], brand=brand["id"])[0]
        self.assertEqual((self.net.calls[-1]["url"].rsplit("/", 1)[1], self.net.calls[-1]["body"]["template_name"]), ("create", "Welcome [Northwind]"))
        self.assertNotEqual(d3["remote"]["email_template_id"], tpl)
        self.net.fail = "/update"
        d4 = self.send("email", m["id"], braze["id"])[0]
        self.assertEqual((d4["status"], self.net.calls[-1]["url"].rsplit("/", 1)[1]), ("sent", "create"))
        self.assertIn("made again", d4["detail"])
        self.assertEqual(len(self.call("GET", "/api/deliveries", query={"asset_id": m["id"]})["deliveries"]), 4)

    def test_a_content_block_and_an_image_go_on_their_own(self):
        cb = self.call("POST", "/api/content-blocks", {"name": "CTA: Join now!", "block": {"type": "button", "text": "Join", "url": "https://www.twinhealth.com/join"}})
        braze = self.dest("braze", rest_endpoint="https://rest.iad-01.braze.com", send_tags=True)
        d = self.send("content_block", cb["content_block_id"], braze["id"])[0]
        body = self.net.calls[-1]["body"]
        self.assertEqual((d["status"], body["name"], body["state"]), ("sent", "CTA_Join_now", "active"))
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
        self.assertEqual(sorted(m["channel"] for m in msgs), ["direct_mail"] * 2 + ["email"] * 3)
        self.assertEqual(len(self.call("GET", "/api/messages", query={"lifecycle": "New leads", "channel": "email"})["messages"]), 2)
        self.assertEqual(len(self.call("GET", "/api/messages", query={"tag": "postcard"})["messages"]), 1)
        dests = {d["kind"]: d for d in self.call("GET", "/api/destinations")["destinations"]}
        brand = self.call("GET", "/api/me")["brands"][0]["id"]
        for m in msgs:
            for d in self.send(m["channel"], m["id"], dests["share"]["id"], dests["webhook"]["id"], brand=brand):
                self.assertIn(d["status"], ("sent", "dry_run"), d["detail"])
        tags = {t["tag"]: t for t in self.call("GET", "/api/tags")["tags"]}
        self.assertEqual((tags["sample"]["emails"], tags["sample"]["direct_mail"], tags["sample"]["images"]), (3, 2, 5))
        kit = self.call("GET", "/api/kit")
        self.assertEqual((len(kit["headers"]), len(kit["footers"]), len(kit["brands"]), kit["headers"][0]["emails"]), (2, 1, 2, 3))


if __name__ == "__main__":
    unittest.main()
