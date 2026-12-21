-- 014: drafts picked in the dashboard (bulk select on Leads) and queued to send by hand. The
-- worker sends them one every five minutes, from the mailbox of whoever queued them, inside the
-- sending hours. Unlike automatic sending, the address doesn't need to be verified: a person
-- chose these. queue_running_at keeps two workers from working the queue at once.
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS queued_at timestamptz;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS queued_by text;
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS queue_running_at timestamptz;

CREATE INDEX IF NOT EXISTS drafts_queued ON drafts (queued_at) WHERE queued_at IS NOT NULL;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT UPDATE (queued_at, queued_by) ON drafts TO foreman_dashboard;
    END IF;
END $$;
