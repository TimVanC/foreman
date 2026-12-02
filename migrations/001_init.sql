-- 001_init: core tables for Foreman v1.

CREATE TABLE IF NOT EXISTS companies (
    id              bigserial PRIMARY KEY,
    domain          text NOT NULL UNIQUE,
    name            text,
    trade           text,
    county          text,
    state           text,
    phone           text,
    places_id       text,
    website         text,
    email_provider  text,             -- google | microsoft | custom | none
    catch_all       boolean,          -- null = unknown
    status          text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','crawling','extracting','enriching','done','failed')),
    error           text,
    notes           jsonb NOT NULL DEFAULT '{}'::jsonb,  -- soft failures from record sources etc.
    attempts        integer NOT NULL DEFAULT 0,
    locked_at       timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS companies_status_idx ON companies (status, id);

CREATE TABLE IF NOT EXISTS pages (
    id           bigserial PRIMARY KEY,
    company_id   bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    url          text NOT NULL,
    page_type    text,                -- home | about | team | contact | other
    http_status  integer,
    html_hash    text,
    storage_key  text,
    rendered     boolean NOT NULL DEFAULT false,  -- true when fetched through Playwright
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, url)
);

CREATE TABLE IF NOT EXISTS people (
    id                     bigserial PRIMARY KEY,
    company_id             bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    full_name              text NOT NULL,
    first_name             text,
    last_name              text,
    role                   text,
    confidence             real NOT NULL DEFAULT 0,
    evidence               text,
    decision_maker_score   real NOT NULL DEFAULT 0,
    is_primary             boolean NOT NULL DEFAULT false,
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS people_company_name_uq ON people (company_id, lower(full_name));

CREATE TABLE IF NOT EXISTS contacts (
    id                   bigserial PRIMARY KEY,
    company_id           bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    person_id            bigint REFERENCES people(id) ON DELETE SET NULL,
    type                 text NOT NULL CHECK (type IN ('email','phone')),
    value                text NOT NULL,
    origin               text NOT NULL CHECK (origin IN ('scraped','pattern','hunter','places','records')),
    pattern              text,            -- e.g. first.last, for origin=pattern
    pattern_rank         integer,         -- 1 = most likely
    is_role_inbox        boolean NOT NULL DEFAULT false,  -- info@, office@ ...
    verification_status  text NOT NULL DEFAULT 'unknown'
                         CHECK (verification_status IN ('unknown','valid','invalid','unverifiable','risky')),
    verification_raw     text,
    verified_at          timestamptz,
    is_best              boolean NOT NULL DEFAULT false,
    suppressed           boolean NOT NULL DEFAULT false,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, type, value)
);
CREATE INDEX IF NOT EXISTS contacts_person_idx ON contacts (person_id);

CREATE TABLE IF NOT EXISTS sources (
    id           bigserial PRIMARY KEY,
    entity_type  text NOT NULL CHECK (entity_type IN ('company','person','contact')),
    entity_id    bigint NOT NULL,
    field        text NOT NULL,
    source_url   text,
    snippet      text,
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (entity_type, entity_id, field, source_url)
);
CREATE INDEX IF NOT EXISTS sources_entity_idx ON sources (entity_type, entity_id);

-- LLM output cache: re-running extraction with the same prompt and page is free.
CREATE TABLE IF NOT EXISTS extractions (
    html_hash       text NOT NULL,
    prompt_version  text NOT NULL,
    model           text NOT NULL,
    output          jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (html_hash, prompt_version, model)
);

-- One row per paid API call, for the cost-per-company metric.
CREATE TABLE IF NOT EXISTS api_usage (
    id          bigserial PRIMARY KEY,
    company_id  bigint REFERENCES companies(id) ON DELETE SET NULL,
    provider    text NOT NULL,     -- anthropic | places | millionverifier | hunter
    detail      text,
    units       numeric NOT NULL DEFAULT 1,
    cost_usd    numeric(10,5) NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS api_usage_company_idx ON api_usage (company_id);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version     text PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now()
);
