import { headers } from "next/headers";
import Link from "next/link";
import { Badge } from "@/components/badges";
import { RowLink } from "@/components/row-link";
import { sql } from "@/lib/db";

export const dynamic = "force-dynamic";

const LIMIT = 500;

type SentRow = {
  id: string;
  company_id: number;
  company: string | null;
  domain: string | null;
  subject: string | null;
  sent_to: string | null;
  /** Marked as sent by hand before Foreman could send; the time is when it was marked. */
  marked: boolean;
  sent_from: string | null;
  sent_at: string;
  sent_auto: boolean;
};

type Totals = { total: number; today: number; week: number };

function when(iso: string) {
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "America/New_York" });
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
  return { day, time };
}

/** Every email Foreman sent to a lead from the signed-in user's mailbox, newest first. */
export default async function SentPage() {
  const user = (await headers()).get("x-foreman-user") ?? "";
  const [rows, [totals]] = (await Promise.all([
    sql`
      SELECT * FROM (
        SELECT 'd' || d.id AS id, d.company_id, c.name AS company, c.domain, d.subject, d.sent_to, d.sent_from,
               coalesce(d.sent_at, d.updated_at) AS sent_at, d.sent_auto, (d.sent_at IS NULL) AS marked
          FROM drafts d JOIN companies c ON c.id = d.company_id
         WHERE (d.sent_at IS NOT NULL AND d.sent_to IS NOT NULL AND d.sent_by = ${user})
            OR (d.status = 'sent' AND d.sent_at IS NULL)
        UNION ALL
        SELECT 'c' || c.id, c.id, c.name, c.domain, NULL, NULL, NULL, c.contacted_at, false, true
          FROM companies c
         WHERE c.contacted_at IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM drafts s WHERE s.company_id = c.id AND s.status = 'sent')) x
       ORDER BY sent_at DESC LIMIT ${LIMIT}`,
    sql`
      SELECT count(*)::int AS total,
             count(*) FILTER (WHERE at >= date_trunc('day', now() AT TIME ZONE 'America/New_York')
                                         AT TIME ZONE 'America/New_York')::int AS today,
             count(*) FILTER (WHERE at >= now() - interval '7 days')::int AS week
        FROM (
          SELECT coalesce(sent_at, updated_at) AS at FROM drafts
           WHERE (sent_at IS NOT NULL AND sent_to IS NOT NULL AND sent_by = ${user})
              OR (status = 'sent' AND sent_at IS NULL)
          UNION ALL
          SELECT c.contacted_at FROM companies c
           WHERE c.contacted_at IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM drafts s WHERE s.company_id = c.id AND s.status = 'sent')) x`,
  ])) as [SentRow[], Totals[]];

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Sent</h1>
          <p>
            Every email Foreman sent to a lead from your mailbox, by hand or automatically, newest first, plus leads
            marked as sent by hand. Click a row to open the company and read the email. A lead listed here no longer
            shows under Leads. Replies arrive in your Zoho Mail inbox.
          </p>
        </div>
      </div>

      <section className="kpis">
        <div className="card kpi">
          <div className="label">Sent today</div>
          <div className="value">{totals.today}</div>
        </div>
        <div className="card kpi">
          <div className="label">Last 7 days</div>
          <div className="value">{totals.week}</div>
        </div>
        <div className="card kpi">
          <div className="label">All time</div>
          <div className="value">{totals.total}</div>
        </div>
      </section>

      <div className="card">
        {rows.length === 0 ? (
          <div className="empty-state">
            <h3>Nothing sent yet</h3>
            <p>
              Emails you send to leads show up here. Test emails from Settings aren&apos;t listed, since they
              don&apos;t go to a lead.
            </p>
            <Link className="btn" href="/?view=drafts">
              Review drafts
            </Link>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data stack">
              <thead>
                <tr>
                  <th>To</th>
                  <th>Subject</th>
                  <th>From</th>
                  <th>Sent</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const t = when(r.sent_at);
                  return (
                    <RowLink key={r.id} href={`/company/${r.company_id}`}>
                      <td data-label="To">
                        <strong>{r.company || r.domain}</strong>
                        <div className="cell-sub">{r.sent_to ?? "Address not recorded"}</div>
                      </td>
                      <td data-label="Subject">{r.subject ?? <span className="faint">Contacted outside Foreman</span>}</td>
                      <td data-label="From">{r.sent_from ?? <span className="faint">Outside Foreman</span>}</td>
                      <td data-label="Sent">
                        {t.day}
                        <div className="cell-sub">
                          {t.time} ET ·{" "}
                          <Badge tone={r.sent_auto ? "info" : "gray"}>
                            {r.marked ? (r.subject ? "Marked sent" : "Already contacted") : r.sent_auto ? "Automatic" : "By hand"}
                          </Badge>
                        </div>
                      </td>
                    </RowLink>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {totals.total > rows.length && (
          <p className="muted" style={{ padding: "12px 16px", margin: 0 }}>
            Showing the newest {rows.length} of {totals.total}.
          </p>
        )}
      </div>
    </div>
  );
}
