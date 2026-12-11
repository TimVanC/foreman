import Link from "next/link";
import { startSearch, retryFailed } from "@/app/actions";
import { AutoRefresh } from "@/components/auto-refresh";
import { Badge } from "@/components/badges";
import { FindForm } from "@/components/find-form";
import { IconCheck } from "@/components/icons";
import { STATES } from "@/lib/counties";
import { sql } from "@/lib/db";
import { budget, readSettings } from "@/lib/settings";

export const dynamic = "force-dynamic";

type SearchRow = {
  id: number;
  trade: string;
  state: string;
  counties: string[];
  status: string;
  found: number;
  added: number;
  known: number;
  error: string | null;
  created_by: string | null;
  created_at: string;
  done: number;
  working: number;
  failed: number;
};

function ago(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function where(s: SearchRow) {
  const names = s.counties.map((c) => c.replace(/ County$/, ""));
  const list = names.length > 3 ? `${names.slice(0, 3).join(", ")} +${names.length - 3} more` : names.join(", ");
  return `${list}, ${s.state}`;
}

function SearchStatus({ s }: { s: SearchRow }) {
  if (s.status === "queued") return <Badge tone="gray">Starting soon</Badge>;
  if (s.status === "running") return <Badge tone="info">Searching Google</Badge>;
  if (s.status === "failed") return <Badge tone="bad">Failed</Badge>;
  if (s.working > 0) return <Badge tone="info">Researching</Badge>;
  return (
    <Badge tone="ok">
      <IconCheck size={12} /> Complete
    </Badge>
  );
}

export default async function FindPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const sp = await searchParams;
  const settings = await readSettings();
  const [searches, [other], [spend]] = (await Promise.all([
    sql`
      SELECT s.id, s.trade, s.state, s.counties, s.status, s.found, s.added, s.known, s.error,
             s.created_by, s.created_at,
             count(c.id) FILTER (WHERE c.status = 'done')::int AS done,
             count(c.id) FILTER (WHERE c.status IN ('pending','crawling','extracting','enriching'))::int AS working,
             count(c.id) FILTER (WHERE c.status = 'failed')::int AS failed
        FROM searches s LEFT JOIN companies c ON c.search_id = s.id
       GROUP BY s.id ORDER BY s.id DESC LIMIT 25`,
    sql`
      SELECT count(*) FILTER (WHERE status IN ('pending','crawling','extracting','enriching'))::int AS working,
             count(*) FILTER (WHERE status = 'failed' AND attempts < 3)::int AS failed
        FROM companies WHERE search_id IS NULL`,
    sql`
      SELECT coalesce(sum(cost_usd) FILTER (WHERE provider = 'anthropic'), 0)::float AS claude,
             coalesce(sum(cost_usd) FILTER (WHERE provider = 'hunter'), 0)::float AS hunter
        FROM api_usage WHERE created_at >= date_trunc('month', now())`,
  ])) as [SearchRow[], { working: number; failed: number }[], { claude: number; hunter: number }[]];
  const meters = [
    { label: "AI research", spent: spend.claude, budget: budget(settings, "budget.claude_monthly_usd") },
    { label: "Hunter lookups", spent: spend.hunter, budget: budget(settings, "budget.hunter_monthly_usd") },
  ].filter((m) => m.budget > 0);
  const claudeOver = meters[0]?.label === "AI research" && meters[0].spent >= meters[0].budget;
  const hunterOver = meters.some((m) => m.label === "Hunter lookups" && m.spent >= m.budget);
  const failedTotal = other.failed + searches.reduce((n, s) => n + s.failed, 0);
  const active = searches.some((s) => s.status === "queued" || s.status === "running" || s.working > 0) || other.working > 0;

  return (
    <div className="page">
      <AutoRefresh active={active} />
      <div className="page-head">
        <div>
          <h1>Find leads</h1>
          <p>
            Pick the trades and counties to cover. Foreman finds every matching company on Google, then works out who
            runs each one and how to reach them. No list of websites needed.
          </p>
        </div>
        {meters.length > 0 && (
          <div className="budget" title="Spend this calendar month. At a cap, AI research pauses and Hunter lookups are skipped until the 1st.">
            <div className="budget-title">Spend this month</div>
            {meters.map((m) => {
              const pct = Math.min(100, (m.spent / m.budget) * 100);
              return (
                <div key={m.label} className="budget-row">
                  <div className="budget-label">
                    <span>{m.label}</span>
                    <strong>
                      ${m.spent.toFixed(2)} <span>of ${m.budget.toFixed(0)}</span>
                    </strong>
                  </div>
                  <div className={`meter${m.spent >= m.budget ? " full" : pct >= 80 ? " high" : ""}`}>
                    <span style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {claudeOver && (
        <div className="banner warn">
          <span className="grow">
            This month&apos;s AI budget is used up, so research is paused. Searches still run and new companies wait in
            the queue; Foreman starts on them again on the 1st.
          </span>
        </div>
      )}
      {hunterOver && (
        <div className="banner warn">
          <span className="grow">
            This month&apos;s Hunter budget is used up. Research continues, but Foreman won&apos;t ask Hunter for an
            owner&apos;s email when the website doesn&apos;t list one, so fewer leads will have an email until the 1st.
          </span>
        </div>
      )}

      {sp.started && (
        <div className="banner ok">
          <IconCheck />
          <span className="grow">
            {sp.started !== "1" ? `${sp.started} searches started, one per trade.` : "Search started."} Foreman picks
            {sp.started !== "1" ? " them" : " it"} up within 5 minutes; progress shows below and leads appear on the
            Leads page as each company finishes.
          </span>
        </div>
      )}
      {sp.added !== undefined && (
        <div className="banner ok">
          <IconCheck />
          <span className="grow">
            Added {sp.added} {sp.added === "1" ? "website" : "websites"} to research
            {sp.known && sp.known !== "0" ? ` (${sp.known} already in Foreman)` : ""}.
          </span>
        </div>
      )}
      {sp.error && (
        <div className="banner bad">
          {sp.error === "counties" ? "Pick at least one county." : "Choose at least one trade and a state."}
        </div>
      )}

      <div className="find-grid">
        <FindForm states={STATES} action={startSearch} />
        <aside className="card card-pad">
          <h2 style={{ fontSize: 15, marginBottom: 14 }}>How it works</h2>
          <ol className="steps">
            <li>
              <span className="num">1</span>
              <div>
                <strong>Find companies</strong>Foreman searches Google Maps for the trade in each county you picked (up to
                60 per county).
              </div>
            </li>
            <li>
              <span className="num">2</span>
              <div>
                <strong>Identify the owner</strong>It reads each company&apos;s website and public records to find who runs
                it.
              </div>
            </li>
            <li>
              <span className="num">3</span>
              <div>
                <strong>Find contact details</strong>It finds and verifies the owner&apos;s email and the best phone number.
              </div>
            </li>
            <li>
              <span className="num">4</span>
              <div>
                <strong>Draft an email</strong>When it&apos;s confident, it writes a short personal email for you to review.
              </div>
            </li>
          </ol>
          <p className="muted" style={{ fontSize: 12.5, marginTop: 18, marginBottom: 0 }}>
            Each company takes a minute or two. A county usually finishes within the hour.
          </p>
        </aside>
      </div>

      <h2 className="section-title">
        Recent searches <span className="count">{searches.length || ""}</span>
      </h2>
      <div className="card">
        {searches.length === 0 && other.working === 0 ? (
          <div className="empty-state">
            <h3>No searches yet</h3>
            <p>Your searches and their progress will show here.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data stack">
              <thead>
                <tr>
                  <th>Search</th>
                  <th>Status</th>
                  <th>Companies found</th>
                  <th>Research progress</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {other.working > 0 && (
                  <tr>
                    <td>
                      <div className="cell-title">Earlier batch</div>
                      <div className="cell-sub">Added before searches were tracked</div>
                    </td>
                    <td data-label="Status">
                      <Badge tone="info">Researching</Badge>
                    </td>
                    <td data-label="Research progress">{other.working} still in progress</td>
                  </tr>
                )}
                {searches.map((s) => {
                  const total = s.done + s.working + s.failed;
                  const pct = total ? Math.round((100 * s.done) / total) : 0;
                  return (
                    <tr key={s.id}>
                      <td>
                        <Link href={`/?trade=${encodeURIComponent(s.trade)}`} className="cell-title">
                          {s.trade}
                        </Link>
                        <div className="cell-sub">{where(s)}</div>
                      </td>
                      <td data-label="Status">
                        <SearchStatus s={s} />
                        {s.error && <div className="cell-sub" style={{ color: "var(--bad)" }}>{s.error}</div>}
                      </td>
                      <td data-label="Companies found">
                        {s.status === "queued" ? (
                          <span className="muted">–</span>
                        ) : (
                          <>
                            <div>{s.found} found</div>
                            <div className="cell-sub">
                              {s.added} new{s.known ? ` · ${s.known} already in Foreman` : ""}
                            </div>
                          </>
                        )}
                      </td>
                      <td data-label="Research progress" style={{ minWidth: 200 }}>
                        {total ? (
                          <>
                            <div className="progress">
                              <span style={{ width: `${pct}%` }} />
                            </div>
                            <div className="cell-sub">
                              {s.done} of {total} researched
                              {s.failed ? ` · ${s.failed} couldn't be read` : ""}
                            </div>
                          </>
                        ) : (
                          <span className="muted">{s.status === "done" ? "Nothing new to research" : "–"}</span>
                        )}
                      </td>
                      <td className="nowrap" data-label="Started">
                        <div>{ago(s.created_at)}</div>
                        {s.created_by && <div className="cell-sub" style={{ textTransform: "capitalize" }}>by {s.created_by}</div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {failedTotal > 0 && (
        <form action={retryFailed} style={{ marginTop: 12, display: "flex", gap: 10, alignItems: "center" }}>
          <span className="muted">
            {failedTotal} {failedTotal === 1 ? "website" : "websites"} couldn&apos;t be read (site down or blocking
            robots).
          </span>
          <button className="btn secondary sm" type="submit">
            Try again
          </button>
        </form>
      )}
    </div>
  );
}
