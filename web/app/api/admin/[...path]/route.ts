import { NextResponse } from "next/server";

import { apiFetch } from "@/lib/api";

type Ctx = { params: Promise<{ path: string[] }> };

/** Proxies admin calls (users & access) to the API with the signed-in admin's identity. */
async function forward(request: Request, { params }: Ctx, method: string) {
  const { path } = await params;
  if (!path.length || !path.every((p) => /^[A-Za-z0-9-]+$/.test(p))) {
    return NextResponse.json({ detail: "Invalid path" }, { status: 400 });
  }
  try {
    const body = method === "GET" || method === "DELETE" ? undefined : await request.text();
    const res = await apiFetch(`/api/admin/${path.join("/")}`, { method, body });
    return new NextResponse(await res.text(), { status: res.status, headers: { "Content-Type": "application/json" } });
  } catch (err) {
    return NextResponse.json({ detail: (err as Error).message }, { status: 503 });
  }
}

export const GET = (r: Request, c: Ctx) => forward(r, c, "GET");
export const POST = (r: Request, c: Ctx) => forward(r, c, "POST");
export const PATCH = (r: Request, c: Ctx) => forward(r, c, "PATCH");
export const DELETE = (r: Request, c: Ctx) => forward(r, c, "DELETE");
