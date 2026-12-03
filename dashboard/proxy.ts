// Every page and the CSV export need a signed-in session; anyone else goes to /login.
import { NextResponse, type NextRequest } from "next/server";
import { cookieOptions, readSession, SESSION_COOKIE } from "@/lib/session";

const PUBLIC = new Set(["/login"]);

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (PUBLIC.has(pathname)) return NextResponse.next();
  const token = request.cookies.get(SESSION_COOKIE)?.value;
  const user = await readSession(token);
  if (!user) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = pathname === "/" ? "" : `?next=${encodeURIComponent(pathname + search)}`;
    return NextResponse.redirect(url);
  }
  const headers = new Headers(request.headers);
  headers.set("x-foreman-user", user);
  const res = NextResponse.next({ request: { headers } });
  res.cookies.set(SESSION_COOKIE, token!, cookieOptions); // renew, so it never lapses while used
  return res;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg).*)"],
};
