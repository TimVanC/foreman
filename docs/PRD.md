# Foreman PRD

Dec 2, 2026 · @Tim Van Cauwenberge

## Overview

Foreman takes a small trade company's website and returns the owner or decision maker with a verified direct email and phone, not the generic info@ inbox.

- **Problem:** small HVAC, plumbing, electrical, and roofing shops hide behind info@ and office@ addresses. Big data tools like Apollo have thin coverage on 5 to 20 person shops, so their owners are hard to reach directly.
- **Insight:** these owners are almost always findable in public: the About page, state contractor license records, BBB profiles, and Google review replies. The work is stitching those together and verifying an email.
- **Who it serves:** VanHaus. Tim builds and runs it; Joe uses its output to book free discovery calls with trade owners.
- **Scope:** an internal tool first. It becomes an offering only if it proves itself on our own outreach.

## Goals and success metrics

Foreman succeeds when it books discovery calls, not when it finds the most emails.

**Goals**

1. Turn a list of trade company URLs, or a trade + county search, into owner-level contacts with no manual digging.
2. Show where every fact came from, so Joe can trust a lead and personalize the first line.
3. Keep cost per enriched company low enough to run hundreds a week.

**Non-goals (v1)**

- Sequences and follow-ups. Foreman sends one first email per company, from Joe's own
  mailbox: when Joe clicks Send, or by itself when automatic sending is switched on (see
  the README).
- Personal data: home addresses, personal social profiles, family members.
- LinkedIn scraping.
- Coverage outside small trade companies.

**Metrics**

| Metric | Target | Measured on |
| --- | --- | --- |
| Owner name found | 80% of companies | v0 manual test, then every run |
| Verified owner email | 50% of companies | MillionVerifier status = valid |
| Any usable contact (owner email or direct phone) | 85% of companies | every run |
| Cost per enriched company | under $0.10 | API usage logs |
| Discovery calls booked | first 3 within 30 days of Joe starting outreach | Joe's tracker |

The hit-rate targets are starting guesses; the v0 test sets the real baseline.

## Users and use cases

Two users: Tim runs the pipeline, Joe consumes the leads.

- **As Tim,** I give Foreman a CSV of URLs and get every company enriched without babysitting it.
- **As Tim,** I search "HVAC contractors" in "Morris County, NJ" and Foreman finds the companies for me.
- **As Tim,** I re-run extraction on cached pages after improving a prompt, without re-crawling.
- **As Joe,** I get a list where each row has the owner's name, role, best email, phone, and a confidence score.
- **As Joe,** I can see why Foreman thinks someone is the owner (a quote from the About page, a license record) so my opener can reference it.
- **As Joe,** I filter to high-confidence, verified-email leads and export them to my outreach tool.
- **As Joe,** each lead comes with a short draft email (subject, personalized opener, body) built only
  from the evidence Foreman found, so I edit and send instead of writing from scratch.

## Pipeline

Eight stages run in order. Each is its own module, updates the company's status, and can be re-run on its own.

1. **Input.** A CSV of URLs, or a Google Places search (trade + county) that returns name, website, phone, and place ID. Duplicates are merged by domain.
2. **Crawl.** Fetch the sitemap and links matching about, team, contact, our-story, staff, or leadership, up to about 10 pages per domain. Respect robots.txt, rate limit per domain, and cache raw HTML. Playwright handles JS-heavy sites.
3. **Extract.** Claude Haiku reads each page and returns structured JSON: people (name, role, evidence quote, confidence) plus any emails and phones on the page. Ambiguous pages go to Sonnet.
4. **Public records.** Pluggable source modules look up the NJ HVACR license board and the BBB profile. Other states and boards come later as new modules.
5. **Email inference.** An MX lookup classifies the domain (Google Workspace, Microsoft 365, Gmail, custom, catch-all). Foreman generates pattern candidates (first@, first.last@, flast@, firstlast@) for each likely owner.
6. **Verify.** MillionVerifier checks scraped and generated emails. Catch-all domains get marked "unverifiable", not "valid".
7. **Fallback.** Hunter runs only when no verified owner email exists yet.
8. **Score and output.** Rank decision makers, mark the best contact per company, write results to Neon, and export a CSV.
9. **Draft.** For companies whose primary contact has medium or high confidence and a usable email,
   Claude Sonnet writes a short cold email from Joe at VanHaus: subject, one personalized opener, and an
   80 to 120 word body with one ask (a free 20-minute discovery call). Every specific claim must come
   from a stored evidence snippet, and the draft records which snippets it used. A validation pass checks
   the draft against the evidence; a failing draft is regenerated once, then marked `needs_review`.
   Sender, offer, call to action and signature live in `config/outreach.yaml`; the prompt is versioned in
   `prompts/`. Joe sends drafts from the dashboard, or automatic sending does for drafts that passed
   every check and have a verified email (off by default; see the README).

Status flow: pending, crawling, extracting, enriching, done, or failed (with the error saved).

## Data model (Neon Postgres)

Six tables in one Neon project. Everything runs on the `main` branch; tests that need a database use a throwaway schema.

