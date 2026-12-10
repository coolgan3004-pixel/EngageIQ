# EngageIQ - Engagement Manager Project Intelligence Dashboard

EngageIQ gives an engagement manager one morning view across every active project. It reads each
project's sprint metrics workbook, QA capture workbook and daily standup notes (MOMs), scores
every project on three tracks, and lists what needs your attention today.

| Track | Question | Main signals |
|---|---|---|
| **Commitment** | Are we delivering what we committed in the sprint? | progress vs plan, days behind, burn, velocity trend, slippage, carry-over |
| **Delivery** | Are there delivery quality concerns? | code review comments (peer/onsite/client), bouncebacks, reopened items, client-found defects, defect trend, review turnaround |
| **Resource presence** | Do we have enough active team participation? | attendance, leave and permissions, missed standups, long absences, critical people |

`Health score = 40% Commitment + 35% Delivery + 25% Resource presence`. The bands are Excellent
≥ 90, Healthy ≥ 75, At Risk ≥ 60, and Critical below 60. A track with no data is left out and the
remaining weights are scaled up to 100%.

> **Read-only and deterministic.** There is no AI/LLM component and no Jira integration.
> Everything comes from the sprint metrics workbooks and MOMs, business rules and configurable
> thresholds, so every alert shows the evidence behind it. Files are opened read-only. EngageIQ
> writes only to its own `data/` folder: the database, the data-source choice, and extracted ZIP
> uploads.

## Quick start (Windows)

**One command to set up and run locally with password login:**

```powershell
git clone https://github.com/coolgan3004-pixel/EngageIQ.git engageiq
cd engageiq
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\scripts\setup-local.ps1
```

