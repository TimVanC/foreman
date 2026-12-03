"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { IconMail, IconSearch, IconUsers } from "./icons";

export function Nav({ drafts, working }: { drafts: number; working: number }) {
  const path = usePathname();
  const view = useSearchParams().get("view");
  const leads = (path === "/" && view !== "drafts") || path.startsWith("/company");
  return (
    <nav className="nav">
      <div className="nav-label">Workspace</div>
      <Link href="/" className={leads ? "active" : ""}>
        <IconUsers /> Leads
      </Link>
      <Link href="/?view=drafts" className={path === "/" && view === "drafts" ? "active" : ""}>
        <IconMail /> Drafts to review
        {drafts > 0 && <span className="count">{drafts}</span>}
      </Link>
      <Link href="/find" className={path.startsWith("/find") ? "active" : ""}>
        <IconSearch /> Find leads
        {working > 0 && <span className="count" title="Companies being researched">{working}</span>}
      </Link>
    </nav>
  );
}
