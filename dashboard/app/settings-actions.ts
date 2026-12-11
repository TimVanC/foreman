"use server";

import { revalidatePath } from "next/cache";
import { headers } from "next/headers";
import { sql } from "@/lib/db";
import { TIMEZONES } from "@/lib/sending-hours";
import { API_KEYS, BUDGETS, clearSetting, OUTREACH_KEY, type Pitch, saveSecret, saveValue } from "@/lib/settings";

// Settings → API keys, Spend caps, The pitch, and the automatic-sending limits.
// Everyone who can sign in is an admin; each change is logged with who made it.

export type SettingsState = { ok?: string; error?: string; at?: number };

async function currentUser(): Promise<string> {
  const user = (await headers()).get("x-foreman-user");
  if (!user) throw new Error("Not signed in");
  return user;
}

function done(message: string): SettingsState {
  revalidatePath("/", "layout");
  return { ok: message, at: Date.now() };
}

const NOT_READY = "Couldn't save. Has the worker updated the database yet? It does that on its next run.";

/** Save or clear one API key. The value is sealed before it leaves this function. */
export async function saveApiKey(_prev: SettingsState, formData: FormData): Promise<SettingsState> {
  const user = await currentUser();
  const key = String(formData.get("key") ?? "");
  const def = API_KEYS.find((k) => k.key === key);
  if (!def) return { error: "Unknown key." };
  try {
    if (formData.get("intent") === "clear") {
      await clearSetting(key, user);
      return done(`Removed. The worker uses its ${def.env} variable again, if it has one.`);
    }
    const value = String(formData.get("value") ?? "").trim();
    if (value.length < 12) return { error: "That doesn't look like a full API key." };
    if (/\s/.test(value)) return { error: "API keys don't contain spaces. Check what was pasted." };
    await saveSecret(key, value, user);
  } catch {
    return { error: NOT_READY };
  }
  return done("Saved. The worker uses it from its next run, within 5 minutes.");
}

export async function saveBudgets(_prev: SettingsState, formData: FormData): Promise<SettingsState> {
  const user = await currentUser();
  const values: [string, number][] = [];
  for (const b of BUDGETS) {
    const raw = String(formData.get(b.key) ?? "").trim();
    const n = Number(raw);
    if (raw === "" || !Number.isFinite(n) || n < 0 || n > 1000) {
      return { error: `${b.label}: enter a dollar amount from 0 to 1000 (0 means no cap).` };
    }
    values.push([b.key, Math.round(n * 100) / 100]);
  }
  try {
    for (const [key, n] of values) await saveValue(key, n, user);
  } catch {
    return { error: NOT_READY };
  }
  return done("Saved. The worker uses the new caps from its next run.");
}

function text(formData: FormData, name: string, max: number): string {
  return String(formData.get(name) ?? "").replace(/\r\n/g, "\n").trim().slice(0, max);
}

export async function savePitch(_prev: SettingsState, formData: FormData): Promise<SettingsState> {
  const user = await currentUser();
  const minWords = Number(formData.get("min_words"));
  const maxWords = Number(formData.get("max_words"));
  const minConfidence = Number(formData.get("min_confidence"));
  const p: Pitch = {
    sender_name: text(formData, "sender_name", 80),
    sender_title: text(formData, "sender_title", 120),
    company_name: text(formData, "company_name", 80),
    offer: text(formData, "offer", 1000),
    call_to_action: text(formData, "call_to_action", 200),
    signature: text(formData, "signature", 600),
    min_confidence: minConfidence,
    body_words: { min: minWords, max: maxWords },
    banned_phrases: text(formData, "banned_phrases", 4000)
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean),
  };
  for (const [name, label] of [
    ["sender_name", "Sender name"],
    ["company_name", "Company"],
    ["offer", "What we offer"],
    ["call_to_action", "The ask"],
    ["signature", "Signature"],
  ] as const) {
    if (!p[name]) return { error: `${label} is empty.` };
  }
  if (![0.6, 0.85].includes(minConfidence)) return { error: "Pick who gets a draft." };
  if (!Number.isInteger(minWords) || !Number.isInteger(maxWords) || minWords < 30 || maxWords > 300 || minWords >= maxWords) {
    return { error: "Email length: the minimum must be at least 30 words and below the maximum (at most 300)." };
  }
  if (/https?:\/\/|www\./i.test(p.offer + p.call_to_action)) {
    return { error: "Leave links out of the offer and the ask: drafts with links are rejected." };
  }
  try {
    await saveValue(OUTREACH_KEY, p, user);
  } catch {
    return { error: NOT_READY };
  }
  return done("Saved. New drafts use it; existing drafts keep their wording.");
}

export async function saveSendingLimits(_prev: SettingsState, formData: FormData): Promise<SettingsState> {
  const user = await currentUser();
  const cap = Number(formData.get("daily_cap"));
  const gapMinutes = Number(formData.get("gap_minutes"));
  const start = Number(formData.get("start_hour"));
  const end = Number(formData.get("end_hour"));
  const tz = String(formData.get("timezone") ?? "");
  const weekdays = formData.get("weekdays_only") === "on";
  if (!Number.isInteger(cap) || cap < 0 || cap > 500) return { error: "Daily limit: a whole number from 0 to 500." };
  if (!Number.isFinite(gapMinutes) || gapMinutes < 1 || gapMinutes > 60) return { error: "Gap: 1 to 60 minutes." };
  if (!TIMEZONES.some((z) => z.value === tz)) return { error: "Pick a time zone." };
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end > 24 || start >= end) {
    return { error: "Sending hours: the start must be before the end." };
  }
  try {
    await sql`
      UPDATE auto_send SET daily_cap = ${cap}, gap_seconds = ${Math.round(gapMinutes * 60)}, timezone = ${tz},
             start_hour = ${start}, end_hour = ${end}, weekdays_only = ${weekdays}, updated_by = ${user}, updated_at = now()`;
    await sql`INSERT INTO settings_log (key, action, changed_by) VALUES ('auto_send.limits', 'set', ${user})`;
  } catch {
    return { error: NOT_READY };
  }
  return done("Saved. The worker uses the new limits from its next run.");
}
