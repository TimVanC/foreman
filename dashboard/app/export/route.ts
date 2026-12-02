import { EXPORTABLE_DRAFT, fullBody, leads, parseFilters } from "@/lib/db";

export const dynamic = "force-dynamic";

const COLUMNS = [
  "company", "domain", "trade", "county", "owner_name", "role", "best_email", "email_status",
  "email_origin", "phone", "confidence", "evidence", "source_urls",
  "subject", "opener", "body", "draft_status",
] as const;

function cell(v: unknown): string {
  const s = v == null ? "" : String(v).replace(/\r?\n/g, " ");
  // Quote always; neutralise spreadsheet formulas in scraped text.
  const safe = /^[=+\-@]/.test(s) ? `'${s}` : s;
  return `"${safe.replace(/"/g, '""')}"`;
}

export async function GET(request: Request) {
  const sp = Object.fromEntries(new URL(request.url).searchParams);
  const rows = await leads(parseFilters(sp));
  const lines = [COLUMNS.join(",")];
  for (const r of rows) {
    const usable = !!r.draft_status && EXPORTABLE_DRAFT.has(r.draft_status);
    lines.push(
      [
        r.name ?? r.domain, r.domain, r.trade, r.county, r.owner_name, r.role, r.email,
        r.email_status, r.email_origin, r.phone, (r.confidence ?? 0).toFixed(2),
        r.evidence?.slice(0, 300), (r.source_urls ?? []).join(" "),
        usable ? r.subject : "", usable ? r.opener : "",
        usable && r.body ? fullBody(r.body, r.signature) : "", r.draft_status ?? "",
      ].map(cell).join(","),
    );
  }
  const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
  return new Response(lines.join("\r\n") + "\r\n", {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="foreman-${stamp}.csv"`,
      "Cache-Control": "no-store",
    },
  });
}
