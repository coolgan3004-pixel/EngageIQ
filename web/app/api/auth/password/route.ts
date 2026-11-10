import { NextResponse } from "next/server";

import { apiFetch, currentSession } from "@/lib/api";
import { authConfig, sameOrigin } from "@/lib/auth/config";
import { SESSION_COOKIE, cookieOptions, seal } from "@/lib/auth/session";

export const dynamic = "force-dynamic";

/** The signed-in person changes their own password; this session stays open (others are signed out). */
export async function POST(request: Request) {
  const cfg = authConfig();
  if (cfg.mode !== "password") return NextResponse.json({ detail: "Sign-in is switched off (local mode)." }, { status: 404 });
  if (!sameOrigin(request, cfg)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  const session = await currentSession();
  if (!session) return NextResponse.json({ detail: "Your session has expired - sign in again." }, { status: 401 });
  const body = (await request.json().catch(() => ({}))) as { currentPassword?: unknown; newPassword?: unknown };
  if (typeof body.currentPassword !== "string" || typeof body.newPassword !== "string") {
    return NextResponse.json({ detail: "Enter your current and new password." }, { status: 422 });
  }
  try {
    const res = await apiFetch("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password: body.currentPassword, new_password: body.newPassword }),
    });
    const result = (await res.json().catch(() => ({}))) as { session_since?: number; detail?: string };
    if (!res.ok || typeof result.session_since !== "number") {
      return NextResponse.json({ detail: result.detail ?? "The password could not be changed." }, { status: res.ok ? 500 : res.status });
    }
    const maxAge = cfg.sessionHours * 3600;
    const response = NextResponse.json({ ok: true });
    const renewed = { email: session.email, name: session.name, since: result.session_since };
    response.cookies.set(SESSION_COOKIE, await seal(renewed, cfg.sessionSecret, maxAge), cookieOptions(cfg, maxAge));
    return response;
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
