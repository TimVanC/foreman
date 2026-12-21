"use client";

import { useActionState } from "react";
import { type FormState, unqueueDrafts } from "@/app/mail-actions";

/** Queue page: take everything the signed-in user queued back out. */
export function CancelQueue({ count }: { count: number }) {
  const [result, action, pending] = useActionState<FormState, FormData>(unqueueDrafts, {});
  return (
    <form
      action={action}
      onSubmit={(e) => {
        if (!window.confirm(`Take the ${count} queued ${count === 1 ? "email" : "emails"} out of the queue?`)) e.preventDefault();
      }}
    >
      <button className="btn secondary" type="submit" disabled={pending}>
        Cancel queue
      </button>
      {result.ok && <span className="muted" style={{ marginLeft: 10 }}>{result.ok}</span>}
    </form>
  );
}
