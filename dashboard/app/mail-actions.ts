"use server";

import { revalidatePath } from "next/cache";
import { headers } from "next/headers";
import { fullBody, sql } from "@/lib/db";
import { EXISTING_SINCE } from "@/lib/auto-send";
import { logoEmail } from "@/lib/email-html";
import { pitch, readSettings } from "@/lib/settings";
import { connect, DATA_CENTERS, MailError, seal, send, sendAddresses, senderFor, signatureFor } from "@/lib/zoho";

export type FormState = { ok?: string; error?: string; at?: number };

const EMAIL = /^[^\s@<>(),;:"]+@[^\s@<>(),;:"]+\.[a-z]{2,}$/i;

async function currentUser(): Promise<string> {
  const user = (await headers()).get("x-foreman-user");
  if (!user) throw new Error("Not signed in");
  return user;
}

/**
 * The blocked domain an address or website falls under, if any (Settings → Domains). Sending
 * stops when the list can't be read: an email that should never go out must not slip through.
 */
async function blockedDomain(...values: (string | null | undefined)[]): Promise<string | null> {
  for (const value of values) {
    const host = (value ?? "").trim().toLowerCase().split("@").pop() ?? "";
    if (!host) continue;
    const [hit] = (await sql`
      SELECT domain FROM blocked_domains
       WHERE ${host} = domain OR ${host} LIKE '%.' || domain LIMIT 1`) as { domain: string }[];
    if (hit) return hit.domain;
  }
  return null;
}

async function refusal(...values: (string | null | undefined)[]): Promise<string | null> {
  try {
    const domain = await blockedDomain(...values);
    return domain ? `${domain} is on the never-email list. Foreman won't send this.` : null;
  } catch {
    return "Couldn't check the never-email list, so nothing was sent. Try again in a few minutes.";
  }
}

type DraftRow = {
  id: number;
  company_id: number;
  status: string;
  subject: string;
  body: string;
  signature: string | null;
  to_email: string | null;
  sent_at: string | null;
  best_email: string | null;
  company_domain: string | null;
};

const TRANSITIONS: Record<string, string[]> = {
  draft: ["approved", "rejected"],
  needs_review: ["approved", "rejected"],
  approved: ["sent", "rejected"],
  rejected: ["approved"],
  sent: [],
};
const SENDABLE = ["draft", "approved"];

/**
 * Everything Joe does to a draft goes through here, so his edits are saved before any status
 * change or send. intent: save | approved | rejected | sent (marked sent by hand) | send.
 */
