import { headers } from "next/headers";
import Link from "next/link";
import { disconnectZoho } from "@/app/mail-actions";
import { AutoSendForm, RecheckForm } from "@/components/auto-send-form";
import { IconCheck } from "@/components/icons";
import { FromAddressForm, SendingLimitsForm, SignatureForm, TestEmailForm } from "@/components/settings-forms";
import { ZohoConnectForm } from "@/components/zoho-connect-form";
import { autoSend, sendingHours } from "@/lib/auto-send";
import { pitch, readSettings } from "@/lib/settings";
import { DATA_CENTERS, SCOPES, sendAddresses, senderFor } from "@/lib/zoho";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const user = (await headers()).get("x-foreman-user") ?? "";
  const [sender, auto, settings] = await Promise.all([user ? senderFor(user) : null, autoSend(), readSettings()]);
  // Aliases are read from Zoho when the page loads; if Zoho can't be reached, the choice is hidden.
  const addresses = sender ? await sendAddresses(sender).catch(() => [] as string[]) : [];
  const current = sender?.from_address.toLowerCase() ?? "";
  const defaultSignature = pitch(settings)?.signature ?? "";
  const autoState = !auto?.enabled ? "off" : auto.paused_reason ? "paused" : "on";
  const centers = Object.entries(DATA_CENTERS).map(([value, c]) => ({ value, label: c.label }));

  return (
    <>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Your mailbox</h2>
            <p>
              Connect your Zoho Mail mailbox to send drafts with one click. Emails go out from that address, and replies
              come back to it as usual. Each person connects their own and sets their own signature; for outreach, connect the sending domain&apos;s
              mailbox (see <Link href="/settings/domains">Domains</Link>).
            </p>
          </div>
        </div>
        <div className="card-body">
          {sender ? (
            <>
              <div className="banner ok" style={{ marginBottom: 16 }}>
                <IconCheck />
                <span className="grow">
                  Connected. Emails you send from Foreman come from <strong>{sender.from_address}</strong>.
                </span>
              </div>
              <form action={disconnectZoho}>
                <button className="btn danger" type="submit">
                  Disconnect
                </button>
              </form>
              <p className="muted" style={{ fontSize: 13, marginTop: 14, marginBottom: 0 }}>
                To also cut off access on Zoho&apos;s side, delete the Self Client at api-console.zoho.com.
              </p>
              <FromAddressForm
                current={current}
                name={sender.display_name ?? ""}
                addresses={addresses.includes(current) ? addresses : [current, ...addresses]}
              />
              <SignatureForm signature={sender.signature ?? ""} fallback={defaultSignature} logo={Boolean(sender.logo_signature)} />
              <TestEmailForm />
            </>
          ) : (
            <>
              <ol className="settings-steps">
                <li>
                  Sign in to{" "}
                  <a href="https://api-console.zoho.com" target="_blank" rel="noreferrer">
                    api-console.zoho.com
                  </a>{" "}
                  with your VanHaus Zoho account.
                </li>
                <li>
                  Choose <strong>Add Client → Self Client → Create</strong> (once; next time open the existing Self
                  Client). Copy the <strong>Client ID</strong> and <strong>Client Secret</strong> into the form below.
                </li>
                <li>
                  Open the <strong>Generate Code</strong> tab. For scope, paste <code>{SCOPES}</code>, set the time to
                  10 minutes, type any description (e.g. Foreman), and click <strong>Create</strong>.
                </li>
                <li>Copy the code into the form below and click Connect before it expires.</li>
              </ol>
              <ZohoConnectForm centers={centers} />
              <p className="muted" style={{ fontSize: 13, marginTop: 16, marginBottom: 0 }}>
                Foreman stores the secret and access token encrypted. It only asks Zoho for permission to send email and
                to read which address is yours; it can&apos;t read your inbox.
              </p>
            </>
          )}
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Send automatically</h2>
            <p>
              Let Foreman send new drafts by itself, without anyone reviewing them first. This switch is shared by
              everyone who signs in here.
            </p>
          </div>
        </div>
        <div className="card-body">
          {!auto ? (
            <p className="muted" style={{ margin: 0 }}>
              Not available yet: the worker hasn&apos;t updated the database. It does that the next time it runs.
            </p>
          ) : (
            <>
              {autoState === "on" && (
                <div className="banner ok" style={{ marginBottom: 16 }}>
                  <IconCheck />
                  <span className="grow">
                    On, sending from <strong>{auto.from_address ?? "a mailbox that was disconnected"}</strong>
                    {auto.username && auto.username !== user ? ` (${auto.username}'s mailbox)` : ""}. Sent today:{" "}
                    <strong>
                      {auto.sent_today} of {auto.daily_cap}
                    </strong>
                    . Waiting to go out: <strong>{auto.waiting}</strong>.
                  </span>
                </div>
              )}
              {autoState === "paused" && (
                <div className="banner bad" style={{ marginBottom: 16 }}>
                  <span className="grow">
                    <strong>Paused after a problem.</strong> {auto.paused_reason} Nothing more is sent until you
                    resume.
                  </span>
                </div>
              )}
              {autoState === "on" && !auto.worker_seen && (
                <div className="banner warn" style={{ marginBottom: 16 }}>
                  <span className="grow">
                    The worker hasn&apos;t checked in during the last half hour, so nothing is going out yet. It
                    needs the <code>MAIL_SECRET</code> variable on Railway (the same value as this
                    dashboard&apos;s) to use the mailbox.
                  </span>
                </div>
              )}
              <ul className="settings-steps">
                <li>
                  Only drafts that passed every check, going to an email address that was verified as a real inbox.
                  Drafts marked &quot;Check first&quot; and addresses that can&apos;t be confirmed still wait for a
                  person.
                </li>
                <li>
                  At most <strong>{auto.daily_cap} emails a day</strong> from the mailbox, counting ones sent by
                  hand, {Math.round(auto.gap_seconds / 60)} minutes apart, {sendingHours(auto)}. Change these under Sending
                  limits below.
                </li>
                <li>
                  {auto.include_existing && autoState !== "off"
                    ? "Drafts written before you turned it on are included, oldest first."
                    : "Only drafts written after you turn it on, unless you choose to include the existing ones."}
                  {autoState !== "off" && !auto.include_existing && auto.older > 0
                    ? ` ${auto.older} existing ${auto.older === 1 ? "lead qualifies and waits" : "leads qualify and wait"} for you.`
                    : ""}
                </li>
                <li>Nobody is emailed twice, and suppressed addresses are never emailed.</li>
                <li>If Zoho refuses an email or can&apos;t be reached, sending pauses until someone looks.</li>
              </ul>
              {autoState === "off" && !sender && (
                <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
                  Connect your Zoho Mail mailbox above first; automatic emails go out from the mailbox of whoever
                  turns this on.
                </p>
              )}
              <AutoSendForm
                state={autoState}
                fromAddress={sender?.from_address ?? null}
                dailyCap={auto.daily_cap}
                existing={autoState === "off" ? auto.eligible : auto.older}
                includeExisting={auto.include_existing}
              />
              <h3 style={{ fontSize: 14, margin: "24px 0 6px" }}>Re-check existing leads</h3>
              <p className="muted" style={{ fontSize: 13, margin: 0 }}>
                Verifies again the email address of every lead that has an unsent draft, so leads found a while ago
                are confirmed before anything goes out. Right now <strong>{auto.eligible}</strong>{" "}
                {auto.eligible === 1 ? "lead passes" : "leads pass"} every check. The rest are under Leads: use the
                email filter to review &quot;Can&apos;t confirm&quot;, &quot;Not checked&quot; and &quot;Invalid&quot;.
                {auto.recheck_done_at && !auto.recheck_pending
                  ? ` Last re-check ${new Date(auto.recheck_done_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" })} ET: ${auto.recheck_summary ?? ""}`
                  : ""}
              </p>
              <RecheckForm pending={auto.recheck_pending} />
            </>
          )}
        </div>
      </section>

      {auto && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Sending limits</h2>
              <p>
                How fast automatic sending goes. Start a new mailbox around 30 a day and raise it gradually; about 30 to 50
                a day per mailbox is the safe range.
              </p>
            </div>
          </div>
          <div className="card-body">
            <SendingLimitsForm
              limits={{
                daily_cap: auto.daily_cap,
                gap_seconds: auto.gap_seconds,
                timezone: auto.timezone,
                start_hour: auto.start_hour,
                end_hour: auto.end_hour,
                weekdays_only: auto.weekdays_only,
              }}
            />
          </div>
        </section>
      )}
    </>
  );
}
