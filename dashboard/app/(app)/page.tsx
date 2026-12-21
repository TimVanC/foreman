import Link from "next/link";
import { Suspense } from "react";
import { Badge, EmailBadge, Match } from "@/components/badges";
import {
  IconChevronRight,
  IconDownload,
  IconInfo,
  IconLoader,
  IconMail,
  IconPhone,
  IconPlus,
} from "@/components/icons";
import { BulkSendBar, PickDraft, SelectAll } from "@/components/bulk-send";
import { LeadFilters } from "@/components/lead-filters";
import { RowLink } from "@/components/row-link";
import {
  allLeads,
  DRAFT_LABEL,
  DRAFT_TONE,
  filterQuery,
  EMAIL_FILTERS,
  inView,
  matchLevel,
  ORIGIN_LABEL,
  PAGE_SIZE,
  parseFilters,
  sql,
  type View,
} from "@/lib/db";

export const dynamic = "force-dynamic";

const TABS: { view: View; label: string; help: string }[] = [
  { view: "all", label: "All leads", help: "" },
  { view: "ready", label: "Ready to contact", help: "Owner found and their email is verified." },
  { view: "drafts", label: "Drafts to review", help: "An email draft is waiting for your approval." },
  { view: "no_owner", label: "No owner found", help: "The website doesn't name who runs the company." },
];

const EMPTY: Record<View, { title: string; text: string }> = {
  all: { title: "No leads yet", text: "Start a search and Foreman will research each company it finds." },
  ready: { title: "Nothing ready to contact", text: "Leads land here once the owner is found and their email is verified." },
  drafts: { title: "No drafts waiting", text: "You're all caught up. New drafts appear as companies finish." },
  no_owner: { title: "Every lead has an owner", text: "Companies whose website doesn't name an owner show up here." },
};

async function overview() {
  const [row] = (await sql`
    SELECT count(*) FILTER (WHERE status = 'done')::int AS done,
           count(*) FILTER (WHERE status IN ('pending','crawling','extracting','enriching'))::int AS working,
           count(*) FILTER (WHERE status = 'done' AND EXISTS (
               SELECT 1 FROM people p WHERE p.company_id = c.id AND p.is_primary))::int AS owner,
           count(*) FILTER (WHERE status = 'done' AND EXISTS (
               SELECT 1 FROM contacts e WHERE e.company_id = c.id AND e.type = 'email' AND e.is_best
                  AND e.verification_status = 'valid' AND NOT e.suppressed))::int AS verified
      FROM companies c`) as { done: number; working: number; owner: number; verified: number }[];
  const opts = (await sql`SELECT DISTINCT trade, county FROM companies WHERE status = 'done'`) as {
    trade: string | null;
    county: string | null;
  }[];
  const uniq = (xs: (string | null)[]) => [...new Set(xs.filter((x): x is string => !!x))].sort();
  return { ...row, trades: uniq(opts.map((o) => o.trade)), counties: uniq(opts.map((o) => o.county)) };
}

type SendingHours = { timezone: string; start_hour: number; end_hour: number; weekdays_only: boolean };

/** When queued emails can go out, if not right now (they only go inside the sending hours). */
function sendingHoursNote(h: SendingHours): string | null {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: h.timezone, weekday: "short", hour: "numeric", hourCycle: "h23" })
    .formatToParts(new Date());
  const hour = Number(parts.find((p) => p.type === "hour")?.value ?? 0);
  const day = parts.find((p) => p.type === "weekday")?.value ?? "";
  const weekend = day === "Sat" || day === "Sun";
  if (!(h.weekdays_only && weekend) && hour >= h.start_hour && hour < h.end_hour) return null;
  const at = `${h.start_hour % 12 || 12}:00 ${h.start_hour < 12 ? "AM" : "PM"}`;
  let nextDay = "tomorrow";
  if (hour < h.start_hour && !(h.weekdays_only && weekend)) nextDay = "today";
  else if (h.weekdays_only && (day === "Fri" || day === "Sat")) nextDay = "Monday";
  const zone = h.timezone.split("/").pop()?.replace("_", " ");
  return `Outside sending hours: they start at ${at} ${nextDay} (${zone} time).`;
}

function pct(n: number, d: number) {
  return d ? Math.round((100 * n) / d) : 0;
}

function shortArea(county: string | null) {
  return county ?? "";
}