export async function updateDraft(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const id = Number(formData.get("draftId"));
  const intent = String(formData.get("intent") ?? "save");
  const to = String(formData.get("to") ?? "").trim();
  const subject = String(formData.get("subject") ?? "").replace(/\s+/g, " ").trim();
  const text = String(formData.get("body") ?? "").replace(/\r\n/g, "\n").trim();
  if (!Number.isInteger(id) || id <= 0) return { error: "Unknown draft." };

  const [d] = (await sql`
    SELECT d.id, d.company_id, d.status, d.subject, d.body, d.signature, d.to_email, d.sent_at,
           (SELECT value FROM contacts c WHERE c.company_id = d.company_id AND c.type = 'email'
               AND c.is_best AND NOT c.suppressed LIMIT 1) AS best_email,
           (SELECT domain FROM companies co WHERE co.id = d.company_id) AS company_domain
      FROM drafts d WHERE d.id = ${id}`) as DraftRow[];
  if (!d) return { error: "This draft no longer exists." };
  if (d.status === "sent" || d.sent_at) return { error: "This email was already sent." };
  if (!subject) return { error: "The subject is empty." };
  if (!text) return { error: "The email body is empty." };
  if (to && !EMAIL.test(to)) return { error: `"${to}" doesn't look like an email address.` };

  // Save edits (only what actually changed). The editor showed the draft with the signed-in
  // user's own signature, so compare against that.
  const sender = await senderFor(user);
  const original = fullBody(d.body, signatureFor(d.signature, sender));
  const bodyChanged = text !== original;
  const toOverride = to && to.toLowerCase() !== (d.best_email ?? "").toLowerCase() ? to : null;
  const changed = bodyChanged || subject !== d.subject || toOverride !== (d.to_email ?? null);
  if (changed) {
    await sql`
      UPDATE drafts SET subject = ${subject},
             body = ${bodyChanged ? text : d.body},
             signature = ${bodyChanged ? null : d.signature},
             to_email = ${toOverride},
             edited_by = ${user}, edited_at = now(), updated_at = now()
       WHERE id = ${id} AND sent_at IS NULL`;
  }

  if (intent === "save") {
    revalidatePath("/company/[id]", "page");
    return { ok: changed ? "Changes saved." : "No changes to save.", at: Date.now() };
  }

  if (intent !== "send") {
    if (!(TRANSITIONS[d.status] ?? []).includes(intent)) return { error: "That action isn't available now." };
    await sql`UPDATE drafts SET status = ${intent}, updated_at = now() WHERE id = ${id}`;
    revalidatePath("/", "layout");
    return { ok: changed ? "Saved." : undefined, at: Date.now() };
  }

  // ---- send
  if (!SENDABLE.includes(d.status)) {
    return { error: d.status === "needs_review" ? "Approve this draft before sending it." : "This draft can't be sent." };
  }
  const recipient = to || d.best_email;
  if (!recipient) return { error: "Add an email address in the To field." };
  if (!sender) return { error: "Connect your Zoho Mail mailbox in Settings first." };
  const blocked = await refusal(recipient, d.company_domain);
  if (blocked) return { error: blocked };

  const [suppressed] = await sql`
    SELECT 1 FROM contacts WHERE lower(value) = lower(${recipient}) AND suppressed LIMIT 1`;
  if (suppressed) return { error: `${recipient} asked not to be contacted. Foreman won't email this address.` };
  const [earlier] = (await sql`
    SELECT sent_at, sent_by FROM drafts WHERE lower(sent_to) = lower(${recipient}) AND id <> ${id}
     ORDER BY sent_at DESC LIMIT 1`) as { sent_at: string; sent_by: string }[];
  if (earlier) {
    const when = new Date(earlier.sent_at).toLocaleDateString("en-US", { month: "short", day: "numeric" });
    return { error: `${recipient} was already emailed from Foreman (${earlier.sent_by}, ${when}).` };
  }

  // Claim the draft so a double click or a second tab can't send it twice.
  const claimed = await sql`
    UPDATE drafts SET sending_at = now(), send_error = NULL
     WHERE id = ${id} AND sent_at IS NULL AND status IN ('draft', 'approved')
       AND (sending_at IS NULL OR sending_at < now() - interval '2 minutes')
    RETURNING id`;
  if (claimed.length === 0) return { error: "This email is already being sent." };

  const [fresh] = (await sql`SELECT subject, body, signature FROM drafts WHERE id = ${id}`) as DraftRow[];
  try {
    const signature = signatureFor(fresh.signature, sender);
    const html = sender.logo_signature ? logoEmail(fresh.body, signature) : null;
    const messageId = await send(sender, recipient, fresh.subject, fullBody(fresh.body, signature), html);
    // Keep the signature it actually went out with, so the sent copy shows what was sent.
    await sql`
      UPDATE drafts SET status = 'sent', sent_at = now(), signature = ${signature}, sent_by = ${user}, sent_from = ${sender.from_address},
             sent_to = ${recipient}, provider_message_id = ${messageId}, sending_at = NULL, updated_at = now()
       WHERE id = ${id}`;
  } catch (e) {
    const msg = e instanceof MailError ? e.message : "Couldn't reach Zoho Mail. Nothing was sent; try again.";
    await sql`UPDATE drafts SET sending_at = NULL, send_error = ${msg} WHERE id = ${id}`;
    return { error: msg };
  }
  revalidatePath("/", "layout");
  return { ok: `Sent to ${recipient} from ${sender.from_address}.`, at: Date.now() };
}

