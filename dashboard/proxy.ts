// Login for Tim and Joe only: HTTP Basic auth against DASHBOARD_USERS ("tim:pass,joe:pass").
// Runs before every route, including the CSV export.
import { NextResponse, type NextRequest } from "next/server";

function users(): Map<string, string> {
  const map = new Map<string, string>();
  for (const pair of (process.env.DASHBOARD_USERS ?? "").split(",")) {
    const i = pair.indexOf(":");
    if (i > 0) map.set(pair.slice(0, i).trim().toLowerCase(), pair.slice(i + 1).trim());
  }
  return map;
}

function safeEqual(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    diff |= (a.charCodeAt(i % (a.length || 1)) || 0) ^ (b.charCodeAt(i % (b.length || 1)) || 0);
  }
  return diff === 0;
}

function unauthorized() {
  return new NextResponse("Login required", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="Foreman", charset="UTF-8"' },
  });
}

export function proxy(request: NextRequest) {
  const allowed = users();
  if (allowed.size === 0) return new NextResponse("DASHBOARD_USERS is not configured", { status: 503 });
  const header = request.headers.get("authorization") ?? "";
  if (!header.startsWith("Basic ")) return unauthorized();
  let decoded = "";
  try {
    decoded = atob(header.slice(6));
  } catch {
    return unauthorized();
  }
  const i = decoded.indexOf(":");
  const user = decoded.slice(0, i).trim().toLowerCase();
  const pass = decoded.slice(i + 1);
  const expected = allowed.get(user);
  if (i < 0 || expected === undefined || !safeEqual(pass, expected)) return unauthorized();
  const headers = new Headers(request.headers);
  headers.set("x-foreman-user", user);
  return NextResponse.next({ request: { headers } });
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
