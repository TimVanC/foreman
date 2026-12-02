-- 003: email drafts for Joe. Foreman never sends; status is set by people in the dashboard.
CREATE TABLE IF NOT EXISTS drafts (
    id              bigserial PRIMARY KEY,
    company_id      bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    person_id       bigint REFERENCES people(id) ON DELETE SET NULL,
    contact_id      bigint REFERENCES contacts(id) ON DELETE SET NULL,
    subject         text NOT NULL,
    opener          text NOT NULL,
    body            text NOT NULL,
    evidence_ids    bigint[] NOT NULL DEFAULT '{}',
    prompt_version  text NOT NULL,
    model           text NOT NULL,
    status          text NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft','needs_review','approved','rejected','sent')),
    review_notes    text,           -- why validation flagged it
    attempts        integer NOT NULL DEFAULT 1,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
-- Every generation is a new row; the newest per company is the current draft.
CREATE INDEX IF NOT EXISTS drafts_company_idx ON drafts (company_id, id DESC);

-- The dashboard role (if this database has it) may read drafts and change their status only.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT SELECT ON drafts TO foreman_dashboard;
        GRANT UPDATE (status, updated_at) ON drafts TO foreman_dashboard;
    END IF;
END $$;
