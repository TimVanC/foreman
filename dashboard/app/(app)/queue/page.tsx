import Link from "next/link";
import { Badge } from "@/components/badges";
import { CancelQueue } from "@/components/cancel-queue";
import { RowLink } from "@/components/row-link";
import { sql } from "@/lib/db";
import { unqueueDraft } from "@/app/mail-actions";

export const dynamic = "force-dynamic";

type QueuedRow = {
  id: number;
  company_id: number;
  company: string | null;
  domain: string | null;
  subject: string;
  recipient: string | null;
  queued_by: string;
  queued_at: string;
  sending: boolean;
  send_error: string | null;
};

type TakenOut = { id: number; company_id: number; company: string | null; domain: string | null; send_error: string };

function time(d: Date) {
  return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
}

/** The worker runs on the hour and half hour; a queue that isn't being worked starts then. */
function nextRun(now: Date): Date {
  const t = new Date(now);
  t.setUTCSeconds(0, 0);
  t.setUTCMinutes(t.getUTCMinutes() < 30 ? 30 : 60);
  return t;
}

/** Emails picked on Leads and queued to send, in the order they go out. */
export default async function QueuePage() {
  const [rows, [cfg], takenOut] = (await Promise.all([
    sql`
      SELECT d.id, d.company_id, c.name AS company, c.domain, d.subject, d.queued_by, d.queued_at,
             (d.sending_at IS NOT NULL) AS sending, d.send_error,
             coalesce(d.to_email, (SELECT value FROM contacts e WHERE e.company_id = d.company_id
                                     AND e.type = 'email' AND e.is_best AND NOT e.suppressed LIMIT 1)) AS recipient
        FROM drafts d JOIN companies c ON c.id = d.company_id
       WHERE d.queued_at IS NOT NULL AND d.sent_at IS NULL
       ORDER BY d.queued_at, d.id`,
    sql`
      SELECT a.queue_gap_seconds, a.queue_running_at,
             (SELECT max(sent_at) FROM drafts WHERE sent_by IS NOT NULL) AS last_sent
        FROM auto_send a`,
    sql`
      SELECT d.id, d.company_id, c.name AS company, c.domain, d.send_error
        FROM drafts d JOIN companies c ON c.id = d.company_id
       WHERE d.queued_by IS NOT NULL AND d.queued_at IS NULL AND d.sent_at IS NULL
         AND d.send_error IS NOT NULL
       ORDER BY d.id DESC LIMIT 50`,
  ])) as [QueuedRow[], { queue_gap_seconds: number; queue_running_at: string | null; last_sent: string | null }[], TakenOut[]];

  const gap = Number(cfg?.queue_gap_seconds ?? 300) * 1000;
  const now = new Date();
  // Rough times: the first goes out a gap after the last email while the queue is being worked,
  // or on the next worker run; the rest follow one gap apart (a short pause between runs can
  // push them back a little).
  const running = !!cfg?.queue_running_at;
  const afterLast = cfg?.last_sent ? new Date(new Date(cfg.last_sent).getTime() + gap) : now;
  let first = running ? (afterLast > now ? afterLast : now) : nextRun(now);
  if (!running && afterLast > first) first = afterLast;
  const eta = (i: number) => new Date(first.getTime() + i * gap);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Queue</h1>
          <p>
            Emails you picked on Leads, in the order they go out from your mailbox: one every{" "}
            {gap / 60000} minutes, at any hour. Right before each one, Foreman checks it may still be sent. Take one
            out and it goes back to Leads.
          </p>
        </div>
        {rows.length > 0 && (
          <div className="actions">
            <CancelQueue count={rows.length} />
          </div>
        )}
      </div>

      <div className="card">
        {rows.length === 0 ? (
          <div className="empty-state">
            <h3>Nothing queued</h3>
            <p>On Leads, press Select to send, click the drafts you want and send them a few minutes apart.</p>
            <Link className="btn" href="/?view=drafts">
              Pick drafts
            </Link>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data stack">
              <thead>
                <tr>
                  <th>#</th>
                  <th>To</th>
                  <th>Subject</th>
                  <th>Goes out</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <RowLink key={r.id} href={`/company/${r.company_id}`}>
                    <td data-label="#" className="faint">{i + 1}</td>
                    <td data-label="To">
                      <strong>{r.company || r.domain}</strong>
                      <div className="cell-sub">{r.recipient ?? "No address"}</div>
                    </td>
                    <td data-label="Subject">
                      {r.subject}
                      {r.send_error && <div className="cell-sub" style={{ color: "var(--bad)" }}>{r.send_error}</div>}
                    </td>
                    <td data-label="Goes out" className="nowrap">
                      {r.sending ? (
                        <Badge tone="info">Sending now</Badge>
                      ) : (
                        <>
                          about {time(eta(i))} ET
                          <div className="cell-sub">queued by {r.queued_by}</div>
                        </>
                      )}
                    </td>
                    <td className="nowrap">
                      {!r.sending && (
                        <form action={unqueueDraft}>
                          <input type="hidden" name="draftId" value={r.id} />
                          <button className="btn ghost sm" type="submit">Remove</button>
                        </form>
                      )}
                    </td>
                  </RowLink>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {takenOut.length > 0 && (
        <div className="card" style={{ marginTop: 18 }}>
          <div className="card-head">
            <strong>Taken out of the queue</strong>
            <span className="muted">Not sent. They are back on Leads; the reason is below.</span>
          </div>
          <div className="table-wrap">
            <table className="data stack">
              <tbody>
                {takenOut.map((r) => (
                  <RowLink key={r.id} href={`/company/${r.company_id}`}>
                    <td data-label="Company"><strong>{r.company || r.domain}</strong></td>
                    <td data-label="Why">{r.send_error}</td>
                  </RowLink>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
