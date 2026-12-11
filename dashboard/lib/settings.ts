import "server-only";
import { sql } from "@/lib/db";
import { seal } from "@/lib/zoho";

// Settings edited in the dashboard (migration 008). The worker reads them at the start of
// each run; anything not saved here falls back to the worker's own Railway variable.
//
// API keys are sealed with the same key as the Zoho connection (MAIL_SECRET, else
// SESSION_SECRET) and are write-only: the dashboard's database role can't read them back,
// and the page only ever shows the last four characters.

export const API_KEYS = [
  {
    key: "api.anthropic",
    env: "ANTHROPIC_API_KEY",
    label: "Anthropic (Claude)",
    use: "Reads websites to find owners, and writes the email drafts.",
    where: "console.anthropic.com → API keys",
  },
  {
    key: "api.google_places",
    env: "GOOGLE_PLACES_API_KEY",
    label: "Google Places",
    use: "Finds companies for a trade and county under Find leads.",
    where: "console.cloud.google.com → APIs & Services → Credentials",
  },
  {
    key: "api.millionverifier",
    env: "MILLIONVERIFIER_API_KEY",
    label: "MillionVerifier",
    use: "Checks that an email inbox exists before anyone writes to it.",
    where: "app.millionverifier.com → API",
  },
  {
    key: "api.hunter",
    env: "HUNTER_API_KEY",
    label: "Hunter",
    use: "Looks up an owner's email when the website doesn't show one.",
    where: "hunter.io → API",
  },
] as const;

export const BUDGETS = [
  {
    key: "budget.claude_monthly_usd",
    env: "FOREMAN_CLAUDE_MONTHLY_BUDGET",
    label: "AI research (Claude)",
    help: "At the cap, research pauses and queued companies wait for the 1st.",
  },
  {
    key: "budget.hunter_monthly_usd",
    env: "FOREMAN_HUNTER_MONTHLY_BUDGET",
    label: "Hunter lookups",
    help: "At the cap, Hunter is skipped; research carries on without it.",
  },
] as const;
export const DEFAULT_BUDGET = 10;

export const OUTREACH_KEY = "outreach";

export type Pitch = {
  sender_name: string;
  sender_title: string;
  company_name: string;
  offer: string;
  call_to_action: string;
  signature: string;
  min_confidence: number;
  body_words: { min: number; max: number };
  banned_phrases: string[];
};

type Row = {
  key: string;
  secret: boolean;
  value: unknown;
  hint: string | null;
  updated_by: string | null;
  updated_at: string;
};

export type WorkerReport = {
  /** Variables the worker found in its own environment (names only). */
  env: string[];
  mail_secret: boolean;
  /** Keys saved here that the worker couldn't decrypt. */
  unreadable: string[];
  updated_at: string;
};

export type Settings = {
  rows: Map<string, Row>;
  worker: WorkerReport | null;
};

/** Everything saved, or null while the database doesn't have migration 008 yet. */
export async function readSettings(): Promise<Settings | null> {
  try {
    const rows = (await sql`
      SELECT key, secret, value, hint, updated_by, updated_at FROM app_settings`) as Row[];
    const map = new Map(rows.map((r) => [r.key, r]));
    const w = map.get("worker.env");
    const worker = w?.value ? { ...(w.value as Omit<WorkerReport, "updated_at">), updated_at: w.updated_at } : null;
    return { rows: map, worker };
  } catch {
    return null;
  }
}

/** A spend cap in dollars: the saved value, else the dashboard's own variable, else $10. */
export function budget(s: Settings | null, key: (typeof BUDGETS)[number]["key"]): number {
  const saved = s?.rows.get(key)?.value;
  if (typeof saved === "number") return saved;
  const env = key === "budget.claude_monthly_usd" ? process.env.CLAUDE_MONTHLY_BUDGET : process.env.HUNTER_MONTHLY_BUDGET;
  const n = Number(env ?? DEFAULT_BUDGET);
  return Number.isFinite(n) ? n : DEFAULT_BUDGET;
}

export function pitch(s: Settings | null): Pitch | null {
  const v = s?.rows.get(OUTREACH_KEY)?.value;
  return v && typeof v === "object" ? (v as Pitch) : null;
}

async function log(key: string, action: "set" | "cleared", user: string) {
  await sql`INSERT INTO settings_log (key, action, changed_by) VALUES (${key}, ${action}, ${user})`;
}

/**
 * Save an API key. Update-then-insert rather than an upsert: ON CONFLICT DO UPDATE needs
 * read access to value_enc, which the dashboard role deliberately doesn't have.
 */
export async function saveSecret(key: string, plain: string, user: string) {
  const sealed = await seal(plain);
  const hint = `…${plain.slice(-4)}`;
  const updated = await sql`
    UPDATE app_settings SET value_enc = ${sealed}, hint = ${hint}, updated_by = ${user}, updated_at = now()
     WHERE key = ${key} AND secret RETURNING key`;
  if (updated.length === 0) {
    await sql`
      INSERT INTO app_settings (key, secret, value_enc, hint, updated_by)
      VALUES (${key}, true, ${sealed}, ${hint}, ${user})`;
  }
  await log(key, "set", user);
}

export async function clearSetting(key: string, user: string) {
  await sql`DELETE FROM app_settings WHERE key = ${key}`;
  await log(key, "cleared", user);
}

export async function saveValue(key: string, value: unknown, user: string) {
  const json = JSON.stringify(value);
  const updated = await sql`
    UPDATE app_settings SET value = ${json}::jsonb, updated_by = ${user}, updated_at = now()
     WHERE key = ${key} AND NOT secret RETURNING key`;
  if (updated.length === 0) {
    await sql`INSERT INTO app_settings (key, value, updated_by) VALUES (${key}, ${json}::jsonb, ${user})`;
  }
  await log(key, "set", user);
}

export type LogEntry = { key: string; action: string; changed_by: string | null; changed_at: string };

export async function recentChanges(limit = 15): Promise<LogEntry[]> {
  try {
    return (await sql`
      SELECT key, action, changed_by, changed_at FROM settings_log
       ORDER BY changed_at DESC, id DESC LIMIT ${limit}`) as LogEntry[];
  } catch {
    return [];
  }
}

const KEY_LABELS: Record<string, string> = {
  ...Object.fromEntries(API_KEYS.map((k) => [k.key, `${k.label} API key`])),
  ...Object.fromEntries(BUDGETS.map((b) => [b.key, `${b.label} spend cap`])),
  [OUTREACH_KEY]: "The pitch",
  "auto_send.limits": "Automatic sending limits",
};
export function settingLabel(key: string): string {
  return KEY_LABELS[key] ?? key;
}
