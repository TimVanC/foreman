import { sql } from "@/lib/db";
import { addCompanies, retryFailed } from "../actions";

export const dynamic = "force-dynamic";

export default async function AddPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const sp = await searchParams;
  const queue = (await sql`
    SELECT domain, status, error, updated_at FROM companies
     WHERE status <> 'done' ORDER BY updated_at DESC LIMIT 50`) as {
    domain: string;
    status: string;
    error: string | null;
    updated_at: string;
  }[];
  const failed = queue.filter((q) => q.status === "failed").length;

  return (
    <>
      <h1>Add companies</h1>
      <p className="sub">
        Paste websites, one per line. They join the queue and are enriched the next time the
        Foreman worker runs (<span className="mono">foreman run</span>). Domains already in Foreman
        are skipped.
      </p>

      {sp.added !== undefined && (
        <div className="notice">
          Queued {sp.added} new {sp.added === "1" ? "company" : "companies"}
          {sp.known && sp.known !== "0" ? `; ${sp.known} already known` : ""}.
        </div>
      )}

      <form action={addCompanies} className="card">
        <textarea name="urls" required placeholder={"acmehvac.com\nhttps://www.example-plumbing.com/about"} />
        <div className="grid2" style={{ marginTop: 12 }}>
          <label className="small">
            Trade
            <br />
            <input type="text" name="trade" placeholder="HVAC" />
          </label>
          <label className="small">
            County
            <br />
            <input type="text" name="county" placeholder="Morris County, NJ" />
          </label>
          <label className="small">
            State
            <br />
            <input type="text" name="state" placeholder="NJ" maxLength={2} />
          </label>
        </div>
        <div style={{ marginTop: 12 }}>
          <button className="btn" type="submit">
            Add to queue
          </button>
        </div>
      </form>

      <h2>Not done yet ({queue.length})</h2>
      {failed > 0 && (
        <form action={retryFailed} style={{ marginBottom: 8 }}>
          <button className="btn secondary" type="submit">
            Retry {failed} failed
          </button>
        </form>
      )}
      <table>
        <thead>
          <tr>
            <th>Domain</th>
            <th>Status</th>
            <th>Error</th>
          </tr>
        </thead>
        <tbody>
          {queue.length === 0 && (
            <tr>
              <td colSpan={3} className="empty">
                Queue is empty.
              </td>
            </tr>
          )}
          {queue.map((q) => (
            <tr key={q.domain}>
              <td className="mono">{q.domain}</td>
              <td>
                <span className={`pill ${q.status === "failed" ? "invalid" : "unknown"}`}>{q.status}</span>
              </td>
              <td className="small">{q.error ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
