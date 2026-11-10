"use client";

import { Body1, Button, Caption1, Dropdown, MessageBar, MessageBarBody, Option, SearchBox, Text } from "@fluentui/react-components";
import Link from "next/link";
import { useMemo, useState } from "react";

import { HEALTH_RAG, RAG_COLOR, TRACKS, TRACK_LABEL, formatDateTime } from "@/lib/format";
import type { Health, Portfolio, ProjectCard, TrackKey } from "@/lib/types";

import { ActionCenter } from "./ActionCenter";
import { PortfolioTrendChart } from "./charts";
import { ProjectCardView } from "./ProjectCard";
import { Kpi } from "./ui";
import { useCan } from "./UserContext";

type Filter = { kind: "all" } | { kind: "health"; value: Health } | { kind: "track"; value: TrackKey };
type Sort = "attention" | "score_desc" | "name";

const SORTS: { value: Sort; label: string }[] = [
  { value: "attention", label: "Needs attention first" },
  { value: "score_desc", label: "Healthiest first" },
  { value: "name", label: "Name" },
];

function matches(card: ProjectCard, filter: Filter, query: string): boolean {
  if (query && !`${card.name} ${card.code} ${card.delivery_manager ?? ""}`.toLowerCase().includes(query.toLowerCase())) return false;
  if (filter.kind === "health") return card.health === filter.value;
  if (filter.kind === "track") return card.tracks[filter.value]?.status === "red";
  return true;
}

