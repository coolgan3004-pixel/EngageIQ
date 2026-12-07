import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";
import { authConfig, clientIp, configProblems, sameOrigin } from "@/lib/auth/config";

export const dynamic = "force-dynamic";

/** Someone without an account asks for access from the sign-in page, choosing the password they will use. */
export async function POST(request: Request) {
  const cfg = authConfig();
  if (cfg.mode !== "password") return NextResponse.json({ detail: "Sign-in is switched off (local mode)." }, { status: 404 });
  if (!sameOrigin(request, cfg)) return NextResponse.json({ detail: "Invalid request origin." }, { status: 403 });
  if (configProblems(cfg).length) return NextResponse.json({ detail: "Sign-in is not configured on the server." }, { status: 503 });
  const body = (await request.json().catch(() => ({}))) as { email?: unknown; password?: unknown; name?: unknown; note?: unknown };
  if (typeof body.email !== "string" || body.email.length > 254 || typeof body.password !== "string" || body.password.length > 128) {
    return NextResponse.json({ detail: "Enter your work e-mail and a password." }, { status: 422 });
  }
  const text = (v: unknown, max: number) => (typeof v === "string" && v.trim() ? v.trim().slice(0, max) : null);
  try {
    const res = await apiFetch("/api/access-requests/public", {
      method: "POST",
      body: JSON.stringify({
        email: body.email.trim(),
        password: body.password,
        name: text(body.name, 200),
        note: text(body.note, 500),
      }),
      headers: { "X-Client-IP": clientIp(request) },
    });
    const result = (await res.json().catch(() => ({}))) as { detail?: unknown };
    if (!res.ok) {
      return NextResponse.json({ detail: typeof result.detail === "string" ? result.detail : "Request failed." }, { status: res.status });
    }
    return NextResponse.json({ status: "received" });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
