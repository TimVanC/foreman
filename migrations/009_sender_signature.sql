-- 009: each connected mailbox can have its own signature, so Tim and Joe can both send.
-- When a draft's body hasn't been hand-edited, the sending mailbox's signature replaces the
-- default one from The pitch (stored on the draft). NULL means "use the default".
ALTER TABLE mail_senders ADD COLUMN IF NOT EXISTS signature text;
-- The dashboard already has SELECT, INSERT, UPDATE and DELETE on mail_senders (migration 006).
