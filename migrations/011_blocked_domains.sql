-- 011: domains Foreman must never email. A blocked domain (and its subdomains) is never
-- researched, never queued for automatic sending, and refused when sending by hand.
CREATE TABLE IF NOT EXISTS blocked_domains (
    domain   text PRIMARY KEY CHECK (domain = lower(domain) AND domain NOT LIKE '%@%'),
    reason   text,
    added_by text,
    added_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO blocked_domains (domain, reason, added_by)
VALUES ('rseenergygroup.com', 'Tim: never email this company', 'tim')
ON CONFLICT (domain) DO NOTHING;

-- True when an email address or a website domain falls under a blocked domain.
CREATE OR REPLACE FUNCTION is_blocked_domain(value text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM blocked_domains b
         WHERE lower(split_part(value, '@', -1)) = b.domain
            OR lower(split_part(value, '@', -1)) LIKE '%.' || b.domain);
$$;

-- Same queue as migration 007, minus blocked domains.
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
   AND NOT EXISTS (SELECT 1 FROM contacts x WHERE lower(x.value) = lower(e.value) AND x.suppressed)
   AND NOT is_blocked_domain(e.value)
   AND NOT is_blocked_domain(c.domain);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT SELECT ON blocked_domains TO foreman_dashboard;
        GRANT EXECUTE ON FUNCTION is_blocked_domain(text) TO foreman_dashboard;
    END IF;
END $$;
