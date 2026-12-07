"use client";

import {
  Badge,
  Button,
  Caption1,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  Select,
  Spinner,
  Switch,
  Text,
  Tooltip,
} from "@fluentui/react-components";
import {
  CheckmarkRegular,
  CopyRegular,
  DeleteRegular,
  DismissRegular,
  KeyResetRegular,
  PersonAddRegular,
} from "@fluentui/react-icons";
import { useState } from "react";

import { formatDateTime } from "@/lib/format";
import type { AdminAccess, AdminUser, RoleName } from "@/lib/types";

import { useMe } from "./UserContext";

const ROLE_HELP: Record<RoleName, string> = {
  admin: "Everything, plus users & access, data source (folder / ZIP) and settings",
  manager: "All projects; acknowledge / escalate / resolve alerts; refresh data; view settings",
  viewer: "Read-only dashboard",
};

const ACTION_LABEL: Record<string, string> = {
  access_granted: "granted access",
  access_updated: "changed access",
  access_removed: "removed access",
  access_requested: "requested access",
  access_denied: "denied request",
  password_reset: "issued a temporary password to",
  password_changed: "changed their own password",
  password_set: "set the admin password from server settings for",
};
const NO_TARGET = new Set(["access_requested", "password_changed"]);

function PasswordBadge({ u }: { u: AdminUser }) {
  if (u.locked_until) {
    return (
      <Tooltip relationship="description" content="Too many wrong passwords. Unlocks by itself, or reset the password.">
        <Badge appearance="tint" color="danger">Locked until {formatDateTime(u.locked_until)}</Badge>
      </Tooltip>
    );
  }
  if (u.password === "temporary") {
    return (
      <Tooltip relationship="description" content="They have not signed in with the temporary password yet (they must choose their own at first sign-in).">
        <Badge appearance="tint" color="warning">Temporary</Badge>
      </Tooltip>
    );
  }
  if (u.password === "none") {
    return (
      <Tooltip relationship="description" content="No password yet - use Reset password to issue a temporary one.">
        <Badge appearance="tint" color="informative">Not set</Badge>
      </Tooltip>
    );
  }
  return <Badge appearance="tint" color="success">Set</Badge>;
}

