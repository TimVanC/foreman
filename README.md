# Foreman

Internal VanHaus tool. Give it a small trade company's website (or a trade + county
search) and it returns the owner or decision maker with a direct business email and phone,
plus where every fact came from.

- Spec: [docs/PRD.md](docs/PRD.md)
- Build plan and repo layout: [docs/PLAN.md](docs/PLAN.md)

## Setup

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,browser]"
.venv\Scripts\python -m playwright install chromium   # only needed for JS-built sites
copy .env.example .env                                # then fill in the keys
```

`.env` needs `DATABASE_URL` (Neon pooled string for the `foreman` project's `main` branch) and the API
keys. Missing paid keys degrade gracefully: no MillionVerifier key means emails stay
`unknown`; no Hunter key skips the fallback; no Anthropic key means regex-only extraction.

## Use

```powershell
foreman migrate
foreman run --csv leads.csv --trade HVAC --county "Morris County, NJ" --state NJ
foreman run --places "HVAC contractors" --county "Morris County, NJ"
foreman export --min-confidence 0.7 --verified-only --out exports/joe.csv
foreman rerun --stage extract                 # after changing a prompt; no re-crawl
foreman rerun --stage verify --domain acmehvac.com
foreman status                                # queue, hit rates vs targets, cost per company
foreman suppress someone@acmehvac.com         # opt-out: never exported again
foreman retry                                 # failed companies back to pending
foreman draft --company acmehvac.com          # draft (or redraft) one company's email
foreman rerun --stage draft                   # regenerate drafts after a prompt/config change
```

The CSV needs a `url` (or `website` / `domain`) column; `name`, `trade`, `county`,
`state`, `phone` are optional. Export columns: company, domain, trade, county, owner_name,
role, best_email, email_status, email_origin, phone, confidence, evidence, source_urls,
subject, opener, body, draft_status. The draft columns are filled only for drafts that are
`draft` (ready for review) or `approved`; `body` includes the signature.

`email_status` meanings: `valid` (mailbox confirmed), `unverifiable` (catch-all domain:
the server accepts everything, so it can't be confirmed), `risky`, `unknown`, `invalid`
(never exported as best email).

## Dashboard (Vercel)

`dashboard/` is a Next.js app for Tim and Joe:

- **Leads**: tabs for all leads, ready to contact (owner plus verified email), drafts to
  review and no owner found; search, trade and area filters; CSV export of the current view.
- **Find leads**: pick one or more trades (or type others), a state and one or more counties. The
  dashboard saves one search per trade; the worker runs each through Google Places, queues every company
  it finds, and researches them. Pasting specific websites is optional. Progress per search
  is shown on the same page.
- **Company page**: who to contact, the email draft with approve/reject/mark sent, the facts
  it used, every person and contact with sources, and suppress.

It reads the same Neon database through a limited role (`foreman_dashboard`: read, add
companies and searches, flag suppression, change draft status).

- Live: https://foreman-swart-ten.vercel.app (Vercel project `foreman`, team Tim's projects)
- Sign-in page. Accounts are the `DASHBOARD_USERS` variable (`tim:...,joe:...`); sessions are
  signed with `SESSION_SECRET` (32+ random characters). Both are set in Vercel and in
  `dashboard/.env.local`. You stay signed in until you sign out; removing a user from
  `DASHBOARD_USERS` or changing `SESSION_SECRET` signs people out.
- County lists come from the Census Bureau (`dashboard/lib/counties.json`, rebuilt with
  `python scripts/build_counties.py`).
- The dashboard never crawls; searches and companies added there wait for the worker.
- Deploy: the Vercel project is not connected to Git yet, so deploy from the CLI:

```powershell
cd dashboard
npx vercel deploy --prod --scope tims-projects-6e08583a
```

## Worker on Railway

The worker runs on Railway (project `foreman`, service `worker`) as a cron job every 5
minutes: `foreman run --no-export` runs any searches saved in the dashboard, researches
whatever is queued, then exits. Built from the repo's `Dockerfile`; the HTML cache lives on a
Railway volume at `/data`. Variables: `DATABASE_URL` and the four API keys.

- Railway only rebuilds when a pushed file matches the service's watch paths (`src`,
  `migrations`, `prompts`, `config`, `pyproject.toml`, `Dockerfile`). If a push doesn't
  start a build, trigger one from the Railway dashboard (Deploy latest commit).
- Companies crawled on Railway have their HTML there, not on your laptop, so
  `rerun --stage extract` for them refuses locally; use `--stage crawl` or run it on Railway.

## Pipeline

`pending → crawling → extracting → enriching → done | failed`. Each stage is in
`src/foreman/stages/` and is safe to re-run. Several workers can run at once
(`--workers`); they claim companies with `FOR UPDATE SKIP LOCKED`, and locks older than
15 minutes are released at the start of each run.

| Stage | What it does |
| --- | --- |
| input | CSV or Google Places → `companies`, deduped by domain |
| crawl | homepage + about/team/contact pages (max 10), robots.txt, 1.5s per host, HTML cached in `data/html` |
| extract | regex emails/phones + Claude Haiku people extraction; names and quotes are checked against the page; ambiguous pages go to Sonnet; results cached per page + prompt version |
| records | public-records sources (`src/foreman/records/`), fail-soft |
| infer | MX lookup + pattern candidates (`first@`, `first.last@`, `flast@`, `firstlast@`), company format learned from any scraped email |
| verify | MillionVerifier, stops at the first valid address, catch-all → `unverifiable` |
| fallback | Hunter Email Finder, only when no owner email is valid |
| score | decision-maker score, primary person, best email and phone |
| draft | Sonnet writes a grounded cold email (subject, opener, 80–120 word body) from Joe; checked against the evidence, regenerated once, else `needs_review`. Never sends. |

## Email drafts

Stage 9 writes one short cold email per company for Joe to edit and send from his outreach
tool. Foreman never sends anything.

- **Who gets one:** the primary contact scores at least `min_confidence` (0.6) in
  `config/outreach.yaml`, is a current decision maker, and has a best email that is not
  invalid or suppressed.
- **What it may say:** only facts from stored evidence: the company facts extraction
  collects (founding year, services, service area, licenses, reviews, owner replies) and the
  person's role quotes. The draft lists the `sources` ids it used.
- **Checks:** body length, cited ids, every number present in the cited evidence, greeting
  name, banned phrases, personal details (family, health, home, personal social media), no
  links; then a Haiku grounding check, claim by claim. One retry with the problems listed,
  then `needs_review` with the reasons.
- **The pitch:** `config/outreach.yaml` (sender, offer, call to action, signature, banned
  phrases). While it still has `<placeholders>`, every draft is held as `needs_review`.
- **Review:** the dashboard's company page shows the draft, the evidence behind it, and
  Approve / Reject / Mark sent buttons. Each regeneration is a new row in `drafts`; approved
  and sent drafts are only redrafted with `--force`.
- **Prompts:** `prompts/draft_email_v1.md` (writer), `prompts/draft_check_v1.md` (checker).

## Public-records sources

- `bbb` (on): follows a bbb.org profile link found on the company's own site and reads the
  Business Management section. BBB's robots.txt blocks search, so Foreman never searches BBB.
- `nj_hvacr` (off): NJ Consumer Affairs license lookup. The public search is person-only, so
  it confirms people already found. Field names come from the live form, but test searches
  returned no rows, so result parsing is unconfirmed. Turn it on with
  `FOREMAN_ENABLED_RECORD_SOURCES=bbb,nj_hvacr` after checking one known licensee.

Add a source: write a module with `applies()` and `lookup()`, decorate the class with
`@register("name")`, import it in `stages/records.py`.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

Unit tests use synthetic fixtures in `tests/fixtures` (fictional `.test` businesses).
`tests/test_pipeline_db.py` runs the whole pipeline against Postgres with fake network
clients; set `TEST_DATABASE_URL` (in `.env` is fine; the `main` branch is fine) to enable it. It works in a
throwaway schema and drops it afterwards.

## Rules this code enforces

- Business contact info only; the extraction prompt ignores home addresses and personal
  social profiles, and nothing outside the company's pages and public business records is
  fetched. No LinkedIn, no logged-in scraping.
- Every stored person and contact gets a `sources` row (URL + snippet).
- Suppressed contacts survive re-runs and are never exported.
