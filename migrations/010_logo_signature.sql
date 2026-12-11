-- 010: a mailbox can put the VanHaus logo above its signature. When on, its emails go out as
-- HTML (body, logo, signature); when off they stay plain text, as before.
ALTER TABLE mail_senders ADD COLUMN IF NOT EXISTS logo_signature boolean NOT NULL DEFAULT false;
-- The dashboard already has SELECT, INSERT, UPDATE and DELETE on mail_senders (migration 006).
