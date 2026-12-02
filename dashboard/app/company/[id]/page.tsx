import Link from "next/link";
import { notFound } from "next/navigation";
import { DRAFT_LABEL, DRAFT_PILL, fullBody, sql, STATUS_LABEL } from "@/lib/db";
import { setDraftStatus, suppressContact } from "../../actions";

export const dynamic = "force-dynamic";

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
  opener: string;
  body: string;
  signature: string | null;
  evidence_ids: number[];
  status: string;
  review_notes: string | null;
  model: string;
  prompt_version: string;
  attempts: number;
  created_at: string;
};

const NEXT_ACTIONS: Record<string, { status: string; label: string }[]> = {
  draft: [
    { status: "approved", label: "Approve" },
    { status: "rejected", label: "Reject" },
  ],
  needs_review: [
    { status: "approved", label: "Approve anyway" },
    { status: "rejected", label: "Reject" },
  ],
  approved: [
    { status: "sent", label: "Mark sent" },
    { status: "rejected", label: "Reject" },
  ],
  rejected: [{ status: "approved", label: "Approve" }],
  sent: [],
};

function factLabel(field: string): string {
  return (field.split(":")[1] ?? field).replace(/_/g, " ");
}

export default async function CompanyPage({ params }: { params: Promise<{ id: string }> }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id)) notFound();
  const [company] = (await sql`SELECT * FROM companies WHERE id = ${id}`) as Record<string, unknown>[];
  if (!company) notFound();
  const [people, contacts, sources, drafts] = (await Promise.all([
    sql`SELECT id, full_name, role, decision_maker_score, is_primary, is_decision_maker, evidence
          FROM people WHERE company_id = ${id} ORDER BY decision_maker_score DESC, id`,
    sql`SELECT id, person_id, type, value, origin, verification_status, is_best, is_role_inbox, suppressed
          FROM contacts WHERE company_id = ${id}
         ORDER BY is_best DESC, type, verification_status = 'valid' DESC, id`,
    sql`SELECT s.id, s.entity_type, s.entity_id, s.field, s.source_url, s.snippet FROM sources s
         WHERE (s.entity_type = 'company' AND s.entity_id = ${id})
            OR (s.entity_type = 'person' AND s.entity_id IN (SELECT id FROM people WHERE company_id = ${id}))
            OR (s.entity_type = 'contact' AND s.entity_id IN (SELECT id FROM contacts WHERE company_id = ${id}))`,
    sql`SELECT id, subject, opener, body, signature, evidence_ids, status, review_notes, model,
               prompt_version, attempts, created_at
          FROM drafts WHERE company_id = ${id} ORDER BY id DESC LIMIT 1`,
  ])) as [Person[], Contact[], Source[], Draft[]];

  const draft = drafts[0];
  const facts = sources.filter((s) => s.entity_type === "company" && s.field.startsWith("fact:"));
  const sourceById = new Map(sources.map((s) => [Number(s.id), s]));
  const nameOf = new Map(people.map((p) => [p.id, p.full_name]));
  const sourcesFor = (type: string, eid: number) =>
    sources.filter((s) => s.entity_type === type && s.entity_id === eid);
  // Hide pattern guesses that failed verification: noise for Joe.
  const shown = contacts.filter((c) => !(c.origin === "pattern" && c.verification_status === "invalid"));

  return (
    <>
      <p className="small">
        <Link href="/">← Leads</Link>
      </p>
      <h1>{String(company.name ?? company.domain)}</h1>
      <p className="sub">
        <a href={String(company.website ?? `https://${company.domain}`)} target="_blank" rel="noreferrer">
          {String(company.domain)}
        </a>
        {company.trade ? ` · ${company.trade}` : ""}
        {company.county ? ` · ${company.county}` : ""} · mail: {String(company.email_provider ?? "unknown")}
        {company.catch_all ? " (catch-all)" : ""} · status: {String(company.status)}
      </p>

      <h2 id="draft">Email draft</h2>
      {draft ? (
        <div className="card">
          <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 10 }}>
            <span className={`pill ${DRAFT_PILL[draft.status]}`}>{DRAFT_LABEL[draft.status] ?? draft.status}</span>
            <span className="small">
              {draft.model} · {draft.prompt_version} · {draft.attempts} attempt{draft.attempts === 1 ? "" : "s"}
            </span>
            <span className="spacer" />
            {(NEXT_ACTIONS[draft.status] ?? []).map((a) => (
              <form key={a.status} action={setDraftStatus}>
                <input type="hidden" name="draftId" value={draft.id} />
                <input type="hidden" name="status" value={a.status} />
                <button className={a.status === "rejected" ? "btn secondary" : "btn"} type="submit">
                  {a.label}
                </button>
              </form>
            ))}
          </div>
          {draft.review_notes && (
            <div className="review">
              <strong>Why it needs review</strong>
              <ul>
                {draft.review_notes.split(/\r?\n/).map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="small">Subject</div>
          <div style={{ fontWeight: 600, marginBottom: 10 }}>{draft.subject}</div>
          <pre className="email">{fullBody(draft.body, draft.signature)}</pre>
          <div className="small" style={{ marginTop: 10 }}>
            Evidence used
          </div>
          <ul className="evidence-list">
            {draft.evidence_ids.map((eid) => {
              const s = sourceById.get(Number(eid));
              return (
                <li key={eid}>
                  {s ? (
                    <>
                      <span className="evidence">&ldquo;{s.snippet}&rdquo;</span>{" "}
                      {s.source_url && (
                        <a className="small" href={s.source_url} target="_blank" rel="noreferrer">
                          source
                        </a>
                      )}
                    </>
                  ) : (
                    <span className="small">evidence #{eid} is no longer stored</span>
                  )}
                </li>
              );
            })}
          </ul>
          <p className="small">
            Foreman never sends email. Approve here, then send from the outreach tool. The CSV export includes drafts
            that are approved or ready for review.
          </p>
        </div>
      ) : (
        <p className="empty">
          No draft. Drafts are written for primary contacts at medium or high confidence who have a usable email.
        </p>
      )}

      <h2>What Foreman knows about the company</h2>
      {facts.length ? (
        <table>
          <tbody>
            {facts.map((f) => (
              <tr key={f.id}>
                <td className="small" style={{ width: 150 }}>
                  {factLabel(f.field)}
                </td>
                <td>
                  <span className="evidence">&ldquo;{f.snippet}&rdquo;</span>{" "}
                  {f.source_url && (
                    <a className="small" href={f.source_url} target="_blank" rel="noreferrer">
                      source
                    </a>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="empty">No company facts stored yet.</p>
      )}

      <h2>People</h2>
      <table>
        <thead>
          <tr>
            <th>Name</th>
            <th>Role</th>
            <th>Score</th>
            <th>Evidence and sources</th>
          </tr>
        </thead>
        <tbody>
          {people.length === 0 && (
            <tr>
              <td colSpan={4} className="empty">
                Nobody is named on this company&apos;s pages.
              </td>
            </tr>
          )}
          {people.map((p) => (
            <tr key={p.id}>
              <td>
                <strong>{p.full_name}</strong>
                {p.is_primary && (
                  <span className="pill valid" style={{ marginLeft: 6 }}>
                    primary
                  </span>
                )}
                {p.is_decision_maker === false && <div className="small">not a current decision maker</div>}
              </td>
              <td>{p.role ?? "–"}</td>
              <td className="num">{p.decision_maker_score.toFixed(2)}</td>
              <td>
                {p.evidence && <div className="evidence">&ldquo;{p.evidence}&rdquo;</div>}
                {sourcesFor("person", p.id).map((s, i) =>
                  s.source_url ? (
                    <div key={i} className="small">
                      <a href={s.source_url} target="_blank" rel="noreferrer">
                        {s.source_url}
                      </a>
                    </div>
                  ) : null,
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Contacts</h2>
      <table>
        <thead>
          <tr>
            <th>Contact</th>
            <th>Belongs to</th>
            <th>Status</th>
            <th>Where it came from</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {shown.map((c) => (
            <tr key={c.id}>
              <td className="mono">
                {c.value}
                {c.is_best && !c.suppressed && (
                  <span className="pill valid" style={{ marginLeft: 6 }}>
                    best
                  </span>
                )}
              </td>
              <td>{c.person_id ? nameOf.get(c.person_id) : c.is_role_inbox ? "Shared inbox" : "Company"}</td>
              <td>
                {c.suppressed ? (
                  <span className="pill suppressed">Suppressed</span>
                ) : c.type === "email" ? (
                  <span className={`pill ${c.verification_status}`}>
                    {STATUS_LABEL[c.verification_status] ?? c.verification_status}
                  </span>
                ) : (
                  "–"
                )}
              </td>
              <td className="small">
                {c.origin}
                {sourcesFor("contact", c.id).map((s, i) => (
                  <div key={i}>
                    {s.source_url ? (
                      <a href={s.source_url} target="_blank" rel="noreferrer">
                        {s.source_url}
                      </a>
                    ) : (
                      s.snippet
                    )}
                  </div>
                ))}
              </td>
              <td>
                {!c.suppressed && (
                  <form action={suppressContact}>
                    <input type="hidden" name="contactId" value={c.id} />
                    <button className="btn link" type="submit">
                      suppress
                    </button>
                  </form>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
