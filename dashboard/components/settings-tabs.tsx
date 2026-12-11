"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  { href: "/settings", label: "Email" },
  { href: "/settings/domains", label: "Domains" },
  { href: "/settings/pitch", label: "The pitch" },
  { href: "/settings/keys", label: "API keys & spend" },
];

export function SettingsTabs() {
  const path = usePathname();
  return (
    <div className="tabs settings-tabs" role="tablist">
      {TABS.map((t) => (
        <Link key={t.href} href={t.href} role="tab" aria-selected={path === t.href} className={path === t.href ? "active" : ""}>
          {t.label}
        </Link>
      ))}
    </div>
  );
}
