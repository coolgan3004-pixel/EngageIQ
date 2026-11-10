"use client";

import { Caption1, Text, Tooltip } from "@fluentui/react-components";
import { ChevronRightRegular, PeopleRegular, PersonRegular } from "@fluentui/react-icons";
import Link from "next/link";

import { RAG_COLOR, TRACKS, formatDate } from "@/lib/format";
import type { ProjectCard as Card, SprintInfo } from "@/lib/types";

import { HealthScore, PriorityBadge, TrackTile } from "./ui";

export const CARD_METRICS = {
  commitment: ["progress", "completed", "remaining", "days_behind"],
  delivery: ["crc", "bouncebacks", "external_defects", "defect_trend"],
  resource: ["attendance", "on_leave", "permissions", "missed_standups"],
} as const;

export function SprintProgress({ sprint, rag }: { sprint: SprintInfo; rag: "green" | "amber" | "red" | "no_data" }) {
  const done = Math.min(100, sprint.done_pct);
  const testing = sprint.committed && sprint.testing ? Math.min(100 - done, (sprint.testing / sprint.committed) * 100) : 0;
  const expected = Math.min(100, sprint.expected_pct);
  return (
    <Tooltip
      relationship="description"
      content={`${sprint.done ?? 0} of ${sprint.committed ?? "?"} pts done (${sprint.done_pct}%), ${sprint.testing ?? 0} pts in testing; plan expects ${sprint.expected_pct}% by day ${sprint.day ?? "?"}`}
    >
      <div style={{ position: "relative", height: 10, background: "#ececec", borderRadius: 5, overflow: "visible", margin: "6px 0 2px" }}>
        <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${done}%`, background: RAG_COLOR[rag], borderRadius: 5 }} />
        <div
          style={{
            position: "absolute",
            left: `${done}%`,
            top: 0,
            bottom: 0,
            width: `${testing}%`,
            background: RAG_COLOR[rag],
            opacity: 0.35,
          }}
        />
        <div style={{ position: "absolute", left: `calc(${expected}% - 1px)`, top: -3, bottom: -3, width: 2, background: "#1b1f3b" }} />
      </div>
    </Tooltip>
  );
}

export function ProjectCardView({ card }: { card: Card }) {
  const critical = card.health === "critical";
  const sprint = card.sprint;
  const commitment = card.tracks.commitment;
  const failing = card.sources.filter((s) => s.kind !== "jira" && (s.state === "error" || s.state === "unavailable"));
  return (
    <div
      className={`panel${critical ? " critical-pulse" : ""}`}
      style={{
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 10,
        borderColor: critical ? RAG_COLOR.red : card.health === "at_risk" ? "#f2c661" : "#e1e1e1",
        borderWidth: critical ? 2 : 1,
      }}
    >
      <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <Link href={`/projects/${encodeURIComponent(card.code)}`}>
            <Text size={500} weight="semibold" style={{ display: "block" }}>
              {card.name}
            </Text>
          </Link>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 12px", marginTop: 2 }}>
            <Caption1 className="muted" style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <PersonRegular /> {card.delivery_manager ?? "DM not set"}
            </Caption1>
            <Caption1 className="muted" style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <PeopleRegular /> {card.team_size ?? "?"} in team
            </Caption1>
          </div>
          {sprint ? (
            <div style={{ marginTop: 6 }}>
              <Caption1>
                <b>{sprint.name}</b>
                <span className="muted">
                  {" "}
                  · day {sprint.day ?? "?"}/{sprint.total_days ?? "?"} · ends {formatDate(sprint.end)}
                </span>
              </Caption1>
              <SprintProgress sprint={sprint} rag={commitment?.status ?? "no_data"} />
            </div>
          ) : (
            <Caption1 className="muted">No active sprint found</Caption1>
          )}
        </div>
        <HealthScore health={card.health} score={card.health_score} />
      </div>

      {card.reasons.length > 0 && card.health !== "excellent" && (
        <div style={{ background: critical ? "#fde7e9" : "#fff8e6", borderRadius: 6, padding: "6px 10px", fontSize: 12 }}>
          {card.reasons.slice(0, 2).map((r) => (
            <div key={r}>• {r}</div>
          ))}
        </div>
      )}

      <div className="three-col" style={{ gap: 8 }}>
        {TRACKS.map((t) => (
          <TrackTile key={t} track={card.tracks[t]} metricKeys={[...CARD_METRICS[t]]} />
        ))}
      </div>

      {card.alerts.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          {card.alerts.slice(0, 3).map((a) => (
            <div key={a.id} style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
              <PriorityBadge priority={a.priority} />
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={a.title}>
                {a.title}
              </span>
            </div>
          ))}
        </div>
      )}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "auto" }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          {failing.map((s) => (
            <Tooltip key={s.kind} content={s.message} relationship="description">
              <Caption1 style={{ color: RAG_COLOR.red }}>⚠ {s.kind.replace("_", " ")}</Caption1>
            </Tooltip>
          ))}
        </div>
        <Link href={`/projects/${encodeURIComponent(card.code)}`}>
          <Caption1 style={{ color: "#2b3a8c", display: "flex", alignItems: "center", gap: 2, fontWeight: 600 }}>
            Drill down <ChevronRightRegular />
          </Caption1>
        </Link>
      </div>
    </div>
  );
}
