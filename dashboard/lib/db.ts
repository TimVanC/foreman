import "server-only";
import { neon } from "@neondatabase/serverless";

// The dashboard's own limited Postgres role: read everything, add companies and searches,
// flag suppression, change draft status.
export const sql = neon(process.env.DATABASE_URL ?? "");

export const VIEWS = ["all", "ready", "drafts", "no_owner"] as const;
export type View = (typeof VIEWS)[number];
export const PAGE_SIZE = 50;

export type Filters = {
  q: string;
  trade: string;
  county: string;
  view: View;
  page: number;
  minConfidence: number;
  verifiedOnly: boolean;
  ownerOnly: boolean;
  /** Email check result to show: a verification status, "none" for no email, or "" for all. */
  email: string;
};

/** The email filter's choices on the Leads page, in the order shown. */
export const EMAIL_FILTERS: { value: string; label: string }[] = [
  { value: "valid", label: "Verified" },
  { value: "unverifiable", label: "Can't confirm" },
  { value: "risky", label: "Risky" },
  { value: "unknown", label: "Not checked" },
  { value: "invalid", label: "Invalid" },
  { value: "none", label: "No email found" },
];

export function parseFilters(sp: Record<string, string | string[] | undefined>): Filters {
  const one = (k: string) => {
    const v = sp[k];
    return (Array.isArray(v) ? v[0] : v) ?? "";
  };
  const min = Number.parseFloat(one("min"));
  const page = Number.parseInt(one("page"), 10);
  const view = one("view") as View;
  return {
    q: one("q").trim(),
    trade: one("trade"),
    county: one("county"),
    view: VIEWS.includes(view) ? view : "all",
    page: Number.isFinite(page) && page > 0 ? page : 1,
    minConfidence: Number.isFinite(min) ? Math.min(1, Math.max(0, min)) : 0,
    verifiedOnly: one("verified") === "1",
    ownerOnly: one("owner") === "1",
    email: EMAIL_FILTERS.some((e) => e.value === one("email")) ? one("email") : "",
  };
}

/** Query string for these filters, with overrides (page resets unless given). */
export function filterQuery(f: Filters, over: Partial<Filters> = {}): string {
  const g = { ...f, page: 1, ...over };
  const p = new URLSearchParams();
  if (g.view !== "all") p.set("view", g.view);
  if (g.q) p.set("q", g.q);
  if (g.trade) p.set("trade", g.trade);
  if (g.county) p.set("county", g.county);
  if (g.minConfidence) p.set("min", String(g.minConfidence));
  if (g.verifiedOnly) p.set("verified", "1");
  if (g.ownerOnly) p.set("owner", "1");
  if (g.email) p.set("email", g.email);
  if (g.page > 1) p.set("page", String(g.page));
  return p.toString();
}

export type Lead = {
  id: number;
  name: string | null;
  domain: string;
  trade: string | null;
  county: string | null;
  state: string | null;
  owner_name: string | null;
  role: string | null;
  confidence: number | null;
  evidence: string | null;
  email: string | null;
  email_id: number | null;
  email_status: string | null;
  email_origin: string | null;
  email_is_owner: boolean | null;
  phone: string | null;
  source_urls: string[] | null;
  draft_id: number | null;
  draft_status: string | null;
  /** Picked in a bulk send and waiting for the worker. */
  draft_queued: boolean;
  subject: string | null;
  opener: string | null;
  body: string | null;
  signature: string | null;
};

