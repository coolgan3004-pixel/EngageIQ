"use client";

import { Badge, Caption1, Tab, TabList, Text, Tooltip } from "@fluentui/react-components";
import { ArrowLeftRegular } from "@fluentui/react-icons";
import Link from "next/link";
import { useState } from "react";

import { RAG_BG, RAG_COLOR, TRACKS, TRACK_LABEL, TRACK_QUESTION, formatDate, formatDateTime } from "@/lib/format";
import type { AttendanceCell, PersonSprintRow, Problem, ProjectDetail, TrackScore } from "@/lib/types";

import { ProblemRow } from "./ActionCenter";
import { SyncButton } from "./AppHeader";
import { DeliveryQualityChart, HealthTrendChart, SprintCommitmentChart } from "./charts";
import { SprintProgress } from "./ProjectCard";
import { HealthScore, MetricLine, PriorityBadge, TrackStatusPill } from "./ui";

type TabKey = "overview" | "sprint" | "delivery" | "team" | "alerts" | "sources";

const CELL: Record<AttendanceCell, { bg: string; label: string; text: string }> = {
  present: { bg: "#9fd89f", label: "Present", text: "" },
  partial: { bg: "#fde300", label: "Half-day / permission", text: "½" },
  leave: { bg: "#f1707b", label: "On leave", text: "L" },
  absent: { bg: "#d13438", label: "Absent", text: "A" },
  missed: { bg: "#f7b189", label: "Missed standup", text: "M" },
  uncertain: { bg: "#c8c6c4", label: "Uncertain", text: "?" },
  none: { bg: "#f3f2f1", label: "Not mentioned", text: "" },
};

const STATE_RAG: Record<string, string> = {
  done: RAG_COLOR.green,
  in_testing: "#2b88d8",
  in_review: "#8764b8",
  in_progress: RAG_COLOR.amber,
  not_started: "#8a8886",
};

const STATE_LABEL: [string, string][] = [
  ["not_started", "To do"],
  ["in_progress", "In progress"],
  ["in_review", "In review"],
  ["in_testing", "In testing"],
  ["done", "Done"],
];

