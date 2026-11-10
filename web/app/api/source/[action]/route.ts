import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";

export const maxDuration = 600;

const ACTIONS = new Set(["check", "onedrive", "activate", "upload"]);

/** Proxies data-source changes (folder check/switch, ZIP upload, activate) with the server-side API key. */
export async function POST(request: Request, { params }: { params: Promise<{ action: string }> }) {
  const { action } = await params;
  if (!ACTIONS.has(action)) return NextResponse.json({ detail: "Unknown action" }, { status: 404 });
  try {
    const init: RequestInit & { duplex?: "half" } =
      action === "upload"
        ? {
            method: "POST",
            body: request.body,
            duplex: "half", // stream the ZIP straight through instead of buffering it
            headers: { "Content-Type": request.headers.get("content-type") ?? "application/octet-stream" },
          }
        : { method: "POST", body: await request.text() };
    const res = await apiFetch(`/api/source/${action}`, init);
    return new NextResponse(await res.text(), { status: res.status, headers: { "Content-Type": "application/json" } });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
