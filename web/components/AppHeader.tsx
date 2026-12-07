"use client";

import {
  Avatar,
  Badge,
  Button,
  Menu,
  MenuDivider,
  MenuGroupHeader,
  MenuItem,
  MenuList,
  MenuPopover,
  MenuTrigger,
  Spinner,
  Text,
  Tooltip,
} from "@fluentui/react-components";
import { ArrowSyncRegular, BoardRegular, KeyRegular, PeopleTeamRegular, SettingsRegular, SignOutRegular } from "@fluentui/react-icons";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import type { Me } from "@/lib/types";

import { hasRole, useCan } from "./UserContext";

const HEADER_STYLE = {
  background: "linear-gradient(90deg, #1b1f3b 0%, #2b3a8c 100%)",
  color: "#fff",
  padding: "10px 24px",
  display: "flex",
  alignItems: "center",
  gap: 24,
  position: "sticky" as const,
  top: 0,
  zIndex: 10,
};

function Brand() {
  return (
    <Link href="/" style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
      <Text weight="bold" size={500} style={{ color: "#fff" }}>
        EngageIQ
      </Text>
      <Text size={200} style={{ color: "#c7cdf5" }}>
        Project Intelligence
      </Text>
    </Link>
  );
}

/** Header for the sign-in and no-access screens (no navigation). */
export function PlainHeader({ me }: { me?: Me | null }) {
  return (
    <header style={HEADER_STYLE}>
      <Brand />
      <div style={{ flex: 1 }} />
      {me && <UserMenu me={me} />}
    </header>
  );
}

function UserMenu({ me }: { me: Me }) {
  const label = me.name ?? me.email;
  return (
    <Menu>
      <MenuTrigger disableButtonEnhancement>
        <Button appearance="subtle" style={{ color: "#fff" }} icon={<Avatar name={label} size={24} color="colorful" />}>
          <span style={{ maxWidth: 160, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
        </Button>
      </MenuTrigger>
      <MenuPopover>
        <MenuList>
          <MenuGroupHeader>{me.email}</MenuGroupHeader>
          <MenuItem disabled>
            {me.role_label ?? "No access yet"}
            {me.source === "local" ? " · local mode" : me.source === "bootstrap" ? " · server admin" : ""}
          </MenuItem>
          {me.source !== "local" && (
            <>
              <MenuDivider />
              {!me.must_change_password && (
                <Link href="/account">
                  <MenuItem icon={<KeyRegular />}>Change password</MenuItem>
                </Link>
              )}
              <form action="/api/auth/logout" method="post">
                <MenuItem icon={<SignOutRegular />} onClick={(e) => (e.currentTarget.closest("form") as HTMLFormElement | null)?.requestSubmit()}>
                  Sign out
                </MenuItem>
              </form>
            </>
          )}
        </MenuList>
      </MenuPopover>
    </Menu>
  );
}

export function AppHeader({ me }: { me: Me }) {
  const pathname = usePathname();
  const nav = [
    { href: "/", label: "Dashboard", icon: <BoardRegular />, show: true },
    { href: "/settings", label: "Settings", icon: <SettingsRegular />, show: hasRole(me, "manager") },
    { href: "/admin", label: "Users & access", icon: <PeopleTeamRegular />, show: hasRole(me, "admin") },
  ].filter((n) => n.show);
  return (
    <header style={HEADER_STYLE}>
      <Brand />
      <nav style={{ display: "flex", gap: 4, flex: 1 }}>
        {nav.map((n) => {
          const active = n.href === "/" ? pathname === "/" || pathname.startsWith("/projects") : pathname.startsWith(n.href);
          return (
            <Link key={n.href} href={n.href}>
              <Button
                appearance="subtle"
                icon={n.icon}
                style={{
                  color: "#fff",
                  background: active ? "rgba(255,255,255,0.16)" : "transparent",
                }}
              >
                {n.label}
                {n.href === "/admin" && me.pending_requests > 0 && (
                  <Badge size="small" color="danger" style={{ marginLeft: 6 }} title="Access requests waiting">
                    {me.pending_requests}
                  </Badge>
                )}
              </Button>
            </Link>
          );
        })}
      </nav>
      {me.source === "local" && (
        <Tooltip content="Sign-in is switched off (AUTH_MODE=local) - everyone using this dashboard is the local admin. Do not host it like this." relationship="description">
          <Badge appearance="filled" color="warning">
            Local mode
          </Badge>
        </Tooltip>
      )}
      <SyncButton />
      <UserMenu me={me} />
    </header>
  );
}

export function SyncButton({ project, appearance = "header" }: { project?: string; appearance?: "header" | "inline" }) {
  const canRefresh = useCan("manager");
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  if (!canRefresh) return null;

  async function run() {
    setBusy(true);
    setMessage(null);
    try {
      const res = await fetch(`/api/sync${project ? `?project=${encodeURIComponent(project)}` : ""}`, { method: "POST" });
      const body = (await res.json()) as { ok?: boolean; projects?: { ok: boolean }[]; detail?: string };
      if (!res.ok) throw new Error(body.detail ?? res.statusText);
      const failed = (body.projects ?? []).filter((p) => !p.ok).length;
      setMessage(failed ? `${failed} project(s) failed - see Settings` : "Refreshed");
      router.refresh();
    } catch (err) {
      setMessage(`Refresh failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  const label = project ? "Refresh project" : "Refresh all now";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      {message && (
        <Text size={200} style={{ color: appearance === "header" ? "#e6e8ff" : undefined }}>
          {message}
        </Text>
      )}
      <Tooltip content="Re-read the sprint metrics workbooks and MOMs from the active data source, then recalculate health (read-only)" relationship="description">
        <Button
          appearance={appearance === "header" ? "primary" : "secondary"}
          icon={busy ? <Spinner size="tiny" /> : <ArrowSyncRegular />}
          disabled={busy}
          onClick={run}
        >
          {busy ? "Refreshing…" : label}
        </Button>
      </Tooltip>
    </div>
  );
}
