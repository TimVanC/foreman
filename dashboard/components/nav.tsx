"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { IconClock, IconMail, IconSearch, IconSend, IconSettings, IconUsers } from "./icons";

/** Sidebar on desktop; a bottom tab bar on phones (styled in globals.css). */
export function Nav({ drafts, working, queued }: { drafts: number; working: number; queued: number }) {
  const path = usePathname();
  const view = useSearchParams().get("view");
  const leads = (path === "/" && view !== "drafts") || path.startsWith("/company");
  return (
    <nav className="nav">
      <div className="nav-label">Workspace</div>
      <Link href="/" className={leads ? "active" : ""}>
        <span className="nav-icon">
          <IconUsers />
        </span>
        <span className="long">Leads</span>
        <span className="short">Leads</span>
      </Link>
      <Link href="/?view=drafts" className={path === "/" && view === "drafts" ? "active" : ""}>
        <span className="nav-icon">
          <IconMail />
          {drafts > 0 && <span className="count">{drafts}</span>}
        </span>
        <span className="long">Drafts to review</span>
        <span className="short">Drafts</span>
      </Link>
      <Link href="/queue" className={path.startsWith("/queue") ? "active" : ""}>
        <span className="nav-icon">
          <IconClock />
          {queued > 0 && (
            <span className="count" title="Emails queued to send">
              {queued}
            </span>
          )}
        </span>
        <span className="long">Queue</span>
        <span className="short">Queue</span>
      </Link>
      <Link href="/sent" className={path.startsWith("/sent") ? "active" : ""}>
        <span className="nav-icon">
          <IconSend />
        </span>
        <span className="long">Sent</span>
        <span className="short">Sent</span>
      </Link>
      <Link href="/find" className={path.startsWith("/find") ? "active" : ""}>
        <span className="nav-icon">
          <IconSearch />
          {working > 0 && (
            <span className="count" title="Companies being researched">
              {working}
            </span>
          )}
        </span>
        <span className="long">Find leads</span>
        <span className="short">Find</span>
      </Link>
      <Link href="/settings" className={path.startsWith("/settings") ? "active" : ""}>
        <span className="nav-icon">
          <IconSettings />
        </span>
        <span className="long">Settings</span>
        <span className="short">Settings</span>
      </Link>
    </nav>
  );
}
