import { NextResponse } from "next/server";

import { authConfig } from "@/lib/auth/config";
import { SESSION_COOKIE, cookieOptions } from "@/lib/auth/session";

export const dynamic = "force-dynamic";

/** Ends the EngageIQ session. */
export async function POST() {
  const cfg = authConfig();
  const response = NextResponse.redirect(`${cfg.publicUrl}/signin?signedOut=1`, 303);
  response.cookies.set(SESSION_COOKIE, "", cookieOptions(cfg, 0));
  return response;
}
