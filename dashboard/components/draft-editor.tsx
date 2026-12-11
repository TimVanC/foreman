"use client";

import Link from "next/link";
import { useActionState, useEffect, useRef, useState } from "react";
import { type FormState, updateDraft } from "@/app/mail-actions";
import { CopyButton } from "./copy-button";
import { IconCheck, IconMail } from "./icons";

type Props = {
  draftId: number;
  status: string;
  recipientName: string | null;
  to: string;
  subject: string;
  body: string;
  /** The signed-in user's connected Zoho address, or null. */
  sendFrom: string | null;
  /** The signed-in user has a mailbox but no signature of their own: the default one is shown. */
  defaultSignature?: boolean;
  sendError: string | null;
};

const STATUS_BUTTONS: Record<string, { intent: string; label: string; kind: string }[]> = {
  draft: [
    { intent: "approved", label: "Approve", kind: "secondary" },
    { intent: "rejected", label: "Reject", kind: "danger" },
  ],
  needs_review: [
    { intent: "approved", label: "Approve anyway", kind: "success" },
    { intent: "rejected", label: "Reject", kind: "danger" },
  ],
  approved: [
    { intent: "sent", label: "Mark as sent", kind: "secondary" },
    { intent: "rejected", label: "Reject", kind: "danger" },
  ],
  rejected: [{ intent: "approved", label: "Approve", kind: "secondary" }],
};

export function DraftEditor(p: Props) {
  const [state, action, pending] = useActionState<FormState, FormData>(updateDraft, {});
  const [to, setTo] = useState(p.to);
  const [subject, setSubject] = useState(p.subject);
  const [body, setBody] = useState(p.body);
  const intent = useRef<HTMLInputElement>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  const dirty = to !== p.to || subject !== p.subject || body !== p.body;
  const canSend = p.status === "draft" || p.status === "approved";

  // Grow the body box with its text.
  useEffect(() => {
    const el = bodyRef.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight + 2}px`;
    }
  }, [body]);

  // After the server saves, the page re-renders with new props; take them as the baseline.
  useEffect(() => {
    setTo(p.to);
    setSubject(p.subject);
    setBody(p.body);
  }, [p.to, p.subject, p.body]);

  function submitWith(value: string) {
    return () => {
      if (intent.current) intent.current.value = value;
    };
  }

  function confirmSend(e: React.MouseEvent<HTMLButtonElement>) {
    const target = to || "(no address)";
    if (!window.confirm(`Send this email to ${target} from ${p.sendFrom}?\n\nIt goes out right away from your Zoho Mail mailbox.`)) {
      e.preventDefault();
      return;
    }
    submitWith("send")();
  }

  return (
    <form action={action} className="draft-form">
      <input type="hidden" name="draftId" value={p.draftId} />
      <input type="hidden" name="intent" defaultValue="save" ref={intent} />

      <div className="email-edit">
        <label className="edit-row">
          <span className="edit-label">To</span>
          <span className="edit-to">
            {p.recipientName && <span className="muted to-name">{p.recipientName}</span>}
            <input
              name="to"
              type="email"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              placeholder="name@company.com"
              autoComplete="off"
              spellCheck={false}
            />
          </span>
          <CopyButton text={to} label="To" />
        </label>
        <label className="edit-row">
          <span className="edit-label">Subject</span>
          <input name="subject" value={subject} onChange={(e) => setSubject(e.target.value)} className="edit-subject" />
          <CopyButton text={subject} label="subject" />
        </label>
        <div className="body-bar">
          <span>Body</span>
          <CopyButton text={body} label="body" />
        </div>
        <textarea
          ref={bodyRef}
          name="body"
          value={body}
          onChange={(e) => setBody(e.target.value)}
          className="edit-body"
          rows={12}
          spellCheck
        />
      </div>

      {state.error && <div className="banner bad compact">{state.error}</div>}
      {!state.error && p.sendError && <div className="banner warn compact">Last send attempt failed: {p.sendError}</div>}
      {state.ok && !dirty && (
        <div className="banner ok compact">
          <IconCheck /> {state.ok}
        </div>
      )}

      <div className="draft-actions" style={{ marginTop: 14 }}>
        {canSend && p.sendFrom && (
          <button className="btn" type="submit" disabled={pending} onClick={confirmSend}>
            <IconMail size={15} />
            {pending && intent.current?.value === "send" ? "Sending…" : "Send"}
          </button>
        )}
        <button className="btn secondary" type="submit" disabled={pending || !dirty} onClick={submitWith("save")}>
          {dirty ? "Save changes" : "Saved"}
        </button>
        {(STATUS_BUTTONS[p.status] ?? []).map((b) => (
          <button key={b.intent} className={`btn ${b.kind}`} type="submit" disabled={pending} onClick={submitWith(b.intent)}>
            {b.label}
          </button>
        ))}
        <span className="muted draft-hint">
          {canSend && p.sendFrom ? (
            <>
              Sends from {p.sendFrom}
              {p.defaultSignature && (
                <>
                  {" "}
                  with the default signature. <Link href="/settings">Set your own</Link>
                </>
              )}
            </>
          ) : canSend ? (
            <>
              To send from Foreman, <Link href="/settings">connect Zoho Mail</Link>
            </>
          ) : p.status === "needs_review" ? (
            <>Approve to send</>
          ) : null}
        </span>
      </div>
    </form>
  );
}
