import { headers } from "next/headers";
import { Suspense } from "react";
import { IconLogo, IconLogout } from "@/components/icons";
import { Nav } from "@/components/nav";
import { sql } from "@/lib/db";
import { logout } from "../login/actions";

export const dynamic = "force-dynamic";

async function counts() {
  const [row] = (await sql`
    SELECT (SELECT count(*) FROM companies
             WHERE status IN ('pending','crawling','extracting','enriching'))::int AS working,
           (SELECT count(*) FROM companies c
              JOIN LATERAL (SELECT status, queued_at FROM drafts WHERE company_id = c.id ORDER BY id DESC LIMIT 1) d ON true
             WHERE c.status = 'done' AND c.contacted_at IS NULL AND d.status IN ('draft','needs_review')
               AND d.queued_at IS NULL)::int AS drafts,
           (SELECT count(*) FROM drafts WHERE queued_at IS NOT NULL AND sent_at IS NULL)::int AS queued`) as {
    working: number;
    drafts: number;
    queued: number;
  }[];
  return row;
}

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const user = (await headers()).get("x-foreman-user") ?? "";
  const c = await counts();
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">
            <IconLogo size={18} />
          </span>
          <div>
            Foreman
            <small>by VanHaus</small>
          </div>
        </div>
        <Suspense>
          <Nav drafts={c.drafts} working={c.working} queued={c.queued} />
        </Suspense>
        <div className="sidebar-foot">
          <span className="avatar">{user.slice(0, 1)}</span>
          <span className="who">{user}</span>
          <form action={logout}>
            <button className="btn ghost sm" type="submit" title="Sign out">
              <IconLogout /> Sign out
            </button>
          </form>
        </div>
      </aside>
      <div className="content">{children}</div>
    </div>
  );
}
