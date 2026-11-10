"use client";

import {
  Badge,
  Button,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Field,
  Input,
  Menu,
  MenuItem,
  MenuList,
  MenuPopover,
  MenuTrigger,
  MessageBar,
  Textarea,
} from "@fluentui/react-components";
import { CheckmarkRegular, ChevronDownRegular } from "@fluentui/react-icons";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { Problem, ProblemStatus } from "@/lib/types";

import { useCan } from "./UserContext";

const ACTIONS: { status: ProblemStatus; label: string; hint: string }[] = [
  { status: "acknowledged", label: "Acknowledge", hint: "I have seen this and own it" },
  { status: "contacted", label: "Contacted owner", hint: "Spoke to the lead / DM" },
  { status: "escalated", label: "Escalate", hint: "Raised with client / leadership" },
  { status: "deferred", label: "Defer…", hint: "Hide until a date (needs a reason)" },
  { status: "resolved", label: "Resolve", hint: "Closes it; re-opens if detected again" },
];

function addDays(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

export function ProblemActions({ problem, size = "small" }: { problem: Pick<Problem, "id" | "status" | "title">; size?: "small" | "medium" }) {
  const canAct = useCan("manager");
  const router = useRouter();
  const [pending, setPending] = useState<ProblemStatus | null>(null);
  const [note, setNote] = useState("");
  const [followUp, setFollowUp] = useState(addDays(1));
  const [deferUntil, setDeferUntil] = useState(addDays(3));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!canAct) {
    return problem.status === "open" ? null : (
      <Badge appearance="outline" size="small">
        {problem.status}
      </Badge>
    );
  }

  async function submit(status: ProblemStatus) {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string | null> = { status, note: note.trim() || null };
      if (status === "contacted" || status === "escalated") body.follow_up_on = followUp || null;
      if (status === "deferred") body.defer_until = deferUntil || null;
      const res = await fetch(`/api/problems/${problem.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const detail = ((await res.json().catch(() => ({}))) as { detail?: unknown }).detail;
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail ?? res.statusText));
      }
      setPending(null);
      setNote("");
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button size={size} appearance="secondary" icon={<ChevronDownRegular />} iconPosition="after">
            {problem.status === "open" ? "Act" : problem.status}
          </Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            {ACTIONS.filter((a) => a.status !== problem.status).map((a) => (
              <MenuItem
                key={a.status}
                secondaryContent={a.hint}
                icon={a.status === "resolved" ? <CheckmarkRegular /> : undefined}
                onClick={() => {
                  setError(null);
                  setPending(a.status);
                }}
              >
                {a.label}
              </MenuItem>
            ))}
          </MenuList>
        </MenuPopover>
      </Menu>
      <Dialog open={pending !== null} onOpenChange={(_, d) => !d.open && setPending(null)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{ACTIONS.find((a) => a.status === pending)?.label.replace("…", "")}</DialogTitle>
            <DialogContent style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="muted" style={{ fontSize: 13 }}>
                {problem.title}
              </div>
              <Field label={pending === "deferred" ? "Reason (required)" : "Note (optional)"}>
                <Textarea value={note} onChange={(_, d) => setNote(d.value)} resize="vertical" />
              </Field>
              {(pending === "contacted" || pending === "escalated") && (
                <Field label="Follow up on">
                  <Input type="date" value={followUp} onChange={(_, d) => setFollowUp(d.value)} />
                </Field>
              )}
              {pending === "deferred" && (
                <Field label="Resurface on (required)">
                  <Input type="date" value={deferUntil} onChange={(_, d) => setDeferUntil(d.value)} />
                </Field>
              )}
              {error && <MessageBar intent="error">{error}</MessageBar>}
            </DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={() => setPending(null)}>
                Cancel
              </Button>
              <Button
                appearance="primary"
                disabled={busy || (pending === "deferred" && (!note.trim() || !deferUntil))}
                onClick={() => pending && submit(pending)}
              >
                {busy ? "Saving…" : "Save"}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}
