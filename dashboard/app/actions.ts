"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { sql } from "@/lib/db";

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

/** Queue companies for the worker. Existing domains are left alone. */
export async function addCompanies(formData: FormData) {
  const trade = String(formData.get("trade") ?? "").trim() || null;
  const county = String(formData.get("county") ?? "").trim() || null;
  const state = String(formData.get("state") ?? "").trim().toUpperCase() || null;
  const lines = String(formData.get("urls") ?? "").split(/[\s,]+/);
  const seen = new Set<string>();
  let added = 0;
  let known = 0;
  for (const line of lines) {
    const domain = domainOf(line);
    if (!domain || seen.has(domain)) continue;
    seen.add(domain);
    const rows = (await sql`
      INSERT INTO companies (domain, website, trade, county, state)
      VALUES (${domain}, ${`https://${domain}/`}, ${trade}, ${county}, ${state})
      ON CONFLICT (domain) DO NOTHING
      RETURNING id`) as { id: number }[];
    if (rows.length) added++;
    else known++;
  }
  revalidatePath("/");
  redirect(`/add?added=${added}&known=${known}`);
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
  revalidatePath("/");
  revalidatePath("/company/[id]", "page");
}

/** Put failed companies back in the queue. */
export async function retryFailed() {
  await sql`UPDATE companies SET status = 'pending', updated_at = now()
             WHERE status = 'failed' AND attempts < 3`;
  revalidatePath("/add");
}