// Same rules as the Python export: done companies, primary person, best non-suppressed contacts.
export async function allLeads(f: Filters): Promise<Lead[]> {
  const like = f.q ? `%${f.q}%` : null;
  const rows = (await sql`
    SELECT c.id, c.name, c.domain, c.trade, c.county, c.state,
           p.full_name AS owner_name, p.role, p.decision_maker_score AS confidence, p.evidence,
           e.value AS email, e.id AS email_id, e.verification_status AS email_status,
           e.origin AS email_origin, (e.person_id IS NOT NULL AND e.person_id = p.id) AS email_is_owner,
           ph.value AS phone,
           (SELECT array_agg(DISTINCT s.source_url ORDER BY s.source_url)
              FROM sources s
             WHERE s.source_url IS NOT NULL AND (
                   (s.entity_type = 'person' AND s.entity_id = p.id)
                OR (s.entity_type = 'contact' AND s.entity_id = e.id))) AS source_urls,
           d.id AS draft_id, d.status AS draft_status, (d.queued_at IS NOT NULL) AS draft_queued, d.subject, d.opener, d.body, d.signature
      FROM companies c
      LEFT JOIN LATERAL (SELECT * FROM drafts WHERE company_id = c.id ORDER BY id DESC LIMIT 1) d ON true
      LEFT JOIN people p ON p.company_id = c.id AND p.is_primary
      LEFT JOIN contacts e ON e.company_id = c.id AND e.type = 'email' AND e.is_best AND NOT e.suppressed
      LEFT JOIN contacts ph ON ph.company_id = c.id AND ph.type = 'phone' AND ph.is_best AND NOT ph.suppressed
     WHERE c.status = 'done'
       AND c.contacted_at IS NULL
       AND (${like}::text IS NULL OR c.name ILIKE ${like} OR c.domain ILIKE ${like}
            OR p.full_name ILIKE ${like})
       AND (${f.trade || null}::text IS NULL OR c.trade = ${f.trade || null})
       AND (${f.county || null}::text IS NULL OR c.county = ${f.county || null})
     ORDER BY (p.id IS NULL), p.decision_maker_score DESC NULLS LAST, c.name
  `) as Lead[];
  // A lead that has been emailed leaves this list; it lives on the Sent page from then on.
  // One queued to send lives on the Queue page until it goes out.
  return rows.filter(
    (r) =>
      r.draft_status !== "sent" &&
      !r.draft_queued &&
      (r.confidence ?? 0) >= f.minConfidence &&
      (!f.verifiedOnly || r.email_status === "valid") &&
      (!f.ownerOnly || !!r.owner_name) &&
      (!f.email || (f.email === "none" ? !r.email : !!r.email && (r.email_status ?? "unknown") === f.email)),
  );
}

export function inView(r: Lead, view: View): boolean {
  switch (view) {
    case "ready":
      return !!r.owner_name && !!r.email && r.email_status === "valid";
    case "drafts":
      return r.draft_status === "draft" || r.draft_status === "needs_review";
    case "no_owner":
      return !r.owner_name;
    default:
      return true;
  }
}

/** Leads for the CSV export: every lead matching the filters and tab, not just one page. */
export async function leads(f: Filters): Promise<Lead[]> {
  return (await allLeads(f)).filter((r) => inView(r, f.view));
}

/** Drafts Joe can use; needs_review and rejected stay out of exports. */
export const EXPORTABLE_DRAFT = new Set(["draft", "approved"]);

export const DRAFT_LABEL: Record<string, string> = {
  draft: "Ready to review",
  needs_review: "Check first",
  approved: "Approved",
  rejected: "Rejected",
  sent: "Sent",
};
export const DRAFT_TONE: Record<string, string> = {
  draft: "info",
  needs_review: "warn",
  approved: "ok",
  rejected: "gray",
  sent: "ok",
};

export function fullBody(body: string, signature: string | null): string {
  return `${body.trimEnd()}\n${signature ?? ""}`.trim();
}

/** Email verification, in plain words. */
export const EMAIL_STATUS: Record<string, { label: string; tone: string; help: string }> = {
  valid: { label: "Verified", tone: "ok", help: "The mail server confirmed this inbox exists." },
  unverifiable: {
    label: "Can't confirm",
    tone: "warn",
    help: "The company's mail server accepts every address, so no inbox can be confirmed. Often still correct.",
  },
  risky: { label: "Risky", tone: "warn", help: "The check was inconclusive. It may bounce." },
  unknown: { label: "Not checked", tone: "gray", help: "Not checked yet." },
  invalid: { label: "Invalid", tone: "bad", help: "The mail server rejected this address." },
};

/** Where an email or phone came from, in plain words. */
export const ORIGIN_LABEL: Record<string, string> = {
  scraped: "On their website",
  records: "Public records",
  hunter: "Hunter.io",
  pattern: "Guessed from name",
  places: "Google listing",
};

export type MatchLevel = "high" | "medium" | "low" | "none";
export function matchLevel(score: number | null, hasOwner: boolean): MatchLevel {
  if (!hasOwner || score == null) return "none";
  if (score >= 0.85) return "high";
  if (score >= 0.6) return "medium";
  return "low";
}
export const MATCH_LABEL: Record<MatchLevel, string> = {
  high: "Strong",
  medium: "Likely",
  low: "Weak",
  none: "No owner",
};
