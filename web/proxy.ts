import { NextResponse, type NextRequest } from "next/server";

import { authConfig } from "@/lib/auth/config";
import { SESSION_COOKIE, sessionFromCookie } from "@/lib/auth/session";

const PUBLIC = ["/signin", "/api/auth/"];

/** Every page and dashboard API route requires a signed-in session (Next.js 16 "proxy", formerly middleware). */
export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (PUBLIC.some((p) => pathname === p || pathname.startsWith(p))) return NextResponse.next();
  const cfg = authConfig();
  const session = await sessionFromCookie(request.cookies.get(SESSION_COOKIE)?.value, cfg);
  if (session) return NextResponse.next();
  if (pathname.startsWith("/api/")) {
    return NextResponse.json({ detail: "Your session has expired - sign in again." }, { status: 401 });
  }
  const target = new URL(`${cfg.publicUrl}/signin`);
  target.searchParams.set("returnTo", `${pathname}${search}`);
  return NextResponse.redirect(target);
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|robots.txt).*)"],
};
