"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { checkPassword, cookieOptions, createSession, SESSION_COOKIE } from "@/lib/session";

/** Only same-site paths, so the login page can't be used to bounce people elsewhere. */
function safeNext(raw: FormDataEntryValue | null): string {
  const next = typeof raw === "string" ? raw : "";
  return next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/login") ? next : "/";
}

export type LoginState = { error: string | null; username?: string };

export async function login(_prev: LoginState, formData: FormData): Promise<LoginState> {
  const username = String(formData.get("username") ?? "");
  const user = checkPassword(username, String(formData.get("password") ?? ""));
  if (!user) {
    await new Promise((r) => setTimeout(r, 600)); // slow down guessing
    return { error: "That username and password don't match. Try again.", username };
  }
  (await cookies()).set(SESSION_COOKIE, await createSession(user), cookieOptions);
  redirect(safeNext(formData.get("next")));
}

export async function logout() {
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/login");
}
