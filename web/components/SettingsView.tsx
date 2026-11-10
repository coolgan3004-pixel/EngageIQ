"use client";

import { Badge, Caption1, Text } from "@fluentui/react-components";

import { TRACK_LABEL, formatDateTime } from "@/lib/format";
import type { SettingsData } from "@/lib/types";

import { DataSourcePanel } from "./DataSourcePanel";
import { useCan } from "./UserContext";

const CLIENT_SAMPLE = `"team": [
  { "name": "Nick", "role": "Client" },
  { "name": "Milan", "role": "Client QA" }
]`;

export function SettingsView({ data }: { data: SettingsData }) {
  const isAdmin = useCan("admin");
  const included = data.discovery.filter((d) => d.included);
  // Only folders under the active source; config files of projects not in this source are not "skipped".
  const skipped = data.discovery.filter((d) => !d.included && d.path);
  const root = data.data_source.active_root;
  return (
    <>
      <Text size={700} weight="bold" style={{ display: "block", marginBottom: 4 }}>
        Settings
      </Text>
      <Caption1 className="muted">
        EngageIQ only reads the sprint metrics workbooks and MOMs - it never writes to them.
      </Caption1>

      <div style={{ marginTop: 16 }}>
        {isAdmin ? (
          <DataSourcePanel source={data.data_source} />
        ) : (
          <div className="panel">
            <Text weight="semibold">Data source</Text>{" "}
            <Caption1 className="muted">
              {data.data_source.mode === "upload" ? `Uploaded ZIP ${data.data_source.upload?.name ?? ""}` : "OneDrive folder"} ·{" "}
              {data.data_source.projects.length} project(s) · only admins can change it
            </Caption1>
          </div>
        )}
      </div>

      <div className="two-col" style={{ marginTop: 16 }}>
        <div className="panel">
          <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
            Project discovery ({included.length} projects)
          </Text>
          <Caption1 className="muted" style={{ display: "block" }}>
            {data.data_source.mode === "upload" ? "Uploaded ZIP" : "Folder"}:{" "}
            <span className="mono">{root ?? "not set - choose a folder or upload a ZIP above"}</span>
          </Caption1>
          <Caption1 className="muted" style={{ display: "block", marginBottom: 8 }}>
            Per-project config: <span className="mono">{data.config_dir}</span>
          </Caption1>
          <table className="simple">
            <thead>
              <tr>
                <th>Folder</th>
                <th>Code</th>
                <th>Found</th>
              </tr>
            </thead>
            <tbody>
              {included.map((d) => (
                <tr key={d.folder}>
                  <td>{d.folder}</td>
                  <td className="mono">{d.project_code}</td>
                  <td>{d.reason}</td>
                </tr>
              ))}
              {skipped.map((d) => (
                <tr key={d.folder} className="muted">
                  <td>{d.folder}</td>
                  <td>—</td>
                  <td>skipped: {d.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="panel">
            <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
              Daily monitoring
            </Text>
            <Caption1 style={{ display: "block" }}>
              Schedule: <span className="mono">{data.schedule.cron}</span> ({data.schedule.timezone})
            </Caption1>
            <table className="simple" style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_runs.map((r) => (
                  <tr key={r.id}>
                    <td>{formatDateTime(r.started_at)}</td>
                    <td>{r.trigger}</td>
                    <td>
                      <Badge size="small" color={r.status === "succeeded" ? "success" : r.status === "running" ? "informative" : "danger"}>
                        {r.status}
                      </Badge>
                    </td>
                    <td>{r.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
              Portfolio health rules (defaults)
            </Text>
            <Caption1 className="muted" style={{ display: "block", marginBottom: 6 }}>
              config/portfolio.yaml → health_rules. Override per project with &quot;healthRules&quot; in its JSON.
            </Caption1>
            <pre className="mono" style={{ background: "#fafafa", padding: 8, borderRadius: 6, margin: 0, whiteSpace: "pre-wrap" }}>
              {JSON.stringify(data.health_rules, null, 2)}
            </pre>
          </div>

          <div className="panel">
            <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
              Client-side people
            </Text>
            <Caption1 className="muted" style={{ display: "block", marginBottom: 6 }}>
              Anyone whose role contains &quot;Client&quot; in config/projects/&lt;Folder&gt;.json is left out of the sprint: their
              stories, the per-person status, team size and standup attendance.
            </Caption1>
            <pre className="mono" style={{ background: "#fafafa", padding: 8, borderRadius: 6, margin: 0, whiteSpace: "pre-wrap" }}>
              {CLIENT_SAMPLE}
            </pre>
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <Text weight="semibold" size={400} style={{ display: "block", marginBottom: 8 }}>
          Alert rules ({data.rules.filter((r) => r.enabled).length} enabled)
        </Text>
        <table className="simple">
          <thead>
            <tr>
              <th>ID</th>
              <th>Track</th>
              <th>Rule</th>
              <th>Priority</th>
              <th>Parameters</th>
            </tr>
          </thead>
          <tbody>
            {data.rules.map((r) => (
              <tr key={r.id} className={r.enabled ? undefined : "muted"}>
                <td className="mono">{r.id}</td>
                <td>{TRACK_LABEL[r.track]}</td>
                <td>
                  <b>{r.name}</b>
                  {!r.enabled && " (disabled)"}
                  <div className="muted">{r.description}</div>
                </td>
                <td>{r.priority}</td>
                <td className="mono">{Object.keys(r.params).length ? JSON.stringify(r.params) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
