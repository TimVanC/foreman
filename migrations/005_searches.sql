-- Lead searches started from the dashboard: "find <trade> companies in these counties".
-- The worker runs each queued search through Google Places, queues the companies it finds,
-- then enriches them as usual.
CREATE TABLE IF NOT EXISTS searches (
    id           bigserial PRIMARY KEY,
    trade        text NOT NULL,            -- label stored on each company, e.g. "Plumbing"
    query        text NOT NULL,            -- what is sent to Places, e.g. "plumbers"
    state        text NOT NULL,            -- two-letter code
    counties     text[] NOT NULL,          -- e.g. {"Morris County","Sussex County"}
    status       text NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'done', 'failed')),
    found        integer NOT NULL DEFAULT 0,   -- Places results with a website
    added        integer NOT NULL DEFAULT 0,   -- new companies queued
    known        integer NOT NULL DEFAULT 0,   -- already in Foreman
    error        text,
    created_by   text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    started_at   timestamptz,
    finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS searches_status_idx ON searches (status, id);

-- Companies remember which search found them, so a search can report its progress.
ALTER TABLE companies ADD COLUMN IF NOT EXISTS search_id bigint REFERENCES searches(id);

-- Trade labels from the first Places batches were the raw search phrases.
UPDATE companies SET trade = 'HVAC' WHERE trade = 'HVAC contractors';
UPDATE companies SET trade = 'Plumbing' WHERE trade = 'plumbers';
UPDATE companies SET trade = 'Electrical' WHERE trade = 'electricians';
UPDATE companies SET trade = 'Roofing' WHERE trade = 'roofing contractors';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT SELECT, INSERT ON searches TO foreman_dashboard;
        GRANT USAGE ON SEQUENCE searches_id_seq TO foreman_dashboard;
    END IF;
END $$;
