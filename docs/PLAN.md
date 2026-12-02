# Foreman v1 build plan

Source of truth for scope: [PRD.md](PRD.md). This doc covers how v1 is built.

## Shape

One Python package (`foreman`) with a Typer CLI. A company row in Neon is both the
record and the job. Workers claim a company, run all stages for it in order, and
write status as they go. Every stage is a plain function `run(conn, company)` that
is safe to call again: writes are upserts keyed on natural keys, and expensive
calls are cached (HTML on disk by hash, LLM output by `(html_hash, prompt_version)`,
verification results for 30 days).

```
pending -> crawling -> extracting -> enriching -> done
                                              \-> failed (error + attempts saved)
```

| Status | Stages run |
| --- | --- |
| crawling | 2 crawl |
| extracting | 3 extract |
| enriching | 4 public records, 5 email inference, 6 verify, 7 Hunter fallback, 8 score |
| done | export reads from here |

## Repo layout

```
foreman/
├── pyproject.toml            # deps, ruff, pytest config, `foreman` entry point
├── .env.example              # every key the app reads (no values)
├── README.md                 # setup + daily use
├── docs/
│   ├── PRD.md
│   └── PLAN.md               # this file
├── migrations/
│   └── 001_init.sql          # plain numbered SQL, applied by `foreman migrate`
├── prompts/
│   └── extract_v1.md         # versioned extraction prompt (version = file stem)
├── src/foreman/
│   ├── cli.py                # run / export / rerun / migrate / status / suppress / retry
│   ├── config.py             # Settings from env (.env locally, Railway vars in prod)
│   ├── db.py                 # connect, migrations runner, queue claim/release
│   ├── repo.py               # upserts for people / contacts / sources / pages
│   ├── storage.py            # raw HTML cache on disk, keyed by sha256
│   ├── usage.py              # api_usage logging (cost per company)
│   ├── worker.py             # claim loop, status transitions, threads
│   ├── util/
│   │   ├── domains.py        # URL -> registrable domain, dedupe key
│   │   ├── names.py          # name splitting, nickname-safe normalization
│   │   ├── contacts.py       # email/phone regex, Cloudflare email decode, role-inbox detect
│   │   └── html.py           # HTML -> readable text, link extraction
│   ├── clients/
│   │   ├── llm.py            # Anthropic structured output (Haiku, escalate to Sonnet)
│   │   ├── places.py         # Google Places Text Search (New)
│   │   ├── millionverifier.py
│   │   └── hunter.py
│   ├── stages/
│   │   ├── input.py          # 1 CSV / Places -> companies (dedupe by domain)
│   │   ├── crawl.py          # 2 robots, sitemap, keyword links, rate limit, Playwright fallback
│   │   ├── extract.py        # 3 regex contacts + LLM people, evidence check
│   │   ├── records.py        # 4 runs every registered public-records source
│   │   ├── email_infer.py    # 5 MX classify + pattern candidates
│   │   ├── verify.py         # 6 MillionVerifier, catch-all => unverifiable
│   │   ├── fallback.py       # 7 Hunter, only with no valid owner email
│   │   ├── score.py          # 8 decision-maker score, primary person, best contact
│   │   └── export.py         # CSV for Joe, suppressed rows never exported
│   └── records/
│       ├── base.py           # RecordSource interface + registry
│       ├── nj_hvacr.py       # NJ HVACR license lookup (Playwright, fail-soft)
│       └── bbb.py            # BBB profile "Business Management" (fail-soft)
└── tests/
    ├── fixtures/html/        # synthetic trade-company pages (fictional businesses)
    ├── fixtures/llm/         # recorded structured-output responses
    └── test_*.py             # patterns, MX, extraction, crawl links, scoring, export
```

## Schema (migrations/001_init.sql)

The five PRD tables, plus two small support tables:

- `companies` — PRD columns, plus `email_provider` (google / microsoft / custom / none)
  and `catch_all` (null = unknown).
- `pages` — PRD columns, plus `page_type` and unique `(company_id, url)`.
- `people` — PRD columns, plus `confidence`, `evidence`; unique `(company_id, lower(full_name))`.
- `contacts` — `company_id` always set, `person_id` optional; `origin`, `verification_status`
  (`unknown|valid|invalid|unverifiable|risky`), `pattern_rank`, `suppressed`;
  unique `(company_id, type, value)`. Suppressed survives re-runs (upserts never clear it).
