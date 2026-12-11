-- 013: a lead someone already contacted outside Foreman (their own mailbox, a call). Marked on
-- the company page. Such a company leaves Leads, shows on Sent, and is never emailed
-- automatically, whether or not it has a draft.
ALTER TABLE companies ADD COLUMN IF NOT EXISTS contacted_at timestamptz;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS contacted_by text;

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
   AND NOT is_blocked_domain(c.domain)
   AND c.contacted_at IS NULL;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'foreman_dashboard') THEN
        GRANT UPDATE (contacted_at, contacted_by) ON companies TO foreman_dashboard;
    END IF;
END $$;
