"use client";

import {
  Button,
  Caption1,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  Spinner,
  Text,
} from "@fluentui/react-components";
import { LockClosedRegular, MailRegular } from "@fluentui/react-icons";
import { useState, type FormEvent } from "react";

export async function postJson(path: string, body: unknown): Promise<Record<string, unknown>> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const json = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) throw new Error(typeof json.detail === "string" ? json.detail : `Request failed (${res.status})`);
  return json;
}

export function SignInForm({ returnTo, notice, domains, problems }: {
  returnTo: string;
  notice: string | null;
  domains: string[];
  problems: string[];
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function signIn(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await postJson("/api/auth/login", { email: email.trim(), password, returnTo });
      window.location.assign(typeof result.redirect === "string" ? result.redirect : "/");
    } catch (err) {
      setError((err as Error).message);
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <div className="panel" style={{ maxWidth: 420, margin: "80px auto", padding: 32 }}>
      <div style={{ textAlign: "center", marginBottom: 20 }}>
        <Text size={700} weight="bold" style={{ display: "block" }}>
          EngageIQ
        </Text>
        <Caption1 className="muted">Project intelligence for engagement managers</Caption1>
      </div>

      {problems.length > 0 && (
        <MessageBar intent="warning" layout="multiline" style={{ marginBottom: 16 }}>
          <MessageBarBody>
            <MessageBarTitle>Server configuration incomplete</MessageBarTitle>
            {problems.map((p) => (
              <div key={p}>• {p}</div>
            ))}
          </MessageBarBody>
        </MessageBar>
      )}
      {notice && !error && (
        <MessageBar intent="info" layout="multiline" style={{ marginBottom: 16 }}>
          <MessageBarBody>{notice}</MessageBarBody>
        </MessageBar>
      )}
      {error && (
        <MessageBar intent="error" layout="multiline" style={{ marginBottom: 16 }}>
          <MessageBarBody>{error}</MessageBarBody>
        </MessageBar>
      )}

      <form onSubmit={signIn} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <Field label="Work e-mail">
          <Input
            type="email"
            name="username"
            autoComplete="username"
            autoFocus
            required
            value={email}
            onChange={(_, d) => setEmail(d.value)}
            contentBefore={<MailRegular />}
            placeholder={`firstname.lastname@${domains[0] ?? "company.com"}`}
          />
        </Field>
        <Field label="Password">
          <Input
            type="password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(_, d) => setPassword(d.value)}
            contentBefore={<LockClosedRegular />}
          />
        </Field>
        <Button type="submit" appearance="primary" size="large" disabled={busy || !email.includes("@") || !password || problems.length > 0}
          icon={busy ? <Spinner size="tiny" /> : undefined}>
          Sign in
        </Button>
      </form>

      <Caption1 className="muted" style={{ display: "block", marginTop: 20, textAlign: "center" }}>
        Accounts are created by your EngageIQ admin. Forgot your password? Ask the admin to reset it.
      </Caption1>
    </div>
  );
}
