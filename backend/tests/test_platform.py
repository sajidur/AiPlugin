"""Checks for the platform features: admin sign-in, server keys and token minting, guarded configuration
routes, the audit trail, rate and size limits, request ids and headers, and the production checklist.

Runs without Ollama, a database server or the network. Run from the backend folder:

    .venv/Scripts/python.exe tests/test_platform.py     (or: python -m pytest tests)
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_DB = Path(tempfile.mkdtemp()) / "platform-test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"
os.environ["APP_ENV"] = "development"
os.environ["ADMIN_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jwt  # noqa: E402
from cryptography.fernet import Fernet  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app import bootstrap, main, manage  # noqa: E402
from app.config import Settings  # noqa: E402

client = TestClient(main.app)
main.log.setLevel("WARNING")
ADMIN_KEY = "k" * 32


def sign_in(key: str = "") -> dict:
    response = client.post("/api/admin/session", json={"key": key})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def user_token(workspace: str, roles: list[str], headers: dict | None = None):
    return client.post("/api/tokens", headers=headers or {},
                       json={"workspace_id": workspace, "user_id": "u-" + "-".join(roles), "roles": roles})


def bearer(response) -> dict:
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


class closed_sign_in:
    """ADMIN_API_KEY set: the dashboard and token minting need keys (as in production)."""

    def __enter__(self):
        main.settings.admin_api_key = ADMIN_KEY

    def __exit__(self, *exc):
        main.settings.admin_api_key = ""


def test_development_sign_in_and_guarded_routes():
    assert client.get("/api/admin/status").json() == {"version": main.APP_VERSION, "environment": "development",
                                                       "sign_in": "open"}
    assert client.get("/api/workspaces").status_code == 401
    assert client.post("/api/workspaces", json={"name": "Nope"}).status_code == 401
    admin = sign_in()
    created = client.post("/api/workspaces", json={"name": "Acme ERP"}, headers=admin).json()
    ws = created["public_id"]
    assert created["server_key"].startswith("qpk_") and len(created["server_key"]) > 40
    assert any(w["public_id"] == ws for w in client.get("/api/workspaces", headers=admin).json())

    staff = bearer(user_token(ws, ["staff"]))
    ws_admin = bearer(user_token(ws, ["admin"]))
    for path in ("sources", "policies", "endpoints", "observed-endpoints", "pages", "keys", "audit-events",
                 "rules", "actions", "documents"):
        url = f"/api/workspaces/{ws}/{path}"
        assert client.get(url).status_code == 401, path
        assert client.get(url, headers=staff).status_code == 403, path
        assert client.get(url, headers=admin).status_code == 200, path
        assert client.get(url, headers=ws_admin).status_code == 200, path
    assert client.post("/api/discovery/openapi", json={"base_url": "https://example.com"}).status_code == 401
    other = client.post("/api/workspaces", json={"name": "Other"}, headers=admin).json()["public_id"]
    assert client.get(f"/api/workspaces/{other}/sources", headers=ws_admin).status_code == 403  # another workspace
    # A dashboard session is not a widget token
    assert client.post("/api/search", headers=admin, json={"workspace_id": ws, "question": "sales by month"}).status_code == 401
    assert client.get("/api/admin/checks", headers=staff).status_code == 401
    checks = client.get("/api/admin/checks", headers=admin).json()
    assert checks["environment"] == "development" and any("JWT_SECRET" in p for p in checks["problems"])


def test_server_keys_and_token_minting():
    admin = sign_in()
    created = client.post("/api/workspaces", json={"name": "Keys"}, headers=admin).json()
    ws, first_key = created["public_id"], created["server_key"]
    other = client.post("/api/workspaces", json={"name": "Keys 2"}, headers=admin).json()
    with closed_sign_in():
        assert client.get("/api/admin/status").json()["sign_in"] == "key"
        assert client.post("/api/admin/session", json={"key": ""}).status_code == 401
        assert client.post("/api/admin/session", json={"key": "wrong" * 8}).status_code == 401
        admin = sign_in(ADMIN_KEY)
        assert user_token(ws, ["staff"]).status_code == 401                       # no key
        assert user_token(ws, ["staff"], {"X-Api-Key": "qpk_" + "x" * 43}).status_code == 401
        assert user_token(ws, ["staff"], {"X-Api-Key": other["server_key"]}).status_code == 401  # another workspace
        minted = user_token(ws, ["staff"], {"X-Api-Key": first_key})
        assert minted.status_code == 200 and minted.json()["expires_in"] == 600
        claims = jwt.decode(minted.json()["access_token"], options={"verify_signature": False})
        assert claims["workspace"] == ws and claims["roles"] == ["staff"] and claims["aud"] == "querypilot-embed"
        assert user_token(ws, ["admin"], admin).status_code == 200                 # the dashboard's test token

        made = client.post(f"/api/workspaces/{ws}/keys", json={"name": "ERP production"}, headers=admin).json()
        assert made["key"].startswith("qpk_") and made["prefix"] == made["key"][:12]
        listed = client.get(f"/api/workspaces/{ws}/keys", headers=admin).json()
        assert {k["name"] for k in listed} == {"Default", "ERP production"}
        assert all("key" not in k and "key_hash" not in k for k in listed)
        assert next(k for k in listed if k["name"] == "Default")["last_used_at"]
        assert user_token(ws, ["staff"], {"X-Api-Key": made["key"]}).status_code == 200
        revoked = client.delete(f"/api/workspaces/{ws}/keys/{made['id']}", headers=admin).json()
        assert revoked["revoked"]
        assert user_token(ws, ["staff"], {"X-Api-Key": made["key"]}).status_code == 401

    events = client.get(f"/api/workspaces/{ws}/audit-events", headers=sign_in()).json()
    actions = [e["action"] for e in events]
    assert actions[:3] == ["key.revoke", "key.create", "workspace.create"], actions
    assert all(e["actor"] == "platform-admin" for e in events)
    assert "qpk_" not in str(events).replace(made["prefix"], "")  # only prefixes, never keys


def test_audit_of_configuration_changes():
    admin = sign_in()
    ws = client.post("/api/workspaces", json={"name": "Audit"}, headers=admin).json()["public_id"]
    source = client.post(f"/api/workspaces/{ws}/sources", headers=admin, json={
        "name": "ERP DB", "kind": "mysql", "config": {"url": "mysql+pymysql://reader@db.example.com/erp", "tables": ["orders"]},
        "credential": "db-password-123"}).json()
    client.post(f"/api/workspaces/{ws}/policies", headers=admin, json={"role": "staff", "allowed_source_ids": [source["id"]]})
    events = client.get(f"/api/workspaces/{ws}/audit-events", headers=admin).json()
    assert [e["action"] for e in events][:2] == ["policy.update", "source.create"]
    assert "db-password-123" not in str(events)


def test_limits_ids_and_headers():
    health = client.get("/health")
    assert health.json()["version"] == main.APP_VERSION and health.json()["database"] == "sqlite"
    assert len(health.headers["X-Request-ID"]) == 32 and health.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/health", headers={"X-Request-ID": "trace-12345678"}).headers["X-Request-ID"] == "trace-12345678"
    assert client.get("/health", headers={"X-Request-ID": "bad id\\n"}).headers["X-Request-ID"] != "bad id\\n"
    assert client.get("/ready").json() == {"status": "ready", "database": True}
    assert client.get("/api/admin/status").headers["Cache-Control"] == "no-store"

    main.settings.max_request_bytes = 200
    try:
        assert client.post("/api/admin/session", json={"key": "x" * 300}).status_code == 413
    finally:
        main.settings.max_request_bytes = 2_000_000

    main.settings.rate_limit_sign_in_per_minute = 2
    main.limiter.hits.clear()
    try:
        codes = [client.post("/api/admin/session", json={}).status_code for _ in range(3)]
        assert codes == [200, 200, 429], codes
        limited = client.post("/api/admin/session", json={})
        assert int(limited.headers["Retry-After"]) >= 1 and "Too many requests" in limited.json()["detail"]
    finally:
        main.settings.rate_limit_sign_in_per_minute = 10
        main.limiter.hits.clear()


def test_production_checklist():
    unsafe = Settings(_env_file=None, app_env="production", database_url="sqlite:///./x.db")
    problems = " ".join(unsafe.problems())
    for name in ("JWT_SECRET", "ADMIN_API_KEY", "CREDENTIAL_ENCRYPTION_KEY"):
        assert name in problems, problems
    assert not unsafe.api_docs and not unsafe.open_sign_in
    good = dict(_env_file=None, app_env="production", jwt_secret="j" * 48, admin_api_key="a" * 32,
                credential_encryption_key=Fernet.generate_key().decode(),
                backend_cors_origins="https://erp.example.com,https://admin.example.com",
                database_url="mysql+pymysql://querypilot@db.internal/querypilot")
    assert Settings(**good).problems() == [] and Settings(**good).advice() == []
    assert any("CORS" in p for p in Settings(**{**good, "backend_cors_origins": "*"}).problems())
    assert any("Fernet" in p for p in Settings(**{**good, "credential_encryption_key": "not-a-key"}).problems())
    assert any("https" in a for a in Settings(**{**good, "backend_cors_origins": "http://erp.example.com"}).advice())
    assert manage.main(["nope"]) == 2 and manage.check() == 0  # development: listed, not fatal


def test_first_start_secrets():
    folder = Path(tempfile.mkdtemp())
    path = folder / "secrets.env"
    created = bootstrap.ensure_secrets(path, environ={"JWT_SECRET": "from-the-environment"})
    assert sorted(created) == ["ADMIN_API_KEY", "CREDENTIAL_ENCRYPTION_KEY"]  # a value from the environment wins
    assert bootstrap.read_env_file(path) == created and path.read_text(encoding="utf-8").startswith("# Created")
    assert bootstrap.ensure_secrets(path, environ={"JWT_SECRET": "x"}) == {}  # later starts reuse the file
    assert sorted(bootstrap.ensure_secrets(path, environ={})) == ["JWT_SECRET"]
    blank = os.environ.pop("ADMIN_API_KEY")  # this file sets it to "": an environment variable beats the file
    try:
        stored = Settings(_env_file=path, app_env="production", backend_cors_origins="http://localhost:8000")
    finally:
        os.environ["ADMIN_API_KEY"] = blank
    assert stored.problems() == [] and stored.admin_api_key == created["ADMIN_API_KEY"]
    assert bootstrap.writable(folder) and "--no-access-log" in bootstrap.server_command()


def test_bundled_dashboard_and_widget():
    """The all-in-one image serves the dashboard and widget from the API's own port; API routes still win."""
    static = Path(tempfile.mkdtemp())
    (static / "embed").mkdir()
    (static / "_next" / "static").mkdir(parents=True)
    (static / "index.html").write_text("<html>QueryPilot dashboard</html>", encoding="utf-8")
    (static / "404.html").write_text("<html>Not found</html>", encoding="utf-8")
    (static / "embed" / "v1.js").write_text("/* widget */", encoding="utf-8")
    (static / "_next" / "static" / "app-1a2b.js").write_text("/* build */", encoding="utf-8")
    probe = """
from fastapi.testclient import TestClient
from app import main
main.log.setLevel("WARNING")
c = TestClient(main.app)
home = c.get("/"); widget = c.get("/embed/v1.js"); build = c.get("/_next/static/app-1a2b.js")
assert home.status_code == 200 and "QueryPilot dashboard" in home.text, home.text
assert widget.status_code == 200 and "javascript" in widget.headers["content-type"], widget.headers
assert widget.headers["cache-control"] == "public, max-age=300" and widget.headers["x-request-id"]
assert "immutable" in build.headers["cache-control"]
assert c.get("/api/admin/status").json()["sign_in"] == "open" and c.get("/health").json()["status"] == "ok"
assert c.get("/ready").status_code == 200 and c.get("/no-such-page").status_code == 404
assert c.get("/docs").status_code == 200  # development: the API docs route is still there
print("served")
"""
    env = {**os.environ, "STATIC_DIR": str(static), "APP_ENV": "development", "ADMIN_API_KEY": "",
           "DATABASE_URL": f"sqlite:///{(static / 'probe.db').as_posix()}"}
    result = subprocess.run([sys.executable, "-c", probe], cwd=Path(__file__).resolve().parents[1], env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0 and "served" in result.stdout, result.stderr[-2000:]
    assert client.get("/").json()["name"] == "QueryPilot"  # no dashboard bundled: the JSON front page


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok ", test.__name__)
    print(f"{len(tests)} checks passed")
