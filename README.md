# Twin Asset Manager

Builds emails, direct mail and ads from one library of images, content blocks, headers, footers and brands; files and tags
every piece; and sends the finished assets on to the tools and partners that deliver them. It is the asset manager of
the Twin Marketing Engine as a product of its own: the same blocks, ids, tagging and print designs, without journeys,
people or sending. Nothing here contacts a person. It makes the thing, and hands it to whatever does.

```
python manage.py serve          # http://127.0.0.1:8795, with sample assets, everything kept in .local/
cd ui && npm install && npm run build   # once, and after changing the page
python -m unittest discover tests
```

Python 3.12, standard library only (boto3 on AWS, which Lambda has). The page is React and Vite.

## What's in it

| Page | What it's for |
| --- | --- |
| **Messages** | Every email, direct mail piece and ad, found by filing, tag, status or words. Open one to edit it, file it, send it on, or put back an earlier version. |
| **Assets** | Images, content blocks, headers, footers and brands: what messages are built from. |
| **Destinations** | The tools and partners assets go to, and their API keys. |
| **Deliveries** | The record: which asset and version went where, for which brand, by whom, with the request it made. |
| **Tags** | The filing lists, and every tag in use with how many assets carry it. |

### Ids

| Id | What |
| --- | --- |
| `msg_…` | A message: an email, a mail piece or an ad. `utm_content` by default. |
| `blk_…` | One block's place in one email. |
| `cb_…` | A content block in the library (a subject line and a preheader are content blocks too). |
| `ast_…` | An image. Public at `<site>/assets/ast_…/name.png`. |
| `hdr_…`, `ftr_…`, `brd_…` | A header, a footer, a brand. |
| `dst_…`, `dlv_…` | A destination, a delivery. |

### Building

- **Emails** are a list of blocks (image, heading, text, button, divider, spacer) between a header and a footer from
  the brand kit, or complete custom HTML. Every block comes from the content block library: saving an email links
  each block to the library block with exactly its content, or adds one. Change a content block in the library and
  every email that uses it changes, each as a new version. Braze Liquid (`{{${first_name}}}`, the unsubscribe link) is
  left as written for the tool that sends it.
