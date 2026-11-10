"use client";

import { Button, Caption1, MessageBar, MessageBarBody, Spinner, Text, Textarea } from "@fluentui/react-components";
import { LockClosedRegular, SignOutRegular } from "@fluentui/react-icons";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";
import type { Me } from "@/lib/types";

export function NoAccess({ me }: { me: Me }) {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function request() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/access-request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note: note.trim() || null }),
      });
      if (!res.ok) throw new Error(((await res.json().catch(() => ({}))) as { detail?: string }).detail ?? res.statusText);
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel" style={{ maxWidth: 560, margin: "60px auto", textAlign: "center", padding: 32 }}>
      <LockClosedRegular fontSize={40} color="#2b3a8c" />
      <Text size={600} weight="bold" style={{ display: "block", margin: "8px 0" }}>
        You don&apos;t have access yet
      </Text>
      <Text style={{ display: "block", marginBottom: 16 }}>
        You are signed in as <b>{me.name ?? me.email}</b> ({me.email}). An EngageIQ admin has to give you access.
      </Text>
      {me.pending_request ? (
        <MessageBar intent="info" style={{ textAlign: "left" }}>
          <MessageBarBody>
            Access requested {formatDateTime(me.pending_request.requested_at)}. You can use EngageIQ as soon as an admin approves it -
            just reload this page.
          </MessageBarBody>
        </MessageBar>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8, textAlign: "left" }}>
          <Textarea
            placeholder="Optional: why you need access (e.g. Delivery Manager for MSB)"
            value={note}
            onChange={(_, d) => setNote(d.value)}
            maxLength={500}
          />
          <Button appearance="primary" onClick={request} disabled={busy} icon={busy ? <Spinner size="tiny" /> : undefined}>
            Request access
          </Button>
        </div>
      )}
      {error && (
        <MessageBar intent="error" style={{ marginTop: 8, textAlign: "left" }}>
          <MessageBarBody>{error}</MessageBarBody>
        </MessageBar>
      )}
      <form action="/api/auth/logout" method="post" style={{ marginTop: 16 }}>
        <Button type="submit" appearance="subtle" icon={<SignOutRegular />}>
          Sign in with a different account
        </Button>
      </form>
      <Caption1 className="muted">Only {me.allowed_domains.map((d) => `@${d}`).join(", ")} accounts can be given access.</Caption1>
    </div>
  );
}

export function AccessProblem({ message, signInAgain = false }: { message: string; signInAgain?: boolean }) {
  return (
    <div className="panel" style={{ maxWidth: 560, margin: "60px auto", textAlign: "center", padding: 32 }}>
      <LockClosedRegular fontSize={40} color="#d13438" />
      <Text size={600} weight="bold" style={{ display: "block", margin: "8px 0" }}>
        {signInAgain ? "Please sign in again" : "Can't open EngageIQ"}
      </Text>
      <Text style={{ display: "block", marginBottom: 16 }}>{message}</Text>
      <form action="/api/auth/logout" method="post">
        <Button type="submit" appearance="primary" icon={<SignOutRegular />}>
          {signInAgain ? "Sign in" : "Sign in with a different account"}
        </Button>
      </form>
    </div>
  );
}
