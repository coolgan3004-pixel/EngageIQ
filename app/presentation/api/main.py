"""EngageIQ portfolio API: ``uvicorn app.presentation.api.main:app --port 8000``.

Consumed only by the Next.js dashboard server (never the browser). Every endpoint except
/api/health requires ``X-API-Key`` (ENGAGEIQ_API_KEY) and, for user data, the signed identity of the
person who signed in with e-mail + password (``X-EngageIQ-Identity``). Roles are decided here:
Viewer (read), Engagement Manager (act on alerts, refresh), Admin (data source, access management).
"""

from __future__ import annotations

import hmac
import tempfile
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field

from app.application.dto import SyncRunResult
from app.application.use_cases.manage_access import UserView
from app.application.use_cases.passwords import PasswordPolicyError, PasswordStatus, RateLimited, SignInError
from app.application.use_cases.update_problem_status import ProblemNotFound
from app.bootstrap import Container, build_container
from app.domain.access import ROLE_LABELS, AccessDenied, AccessRuleViolation, Principal, Role
from app.domain.enums import HealthStatus, Priority, ProblemStatus
from app.domain.problem import InvalidTransition, Problem
from app.domain.scorecard import Rag, Track
from app.infrastructure.config.data_source import SourceMode
from app.infrastructure.config.portfolio import PortfolioConfigRepository
from app.infrastructure.config.settings import get_settings
from app.infrastructure.files.upload_store import UploadError
from app.presentation.api.security import IDENTITY_HEADER, InvalidIdentity, verify_identity
from app.presentation.api.presenters import (
    action_center,
    attendance_heatmap,
    card_json,
    event_json,
    items_json,
    people_json,
    problem_json,
    sprint_history_json,
)

_DOCS = get_settings().api_docs  # off by default: the hosted API URL is public
app = FastAPI(title="EngageIQ API", version="2.0.0", docs_url="/docs" if _DOCS else None,
              redoc_url=None, openapi_url="/openapi.json" if _DOCS else None)
_LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}
_container_lock = threading.Lock()


@lru_cache(maxsize=1)
def _container() -> Container:
    return build_container()


def get_container() -> Container:
    # Requests arriving together on a cold start must not build the container (and run Alembic
    # migrations, which are not thread-safe) concurrently.
    with _container_lock:
        return _container()


def require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
    container: Container = Depends(get_container),
) -> None:
    configured = container.settings.api_key
    if configured is None:
        host = request.client.host if request.client else ""
        if host not in _LOCAL:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "API key not configured")
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, configured.get_secret_value()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")


Auth = Depends(require_api_key)


def get_principal(
    _: Annotated[None, Depends(require_api_key)],
    container: Annotated[Container, Depends(get_container)],
    identity: Annotated[str | None, Header(alias=IDENTITY_HEADER)] = None,
) -> Principal:
    """The signed-in user (from the dashboard's identity token) with their EngageIQ role, if any."""
    secret = container.settings.identity_secret
    if secret is None or len(secret.get_secret_value()) < 32:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Sign-in is not configured on the API (ENGAGEIQ_IDENTITY_SECRET, at least 32 characters).")
    if not identity:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    try:
        claims = verify_identity(identity, secret.get_secret_value())
        principal = container.access.resolve(claims.email, claims.name, local=claims.local)
    except InvalidIdentity as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    except AccessDenied as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    if principal.source == "local":
        return principal
    valid, must_change = container.passwords.session_state(principal.email, claims.since)
    if not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Your password was changed or reset - sign in again.")
    return replace(principal, must_change_password=must_change) if must_change else principal


CurrentUser = Annotated[Principal, Depends(get_principal)]


def require_role(role: Role) -> Callable[[Principal], Principal]:
    def check(principal: CurrentUser) -> Principal:
        if not principal.has_access:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "You don't have access to EngageIQ yet - request access from an admin.")
        if principal.must_change_password:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Choose your own password first (temporary password).")
        if not principal.can(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This needs the {ROLE_LABELS[role]} role.")
        return principal

    return check


Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]
Manager = Annotated[Principal, Depends(require_role(Role.MANAGER))]
Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]