/** Settings: connect the signed-in user's Zoho Mail mailbox with a Self Client grant code. */
export async function connectZoho(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const dc = String(formData.get("dc") ?? "com");
  const clientId = String(formData.get("clientId") ?? "").trim();
  const clientSecret = String(formData.get("clientSecret") ?? "").trim();
  const code = String(formData.get("code") ?? "").trim();
  if (!DATA_CENTERS[dc]) return { error: "Pick your Zoho data center." };
  if (!clientId || !clientSecret || !code) return { error: "Fill in the Client ID, Client Secret and code." };
  try {
    const c = await connect(dc, clientId, clientSecret, code);
    const secretEnc = await seal(clientSecret);
    const refreshEnc = await seal(c.refreshToken);
    // Reconnecting keeps the address already chosen to send from, if the mailbox still has it.
    const before = await senderFor(user);
    const kept = before?.from_address.toLowerCase();
    const from = kept && c.addresses.includes(kept) ? kept : c.fromAddress;
    await sql`
      INSERT INTO mail_senders (username, data_center, from_address, display_name, account_id,
                                client_id, client_secret_enc, refresh_token_enc)
      VALUES (${user}, ${dc}, ${from}, ${before?.display_name ?? c.displayName}, ${c.accountId},
              ${clientId}, ${secretEnc}, ${refreshEnc})
      ON CONFLICT (username) DO UPDATE SET
        data_center = EXCLUDED.data_center, from_address = EXCLUDED.from_address,
        display_name = EXCLUDED.display_name, account_id = EXCLUDED.account_id,
        client_id = EXCLUDED.client_id, client_secret_enc = EXCLUDED.client_secret_enc,
        refresh_token_enc = EXCLUDED.refresh_token_enc, connected_at = now()`;
  } catch (e) {
    return { error: e instanceof MailError ? e.message : "Couldn't reach Zoho. Try again." };
  }
  revalidatePath("/settings");
  return { ok: "Zoho Mail connected.", at: Date.now() };
}

/** Settings: the signed-in user's own signature for emails sent from their mailbox. */
export async function saveSignature(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const text = String(formData.get("signature") ?? "").replace(/\r\n/g, "\n").trim();
  const logo = formData.get("logo") === "on";
  if (text.length > 600) return { error: "Keep the signature under 600 characters." };
  let rows: unknown[];
  try {
    rows = await sql`
      UPDATE mail_senders SET signature = ${text || null}, logo_signature = ${logo}
       WHERE username = ${user} RETURNING username`;
  } catch {
    return { error: "Couldn't save the signature. Has the worker updated the database yet?" };
  }
  if (rows.length === 0) return { error: "Connect your Zoho Mail mailbox first." };
  revalidatePath("/", "layout");
  const saved = text ? "Signature saved." : "Signature cleared; emails use the default from The pitch.";
  return { ok: `${saved} ${logo ? "The logo goes above it." : "Emails go out as plain text."}`, at: Date.now() };
}

