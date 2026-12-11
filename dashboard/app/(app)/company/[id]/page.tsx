import Link from "next/link";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { markContacted, suppressContact } from "@/app/actions";
import { Badge, EmailBadge, Match } from "@/components/badges";
import { CopyButton } from "@/components/copy-button";
import { DraftEditor } from "@/components/draft-editor";
import { IconArrowLeft, IconExternal, IconGlobe, IconMapPin, IconMail, IconPhone, IconWrench } from "@/components/icons";
import { DRAFT_LABEL, DRAFT_TONE, fullBody, matchLevel, ORIGIN_LABEL, sql } from "@/lib/db";
import { draftAuto } from "@/lib/auto-send";
import { senderFor, signatureFor } from "@/lib/zoho";

export const dynamic = "force-dynamic";

type Company = {
  id: number;
  name: string | null;
  domain: string;
  website: string | null;
  trade: string | null;
  county: string | null;
  state: string | null;
  status: string;
  error: string | null;
  email_provider: string | null;
  catch_all: boolean | null;
  contacted_at: string | null;
  contacted_by: string | null;
};
type Person = {
  id: number;
  full_name: string;
  role: string | null;
  decision_maker_score: number;
  is_primary: boolean;
  is_decision_maker: boolean | null;
  evidence: string | null;
};
type Contact = {
  id: number;
  person_id: number | null;
  type: string;
  value: string;
  origin: string;
  verification_status: string;
  is_best: boolean;
  is_role_inbox: boolean;
  suppressed: boolean;
};
type Source = {
  id: number;
  entity_type: string;
  entity_id: number;
  field: string;
  source_url: string | null;
  snippet: string | null;
};
type Draft = {
  id: number;
  subject: string;
  body: string;
  signature: string | null;
  evidence_ids: number[];
  status: string;
  review_notes: string | null;
  attempts: number;
  created_at: string;
  to_email: string | null;
  edited_by: string | null;
  edited_at: string | null;
  sent_at: string | null;
  sent_by: string | null;
  sent_from: string | null;
  sent_to: string | null;
  send_error: string | null;
};

const STATUS_TEXT: Record<string, string> = {
  pending: "Waiting to be researched",
  crawling: "Reading the website",
  extracting: "Reading the website",
  enriching: "Finding contact details",
  failed: "Couldn't be researched",
};

function factLabel(field: string): string {
  return (field.split(":")[1] ?? field).replace(/_/g, " ");
}

function host(url: string) {
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./, "") + (u.pathname === "/" ? "" : u.pathname);
  } catch {
    return url;
  }
}

function SourceLink({ url }: { url: string | null }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noreferrer" title={url}>
      {host(url)} <IconExternal size={11} />
    </a>
  );
}

