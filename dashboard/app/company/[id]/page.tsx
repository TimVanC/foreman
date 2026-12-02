import Link from "next/link";
import { notFound } from "next/navigation";
import { sql, STATUS_LABEL } from "@/lib/db";
import { suppressContact } from "../../actions";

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
type Source = { entity_type: string; entity_id: number; field: string; source_url: string | null; snippet: string | null };

export default async function CompanyPage({ params }: { params: Promise<{ id: string }> }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id)) notFound();
  const [company] = (await sql`SELECT * FROM companies WHERE id = ${id}`) as Record<string, unknown>[];
  if (!company) notFound();
  const [people, contacts, sources] = (await Promise.all([
    sql`SELECT id, full_name, role, decision_maker_score, is_primary, is_decision_maker, evidence
          FROM people WHERE company_id = ${id} ORDER BY decision_maker_score DESC, id`,
    sql`SELECT id, person_id, type, value, origin, verification_status, is_best, is_role_inbox, suppressed
          FROM contacts WHERE company_id = ${id}
         ORDER BY is_best DESC, type, verification_status = 'valid' DESC, id`,
    sql`SELECT s.entity_type, s.entity_id, s.field, s.source_url, s.snippet FROM sources s
         WHERE (s.entity_type = 'person' AND s.entity_id IN (SELECT id FROM people WHERE company_id = ${id}))
            OR (s.entity_type = 'contact' AND s.entity_id IN (SELECT id FROM contacts WHERE company_id = ${id}))`,
  ])) as [Person[], Contact[], Source[]];

  const nameOf = new Map(people.map((p) => [p.id, p.full_name]));
  const sourcesFor = (type: string, eid: number) => sources.filter((s) => s.entity_type === type && s.entity_id === eid);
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
                {p.is_primary && <span className="pill valid" style={{ marginLeft: 6 }}>primary</span>}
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
                {c.is_best && !c.suppressed && <span className="pill valid" style={{ marginLeft: 6 }}>best</span>}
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
