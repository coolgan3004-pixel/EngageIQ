"use client";

import { Button, Caption1, Field, Input, MessageBar, MessageBarBody, Spinner, Text } from "@fluentui/react-components";
import { KeyRegular, SignOutRegular } from "@fluentui/react-icons";
import { useState, type FormEvent } from "react";

import { postJson } from "./SignInForm";

const MIN_LENGTH = 10;

function policyProblem(password: string): string | null {
  if (password.length < MIN_LENGTH) return `At least ${MIN_LENGTH} characters`;
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) return "At least one letter and one number";
  return null;
}

/** Change your own password. ``forced``: first sign-in with a temporary password (nothing else is available). */
export function ChangePasswordForm({ email, forced = false }: { email: string; forced?: boolean }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const problem = next ? policyProblem(next) : null;
  const mismatch = repeat.length > 0 && repeat !== next;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/auth/password", { currentPassword: current, newPassword: next });
      if (forced) {
        window.location.assign("/");
        return;
      }
      setDone(true);
      setCurrent("");
      setNext("");
      setRepeat("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel" style={{ maxWidth: 440, margin: forced ? "60px auto" : "24px 0", padding: 32 }}>
      <KeyRegular fontSize={32} color="#2b3a8c" />
      <Text size={600} weight="bold" style={{ display: "block", margin: "6px 0" }}>
        {forced ? "Choose your own password" : "Change password"}
      </Text>
      <Caption1 className="muted" style={{ display: "block", marginBottom: 16 }}>
        {forced
          ? `You signed in as ${email} with a temporary password from your admin. Choose a new password to continue.`
          : `Signed in as ${email}. Changing the password signs you out on other devices.`}
      </Caption1>
      {error && (
        <MessageBar intent="error" style={{ marginBottom: 12 }}>
          <MessageBarBody>{error}</MessageBarBody>
        </MessageBar>
      )}
      {done && (
        <MessageBar intent="success" style={{ marginBottom: 12 }}>
          <MessageBarBody>Your password was changed.</MessageBarBody>
        </MessageBar>
      )}
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
        <Field label={forced ? "Temporary password" : "Current password"}>
          <Input type="password" autoComplete="current-password" required value={current} onChange={(_, d) => setCurrent(d.value)} />
        </Field>
        <Field
          label="New password"
          validationState={problem ? "warning" : "none"}
          validationMessage={problem ?? `At least ${MIN_LENGTH} characters with letters and numbers - a short sentence works well.`}
        >
          <Input type="password" autoComplete="new-password" required value={next} onChange={(_, d) => setNext(d.value)} />
        </Field>
        <Field label="Repeat new password" validationState={mismatch ? "error" : "none"} validationMessage={mismatch ? "Doesn't match" : undefined}>
          <Input type="password" autoComplete="new-password" required value={repeat} onChange={(_, d) => setRepeat(d.value)} />
        </Field>
        <Button type="submit" appearance="primary" disabled={busy || !current || !!problem || !next || repeat !== next}
          icon={busy ? <Spinner size="tiny" /> : undefined}>
          {forced ? "Save and continue" : "Change password"}
        </Button>
      </form>
      {forced && (
        <form action="/api/auth/logout" method="post" style={{ marginTop: 12, textAlign: "center" }}>
          <Button type="submit" appearance="subtle" icon={<SignOutRegular />}>
            Sign out
          </Button>
        </form>
      )}
    </div>
  );
}
