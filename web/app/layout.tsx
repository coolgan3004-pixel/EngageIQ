import type { Metadata } from "next";
import type { ReactNode } from "react";

import { AppHeader, PlainHeader } from "@/components/AppHeader";
import { ChangePasswordForm } from "@/components/ChangePasswordForm";
import { AccessProblem, NoAccess } from "@/components/NoAccess";
import { UserProvider } from "@/components/UserContext";
import { ApiError, currentSession, getMe } from "@/lib/api";
import type { Me } from "@/lib/types";

import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: "EngageIQ - Project Intelligence",
  description: "Engagement Manager dashboard: commitment, delivery quality and resource presence across projects",
};

export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: { children: ReactNode }) {
  // The proxy already sends anonymous visitors to /signin; here we resolve the role.
  const session = await currentSession();
  let me: Me | null = null;
  let problem: string | null = null;
  let ended = false;
  if (session) {
    try {
      me = await getMe();
    } catch (err) {
      ended = err instanceof ApiError && err.status === 401;
      problem = err instanceof ApiError && (err.status === 403 || err.status === 401)
        ? err.message
        : `EngageIQ is not reachable right now (${(err as Error).message}).`;
    }
  }

  let header: ReactNode = <PlainHeader />;
  let content: ReactNode = children; // sign-in page
  if (session && problem) {
    content = <AccessProblem message={problem} signInAgain={ended} />;
  } else if (me?.must_change_password) {
    header = <PlainHeader me={me} />;
    content = <ChangePasswordForm email={me.email} forced />;
  } else if (me && !me.has_access) {
    header = <PlainHeader me={me} />;
    content = <NoAccess me={me} />;
  } else if (me) {
    header = <AppHeader me={me} />;
  }

  return (
    <html lang="en">
      <body>
        <Providers>
          <UserProvider me={me}>
            {header}
            <main className="page">{content}</main>
          </UserProvider>
        </Providers>
      </body>
    </html>
  );
}
