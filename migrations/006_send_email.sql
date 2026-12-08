-- 006: Joe can edit drafts and send them from his own Zoho Mail mailbox via the dashboard.

-- Edits. to_email overrides the best email Foreman found; NULL means "use the best email".
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS to_email text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS edited_by text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS edited_at timestamptz;
-- Sending. sending_at is a short-lived claim so a double click can't send twice.
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sending_at timestamptz;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sent_at timestamptz;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sent_by text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sent_from text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS sent_to text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS provider_message_id text;
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS send_error text;
CREATE INDEX IF NOT EXISTS drafts_sent_to_idx ON drafts (lower(sent_to)) WHERE sent_to IS NOT NULL;

-- One row per dashboard user who connected a Zoho Mail mailbox. The client secret and
-- refresh token are encrypted by the dashboard (AES-GCM); the database never sees them plain.
CREATE TABLE IF NOT EXISTS mail_senders (
    username          text PRIMARY KEY,
    provider          text NOT NULL DEFAULT 'zoho',
    data_center       text NOT NULL,          -- com, eu, in, com.au, jp, ca
    from_address      text NOT NULL,
    display_name      text,
    account_id        text NOT NULL,
    client_id         text NOT NULL,
    client_secret_enc text NOT NULL,
    refresh_token_enc text NOT NULL,
    connected_at      timestamptz NOT NULL DEFAULT now()
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT UPDATE (subject, body, signature, to_email, edited_by, edited_at, sending_at,
                      sent_at, sent_by, sent_from, sent_to, provider_message_id, send_error)
            ON drafts TO foreman_dashboard;
        GRANT SELECT, INSERT, UPDATE, DELETE ON mail_senders TO foreman_dashboard;
        GRANT SELECT ON contacts TO foreman_dashboard;
    END IF;
END $$;