The script asks you to choose an admin password, creates all secrets and config files, builds the
dashboard, and starts both the API (port 8000) and dashboard (http://localhost:3000).

**Default admin email:** `admin@relevantz.com` (you'll be prompted for the password)

**To use a different email:**
```powershell
.\scripts\setup-local.ps1 -Email your.name@relevantz.com
```

**What you need:**
- Python 3.12+ (from python.org or Microsoft Store)
- Node.js 20+ (from nodejs.org)
- Git

**To rerun the setup later** (for example, to reset the admin password):
```powershell
Remove-Item .env, web\.env.local
.\scripts\setup-local.ps1
```

**For development with live reload** instead of running the full app:
```powershell
.\scripts\setup-local.ps1 -NoStart
.\scripts\start.ps1 -Dev
```

Then open http://localhost:3000, sign in with your e-mail and password, and go to **Settings → Data source** to choose your OneDrive folder or upload a ZIP. The first analysis runs immediately.

**Daily monitoring:** Mon-Fri 07:30 refresh via Windows Task Scheduler:
```powershell
.\scripts\register_daily_task.ps1 -Time 07:30
```

Instead of Task Scheduler you can run `python -m app.worker.scheduler`, an APScheduler process
that uses `ENGAGEIQ_SYNC_CRON`. The **Refresh** buttons in the dashboard trigger the same refresh
on demand. `python -m app.worker.run_sync` runs it once from the command line.

**Backtesting:** set `ENGAGEIQ_TODAY=2026-10-20` in `.env` and refresh again to see the
dashboard as it would have looked on that date. The UI flags the simulated date.

**Resetting the admin password locally:** re-run `.\scripts\setup-local.ps1` and choose a new one.

## Sign-in and access

People sign in with their **work e-mail and a password**. The accounts are kept in EngageIQ's own
database, so there is no Microsoft app registration, no e-mail service and no IT involvement. Only
`ENGAGEIQ_ALLOWED_DOMAINS` addresses (`relevantz.com`) can be given access. An admin decides who may
use EngageIQ in **Users & access**.

| Role | Can do |
|---|---|
| **Admin** | Everything, plus users & access, the data source (folder / ZIP upload) and settings |
| **Engagement Manager** | All projects; acknowledge / escalate / resolve alerts (recorded with their e-mail); refresh; view settings |
| **Viewer** | Read-only dashboard |

- **First admin:** `ENGAGEIQ_ADMIN_EMAILS` plus `ENGAGEIQ_ADMIN_PASSWORD_HASH` (create it with
  `python scripts/hash_password.py`). These admins can't be changed or removed in the UI. Setting a
  new hash resets a forgotten admin password.
- **Requesting access:** anyone with an allowed e-mail can click **Request access** on the sign-in
  page and choose their password. Admins see waiting requests (with a count badge on **Users &
  access**) and approve them with a role, or deny them. After approval the person signs in with the
  password they chose; a denied request's password is discarded. Admins can make any user an admin.
- **Adding people:** an admin adds the e-mail with a role and gets a **temporary password**, shown
  once, to send privately (for example in Teams). At first sign-in the person must choose their own.
- **Forgotten password:** an admin uses **Reset password**, which issues a new temporary password and
  signs the person out everywhere.
- **Passwords:** stored only as scrypt hashes. At least 10 characters with letters and numbers.
- **Brute-force protection:** 5 wrong passwords lock the account for 15 minutes, and each network is
  limited to 20 failed sign-ins per 15 minutes.
- **Your own password:** **Change password** in the user menu. It signs out your other sessions.
- **History:** every access and password change is shown in **Access history**.
- **Rules:** an admin can't change their own access, and the last admin can't be removed.
- **Enforcement:** roles are enforced by the API. The dashboard passes the signed-in user as a
  2-minute token signed with `ENGAGEIQ_IDENTITY_SECRET`, and hiding buttons is only a convenience.

**Local mode (this laptop):** ~~with `AUTH_MODE=local` in `web/.env.local` and
`ENGAGEIQ_ALLOW_LOCAL_IDENTITY=true` in `.env`, there is no sign-in. Whoever opens the dashboard is
the local admin, and the header shows a **Local mode** badge. Never host it like this. To use
passwords locally, set `AUTH_MODE=password`, `ENGAGEIQ_ALLOW_LOCAL_IDENTITY=false`, your e-mail in
`ENGAGEIQ_ADMIN_EMAILS` and a hash in `ENGAGEIQ_ADMIN_PASSWORD_HASH`.~~ The setup script above
uses password mode locally, so you sign in with your e-mail and password everywhere — local and
production behave the same way.

**Hosting on your own Azure App Service (free F1):** run `.\scripts\deploy-azure.ps1`. It asks for
your admin password. See [docs/hosting-azure.md](docs/hosting-azure.md).

## Data source: OneDrive folder or ZIP upload

The source is chosen in **Settings → Data source** and stored in `data/data_source.json`. The
daily refresh and the Refresh buttons always use the active source.

| Option | Use it when |
|---|---|
| **OneDrive folder** | Daily monitoring. Paste the full path of the locally synced folder that contains one sub-folder per project, then click **Check folder** to preview the projects and **Use this folder & refresh**. `ENGAGEIQ_ONEDRIVE_ROOT` in `.env` is only the default until a folder is chosen in the UI. |
| **Upload a ZIP** | On-demand analysis, e.g. from another machine or a snapshot. Zip the same folder (one sub-folder per project, current file formats). The upload is analysed immediately and becomes the active source; **Switch back to OneDrive** returns to the folder. |

Expected layout, which is the same for the folder and the ZIP. A ZIP can also wrap it in one
parent folder.

```
GP_Sprint Metrics - Team/
  GGO Web/
    GGO Web - Sprint Metrics.xlsx              # Dashboard sheet + "<sprint>-Status" / "<sprint>-Defect" sheets
    GGO Web_QA_Sprint_Metrics_Capture.xlsx     # optional QA capture (defects raised / rejected / P1-P4)
    MOM-Transcript/<Month>/<DD-Mon-YYYY>/*.txt # daily standup MOMs (Teams chat exports or plain text)
    Configuration.json                         # optional, read-only project overrides
  MCS/
    ...
```

ZIP uploads are handled defensively:
- They are extracted to `data/uploads/<timestamp>-<name>/`, and only the newest 3 are kept.
- Only `.xlsx/.xlsm/.xls/.txt/.json/.csv/.md/.docx/.vtt` files are kept.
- Archives with absolute or `..` paths, encrypted files, too many files or an oversized expansion
  are rejected.
- The limits are `ENGAGEIQ_UPLOAD_MAX_MB` (300), `ENGAGEIQ_UPLOAD_MAX_EXTRACTED_MB` (2000) and
  `ENGAGEIQ_UPLOAD_MAX_FILES` (20000).

| Source file | What is read |
|---|---|
| Sprint workbook, Dashboard sheet | sprints, dates, committed/completed points, the "Remarks" counters (Peer/Onsite/Client CRC, Bouncebacks, Internal/External defects, carry-forward), Unplanned/Planned leave, team e-mails |
| Sprint workbook, `<sprint>-Status` sheets | stories, status, points, assignees, CRC per story, PR created/approved dates |
| QA capture workbook/sheet | defects raised/rejected/valid and their priorities |
| MOMs | who attended, who was on leave or took permission, missed standups, blockers, risk phrases and items stuck across standups |

Folders listed in `exclude_folders` (Archive, Testing, ...) are skipped. **Settings → Project
discovery** shows what was found in each folder and why any folder was skipped. Projects that
disappear from the source (for example, moved to Archive) drop off the dashboard automatically.

## Configuration

Settings are layered, lowest priority first:

1. `config/portfolio.yaml`: portfolio defaults (account, calendar, file patterns, excluded
   folders, default `health_rules`).
2. `Configuration.json` inside the project's folder (read-only).
3. `config/projects/<Folder>.json`: the local per-project file. It wins over the other two, and a
   template is created for each newly discovered project. These files hold team names and e-mails,
   so git ignores them. A full example is in `config/project.example.json`.

```json
{
  "projectName": "GGO Web",
  "folder": "GGO Web",
  "deliveryManager": "Name shown on the card",
  "techLead": "",
  "healthRules": {
    "maxBouncebackCount": 5,
    "maxCRCCount": 10,
    "minimumAttendance": 85,
    "minimumSprintProgress": 70
  },
  "team": [
    {"name": "Abdulqadir Varawala", "aliases": ["Qadir"], "role": "Tech Lead", "critical": true},
    {"name": "Nick", "role": "Client"}
  ]
}
```

- **Team:** the team list comes from the workbook's user e-mails plus anyone who gives updates
  in the MOMs.
  - Add `aliases` when the MOMs use a short or different name (for example "Qadir").
  - Set `"critical": true` for people whose absence should always raise an alert (rule R22).
  - Set `"expectedInStandup": false` for onsite people who don't attend the offshore standup.
- **Client-role users:** anyone whose `role` contains "Client" (e.g. `Client`, `Client QA`,
  `Client PO`) is **not counted in the sprint**:
  - stories owned only by clients are left out of commitment and progress;
  - clients are removed from shared stories;
  - they are excluded from the per-person status table, team size and standup attendance.
- **healthRules** (camelCase, as in the spec):
  - Sprint and quality limits: `maxBouncebackCount`, `maxCRCCount`, `maxExternalDefects`, `maxReviewDays`.
  - Attendance and leave: `minimumAttendance`, `maxLeavePct`, `missedStandupStreak`, `longAbsenceDays`.
  - Commitment: `minimumSprintProgress`, `amberGapPct`, `redGapPct`.
  - Scoring: `weights` and `bands`.
  - When a threshold is breached, the track turns amber or red and the matching rule raises an alert.
- **Rules:** `config/rules.yaml` holds every rule (R01-R23) and the MOM phrase catalogue used
  for risk detection. Projects can override rules with a `"rules"` block.
- Older project files may still contain Jira settings (`jiraUrl`, `jiraProjectKey`, `mcp*`,
  `sprintBoardId`, `storyPointsField`, ...). These keys are ignored.

## Using the dashboard

The **Executive dashboard** (`/`) has four parts:

- **KPI strip:** projects by health band and open P1/P2 counts. Click a tile to filter the cards.
- **Today's Action Center:** what to focus on today.
  - Projects that need you first: critical health or P1 alerts.
  - Resource, delivery and commitment concerns, grouped by project.
  - Follow-ups that are due.
  - Each item has an **Act** menu: Acknowledge, Contacted owner, Escalate, Defer (needs a reason
    and a date) or Resolve. Handled items stay quiet unless they get worse, and resolved items
    reopen automatically if they are detected again.
- **Projects red per track** and the **portfolio health trend**.
- **Project cards:**
  - Header: name, delivery manager, team size, current sprint and health score ring.
  - A sprint progress bar with a marker showing where the plan expects you to be today.
  - Three RAG track tiles, the top alerts, and source warnings.
  - Critical projects pulse red.

The header line shows which data source is active; click it to open Settings.

The **Project page** (`/projects/<code>`) has these tabs:

- Overview: tracks and health trend.
- Sprint & commitment: status by person, the stories table, and committed vs completed per
  sprint.
- Delivery quality: CRC, bouncebacks and defects per sprint.
- Resource presence: attendance heatmap from the MOMs.
- Alerts: evidence, recommended action and questions to ask.
- Sources & config: the files read and the effective thresholds.

The **Settings** page (`/settings`, Engagement Managers and Admins) has:
- the **Data source** panel (folder or ZIP; only admins can change it);
- project discovery;
- the daily run history;
- the default health rules;
- how client-role users are handled;
- every rule.

The **Users & access** page (`/admin`, Admins) has access requests, people with access (role,
enable/disable, remove, last sign-in) and the access history.

## Architecture

The backend uses clean architecture in Python 3.12+:
- `app/domain`: entities, scorecard, rules, access roles.
- `app/application`: use cases, including access management.
- `app/infrastructure`: Excel reader, MOM parser, data-source store, ZIP upload store, and
  SQLite or PostgreSQL via SQLAlchemy and Alembic.
- `app/presentation/api`: FastAPI with role checks.

The UI is Next.js (App Router), TypeScript, Fluent UI v9 and Recharts, in `web/`.
- Sign-in uses e-mail + password (`/signin`, `app/api/auth/login`; `/account` and
  `app/api/auth/password` to change it), and sessions are an encrypted `jose` cookie.
- The browser only talks to Next.js. Next.js calls the API server-side with `ENGAGEIQ_API_KEY` and
  the user's signed identity (including streaming ZIP uploads), so neither ever reaches the
  browser.

See [docs/architecture.md](docs/architecture.md) and, for hosting,
[docs/hosting-azure.md](docs/hosting-azure.md).

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest          # backend tests
.\.venv\Scripts\python.exe -m mypy            # strict typing for domain/application
cd web; npm run typecheck; npm run dev        # UI on http://localhost:3000 with hot reload
```

Set `ENGAGEIQ_API_DOCS=true` in `.env` to browse the API at http://127.0.0.1:8000/docs. It is off
by default, because a hosted API URL is public.

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on every push to `main`
and on pull requests:
- backend: mypy and pytest;
- dashboard: standalone production build (the same build that is deployed to Azure) and the
  TypeScript type check.

Dependabot proposes dependency updates weekly.

The dashboard sends security headers on every response: no framing, `nosniff`, a strict referrer
policy, and HSTS over https.

`docker compose up` runs the API, the dashboard, the scheduler worker and PostgreSQL. A laptop's
OneDrive folder isn't reachable from the containers. Either mount the synced folder through
`ONEDRIVE_HOST_PATH` or upload a ZIP from the dashboard. The data-source choice and the uploads
live in the shared `appdata` volume.