export function AdminView({ initial }: { initial: AdminAccess }) {
  const me = useMe();
  const [data, setData] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<RoleName>("viewer");
  const [approveRole, setApproveRole] = useState<Record<number, RoleName>>({});
  const [temporary, setTemporary] = useState<AdminAccess["temporary_password"]>(null);
  const [copied, setCopied] = useState(false);

  async function call(key: string, method: string, path: string, body: unknown, done: string) {
    setBusy(key);
    setError(null);
    setNotice(null);
    setTemporary(null);
    setCopied(false);
    try {
      const res = await fetch(`/api/admin/${path}`, {
        method,
        headers: body === undefined ? undefined : { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const json = (await res.json().catch(() => ({}))) as AdminAccess & { detail?: unknown };
      if (!res.ok) throw new Error(typeof json.detail === "string" ? json.detail : res.statusText);
      setData(json);
      setNotice(done);
      setTemporary(json.temporary_password ?? null);
      return true;
    } catch (err) {
      setError((err as Error).message);
      return false;
    } finally {
      setBusy(null);
    }
  }

  const addUser = async () => {
    if (await call("add", "POST", "users", { email: email.trim(), role }, `${email.trim()} can now sign in as ${role}.`)) setEmail("");
  };
  const update = (u: AdminUser, change: { role?: RoleName; active?: boolean }, done: string) =>
    call(`u${u.id}`, "PATCH", `users/${u.id}`, change, done);
  const resetPassword = (u: AdminUser) =>
    window.confirm(`Issue a new temporary password for ${u.email}? Their current password stops working and they are signed out.`) &&
    call(`u${u.id}`, "POST", `users/${u.id}/reset-password`, undefined, `New temporary password issued for ${u.email}.`);
  const copyTemporary = async () => {
    if (!temporary) return;
    await navigator.clipboard.writeText(temporary.password).then(() => setCopied(true), () => setCopied(false));
  };
  const remove = (u: AdminUser) =>
    window.confirm(`Remove ${u.email}'s access to EngageIQ?`) &&
    call(`u${u.id}`, "DELETE", `users/${u.id}`, undefined, `${u.email} no longer has access.`);

  const domains = data.allowed_domains.map((d) => `@${d}`).join(", ");
  const roleOptions = data.roles.map((r) => (
    <option key={r.value} value={r.value}>
      {r.label}
    </option>
  ));

  return (
    <>
      <Text size={700} weight="bold" style={{ display: "block", marginBottom: 4 }}>
        Users &amp; access
      </Text>
      <Caption1 className="muted">
        People sign in with their work e-mail ({domains}) and a password. New people request access on the sign-in page with
        their own password; approve or deny them below and pick their role (any role, including Admin, can be changed later).
        When you add someone yourself you get a temporary password to send them; they choose their own at first sign-in.
      </Caption1>

      {(error || notice) && (
        <MessageBar intent={error ? "error" : "success"} style={{ marginTop: 12 }}>
          <MessageBarBody>{error ?? notice}</MessageBarBody>
        </MessageBar>
      )}

      {temporary && (
        <div className="panel" style={{ marginTop: 12, borderLeft: "4px solid #2b3a8c" }}>
          <Text weight="semibold" style={{ display: "block" }}>
            Temporary password for {temporary.email}
          </Text>
          <div style={{ display: "flex", alignItems: "center", gap: 12, margin: "8px 0" }}>
            <code style={{ fontSize: 22, letterSpacing: 2, padding: "4px 12px", background: "#f0f2ff", borderRadius: 4 }}>
              {temporary.password}
            </code>
            <Button icon={<CopyRegular />} onClick={copyTemporary}>
              {copied ? "Copied" : "Copy"}
            </Button>
            <Button appearance="subtle" icon={<DismissRegular />} onClick={() => setTemporary(null)}>
              Done
            </Button>
          </div>
          <Caption1 className="muted">
            Send it to them privately together with the dashboard address. It is shown only this once and they must replace it with
            their own password when they first sign in.
          </Caption1>
        </div>
      )}

      {data.requests.length > 0 && (
        <div className="panel" style={{ marginTop: 16, borderLeft: "4px solid #c47f00" }}>
          <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
            Access requests ({data.requests.length})
          </Text>
          <table className="simple">
            <thead>
              <tr>
                <th>Person</th>
                <th>Requested</th>
                <th>Note</th>
                <th style={{ width: 360 }}>Decision</th>
              </tr>
            </thead>
            <tbody>
              {data.requests.map((r) => (
                <tr key={r.id}>
                  <td>
                    <b>{r.display_name ?? r.email}</b>
                    <div className="muted">{r.email}</div>
                  </td>
                  <td>{formatDateTime(r.requested_at)}</td>
                  <td>{r.note ?? "—"}</td>
                  <td>
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      <Select
                        size="small"
                        value={approveRole[r.id] ?? "viewer"}
                        onChange={(_, d) => setApproveRole({ ...approveRole, [r.id]: d.value as RoleName })}
                      >
                        {roleOptions}
                      </Select>
                      <Button
                        size="small"
                        appearance="primary"
                        icon={busy === `r${r.id}` ? <Spinner size="tiny" /> : <CheckmarkRegular />}
                        disabled={busy !== null}
                        onClick={() =>
                          call(`r${r.id}`, "POST", `access-requests/${r.id}/approve`, { role: approveRole[r.id] ?? "viewer" },
                            `${r.email} approved - they can now sign in with the password they chose.`)
                        }
                      >
                        Approve
                      </Button>
                      <Button
                        size="small"
                        icon={<DismissRegular />}
                        disabled={busy !== null}
                        onClick={() => call(`r${r.id}`, "POST", `access-requests/${r.id}/deny`, {}, `${r.email}'s request was denied.`)}
                      >
                        Deny
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="panel" style={{ marginTop: 16 }}>
        <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
          Give someone access
        </Text>
        <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="Work e-mail" hint={`Must be an ${domains} account`} style={{ minWidth: 320, flex: 1 }}>
            <Input type="email" value={email} onChange={(_, d) => setEmail(d.value)} placeholder={`firstname.lastname${data.allowed_domains[0] ? "@" + data.allowed_domains[0] : ""}`} />
          </Field>
          <Field label="Role" hint={ROLE_HELP[role]} style={{ minWidth: 260 }}>
            <Select value={role} onChange={(_, d) => setRole(d.value as RoleName)}>
              {roleOptions}
            </Select>
          </Field>
          <Button
            appearance="primary"
            icon={busy === "add" ? <Spinner size="tiny" /> : <PersonAddRegular />}
            disabled={!email.includes("@") || busy !== null}
            onClick={addUser}
            style={{ marginBottom: 22 }}
          >
            Add
          </Button>
        </div>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
          People with access ({data.users.filter((u) => u.active).length})
        </Text>
        <table className="simple">
          <thead>
            <tr>
              <th>Person</th>
              <th style={{ width: 230 }}>Role</th>
              <th>Active</th>
              <th>Password</th>
              <th>Last sign-in</th>
              <th>Added</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.users.map((u) => {
              const self = u.email === me?.email;
              const locked = u.source === "bootstrap" || self;
              return (
                <tr key={u.email} className={u.active ? undefined : "muted"}>
                  <td>
                    <b>{u.display_name ?? u.email}</b>
                    {self && <Badge size="small" appearance="tint" style={{ marginLeft: 6 }}>you</Badge>}
                    <div className="muted">{u.email}</div>
                  </td>
                  <td>
                    {locked ? (
                      <Tooltip
                        relationship="description"
                        content={u.source === "bootstrap" ? "Admin configured on the server (ENGAGEIQ_ADMIN_EMAILS) - cannot be changed here; its password is reset by re-deploying." : "You cannot change your own access - use Change password in your menu for your password."}
                      >
                        <Badge appearance="filled" color={u.role === "admin" ? "brand" : "informative"}>
                          {u.role_label}
                          {u.source === "bootstrap" ? " (server)" : ""}
                        </Badge>
                      </Tooltip>
                    ) : (
                      <Select
                        size="small"
                        value={u.role}
                        disabled={busy !== null}
                        onChange={(_, d) => update(u, { role: d.value as RoleName }, `${u.email} is now ${d.value}.`)}
                      >
                        {roleOptions}
                      </Select>
                    )}
                  </td>
                  <td>
                    <Switch
                      checked={u.active}
                      disabled={locked || busy !== null}
                      onChange={(_, d) => update(u, { active: d.checked }, `${u.email} ${d.checked ? "enabled" : "disabled"}.`)}
                    />
                  </td>
                  <td>
                    <PasswordBadge u={u} />
                  </td>
                  <td>{u.last_login_at ? formatDateTime(u.last_login_at) : "never"}</td>
                  <td>
                    {u.source === "bootstrap" ? "server config" : formatDateTime(u.created_at)}
                    {u.created_by && u.source !== "bootstrap" && <div className="muted">by {u.created_by}</div>}
                  </td>
                  <td>
                    {!locked && (
                      <div style={{ display: "flex", gap: 4 }}>
                        <Button size="small" appearance="subtle" icon={<KeyResetRegular />} disabled={busy !== null} onClick={() => resetPassword(u)}>
                          Reset password
                        </Button>
                        <Button size="small" appearance="subtle" icon={<DeleteRegular />} disabled={busy !== null} onClick={() => remove(u)}>
                          Remove
                        </Button>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 10 }}>
          {data.roles.map((r) => (
            <Caption1 key={r.value} className="muted">
              <b>{r.label}:</b> {ROLE_HELP[r.value]}
            </Caption1>
          ))}
        </div>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
          Access history
        </Text>
        {data.audit.length === 0 ? (
          <Caption1 className="muted">No access changes yet.</Caption1>
        ) : (
          <table className="simple">
            <tbody>
              {data.audit.map((a, i) => (
                <tr key={i}>
                  <td style={{ width: 140 }}>{formatDateTime(a.at)}</td>
                  <td>
                    <b>{a.actor}</b> {ACTION_LABEL[a.action] ?? a.action} {!NO_TARGET.has(a.action) && <b>{a.target}</b>}
                    {a.detail && <span className="muted"> · {a.detail}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
