"use client";

import { useActionState, useEffect, useState } from "react";
import { type FormState, queueDrafts, unqueueDrafts } from "@/app/mail-actions";

/** The form the row checkboxes belong to (they sit in table cells, outside it). */
export const BULK_FORM = "bulk-send";
const BOXES = `input[type=checkbox][form="${BULK_FORM}"]`;

function checked(): number {
  return document.querySelectorAll(`${BOXES}:checked`).length;
}

/** Ticks or clears every draft checkbox on the page. */
export function SelectAll() {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const sync = () => {
      const all = document.querySelectorAll(BOXES).length;
      setOn(all > 0 && checked() === all);
    };
    document.addEventListener("change", sync);
    return () => document.removeEventListener("change", sync);
  }, []);
  return (
    <input
      type="checkbox"
      aria-label="Select every draft on this page"
      checked={on}
      onChange={(e) => {
        document.querySelectorAll<HTMLInputElement>(BOXES).forEach((b) => (b.checked = e.target.checked));
        setOn(e.target.checked);
        document.dispatchEvent(new Event("change"));
      }}
    />
  );
}

/** One row's checkbox. */
export function PickDraft({ draftId, label }: { draftId: number; label: string }) {
  return <input type="checkbox" name="draft" value={draftId} form={BULK_FORM} aria-label={`Select ${label}`} />;
}

function setMode(on: boolean) {
  if (on) document.documentElement.dataset.bulk = "on";
  else delete document.documentElement.dataset.bulk;
}

/**
 * The bar above the leads table. "Select to send" turns on select mode: checkboxes show and a
 * click anywhere on a row ticks it (instead of opening the company). Then pick how far apart the
 * emails go and queue them. Also says how many are already queued, with a way to cancel them.
 */
export function BulkSendBar({ queued, gapSeconds, hoursNote }: { queued: number; gapSeconds: number; hoursNote: string | null }) {
  const [selecting, setSelecting] = useState(false);
  const [count, setCount] = useState(0);
  const [gap, setGap] = useState(gapSeconds);
  const every = gap / 60;
  const [result, action, pending] = useActionState<FormState, FormData>(queueDrafts, {});
  const [cancelResult, cancel, cancelling] = useActionState<FormState, FormData>(unqueueDrafts, {});

  useEffect(() => {
    const sync = () => setCount(checked());
    document.addEventListener("change", sync);
    sync();
    return () => {
      document.removeEventListener("change", sync);
      setMode(false);
    };
  }, []);

  function stopSelecting() {
    document.querySelectorAll<HTMLInputElement>(BOXES).forEach((b) => (b.checked = false));
    document.dispatchEvent(new Event("change"));
    setMode(false);
    setSelecting(false);
  }

  // A queued batch ends select mode.
  useEffect(() => {
    if (result.ok) stopSelecting();
  }, [result]);

  const last = (result.at ?? 0) >= (cancelResult.at ?? 0) ? result : cancelResult;
  return (
    <>
      <form
        id={BULK_FORM}
        action={action}
        className="bulk-bar"
        onSubmit={(e) => {
          if ((e.nativeEvent as SubmitEvent).submitter?.dataset.cancel) return; // confirmed on click
          const n = checked();
          const when = hoursNote ? `\n\n${hoursNote}` : "";
          if (!window.confirm(`Send ${n} ${n === 1 ? "email" : "emails"} from your mailbox, one every ${every} minutes?${when}`)) {
            e.preventDefault();
          }
        }}
      >
        <span className="grow">
          {selecting ? (
            count ? (
              <>
                <strong>{count}</strong> selected · click rows to add or remove
              </>
            ) : (
              "Click the rows you want to send"
            )
          ) : queued > 0 ? (
            <>
              <strong>{queued}</strong> queued, one every {gapSeconds / 60} minutes
              {hoursNote && <span className="muted"> · {hoursNote}</span>}
            </>
          ) : (
            <span className="muted">Send several drafts at once, a few minutes apart.</span>
          )}
        </span>
        {!selecting && queued > 0 && (
          <button className="btn secondary sm" type="submit" formAction={cancel} data-cancel="1" disabled={cancelling}
            onClick={(e) => {
              if (!window.confirm(`Take the ${queued} queued ${queued === 1 ? "email" : "emails"} out of the queue?`)) e.preventDefault();
            }}>
            Cancel queue
          </button>
        )}
        {selecting ? (
          <>
            <button className="btn ghost sm" type="button" onClick={stopSelecting}>
              Cancel
            </button>
            <label className="muted" style={{ display: "flex", alignItems: "center", gap: 6 }}>
              One every
              <select className="select sm" name="gap" value={gap} onChange={(e) => setGap(Number(e.target.value))}
                title="Applies to everything queued, including emails already waiting">
                <option value={120}>2 min</option>
                <option value={180}>3 min</option>
                <option value={300}>5 min</option>
                <option value={600}>10 min</option>
              </select>
            </label>
            <button className="btn sm" type="submit" disabled={pending || count === 0}>
              {pending ? "Queuing…" : count ? `Send ${count}` : "Send selected"}
            </button>
          </>
        ) : (
          <button className="btn sm" type="button" onClick={() => { setMode(true); setSelecting(true); }}>
            Select to send
          </button>
        )}
      </form>
      {last.ok && <div className="banner ok compact" style={{ margin: "0 0 12px" }}>{last.ok}</div>}
      {last.error && <div className="banner warn compact" style={{ margin: "0 0 12px" }}>{last.error}</div>}
    </>
  );
}
