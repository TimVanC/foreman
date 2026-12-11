"use client";

import { useActionState, useRef } from "react";
import { type FormState, setAutoSend } from "@/app/mail-actions";

type Props = {
  /** on = sending, paused = stopped after a failure, off */
  state: "on" | "paused" | "off";
  /** The signed-in user's connected address; turning it on sends from here. */
  fromAddress: string | null;
  dailyCap: number;
};

export function AutoSendForm({ state, fromAddress, dailyCap }: Props) {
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
      <div className="draft-actions">
        {state === "off" && (
          <button
            className="btn"
            type="submit"
            disabled={pending || !fromAddress}
            onClick={submitWith(
              "on",
              `Turn on automatic sending from ${fromAddress}?\n\nFrom now on, new drafts that pass every check and have a verified email are sent without anyone reviewing them, up to ${dailyCap} a day.`,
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
