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
  Tab,
  TabList,
  Text,
  Textarea,
  type InputProps,
} from "@fluentui/react-components";
import {
  CheckmarkCircleFilled,
  CircleRegular,
  EyeOffRegular,
  EyeRegular,
  LockClosedRegular,
  MailRegular,
  PeopleTeamRegular,
  PersonRegular,
  ShieldCheckmarkRegular,
  TargetArrowRegular,
} from "@fluentui/react-icons";
import { useState, type FormEvent, type KeyboardEvent } from "react";

export async function postJson(path: string, body: unknown): Promise<Record<string, unknown>> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const json = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) throw new Error(typeof json.detail === "string" ? json.detail : `Request failed (${res.status})`);
  return json;
}

const TRACKS = [
  { icon: <TargetArrowRegular />, title: "Commitment", text: "Are sprints delivering what was committed?" },
  { icon: <ShieldCheckmarkRegular />, title: "Delivery", text: "Review comments, bouncebacks and client defects." },
  { icon: <PeopleTeamRegular />, title: "Resource presence", text: "Attendance, leave and missed standups." },
];

function PasswordInput({ capsWarning = true, ...props }: InputProps & { capsWarning?: boolean }) {
  const [visible, setVisible] = useState(false);
  const [caps, setCaps] = useState(false);
  const checkCaps = (e: KeyboardEvent<HTMLInputElement>) => setCaps(e.getModifierState?.("CapsLock") ?? false);
  return (
    <>
      <Input
        {...props}
        type={visible ? "text" : "password"}
        contentBefore={<LockClosedRegular />}
        onKeyUp={checkCaps}
        onKeyDown={checkCaps}
        onBlur={() => setCaps(false)}
        contentAfter={
          <Button
            type="button"
            appearance="transparent"
            size="small"
            icon={visible ? <EyeOffRegular /> : <EyeRegular />}
            aria-label={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
          />
        }
      />
      {capsWarning && caps && <Caption1 style={{ color: "#bc4b09", marginTop: 4, display: "block" }}>Caps Lock is on</Caption1>}
    </>
  );
}

function Check({ ok, children }: { ok: boolean; children: string }) {
  return (
    <div className={`signin-check${ok ? " ok" : ""}`}>
      {ok ? <CheckmarkCircleFilled /> : <CircleRegular />}
      <span>{children}</span>
    </div>
  );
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
  const [view, setView] = useState<"signin" | "request" | "sent">("signin");
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [repeat, setRepeat] = useState("");

  const domain = email.trim().toLowerCase().split("@")[1] ?? "";
  const emailComplete = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim());
  const domainOk = domains.length === 0 || domains.includes(domain);
  const emailProblem = emailComplete && !domainOk ? `Use your ${domains.map((d) => "@" + d).join(" or ")} address.` : undefined;
  const longEnough = newPassword.length >= 10;
  const mixed = /[A-Za-z]/.test(newPassword) && /\d/.test(newPassword);
  const matches = newPassword.length > 0 && newPassword === repeat;
  const disabled = problems.length > 0;

  function show(next: "signin" | "request") {
    setView(next);
    setError(null);
  }

  async function requestAccess(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/auth/request-access", { email: email.trim(), password: newPassword, name: name.trim(), note: note.trim() });
      setNewPassword("");
      setRepeat("");
      setView("sent");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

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

  const emailField = (autoComplete: string) => (
    <Field label="Work e-mail" validationState={emailProblem ? "error" : undefined} validationMessage={emailProblem}>
      <Input
        type="email"
        name="username"
        autoComplete={autoComplete}
        autoFocus
        required
        value={email}
        onChange={(_, d) => setEmail(d.value)}
        contentBefore={<MailRegular />}
        placeholder={`firstname.lastname@${domains[0] ?? "company.com"}`}
      />
    </Field>
  );

  return (
    <div className="signin-shell">
      <aside className="signin-brand">
        <div>
          <div className="signin-logo">EngageIQ</div>
          <p className="signin-tagline">One morning view across every active project.</p>
          {TRACKS.map((t, i) => (
            <div key={t.title} className="signin-track" style={{ animationDelay: `${0.15 + i * 0.12}s` }}>
              <span className="signin-track-icon">{t.icon}</span>
              <div>
                <Text weight="semibold" style={{ color: "#fff", display: "block" }}>{t.title}</Text>
                <Caption1 style={{ color: "rgba(255,255,255,0.75)" }}>{t.text}</Caption1>
              </div>
            </div>
          ))}
        </div>
        <Caption1 style={{ color: "rgba(255,255,255,0.6)" }}>Read-only and rule-based - every alert shows its evidence.</Caption1>
      </aside>

      <section className="signin-card">
        {view !== "sent" && (
          <TabList
            selectedValue={view}
            onTabSelect={(_, d) => show(d.value as "signin" | "request")}
            style={{ marginBottom: 20 }}
          >
            <Tab value="signin">Sign in</Tab>
            <Tab value="request">Request access</Tab>
          </TabList>
        )}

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
        {notice && !error && view === "signin" && (
          <MessageBar intent="info" layout="multiline" style={{ marginBottom: 16 }}>
            <MessageBarBody>{notice}</MessageBarBody>
          </MessageBar>
        )}
        {error && (
          <MessageBar key={error} intent="error" layout="multiline" className="signin-shake" style={{ marginBottom: 16 }}>
            <MessageBarBody>{error}</MessageBarBody>
          </MessageBar>
        )}

        <div key={view} className="signin-fade">
          {view === "signin" && (
            <form onSubmit={signIn} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <Text size={600} weight="semibold" style={{ display: "block" }}>Welcome back</Text>
                <Caption1 className="muted">Sign in with your work e-mail and password.</Caption1>
              </div>
              {emailField("username")}
              <Field label="Password">
                <PasswordInput name="password" autoComplete="current-password" required value={password}
                  onChange={(_, d) => setPassword(d.value)} />
              </Field>
              <Button type="submit" appearance="primary" size="large"
                disabled={busy || !emailComplete || !domainOk || !password || disabled}
                icon={busy ? <Spinner size="tiny" /> : undefined}>
                {busy ? "Signing in..." : "Sign in"}
              </Button>
              <Caption1 className="muted" style={{ textAlign: "center" }}>
                New here?{" "}
                <button type="button" className="signin-link" onClick={() => show("request")}>Request access</button>
                {" "}· Forgot your password? Ask an admin to reset it.
              </Caption1>
            </form>
          )}

          {view === "request" && (
            <form onSubmit={requestAccess} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <Text size={600} weight="semibold" style={{ display: "block" }}>Request access</Text>
                <Caption1 className="muted">Choose your password now - you can sign in as soon as an admin approves.</Caption1>
              </div>
              {emailField("email")}
              <Field label="Your name">
                <Input autoComplete="name" value={name} onChange={(_, d) => setName(d.value)} contentBefore={<PersonRegular />} maxLength={200} />
              </Field>
              <Field label="Choose a password">
                <PasswordInput autoComplete="new-password" required value={newPassword}
                  onChange={(_, d) => setNewPassword(d.value)} maxLength={128} />
              </Field>
              <Field label="Repeat password">
                <PasswordInput autoComplete="new-password" required value={repeat} capsWarning={false}
                  onChange={(_, d) => setRepeat(d.value)} maxLength={128} />
              </Field>
              <div className="signin-checks">
                <Check ok={longEnough}>At least 10 characters</Check>
                <Check ok={mixed}>Letters and numbers</Check>
                <Check ok={matches}>Passwords match</Check>
              </div>
              <Field label="Why do you need access? (optional)">
                <Textarea value={note} onChange={(_, d) => setNote(d.value)} maxLength={500} placeholder="e.g. Delivery Manager for MSB" />
              </Field>
              <Button type="submit" appearance="primary" size="large"
                disabled={busy || !emailComplete || !domainOk || !longEnough || !mixed || !matches || disabled}
                icon={busy ? <Spinner size="tiny" /> : undefined}>
                {busy ? "Sending..." : "Request access"}
              </Button>
            </form>
          )}

          {view === "sent" && (
            <div style={{ textAlign: "center", padding: "24px 0" }}>
              <CheckmarkCircleFilled className="signin-success-icon" />
              <Text size={600} weight="semibold" style={{ display: "block", margin: "12px 0 8px" }}>Request sent</Text>
              <Text as="p" className="muted" style={{ margin: "0 0 24px" }}>
                Your request for <b>{email.trim()}</b> is waiting for an admin&apos;s approval. Once it is approved, sign in with
                this e-mail and the password you just chose.
              </Text>
              <Button appearance="primary" size="large" onClick={() => show("signin")}>
                Back to sign in
              </Button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
