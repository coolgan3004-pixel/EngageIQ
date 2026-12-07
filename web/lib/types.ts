export type Rag = "green" | "amber" | "red" | "no_data";
export type Health = "excellent" | "healthy" | "at_risk" | "critical" | "unknown";
export type TrackKey = "commitment" | "delivery" | "resource";
export type PriorityName = "P1" | "P2" | "P3" | "P4";
export type ProblemStatus = "open" | "acknowledged" | "contacted" | "escalated" | "deferred" | "resolved";

export interface Metric {
  key: string;
  label: string;
  value: number | string | null;
  unit: string;
  status: Rag;
  hint: string | null;
}

export interface TrackScore {
  track: TrackKey;
  status: Rag;
  score: number | null;
  headline: string;
  as_of: string | null;
  reasons: string[];
  metrics: Metric[];
}

export interface SprintInfo {
  name: string;
  start: string | null;
  end: string | null;
  day: number | null;
  total_days: number | null;
  remaining_days: number | null;
  committed: number | null;
  done: number | null;
  testing: number | null;
  done_pct: number;
  expected_pct: number;
  open_items: number;
}

export interface CardAlert {
  id: number;
  priority: PriorityName;
  track: TrackKey;
  title: string;
  status: ProblemStatus;
}

export interface SourceStatus {
  kind: "sprint_metrics" | "mom" | "system" | "jira";
  state: "ok" | "not_configured" | "unavailable" | "error";
  message: string;
  detail: string | null;
}

export interface ProjectCard {
  code: string;
  name: string;
  folder: string | null;
  account: string;
  delivery_manager: string | null;
  as_of: string;
  synced_at: string;
  health: Health;
  health_score: number | null;
  reasons: string[];
  team_size: number | null;
  sprint: SprintInfo | null;
  tracks: Partial<Record<TrackKey, TrackScore>>;
  counts: Record<string, number>;
  alerts: CardAlert[];
  sources: SourceStatus[];
}

export interface Evidence {
  source: string;
  summary: string;
  reference: string | null;
  observed_on: string | null;
}

export interface Problem {
  id: number;
  project: string;
  project_name?: string;
  rule_id: string;
  track: TrackKey;
  priority: PriorityName;
  category: string;
  title: string;
  detail: string;
  contact: string | null;
  recommended_action: string;
  questions: string[];
  due_on: string;
  overdue: boolean;
  status: ProblemStatus;
  worsened: boolean;
  first_detected_on: string;
  days_open: number;
  follow_up_on: string | null;
  last_note: string | null;
  evidence: Evidence[];
}

export interface CriticalProject {
  code: string;
  name: string;
  health: Health;
  health_score: number | null;
  points: string[];
}

export interface ActionCenterData {
  critical_projects: CriticalProject[];
  concerns: Record<TrackKey, Problem[]>;
  follow_ups: Problem[];
  total: number;
}

export interface Portfolio {
  as_of: string;
  last_sync_at: string | null;
  simulated_date: boolean;
  data_source: { mode: SourceMode; label: string | null; uploaded_at: string | null };
  kpis: {
    projects: number;
    excellent: number;
    healthy: number;
    at_risk: number;
    critical: number;
    unknown: number;
    open_p1: number;
    open_p2: number;
    follow_ups: number;
    red_tracks: Record<TrackKey, number>;
  };
  projects: ProjectCard[];
  action_center: ActionCenterData;
  trend: { date: string; avg_score: number; projects: number }[];
}

export interface SprintRow {
  name: string;
  start: string | null;
  end: string | null;
  committed: number | null;
  completed: number | null;
  crc: number | null;
  peer_crc: number | null;
  onsite_crc: number | null;
  client_crc: number | null;
  bouncebacks: number | null;
  defects: number | null;
  external_defects: number | null;
  unplanned_leave: number | null;
}

