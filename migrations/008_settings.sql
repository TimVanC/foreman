-- 008: settings edited in the dashboard (Settings → API keys, Spend caps, The pitch).
-- The worker reads them at the start of each run; a key that isn't set here falls back to
-- the worker's own environment variable, so nothing breaks while things move over.

CREATE TABLE IF NOT EXISTS app_settings (
    key         text PRIMARY KEY,         -- e.g. api.anthropic, budget.claude_monthly_usd, outreach
    secret      boolean NOT NULL DEFAULT false,
    value       jsonb,                    -- plain settings; NULL for secrets
    value_enc   text,                     -- secrets, sealed by the dashboard (AES-GCM, see lib/zoho.ts)
    hint        text,                     -- secrets: last four characters, for recognising a key
    updated_by  text,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CHECK ((secret AND value_enc IS NOT NULL AND value IS NULL)
           OR (NOT secret AND value_enc IS NULL))
);

-- Who changed what, and when. Never the values.
CREATE TABLE IF NOT EXISTS settings_log (
    id          bigserial PRIMARY KEY,
    key         text NOT NULL,
    action      text NOT NULL CHECK (action IN ('set', 'cleared')),
    changed_by  text,
    changed_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS settings_log_at_idx ON settings_log (changed_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        -- The dashboard writes sealed keys but never reads them back.
        GRANT SELECT (key, secret, value, hint, updated_by, updated_at) ON app_settings
            TO foreman_dashboard;
        GRANT INSERT, UPDATE, DELETE ON app_settings TO foreman_dashboard;
        GRANT SELECT, INSERT ON settings_log TO foreman_dashboard;
        GRANT USAGE ON SEQUENCE settings_log_id_seq TO foreman_dashboard;
        -- Automatic sending limits, edited under Settings → Email.
        GRANT UPDATE (daily_cap, gap_seconds, timezone, start_hour, end_hour, weekdays_only)
            ON auto_send TO foreman_dashboard;
    END IF;
END $$;
