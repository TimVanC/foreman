import { Badge } from "@/components/badges";
import { sql } from "@/lib/db";
import { DOMAIN_RULES, DOMAINS } from "@/lib/domains";

export const dynamic = "force-dynamic";

type Mailbox = { username: string; from_address: string };

export default async function DomainsPage() {
  // Which connected mailboxes sit on which domain, and which one automatic sending uses.
  const [mailboxes, auto] = (await Promise.all([
    sql`SELECT username, from_address FROM mail_senders ORDER BY username`,
    sql`SELECT a.enabled, s.from_address FROM auto_send a LEFT JOIN mail_senders s ON s.username = a.username`.catch(
      () => [],
    ),
  ])) as [Mailbox[], { enabled: boolean; from_address: string | null }[]];
  const blocked = (await sql`SELECT domain, reason FROM blocked_domains ORDER BY domain`.catch(() => [])) as {
    domain: string;
    reason: string | null;
  }[];
  const autoFrom = auto[0]?.enabled ? auto[0].from_address : null;
  const onDomain = (d: string) => mailboxes.filter((m) => m.from_address.toLowerCase().endsWith(`@${d}`));
  const elsewhere = mailboxes.filter((m) => !DOMAINS.some((d) => m.from_address.toLowerCase().endsWith(`@${d.domain}`)));

  return (
    <>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>How the three domains work</h2>
            <p>
              Cold email goes out from its own domain, so a spam flag can never touch the address clients and suppliers use.
            </p>
          </div>
        </div>
        <div className="card-body">
          <div className="domain-flow" aria-label="How a lead moves between domains">
            <span className="step">Lead found</span>
            <span className="arrow">→</span>
            <span className="step">
              First email from <strong>getvanhaus.com</strong>
            </span>
            <span className="arrow">→</span>
            <span className="step">Replies stay on that address</span>
            <span className="arrow">→</span>
            <span className="step">
              Client on <strong>vanhaus.dev</strong>
            </span>
          </div>
        </div>
        {DOMAINS.map((d) => {
          const boxes = onDomain(d.domain);
          return (
            <div key={d.domain} className="domain-card">
              <h3>
                <span className="mono">{d.domain}</span> <Badge tone={d.tone}>{d.role}</Badge>
              </h3>
              <p>{d.summary}</p>
              <ul>
                {d.uses.map((u) => (
                  <li key={u}>{u}</li>
                ))}
              </ul>
              <p className="never">{d.never}</p>
              <p className="never" style={{ marginTop: 8 }}>
                {boxes.length === 0 ? (
                  <>No mailbox on this domain is connected to Foreman.</>
                ) : (
                  <>
                    Connected to Foreman:{" "}
                    {boxes.map((m, i) => (
                      <span key={m.username}>
                        {i > 0 && ", "}
                        <code className="hint-code">{m.from_address}</code> ({m.username}
                        {m.from_address === autoFrom ? ", sends automatically" : ""})
                      </span>
                    ))}
                    .
                  </>
                )}
              </p>
            </div>
          );
        })}
      </section>

      {elsewhere.length > 0 && (
        <div className="banner warn">
          <span className="grow">
            {elsewhere.map((m) => m.from_address).join(", ")} {elsewhere.length === 1 ? "is" : "are"} connected to Foreman
            but {elsewhere.length === 1 ? "isn't" : "aren't"} on the sending domain
            {elsewhere.some((m) => m.from_address === autoFrom) ? ", and automatic sending uses it" : ""}. Cold email from an
            everyday address puts that domain&apos;s reputation at risk.
          </span>
        </div>
      )}

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Rules that keep email out of spam</h2>
            <p>They apply to every domain that sends.</p>
          </div>
        </div>
        <div className="card-body">
          <ul className="settings-steps" style={{ margin: 0 }}>
            {DOMAIN_RULES.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Never email</h2>
            <p>
              Foreman never researches a company on these domains and never sends to an address on them, by hand,
              automatically or as a test. Subdomains are covered too.
            </p>
          </div>
        </div>
        <div className="card-body">
          {blocked.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>No domains are blocked.</p>
          ) : (
            <ul className="settings-steps" style={{ margin: 0 }}>
              {blocked.map((b) => (
                <li key={b.domain}>
                  <code className="hint-code">{b.domain}</code>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </>
  );
}
