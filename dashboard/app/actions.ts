"use server";

import { revalidatePath } from "next/cache";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { STATES } from "@/lib/counties";
import { sql } from "@/lib/db";
import { TRADES } from "@/lib/trades";

/** Opt-out / removal request: the contact is never shown or exported again. */
export async function suppressContact(formData: FormData) {
  const id = Number(formData.get("contactId"));
  if (!Number.isInteger(id) || id <= 0) return;
  await sql`UPDATE contacts SET suppressed = true, is_best = false, updated_at = now() WHERE id = ${id}`;
  revalidatePath("/");
  revalidatePath("/company/[id]", "page");
}

function domainOf(raw: string): string | null {
  let text = raw.trim();
  if (!text) return null;
  if (!/^https?:\/\//i.test(text)) text = `https://${text}`;
  try {
    const host = new URL(text).hostname.toLowerCase().replace(/^www\./, "");
    return host.includes(".") ? host : null;
  } catch {
    return null;
  }
}

/** "Find leads": search an area for one or more trades (the worker asks Google Places, one
 * search per trade), or queue given websites. */
export async function startSearch(formData: FormData) {
  const picked: { label: string; query: string }[] = [];
  for (const label of formData.getAll("trades").map(String)) {
    const t = TRADES.find((x) => x.label === label);
    if (t && !picked.some((p) => p.label === t.label)) picked.push(t);
  }
  for (const raw of String(formData.get("otherTrade") ?? "").split(",")) {
    const label = raw.trim().slice(0, 60);
    if (label.length > 1 && !picked.some((p) => p.label.toLowerCase() === label.toLowerCase())) {
      picked.push({ label, query: label });
    }
  }
  const state = STATES.find((s) => s.code === String(formData.get("state") ?? ""));
  if (picked.length === 0 || !state) redirect("/find?error=form");
  const user = (await headers()).get("x-foreman-user");

  if (String(formData.get("mode")) === "sites") {
    const trade = picked[0].label;
    const seen = new Set<string>();
    let added = 0;
    let dupes = 0;
    for (const line of String(formData.get("urls") ?? "").split(/[\s,]+/)) {
      const domain = domainOf(line);
      if (!domain || seen.has(domain)) continue;
      seen.add(domain);
      const rows = (await sql`
        INSERT INTO companies (domain, website, trade, state)
        VALUES (${domain}, ${`https://${domain}/`}, ${trade}, ${state.code})
        ON CONFLICT (domain) DO NOTHING
        RETURNING id`) as { id: number }[];
      if (rows.length) added++;
      else dupes++;
    }
    revalidatePath("/", "layout");
    redirect(`/find?added=${added}&known=${dupes}`);
  }

  const counties = formData.getAll("counties").map(String).filter((c) => state.counties.includes(c));
  if (counties.length === 0) redirect("/find?error=counties");
  for (const t of picked) {
    await sql`
      INSERT INTO searches (trade, query, state, counties, created_by)
      VALUES (${t.label}, ${t.query}, ${state.code}, ${counties}, ${user})`;
  }
  revalidatePath("/", "layout");
  redirect(`/find?started=${picked.length}`);
}

const DRAFT_TRANSITIONS: Record<string, string[]> = {
  draft: ["approved", "rejected"],
  needs_review: ["approved", "rejected"],
  approved: ["sent", "rejected"],
  rejected: ["approved"],
  sent: [],
};

/** Joe's review decision on a draft. Foreman never sends; "sent" is Joe's own record. */
export async function setDraftStatus(formData: FormData) {
  const id = Number(formData.get("draftId"));
  const next = String(formData.get("status") ?? "");
  if (!Number.isInteger(id) || id <= 0) return;
  const [row] = (await sql`SELECT status FROM drafts WHERE id = ${id}`) as { status: string }[];
  if (!row || !(DRAFT_TRANSITIONS[row.status] ?? []).includes(next)) return;
  await sql`UPDATE drafts SET status = ${next}, updated_at = now() WHERE id = ${id}`;
  revalidatePath("/", "layout");
}

/** Put failed companies back in the queue. */
export async function retryFailed() {
  await sql`UPDATE companies SET status = 'pending', updated_at = now()
             WHERE status = 'failed' AND attempts < 3`;
  revalidatePath("/", "layout");
}
