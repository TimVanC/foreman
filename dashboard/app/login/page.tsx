import type { Metadata } from "next";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { IconCheck, IconLogo } from "@/components/icons";
import { readSession, SESSION_COOKIE } from "@/lib/session";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in · Foreman" };
export const dynamic = "force-dynamic";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const next = (await searchParams).next ?? "/";
  if (await readSession((await cookies()).get(SESSION_COOKIE)?.value)) redirect("/");

  return (
    <div className="auth">
      <aside className="auth-side">
        <div className="brand">
          <span className="brand-mark">
            <IconLogo size={18} />
          </span>
          <div>
            Foreman
            <small>by VanHaus</small>
          </div>
        </div>
        <div>
          <h2>Owner-level contacts for trade companies.</h2>
          <p>Pick a trade and an area. Foreman finds the companies, the person who runs each one, and how to reach them.</p>
          <ul>
            <li><IconCheck /> Owners and decision makers, with the source for each</li>
            <li><IconCheck /> Verified emails and direct phone numbers</li>
            <li><IconCheck /> Personalized email drafts, ready to review</li>
          </ul>
        </div>
        <div style={{ color: "#64748b", fontSize: 12.5 }}>Internal tool · VanHaus</div>
      </aside>
      <main className="auth-main">
        <div className="auth-form">
          <div className="brand auth-mobile-brand">
            <span className="brand-mark">
              <IconLogo size={18} />
            </span>
            <div>
              Foreman
              <small>by VanHaus</small>
            </div>
          </div>
          <h1>Sign in</h1>
          <p>Welcome back. Sign in to see your leads.</p>
          <LoginForm next={next} />
          <div className="auth-foot">You stay signed in on this device until you sign out.</div>
        </div>
      </main>
    </div>
  );
}
