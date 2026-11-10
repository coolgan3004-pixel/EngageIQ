"use client";

import {
  Badge,
  Body1,
  Button,
  Caption1,
  Field,
  Input,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  ProgressBar,
  Spinner,
  Text,
} from "@fluentui/react-components";
import {
  ArchiveRegular,
  ArrowSwapRegular,
  CheckmarkCircleRegular,
  FolderOpenRegular,
  SearchRegular,
} from "@fluentui/react-icons";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { formatDateTime } from "@/lib/format";
import type { DataSourceInfo, FolderCheck, SourceMode, SyncSummary } from "@/lib/types";

type Outcome = { intent: "success" | "error" | "warning"; title: string; text?: string } | null;

async function postJson<T>(action: string, body: unknown): Promise<T> {
  const res = await fetch(`/api/source/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json().catch(() => ({}))) as T & { detail?: unknown };
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : res.statusText);
  return data;
}

function uploadZip(file: File, onProgress: (pct: number) => void): Promise<{ sync: SyncSummary; upload: { files: number } }> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file, file.name);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/source/upload");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      let body: { detail?: unknown } = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as never);
      else reject(new Error(typeof body.detail === "string" ? body.detail : `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Upload failed - the dashboard server is not reachable."));
    xhr.send(form);
  });
}

function syncText(sync: SyncSummary): string {
  const failed = sync.projects.filter((p) => !p.ok).length;
  return `${sync.projects.length} project(s) analysed${failed ? `, ${failed} failed (see Recent runs)` : ""}.`;
}

