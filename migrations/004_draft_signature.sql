-- 004: snapshot the signature used for each draft, so every export (CLI or dashboard)
-- produces the same email without reading config/outreach.yaml.
ALTER TABLE drafts ADD COLUMN IF NOT EXISTS signature text;
