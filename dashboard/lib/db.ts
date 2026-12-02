import "server-only";
import { neon } from "@neondatabase/serverless";

// The dashboard's own limited Postgres role: read everything, add companies, flag suppression.
export const sql = neon(process.env.DATABASE_URL ?? "");

export type Filters = {
  q: string;
  minConfidence: number;
  verifiedOnly: boolean;
  ownerOnly: boolean;
  trade: string;
  county: string;
};

export function parseFilters(sp: Record<string, string | string[] | undefined>): Filters {
  const one = (k: string) => {
    const v = sp[k];
    return (Array.isArray(v) ? v[0] : v) ?? "";
  };
  const min = Number.parseFloat(one("min"));
  return {
    q: one("q").trim(),
    minConfidence: Number.isFinite(min) ? Math.min(1, Math.max(0, min)) : 0,
    verifiedOnly: one("verified") === "1",
    ownerOnly: one("owner") === "1",
    trade: one("trade"),
    county: one("county"),
  };
}

export function filterQuery(f: Filters): string {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.minConfidence) p.set("min", String(f.minConfidence));
  if (f.verifiedOnly) p.set("verified", "1");
  if (f.ownerOnly) p.set("owner", "1");
  if (f.trade) p.set("trade", f.trade);
  if (f.county) p.set("county", f.county);
  return p.toString();
}

export type Lead = {
  id: number;
  name: string | null;
  domain: string;
  trade: string | null;
  county: string | null;
  owner_name: string | null;
  role: string | null;
  confidence: number | null;
  evidence: string | null;
  email: string | null;
  email_id: number | null;
  email_status: string | null;
  email_origin: string | null;
  phone: string | null;
  source_urls: string[] | null;
  draft_id: number | null;
  draft_status: string | null;
  subject: string | null;
  opener: string | null;
  body: string | null;
  signature: string | null;
};

// Same rules as the Python export: done companies, primary person, best non-suppressed contacts.
export async function leads(f: Filters): Promise<Lead[]> {
  const like = f.q ? `%${f.q}%` : null;
  const rows = (await sql`
    SELECT c.id, c.name, c.domain, c.trade, c.county,
           p.full_name AS owner_name, p.role, p.decision_maker_score AS confidence, p.evidence,
           e.value AS email, e.id AS email_id, e.verification_status AS email_status,
           e.origin AS email_origin, ph.value AS phone,
           (SELECT array_agg(DISTINCT s.source_url ORDER BY s.source_url)
              FROM sources s
             WHERE s.source_url IS NOT NULL AND (
                   (s.entity_type = 'person' AND s.entity_id = p.id)
                OR (s.entity_type = 'contact' AND s.entity_id = e.id))) AS source_urls,
           d.id AS draft_id, d.status AS draft_status, d.subject, d.opener, d.body, d.signature
      FROM companies c
      LEFT JOIN LATERAL (SELECT * FROM drafts WHERE company_id = c.id ORDER BY id DESC LIMIT 1) d ON true
      LEFT JOIN people p ON p.company_id = c.id AND p.is_primary
      LEFT JOIN contacts e ON e.company_id = c.id AND e.type = 'email' AND e.is_best AND NOT e.suppressed
      LEFT JOIN contacts ph ON ph.company_id = c.id AND ph.type = 'phone' AND ph.is_best AND NOT ph.suppressed
     WHERE c.status = 'done'
       AND (${like}::text IS NULL OR c.name ILIKE ${like} OR c.domain ILIKE ${like}
            OR p.full_name ILIKE ${like})
       AND (${f.trade || null}::text IS NULL OR c.trade = ${f.trade || null})
       AND (${f.county || null}::text IS NULL OR c.county = ${f.county || null})
     ORDER BY p.decision_maker_score DESC NULLS LAST, c.name
  `) as Lead[];
  return rows.filter(
    (r) =>
      (r.confidence ?? 0) >= f.minConfidence &&
      (!f.verifiedOnly || r.email_status === "valid") &&
      (!f.ownerOnly || !!r.owner_name),
  );
}

/** Drafts Joe can use; needs_review and rejected stay out of exports. */
export const EXPORTABLE_DRAFT = new Set(["draft", "approved"]);

export const DRAFT_LABEL: Record<string, string> = {
  draft: "Ready for review",
  needs_review: "Needs review",
  approved: "Approved",
  rejected: "Rejected",
  sent: "Sent",
};

/** The draft's CSS pill class, reusing the email-status colours. */
export const DRAFT_PILL: Record<string, string> = {
  draft: "unknown",
  needs_review: "risky",
  approved: "valid",
  rejected: "invalid",
  sent: "valid",
};

export function fullBody(body: string, signature: string | null): string {
  return `${body.trimEnd()}\n${signature ?? ""}`.trim();
}

export const STATUS_LABEL: Record<string, string> = {
  valid: "Verified",
  unverifiable: "Catch-all",
  risky: "Risky",
  unknown: "Unchecked",
  invalid: "Invalid",
};
