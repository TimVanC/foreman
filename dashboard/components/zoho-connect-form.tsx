"use client";

import { useActionState } from "react";
import { connectZoho, type FormState } from "@/app/mail-actions";

export function ZohoConnectForm({ centers }: { centers: { value: string; label: string }[] }) {
  const [state, action, pending] = useActionState<FormState, FormData>(connectZoho, {});
  return (
    <form action={action} className="form-grid">
      <label>
        Zoho data center
        <select name="dc" className="select" defaultValue="com">
          {centers.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Client ID
        <input name="clientId" className="input" autoComplete="off" spellCheck={false} required />
      </label>
      <label>
        Client Secret
        <input name="clientSecret" type="password" className="input" autoComplete="off" required />
      </label>
      <label>
        Code
        <input name="code" className="input" autoComplete="off" spellCheck={false} required
          placeholder="1000.xxxxxxxx… (valid for a few minutes)" />
      </label>
      {state.error && <div className="banner bad compact" style={{ marginTop: 0 }}>{state.error}</div>}
      <div>
        <button className="btn" type="submit" disabled={pending}>
          {pending ? "Connecting…" : "Connect Zoho Mail"}
        </button>
      </div>
    </form>
  );
}
