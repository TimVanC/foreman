-- 015: how far apart drafts queued by hand go out. Picked in the bulk-send bar on Leads
-- (2, 3, 5 or 10 minutes); the worker reads it before every email.
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS queue_gap_seconds integer NOT NULL DEFAULT 300;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT UPDATE (queue_gap_seconds) ON auto_send TO foreman_dashboard;
    END IF;
END $$;
