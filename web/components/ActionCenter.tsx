"use client";

import { Button, Caption1, Text, Tooltip } from "@fluentui/react-components";
import { AlertUrgentRegular, CalendarClockRegular, PeopleTeamRegular, ShieldErrorRegular, TargetArrowRegular } from "@fluentui/react-icons";
import Link from "next/link";
import { useState, type ReactNode } from "react";

import { HEALTH_RAG, RAG_COLOR, RAG_EMOJI, TRACK_LABEL, formatDate } from "@/lib/format";
import type { ActionCenterData, Problem, TrackKey } from "@/lib/types";

import { ProblemActions } from "./ProblemActions";
import { PriorityBadge } from "./ui";

const TRACK_ICON: Record<TrackKey, ReactNode> = {
  resource: <PeopleTeamRegular />,
  delivery: <ShieldErrorRegular />,
  commitment: <TargetArrowRegular />,
};

/** Resource and delivery first: commitment gaps are usually symptoms of those two. */
const CONCERN_ORDER: TrackKey[] = ["resource", "delivery", "commitment"];

function groupByProject(problems: Problem[]): { code: string; name: string; problems: Problem[] }[] {
  const groups = new Map<string, { code: string; name: string; problems: Problem[] }>();
  for (const p of problems) {
    const g = groups.get(p.project) ?? { code: p.project, name: p.project_name ?? p.project, problems: [] };
    g.problems.push(p);
    groups.set(p.project, g);
  }
  return [...groups.values()].sort((a, b) => a.problems[0].priority.localeCompare(b.problems[0].priority));
}

export function ProblemRow({ problem, showProject = false }: { problem: Problem; showProject?: boolean }) {
  return (
    <div style={{ display: "flex", gap: 8, alignItems: "flex-start", padding: "4px 0" }}>
      <PriorityBadge priority={problem.priority} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <Tooltip
          relationship="description"
          content={
            <div style={{ maxWidth: 360 }}>
              <div>{problem.detail}</div>
              <div style={{ marginTop: 6 }}>
                <b>Do:</b> {problem.recommended_action}
              </div>
            </div>
          }
        >
          <Text size={300} style={{ display: "block" }}>
            {showProject && <b>{problem.project_name ?? problem.project}: </b>}
            {problem.title}
            {problem.worsened && <span style={{ color: RAG_COLOR.red, fontWeight: 600 }}> ▲ worse</span>}
          </Text>
        </Tooltip>
        <Caption1 className="muted">
          {problem.contact ? `Talk to ${problem.contact} · ` : ""}
          {problem.days_open > 0 ? `open ${problem.days_open}d` : "new today"}
          {problem.overdue ? " · overdue" : ""}
          {problem.status !== "open" ? ` · ${problem.status}` : ""}
        </Caption1>
      </div>
      <ProblemActions problem={problem} />
    </div>
  );
}

function ConcernColumn({ track, problems }: { track: TrackKey; problems: Problem[] }) {
  const [expanded, setExpanded] = useState(false);
  const groups = groupByProject(problems);
  const shown = expanded ? groups : groups.slice(0, 4);
  const p1 = problems.filter((p) => p.priority === "P1").length;
  return (
    <div className="panel" style={{ borderTop: `3px solid ${p1 ? RAG_COLOR.red : problems.length ? RAG_COLOR.amber : RAG_COLOR.green}` }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
        {TRACK_ICON[track]}
        <Text weight="semibold" size={400}>
          {TRACK_LABEL[track]} concerns
        </Text>
        <Caption1 className="muted" style={{ marginLeft: "auto" }}>
          {problems.length} item(s) · {groups.length} project(s)
        </Caption1>
      </div>
      {groups.length === 0 && <Caption1 className="muted">{RAG_EMOJI.green} Nothing needs you here today.</Caption1>}
      {shown.map((g) => (
        <div key={g.code} style={{ borderTop: "1px solid #f0f0f0", padding: "6px 0" }}>
          <Link href={`/projects/${encodeURIComponent(g.code)}`}>
            <Text weight="semibold" size={300}>
              {g.problems.some((p) => p.priority === "P1") ? RAG_EMOJI.red : RAG_EMOJI.amber} {g.name}
            </Text>
          </Link>
          {g.problems.map((p) => (
            <ProblemRow key={p.id} problem={p} />
          ))}
        </div>
      ))}
      {groups.length > 4 && (
        <Button appearance="transparent" size="small" onClick={() => setExpanded((e) => !e)}>
          {expanded ? "Show less" : `Show ${groups.length - 4} more project(s)`}
        </Button>
      )}
    </div>
  );
}

export function ActionCenter({ data, asOf }: { data: ActionCenterData; asOf: string }) {
  return (
    <section>
      <div className="section-title">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <AlertUrgentRegular fontSize={24} color={RAG_COLOR.red} />
          <Text size={600} weight="bold">
            Today&apos;s Action Center
          </Text>
          <Caption1 className="muted">What should I focus on today? · {formatDate(asOf, true)}</Caption1>
        </div>
        <Caption1 className="muted">
          {data.total} open item(s) need attention · {data.critical_projects.length} project(s) critical or with P1 alerts
        </Caption1>
      </div>

      {data.critical_projects.length > 0 && (
        <div className="panel" style={{ borderLeft: `5px solid ${RAG_COLOR.red}`, marginBottom: 12 }}>
          <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
            Projects that need you first
          </Text>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))", gap: 12 }}>
            {data.critical_projects.map((c) => (
              <Link key={c.code} href={`/projects/${encodeURIComponent(c.code)}`}>
                <div style={{ background: "#fff8f8", border: "1px solid #f3c7c9", borderRadius: 6, padding: "8px 12px", height: "100%" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <Text weight="semibold">
                      {RAG_EMOJI[HEALTH_RAG[c.health]]} {c.name}
                    </Text>
                    <Text weight="bold" style={{ color: RAG_COLOR[HEALTH_RAG[c.health]] }}>
                      {c.health_score === null ? "–" : Math.round(c.health_score)}
                    </Text>
                  </div>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 13 }}>
                    {c.points.map((pt) => (
                      <li key={pt}>{pt}</li>
                    ))}
                  </ul>
                </div>
              </Link>
            ))}
          </div>
        </div>
      )}

      <div className="three-col" style={{ gap: 12 }}>
        {CONCERN_ORDER.map((t) => (
          <ConcernColumn key={t} track={t} problems={data.concerns[t] ?? []} />
        ))}
      </div>

      {data.follow_ups.length > 0 && (
        <div className="panel" style={{ marginTop: 12, borderLeft: "5px solid #2b3a8c" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
            <CalendarClockRegular />
            <Text weight="semibold" size={400}>
              Follow-ups due
            </Text>
          </div>
          {data.follow_ups.map((p) => (
            <ProblemRow key={p.id} problem={p} showProject />
          ))}
        </div>
      )}
    </section>
  );
}
