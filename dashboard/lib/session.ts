// Signed session cookies for the sign-in page. Works in the proxy and in server actions
// (Web Crypto only). Accounts come from DASHBOARD_USERS ("tim:pass,joe:pass").

export const SESSION_COOKIE = "foreman_session";
// Signed in until you sign out. Browsers cap cookies at 400 days, so the proxy renews the
// cookie on each visit; it only lapses after 400 days without opening the dashboard.
export const COOKIE_MAX_AGE = 400 * 86_400;

export const cookieOptions = {
  httpOnly: true,
  secure: process.env.NODE_ENV === "production",
  sameSite: "lax" as const,
  path: "/",
  maxAge: COOKIE_MAX_AGE,
};

const enc = new TextEncoder();

function secret(): string {
  const s = process.env.SESSION_SECRET ?? "";
  if (s.length < 32) throw new Error("SESSION_SECRET must be set (32+ characters)");
  return s;
}

function b64url(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function hmac(data: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret()), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  return b64url(new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(data))));
}

export function safeEqual(a: string, b: string): boolean {
  const len = Math.max(a.length, b.length);
  let diff = a.length ^ b.length;
  for (let i = 0; i < len; i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

export function accounts(): Map<string, string> {
  const map = new Map<string, string>();
  for (const pair of (process.env.DASHBOARD_USERS ?? "").split(",")) {
    const i = pair.indexOf(":");
    if (i > 0) map.set(pair.slice(0, i).trim().toLowerCase(), pair.slice(i + 1).trim());
  }
  return map;
}

/** The username if the password is right, else null. */
export function checkPassword(username: string, password: string): string | null {
  const user = username.trim().toLowerCase();
  const expected = accounts().get(user);
  // Compare against something even for unknown users, so timing doesn't reveal usernames.
  const ok = safeEqual(password, expected ?? "\u0000".repeat(password.length + 1));
  return ok && expected !== undefined ? user : null;
}

export async function createSession(user: string): Promise<string> {
  const payload = `${user}.${Date.now()}`; // issued-at; sessions don't expire on their own
  return `${payload}.${await hmac(payload)}`;
}

/** The signed-in username, or null if the cookie is missing or forged. Removing someone from
 * DASHBOARD_USERS, or changing SESSION_SECRET, signs them out everywhere. */
export async function readSession(token: string | undefined): Promise<string | null> {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  const [user, issued, sig] = parts;
  if (!safeEqual(sig, await hmac(`${user}.${issued}`))) return null;
  return accounts().has(user) ? user : null;
}