class StatusUpdateIn(BaseModel):
    status: ProblemStatus
    note: str | None = None
    follow_up_on: date | None = None
    defer_until: date | None = None


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/portfolio")
def portfolio(user: Viewer, c: Container = Depends(get_container)) -> dict[str, Any]:
    view = c.today_view.execute()
    problems_by_project: dict[str, list[Problem]] = {}
    for p in c.problems.list_unresolved():
        problems_by_project.setdefault(p.project_code, []).append(p)
    cards = [card_json(s, problems_by_project.get(s.code, [])) for s in view.projects]
    cards.sort(key=lambda card: (card["health_score"] if card["health_score"] is not None else 101))
    health = Counter(s.health.value for s in view.projects)
    red_tracks = {
        t.value: sum(1 for s in view.projects if s.scorecard and getattr(s.scorecard, t.value).status is Rag.RED)
        for t in Track
    }
    trend: dict[date, list[float]] = {}
    for day, _code, _health, score in c.history.portfolio_trend(days=30):
        if score is not None:
            trend.setdefault(day, []).append(score)
    attention = [*view.act_now, *view.attention]
    ds = c.data_source.get()
    return {
        "as_of": view.today,
        "last_sync_at": view.last_sync_at,
        "simulated_date": c.clock.is_simulated,
        "data_source": {"mode": ds.mode, "label": ds.upload_name if ds.mode == "upload" else ds.onedrive_root,
                        "uploaded_at": ds.uploaded_at if ds.mode == "upload" else None},
        "kpis": {
            "projects": len(view.projects),
            **{h.value: health.get(h.value, 0) for h in HealthStatus},
            "open_p1": sum(1 for p in attention if p.priority is Priority.P1),
            "open_p2": sum(1 for p in attention if p.priority is Priority.P2),
            "follow_ups": len(view.follow_ups),
            "red_tracks": red_tracks,
        },
        "projects": cards,
        "action_center": action_center(view.projects, attention, view.follow_ups, view.today),
        "trend": [{"date": d, "avg_score": round(sum(v) / len(v), 1), "projects": len(v)}
                  for d, v in sorted(trend.items())],
    }


@app.get("/api/projects/{code}")
def project_detail(user: Viewer, code: str, c: Container = Depends(get_container)) -> dict[str, Any]:
    summary = next((s for s in c.history.latest_summaries() if s.code == code), None)
    if summary is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found or not synced yet")
    today = summary.as_of
    problems = c.problems.list_unresolved(code)
    current = summary.sprint
    items = c.history.sprint_items(code, current.key) if current else []
    standups = [m for m in c.history.load_standups(code, today - timedelta(days=45)) if m.meeting_date <= today]
    people = [(p.key, p.name) for p in summary.scorecard.people] if summary.scorecard else []
    trend = [
        {"date": d, "score": s.health_score,
         **({t.track.value: t.score for t in s.scorecard.tracks} if s.scorecard else {})}
        for d, s in c.history.health_trend(code)
    ]
    sources = next((src for src in c.config.load() if src.project.code == code), None)
    resolved = [p for p in c.problems.list_resolved_since(today - timedelta(days=14)) if p.project_code == code]
    names = {**c.history.resource_names(code),
             **({r.key: r.display_name for r in sources.project.resources} if sources else {})}
    return {
        "card": card_json(summary, problems),
        "alerts": [problem_json(p, today) for p in sorted(problems, key=lambda p: (p.priority, p.due_on))],
        "resolved": [problem_json(p, today) for p in resolved],
        "trend": trend,
        "sprints": sprint_history_json(c.history.sprint_history(code), today),
        "items": items_json(items, names),
        "people": people_json(items, names),
        "attendance": attendance_heatmap(standups, people),
        "config": None if sources is None else {
            "folder": sources.project.folder,
            "config_file": sources.config_file,
            "workbook": sources.metrics.path if sources.metrics else None,
            "qa_workbook": sources.metrics.qa_path if sources.metrics else None,
            "mom_folder": sources.mom.folder if sources.mom else None,
            "thresholds": asdict(sources.thresholds),
        },
    }


@app.get("/api/action-center")
def action_center_endpoint(user: Viewer, c: Container = Depends(get_container)) -> dict[str, Any]:
    view = c.today_view.execute()
    return action_center(view.projects, [*view.act_now, *view.attention], view.follow_ups, view.today)


@app.post("/api/problems/{problem_id}/status")
def update_status(user: Manager, problem_id: int, body: StatusUpdateIn,
                  c: Container = Depends(get_container)) -> dict[str, Any]:
    try:
        problem = c.update_status.execute(
            problem_id, body.status, actor=user.email[:100], note=body.note,
            follow_up_on=body.follow_up_on, defer_until=body.defer_until,
        )
    except ProblemNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Problem not found") from exc
    except InvalidTransition as exc:
        raise HTTPException(422, str(exc)) from exc
    return problem_json(problem, c.clock.today())