export function PortfolioView({ data }: { data: Portfolio }) {
  const canManage = useCan("manager");
  const isAdmin = useCan("admin");
  const [filter, setFilter] = useState<Filter>({ kind: "all" });
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("attention");
  const k = data.kpis;

  const cards = useMemo(() => {
    const list = data.projects.filter((c) => matches(c, filter, query));
    const score = (c: ProjectCard) => c.health_score ?? 101;
    if (sort === "attention") list.sort((a, b) => score(a) - score(b));
    if (sort === "score_desc") list.sort((a, b) => score(b) - score(a));
    if (sort === "name") list.sort((a, b) => a.name.localeCompare(b.name));
    return list;
  }, [data.projects, filter, query, sort]);

  const isActive = (f: Filter) => JSON.stringify(f) === JSON.stringify(filter);
  const toggle = (f: Filter) => setFilter(isActive(f) ? { kind: "all" } : f);
  const failing = data.projects.filter((p) =>
    p.sources.some((s) => s.kind !== "jira" && (s.state === "error" || s.state === "unavailable")));
  const ds = data.data_source;
  const sourceText = ds.mode === "upload"
    ? `uploaded ZIP ${ds.label ?? ""}${ds.uploaded_at ? ` (${formatDateTime(ds.uploaded_at)})` : ""}`
    : "OneDrive folder";

  if (data.projects.length === 0) {
    return (
      <div className="panel" style={{ maxWidth: 720, margin: "40px auto", textAlign: "center" }}>
        <Text size={600} weight="bold" style={{ display: "block", marginBottom: 8 }}>
          No projects yet
        </Text>
        <Body1 className="muted" style={{ display: "block", marginBottom: 16 }}>
          {isAdmin
            ? "Choose the OneDrive folder that contains one sub-folder per project, or upload a ZIP of it, and EngageIQ will analyse every project's sprint metrics."
            : "No projects have been loaded yet. An EngageIQ admin needs to choose the data source."}
        </Body1>
        {isAdmin && (
          <Link href="/settings">
            <Button appearance="primary">Choose data source</Button>
          </Link>
        )}
      </div>
    );
  }

  return (
    <>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
        <div>
          <Text size={700} weight="bold" style={{ display: "block" }}>
            Portfolio overview{data.projects[0]?.account ? ` - ${data.projects[0].account} account` : ""}
          </Text>
          <Caption1 className="muted">
            {k.projects} projects · last refreshed {formatDateTime(data.last_sync_at)} · read-only from{" "}
            {canManage ? (
              <Link href="/settings" style={{ textDecoration: "underline" }} title={ds.label ?? undefined}>
                {sourceText}
              </Link>
            ) : (
              sourceText
            )}
            {data.simulated_date ? " · SIMULATED DATE" : ""}
          </Caption1>
        </div>
      </div>

      {failing.length > 0 && (
        <MessageBar intent="warning" style={{ marginBottom: 12 }}>
          <MessageBarBody>
            Some sources could not be read for: {failing.map((p) => p.name).join(", ")}. Their health may be incomplete.
          </MessageBarBody>
        </MessageBar>
      )}

      <div className="grid-kpi">
        <Kpi label="Projects" value={k.projects} onClick={() => setFilter({ kind: "all" })} active={filter.kind === "all"} />
        <Kpi label="Critical" value={k.critical} rag="red" onClick={() => toggle({ kind: "health", value: "critical" })} active={isActive({ kind: "health", value: "critical" })} />
        <Kpi label="At risk" value={k.at_risk} rag="amber" onClick={() => toggle({ kind: "health", value: "at_risk" })} active={isActive({ kind: "health", value: "at_risk" })} />
        <Kpi label="Healthy" value={k.healthy} rag="green" onClick={() => toggle({ kind: "health", value: "healthy" })} active={isActive({ kind: "health", value: "healthy" })} />
        <Kpi label="Excellent" value={k.excellent} rag="green" onClick={() => toggle({ kind: "health", value: "excellent" })} active={isActive({ kind: "health", value: "excellent" })} />
        <Kpi label="P1 / P2 alerts" value={`${k.open_p1} / ${k.open_p2}`} rag={k.open_p1 ? "red" : k.open_p2 ? "amber" : "green"} hint={`${k.follow_ups} follow-up(s) due`} />
      </div>

      <ActionCenter data={data.action_center} asOf={data.as_of} />

      <div className="section-title">
        <Text size={600} weight="bold">
          Projects{" "}
          <Caption1 className="muted">
            ({cards.length} shown
            {filter.kind === "health" && ` · ${filter.value.replace("_", " ")}`}
            {filter.kind === "track" && ` · red on ${TRACK_LABEL[filter.value].toLowerCase()}`})
          </Caption1>
        </Text>
        <div style={{ display: "flex", gap: 8 }}>
          <SearchBox placeholder="Search project or DM" value={query} onChange={(_, d) => setQuery(d.value)} />
          <Dropdown
            value={SORTS.find((s) => s.value === sort)?.label}
            selectedOptions={[sort]}
            onOptionSelect={(_, d) => setSort(d.optionValue as Sort)}
            style={{ minWidth: 200 }}
          >
            {SORTS.map((s) => (
              <Option key={s.value} value={s.value}>
                {s.label}
              </Option>
            ))}
          </Dropdown>
        </div>
      </div>

      <div className="two-col" style={{ marginBottom: 16, gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)" }}>
        <div className="panel">
          <Text weight="semibold" style={{ display: "block", marginBottom: 8 }}>
            Projects red per track
          </Text>
          {TRACKS.map((t) => {
            const red = k.red_tracks[t] ?? 0;
            const f: Filter = { kind: "track", value: t };
            return (
              <div
                key={t}
                role="button"
                onClick={() => toggle(f)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  padding: "8px 6px",
                  cursor: "pointer",
                  borderRadius: 6,
                  background: isActive(f) ? "#fde7e9" : undefined,
                }}
              >
                <span style={{ width: 130 }}>{TRACK_LABEL[t]}</span>
                <div style={{ flex: 1, height: 10, background: "#ececec", borderRadius: 5 }}>
                  <div style={{ width: `${(red / Math.max(1, k.projects)) * 100}%`, height: "100%", background: RAG_COLOR.red, borderRadius: 5 }} />
                </div>
                <b style={{ width: 28, textAlign: "right", color: red ? RAG_COLOR.red : RAG_COLOR.green }}>{red}</b>
              </div>
            );
          })}
          <Caption1 className="muted">Click a track (or a KPI tile above) to filter the cards below.</Caption1>
        </div>
        <div className="panel">
          <Text weight="semibold">Portfolio health trend (avg score)</Text>
          <PortfolioTrendChart data={data.trend} />
        </div>
      </div>
      <div className="grid-cards">
        {cards.map((c) => (
          <ProjectCardView key={c.code} card={c} />
        ))}
      </div>
      {cards.length === 0 && (
        <div className="panel muted" style={{ textAlign: "center" }}>
          No projects match this filter.
        </div>
      )}
      <div style={{ marginTop: 16, display: "flex", gap: 16, flexWrap: "wrap" }}>
        {(["excellent", "healthy", "at_risk", "critical"] as Health[]).map((h) => (
          <Caption1 key={h} className="muted" style={{ display: "flex", alignItems: "center", gap: 4 }}>
            <span className="dot" style={{ background: RAG_COLOR[HEALTH_RAG[h]] }} /> {h.replace("_", " ")}
          </Caption1>
        ))}
        <Caption1 className="muted">Health = 40% commitment · 35% delivery · 25% resource presence. Bar marker = where the sprint plan expects you to be today.</Caption1>
      </div>
    </>
  );
}
