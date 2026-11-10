# EngageIQ architecture

## Goals

- **Read-only.** EngageIQ never writes to the project files. Its own `data/` folder holds the
  SQLite/PostgreSQL history, alert state and run logs, the data-source choice and extracted ZIP
  uploads. There is no Jira integration.
- **Deterministic.** Insights come from aggregation, rules and thresholds. There is no AI/LLM,
  so every alert can show its evidence.
- **Zero onboarding.** Projects are found by scanning the active projects root: the OneDrive
  folder chosen in Settings, or an uploaded ZIP. Configuration only refines what is found.
- **Engagement-manager first.** The UI answers "what should I focus on today?" before showing
  detail.

## Layers

```
web/ (Next.js + Fluent UI) ──server-side fetch + X-API-Key──▶ app/presentation/api (FastAPI)
                                                                 │
app/worker (run_sync, scheduler) ─────────────────────────────▶ app/bootstrap.Container
                                                                 │
app/application   use cases: SyncPortfolio, SyncProject, GetTodayView, UpdateProblemStatus
                  ports (interfaces.py), DTOs, risk_engine executor
app/domain        entities, scorecard (3 tracks + health), rules R01-R23, problem lifecycle
app/infrastructure
  config/       PortfolioConfigRepository: discovery + portfolio.yaml + Configuration.json + config/projects/*.json
                DataSourceStore: active root = OneDrive folder or uploaded ZIP (data/data_source.json)
  files/        local/Graph file providers; UploadStore: safe ZIP extraction to data/uploads (zip-slip/bomb limits)
  excel/        SprintMetricsReader v2 (Dashboard remarks/leaves/users, status & defect sheets, QA capture)
  mom/          RuleBasedMOMParser (Teams export decoding, attendance, statements) + phrase catalogue
  persistence/  SQLAlchemy models, repositories, history; Alembic migrations 0001-0005
```

The domain and application layers depend only on their own ports, and mypy checks them in strict
mode. Infrastructure implements the ports, and `app/bootstrap.py` wires everything together.

## Daily pipeline (SyncPortfolio → SyncProject)

1. **Discover:** re-read the active data source, refresh the folder scan and merge the
   configuration layers.
2. **Workbook:**
   - Read sprints from the Dashboard sheet.
   - Merge in story rows from the `<sprint>-Status` sheets, matched by sheet name or by date.
   - Read the quality counters, leave columns, user e-mails and QA capture.
   - **Client-role users** (`role` containing "client") are not part of the sprint: stories owned
     only by clients are dropped, and clients are removed from shared stories.
3. **Roster:** build the team from the configured team, the workbook e-mails, and names that give
   updates in at least two MOMs. A roster fingerprint is stored with each MOM parse, so a roster
   change re-parses the MOMs. Clients are never expected in standup.
4. **MOMs:**
   - Parse new or changed files.
   - Record attendance per person: present, on leave, permission (partial leave), missed or not
     mentioned.
   - Record blockers, action items and statements.
5. **Current sprint:** the workbook sprint whose dates cover today.
6. **Scorecard** (`app/domain/scorecard.py`):
   - commitment_track: progress vs time-elapsed plan (testing counts as 50%), days behind,
     last-sprint ratio, velocity change and slippage.
   - delivery_track: CRC against `maxCRCCount`, bouncebacks, reopened items, client-found defects,
     review turnaround and the 3-sprint quality trend.
   - resource_track: attendance at the last standup, availability today, leave %, permissions,
     participation over the last 10 standups, missed-standup streaks, long absences and critical
     resources.
   - Health is the weighted average of the tracks that have data, mapped to a band.
7. **Rules:** run R01-R23 against a RuleContext that includes the scorecard. Each finding is
   tagged with its track.
8. **Problems:** findings become problems with a lifecycle:
   open → acknowledged / contacted / escalated / deferred → resolved. A problem reopens when it
   is detected again, and an alert raises its priority when it gets worse.
9. **Summary:** the per-day project summary (scorecard and sprint stats) is stored for the
   dashboard and the trend charts.

## Rules

| Track | Rules |
|---|---|
| Commitment | R01 burn behind plan, R02 sprint ending with untested work, R03 blocked, R04 stalled, R05 carried over, R06 scope added, R07 no owner, R11 overdue MOM actions, R13 no current sprint, R16 risk phrase in standup, R17 item stuck across standups |
| Delivery | R10 defect pressure, R14 metrics audit pending, R18 CRC above limit, R19 bouncebacks above limit, R20 defect leakage / rising quality risk |
| Resource presence | R08 away consecutive days, R09 standup MOM missing, R12 overloaded, R15 repeatedly missing, R21 too much of team on leave, R22 critical resource unavailable, R23 participation below minimum |

Rule parameters and priorities live in `config/rules.yaml`, and projects can override them. The
track thresholds come from `healthRules`.

## Sign-in and access

