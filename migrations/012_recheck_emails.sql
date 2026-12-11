-- 012: re-check the email addresses of leads that have an unsent draft. Someone asks for it
-- in the dashboard's Settings; the worker runs it on its next pass and leaves a summary.
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS recheck_requested_at timestamptz;
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS recheck_requested_by text;
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS recheck_started_at timestamptz;
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS recheck_done_at timestamptz;
ALTER TABLE auto_send ADD COLUMN IF NOT EXISTS recheck_summary text;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT UPDATE (recheck_requested_at, recheck_requested_by) ON auto_send TO foreman_dashboard;
    END IF;
END $$;
