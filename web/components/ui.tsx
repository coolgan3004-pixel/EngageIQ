"use client";

import { Badge, Text, Tooltip } from "@fluentui/react-components";
import type { CSSProperties, ReactNode } from "react";

import { HEALTH_LABEL, HEALTH_RAG, PRIORITY_COLOR, RAG_BG, RAG_COLOR, RAG_EMOJI, TRACK_LABEL, TRACK_RAG_LABEL, formatValue } from "@/lib/format";
import type { Health, Metric, PriorityName, Rag, TrackScore } from "@/lib/types";

export function RagDot({ rag, size = 10 }: { rag: Rag; size?: number }) {
  return <span className="dot" style={{ background: RAG_COLOR[rag], width: size, height: size }} />;
}

export function HealthScore({ health, score, size = 64 }: { health: Health; score: number | null; size?: number }) {
  const rag = HEALTH_RAG[health];
  const pct = score === null ? 0 : Math.max(0, Math.min(100, score));
  const ring = `conic-gradient(${RAG_COLOR[rag]} ${pct * 3.6}deg, #e8e8e8 0deg)`;
  return (
    <Tooltip content={`Health score ${score ?? "n/a"} - ${HEALTH_LABEL[health]} (40% commitment · 35% delivery · 25% resource)`} relationship="description">
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 2 }}>
        <div style={{ width: size, height: size, borderRadius: "50%", background: ring, display: "grid", placeItems: "center" }}>
          <div
            style={{
              width: size - 12,
              height: size - 12,
              borderRadius: "50%",
              background: "#fff",
              display: "grid",
              placeItems: "center",
              fontWeight: 700,
              fontSize: size / 3.4,
              color: RAG_COLOR[rag],
            }}
          >
            {score === null ? "–" : Math.round(score)}
          </div>
        </div>
        <Text size={100} weight="semibold" style={{ color: RAG_COLOR[rag], textTransform: "uppercase" }}>
          {HEALTH_LABEL[health]}
        </Text>
      </div>
    </Tooltip>
  );
}

export function HealthPill({ health }: { health: Health }) {
  const rag = HEALTH_RAG[health];
  return (
    <span
      style={{
        background: RAG_BG[rag],
        color: RAG_COLOR[rag],
        borderRadius: 12,
        padding: "2px 10px",
        fontSize: 12,
        fontWeight: 600,
        whiteSpace: "nowrap",
      }}
    >
      {RAG_EMOJI[rag]} {HEALTH_LABEL[health]}
    </span>
  );
}

export function TrackStatusPill({ track }: { track: TrackScore }) {
  return (
    <span
      style={{
        background: RAG_BG[track.status],
        color: RAG_COLOR[track.status],
        borderRadius: 12,
        padding: "1px 8px",
        fontSize: 11,
        fontWeight: 600,
        whiteSpace: "nowrap",
      }}
    >
      {TRACK_RAG_LABEL[track.track][track.status]}
    </span>
  );
}

export function PriorityBadge({ priority }: { priority: PriorityName }) {
  return (
    <Badge appearance="filled" color={PRIORITY_COLOR[priority]} size="small">
      {priority}
    </Badge>
  );
}

export function MetricLine({ metric, compact = false }: { metric: Metric; compact?: boolean }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: compact ? 12 : 13, lineHeight: 1.6 }}>
      {metric.status !== "no_data" ? <RagDot rag={metric.status} size={7} /> : <span style={{ width: 7 }} />}
      <span className="muted" style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={metric.hint ?? metric.label}>
        {metric.label}
      </span>
      <span style={{ fontWeight: 600, color: metric.status === "red" ? RAG_COLOR.red : undefined }}>
        {formatValue(metric.value, metric.unit)}
      </span>
    </div>
  );
}

export function TrackTile({ track, metricKeys, footer }: { track: TrackScore | undefined; metricKeys?: string[]; footer?: ReactNode }) {
  if (!track) return null;
  const metrics = metricKeys ? metricKeys.map((k) => track.metrics.find((m) => m.key === k)).filter((m): m is Metric => !!m) : track.metrics;
  const style: CSSProperties = {
    borderTop: `3px solid ${RAG_COLOR[track.status]}`,
    background: track.status === "red" ? "#fff8f8" : "#fff",
    borderRadius: 6,
    padding: "8px 10px",
    border: "1px solid #ececec",
    borderTopWidth: 3,
    borderTopColor: RAG_COLOR[track.status],
    minWidth: 0,
  };
  return (
    <div style={style}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4, marginBottom: 4 }}>
        <Text size={200} weight="semibold">
          {TRACK_LABEL[track.track]}
        </Text>
        <TrackStatusPill track={track} />
      </div>
      {metrics.map((m) => (
        <MetricLine key={m.key} metric={m} compact />
      ))}
      {footer}
    </div>
  );
}

export function Kpi({ label, value, rag, hint, onClick, active }: { label: string; value: ReactNode; rag?: Rag; hint?: string; onClick?: () => void; active?: boolean }) {
  return (
    <div
      className="panel"
      onClick={onClick}
      role={onClick ? "button" : undefined}
      style={{
        padding: "12px 14px",
        cursor: onClick ? "pointer" : "default",
        borderLeft: `4px solid ${rag ? RAG_COLOR[rag] : "#2b3a8c"}`,
        outline: active ? `2px solid ${rag ? RAG_COLOR[rag] : "#2b3a8c"}` : undefined,
      }}
    >
      <div style={{ fontSize: 26, fontWeight: 700, color: rag ? RAG_COLOR[rag] : "#1b1f3b" }}>{value}</div>
      <Text size={200} className="muted">
        {label}
      </Text>
      {hint && (
        <div>
          <Text size={100} className="muted">
            {hint}
          </Text>
        </div>
      )}
    </div>
  );
}