```
Browser ─▶ Next.js proxy.ts: no session → /signin (e-mail + password) → POST /api/auth/login ─▶ FastAPI /api/auth/login
                       PasswordService: per-network throttle → scrypt verify → lock after 5 failures → role check
           encrypted session cookie (jose A256GCM, HttpOnly, 8 h) holding {email, name, since}
           temporary password? → every page shows "Choose your own password" → POST /api/auth/password
Next.js server ─ X-API-Key + X-EngageIQ-Identity (HS256, 2 min, ENGAGEIQ_IDENTITY_SECRET, claim since) ─▶ FastAPI
FastAPI: verify token → AccessService.resolve(email) → session older than last password change? 401
         → temporary password? only /api/me + change-password → require_role(Viewer|Manager|Admin)
```

- `app/application/use_cases/passwords.py` (PasswordService) handles:
  - sign-in;
  - lockout (5 failures, 15 minutes) and per-IP throttling (20 failures per 15 minutes);
  - the password policy;
  - temporary passwords and resets by an admin;
  - signing out older sessions after a change;
  - seeding bootstrap admins from `ENGAGEIQ_ADMIN_PASSWORD_HASH`. A new hash is applied once, so
    redeploying with one resets a forgotten admin password.
- `app/infrastructure/security/passwords.py` is the scrypt hasher (stdlib, n=2^14, r=8, salted,
  self-describing format). `scripts/hash_password.py` creates the admin hash.
- Tables `user_credentials` and `login_attempts` (migration 0008, which also drops the old
  `login_codes` table).
- `app/domain/access.py` defines roles (Admin > Engagement Manager > Viewer), domain and guest
  checks, and the Principal.
- `app/application/use_cases/manage_access.py` (AccessService) handles:
  - bootstrap admins (`ENGAGEIQ_ADMIN_EMAILS`);
  - access requests;
  - add, update and remove;
  - no self-lockout and keeping at least one admin;
  - writing to the audit log.
- `app/infrastructure/persistence/access_repository.py` stores the `app_users`, `access_requests`
  and `access_audit` tables (migration 0006).
- **Local mode** (`AUTH_MODE=local` + `ENGAGEIQ_ALLOW_LOCAL_IDENTITY=true`) is for a laptop only.
  A hosted API refuses local identities.

## API

All endpoints except `/api/health` require `X-API-Key` and a valid `X-EngageIQ-Identity`. The
minimum role is checked per endpoint:
- **Viewer:** portfolio, projects, action center, problem history.
- **Engagement Manager:** problem status changes, sync, settings, source info.
- **Admin:** source changes and `/api/admin/*`.
- `/api/me` and `/api/access-requests` only need a valid identity.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness |
| POST | `/api/auth/login` | `{email, password}` - check the password (API key only; `X-Client-IP` for throttling); returns `{email, name, must_change_password, session_since}` |
| POST | `/api/auth/change-password` | `{current_password, new_password}` - own password; returns the new `session_since` |
| POST | `/api/admin/users/{id}/reset-password` | issue a temporary password (shown once in the response) |
| GET | `/api/me` | signed-in user, role, pending access request |
| POST | `/api/access-requests` | `{note}` - ask an admin for access |
| GET | `/api/admin/access` | users (incl. bootstrap admins), pending requests, access history |
| POST | `/api/admin/users` | `{email, role}` - give access |
| PATCH | `/api/admin/users/{id}` | `{role?, active?}` |
| DELETE | `/api/admin/users/{id}` | remove access |
| POST | `/api/admin/access-requests/{id}/approve` · `/deny` | decide a request |
| GET | `/api/portfolio` | KPIs, project cards, Action Center, portfolio trend |
| GET | `/api/projects/{code}` | drill-down: card, alerts, trend, sprints, items, attendance heatmap, sources/config |
| GET | `/api/action-center` | Action Center only |
| POST | `/api/problems/{id}/status` | acknowledge / contacted / escalated / deferred / resolved (with note, follow-up or defer date) |
| GET | `/api/problems/{id}/history` | lifecycle events |
| POST | `/api/sync[?project=CODE]` | run the read-only refresh now |
| GET | `/api/settings` | data source, discovery report, schedule, health rules, rules, recent runs |
| GET | `/api/source` | active data source (folder / uploaded ZIP) and its projects |
| POST | `/api/source/check` | `{path}` - preview the projects in a folder without switching |
| POST | `/api/source/onedrive` | `{path}` - use that folder as the source and refresh |
| POST | `/api/source/upload` | multipart `file` (.zip) - extract safely, make it the source, refresh |
| POST | `/api/source/activate` | `{mode: "onedrive" \| "upload"}` - switch back to the folder / last upload and refresh |

## Web UI

`web/` is a Next.js App Router project.

- Pages are server components that fetch from the API (`lib/api.ts`, server-only) and render
  client components built with Fluent UI v9.
- Fluent styles are rendered on the server through the Griffel renderer in `app/providers.tsx`.
- Changes go through route handlers (`app/api/problems/[id]/status`, `app/api/sync`,
  `app/api/source/[action]`), which add the API key on the server. ZIP uploads are streamed
  through, not buffered.
