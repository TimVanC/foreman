"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { IconSearch, IconX } from "./icons";

/** Search box and dropdowns that update the URL as you type or pick. */
export function LeadFilters({
  trades,
  counties,
  emails,
}: {
  trades: string[];
  counties: string[];
  emails: { value: string; label: string }[];
}) {
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    next.delete("page");
    const qs = next.toString();
    router.replace(qs ? `${path}?${qs}` : path, { scroll: false });
  }

  useEffect(() => {
    if (q === (params.get("q") ?? "")) return;
    const t = setTimeout(() => update({ q: q.trim() }), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const active = !!(params.get("q") || params.get("trade") || params.get("county") || params.get("email"));
  return (
    <div className="toolbar">
      <div className="input-icon">
        <IconSearch />
        <input className="input" type="search" placeholder="Search company or owner" value={q}
          onChange={(e) => setQ(e.target.value)} aria-label="Search company or owner" />
      </div>
      <select className="select" value={params.get("trade") ?? ""} onChange={(e) => update({ trade: e.target.value })}
        aria-label="Trade">
        <option value="">All trades</option>
        {trades.map((t) => (
          <option key={t}>{t}</option>
        ))}
      </select>
      <select className="select" value={params.get("county") ?? ""} onChange={(e) => update({ county: e.target.value })}
        aria-label="County">
        <option value="">All areas</option>
        {counties.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
      <select className="select" value={params.get("email") ?? ""} onChange={(e) => update({ email: e.target.value })}
        aria-label="Email check">
        <option value="">Any email status</option>
        {emails.map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
      {active && (
        <button className="btn ghost sm" type="button" onClick={() => { setQ(""); update({ q: "", trade: "", county: "", email: "" }); }}>
          <IconX size={14} /> Clear
        </button>
      )}
    </div>
  );
}
