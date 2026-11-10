import type { Health, PriorityName, Rag, TrackKey } from "./types";

export const RAG_COLOR: Record<Rag, string> = {
  green: "#107c10",
  amber: "#c47f00",
  red: "#d13438",
  no_data: "#8a8886",
};

export const RAG_BG: Record<Rag, string> = {
  green: "#dff6dd",
  amber: "#fff4ce",
  red: "#fde7e9",
  no_data: "#f3f2f1",
};

export const RAG_EMOJI: Record<Rag, string> = { green: "🟢", amber: "🟡", red: "🔴", no_data: "⚪" };

export const TRACKS: TrackKey[] = ["commitment", "delivery", "resource"];

export const TRACK_LABEL: Record<TrackKey, string> = {
  commitment: "Commitment",
  delivery: "Delivery quality",
  resource: "Resource presence",
};

export const TRACK_QUESTION: Record<TrackKey, string> = {
  commitment: "Are we delivering what we committed in the sprint?",
  delivery: "Are there delivery quality concerns?",
  resource: "Do we have enough active team participation?",
};

/** Status wording per track, as defined in the EM spec. */
export const TRACK_RAG_LABEL: Record<TrackKey, Record<Rag, string>> = {
  commitment: { green: "On track", amber: "At risk", red: "Delayed", no_data: "No data" },
  delivery: { green: "Healthy", amber: "Needs attention", red: "Immediate action", no_data: "No data" },
  resource: { green: "Stable", amber: "Watch", red: "Short-staffed", no_data: "No data" },
};

export const HEALTH_LABEL: Record<Health, string> = {
  excellent: "Excellent",
  healthy: "Healthy",
  at_risk: "At risk",
  critical: "Critical",
  unknown: "Unknown",
};

export const HEALTH_RAG: Record<Health, Rag> = {
  excellent: "green",
  healthy: "green",
  at_risk: "amber",
  critical: "red",
  unknown: "no_data",
};

export const PRIORITY_COLOR: Record<PriorityName, "danger" | "warning" | "informative" | "subtle"> = {
  P1: "danger",
  P2: "warning",
  P3: "informative",
  P4: "subtle",
};

export function formatValue(value: number | string | null, unit = ""): string {
  if (value === null || value === undefined) return "—";
  const text = typeof value === "number" ? (Number.isInteger(value) ? String(value) : value.toFixed(1)) : value;
  if (!unit) return text;
  return unit === "%" || unit === "pp" ? `${text}${unit === "pp" ? " pp" : "%"}` : `${text} ${unit}`;
}

export function formatDate(iso: string | null | undefined, withYear = false): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", ...(withYear ? { year: "numeric" } : {}) });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}
