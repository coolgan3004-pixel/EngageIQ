import { redirect } from "next/navigation";

import { SignInForm } from "@/components/SignInForm";
import { currentSession } from "@/lib/api";
import { authConfig, configProblems } from "@/lib/auth/config";
import { safeReturnTo } from "@/lib/auth/session";

export const dynamic = "force-dynamic";

export default async function SignInPage({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const params = await searchParams;
  const returnTo = safeReturnTo(params.returnTo);
  const cfg = authConfig();
  if (cfg.mode === "local" || (await currentSession())) redirect(returnTo);
  return (
    <SignInForm
      returnTo={returnTo}
      notice={params.signedOut === "1" ? "You have signed out." : null}
      domains={cfg.allowedDomains}
      problems={configProblems(cfg)}
    />
  );
}