| Table | Key columns | Purpose |
| --- | --- | --- |
| companies | id, domain (unique), name, trade, county, state, phone, places\_id, status, error, attempts, locked\_at, created\_at, updated\_at | One row per business; also the job queue |
| pages | id, company\_id, url, http\_status, html\_hash, fetched\_at, storage\_key | Cache index for crawled HTML |
| people | id, company\_id, full\_name, first\_name, last\_name, role, decision\_maker\_score, is\_primary | Candidate owners and managers |
| contacts | id, person\_id or company\_id, type (email/phone), value, origin (scraped/pattern/hunter/places), verification\_status, verified\_at | Emails and phones, at person or company level |
| sources | id, entity\_type, entity\_id, field, source\_url, snippet, fetched\_at | Provenance: where every fact came from |
| drafts | id, company\_id, person\_id, subject, opener, body, evidence\_ids (array of sources ids), prompt\_version, model, status (draft / needs\_review / approved / rejected / sent), created\_at, updated\_at | Email drafts for Joe; sent from the dashboard or by automatic sending |

**Queue pattern.** Workers claim jobs with `SELECT ... FOR UPDATE SKIP LOCKED` on `companies.status`, so several workers can run at once without Redis. Stale locks older than 15 minutes are released.

**Connections.** The Python worker uses psycopg 3 with Neon's pooled connection string. Migrations are plain numbered SQL files in `/migrations`. The v2 dashboard reads through the Neon serverless driver.

**Raw HTML.** Stored outside Postgres (local disk in v1, object storage later), keyed by `html_hash`, so the database stays small.

## Tech stack

A Python worker on Railway writing to Neon, with paid APIs only where they beat building it ourselves.

| Layer | Choice | Notes |
| --- | --- | --- |
| Worker | Python 3.12, Typer CLI | `foreman run`, `foreman export`, `foreman rerun --stage extract` |
| Fetch and parse | httpx, selectolax, Playwright fallback | Playwright also drives the license and BBB lookups |
| Extraction | Anthropic API: claude-haiku-5-5, claude-sonnet-5-5 for hard cases | Structured JSON output, prompts versioned in repo |
| DNS | dnspython | MX classification and catch-all detection |
| Discovery | Google Places API | Trade + county search |
| Verification | MillionVerifier API | No DIY SMTP checks; cloud hosts block port 25 |
| Fallback enrichment | Hunter API | Only when nothing verified |
| Database | Neon Postgres, psycopg 3 | `main` and `dev` branches |
| Hosting | Railway | Worker service + cron for batch runs |
| Dashboard (v2) | Next.js on Vercel, Neon serverless driver | Login for Tim and Joe only |
| Outreach (separate) | Instantly or Smartlead on a secondary domain | Never send cold email from vanhaus.dev |

All keys live in `.env` locally and Railway variables in production, with `.env.example` committed.

## Compliance and data rules

Foreman collects business contact info for business owners and nothing personal.

- **Business data only.** Drop home addresses, personal social profiles, and family details, even when public records include them.
- **Polite crawling.** Respect robots.txt, use a real User-Agent, and cap requests per domain.
- **No LinkedIn scraping,** and no logging in to any site to scrape it.
- **Provenance.** Every stored fact has a `sources` row, which also lets us answer "where did you get my email?"
- **Suppression list.** Anyone who opts out or asks to be removed is flagged and never exported again.
- **CAN-SPAM** (enforced in the outreach tool): working unsubscribe, a physical mailing address, honest from-name and subject.
- **Grounded drafts.** Email drafts state only facts present in stored evidence (company history,
  services, reviews, the person's role). No invented facts, numbers or compliments, no fake familiarity,
  and never personal details (family, home, health, personal social media), even if scraped text has them.
- **Retention.** Leads with no response after 12 months get archived.

## Milestones

Four phases, each gated on a result, so build time only follows proof.

&#91;embedded content: Foreman roadmap · 4 phases, 3 gates\]

v0 is next. Nothing gets built past v1 until Joe is actually using the leads.

- **v0 done when:** 20 real NJ trade URLs are enriched by hand and the hit rates are recorded against the metrics table.
- **v1 done when:** `foreman run --csv leads.csv` and `foreman run --places "HVAC contractors" --county "Morris County, NJ"` work end to end on Neon, export Joe's CSV, and have tests for extraction and email patterns.
- **v2 done when:** Joe can log in, filter by confidence and verification, and export without asking Tim.
- **v3:** decided after 30 days of outreach data.

## Costs, risks, and open questions

**Costs.** All usage-based. Budget pennies per company for Claude, Places, and verification; Hunter is the most expensive call, which is why it runs last. Neon and Railway fit in low-tier plans at this volume. Exact cost per company gets measured in v1.

**Risks**

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Catch-all domains (Workspace, M365) can't be verified | Lower verified-email rate | Mark "unverifiable", rank by pattern likelihood, lean on phone |
| License and BBB sites change layout or block bots | Public-records stage breaks | Pluggable modules, slow rate, fail soft so the pipeline continues |
| Claude picks the wrong decision maker | Joe emails an office manager | Evidence quotes + confidence score; Joe reviews before sending, and automatic sending needs a validated draft to the verified best email |
| A draft states something untrue | Joe sends a wrong or creepy email | Evidence-only prompt, validation pass, `needs_review` on failure, and `needs_review` drafts are never sent automatically |
| Cold-email deliverability | Domain gets flagged | Secondary domain, warmup, low daily volume |
| Scope creep into a SaaS | Time pulled from paying work | Stay internal until outreach books calls |

**Open questions**

- [ ] Which trades and counties does Joe target first?
- [ ] Which outreach tool does Joe use, and what CSV columns does it need?
- [x] Does the NJ license lookup tie the license to a business name, or only to the individual? Only the
  individual: the public search is person-only, so it can confirm a named owner but not find one.
- [ ] Secondary sending domain name?
