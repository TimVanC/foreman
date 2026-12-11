"use client";

import { useActionState, useRef } from "react";
import {
  saveApiKey,
  saveBudgets,
  savePitch,
  saveSendingLimits,
  type SettingsState,
} from "@/app/settings-actions";
import { saveFromAddress, saveSignature, sendTestEmail } from "@/app/mail-actions";
import { hourLabel, TIMEZONES } from "@/lib/sending-hours";
import { IconCheck } from "./icons";

function Result({ state }: { state: SettingsState }) {
  if (state.error) return <div className="banner bad compact">{state.error}</div>;
  if (state.ok)
    return (
      <div className="banner ok compact">
        <IconCheck /> {state.ok}
      </div>
    );
  return null;
}

/** One API key: paste a new value to save or replace it; never shows the saved value. */
export function ApiKeyForm({ name, label, saved }: { name: string; label: string; saved: boolean }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveApiKey, {});
  const intent = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);
  return (
    <form
      ref={form}
      action={async (fd) => {
        await action(fd);
        form.current?.reset();
      }}
    >
      <input type="hidden" name="key" value={name} />
      <input type="hidden" name="intent" defaultValue="save" ref={intent} />
      <div className="key-form">
        <input
          name="value"
          type="password"
          className="input"
          placeholder={saved ? "Paste a new key to replace it" : "Paste the key"}
          autoComplete="off"
          spellCheck={false}
          aria-label={`${label} API key`}
        />
        <button
          className="btn"
          type="submit"
          disabled={pending}
          onClick={() => {
            if (intent.current) intent.current.value = "save";
          }}
        >
          {pending ? "Saving…" : saved ? "Replace" : "Save"}
        </button>
        {saved && (
          <button
            className="btn danger"
            type="submit"
            disabled={pending}
            onClick={(e) => {
              if (!window.confirm(`Remove the ${label} key saved here?`)) {
                e.preventDefault();
                return;
              }
              if (intent.current) intent.current.value = "clear";
            }}
          >
            Remove
          </button>
        )}
      </div>
      <Result state={state} />
    </form>
  );
}

export function BudgetsForm({ budgets }: { budgets: { key: string; label: string; help: string; value: number }[] }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveBudgets, {});
  return (
    <form action={action} className="form-grid" style={{ maxWidth: "none" }}>
      <div className="form-row">
        {budgets.map((b) => (
          <label key={b.key}>
            {b.label}, dollars a month
            <input name={b.key} className="input" type="number" min={0} max={1000} step={1} defaultValue={b.value} required />
            <span className="field-help">{b.help}</span>
          </label>
        ))}
      </div>
      <Result state={state} />
      <div>
        <button className="btn" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save caps"}
        </button>
      </div>
    </form>
  );
}

export type PitchValues = {
  sender_name: string;
  sender_title: string;
  company_name: string;
  offer: string;
  call_to_action: string;
  signature: string;
  min_confidence: number;
  body_words: { min: number; max: number };
  banned_phrases: string[];
};

export function PitchForm({ pitch }: { pitch: PitchValues }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(savePitch, {});
  return (
    <form action={action} className="form-grid" style={{ maxWidth: "none" }}>
      <div className="form-row">
        <label>
          Sender name
          <input name="sender_name" className="input" defaultValue={pitch.sender_name} required />
        </label>
        <label>
          Sender title
          <input name="sender_title" className="input" defaultValue={pitch.sender_title} />
        </label>
        <label>
          Company
          <input name="company_name" className="input" defaultValue={pitch.company_name} required />
        </label>
      </div>
      <label>
        What we offer
        <span className="field-help">
          One or two plain sentences. Drafts paraphrase this, and it&apos;s the only claim about VanHaus an email may make.
        </span>
        <textarea name="offer" className="textarea" style={{ fontFamily: "inherit", fontSize: 14 }} defaultValue={pitch.offer} rows={4} required />
      </label>
      <label>
        The ask
        <span className="field-help">The single thing every email asks for, e.g. a free 20-minute discovery call.</span>
        <input name="call_to_action" className="input" defaultValue={pitch.call_to_action} required />
      </label>
      <label>
        Default signature
        <span className="field-help">
          Added under every email exactly as written, plain text, unless the sending mailbox has its own signature
          (Settings → Email). US law (CAN-SPAM) requires a postal address and a way to
          opt out, such as &quot;Reply &apos;no thanks&apos; and I won&apos;t email again.&quot;
        </span>
        <textarea name="signature" className="textarea" defaultValue={pitch.signature} rows={5} required />
      </label>
      <div className="form-row">
        <label>
          Who gets a draft
          <select name="min_confidence" className="select" defaultValue={pitch.min_confidence >= 0.85 ? "0.85" : "0.6"}>
            <option value="0.6">Likely or strong owner match</option>
            <option value="0.85">Strong owner match only</option>
          </select>
        </label>
        <label>
          Shortest email, words
          <input name="min_words" className="input" type="number" min={30} max={300} defaultValue={pitch.body_words.min} required />
        </label>
        <label>
          Longest email, words
          <input name="max_words" className="input" type="number" min={30} max={300} defaultValue={pitch.body_words.max} required />
        </label>
      </div>
      <label>
        Banned phrases
        <span className="field-help">One per line. A draft that uses any of them is rewritten.</span>
        <textarea name="banned_phrases" className="textarea" defaultValue={pitch.banned_phrases.join("\n")} rows={8} />
      </label>
      <Result state={state} />
      <div>
        <button className="btn" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save the pitch"}
        </button>
      </div>
    </form>
  );
}

