import "server-only";
import { sql } from "@/lib/db";

// Zoho Mail over its REST API, authorized with a Zoho "Self Client" (no redirect URL needed).
// Docs: zoho.com/accounts/protocol/oauth/self-client and zoho.com/mail/help/api.

export const DATA_CENTERS: Record<string, { label: string; accounts: string; mail: string }> = {
  com: { label: "United States (zoho.com)", accounts: "https://accounts.zoho.com", mail: "https://mail.zoho.com" },
  eu: { label: "Europe (zoho.eu)", accounts: "https://accounts.zoho.eu", mail: "https://mail.zoho.eu" },
  in: { label: "India (zoho.in)", accounts: "https://accounts.zoho.in", mail: "https://mail.zoho.in" },
  "com.au": { label: "Australia (zoho.com.au)", accounts: "https://accounts.zoho.com.au", mail: "https://mail.zoho.com.au" },
  jp: { label: "Japan (zoho.jp)", accounts: "https://accounts.zoho.jp", mail: "https://mail.zoho.jp" },
  ca: { label: "Canada (zohocloud.ca)", accounts: "https://accounts.zohocloud.ca", mail: "https://mail.zohocloud.ca" },
};

export const SCOPES = "ZohoMail.messages.CREATE,ZohoMail.accounts.READ";

export type Sender = {
  username: string;
  data_center: string;
  from_address: string;
  display_name: string | null;
  account_id: string;
  client_id: string;
  client_secret_enc: string;
  refresh_token_enc: string;
  connected_at: string;
  /** The mailbox's own signature; null means use the default from The pitch. */
  signature?: string | null;
  /** Put the VanHaus logo above the signature: emails then go out as HTML. */
  logo_signature?: boolean | null;
};

/**
 * The signature an email goes out with (matches signature_for in the worker). A hand-edited
 * draft stores no signature, since the edited text carries its own. Otherwise the sending
 * mailbox's own signature wins over the default stored on the draft.
 */
export function signatureFor(draftSignature: string | null, sender: Sender | null): string | null {
  if (draftSignature === null) return null;
  return sender?.signature?.trim() || draftSignature;
}

export class MailError extends Error {}

// ---------------------------------------------------------------- secrets at rest

const enc = new TextEncoder();

async function key(): Promise<CryptoKey> {
  const secret = process.env.MAIL_SECRET || process.env.SESSION_SECRET || "";
  if (secret.length < 32) throw new MailError("SESSION_SECRET must be set (32+ characters)");
  const digest = await crypto.subtle.digest("SHA-256", enc.encode(`foreman-mail:${secret}`));
  return crypto.subtle.importKey("raw", digest, "AES-GCM", false, ["encrypt", "decrypt"]);
}

function b64(bytes: Uint8Array): string {
  return Buffer.from(bytes).toString("base64");
}

export async function seal(plain: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await key(), enc.encode(plain)));
  return `v1.${b64(iv)}.${b64(ct)}`;
}

export async function open(sealed: string): Promise<string> {
  const [v, iv, ct] = sealed.split(".");
  if (v !== "v1" || !iv || !ct) throw new MailError("Stored Zoho credentials are unreadable; reconnect Zoho Mail.");
  try {
    const plain = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: Buffer.from(iv, "base64") },
      await key(),
      Buffer.from(ct, "base64"),
    );
    return new TextDecoder().decode(plain);
  } catch {
    throw new MailError("Stored Zoho credentials can't be decrypted (was SESSION_SECRET changed?); reconnect Zoho Mail.");
  }
}

// ---------------------------------------------------------------- OAuth

type TokenResponse = { access_token?: string; refresh_token?: string; error?: string };

