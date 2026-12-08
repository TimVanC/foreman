import { headers } from "next/headers";
import { disconnectZoho } from "@/app/mail-actions";
import { IconCheck } from "@/components/icons";
import { ZohoConnectForm } from "@/components/zoho-connect-form";
import { DATA_CENTERS, SCOPES, senderFor } from "@/lib/zoho";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const user = (await headers()).get("x-foreman-user") ?? "";
  const sender = user ? await senderFor(user) : null;
  const centers = Object.entries(DATA_CENTERS).map(([value, c]) => ({ value, label: c.label }));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p>Signed in as {user}. These settings are yours; other people connect their own mailbox.</p>
        </div>
      </div>

      <section className="card" style={{ maxWidth: 760 }}>
        <div className="card-head">
          <div>
            <h2>Send email from Foreman</h2>
            <p>
              Connect your Zoho Mail mailbox to send drafts with one click. Emails go out from your own address, and
              replies come back to your inbox as usual.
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
    </div>
  );
}
