import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";

/** Proxies the status change to the backend so the API key stays on the server. */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) return NextResponse.json({ detail: "Invalid problem id" }, { status: 400 });
  try {
    const res = await apiFetch(`/api/problems/${id}/status`, { method: "POST", body: await request.text() });
    return new NextResponse(await res.text(), { status: res.status, headers: { "Content-Type": "application/json" } });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
