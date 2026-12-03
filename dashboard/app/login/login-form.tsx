"use client";

import { useActionState } from "react";
import { login, type LoginState } from "./actions";

export function LoginForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState<LoginState, FormData>(login, { error: null });
  return (
    <form action={action} className="form-stack">
      <input type="hidden" name="next" value={next} />
      {state.error && (
        <div className="banner bad" role="alert" style={{ margin: 0 }}>
          {state.error}
        </div>
      )}
      <div className="field">
        <label htmlFor="username">Username</label>
        <input id="username" name="username" className="input" autoComplete="username" autoCapitalize="none"
          spellCheck={false} required autoFocus={!state.username} defaultValue={state.username} key={state.username} />
      </div>
      <div className="field">
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" className="input" autoComplete="current-password"
          required autoFocus={!!state.username} />
      </div>
      <button className="btn lg block" type="submit" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
