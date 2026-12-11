"use client";

import { useActionState, useRef } from "react";
import { type FormState, setAutoSend } from "@/app/mail-actions";

type Props = {
  /** on = sending, paused = stopped after a failure, off */
  state: "on" | "paused" | "off";
  /** The signed-in user's connected address; turning it on sends from here. */
  fromAddress: string | null;
  dailyCap: number;
  /** Drafts that qualify right now but were written before the switch (or while it was off). */
  existing: number;
  /** Those existing drafts are already included. */
  includeExisting: boolean;
};

export function AutoSendForm({ state, fromAddress, dailyCap, existing, includeExisting }: Props) {
  const [result, action, pending] = useActionState<FormState, FormData>(setAutoSend, {});
  const intent = useRef<HTMLInputElement>(null);

  function submitWith(value: string, confirmText?: string) {
    return (e: React.MouseEvent<HTMLButtonElement>) => {
      if (confirmText && !window.confirm(confirmText)) {
        e.preventDefault();
        return;
      }
      if (intent.current) intent.current.value = value;
    };
  }

  return (
    <form action={action}>
      <input type="hidden" name="intent" defaultValue="off" ref={intent} />
      {result.error && <div className="banner bad compact" style={{ margin: "0 0 12px" }}>{result.error}</div>}
      {state === "off" && existing > 0 && (
        <label style={{ display: "flex", gap: 10, alignItems: "flex-start", marginBottom: 14 }}>
          <input type="checkbox" name="existing" style={{ marginTop: 3 }} />
          <span>
            Also send the {existing} existing {existing === 1 ? "lead" : "leads"} that already {existing === 1 ? "passes" : "pass"} every check
            <span className="field-help" style={{ display: "block" }}>
              They go out in batches at the daily limit, oldest first, before or alongside new ones. Leave it unticked
              to send only drafts written from now on.
            </span>
          </span>
        </label>
      )}
      <div className="draft-actions">
        {state !== "off" && !includeExisting && existing > 0 && (
          <button
            className="btn secondary"
            type="submit"
            disabled={pending}
            onClick={submitWith(
              "existing",
              `Also send the ${existing} existing lead(s) that already pass every check?\n\nThey go out at the daily limit of ${dailyCap}, oldest first.`,
            )}
          >
            Send the {existing} existing {existing === 1 ? "lead" : "leads"} too
          </button>
        )}
        {state === "off" && (
          <button
            className="btn"
            type="submit"
            disabled={pending || !fromAddress}
            onClick={submitWith(
              "on",
              `Turn on automatic sending from ${fromAddress}?\n\nNew drafts that pass every check and have a verified email are sent without anyone reviewing them, up to ${dailyCap} a day. If you ticked the box, the existing leads that qualify go out too.`,
            )}
          >
            Turn on automatic sending
          </button>
        )}
        {state === "paused" && (
          <button className="btn" type="submit" disabled={pending} onClick={submitWith("resume")}>
            Resume sending
          </button>
        )}
        {state !== "off" && (
          <button className="btn danger" type="submit" disabled={pending} onClick={submitWith("off")}>
            Turn off
          </button>
        )}
      </div>
    </form>
  );
}

/** Ask the worker to verify again the email of every lead that has an unsent draft. */
export function RecheckForm({ pending: running }: { pending: boolean }) {
  const [result, action, pending] = useActionState<FormState, FormData>(setAutoSend, {});
  return (
    <form action={action} style={{ marginTop: 12 }}>
      <input type="hidden" name="intent" value="recheck" />
      {result.error && <div className="banner bad compact" style={{ margin: "0 0 12px" }}>{result.error}</div>}
      {result.ok && <div className="banner ok compact" style={{ margin: "0 0 12px" }}>{result.ok}</div>}
      <button className="btn secondary" type="submit" disabled={pending || running}>
        {running ? "Re-check in progress…" : "Re-check emails now"}
      </button>
    </form>
  );
}
