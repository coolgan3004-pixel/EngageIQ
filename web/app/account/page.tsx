import { redirect } from "next/navigation";

import { ChangePasswordForm } from "@/components/ChangePasswordForm";
import { currentSession } from "@/lib/api";
import { authConfig } from "@/lib/auth/config";

export const dynamic = "force-dynamic";

export default async function AccountPage() {
  const session = await currentSession();
  if (!session || authConfig().mode === "local") redirect("/");
  return <ChangePasswordForm email={session.email} />;
}