function PeopleStatus({ people }: { people: PersonSprintRow[] }) {
  if (people.length === 0) return <Caption1 className="muted">No stories in the current sprint.</Caption1>;
  return (
    <>
      <table className="simple">
        <thead>
          <tr>
            <th>Person</th>
            <th>Stories</th>
            {STATE_LABEL.map(([k, label]) => (
              <th key={k} style={{ textAlign: "center" }}>
                <span className="dot" style={{ background: STATE_RAG[k], marginRight: 4 }} />
                {label}
              </th>
            ))}
            <th>Points done</th>
            <th>Still open</th>
          </tr>
        </thead>
        <tbody>
          {people.map((p) => {
            const open = p.items - (p.states.done ?? 0);
            return (
              <tr key={p.key ?? "_unassigned"} style={{ background: p.blocked ? "#fde7e9" : p.key === null ? "#fff8e6" : undefined }}>
                <td style={{ fontWeight: 600, whiteSpace: "nowrap" }}>
                  {p.name}
                  {p.blocked > 0 && (
                    <Badge size="small" color="danger" style={{ marginLeft: 6 }}>
                      {p.blocked} blocked
                    </Badge>
                  )}
                </td>
                <td>{p.items}</td>
                {STATE_LABEL.map(([k]) => (
                  <td key={k} style={{ textAlign: "center", fontWeight: (p.states[k] ?? 0) > 0 ? 600 : 400, color: (p.states[k] ?? 0) > 0 ? undefined : "#c8c6c4" }}>
                    {p.states[k] ?? 0}
                  </td>
                ))}
                <td>
                  {p.done_points}/{p.points} pts
                </td>
                <td style={{ fontSize: 12 }}>
                  {open === 0 ? (
                    <span style={{ color: RAG_COLOR.green }}>All done ✓</span>
                  ) : (
                    p.open_items.slice(0, 4).map((o) => (
                      <div key={o.id} title={o.title}>
                        <span className="mono">{o.id}</span> · {o.status}
                        {o.blocked && <span style={{ color: RAG_COLOR.red, fontWeight: 600 }}> · blocked</span>}
                      </div>
                    ))
                  )}
                  {p.open_items.length > 4 && <div className="muted">+{p.open_items.length - 4} more</div>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <Caption1 className="muted">Source: sprint metrics workbook (client-role users are not counted)</Caption1>
    </>
  );
}

function TrackPanel({ track }: { track: TrackScore }) {
  return (
    <div className="panel" style={{ borderTop: `4px solid ${RAG_COLOR[track.status]}` }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <Text weight="semibold" size={400}>
          {TRACK_LABEL[track.track]}
        </Text>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <TrackStatusPill track={track} />
          <Text weight="bold" size={500} style={{ color: RAG_COLOR[track.status] }}>
            {track.score === null ? "–" : Math.round(track.score)}
          </Text>
        </div>
      </div>
      <Caption1 className="muted" style={{ display: "block", marginBottom: 6 }}>
        {TRACK_QUESTION[track.track]}
        {track.as_of ? ` · as of ${track.as_of}` : ""}
      </Caption1>
      <div style={{ background: RAG_BG[track.status], borderRadius: 6, padding: "6px 10px", fontSize: 13, marginBottom: 8 }}>
        <b>{track.headline}</b>
        {track.reasons.map((r) => (
          <div key={r}>• {r}</div>
        ))}
      </div>
      {track.metrics.map((m) => (
        <Tooltip key={m.key} content={m.hint ?? m.label} relationship="description">
          <div>
            <MetricLine metric={m} />
          </div>
        </Tooltip>
      ))}
    </div>
  );
}

function Heatmap({ attendance }: { attendance: ProjectDetail["attendance"] }) {
  if (attendance.rows.length === 0 || attendance.dates.length === 0)
    return <Caption1 className="muted">No standup attendance parsed from MOMs yet.</Caption1>;
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="heatmap">
        <thead>
          <tr>
            <th />
            {attendance.dates.map((d) => (
              <th key={d} style={{ fontWeight: 400, color: "#616161", fontSize: 10, writingMode: "vertical-rl", transform: "rotate(180deg)" }}>
                {formatDate(d)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {attendance.rows.map((r) => (
            <tr key={r.key}>
              <td style={{ paddingRight: 8, whiteSpace: "nowrap" }}>{r.name}</td>
              {r.cells.map((c, i) => (
                <td key={i} className="cell" title={`${r.name} · ${formatDate(attendance.dates[i], true)} · ${CELL[c].label}`} style={{ background: CELL[c].bg }}>
                  {CELL[c].text}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 8 }}>
        {Object.entries(CELL).map(([k, v]) => (
          <Caption1 key={k} style={{ display: "flex", gap: 4, alignItems: "center" }}>
            <span style={{ width: 14, height: 14, borderRadius: 3, background: v.bg, display: "inline-block" }} /> {v.label}
          </Caption1>
        ))}
      </div>
    </div>
  );
}

function AlertDetail({ problem }: { problem: Problem }) {
  return (
    <div className="panel" style={{ borderLeft: `4px solid ${problem.priority === "P1" ? RAG_COLOR.red : problem.priority === "P2" ? RAG_COLOR.amber : "#2b88d8"}`, marginBottom: 8 }}>
      <ProblemRow problem={problem} />
      <div style={{ fontSize: 13, marginLeft: 36 }}>
        <div>{problem.detail}</div>
        <div style={{ marginTop: 4 }}>
          <b>Recommended:</b> {problem.recommended_action}
        </div>
        {problem.questions.length > 0 && (
          <details style={{ marginTop: 4 }}>
            <summary className="muted">Questions to ask</summary>
            <ul style={{ margin: 0 }}>
              {problem.questions.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </details>
        )}
        {problem.evidence.length > 0 && (
          <details style={{ marginTop: 4 }}>
            <summary className="muted">Evidence ({problem.evidence.length})</summary>
            <ul style={{ margin: 0 }}>
              {problem.evidence.map((e, i) => (
                <li key={i}>
                  <Badge appearance="outline" size="small">
                    {e.source}
                  </Badge>{" "}
                  {e.summary} {e.observed_on && <span className="muted">({formatDate(e.observed_on)})</span>}
                  {e.reference && <div className="mono muted">{e.reference}</div>}
                </li>
              ))}
            </ul>
          </details>
        )}
        {problem.last_note && <div className="muted">Last note: {problem.last_note}</div>}
        <Caption1 className="muted">
          {problem.rule_id} · {problem.category} · first seen {formatDate(problem.first_detected_on)} · due {formatDate(problem.due_on)}
        </Caption1>
      </div>
    </div>
  );
}

export function ProjectDetailView({ data }: { data: ProjectDetail }) {
  const [tab, setTab] = useState<TabKey>("overview");
  const card = data.card;
  const sprint = card.sprint;
  const p1 = data.alerts.filter((a) => a.priority === "P1").length;
  return (
    <>
      <Link href="/">
        <Caption1 style={{ display: "inline-flex", alignItems: "center", gap: 4, color: "#2b3a8c" }}>
          <ArrowLeftRegular /> Portfolio
        </Caption1>
      </Link>
      <div className="panel" style={{ display: "flex", gap: 20, alignItems: "center", marginTop: 8, flexWrap: "wrap" }}>
        <HealthScore health={card.health} score={card.health_score} size={88} />
        <div style={{ flex: 1, minWidth: 280 }}>
          <Text size={700} weight="bold" style={{ display: "block" }}>
            {card.name}
          </Text>
          <Caption1 className="muted">
            DM: {card.delivery_manager ?? "not set"} · Team {card.team_size ?? "?"} · {card.account} · as of {formatDate(card.as_of, true)} · synced{" "}
            {formatDateTime(card.synced_at)}
          </Caption1>
          {sprint && (
            <div style={{ maxWidth: 560, marginTop: 6 }}>
              <Caption1>
                <b>{sprint.name}</b> · {formatDate(sprint.start)} - {formatDate(sprint.end)} · day {sprint.day ?? "?"}/{sprint.total_days ?? "?"} ·{" "}
                {sprint.done ?? 0}/{sprint.committed ?? "?"} pts done ({sprint.done_pct}% vs {sprint.expected_pct}% planned)
              </Caption1>
              <SprintProgress sprint={sprint} rag={card.tracks.commitment?.status ?? "no_data"} />
            </div>
          )}
          {card.reasons.length > 0 && (
            <div style={{ marginTop: 6, fontSize: 13 }}>
              {card.reasons.map((r) => (
                <div key={r}>• {r}</div>
              ))}
            </div>
          )}
        </div>
        <SyncButton project={card.code} appearance="inline" />
      </div>

      <TabList selectedValue={tab} onTabSelect={(_, d) => setTab(d.value as TabKey)} style={{ margin: "12px 0" }}>
        <Tab value="overview">Overview</Tab>
        <Tab value="sprint">Sprint &amp; commitment</Tab>
        <Tab value="delivery">Delivery quality</Tab>
        <Tab value="team">Resource presence</Tab>
        <Tab value="alerts">
          Alerts{" "}
          <Badge size="small" color={p1 ? "danger" : "informative"}>
            {data.alerts.length}
          </Badge>
        </Tab>
        <Tab value="sources">Sources &amp; config</Tab>
      </TabList>

      {tab === "overview" && (
        <>
          <div className="three-col">
            {TRACKS.map((t) => {
              const tr = card.tracks[t];
              return tr ? <TrackPanel key={t} track={tr} /> : null;
            })}
          </div>
          <div className="two-col" style={{ marginTop: 12 }}>
            <div className="panel">
              <Text weight="semibold">Health trend</Text>
              <HealthTrendChart data={data.trend} />
            </div>
            <div className="panel">
              <Text weight="semibold" style={{ display: "block", marginBottom: 6 }}>
                Top alerts
              </Text>
              {data.alerts.length === 0 && <Caption1 className="muted">No open alerts. 🎉</Caption1>}
              {data.alerts.slice(0, 6).map((a) => (
                <ProblemRow key={a.id} problem={a} />
              ))}
            </div>
          </div>
        </>
      )}

      {tab === "sprint" && (
        <>
          <div className="panel" style={{ marginBottom: 12 }}>
            <Text weight="semibold" style={{ display: "block", marginBottom: 6 }}>
              {sprint?.name ?? "Current sprint"} - status by person
            </Text>
            <PeopleStatus people={data.people} />
          </div>
          <div className="two-col">
            {card.tracks.commitment && <TrackPanel track={card.tracks.commitment} />}
            <div className="panel">
              <Text weight="semibold">Committed vs completed (recent sprints)</Text>
              <SprintCommitmentChart sprints={data.sprints} />
            </div>
          </div>
          <div className="panel" style={{ marginTop: 12 }}>
            <Text weight="semibold" style={{ display: "block", marginBottom: 6 }}>
              {sprint?.name ?? "Current sprint"} - stories ({data.items.length})
            </Text>
            {data.items.length === 0 ? (
              <Caption1 className="muted">No story rows found for this sprint.</Caption1>
            ) : (
              <table className="simple">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Title</th>
                    <th>Status</th>
                    <th>Pts</th>
                    <th>Assignee</th>
                    <th>CRC</th>
                    <th>Review days</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((i) => (
                    <tr key={i.id} style={{ background: i.blocked ? "#fde7e9" : undefined }}>
                      <td className="mono">{i.id}</td>
                      <td>
                        {i.title}
                        {i.stretch && <Badge size="small" appearance="outline" style={{ marginLeft: 4 }}>stretch</Badge>}
                        {i.blocked && <Badge size="small" color="danger" style={{ marginLeft: 4 }}>blocked</Badge>}
                      </td>
                      <td>
                        <span className="dot" style={{ background: STATE_RAG[i.state] ?? "#c8c6c4", marginRight: 6 }} />
                        {i.status}
                      </td>
                      <td>{i.points ?? "—"}</td>
                      <td>{i.assignee_names.join(", ") || "—"}</td>
                      <td style={{ color: (i.crc ?? 0) > 0 ? RAG_COLOR.amber : undefined }}>{i.crc ?? "—"}</td>
                      <td>{i.review_days ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}

      {tab === "delivery" && (
        <>
          <div className="two-col">
            <div className="panel">
              <Text weight="semibold">CRC, bouncebacks and defects per sprint</Text>
              <DeliveryQualityChart sprints={data.sprints} />
            </div>
            {card.tracks.delivery && <TrackPanel track={card.tracks.delivery} />}
          </div>
          <div className="panel" style={{ marginTop: 12 }}>
            <table className="simple">
              <thead>
                <tr>
                  <th>Sprint</th>
                  <th>Peer CRC</th>
                  <th>Onsite CRC</th>
                  <th>Client CRC</th>
                  <th>Bouncebacks</th>
                  <th>Defects</th>
                  <th>Client-found</th>
                  <th>Unplanned leave (d)</th>
                </tr>
              </thead>
              <tbody>
                {[...data.sprints].reverse().map((s) => (
                  <tr key={s.name}>
                    <td>{s.name}</td>
                    <td>{s.peer_crc ?? "—"}</td>
                    <td>{s.onsite_crc ?? "—"}</td>
                    <td style={{ color: (s.client_crc ?? 0) > 0 ? RAG_COLOR.red : undefined }}>{s.client_crc ?? "—"}</td>
                    <td>{s.bouncebacks ?? "—"}</td>
                    <td>{s.defects ?? "—"}</td>
                    <td style={{ color: (s.external_defects ?? 0) > 0 ? RAG_COLOR.red : undefined }}>{s.external_defects ?? "—"}</td>
                    <td>{s.unplanned_leave ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "team" && (
        <div className="two-col">
          <div className="panel">
            <Text weight="semibold" style={{ display: "block", marginBottom: 8 }}>
              Standup attendance heatmap (from daily MOMs)
            </Text>
            <Heatmap attendance={data.attendance} />
          </div>
          {card.tracks.resource && <TrackPanel track={card.tracks.resource} />}
        </div>
      )}

      {tab === "alerts" && (
        <>
          {data.alerts.length === 0 && <div className="panel muted">No open alerts for this project.</div>}
          {data.alerts.map((a) => (
            <AlertDetail key={a.id} problem={a} />
          ))}
          {data.resolved.length > 0 && (
            <>
              <Text weight="semibold" style={{ display: "block", margin: "16px 0 6px" }}>
                Resolved in the last 14 days
              </Text>
              {data.resolved.map((p) => (
                <div key={p.id} style={{ display: "flex", gap: 8, fontSize: 13, padding: "3px 0" }} className="muted">
                  <PriorityBadge priority={p.priority} /> {p.title}
                </div>
              ))}
            </>
          )}
        </>
      )}

      {tab === "sources" && (
        <div className="two-col">
          <div className="panel">
            <Text weight="semibold" style={{ display: "block", marginBottom: 8 }}>
              Data sources (read-only)
            </Text>
            <table className="simple">
              <tbody>
                {card.sources.filter((s) => s.kind !== "jira").map((s) => (
                  <tr key={s.kind}>
                    <td style={{ width: 130 }}>{s.kind.replace("_", " ")}</td>
                    <td>
                      <Badge
                        size="small"
                        color={s.state === "ok" ? "success" : s.state === "not_configured" ? "informative" : "danger"}
                      >
                        {s.state.replace("_", " ")}
                      </Badge>
                    </td>
                    <td>
                      {s.message}
                      {s.detail && <div className="muted">{s.detail}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.config && (
              <table className="simple" style={{ marginTop: 12 }}>
                <tbody>
                  <tr>
                    <td style={{ width: 130 }}>Project config</td>
                    <td className="mono">{data.config.config_file ?? "none (defaults)"}</td>
                  </tr>
                  <tr>
                    <td>Sprint workbook</td>
                    <td className="mono">{data.config.workbook ?? "—"}</td>
                  </tr>
                  <tr>
                    <td>QA workbook</td>
                    <td className="mono">{data.config.qa_workbook ?? "—"}</td>
                  </tr>
                  <tr>
                    <td>MOM folder</td>
                    <td className="mono">{data.config.mom_folder ?? "—"}</td>
                  </tr>
                </tbody>
              </table>
            )}
          </div>
          {data.config && (
            <div className="panel">
              <Text weight="semibold" style={{ display: "block", marginBottom: 8 }}>
                Effective health rules
              </Text>
              <table className="simple">
                <tbody>
                  {Object.entries(data.config.thresholds).map(([k, v]) => (
                    <tr key={k}>
                      <td>{k.replace(/_/g, " ")}</td>
                      <td style={{ textAlign: "right", fontWeight: 600 }}>{v}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}