async function token(dc: string, params: Record<string, string>): Promise<TokenResponse> {
  const center = DATA_CENTERS[dc];
  if (!center) throw new MailError("Unknown Zoho data center.");
  const res = await fetch(`${center.accounts}/oauth/v2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(params),
    cache: "no-store",
  });
  const data = (await res.json().catch(() => ({}))) as TokenResponse;
  if (!res.ok && !data.error) data.error = `HTTP ${res.status}`;
  return data;
}

function explain(error: string | undefined): string {
  switch (error) {
    case "invalid_code":
      return "Zoho rejected the code. Codes expire a few minutes after you create them, and each works once; generate a new one and paste it right away.";
    case "invalid_client":
    case "invalid_client_secret":
      return "Zoho didn't recognize the Client ID or Client Secret, or they belong to a different data center.";
    default:
      return `Zoho returned an error${error ? `: ${error}` : ""}.`;
  }
}

/** Trade a one-time grant code for a refresh token, then look up the mailbox it belongs to. */
export async function connect(dc: string, clientId: string, clientSecret: string, code: string) {
  const t = await token(dc, {
    grant_type: "authorization_code",
    client_id: clientId,
    client_secret: clientSecret,
    code,
  });
  if (!t.refresh_token || !t.access_token) throw new MailError(explain(t.error));
  const account = await mailbox(dc, t.access_token);
  return {
    accountId: account.accountId,
    fromAddress: account.primary,
    addresses: account.addresses,
    displayName: account.displayName,
    refreshToken: t.refresh_token,
  };
}

type ZohoAccount = {
  accountId: string;
  primaryEmailAddress?: string;
  mailboxAddress?: string;
  displayName?: string;
  type?: string;
  emailAddress?: { mailId?: string; isConfirmed?: boolean }[];
  sendMailDetails?: { fromAddress?: string }[];
};

/** Every address a Zoho account can send from: its main address first, then its aliases. */
export function addressesOf(account: ZohoAccount): string[] {
  const all = [
    account.primaryEmailAddress,
    account.mailboxAddress,
    ...(account.emailAddress ?? []).filter((e) => e.isConfirmed !== false).map((e) => e.mailId),
    ...(account.sendMailDetails ?? []).map((d) => d.fromAddress),
  ];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const a of all) {
    const address = (a ?? "").trim().toLowerCase();
    if (address.includes("@") && !seen.has(address)) {
      seen.add(address);
      out.push(address);
    }
  }
  return out;
}

async function mailbox(dc: string, access: string) {
  const res = await fetch(`${DATA_CENTERS[dc].mail}/api/accounts`, {
    headers: { Authorization: `Zoho-oauthtoken ${access}`, Accept: "application/json" },
    cache: "no-store",
  });
  const body = (await res.json().catch(() => ({}))) as { data?: ZohoAccount[] };
  const account = (body.data ?? []).find((a) => a.type !== "IMAP_ACCOUNT" && a.accountId) ?? body.data?.[0];
  const addresses = account ? addressesOf(account) : [];
  if (!res.ok || !account || addresses.length === 0) {
    throw new MailError(
      `Connected to Zoho, but couldn't read the mailbox (HTTP ${res.status}). Make sure the code was created with the scopes ${SCOPES}.`,
    );
  }
  return {
    accountId: String(account.accountId),
    primary: addresses[0],
    addresses,
    displayName: account.displayName ?? null,
  };
}

/** The addresses a connected mailbox can send from, read live from Zoho: main address, then aliases. */
export async function sendAddresses(s: Sender): Promise<string[]> {
  return (await mailbox(s.data_center, await accessToken(s))).addresses;
}

async function accessToken(s: Sender): Promise<string> {
  const t = await token(s.data_center, {
    grant_type: "refresh_token",
    client_id: s.client_id,
    client_secret: await open(s.client_secret_enc),
    refresh_token: await open(s.refresh_token_enc),
  });
  if (!t.access_token) {
    throw new MailError(`Zoho wouldn't renew access (${t.error ?? "unknown error"}). Reconnect Zoho Mail in Settings.`);
  }
  return t.access_token;
}

// ---------------------------------------------------------------- sending

export async function senderFor(username: string): Promise<Sender | null> {
  const [s] = (await sql`SELECT * FROM mail_senders WHERE username = ${username}`) as Sender[];
  return s ?? null;
}

/** The From line: the sender's name with the address when a name is set (matches from_header in the worker). */
export function fromHeader(s: Pick<Sender, "from_address" | "display_name">): string {
  const name = (s.display_name ?? "").replace(/["<>]/g, "").split(/\s+/).filter(Boolean).join(" ");
  return name ? `"${name}" <${s.from_address}>` : s.from_address;
}

/**
 * Send an email from the sender's own mailbox: plain text, or HTML when `html` is given.
 * Returns Zoho's message id if given.
 */
export async function send(
  s: Sender,
  to: string,
  subject: string,
  text: string,
  html?: string | null,
): Promise<string | null> {
  const access = await accessToken(s);
  const res = await fetch(`${DATA_CENTERS[s.data_center].mail}/api/accounts/${encodeURIComponent(s.account_id)}/messages`, {
    method: "POST",
    headers: {
      Authorization: `Zoho-oauthtoken ${access}`,
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      fromAddress: fromHeader(s),
      toAddress: to,
      subject,
      content: html || text,
      mailFormat: html ? "html" : "plaintext",
    }),
    cache: "no-store",
  });
  const body = (await res.json().catch(() => ({}))) as {
    status?: { code?: number; description?: string };
    data?: { messageId?: string | number; errorCode?: string; moreInfo?: string };
  };
  const code = body.status?.code ?? res.status;
  if (!res.ok || code >= 300) {
    const why = body.data?.moreInfo || body.data?.errorCode || body.status?.description || `HTTP ${res.status}`;
    throw new MailError(`Zoho didn't send the email: ${why}`);
  }
  return body.data?.messageId != null ? String(body.data.messageId) : null;
}
