import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";

/** A signed-in person without access asks an admin for it. */
export async function POST(request: Request) {
  try {
    const res = await apiFetch("/api/access-requests", { method: "POST", body: await request.text() });
    return new NextResponse(await res.text(), { status: res.status, headers: { "Content-Type": "application/json" } });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
