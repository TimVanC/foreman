import Link from "next/link";
import { DRAFT_LABEL, DRAFT_PILL, filterQuery, leads, parseFilters, sql, STATUS_LABEL } from "@/lib/db";
import { suppressContact } from "./actions";

export const dynamic = "force-dynamic";

type Stats = {
  done: number;
  pending: number;
  failed: number;
  owner: number;
  verified: number;
  any_contact: number;
  cost: number;
};

async function stats(): Promise<Stats> {
  const [row] = (await sql`
    SELECT count(*) FILTER (WHERE status = 'done')::int AS done,
           count(*) FILTER (WHERE status IN ('pending','crawling','extracting','enriching'))::int AS pending,
           count(*) FILTER (WHERE status = 'failed')::int AS failed,
           count(*) FILTER (WHERE status = 'done' AND EXISTS (
               SELECT 1 FROM people p WHERE p.company_id = c.id AND p.is_primary))::int AS owner,
           count(*) FILTER (WHERE status = 'done' AND EXISTS (
               SELECT 1 FROM contacts e WHERE e.company_id = c.id AND e.type = 'email' AND e.is_best
                  AND e.verification_status = 'valid' AND NOT e.suppressed))::int AS verified,
           count(*) FILTER (WHERE status = 'done' AND EXISTS (
               SELECT 1 FROM contacts e WHERE e.company_id = c.id AND e.is_best
                  AND NOT e.suppressed))::int AS any_contact,
           (SELECT coalesce(sum(cost_usd), 0)::float FROM api_usage) AS cost
      FROM companies c`) as Stats[];
  return row;
}

function pct(n: number, d: number) {
  return d ? `${Math.round((100 * n) / d)}%` : "–";
}

async function options() {
  const rows = (await sql`
    SELECT DISTINCT trade, county FROM companies WHERE status = 'done'`) as {
    trade: string | null;
    county: string | null;
  }[];
  const uniq = (xs: (string | null)[]) => [...new Set(xs.filter((x): x is string => !!x))].sort();
  return { trades: uniq(rows.map((r) => r.trade)), counties: uniq(rows.map((r) => r.county)) };
}

export default async function LeadsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const f = parseFilters(await searchParams);
  const [rows, s, opts] = await Promise.all([leads(f), stats(), options()]);
  const qs = filterQuery(f);

  return (
    <>
      <h1>Leads</h1>
      <p className="sub">
        Owner or decision maker for each enriched company, with the evidence behind it. Catch-all
        means the mail server accepts every address, so the email can&apos;t be confirmed.
      </p>

      <section className="stats">
        <div className="stat">
          <div className="label">Enriched</div>
          <div className="value">{s.done}</div>
          <div className="target">
            {s.pending} queued · {s.failed} failed
          </div>
        </div>
        <div className="stat">
          <div className="label">Owner found</div>
          <div className="value">{pct(s.owner, s.done)}</div>
          <div className="target">target 80%</div>
        </div>
        <div className="stat">
          <div className="label">Verified email</div>
          <div className="value">{pct(s.verified, s.done)}</div>
          <div className="target">target 50%</div>
        </div>
        <div className="stat">
          <div className="label">Any usable contact</div>
          <div className="value">{pct(s.any_contact, s.done)}</div>
          <div className="target">target 85%</div>
        </div>
        <div className="stat">
          <div className="label">Cost per company</div>
          <div className="value">{s.done ? `$${(s.cost / s.done).toFixed(3)}` : "–"}</div>
          <div className="target">target under $0.10</div>
        </div>
      </section>

      <form className="filters" method="get">
        <label>
          Search
          <input type="text" name="q" defaultValue={f.q} placeholder="Company or owner" />
        </label>
        <label>
          Trade
          <select name="trade" defaultValue={f.trade}>
            <option value="">All</option>
            {opts.trades.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label>
          County
          <select name="county" defaultValue={f.county}>
            <option value="">All</option>
            {opts.counties.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label>
          Min confidence
          <select name="min" defaultValue={String(f.minConfidence)}>
            <option value="0">Any</option>
            <option value="0.5">0.5+</option>
            <option value="0.7">0.7+</option>
            <option value="0.9">0.9+</option>
          </select>
        </label>
        <label className="check">
          <input type="checkbox" name="owner" value="1" defaultChecked={f.ownerOnly} /> Owner found
        </label>
        <label className="check">
          <input type="checkbox" name="verified" value="1" defaultChecked={f.verifiedOnly} /> Verified
          email only
        </label>
        <button className="btn" type="submit">
          Filter
        </button>
        <span className="spacer" />
        <a className="btn secondary" href={`/export${qs ? `?${qs}` : ""}`}>
          Export CSV ({rows.length})
        </a>
      </form>

      <table>
        <thead>
          <tr>
            <th>Company</th>
            <th>Owner</th>
            <th>Best email</th>
            <th>Phone</th>
            <th>Draft</th>
            <th>Confidence</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={6} className="empty">
                No leads match these filters.
              </td>
            </tr>
          )}
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="company">
                <Link href={`/company/${r.id}`}>{r.name ?? r.domain}</Link>
                <div className="small">
                  {r.domain}
                  {r.trade ? ` · ${r.trade}` : ""}
                </div>
              </td>
              <td>
                {r.owner_name ? (
                  <>
                    <div>
                      <strong>{r.owner_name}</strong>
                      {r.role ? <span className="small"> · {r.role}</span> : null}
                    </div>
                    {r.evidence && <div className="evidence">&ldquo;{r.evidence}&rdquo;</div>}
                  </>
                ) : (
                  <span className="empty">Not named on the site</span>
                )}
              </td>
              <td>
                {r.email ? (
                  <>
                    <div className="mono">{r.email}</div>
                    <span className={`pill ${r.email_status}`}>
                      {STATUS_LABEL[r.email_status ?? "unknown"] ?? r.email_status}
                    </span>{" "}
                    <span className="small">{r.email_origin}</span>{" "}
                    <form action={suppressContact} style={{ display: "inline" }}>
                      <input type="hidden" name="contactId" value={r.email_id ?? ""} />
                      <button className="btn link" type="submit" title="Opt-out: never show or export again">
                        suppress
                      </button>
                    </form>
                  </>
                ) : (
                  <span className="empty">–</span>
                )}
              </td>
              <td className="mono">{r.phone ?? "–"}</td>
              <td>
                {r.draft_status ? (
                  <Link href={`/company/${r.id}#draft`} className={`pill ${DRAFT_PILL[r.draft_status]}`}>
                    {DRAFT_LABEL[r.draft_status] ?? r.draft_status}
                  </Link>
                ) : (
                  <span className="empty">–</span>
                )}
              </td>
              <td className="num">
                <span className="bar">
                  <span style={{ width: `${Math.round((r.confidence ?? 0) * 100)}%` }} />
                </span>
                {(r.confidence ?? 0).toFixed(2)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
