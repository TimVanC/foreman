import { Badge } from "@/components/badges";
import { ApiKeyForm, BudgetsForm } from "@/components/settings-forms";
import { API_KEYS, BUDGETS, budget, readSettings, recentChanges, settingLabel } from "@/lib/settings";

export const dynamic = "force-dynamic";

function when(at: string) {
  return new Date(at).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "America/New_York",
  });
}

export default async function KeysPage() {
  const [settings, changes] = await Promise.all([readSettings(), recentChanges()]);
  if (!settings) {
    return (
      <section className="card">
        <div className="card-body muted">
          Not available yet: the worker hasn&apos;t updated the database. It does that the next time it runs.
        </div>
      </section>
    );
  }
  const worker = settings.worker;

  return (
    <>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>API keys</h2>
            <p>
              Stored encrypted and never shown again after saving: only the last four characters appear here. A key saved
              here replaces the one in Railway&apos;s variables; remove it to go back to Railway&apos;s.
            </p>
          </div>
        </div>
        {worker && !worker.mail_secret && (
          <div className="card-body" style={{ paddingBottom: 0 }}>
            <div className="banner warn" style={{ margin: 0 }}>
              <span className="grow">
                The worker has no <code>MAIL_SECRET</code> variable on Railway, so it can&apos;t read keys saved here and
                keeps using its own. Set it to the same value as this dashboard&apos;s.
              </span>
            </div>
          </div>
        )}
        {API_KEYS.map((k) => {
          const row = settings.rows.get(k.key);
          const unreadable = worker?.unreadable.includes(k.key);
          const inRailway = worker?.env.includes(k.env);
          return (
            <div key={k.key} className="key-row">
              <div>
                <h3>{k.label}</h3>
                <p>{k.use}</p>
                <p style={{ marginTop: 4 }}>Get one at {k.where}.</p>
                <div className="key-status">
                  {row ? (
                    <>
                      <Badge tone={unreadable ? "bad" : "ok"}>{unreadable ? "Can't be read" : "Saved here"}</Badge>
                      <code>{row.hint}</code>
                      <span className="muted">
                        by {row.updated_by}, {when(row.updated_at)}
                      </span>
                    </>
                  ) : inRailway ? (
                    <Badge tone="info">Using Railway&apos;s variable</Badge>
                  ) : worker ? (
                    <Badge tone="warn">Not set anywhere</Badge>
                  ) : (
                    <Badge tone="gray">Not saved here</Badge>
                  )}
                </div>
                {unreadable && (
                  <p style={{ marginTop: 6, color: "var(--bad)" }}>
                    The worker&apos;s MAIL_SECRET doesn&apos;t match this dashboard&apos;s, so it uses Railway&apos;s{" "}
                    {k.env} instead.
                  </p>
                )}
              </div>
              <ApiKeyForm name={k.key} label={k.label} saved={!!row} />
            </div>
          );
        })}
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Spend caps</h2>
            <p>Monthly limits on paid lookups. Spend this month is shown under Find leads. 0 means no cap.</p>
          </div>
        </div>
        <div className="card-body">
          <BudgetsForm budgets={BUDGETS.map((b) => ({ key: b.key, label: b.label, help: b.help, value: budget(settings, b.key) }))} />
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Recent changes</h2>
            <p>Who changed what. Values are never recorded.</p>
          </div>
        </div>
        {changes.length === 0 ? (
          <div className="card-body muted">No changes yet.</div>
        ) : (
          <ul className="log-list">
            {changes.map((c, i) => (
              <li key={i}>
                <span>
                  {settingLabel(c.key)} {c.action === "cleared" ? "removed" : "changed"} by <strong>{c.changed_by}</strong>
                </span>
                <span className="muted">{when(c.changed_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="muted" style={{ fontSize: 13, margin: 0 }}>
        The database address, the encryption key (<code className="hint-code">SESSION_SECRET</code> /{" "}
        <code className="hint-code">MAIL_SECRET</code>) and sign-in accounts stay in Vercel and Railway: they unlock
        everything else, so they can&apos;t be stored here.
      </p>
    </>
  );
}
