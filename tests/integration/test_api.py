from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.bootstrap import Container
from app.presentation.api.main import app, get_container
from app.presentation.api.security import issue_identity
from tests.integration.onedrive import (
    ADMIN,
    IDENTITY_SECRET,
    build_tree,
    identity,
    make_container,
    write_metrics_workbook,
)

KEY = "k" * 32
AUTH: dict[str, str] = {}  # API key + a fresh admin identity, refreshed for every test


@pytest.fixture()
def container(tmp_path: Path) -> Iterator[Container]:
    build_tree(tmp_path)
    c = make_container(tmp_path, date(2025, 3, 12), api_key=SecretStr(KEY))
    c.run_daily(trigger="test")
    AUTH.clear()
    AUTH.update({"X-API-Key": KEY, **identity()})
    app.dependency_overrides[get_container] = lambda: c
    yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def client(container: Container) -> TestClient:
    return TestClient(app)


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/portfolio", "/api/projects/TST", "/api/action-center", "/api/settings",
                                  "/api/problems/1/history"])
def test_endpoints_require_the_key(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get(path, headers=AUTH).status_code == 200
    assert client.post("/api/sync", headers={"X-API-Key": "wrong"}).status_code == 401


def test_portfolio(client: TestClient) -> None:
    body = client.get("/api/portfolio", headers=AUTH).json()
    assert body["as_of"] == "2025-03-12" and body["simulated_date"] is True
    assert body["kpis"]["projects"] == 2 and body["kpis"]["critical"] == 1
    assert body["kpis"]["red_tracks"] == {"commitment": 1, "delivery": 1, "resource": 1}
    assert body["kpis"]["open_p1"] >= 1
    cards = {c["code"]: c for c in body["projects"]}
    assert set(cards) == {"TST", "BRK"}
    tst = cards["TST"]
    assert tst["health"] == "critical" and tst["health_score"] is not None
    assert set(tst["tracks"]) == {"commitment", "delivery", "resource"}
    assert tst["tracks"]["delivery"]["status"] == "red"
    assert tst["sprint"]["name"] == "TST Sprint 5" and tst["alerts"]
    assert body["projects"][0]["code"] == "TST"  # lowest score first, no-score projects last
    assert body["action_center"]["critical_projects"][0]["code"] == "TST"


def test_project_detail(client: TestClient) -> None:
    body = client.get("/api/projects/TST", headers=AUTH).json()
    assert body["card"]["code"] == "TST"
    assert {a["rule_id"] for a in body["alerts"]} >= {"R08", "R18", "R21"}
    assert {i["id"] for i in body["items"]} == {"100", "101", "102"}
    assert len(body["attendance"]["dates"]) == 3 and len(body["attendance"]["rows"]) == 3
    assert [s["name"] for s in body["sprints"]] == ["TST Sprint 4", "TST Sprint 5"]
    assert body["sprints"][1]["crc"] == 14
    config = body["config"]
    assert config["folder"] == "TST" and config["workbook"].endswith("TST - Sprint Metrics.xlsx")
    assert "jira" not in config and config["thresholds"]["max_crc_count"] == 10
    assert client.get("/api/projects/NOPE", headers=AUTH).status_code == 404


def test_action_center(client: TestClient) -> None:
    body = client.get("/api/action-center", headers=AUTH).json()
    assert set(body["concerns"]) >= {"commitment", "delivery", "resource"}
    assert body["total"] == sum(len(v) for v in body["concerns"].values())
    assert any(p["rule_id"] == "R18" for p in body["concerns"]["delivery"])


def test_status_change_round_trip(client: TestClient) -> None:
    alerts = client.get("/api/projects/TST", headers=AUTH).json()["alerts"]
    pid = next(a["id"] for a in alerts if a["rule_id"] == "R08")
    url = f"/api/problems/{pid}/status"
    assert client.post(url, headers=AUTH, json={"status": "bogus"}).status_code == 422
    assert client.post(url, headers=AUTH, json={"status": "deferred"}).status_code == 422  # needs reason + date
    ok = client.post(url, headers=AUTH, json={"status": "acknowledged", "note": "on it"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "acknowledged" and body["last_note"] == "on it"
    assert body["follow_up_on"] == "2025-03-13"  # one working day later
    history = client.get(f"/api/problems/{pid}/history", headers=AUTH).json()
    assert [e["event"] for e in history] == ["detected", "status_changed"]
    assert history[-1]["to"] == "acknowledged" and history[-1]["actor"] == "admin@relevantz.com"
    detail = client.get("/api/projects/TST", headers=AUTH).json()
    assert next(a for a in detail["alerts"] if a["id"] == pid)["status"] == "acknowledged"
    assert client.post("/api/problems/999999/status", headers=AUTH,
                       json={"status": "acknowledged"}).status_code == 404


def test_sync_endpoint(client: TestClient) -> None:
    body = client.post("/api/sync", params={"project": "TST"}, headers=AUTH).json()
    assert body["ok"] and [p["code"] for p in body["projects"]] == ["TST"]


def test_settings(client: TestClient) -> None:
    body = client.get("/api/settings", headers=AUTH).json()
    discovery = {d["folder"]: d for d in body["discovery"]}
    assert not discovery["Archive"]["included"] and discovery["TST"]["included"]
    assert len(body["rules"]) == 23
    assert {r["track"] for r in body["rules"]} == {"commitment", "delivery", "resource"}
    assert all("signals" not in r["params"] for r in body["rules"])
    assert body["recent_runs"] and "jira_rest_configured" not in body
    assert body["data_source"]["mode"] == "onedrive" and body["data_source"]["projects"] == ["BRK", "TST"]


def test_without_key_only_local_requests_are_served(tmp_path: Path) -> None:
    build_tree(tmp_path)
    c = make_container(tmp_path, date(2025, 3, 12))
    app.dependency_overrides[get_container] = lambda: c
    try:
        assert TestClient(app).get("/api/action-center", headers=identity()).status_code == 200  # "testclient"
        remote = TestClient(app, client=("10.1.2.3", 50000))
        assert remote.get("/api/action-center", headers={"X-API-Key": "x", **identity()}).status_code == 503
        assert remote.get("/api/health").status_code == 200
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------- sign-in identity and roles
def test_password_sign_in_flow(client: TestClient) -> None:
    key_only = {"X-API-Key": KEY}
    member = "member@relevantz.com"
    assert client.post("/api/auth/login", json={"email": member, "password": "x"}).status_code == 401  # API key
    added = client.post("/api/admin/users", headers=AUTH, json={"email": member, "role": "manager"}).json()
    temp = added["temporary_password"]
    assert temp["email"] == member and len(temp["password"]) == 14
    row = next(u for u in added["users"] if u["email"] == member)
    assert row["password"] == "temporary" and row["locked_until"] is None

    bad = client.post("/api/auth/login", headers=key_only, json={"email": member, "password": "wrong-one"})
    assert bad.status_code == 401 and bad.json()["detail"].startswith("Wrong e-mail or password")
    ok = client.post("/api/auth/login", headers={**key_only, "X-Client-IP": "1.2.3.4"},
                     json={"email": member, "password": temp["password"]}).json()
    assert ok["email"] == member and ok["must_change_password"] is True
    session = {"X-API-Key": KEY, **identity(member, since=ok["session_since"])}

    me = client.get("/api/me", headers=session).json()
    assert me["must_change_password"] is True and me["role"] == "manager"
    blocked = client.get("/api/portfolio", headers=session)
    assert blocked.status_code == 403 and "password" in blocked.json()["detail"]
    weak = client.post("/api/auth/change-password", headers=session,
                       json={"current_password": temp["password"], "new_password": "short"})
    assert weak.status_code == 422
    changed = client.post("/api/auth/change-password", headers=session,
                          json={"current_password": temp["password"], "new_password": "My own pass 2026"})
    assert changed.status_code == 200
    assert client.get("/api/portfolio", headers=session).status_code == 401  # old session signed out
    fresh = {"X-API-Key": KEY, **identity(member, since=changed.json()["session_since"])}
    assert client.get("/api/portfolio", headers=fresh).status_code == 200

    reset = client.post(f"/api/admin/users/{row['id']}/reset-password", headers=AUTH).json()
    assert reset["temporary_password"]["email"] == member
    assert client.get("/api/portfolio", headers=fresh).status_code == 401  # reset signs them out
    assert client.post("/api/admin/users/99999/reset-password", headers=AUTH).status_code == 404
    assert client.post(f"/api/admin/users/{row['id']}/reset-password", headers=fresh).status_code in {401, 403}
    assert {"password_reset", "password_changed"} <= {a["action"] for a in reset["audit"]}

    removed = client.delete(f"/api/admin/users/{row['id']}", headers=AUTH)
    assert removed.status_code == 200
    gone = client.post("/api/auth/login", headers=key_only,
                       json={"email": member, "password": reset["temporary_password"]["password"]})
    assert gone.status_code == 401  # password deleted with the user


def _as(email: str, **kw: object) -> dict[str, str]:
    return {"X-API-Key": KEY, **identity(email, **kw)}  # type: ignore[arg-type]


def _first_sign_in(client: TestClient, state: dict[str, Any], email: str) -> dict[str, str]:
    """Signs in with the temporary password from ``state`` and sets an own password; returns the session."""
    temp = state["temporary_password"]["password"]
    ok = client.post("/api/auth/login", headers={"X-API-Key": KEY}, json={"email": email, "password": temp}).json()
    changed = client.post("/api/auth/change-password", headers=_as(email, since=ok["session_since"]),
                          json={"current_password": temp, "new_password": "Own password 2026"})
    assert changed.status_code == 200, changed.text
    return _as(email, since=changed.json()["session_since"])


def test_identity_is_required_and_verified(client: TestClient) -> None:
    assert client.get("/api/portfolio", headers={"X-API-Key": KEY}).status_code == 401
    forged = {"X-API-Key": KEY, "X-EngageIQ-Identity": issue_identity(ADMIN, "w" * 40)}
    assert client.get("/api/portfolio", headers=forged).status_code == 401
    expired = {"X-API-Key": KEY, "X-EngageIQ-Identity": issue_identity(ADMIN, IDENTITY_SECRET, lifetime=-120)}
    assert client.get("/api/portfolio", headers=expired).status_code == 401
    too_long = {"X-API-Key": KEY, "X-EngageIQ-Identity": issue_identity(ADMIN, IDENTITY_SECRET, lifetime=3600)}
    assert client.get("/api/portfolio", headers=too_long).status_code == 401


def test_other_domains_guests_and_local_mode_are_refused(client: TestClient) -> None:
    assert client.get("/api/me", headers=_as("someone@gmail.com")).status_code == 403
    assert client.get("/api/me", headers=_as("guest_x.com#EXT#@relevantz.com")).status_code == 403
    assert client.get("/api/me", headers=_as("me@laptop", local=True)).status_code == 403  # not allowed here


def test_unknown_user_can_request_access_and_admin_approves(client: TestClient) -> None:
    newbie = "new.person@relevantz.com"
    me = client.get("/api/me", headers=_as(newbie, name="New Person")).json()
    assert me["has_access"] is False and me["role"] is None and me["pending_request"] is None
    assert client.get("/api/portfolio", headers=_as(newbie)).status_code == 403
    requested = client.post("/api/access-requests", headers=_as(newbie, name="New Person"), json={"note": "DM"})
    assert requested.json()["pending_request"] is not None
    client.post("/api/access-requests", headers=_as(newbie), json={})  # idempotent

    state = client.get("/api/admin/access", headers=AUTH).json()
    [request] = state["requests"]
    assert request["email"] == newbie and request["note"] == "DM"
    assert any(u["email"] == ADMIN and u["source"] == "bootstrap" for u in state["users"])
    state = client.post(f"/api/admin/access-requests/{request['id']}/approve", headers=AUTH,
                        json={"role": "viewer"}).json()
    assert state["requests"] == [] and any(u["email"] == newbie and u["role"] == "viewer" for u in state["users"])
    assert {a["action"] for a in state["audit"]} >= {"access_requested", "access_granted"}

    viewer = _first_sign_in(client, state, newbie)
    assert client.get("/api/me", headers=viewer).json()["role"] == "viewer"
    assert client.get("/api/portfolio", headers=viewer).status_code == 200
    pid = client.get("/api/projects/TST", headers=viewer).json()["alerts"][0]["id"]
    assert client.post(f"/api/problems/{pid}/status", headers=viewer, json={"status": "acknowledged"}).status_code == 403
    assert client.post("/api/sync", headers=viewer).status_code == 403
    assert client.get("/api/settings", headers=viewer).status_code == 403
    assert client.get("/api/admin/access", headers=viewer).status_code == 403


def test_public_request_with_own_password_then_admin_approves(client: TestClient) -> None:
    newbie = "public.person@relevantz.com"
    pw = "Chosen password 7"
    key = {"X-API-Key": KEY, "X-Client-IP": "10.1.2.3"}
    body = {"email": newbie, "password": pw, "name": "Public Person", "note": "QA lead"}
    assert client.post("/api/access-requests/public", json=body).status_code == 401  # API key required
    assert client.post("/api/access-requests/public", headers=key,
                       json={**body, "password": "short1"}).status_code == 422
    assert client.post("/api/access-requests/public", headers=key, json=body).json() == {"status": "received"}
    # a second request for the same address must not replace the chosen password
    client.post("/api/access-requests/public", headers=key, json={**body, "password": "Attacker pass 99"})
    assert client.post("/api/access-requests/public", headers=key,
                       json={"email": "x@gmail.com", "password": pw}).status_code == 422

    login = {"email": newbie, "password": pw}
    waiting = client.post("/api/auth/login", headers={"X-API-Key": KEY}, json=login)
    assert waiting.status_code == 403 and "waiting" in waiting.json()["detail"]
    assert client.get("/api/me", headers=AUTH).json()["pending_requests"] == 1

    [request] = client.get("/api/admin/access", headers=AUTH).json()["requests"]
    state = client.post(f"/api/admin/access-requests/{request['id']}/approve", headers=AUTH,
                        json={"role": "admin"}).json()
    assert state["temporary_password"] is None  # they already chose their own
    ok = client.post("/api/auth/login", headers={"X-API-Key": KEY}, json=login).json()
    assert ok["must_change_password"] is False
    new_admin = _as(newbie, since=ok["session_since"])
    assert client.get("/api/me", headers=new_admin).json()["role"] == "admin"
    assert client.get("/api/admin/access", headers=new_admin).status_code == 200

    client.post("/api/access-requests/public", headers=key, json={"email": "other@relevantz.com", "password": pw})
    [request] = client.get("/api/admin/access", headers=AUTH).json()["requests"]
    client.post(f"/api/admin/access-requests/{request['id']}/deny", headers=AUTH, json={"note": "Not on MSB"})
    denied = client.post("/api/auth/login", headers={"X-API-Key": KEY}, json={"email": "other@relevantz.com", "password": pw})
    assert denied.status_code == 401  # their password was discarded with the request


def test_manager_and_admin_permissions(client: TestClient) -> None:
    manager = "lead@relevantz.com"
    state = client.post("/api/admin/users", headers=AUTH, json={"email": "Lead@Relevantz.com", "role": "manager"})
    headers = _first_sign_in(client, state.json(), manager)
    pid = client.get("/api/projects/TST", headers=headers).json()["alerts"][0]["id"]
    assert client.post(f"/api/problems/{pid}/status", headers=headers, json={"status": "acknowledged"}).status_code == 200
    assert client.get("/api/settings", headers=headers).status_code == 200
    assert client.post("/api/source/check", headers=headers, json={"path": "C:/"}).status_code == 403
    assert client.post("/api/admin/users", headers=headers, json={"email": "x@relevantz.com", "role": "viewer"}
                       ).status_code == 403


def test_admin_rules(client: TestClient) -> None:
    bad = client.post("/api/admin/users", headers=AUTH, json={"email": "x@gmail.com", "role": "viewer"})
    assert bad.status_code == 422 and "@relevantz.com" in bad.json()["detail"]
    assert client.post("/api/admin/users", headers=AUTH, json={"email": ADMIN, "role": "viewer"}).status_code == 422
    state = client.post("/api/admin/users", headers=AUTH, json={"email": "boss@relevantz.com", "role": "admin"}).json()
    boss = next(u for u in state["users"] if u["email"] == "boss@relevantz.com")
    boss_session = _first_sign_in(client, state, "boss@relevantz.com")
    # An admin cannot change or remove their own access (no self-lockout).
    assert client.patch(f"/api/admin/users/{boss['id']}", headers=boss_session,
                        json={"active": False}).status_code == 422
    state = client.patch(f"/api/admin/users/{boss['id']}", headers=AUTH, json={"role": "viewer", "active": False}).json()
    boss = next(u for u in state["users"] if u["email"] == "boss@relevantz.com")
    assert boss["role"] == "viewer" and boss["active"] is False
    assert client.get("/api/portfolio", headers=boss_session).status_code == 403  # disabled
    state = client.delete(f"/api/admin/users/{boss['id']}", headers=AUTH).json()
    assert all(u["email"] != "boss@relevantz.com" for u in state["users"])
    assert client.delete("/api/admin/users/99999", headers=AUTH).status_code == 404
    assert [a["action"] for a in state["audit"]][:3] == ["access_removed", "access_updated", "password_changed"]


# ---------------------------------------------------------------------- data source: folder / ZIP upload
def _zip_of(folder: Path, prefix: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in folder.rglob("*"):
            if path.is_file():
                zf.write(path, prefix + path.relative_to(folder).as_posix())
    return buffer.getvalue()


def test_source_endpoints_require_the_key(client: TestClient) -> None:
    assert client.get("/api/source").status_code == 401
    assert client.post("/api/source/check", json={"path": "C:/"}).status_code == 401
    assert client.post("/api/source/upload", files={"file": ("a.zip", b"x")}).status_code == 401


def test_check_and_switch_folder(client: TestClient, tmp_path: Path) -> None:
    assert client.post("/api/source/check", headers=AUTH, json={"path": "relative/path"}).status_code == 422
    assert client.post("/api/source/check", headers=AUTH, json={"path": str(tmp_path / "nope")}).status_code == 422
    preview = client.post("/api/source/check", headers=AUTH, json={"path": str(tmp_path / "OneDrive")}).json()
    assert {p["folder"] for p in preview["projects"]} == {"TST", "BRK"}
    assert {s["folder"] for s in preview["skipped"]} == {"Archive"}

    other = tmp_path / "Other Team"
    (other / "Solo").mkdir(parents=True)
    write_metrics_workbook(other / "Solo" / "Solo - Sprint Metrics.xlsx")
    empty = tmp_path / "Empty"
    empty.mkdir()
    assert client.post("/api/source/onedrive", headers=AUTH, json={"path": str(empty)}).status_code == 422
    body = client.post("/api/source/onedrive", headers=AUTH, json={"path": f'"{other}"'}).json()
    assert body["source"]["mode"] == "onedrive" and body["source"]["onedrive_root"] == str(other)
    assert body["sync"]["ok"] and [p["code"] for p in body["sync"]["projects"]] == ["SOLO"]
    cards = client.get("/api/portfolio", headers=AUTH).json()["projects"]
    assert [c["code"] for c in cards] == ["SOLO"]  # projects of the previous folder drop off


def test_upload_zip_becomes_active_source_and_can_switch_back(client: TestClient, tmp_path: Path) -> None:
    payload = _zip_of(tmp_path / "OneDrive" / "TST", prefix="Team/Uploaded TST/")
    response = client.post("/api/source/upload", headers=AUTH,
                           files={"file": ("GP metrics.zip", payload, "application/zip")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"]["mode"] == "upload" and body["source"]["upload"]["name"] == "GP metrics.zip"
    assert body["source"]["projects"] == ["Uploaded TST"] and body["upload"]["files"] == 5
    assert [p["code"] for p in body["sync"]["projects"]] == ["UPLOADED-TST"] and body["sync"]["ok"]
    portfolio = client.get("/api/portfolio", headers=AUTH).json()
    assert [c["code"] for c in portfolio["projects"]] == ["UPLOADED-TST"]
    assert portfolio["data_source"] == {"mode": "upload", "label": "GP metrics.zip",
                                        "uploaded_at": body["source"]["upload"]["uploaded_at"]}

    back = client.post("/api/source/activate", headers=AUTH, json={"mode": "onedrive"}).json()
    assert back["source"]["mode"] == "onedrive" and {p["code"] for p in back["sync"]["projects"]} == {"TST", "BRK"}
    assert client.post("/api/source/activate", headers=AUTH, json={"mode": "cloud"}).status_code == 422


def test_upload_rejects_bad_archives(client: TestClient) -> None:
    assert client.post("/api/source/upload", headers=AUTH,
                       files={"file": ("metrics.xlsx", b"x")}).status_code == 422
    assert client.post("/api/source/upload", headers=AUTH,
                       files={"file": ("broken.zip", b"not a zip")}).json()["detail"].startswith("The file is not")
    slip = io.BytesIO()
    with zipfile.ZipFile(slip, "w") as zf:
        zf.writestr("../../escape.txt", "x")
    response = client.post("/api/source/upload", headers=AUTH, files={"file": ("evil.zip", slip.getvalue())})
    assert response.status_code == 422 and "Unsafe" in response.json()["detail"]
    assert client.get("/api/source", headers=AUTH).json()["mode"] == "onedrive"  # unchanged