- **Direct mail** is a postcard (4x6, 6x9, 6x11) or a letter as print-ready HTML (the standard design is laid out
  with bleed, a safe area and the address side left blank), a landing page its QR code opens, and a print-ready proof
  PDF. `{{first_name}}` and `{{last_name}}` are left in for the print partner to fill in per person; everything else
  (the brand's name, logo and color, the QR code, the landing page) is filled in here.
- **Ads** are the creative for a paid placement: one or more images, each for a placement (square 1:1, landscape
  1.91:1, portrait 4:5, story 9:16; an image gets the one its shape fits), the primary text, headline, description
  and call to action, the platform (Meta, Google Ads, LinkedIn, display, other) and the landing page. The platform
  sets the UTM source and medium and warns when the words run past what it shows. Nothing here buys or runs an ad.
- **Brands** are who a piece is rendered for: a partner's name, logo, color and content (`{{account:key}}`). Any
  asset is previewed and sent for one brand, or for none.
- **Versions.** A change to what a message says is a new version; the one before is kept and can be put back. Its
  name, status (draft, in review, approved, archived), filing and tags are not versions.

### Tagging

- **Filing** (messages): Customer stage › Objective › Lifecycle journey, plus the program, the journey the message
  belongs to and its **campaign id**. The campaign id goes wherever the message does: it's the default `utm_campaign`
  and `utm_id` of its links, and a tag on the message and on every content block it's built from. The lists are on the Tags page; a name typed on a message that isn't in a list yet is added.
- **Tags**: free words on images, content blocks, brands and messages.
- **Tagging at a destination**: every asset goes with its tags and its filing. Braze takes them as Braze tags; an API
  endpoint and a package link get them in the package (`asset.tags`, `asset.filing`, `asset.tagging`). A content
  block has no filing of its own: it's filed under every email it's in, so it carries each of their campaign ids.
- **UTM tags**: on an email's links when link tracking is on, and always on a mail piece's or an ad's landing page. Source and
  medium by channel, the campaign from the journey, the content the message id, unless set. Only tags: nothing about a
  person, since who gets it isn't known here.

### Destinations

| Kind | Takes | What sending does |
| --- | --- | --- |
| **Braze** | Emails, content blocks | An email becomes an email template (`/templates/email/create`, then `/update` for the same template); a content block becomes a Braze Content Block (`/content_blocks/create`, `/update`). Both carry their tagging as Braze tags. |
| **Meta Ads** | Ads, images | Each image goes into the ad account's image library (`/act_<id>/adimages`); its image hash is kept on the delivery. The ad itself is built in Ads Manager, from those images and the words on the delivery. |
| **Lob** | Direct mail | Each side becomes a Lob HTML template (`/v1/templates`); sent again, a new published version of the same template. |
| **API endpoint** | Everything | One JSON `POST` per asset with the whole package, for a print vendor, an agency, an automation or your own service. |
| **Package link** | Everything | A ZIP (HTML, images, proof PDF, QR code, `manifest.json`) behind a link that works for a set number of days. |

- **In Braze an email is built out of Content Blocks** (the Braze destination's setting, on by default). Sending an
  email sends each block of its body first, as a Braze Content Block (only the ones Braze doesn't have this version
  of), then a template that is the header and footer around `{{content_blocks.${NAME}}}` for each block. A block is
  named once in Braze and keeps that name. Dividers and spacers stay in the template; custom-HTML emails go whole.
- **One block, each email's own campaign id.** A shared block's links end
  `?{{tam_utm}}&utm_content={{tam_utm_content}}.<content block id>`, so a click says which email and which block
  (`utm_content=msg_1a39f16a6137.cb_f3520be8e524`). Each template begins
  `{% assign tam_utm = "utm_source=email&utm_medium=email&utm_campaign=<campaign id>&utm_id=<campaign id>" %}{% assign tam_utm_content = "<msg id>" %}`,
  so Braze fills in the tags of whichever email is being sent. With link tracking off the variable is empty. An
  email's own ending on a shared link (`?lid=...`) doesn't carry over to Braze.
- **The pipeline.** With it on (the Braze destination's setting, on by default), anything Braze already has is sent
  again by itself when it changes here: an approved email that's edited, or a content block changed in the library
  (the block once, then each approved email that uses it). A draft or in-review email never goes by itself. A second
  setting sends every email to Braze the moment it's approved. Each automatic send is a delivery in the record,
  marked "Pipeline". **Sync now** on a destination sends everything it has an older version of.
- With that setting off, an email goes to Braze as whole HTML, and can take its content blocks along as separate
  Content Blocks: only the email, the email and its named blocks, or the email and all of them.
- **Braze tags must be in Braze already** (Settings › Tags): Braze has no API to make one and refuses a request
  naming one it doesn't have. Then the asset is sent without tags, and the delivery lists the ones to add; send it
  again once they're there. The Tags page lists every tag Braze needs. The Braze destination's settings choose
  whether tags go at all and whether the filing goes as tags. Its API key needs `templates.email.create`, `.update`
  and `.list`, and `content_blocks.create`, `.update` and `.list`.
- A destination **without an API key is a dry run**: the exact request is written out and shown on the delivery, and
  nothing leaves.
- Keys are typed in on the page, kept apart from everything else and never shown again. An endpoint must be https and
  a public host; Braze's must be a Braze REST address; a webhook's host can change only with the key typed in again.
- Each destination remembers the version it has and the id it gave the asset, so the next send updates the same
  template, and an asset changed since shows as **out of date** there. Each brand is its own copy at the destination.
- A message with a blocking problem (no subject, no content, a side with no design) can't be sent.

The JSON an API endpoint gets:

```json
{"event": "asset.delivered",
 "asset": {"type": "email", "id": "msg_…", "name": "…", "version": 3, "status": "approved", "tags": ["welcome"],
           "stage": "Member Acquisition", "objective": "Registration", "lifecycle": "New leads", "program": "T2D", "journey": "…"},
 "brand": {"id": "brd_…", "name": "…"},
 "email": {"message_id": "msg_…", "subject": "…", "preheader": "…", "html": "<!doctype html>…", "utm": {"utm_source": "email"},
           "tagged_links": ["https://…"], "blocks": [{"block_id": "blk_…", "content_block_id": "cb_…", "type": "button", "label": "…"}],
           "images": [{"asset_id": "ast_…", "url": "https://…"}]}}
```

A mail piece has `direct_mail` instead (`front_html`, `back_html` or `html`, `tracking_url`, `qr_code_url`,
`proof_pdf_url`, `merge_fields`), an ad `ad` (`platform`, `headline`, `primary_text`, `description`, `cta`,
`landing_url`, `tracking_url`, `images` with each one's address, size and placement), an image `image`, a content
block `content_block`. It is sent with
`Authorization: Bearer <key>` (or the header named on the destination).

## On AWS

`infra/main.tf` puts the page on S3 behind CloudFront, the API on one Lambda function behind API Gateway, records in
DynamoDB, images in a bucket served at `/assets/`, packages and proofs in a private bucket, and the destinations' keys
in one Secrets Manager secret. Sign-in is the Twin Marketing Engine's Cognito user pool, so the same people use both;
anyone in that pool can use the asset manager.

```
aws login --profile cdp
python scripts/deploy.py --profile cdp            # everything
python scripts/deploy.py --profile cdp --ui       # only the page
python scripts/deploy.py --profile cdp --plan     # what would change
```

Deployed at https://d2e0l5le8hxul5.cloudfront.net (account 248033170979, us-east-2; everything is named `tam-...`).

## Where things are

| File | What |
| --- | --- |
| `src/tam/messages.py` | Emails, mail pieces and ads: checks, versions, previews, the proof PDF. |
| `src/tam/blocks.py` | The content block library. |
| `src/tam/images.py`, `kit.py`, `tags.py` | Images; headers, footers and brands; filing and tags. |
| `src/tam/destinations.py`, `delivery.py` | Destinations and their keys; packages, sending, the record, the links handed out. |
| `src/tam/render.py`, `tracking.py`, `postcards.py`, `mail.py`, `mailpdf.py`, `_vendor/` | Copied from the Marketing Engine: the email renderer, UTM tagging, print designs, merge fields and QR codes, the PDF writer. |
| `src/tam/api.py`, `__main__.py`, `aws.py`, `demo.py` | The routes, the local server, the Lambda handler, the sample assets. |

Not carried over from the Marketing Engine: journeys, people and sending, A/B versions, performance reports, and the
AI helpers (write with AI, image to email).
