import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";
import { authConfig, clientIp, configProblems, sameOrigin } from "@/lib/auth/config";
import { SESSION_COOKIE, cookieOptions, safeReturnTo, seal } from "@/lib/auth/session";

export const dynamic = "force-dynamic";

/** Sign-in: the API checks e-mail + password; on success we open an encrypted session cookie. */
export async function POST(request: Request) {
  const cfg = authConfig();
  if (cfg.mode !== "password") return NextResponse.json({ detail: "Sign-in is switched off (local mode)." }, { status: 404 });
  if (!sameOrigin(request, cfg)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  if (configProblems(cfg).length) return NextResponse.json({ detail: "Sign-in is not configured on the server." }, { status: 503 });
  const body = (await request.json().catch(() => ({}))) as { email?: unknown; password?: unknown; returnTo?: unknown };
  if (typeof body.email !== "string" || typeof body.password !== "string" || body.email.length > 254 || body.password.length > 256) {
    return NextResponse.json({ detail: "Enter your e-mail and password." }, { status: 422 });
  }
  try {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: body.email, password: body.password }),
      headers: { "X-Client-IP": clientIp(request) },
    });
    const result = (await res.json().catch(() => ({}))) as {
      email?: string;
      name?: string | null;
      session_since?: number;
      detail?: string;
    };
    if (!res.ok || !result.email) {
      return NextResponse.json({ detail: result.detail ?? "Sign-in failed." }, { status: res.ok ? 500 : res.status });
    }
    const maxAge = cfg.sessionHours * 3600;
    const response = NextResponse.json({ redirect: safeReturnTo(typeof body.returnTo === "string" ? body.returnTo : null) });
    const session = { email: result.email, name: result.name ?? null, since: result.session_since ?? 0 };
    response.cookies.set(SESSION_COOKIE, await seal(session, cfg.sessionSecret, maxAge), cookieOptions(cfg, maxAge));
    return response;
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