export default async function LeadsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const f = parseFilters(await searchParams);
  const [all, o, gapRows] = await Promise.all([
    allLeads(f),
    overview(),
    sql`SELECT queue_gap_seconds, timezone, start_hour, end_hour, weekdays_only FROM auto_send`,
  ]);
  const gapSeconds = Number(gapRows[0]?.queue_gap_seconds ?? 300);
  const hoursNote = gapRows[0] ? sendingHoursNote(gapRows[0] as SendingHours) : null;
  const counts = Object.fromEntries(TABS.map((t) => [t.view, all.filter((r) => inView(r, t.view)).length]));
  const rows = all.filter((r) => inView(r, f.view));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const page = Math.min(f.page, pages);
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const draftsWaiting = counts.drafts;
  const queued = all.filter((r) => r.draft_queued).length;
  const pickable = (r: (typeof rows)[number]) =>
    !!r.draft_id && !!r.email && !r.draft_queued && (r.draft_status === "draft" || r.draft_status === "approved");
  const exportQs = filterQuery(f);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{f.view === "drafts" ? "Drafts to review" : "Leads"}</h1>
          <p>
            Each row is a company Foreman researched: the person who runs it, the best way to reach them, and an
            email draft when there&apos;s enough to go on. Click a row for the details and sources.
          </p>
        </div>
        <div className="actions">
          <a className="btn secondary" href={`/export${exportQs ? `?${exportQs}` : ""}`}>
            <IconDownload /> Export CSV
          </a>
          <Link className="btn" href="/find">
            <IconPlus /> Find leads
          </Link>
        </div>
      </div>

      {o.working > 0 && (
        <div className="banner info">
          <IconLoader />
          <span className="grow">
            Researching <strong>{o.working}</strong> {o.working === 1 ? "company" : "companies"}. New leads appear
            here as each one finishes.
          </span>
          <Link href="/find">See progress</Link>
        </div>
      )}

      <section className="kpis">
        <div className="card kpi">
          <div className="label">Companies researched</div>
          <div className="value">{o.done}</div>
          <div className="foot">{o.working ? `${o.working} more in progress` : "Nothing in progress"}</div>
        </div>
        <div className="card kpi">
          <div className="label">Owner identified</div>
          <div className="value">
            {o.owner}
            <small>{pct(o.owner, o.done)}%</small>
          </div>
          <div className="meter">
            <span style={{ width: `${pct(o.owner, o.done)}%` }} />
          </div>
        </div>
        <div className="card kpi">
          <div className="label">Verified email</div>
          <div className="value">
            {o.verified}
            <small>{pct(o.verified, o.done)}%</small>
          </div>
          <div className="meter">
            <span style={{ width: `${pct(o.verified, o.done)}%` }} />
          </div>
        </div>
        <Link href="/?view=drafts" className="card kpi">
          <div className="label">Drafts to review</div>
          <div className="value">{draftsWaiting}</div>
          <div className="foot">{draftsWaiting ? "Waiting for your approval" : "All caught up"}</div>
        </Link>
      </section>

      <div className="card">
        <div className="tabs" role="tablist">
          {TABS.map((t) => (
            <Link key={t.view} href={`/?${filterQuery(f, { view: t.view })}`} title={t.help}
              className={f.view === t.view ? "active" : ""} role="tab" aria-selected={f.view === t.view}>
              {t.label}
              <span className="count">{counts[t.view]}</span>
            </Link>
          ))}
        </div>
        <Suspense>
          <LeadFilters trades={o.trades} counties={o.counties} emails={EMAIL_FILTERS} />
        </Suspense>

        {shown.length === 0 ? (
          <div className="empty-state">
            <h3>{EMPTY[f.view].title}</h3>
            <p>{f.q || f.trade || f.county ? "No leads match these filters." : EMPTY[f.view].text}</p>
            {f.view === "all" && !f.q && (
              <Link className="btn" href="/find">
                <IconPlus /> Find leads
              </Link>
            )}
          </div>
        ) : (
          <>
          <div className="lead-cards">
            {shown.map((r) => (
              <Link key={r.id} href={`/company/${r.id}`} className="lead-card">
                <div className="top">
                  <div className="cell-title">
                    {r.name ?? r.domain}
                    <div className="cell-sub" style={{ fontWeight: 400 }}>
                      {[r.trade, shortArea(r.county)].filter(Boolean).join(" · ") || r.domain}
                    </div>
                  </div>
                  <span className="faint">
                    <IconChevronRight />
                  </span>
                </div>
                <div className="who">
                  {r.owner_name ? (
                    <>
                      <strong>{r.owner_name}</strong>
                      <span className="muted">{r.role ?? "Role not stated"}</span>
                    </>
                  ) : (
                    <span className="faint">Owner not named on website</span>
                  )}
                </div>
                {(r.email || r.phone) && (
                  <div className="reach">
                    {r.email && (
                      <div className="line">
                        <IconMail size={14} />
                        <span className="mono">{r.email}</span>
                      </div>
                    )}
                    {r.phone && (
                      <div className="line">
                        <IconPhone size={14} />
                        {r.phone}
                      </div>
                    )}
                  </div>
                )}
                <div className="tags">
                  <Match level={matchLevel(r.confidence, !!r.owner_name)} />
                  {r.email && <EmailBadge status={r.email_status} />}
                  {r.draft_status && (
                    <Badge tone={DRAFT_TONE[r.draft_status] ?? "gray"}>Draft: {DRAFT_LABEL[r.draft_status]}</Badge>
                  )}
                </div>
              </Link>
            ))}
          </div>
          <div className="bulk-send">
            <BulkSendBar queued={queued} gapSeconds={gapSeconds} hoursNote={hoursNote} />
          </div>
          <div className="table-wrap leads-table">
            <table className="data">
              <thead>
                <tr>
                  <th className="col-pick">{shown.some(pickable) && <SelectAll />}</th>
                  <th>Company</th>
                  <th title="Who runs the company, and how sure Foreman is about it">Owner or decision maker</th>
                  <th>Best email and phone</th>
                  <th>Email draft</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <RowLink key={r.id} href={`/company/${r.id}`}>
                    <td className="col-pick">
                      {pickable(r) && <PickDraft draftId={r.draft_id!} label={r.name ?? r.domain} />}
                    </td>
                    <td className="col-company">
                      <Link href={`/company/${r.id}`} className="cell-title">
                        {r.name ?? r.domain}
                      </Link>
                      <div className="cell-sub">
                        {[r.trade, shortArea(r.county)].filter(Boolean).join(" · ") || r.domain}
                      </div>
                    </td>
                    <td>
                      {r.owner_name ? (
                        <>
                          <div style={{ fontWeight: 550 }}>{r.owner_name}</div>
                          <div className="cell-sub">{r.role ?? "Role not stated"}</div>
                        </>
                      ) : (
                        <span className="faint">Not named on website</span>
                      )}
                      <div className="cell-sub">
                        <Match level={matchLevel(r.confidence, !!r.owner_name)} />
                      </div>
                    </td>
                    <td className="col-reach">
                      {r.email ? (
                        <>
                          <div className="mono">{r.email}</div>
                          <div className="cell-sub" style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                            <EmailBadge status={r.email_status} />
                            <span>{r.email_is_owner ? "Owner's" : "Company"} · {ORIGIN_LABEL[r.email_origin ?? ""] ?? r.email_origin}</span>
                          </div>
                        </>
                      ) : (
                        <span className="faint">No email found</span>
                      )}
                      {r.phone && <div className="cell-sub nowrap">{r.phone}</div>}
                    </td>
                    <td className="nowrap">
                      {r.draft_status ? (
                        <Link href={`/company/${r.id}#draft`}>
                          {r.draft_queued ? (
                            <Badge tone="info">Queued to send</Badge>
                          ) : (
                            <Badge tone={DRAFT_TONE[r.draft_status] ?? "gray"}>{DRAFT_LABEL[r.draft_status]}</Badge>
                          )}
                        </Link>
                      ) : (
                        <span className="faint" title="Drafts are written when Foreman is confident about the owner and has their email">
                          No draft
                        </span>
                      )}
                    </td>
                  </RowLink>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
        {rows.length > 0 && (
          <div className="pager">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, rows.length)} of {rows.length}
            </span>
            <span className="spacer" />
            {page > 1 && (
              <Link className="btn secondary sm" href={`/?${filterQuery(f, { page: page - 1 })}`}>
                Previous
              </Link>
            )}
            {page < pages && (
              <Link className="btn secondary sm" href={`/?${filterQuery(f, { page: page + 1 })}`}>
                Next
              </Link>
            )}
          </div>
        )}
      </div>

      <details className="legend">
        <summary>
          <IconInfo size={14} /> How to read this table
        </summary>
        <div className="card legend-grid">
          <div>
            <h4>Owner match</h4>
            <dl>
              <dt><Match level="high" /></dt>
              <dd>Clearly the owner or president.</dd>
              <dt><Match level="medium" /></dt>
              <dd>Senior role; probably makes the decisions.</dd>
              <dt><Match level="low" /></dt>
              <dd>Named, but role unclear or junior.</dd>
            </dl>
          </div>
          <div>
            <h4>Email status</h4>
            <dl>
              <dt><EmailBadge status="valid" /></dt>
              <dd>Inbox confirmed to exist.</dd>
              <dt><EmailBadge status="unverifiable" /></dt>
              <dd>Server accepts everything; often still right.</dd>
              <dt><EmailBadge status="unknown" /></dt>
              <dd>Not checked yet.</dd>
            </dl>
          </div>
          <div>
            <h4>Email draft</h4>
            <dl>
              <dt><Badge tone="info">Ready to review</Badge></dt>
              <dd>Passed every check. Read it and approve.</dd>
              <dt><Badge tone="warn">Check first</Badge></dt>
              <dd>Something needs a look; the reason is on the draft.</dd>
              <dt><Badge tone="ok">Approved</Badge></dt>
              <dd>Included in the CSV export.</dd>
            </dl>
          </div>
        </div>
      </details>
    </div>
  );
}