export default async function CompanyPage({ params }: { params: Promise<{ id: string }> }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id)) notFound();
  const [company] = (await sql`SELECT * FROM companies WHERE id = ${id}`) as Company[];
  if (!company) notFound();
  const [people, contacts, sources, drafts] = (await Promise.all([
    sql`SELECT id, full_name, role, decision_maker_score, is_primary, is_decision_maker, evidence
          FROM people WHERE company_id = ${id} ORDER BY is_primary DESC, decision_maker_score DESC, id`,
    sql`SELECT id, person_id, type, value, origin, verification_status, is_best, is_role_inbox, suppressed
          FROM contacts WHERE company_id = ${id}
         ORDER BY is_best DESC, type, verification_status = 'valid' DESC, id`,
    sql`SELECT s.id, s.entity_type, s.entity_id, s.field, s.source_url, s.snippet FROM sources s
         WHERE (s.entity_type = 'company' AND s.entity_id = ${id})
            OR (s.entity_type = 'person' AND s.entity_id IN (SELECT id FROM people WHERE company_id = ${id}))
            OR (s.entity_type = 'contact' AND s.entity_id IN (SELECT id FROM contacts WHERE company_id = ${id}))`,
    sql`SELECT id, subject, body, signature, evidence_ids, status, review_notes, attempts, created_at,
               to_email, edited_by, edited_at, sent_at, sent_by, sent_from, sent_to, send_error
          FROM drafts WHERE company_id = ${id} ORDER BY id DESC LIMIT 1`,
  ])) as [Person[], Contact[], Source[], Draft[]];

  const draft = drafts[0];
  const user = (await headers()).get("x-foreman-user") ?? "";
  const sender = user ? await senderFor(user) : null;
  const auto = draft ? await draftAuto(draft.id) : { sent_auto: false, queued: false };
  const primary = people.find((p) => p.is_primary);
  const facts = sources.filter((s) => s.entity_type === "company" && s.field.startsWith("fact:"));
  const sourceById = new Map(sources.map((s) => [Number(s.id), s]));
  const nameOf = new Map(people.map((p) => [p.id, p.full_name]));
  const sourcesFor = (type: string, eid: number) => sources.filter((s) => s.entity_type === type && s.entity_id === eid);
  const shown = contacts.filter((c) => !(c.origin === "pattern" && c.verification_status === "invalid"));
  const bestEmail = contacts.find((c) => c.type === "email" && c.is_best && !c.suppressed);
  const bestPhone = contacts.find((c) => c.type === "phone" && c.is_best && !c.suppressed);
  const name = company.name ?? company.domain;
  const website = company.website ?? `https://${company.domain}`;

  return (
    <div className="page">
      <Link href="/" className="crumb">
        <IconArrowLeft size={14} /> All leads
      </Link>
      {company.contacted_at && (
        <div className="banner ok" style={{ marginBottom: 16 }}>
          <span className="grow">
            <strong>Already contacted.</strong> Marked{" "}
            {new Date(company.contacted_at).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "America/New_York" })}
            {company.contacted_by ? ` by ${company.contacted_by}` : ""}. Foreman won&apos;t email this lead automatically,
            and it shows under Sent instead of Leads.
          </span>
          <form action={markContacted}>
            <input type="hidden" name="companyId" value={company.id} />
            <input type="hidden" name="undo" value="1" />
            <button className="btn secondary sm" type="submit">Undo</button>
          </form>
        </div>
      )}
      <div className="company-head">
        <div className="company-logo">{name.slice(0, 1).toUpperCase()}</div>
        <div style={{ minWidth: 0, flex: 1 }}>
          <h1>{name}</h1>
          <div className="meta">
            <a href={website} target="_blank" rel="noreferrer">
              <IconGlobe size={14} /> {company.domain}
            </a>
            {company.trade && (
              <span>
                <IconWrench size={14} /> {company.trade}
              </span>
            )}
            {(company.county || company.state) && (
              <span>
                <IconMapPin size={14} /> {company.county ?? company.state}
              </span>
            )}
          </div>
        </div>
        {!company.contacted_at && (
          <form action={markContacted} style={{ marginLeft: "auto", alignSelf: "center" }}>
            <input type="hidden" name="companyId" value={company.id} />
            <button className="btn secondary sm" type="submit" title="Already emailed or called this lead outside Foreman? Mark it so Foreman never emails it automatically.">
              Mark as already contacted
            </button>
          </form>
        )}
      </div>

      {company.status !== "done" && (
        <div className={`banner ${company.status === "failed" ? "bad" : "info"}`}>
          {STATUS_TEXT[company.status] ?? company.status}
          {company.error ? ` — ${company.error}` : ""}
        </div>
      )}

      <div className="split">
        <div className="stack">
          <section className="card" id="draft">
            <div className="card-head">
              <div>
                <h2>Email draft</h2>
                <p>
                  Written from what Foreman found. Edit anything, then send it from your Zoho Mail mailbox, or copy it into
                  a new email.
                </p>
              </div>
              {draft && (
                <div className="right">
                  <Badge tone={DRAFT_TONE[draft.status] ?? "gray"}>{DRAFT_LABEL[draft.status] ?? draft.status}</Badge>
                </div>
              )}
            </div>
            <div className="card-body">
              {draft ? (
                <>
                  {draft.review_notes && draft.status === "needs_review" && (
                    <div className="review-box">
                      <strong>Check this before approving</strong>
                      <ul>
                        {draft.review_notes.split(/\r?\n/).map((n, i) => (
                          <li key={i}>{n}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {auto.queued && draft.status === "draft" && (
                    <div className="banner info compact" style={{ margin: "0 0 14px" }}>
                      <IconMail size={15} />
                      <span className="grow">
                        Automatic sending is on: Foreman will send this by itself during business hours. Reject it to
                        stop that, or send it now yourself.
                      </span>
                    </div>
                  )}
                  {draft.status === "sent" ? (
                    <>
                      <div className="sent-box">
                        <IconMail size={16} />
                        <span>
                          {draft.sent_at ? (
                            <>
                              Sent {auto.sent_auto ? "automatically " : ""}to <strong>{draft.sent_to}</strong> from{" "}
                              {draft.sent_from}
                              {auto.sent_auto ? "" : ` by ${draft.sent_by}`} on{" "}
                              {new Date(draft.sent_at).toLocaleString("en-US", {
                                month: "short",
                                day: "numeric",
                                hour: "numeric",
                                minute: "2-digit",
                                timeZone: "America/New_York",
                              })}
                              . Replies go to that mailbox.
                            </>
                          ) : (
                            <>Marked as sent by hand.</>
                          )}
                        </span>
                      </div>
                      <div className="email-preview">
                        <dl className="hdr">
                          <dt>To</dt>
                          <dd>{draft.sent_to ?? draft.to_email ?? bestEmail?.value ?? "–"}</dd>
                          <dd />
                          <dt>Subject</dt>
                          <dd style={{ fontWeight: 600 }}>{draft.subject}</dd>
                          <dd className="copy-cell">
                            <CopyButton text={draft.subject} label="subject" />
                          </dd>
                        </dl>
                        <pre>{fullBody(draft.body, draft.signature)}</pre>
                      </div>
                    </>
                  ) : (
                    <DraftEditor
                      key={draft.id}
                      draftId={draft.id}
                      status={draft.status}
                      recipientName={primary?.full_name ?? null}
                      to={draft.to_email ?? bestEmail?.value ?? ""}
                      subject={draft.subject}
                      body={fullBody(draft.body, signatureFor(draft.signature, sender))}
                      sendFrom={sender?.from_address ?? null}
                      defaultSignature={Boolean(sender && draft.signature !== null && !sender.signature?.trim())}
                      sendError={draft.send_error}
                    />
                  )}
                  {draft.edited_at && draft.status !== "sent" && (
                    <p className="muted" style={{ fontSize: 12.5, margin: "10px 0 0" }}>
                      Edited by {draft.edited_by}. Foreman won&apos;t rewrite this draft.
                    </p>
                  )}
                  {draft.evidence_ids.length > 0 && (
                    <>
                      <div className="field-label" style={{ margin: "20px 0 10px" }}>
                        Facts this email is based on
                      </div>
                      <ul className="evidence-list">
                        {draft.evidence_ids.map((eid) => {
                          const s = sourceById.get(Number(eid));
                          return (
                            <li key={eid}>
                              {s ? (
                                <blockquote className="quote">
                                  “{s.snippet}” <SourceLink url={s.source_url} />
                                </blockquote>
                              ) : (
                                <span className="muted">This fact is no longer stored.</span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    </>
                  )}
                </>
              ) : (
                <p className="muted" style={{ margin: 0 }}>
                  No draft yet. Foreman writes one when it&apos;s confident who runs the company and has a usable email
                  for them.
                </p>
              )}
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <div>
                <h2>People</h2>
                <p>Everyone named on the website or in public records, best match first.</p>
              </div>
            </div>
            {people.length === 0 ? (
              <div className="card-body muted">Nobody is named on this company&apos;s website.</div>
            ) : (
              <div className="table-wrap">
                <table className="data stack">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Owner match</th>
                      <th>Where it says so</th>
                    </tr>
                  </thead>
                  <tbody>
                    {people.map((p) => (
                      <tr key={p.id}>
                        <td className="top">
                          <div style={{ fontWeight: 600 }}>
                            {p.full_name}{" "}
                            {p.is_primary && (
                              <Badge tone="info">Main contact</Badge>
                            )}
                          </div>
                          <div className="cell-sub">
                            {p.role ?? "Role not stated"}
                            {p.is_decision_maker === false ? " · not a current decision maker" : ""}
                          </div>
                        </td>
                        <td className="top" data-label="Owner match">
                          <Match level={p.is_decision_maker === false ? "low" : matchLevel(p.decision_maker_score, true)} />
                        </td>
                        <td className="top" data-label="Where it says so">
                          {p.evidence && <blockquote className="quote">“{p.evidence}”</blockquote>}
                          <div className="cell-sub" style={{ display: "flex", flexDirection: "column", gap: 2, marginTop: 4 }}>
                            {sourcesFor("person", p.id).map((s, i) => (
                              <SourceLink key={i} url={s.source_url} />
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-head">
              <div>
                <h2>All contact details</h2>
                <p>Every email and phone number found. Suppress one to never show or export it again.</p>
              </div>
            </div>
            <div className="table-wrap">
              <table className="data stack">
                <thead>
                  <tr>
                    <th>Contact</th>
                    <th>Belongs to</th>
                    <th>Status</th>
                    <th>Found</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {shown.length === 0 && (
                    <tr>
                      <td colSpan={5} className="muted">
                        No contact details found.
                      </td>
                    </tr>
                  )}
                  {shown.map((c) => (
                    <tr key={c.id} style={c.suppressed ? { opacity: 0.55 } : undefined}>
                      <td>
                        <span className={c.type === "email" ? "mono" : ""}>{c.value}</span>{" "}
                        {c.is_best && !c.suppressed && <Badge tone="info">Best</Badge>}
                      </td>
                      <td data-label="Belongs to">
                        {c.person_id ? nameOf.get(c.person_id) : c.is_role_inbox ? "Shared inbox" : "Company"}
                      </td>
                      <td data-label="Status">
                        {c.suppressed ? (
                          <Badge tone="bad">Suppressed</Badge>
                        ) : c.type === "email" ? (
                          <EmailBadge status={c.verification_status} />
                        ) : (
                          <span className="faint">–</span>
                        )}
                      </td>
                      <td className="cell-sub" data-label="Found">
                        {ORIGIN_LABEL[c.origin] ?? c.origin}
                        {sourcesFor("contact", c.id)
                          .filter((s) => s.source_url)
                          .slice(0, 1)
                          .map((s, i) => (
                            <div key={i}>
                              <SourceLink url={s.source_url} />
                            </div>
                          ))}
                      </td>
                      <td className="contact-actions">
                        {!c.suppressed && (
                          <form action={suppressContact}>
                            <input type="hidden" name="contactId" value={c.id} />
                            <button className="linkbtn" type="submit" title="Opt-out: never show or export again">
                              Suppress
                            </button>
                          </form>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <aside className="stack company-aside">
          <section className="card card-pad contact-card">
            <div className="field-label" style={{ marginBottom: 14 }}>
              Who to contact
            </div>
            {primary ? (
              <div className="person-card">
                <span className="avatar">
                  {primary.full_name
                    .split(/\s+/)
                    .map((w) => w[0])
                    .slice(0, 2)
                    .join("")}
                </span>
                <div>
                  <div className="name">{primary.full_name}</div>
                  <div className="muted">{primary.role ?? "Role not stated"}</div>
                </div>
              </div>
            ) : (
              <p className="muted" style={{ marginTop: 0 }}>
                The website doesn&apos;t say who runs the company. Use the company email or phone below.
              </p>
            )}
            <dl className="kv">
              <dt>Owner match</dt>
              <dd>
                <Match level={matchLevel(primary?.decision_maker_score ?? null, !!primary)} />
              </dd>
              <dt>
                <IconMail size={13} /> Email
              </dt>
              <dd>
                {bestEmail ? (
                  <>
                    <a className="mono" href={`mailto:${bestEmail.value}`}>
                      {bestEmail.value}
                    </a>
                    <div style={{ marginTop: 4 }}>
                      <EmailBadge status={bestEmail.verification_status} />
                    </div>
                  </>
                ) : (
                  <span className="faint">None found</span>
                )}
              </dd>
              <dt>
                <IconPhone size={13} /> Phone
              </dt>
              <dd>{bestPhone ? <a href={`tel:${bestPhone.value}`}>{bestPhone.value}</a> : <span className="faint">None found</span>}</dd>
              <dt>
                <IconGlobe size={13} /> Website
              </dt>
              <dd>
                <a href={website} target="_blank" rel="noreferrer">
                  {company.domain}
                </a>
              </dd>
            </dl>
            {primary?.evidence && (
              <>
                <div className="field-label" style={{ margin: "18px 0 8px" }}>
                  Why Foreman thinks so
                </div>
                <blockquote className="quote">“{primary.evidence}”</blockquote>
              </>
            )}
          </section>

          <section className="card card-pad facts-card">
            <div className="field-label" style={{ marginBottom: 12 }}>
              About the company
            </div>
            {facts.length ? (
              <ul className="evidence-list">
                {facts.slice(0, 12).map((f) => (
                  <li key={f.id}>
                    <span className="fact-kind">{factLabel(f.field)}</span>
                    <blockquote className="quote" style={{ marginTop: 4 }}>
                      “{f.snippet}” <SourceLink url={f.source_url} />
                    </blockquote>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted" style={{ margin: 0 }}>
                Nothing stored yet.
              </p>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
