import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";

export const maxDuration = 300;

/** Triggers a read-only refresh of one project (?project=CODE) or the whole portfolio. */
export async function POST(request: Request) {
  const project = new URL(request.url).searchParams.get("project");
  const query = project ? `?project=${encodeURIComponent(project)}` : "";
  try {
    const res = await apiFetch(`/api/sync${query}`, { method: "POST" });
    return new NextResponse(await res.text(), { status: res.status, headers: { "Content-Type": "application/json" } });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}