export function DataSourcePanel({ source }: { source: DataSourceInfo }) {
  const router = useRouter();
  const [path, setPath] = useState(source.onedrive_root ?? "");
  const [check, setCheck] = useState<FolderCheck | null>(null);
  const [busy, setBusy] = useState<null | "check" | "folder" | "upload" | "switch">(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [file, setFile] = useState<File | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const isUpload = source.mode === "upload";

  async function run(kind: NonNullable<typeof busy>, action: () => Promise<void>) {
    setBusy(kind);
    setOutcome(null);
    try {
      await action();
    } catch (err) {
      setOutcome({ intent: "error", title: "Could not change the data source", text: (err as Error).message });
    } finally {
      setBusy(null);
      setProgress(null);
    }
  }

  const checkFolder = () =>
    run("check", async () => {
      const result = await postJson<FolderCheck>("check", { path });
      setCheck(result);
      if (result.projects.length === 0)
        setOutcome({ intent: "warning", title: "No projects found", text: "Each project needs its own sub-folder with a '<Project> - Sprint Metrics.xlsx' workbook (or a MOM folder)." });
    });

  const useFolder = () =>
    run("folder", async () => {
      const result = await postJson<{ sync: SyncSummary }>("onedrive", { path });
      setCheck(null);
      setOutcome({ intent: "success", title: "Now reading the OneDrive folder", text: syncText(result.sync) });
      router.refresh();
    });

  const doUpload = () =>
    file &&
    run("upload", async () => {
      if (file.size > source.upload_max_mb * 1024 * 1024) throw new Error(`The ZIP is larger than ${source.upload_max_mb} MB.`);
      setProgress(0);
      const result = await uploadZip(file, setProgress);
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      setOutcome({ intent: "success", title: `Analysed ${file.name}`, text: `${result.upload.files} file(s) extracted. ${syncText(result.sync)}` });
      router.refresh();
    });

  const switchTo = (mode: SourceMode) =>
    run("switch", async () => {
      const result = await postJson<{ sync: SyncSummary }>("activate", { mode });
      setOutcome({ intent: "success", title: mode === "upload" ? "Switched to the uploaded ZIP" : "Switched to the OneDrive folder", text: syncText(result.sync) });
      router.refresh();
    });

  return (
    <div className="panel" style={{ borderTop: "3px solid #2b3a8c" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
        <div>
          <Text weight="semibold" size={500} style={{ display: "block" }}>
            Data source
          </Text>
          <Caption1 className="muted">Where EngageIQ reads the project folders from. Files are only read, never changed.</Caption1>
        </div>
        <div style={{ textAlign: "right" }}>
          <Badge appearance="filled" color={isUpload ? "important" : "brand"} icon={isUpload ? <ArchiveRegular /> : <FolderOpenRegular />}>
            Active: {isUpload ? "Uploaded ZIP" : "OneDrive folder"}
          </Badge>
          <div>
            <Caption1 className="muted">
              {source.projects.length} project(s){isUpload && source.upload ? ` · ${source.upload.name} · uploaded ${formatDateTime(source.upload.uploaded_at)}` : ""}
            </Caption1>
          </div>
        </div>
      </div>

      {outcome && (
        <MessageBar intent={outcome.intent} style={{ marginTop: 12 }}>
          <MessageBarBody>
            <MessageBarTitle>{outcome.title}</MessageBarTitle>
            {outcome.text}
          </MessageBarBody>
        </MessageBar>
      )}

      <div className="two-col" style={{ marginTop: 12, gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)" }}>
        <div style={{ border: `1px solid ${!isUpload ? "#2b3a8c" : "#e1e1e1"}`, borderRadius: 8, padding: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
            <FolderOpenRegular fontSize={20} />
            <Text weight="semibold">OneDrive folder (daily refresh)</Text>
            {!isUpload && <CheckmarkCircleRegular color="#107c10" />}
          </div>
          <Field
            label="Folder that contains one sub-folder per project"
            hint="Paste the full path - in File Explorer open the folder, click the address bar and copy it."
          >
            <Input
              value={path}
              onChange={(_, d) => {
                setPath(d.value);
                setCheck(null);
              }}
              placeholder="C:\Users\you\OneDrive - Org\GP_Sprint Metrics - Team"
              className="mono"
            />
          </Field>
          <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            <Button icon={busy === "check" ? <Spinner size="tiny" /> : <SearchRegular />} disabled={!path.trim() || busy !== null} onClick={checkFolder}>
              Check folder
            </Button>
            <Button appearance="primary" icon={busy === "folder" ? <Spinner size="tiny" /> : <FolderOpenRegular />} disabled={!path.trim() || busy !== null} onClick={useFolder}>
              {busy === "folder" ? "Reading projects…" : "Use this folder & refresh"}
            </Button>
            {isUpload && source.onedrive_available && (
              <Button appearance="subtle" icon={<ArrowSwapRegular />} disabled={busy !== null} onClick={() => switchTo("onedrive")}>
                Switch back to OneDrive
              </Button>
            )}
          </div>
          {check && (
            <div style={{ marginTop: 10, fontSize: 13 }}>
              <b>{check.projects.length} project(s) found:</b>{" "}
              {check.projects.map((p) => (
                <Badge key={p.folder} appearance="tint" color="success" style={{ margin: 2 }} title={p.reason}>
                  {p.folder}
                </Badge>
              ))}
              {check.skipped.length > 0 && (
                <div className="muted" style={{ marginTop: 4 }}>
                  Skipped: {check.skipped.map((s) => `${s.folder} (${s.reason})`).join("; ")}
                </div>
              )}
            </div>
          )}
        </div>

        <div style={{ border: `1px solid ${isUpload ? "#2b3a8c" : "#e1e1e1"}`, borderRadius: 8, padding: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
            <ArchiveRegular fontSize={20} />
            <Text weight="semibold">Upload a ZIP (on demand)</Text>
            {isUpload && <CheckmarkCircleRegular color="#107c10" />}
          </div>
          <Body1 className="muted" style={{ display: "block", fontSize: 13 }}>
            Zip the folder with one sub-folder per project, each holding its <span className="mono">&lt;Project&gt; - Sprint Metrics.xlsx</span>
            (and optionally the QA capture workbook and MOM folder). It is analysed immediately and becomes the active source.
          </Body1>
          <pre className="mono" style={{ background: "#fafafa", padding: 8, borderRadius: 6, margin: "8px 0", whiteSpace: "pre-wrap" }}>
            {"GP Metrics.zip\n├─ MCS/\n│  ├─ MCS - Sprint Metrics.xlsx\n│  └─ MOM-Transcript/…\n└─ GGO Web/\n   └─ GGO Web - Sprint Metrics.xlsx"}
          </pre>
          <input
            ref={fileInput}
            type="file"
            accept=".zip,application/zip"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            disabled={busy !== null}
            style={{ fontSize: 13 }}
          />
          <Caption1 className="muted" style={{ display: "block", marginTop: 4 }}>
            Max {source.upload_max_mb} MB · only .xlsx, .txt, .json, .csv, .docx files are kept
          </Caption1>
          {progress !== null && (
            <Field validationMessage={progress < 100 ? `Uploading ${progress}%` : "Analysing projects…"} validationState="none" style={{ marginTop: 8 }}>
              <ProgressBar value={progress < 100 ? progress / 100 : undefined} />
            </Field>
          )}
          <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            <Button appearance="primary" icon={busy === "upload" ? <Spinner size="tiny" /> : <ArchiveRegular />} disabled={!file || busy !== null} onClick={doUpload}>
              {busy === "upload" ? "Working…" : "Upload & analyse"}
            </Button>
            {!isUpload && source.upload?.available && (
              <Button appearance="subtle" icon={<ArrowSwapRegular />} disabled={busy !== null} onClick={() => switchTo("upload")}>
                Use last upload ({source.upload.name})
              </Button>
            )}
          </div>
        </div>
      </div>
      {busy === "switch" && (
        <Caption1 className="muted" style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 8 }}>
          <Spinner size="tiny" /> Switching and re-reading projects…
        </Caption1>
      )}
    </div>
  );
}
