-- 007: automatic sending. The worker sends drafts that passed every check to verified
-- addresses, from one connected Zoho mailbox, slowly and only during business hours.
-- Turned on and off in the dashboard's Settings; off by default.

ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sent_auto boolean NOT NULL DEFAULT false;

-- One row: the switch, the limits, and what the worker last did.
CREATE TABLE IF NOT EXISTS auto_send (
    id             boolean PRIMARY KEY DEFAULT true CHECK (id),
    enabled        boolean NOT NULL DEFAULT false,
    username       text REFERENCES mail_senders(username) ON DELETE SET NULL,  -- whose mailbox
    since          timestamptz,           -- only drafts written after this are sent
    daily_cap      integer NOT NULL DEFAULT 100 CHECK (daily_cap BETWEEN 0 AND 500),
    gap_seconds    integer NOT NULL DEFAULT 120 CHECK (gap_seconds >= 30),
    timezone       text NOT NULL DEFAULT 'America/New_York',
    start_hour     smallint NOT NULL DEFAULT 9 CHECK (start_hour BETWEEN 0 AND 23),
    end_hour       smallint NOT NULL DEFAULT 17 CHECK (end_hour BETWEEN 1 AND 24),
    weekdays_only  boolean NOT NULL DEFAULT true,
    paused_reason  text,                  -- set by the worker when a send goes wrong
    paused_at      timestamptz,
    running_at     timestamptz,           -- lease: one worker sends at a time
    last_run_at    timestamptz,           -- last time a worker that can send looked
    updated_by     text,
    updated_at     timestamptz NOT NULL DEFAULT now()
);
INSERT INTO auto_send DEFAULT VALUES ON CONFLICT DO NOTHING;

-- Drafts that may go out without a person looking. The worker and the dashboard both read
-- this, so the rules live in one place:
--   * the company's newest draft, passed validation (status 'draft'), never sent, not
--     mid-send, and nobody pointed it at a different address;
--   * still addressed to the main contact, who is a current decision maker;
--   * going to the best email, which MillionVerifier confirmed ('valid') and nobody suppressed;
--   * the company and the address have never been emailed from Foreman.
CREATE OR REPLACE VIEW auto_send_queue AS
SELECT d.id AS draft_id, d.company_id, d.created_at, e.value AS recipient
  FROM drafts d
  JOIN companies c ON c.id = d.company_id AND c.status = 'done'
  JOIN people p ON p.id = d.person_id AND p.is_primary AND p.is_decision_maker IS NOT FALSE
  JOIN contacts e ON e.id = d.contact_id AND e.company_id = d.company_id AND e.type = 'email'
                 AND e.is_best AND NOT e.suppressed AND e.verification_status = 'valid'
 WHERE d.status = 'draft'
   AND d.sent_at IS NULL
   AND d.sending_at IS NULL
   AND d.to_email IS NULL
   AND d.id = (SELECT max(n.id) FROM drafts n WHERE n.company_id = d.company_id)
   AND NOT EXISTS (SELECT 1 FROM drafts s WHERE s.company_id = d.company_id AND s.status = 'sent')
   AND NOT EXISTS (SELECT 1 FROM drafts s WHERE lower(s.sent_to) = lower(e.value))
   AND NOT EXISTS (SELECT 1 FROM contacts x WHERE lower(x.value) = lower(e.value) AND x.suppressed);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT SELECT ON auto_send, auto_send_queue TO foreman_dashboard;
        GRANT UPDATE (enabled, username, since, paused_reason, paused_at, updated_by, updated_at)
            ON auto_send TO foreman_dashboard;
    END IF;
END $$;