export type Limits = {
  daily_cap: number;
  gap_seconds: number;
  timezone: string;
  start_hour: number;
  end_hour: number;
  weekdays_only: boolean;
};

const HOURS = Array.from({ length: 25 }, (_, h) => h);

export function SendingLimitsForm({ limits }: { limits: Limits }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveSendingLimits, {});
  return (
    <form action={action} className="form-grid" style={{ maxWidth: "none" }}>
      <div className="form-row">
        <label>
          Emails a day, at most
          <input name="daily_cap" className="input" type="number" min={0} max={500} defaultValue={limits.daily_cap} required />
          <span className="field-help">Counts emails sent by hand from the same mailbox.</span>
        </label>
        <label>
          Minutes between emails
          <input name="gap_minutes" className="input" type="number" min={1} max={60} defaultValue={Math.round(limits.gap_seconds / 60)} required />
        </label>
        <label>
          Time zone
          <select name="timezone" className="select" defaultValue={limits.timezone}>
            {TIMEZONES.map((z) => (
              <option key={z.value} value={z.value}>
                {z.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="form-row">
        <label>
          Send from
          <select name="start_hour" className="select" defaultValue={limits.start_hour}>
            {HOURS.slice(0, 24).map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Until
          <select name="end_hour" className="select" defaultValue={limits.end_hour}>
            {HOURS.slice(1).map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label className="check-row" style={{ alignSelf: "end", height: 40 }}>
          <input name="weekdays_only" type="checkbox" defaultChecked={limits.weekdays_only} /> Weekdays only
        </label>
      </div>
      <Result state={state} />
      <div>
        <button className="btn secondary" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save limits"}
        </button>
      </div>
    </form>
  );
}

/** The signed-in user's own signature, used for every email sent from their mailbox. */
export function SignatureForm({
  signature,
  fallback,
  logo,
}: {
  signature: string;
  fallback: string;
  logo: boolean;
}) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveSignature, {});
  return (
    <form action={action} className="form-grid" style={{ maxWidth: "none", marginTop: 20 }}>
      <label>
        Your signature
        <span className="field-help">
          Added under every email sent from your mailbox, by hand or automatically. Leave it empty to use the default
          signature from The pitch. Include a postal address and a way to opt out.
        </span>
        <textarea
          name="signature"
          className="textarea"
          defaultValue={signature}
          placeholder={fallback}
          rows={8}
          maxLength={600}
        />
      </label>
      <label style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
        <input type="checkbox" name="logo" defaultChecked={logo} key={String(logo)} style={{ marginTop: 3 }} />
        <span>
          Show the VanHaus logo above my signature
          <span className="field-help" style={{ display: "block" }}>
            Emails from your mailbox then go out formatted, with the logo image loaded from vanhaus.dev. Leave it off
            to send plain text, which is the safer choice for a new mailbox&apos;s first cold emails. A draft whose
            text you edited by hand always goes out as plain text.
          </span>
        </span>
      </label>
      <Result state={state} />
      <div>
        <button className="btn" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save signature"}
        </button>
      </div>
    </form>
  );
}

export function FromAddressForm({ current, addresses, name }: { current: string; addresses: string[]; name: string }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveFromAddress, {});
  return (
    <form action={action} className="form-grid" style={{ marginTop: 20 }}>
      <label>
        Your name
        <span className="field-help">Shown to the recipient next to the address, like a normal email from you.</span>
        <input name="name" className="input" defaultValue={name} maxLength={80} placeholder="First and last name" />
      </label>
      <label>
        Send from
        <span className="field-help">
          The mailbox&apos;s main address or one of its aliases in Zoho. Replies come back to the address you pick.
          Cold outreach should go out from the sending domain, not the main one.
        </span>
        <select name="from" className="select" defaultValue={current} key={current}>
          {addresses.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
      </label>
      <Result state={state} />
      <div>
        <button className="btn" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save name and address"}
        </button>
      </div>
    </form>
  );
}

export function TestEmailForm() {
  const [state, action, pending] = useActionState<SettingsState, FormData>(sendTestEmail, {});
  return (
    <form action={action} className="form-grid" style={{ marginTop: 20 }}>
      <label>
        Send a test email
        <span className="field-help">
          One email from this mailbox with its signature, to an address of your own. Use it to check the From
          address and that it lands in the inbox.
        </span>
        <input name="to" type="email" className="input" placeholder="you@example.com" autoComplete="off" required />
      </label>
      <Result state={state} />
      <div>
        <button className="btn secondary" type="submit" disabled={pending}>
          {pending ? "Sending…" : "Send test"}
        </button>
      </div>
    </form>
  );
}
