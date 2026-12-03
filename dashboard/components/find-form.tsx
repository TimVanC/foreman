"use client";

import { useMemo, useState } from "react";
import type { StateCounties } from "@/lib/counties";
import { TRADES } from "@/lib/trades";
import { IconCheck, IconInfo, IconPlus, IconSearch, IconX } from "./icons";

const PER_COUNTY = 60; // Google Places returns at most 60 businesses per search
const COST_PER_COMPANY = 0.04;

export function FindForm({
  states,
  action,
  defaultState = "NJ",
}: {
  states: StateCounties[];
  action: (formData: FormData) => void;
  defaultState?: string;
}) {
  const [trades, setTrades] = useState<string[]>([]);
  const [otherOn, setOtherOn] = useState(false);
  const [otherTrade, setOtherTrade] = useState("");
  const [stateCode, setStateCode] = useState(defaultState);
  const [picked, setPicked] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [mode, setMode] = useState<"area" | "sites">("area");
  const [sites, setSites] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const state = states.find((s) => s.code === stateCode);
  const counties = state?.counties ?? [];
  const visible = useMemo(
    () => counties.filter((c) => c.toLowerCase().includes(filter.trim().toLowerCase())),
    [counties, filter],
  );
  const siteCount = sites.split(/[\s,]+/).filter((s) => s.includes(".")).length;

  const others = otherOn
    ? [...new Set(otherTrade.split(",").map((t) => t.trim()).filter((t) => t.length > 1))]
    : [];
  const tradeCount = trades.length + others.length;
  const tradeNames = [...trades, ...others];
  const canSubmit = tradeCount > 0 && (mode === "area" ? picked.length > 0 : siteCount > 0) && !submitting;
  const maxCompanies = mode === "area" ? tradeCount * picked.length * PER_COUNTY : siteCount;

  function toggleTrade(t: string) {
    setTrades((p) => (p.includes(t) ? p.filter((x) => x !== t) : [...p, t]));
  }

  function toggle(c: string) {
    setPicked((p) => (p.includes(c) ? p.filter((x) => x !== c) : [...p, c]));
  }

  return (
    <form
      action={(fd) => {
        setSubmitting(true);
        action(fd);
      }}
      className="card"
    >
      <div className="card-head">
        <div>
          <h2>New search</h2>
          <p>Choose the trades and where to look. Foreman finds the companies and researches each one.</p>
        </div>
      </div>
      <div className="card-body form-stack">
        <div className="field">
          <span className="field-label">
            Trades <span className="optional">· pick one or more</span>
          </span>
          <div className="pill-grid" role="group" aria-label="Trades">
            {TRADES.map((t) => {
              const on = trades.includes(t.label);
              return (
                <button key={t.label} type="button" className={`pill-toggle${on ? " on" : ""}`} aria-pressed={on}
                  onClick={() => toggleTrade(t.label)}>
                  {on && <IconCheck size={13} />}
                  {t.label}
                </button>
              );
            })}
            <button type="button" className={`pill-toggle${otherOn ? " on" : ""}`} aria-pressed={otherOn}
              onClick={() => setOtherOn((v) => !v)}>
              {otherOn ? <IconCheck size={13} /> : <IconPlus size={13} />}
              Other
            </button>
          </div>
          {trades.map((t) => (
            <input key={t} type="hidden" name="trades" value={t} />
          ))}
          {otherOn && (
            <>
              <input id="otherTrade" name="otherTrade" className="input" placeholder="e.g. Chimney sweeps, Gutter cleaning"
                value={otherTrade} onChange={(e) => setOtherTrade(e.target.value)} maxLength={200} autoFocus
                aria-label="Other trades" />
              <span className="hint">Type any trade. Separate several with commas.</span>
            </>
          )}
        </div>

        <div className="field">
          <label htmlFor="state">State</label>
          <select id="state" name="state" className="select" value={stateCode}
            onChange={(e) => { setStateCode(e.target.value); setPicked([]); setFilter(""); }}>
            {states.map((s) => (
              <option key={s.code} value={s.code}>
                {s.name}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <span className="field-label">What should Foreman research?</span>
          <div className="segmented" role="tablist">
            <button type="button" className={mode === "area" ? "on" : ""} onClick={() => setMode("area")}>
              Search an area
            </button>
            <button type="button" className={mode === "sites" ? "on" : ""} onClick={() => setMode("sites")}>
              Specific websites
            </button>
          </div>
          <input type="hidden" name="mode" value={mode} />
        </div>

        {mode === "area" ? (
          <div className="field">
            <span className="field-label">
              Counties in {state?.name} <span className="optional">· pick one or more</span>
            </span>
            <div className="multi">
              <div className="multi-head">
                <div className="input-icon" style={{ flex: 1 }}>
                  <IconSearch />
                  <input className="input" placeholder="Filter counties" value={filter}
                    onChange={(e) => setFilter(e.target.value)} aria-label="Filter counties" />
                </div>
                <button type="button" className="btn ghost sm"
                  onClick={() => setPicked((p) => [...new Set([...p, ...visible])])}>
                  Select {filter ? "shown" : "all"}
                </button>
                {picked.length > 0 && (
                  <button type="button" className="btn ghost sm" onClick={() => setPicked([])}>
                    Clear
                  </button>
                )}
              </div>
              <div className="multi-list">
                {visible.length === 0 && <div className="multi-empty">No counties match “{filter}”.</div>}
                {visible.map((c) => {
                  const on = picked.includes(c);
                  return (
                    <label key={c} className={on ? "on" : ""}>
                      <input type="checkbox" name="counties" value={c} checked={on} onChange={() => toggle(c)} />
                      {c}
                    </label>
                  );
                })}
              </div>
            </div>
            {picked.length > 0 && (
              <div className="chips" aria-label="Selected counties">
                {picked.map((c) => (
                  <span className="chip" key={c}>
                    {c}
                    <button type="button" onClick={() => toggle(c)} aria-label={`Remove ${c}`}>
                      <IconX size={12} />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="field">
            <label htmlFor="urls">Websites</label>
            <textarea id="urls" name="urls" className="textarea" value={sites} onChange={(e) => setSites(e.target.value)}
              placeholder={"acmehvac.com\nhttps://www.example-plumbing.com"} />
            <span className="hint">One per line. Use this when you already have a list; companies already in Foreman are skipped.</span>
          </div>
        )}

        <div className="estimate">
          <IconInfo />
          <div>
            {mode === "area" ? (
              tradeCount === 0 ? (
                <>Pick at least one trade.</>
              ) : picked.length ? (
                <>
                  Up to <strong>{maxCompanies.toLocaleString()}</strong> companies ({tradeCount}{" "}
                  {tradeCount === 1 ? "trade" : "trades"} × {picked.length} {picked.length === 1 ? "county" : "counties"} ×
                  up to {PER_COUNTY} each). Research costs about ${COST_PER_COMPANY.toFixed(2)} per company, so at most
                  about <strong>${(maxCompanies * COST_PER_COMPANY).toFixed(0)}</strong>. Companies already in Foreman
                  aren&apos;t researched again.
                </>
              ) : (
                <>
                  Pick at least one county. Foreman searches Google for {tradeNames.join(", ")} companies there.
                </>
              )
            ) : tradeCount === 0 ? (
              <>Pick the trade these companies are in.</>
            ) : siteCount ? (
              <>
                <strong>{siteCount}</strong> {siteCount === 1 ? "website" : "websites"}, about $
                {(siteCount * COST_PER_COMPANY).toFixed(2)} to research.
                {tradeCount > 1 ? " They'll be filed under the first trade you picked." : ""}
              </>
            ) : (
              <>Paste at least one website.</>
            )}
          </div>
        </div>

        <div className="form-submit" style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <button className="btn lg" type="submit" disabled={!canSubmit}>
            <IconSearch /> {submitting ? "Starting…" : mode === "area" ? "Start search" : "Research these websites"}
          </button>
          <span className="muted" style={{ fontSize: 13 }}>
            Results start appearing in Leads within a few minutes.
          </span>
        </div>
      </div>
    </form>
  );
}