export interface WorkItemRow {
  id: string;
  title: string;
  status: string;
  state: string;
  points: number | null;
  assignees: string[];
  assignee_names: string[];
  stretch: boolean;
  type: string;
  blocked: boolean;
  crc: number | null;
  review_days: number | null;
  source: string;
}

export interface PersonSprintRow {
  key: string | null;
  name: string;
  items: number;
  points: number;
  done_points: number;
  blocked: number;
  states: Record<string, number>;
  open_items: { id: string; title: string; status: string; state: string; blocked: boolean }[];
}

export type AttendanceCell = "present" | "missed" | "leave" | "partial" | "absent" | "uncertain" | "none";

export interface ProjectDetail {
  card: ProjectCard;
  alerts: Problem[];
  resolved: Problem[];
  trend: { date: string; score: number | null; commitment?: number | null; delivery?: number | null; resource?: number | null }[];
  sprints: SprintRow[];
  items: WorkItemRow[];
  people: PersonSprintRow[];
  attendance: { dates: string[]; rows: { key: string; name: string; cells: AttendanceCell[] }[] };
  config: null | {
    folder: string | null;
    config_file: string | null;
    workbook: string | null;
    qa_workbook: string | null;
    mom_folder: string | null;
    thresholds: Record<string, number>;
  };
}

export interface DiscoveredFolder {
  folder: string;
  path: string;
  included: boolean;
  reason: string;
  project_code: string | null;
  config_file: string | null;
  workbook?: string | null;
  qa_workbook?: string | null;
  mom_folder?: string | null;
}

export type SourceMode = "onedrive" | "upload";

export interface DataSourceInfo {
  mode: SourceMode;
  active_root: string | null;
  onedrive_root: string | null;
  onedrive_available: boolean;
  upload: null | { name: string | null; uploaded_at: string | null; root: string; available: boolean };
  changed_at: string | null;
  projects: string[];
  upload_max_mb: number;
}

export interface FolderCheck {
  path: string;
  projects: { folder: string; reason: string }[];
  skipped: { folder: string; reason: string }[];
}

export interface SyncSummary {
  run_id: number;
  ok: boolean;
  projects: { code: string; ok: boolean; detections: number; error: string | null }[];
}

export type RoleName = "admin" | "manager" | "viewer";

export interface Me {
  email: string;
  name: string | null;
  role: RoleName | null;
  role_label: string | null;
  source: "bootstrap" | "user" | "local" | "none";
  has_access: boolean;
  must_change_password: boolean;
  pending_request: null | { requested_at: string };
  /** Admins only: access requests waiting for a decision. */
  pending_requests: number;
  allowed_domains: string[];
}

export interface AdminUser {
  id: number | null;
  email: string;
  display_name: string | null;
  role: RoleName;
  role_label: string;
  active: boolean;
  source: "bootstrap" | "user";
  created_by: string | null;
  created_at: string | null;
  last_login_at: string | null;
  /** "temporary": must choose an own password at next sign-in; "none": no password yet (reset to issue one). */
  password: "set" | "temporary" | "none";
  locked_until: string | null;
}

export interface AdminAccess {
  /** Shown once, right after adding a user or resetting a password. */
  temporary_password: null | { email: string; password: string };
  users: AdminUser[];
  requests: { id: number; email: string; display_name: string | null; requested_at: string; note: string | null }[];
  audit: { at: string; actor: string; action: string; target: string; detail: string | null }[];
  roles: { value: RoleName; label: string }[];
  allowed_domains: string[];
}

export interface SettingsData {
  data_source: DataSourceInfo;
  config_dir: string;
  schedule: { cron: string; timezone: string };
  discovery: DiscoveredFolder[];
  health_rules: Record<string, unknown>;
  rules: {
    id: string;
    name: string;
    track: TrackKey;
    description: string;
    enabled: boolean;
    priority: PriorityName | null;
    params: Record<string, unknown>;
  }[];
  recent_runs: {
    id: number;
    run_date: string;
    trigger: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    message: string | null;
  }[];
}