/** Settings: the name and address emails go out from. The address is the mailbox's main one or an alias. */
export async function saveFromAddress(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const chosen = String(formData.get("from") ?? "").trim().toLowerCase();
  const name = String(formData.get("name") ?? "").replace(/["<>]/g, "").split(/\s+/).filter(Boolean).join(" ");
  if (name.length > 80) return { error: "Keep the name under 80 characters." };
  const sender = await senderFor(user);
  if (!sender) return { error: "Connect your Zoho Mail mailbox first." };
  if (chosen !== sender.from_address.toLowerCase()) {
    try {
      // Checked against Zoho, not the form: Zoho refuses an address the mailbox doesn't own.
      const allowed = await sendAddresses(sender);
      if (!allowed.includes(chosen)) return { error: `${chosen || "That address"} isn't an address of this mailbox in Zoho.` };
    } catch (e) {
      return { error: e instanceof MailError ? e.message : "Couldn't reach Zoho. Try again." };
    }
  }
  await sql`UPDATE mail_senders SET from_address = ${chosen}, display_name = ${name || null} WHERE username = ${user}`;
  revalidatePath("/", "layout");
  return { ok: `Emails now go out from ${name ? `${name} <${chosen}>` : chosen}.`, at: Date.now() };
}

/**
 * Settings: send one test email from the connected mailbox, with the signature (and logo, if
 * switched on) a real email would carry. For checking the From address, SPF/DKIM/DMARC and inbox placement.
 */
export async function sendTestEmail(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const to = String(formData.get("to") ?? "").trim();
  if (!EMAIL.test(to)) return { error: "Enter the email address to send the test to." };
  const sender = await senderFor(user);
  if (!sender) return { error: "Connect your Zoho Mail mailbox first." };
  const blocked = await refusal(to);
  if (blocked) return { error: blocked };
  const signature = sender.signature?.trim() || pitch(await readSettings())?.signature || null;
  const body = `This is a test email from Foreman, sent from ${sender.from_address}.\n\nIf it reached your inbox, the mailbox is connected and the address is working.\n`;
  try {
    const html = sender.logo_signature ? logoEmail(body, signature) : null;
    await send(sender, to, "Test email from Foreman", fullBody(body, signature), html);
  } catch (e) {
    return { error: e instanceof MailError ? e.message : "Couldn't reach Zoho Mail. Nothing was sent; try again." };
  }
  return { ok: `Test sent to ${to} from ${sender.from_address}.`, at: Date.now() };
}

export async function disconnectZoho() {
  const user = await currentUser();
  // Automatic sending can't outlive the mailbox it sends from.
  try {
    await sql`UPDATE auto_send SET enabled = false, updated_by = ${user}, updated_at = now() WHERE username = ${user}`;
  } catch {
    // Database without migration 007: there is no automatic sending to turn off.
  }
  await sql`DELETE FROM mail_senders WHERE username = ${user}`;
  revalidatePath("/", "layout");
}

/**
 * Settings: the automatic-sending switch. intent: on | off | resume | existing | recheck.
 * Turning it on sends from the signed-in user's mailbox: drafts written from then on, plus the
 * ones already waiting when "existing" is ticked (or added later with intent existing).
 * recheck asks the worker to verify again the address of every lead with an unsent draft.
 */
export async function setAutoSend(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const intent = String(formData.get("intent") ?? "");
  try {
    if (intent === "on") {
      if (!(await senderFor(user))) return { error: "Connect your Zoho Mail mailbox first." };
      const existing = formData.get("existing") === "on";
      await sql`
        UPDATE auto_send SET enabled = true, username = ${user},
               since = CASE WHEN ${existing} THEN ${EXISTING_SINCE}::timestamptz ELSE now() END,
               paused_reason = NULL, paused_at = NULL, updated_by = ${user}, updated_at = now()`;
    } else if (intent === "existing") {
      await sql`
        UPDATE auto_send SET since = ${EXISTING_SINCE}::timestamptz, updated_by = ${user}, updated_at = now()
         WHERE enabled`;
    } else if (intent === "recheck") {
      await sql`UPDATE auto_send SET recheck_requested_at = now(), recheck_requested_by = ${user}`;
      revalidatePath("/", "layout");
      return { ok: "Re-check requested. The worker runs it within about 5 minutes.", at: Date.now() };
    } else if (intent === "resume") {
      await sql`
        UPDATE auto_send SET paused_reason = NULL, paused_at = NULL, updated_by = ${user}, updated_at = now()`;
    } else if (intent === "off") {
      await sql`UPDATE auto_send SET enabled = false, updated_by = ${user}, updated_at = now()`;
    } else {
      return { error: "Unknown action." };
    }
  } catch {
    return { error: "Couldn't change automatic sending. Has the worker updated the database yet?" };
  }
  revalidatePath("/", "layout");
  return { ok: "Saved.", at: Date.now() };
}

/** How far apart queued drafts can go out, in seconds (the bulk-send bar's choices). */
const QUEUE_GAPS = [120, 180, 300, 600];

/**
 * Leads: queue the selected drafts to be sent from the signed-in user's mailbox, one per chosen
 * gap (it applies to everything queued), by the worker. The same rules as the Send button are checked now and again by the
 * worker right before each email goes out.
 */
export async function queueDrafts(_prev: FormState, formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const ids = [...new Set(formData.getAll("draft").map(Number).filter((n) => Number.isInteger(n) && n > 0))];
  if (ids.length === 0) return { error: "Select at least one draft.", at: Date.now() };
  if (!(await senderFor(user))) return { error: "Connect your Zoho Mail mailbox in Settings first.", at: Date.now() };
  const gap = Number(formData.get("gap") ?? 300);
  if (!QUEUE_GAPS.includes(gap)) return { error: "Pick how far apart the emails go out.", at: Date.now() };
  await sql`UPDATE auto_send SET queue_gap_seconds = ${gap}`;

  const rows = (await sql`
    SELECT d.id, d.status, d.sent_at, d.sending_at, d.queued_at, co.domain AS company_domain,
           coalesce(d.to_email, (SELECT value FROM contacts c WHERE c.company_id = d.company_id
                                    AND c.type = 'email' AND c.is_best AND NOT c.suppressed LIMIT 1)) AS recipient
      FROM drafts d JOIN companies co ON co.id = d.company_id
     WHERE d.id = ANY(${ids})`) as {
    id: number; status: string; sent_at: string | null; sending_at: string | null; queued_at: string | null;
    company_domain: string | null; recipient: string | null;
  }[];
  const byId = new Map(rows.map((r) => [Number(r.id), r]));
  const skipped: string[] = [];
  let queued = 0;
  for (const id of ids) {
    const d = byId.get(id);
    const name = d?.recipient ?? `draft ${id}`;
    if (!d || d.sent_at || d.status === "sent") { skipped.push(`${name} (already sent)`); continue; }
    if (d.queued_at) { skipped.push(`${name} (already queued)`); continue; }
    if (!SENDABLE.includes(d.status)) { skipped.push(`${name} (needs approval first)`); continue; }
    if (!d.recipient) { skipped.push(`draft ${id} (no email address)`); continue; }
    const blocked = await refusal(d.recipient, d.company_domain);
    if (blocked) { skipped.push(`${d.recipient} (never-email list)`); continue; }
    const [bad] = await sql`
      SELECT 1 FROM contacts WHERE lower(value) = lower(${d.recipient}) AND suppressed
      UNION ALL
      SELECT 1 FROM drafts WHERE lower(sent_to) = lower(${d.recipient}) LIMIT 1`;
    if (bad) { skipped.push(`${d.recipient} (opted out or already emailed)`); continue; }
    // clock_timestamp keeps the order they were picked in.
    const done = await sql`
      UPDATE drafts SET queued_at = clock_timestamp(), queued_by = ${user}, send_error = NULL
       WHERE id = ${id} AND sent_at IS NULL AND sending_at IS NULL AND queued_at IS NULL
      RETURNING id`;
    if (done.length) queued++;
    else skipped.push(`${name} (being sent right now)`);
  }
  revalidatePath("/", "layout");
  const every = gap / 60;
  const minutes = Math.max(0, queued - 1) * every;
  const ok = queued
    ? `Queued ${queued} ${queued === 1 ? "email" : "emails"}: the first goes out within 30 minutes, then one every ${every} minutes` +
      (queued > 1 ? ` (about ${minutes} minutes for all of them)` : "") + "."
    : undefined;
  const error = skipped.length
    ? `${skipped.length} not queued: ${skipped.slice(0, 5).join("; ")}${skipped.length > 5 ? "; …" : ""}`
    : undefined;
  return { ok, error, at: Date.now() };
}

/** Leads: take every draft the signed-in user queued and hasn't sent yet out of the queue. */
export async function unqueueDrafts(_prev: FormState, _formData: FormData): Promise<FormState> {
  const user = await currentUser();
  const rows = await sql`
    UPDATE drafts SET queued_at = NULL
     WHERE queued_at IS NOT NULL AND queued_by = ${user} AND sent_at IS NULL AND sending_at IS NULL
    RETURNING id`;
  revalidatePath("/", "layout");
  return { ok: `Took ${rows.length} ${rows.length === 1 ? "email" : "emails"} out of the queue.`, at: Date.now() };
}

/** Queue page: take one draft out of the queue (it goes back to Leads). */
export async function unqueueDraft(formData: FormData): Promise<void> {
  await currentUser();
  const id = Number(formData.get("draftId"));
  if (!Number.isInteger(id) || id <= 0) return;
  await sql`
    UPDATE drafts SET queued_at = NULL
     WHERE id = ${id} AND queued_at IS NOT NULL AND sent_at IS NULL AND sending_at IS NULL`;
  revalidatePath("/", "layout");
}