- `sources` — PRD columns. Written alongside every people/contacts insert.
- `extractions` — LLM output cache keyed by `(html_hash, prompt_version, model)`.
- `api_usage` — one row per paid call (provider, company_id, units, cost_usd) for the
  cost-per-company metric.

Queue claim:

```sql
UPDATE companies SET status='crawling', locked_at=now(), attempts=attempts+1
WHERE id = (SELECT id FROM companies WHERE status='pending' AND attempts < :max
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *;
```

Stale locks (`locked_at` older than 15 min in an in-progress status) go back to `pending`
at the start of every run.

## Stage notes

1. **Input.** CSV needs a `url`/`website`/`domain` column; optional `name`, `trade`,
   `county`, `state`, `phone`. Places uses Text Search (New) with `"<trade> in <county>"`,
   paginated to 60 results, and stores Places phone as a company-level contact
   (`origin=places`). Upsert on domain; never overwrite a non-null field with null.
2. **Crawl.** Homepage, `robots.txt` sitemaps (or `/sitemap.xml`), and homepage links whose
   href or anchor text matches about/team/contact/our-story/staff/leadership/owner. Max
   10 pages. `ForemanBot` User-Agent with a contact URL, robots.txt honored, ≥1.5s between
   requests to one host. Playwright renders the homepage only when the static text is
   nearly empty (JS-built site), and only if Playwright is installed.
3. **Extract.** Deterministic first: emails (incl. `mailto:` and Cloudflare-obfuscated),
   phones (`tel:` + US patterns). Then Haiku with structured output per page. A person is
   kept only if their name appears in the page text; an evidence quote not found verbatim
   halves confidence. Pages flagged `ambiguous` (or that fail to parse) go to Sonnet.
4. **Public records.** Each source implements `applies(company)` and `lookup(company)`.
   Sources fail soft: an exception is logged on the company, never fails the run.
   Robots.txt is honored for these sites too.
5. **Email inference.** MX via dnspython. Candidates for the top 2 people:
   `first@`, `first.last@`, `flast@`, `firstlast@` ranked in that order, unless a scraped
   personal email at the domain reveals the company pattern, which then goes first.
6. **Verify.** Scraped person emails first, then candidates in rank order. Stop at the
   first `valid`. If MillionVerifier reports `catch_all`, the domain is flagged and
   the remaining candidates are marked `unverifiable` without spending credits.
7. **Hunter.** Email Finder for the top person, only when no owner email is `valid`.
   Result is verified through MillionVerifier like any other candidate.
8. **Score.** Role weight × extraction confidence, plus corroboration (same person found
   in another source, e.g. license record). Best email: valid > scraped-unknown >
   catch-all pattern (top rank) > none. Best phone: person direct > company.

## Export columns

`company, domain, trade, county, owner_name, role, best_email, email_status,
email_origin, phone, confidence, evidence, source_urls`

Filters: `--min-confidence`, `--verified-only`, `--trade`, `--county`. Suppressed
contacts never appear; the next-best contact is used instead.

## Build stages

1. Scaffold: pyproject, config, migrations, db + queue, CLI skeleton.
2. Input + crawl + HTML cache.
3. Extract (regex + LLM) with fixtures and tests.
4. Email inference + verify + Hunter + score.
5. Public-records modules.
6. Export, README, end-to-end run on Neon.

Everything runs on the Neon `main` branch (project `foreman`); there is no separate
`dev` branch. Tests that need a database work in a throwaway schema and drop it.

## Needs from Tim before an end-to-end run

- `GOOGLE_PLACES_API_KEY`, `MILLIONVERIFIER_API_KEY`, `HUNTER_API_KEY`.
- The NJ license and BBB modules need a live check against the real sites
  (layout and bot rules change); they are written fail-soft until then.

## Stage 9: email drafts (added 2026-12-02)

See the README's "Email drafts" section for behaviour. Implementation notes:

- `extract_v3` adds `company_facts` (kind + verbatim quote). Facts are kept only if the quote
  is on the page, the kind is known, and `util/personal.py` finds no personal detail. They are
  stored as `sources` rows with `entity_type='company'`, `field='fact:<kind>:<hash>'`.
- `stages/draft.py`: eligibility, evidence gathering, Sonnet 5.5 draft with server-side
  refusal fallback, deterministic validation, Haiku grounding check, one retry, store.
- `drafts` (migrations 003, 004): one row per generation; newest is current; `signature` is
  snapshotted so every export renders the same email.
- The dashboard role may read drafts and update only `status`.