@app.get("/api/problems/{problem_id}/history")
def problem_history(user: Viewer, problem_id: int, c: Container = Depends(get_container)) -> list[dict[str, Any]]:
    return [event_json(e) for e in c.update_status.history(problem_id)]


@app.post("/api/sync")
def sync(user: Manager, project: str | None = None, c: Container = Depends(get_container)) -> dict[str, Any]:
    return _sync_json(c.run_daily(trigger=f"dashboard:{user.email}"[:40], only_project=project))


# ---------------------------------------------------------------------- signed-in user & access
class LoginIn(BaseModel):
    email: str
    password: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/auth/login", dependencies=[Auth])
def login(body: LoginIn, c: Container = Depends(get_container),
          client_ip: Annotated[str | None, Header(alias="X-Client-IP")] = None) -> dict[str, Any]:
    """Called by the dashboard's sign-in page (API key only - the person is not signed in yet)."""
    try:
        result = c.passwords.login(body.email, body.password, (client_ip or "").strip()[:64] or None)
    except RateLimited as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except SignInError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    except AccessDenied as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    return {"email": result.email, "name": result.display_name,
            "must_change_password": result.must_change_password, "session_since": result.session_since}


@app.post("/api/auth/change-password")
def change_password(user: CurrentUser, body: ChangePasswordIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    try:
        since = c.passwords.change_password(user, body.current_password, body.new_password)
    except RateLimited as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"session_since": since}


def _principal_json(p: Principal, c: Container) -> dict[str, Any]:
    pending = c.access.pending_request(p) if not p.has_access else None
    return {
        "email": p.email, "name": p.display_name, "role": p.role.value if p.role else None,
        "must_change_password": p.must_change_password,
        "role_label": ROLE_LABELS[p.role] if p.role else None, "source": p.source, "has_access": p.has_access,
        "pending_request": None if pending is None else {"requested_at": pending.requested_at},
        "pending_requests": len(c.access.list_requests("pending")) if p.can(Role.ADMIN) else 0,
        "allowed_domains": sorted(c.access.allowed_domains),
    }


class AccessRequestIn(BaseModel):
    note: str | None = None


@app.get("/api/me")
def me(user: CurrentUser, c: Container = Depends(get_container)) -> dict[str, Any]:
    return _principal_json(user, c)


@app.post("/api/access-requests")
def request_access(user: CurrentUser, body: AccessRequestIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    c.access.request_access(user, body.note)
    return _principal_json(user, c)


class PublicAccessRequestIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)


_PUBLIC_REQUESTS_PER_HOUR = 10
_public_requests: dict[str, deque[float]] = {}
_public_requests_lock = threading.Lock()


def _public_request_allowed(client_ip: str) -> bool:
    now = time.monotonic()
    with _public_requests_lock:
        recent = _public_requests.setdefault(client_ip, deque())
        while recent and now - recent[0] > 3600:
            recent.popleft()
        if len(recent) >= _PUBLIC_REQUESTS_PER_HOUR:
            return False
        recent.append(now)
        return True


@app.post("/api/access-requests/public", dependencies=[Auth])
def request_access_public(body: PublicAccessRequestIn, c: Container = Depends(get_container),
                          client_ip: Annotated[str | None, Header(alias="X-Client-IP")] = None) -> dict[str, Any]:
    """From the sign-in page (API key only). The same answer whether or not the person already has access."""
    if not _public_request_allowed((client_ip or "").strip()[:64] or "unknown"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests from this network - try again later.")
    try:
        c.passwords.check_policy(body.email, body.password)
    except PasswordPolicyError as exc:
        raise HTTPException(422, str(exc)) from exc
    request = _admin_call(lambda: c.access.request_access_by_email(body.email, body.name, body.note))
    if request is not None:
        c.passwords.set_for_request(request.email, body.password)
    return {"status": "received"}


class NewUserIn(BaseModel):
    email: str
    role: Role
    name: str | None = None


class UserUpdateIn(BaseModel):
    role: Role | None = None
    active: bool | None = None


class ApproveIn(BaseModel):
    role: Role = Role.VIEWER


class DenyIn(BaseModel):
    note: str | None = None


def _admin_call(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except AccessRuleViolation as exc:
        raise HTTPException(422, str(exc)) from exc
    except AccessDenied as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc.args[0] if exc.args else "Not found")) from exc


def _user_json(u: UserView, passwords: dict[str, PasswordStatus]) -> dict[str, Any]:
    status_ = passwords.get(u.email)
    return {**asdict(u), "role": u.role.value, "role_label": ROLE_LABELS[u.role],
            "password": status_.state if status_ else "none",
            "locked_until": status_.locked_until if status_ else None}


def _admin_state(c: Container, temporary: tuple[str, str] | None = None) -> dict[str, Any]:
    passwords = c.passwords.statuses()
    return {
        "temporary_password": None if temporary is None else {"email": temporary[0], "password": temporary[1]},
        "users": [_user_json(u, passwords) for u in c.access.list_users()],
        "requests": [asdict(r) for r in c.access.list_requests("pending")],
        "audit": [asdict(a) for a in c.access.audit_log(50)],
        "roles": [{"value": r.value, "label": ROLE_LABELS[r]} for r in Role],
        "allowed_domains": sorted(c.access.allowed_domains),
    }


def _with_password(c: Container, actor: Principal, email: str) -> tuple[str, str] | None:
    password = _admin_call(lambda: c.passwords.ensure(actor, email))
    return None if password is None else (email, password)


@app.get("/api/admin/access")
def admin_access(user: Admin, c: Container = Depends(get_container)) -> dict[str, Any]:
    return _admin_state(c)


@app.post("/api/admin/users")
def admin_add_user(user: Admin, body: NewUserIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    added = _admin_call(lambda: c.access.add_user(user, body.email, body.role, body.name))
    return _admin_state(c, _with_password(c, user, added.email))


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(user: Admin, user_id: int, body: UserUpdateIn,
                      c: Container = Depends(get_container)) -> dict[str, Any]:
    _admin_call(lambda: c.access.update_user(user, user_id, role=body.role, active=body.active))
    return _admin_state(c)


@app.delete("/api/admin/users/{user_id}")
def admin_remove_user(user: Admin, user_id: int, c: Container = Depends(get_container)) -> dict[str, Any]:
    removed = _admin_call(lambda: c.access.get_user(user_id))
    _admin_call(lambda: c.access.remove_user(user, user_id))
    c.passwords.forget(removed.email)
    return _admin_state(c)


@app.post("/api/admin/users/{user_id}/reset-password")
def admin_reset_password(user: Admin, user_id: int, c: Container = Depends(get_container)) -> dict[str, Any]:
    target = _admin_call(lambda: c.access.get_user(user_id))
    password = _admin_call(lambda: c.passwords.reset(user, target.email))
    return _admin_state(c, (target.email, password))


@app.post("/api/admin/access-requests/{request_id}/approve")
def admin_approve(user: Admin, request_id: int, body: ApproveIn,
                  c: Container = Depends(get_container)) -> dict[str, Any]:
    added = _admin_call(lambda: c.access.approve(user, request_id, body.role))
    return _admin_state(c, _with_password(c, user, added.email))


@app.post("/api/admin/access-requests/{request_id}/deny")
def admin_deny(user: Admin, request_id: int, body: DenyIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    request = _admin_call(lambda: c.access.get_pending_request(request_id))
    _admin_call(lambda: c.access.deny(user, request_id, body.note))
    if not c.access.has_account(request.email):
        c.passwords.forget(request.email)  # the password chosen with the request
    return _admin_state(c)


def _sync_json(result: SyncRunResult) -> dict[str, Any]:
    return {
        "run_id": result.run_id,
        "ok": result.ok,
        "projects": [{"code": p.project_code, "ok": p.ok, "detections": p.detections, "error": p.error}
                     for p in result.projects],
    }


# ---------------------------------------------------------------------- data source (folder or ZIP)
class FolderIn(BaseModel):
    path: str


class ActivateIn(BaseModel):
    mode: SourceMode


def _source_json(c: Container) -> dict[str, Any]:
    ds = c.data_source.get()
    reports = c.config.discovery_report()
    return {
        "mode": ds.mode,
        "active_root": ds.active_root,
        "onedrive_root": ds.onedrive_root,
        "onedrive_available": bool(ds.onedrive_root and Path(ds.onedrive_root).is_dir()),
        "upload": None if not ds.upload_root else {
            "name": ds.upload_name, "uploaded_at": ds.uploaded_at, "root": ds.upload_root,
            "available": Path(ds.upload_root).is_dir(),
        },
        "changed_at": ds.changed_at,
        "projects": sorted(r.folder for r in reports if r.included and r.path),
        "upload_max_mb": c.settings.upload_max_mb,
    }


def _inspect_folder(c: Container, raw_path: str) -> tuple[Path, dict[str, Any]]:
    path = Path(raw_path.strip().strip('"').strip())
    if not raw_path.strip() or not path.is_absolute():
        raise HTTPException(422, "Enter the full folder path, e.g. C:\\Users\\you\\OneDrive - Org\\GP_Sprint Metrics - Team")
    if not path.is_dir():
        raise HTTPException(422, f"Folder not found or not accessible: {path}")
    preview = PortfolioConfigRepository(c.config.config_dir, str(path), {"ENGAGEIQ_ONEDRIVE_ROOT": str(path)})
    reports = [r for r in preview.discovery_report() if r.path]  # folders actually under this root
    return path, {
        "path": str(path),
        "projects": [{"folder": r.folder, "reason": r.reason} for r in reports if r.included],
        "skipped": [{"folder": r.folder, "reason": r.reason} for r in reports if not r.included],
    }


@app.get("/api/source")
def get_source(user: Manager, c: Container = Depends(get_container)) -> dict[str, Any]:
    return _source_json(c)


@app.post("/api/source/check")
def check_folder(user: Admin, body: FolderIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    return _inspect_folder(c, body.path)[1]


@app.post("/api/source/onedrive")
def use_folder(user: Admin, body: FolderIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    path, preview = _inspect_folder(c, body.path)
    if not preview["projects"]:
        raise HTTPException(422, "No project folders with a sprint metrics workbook or MOM folder were found there.")
    c.data_source.use_onedrive(str(path))
    result = c.run_daily(trigger="source:folder")
    return {"source": _source_json(c), "sync": _sync_json(result)}


@app.post("/api/source/upload")
def upload_zip(user: Admin, file: UploadFile = File(...), c: Container = Depends(get_container)) -> dict[str, Any]:
    name = Path(file.filename or "upload.zip").name
    if not name.lower().endswith(".zip"):
        raise HTTPException(422, "Upload a .zip file containing one folder per project.")
    limit = c.settings.upload_max_mb * 1024 * 1024
    incoming = c.uploads.base / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=incoming) as spool:
        size = 0
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                    f"The ZIP is larger than {c.settings.upload_max_mb} MB.")
            spool.write(chunk)
        spool.seek(0)
        try:
            extracted = c.uploads.extract(spool, name, c.config.portfolio().workbook_patterns)
        except UploadError as exc:
            raise HTTPException(422, str(exc)) from exc
    c.data_source.use_upload(str(extracted.projects_root), name)
    result = c.run_daily(trigger="source:upload")
    return {
        "source": _source_json(c),
        "sync": _sync_json(result),
        "upload": {"files": extracted.files, "skipped": extracted.skipped, "size_mb": round(size / 1048576, 1)},
    }


@app.post("/api/source/activate")
def activate_source(user: Admin, body: ActivateIn, c: Container = Depends(get_container)) -> dict[str, Any]:
    ds = c.data_source.get()
    root = ds.upload_root if body.mode == "upload" else ds.onedrive_root
    if not root or not Path(root).is_dir():
        raise HTTPException(422, "That data source is not available - choose a folder or upload a ZIP first.")
    c.data_source.activate(body.mode)
    result = c.run_daily(trigger=f"source:{body.mode}")
    return {"source": _source_json(c), "sync": _sync_json(result)}


@app.get("/api/settings")
def settings(user: Manager, c: Container = Depends(get_container)) -> dict[str, Any]:
    s = c.settings
    loaded = c.config.load()
    definitions = c.config.rules_for(loaded[0].project.code) if loaded else {}
    rules = []
    for rule in c.executor.rules:
        d = definitions.get(rule.rule_id)
        rules.append({
            "id": rule.rule_id, "name": rule.name, "track": rule.track.value, "description": rule.description,
            "enabled": bool(d and d.settings.enabled), "priority": d.settings.priority.name if d else None,
            "params": {k: v for k, v in (d.settings.params.items() if d else []) if k not in ("signals", "ignore")},
        })
    return {
        "data_source": _source_json(c),
        "config_dir": str(c.config.projects_dir),
        "schedule": {"cron": s.sync_cron, "timezone": s.sync_timezone},
        "discovery": [asdict(d) for d in c.config.discovery_report()],
        "health_rules": c.config.portfolio().health_rules.model_dump(by_alias=True, exclude_none=True),
        "rules": rules,
        "recent_runs": c.runs.recent_runs(10),
    }
