import json
import logging
import secrets
import re
import time
import uuid
from collections import deque
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text as sql_text
from sqlalchemy.orm import Session
from . import actions as actions_mod, knowledge, models, rules as rules_mod
from .ai import compile_plan, humanize, plan, recognized_values
from .learning import recall, record
from .navigation import clean_path, current_path, match_pages, navigation_target, page_link, remember_pages
from .config import settings
from .connectors import (call_api, discover_api, discover_database_schema, fetch_api, fetch_mysql, fetch_oracle,
                         fetch_sqlserver, normalize_api_base)
from .db import Base, engine, get_db
from .schemas import (ActionUpdate, AdminSignIn, DiscoveryRequest, DocumentCreate, EndpointSelection, FeedbackRequest,
                      GlossaryTest, KeyCreate, ObservationBatch, PageCreate, PageUpdate, PolicyCreate, SearchOutcome,
                      SearchRequest, SearchResponse, SourceCreate, TelemetryBatch, TokenRequest, WorkspaceCreate,
                      WorkspaceRulesBody)
from .security import (KEY_PREFIX, admin_session, get_identity, hash_key, issue_admin_session, issue_token, new_server_key,
                       same_secret)

APP_VERSION = "1.0.0"
ENVIRONMENT = "production" if settings.is_production else "development"
if settings.is_production and settings.problems():
    # Fail fast: an unsafe production configuration never starts serving.
    raise RuntimeError("QueryPilot will not start in production until these are fixed:\n- " + "\n- ".join(settings.problems()))

log = logging.getLogger("querypilot")
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    """One line per event: JSON for log collectors (LOG_FORMAT=json, the default), or plain text."""
    record_fields = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **fields}
    if settings.log_format == "text":
        log.log(level, " ".join(f"{k}={v}" for k, v in record_fields.items()))
    else:
        log.log(level, json.dumps(record_fields, default=str))


models.Base.metadata.create_all(bind=engine)
app = FastAPI(title="QueryPilot API", version=APP_VERSION, description="Standalone AI search and reporting plugin",
              docs_url="/docs" if settings.api_docs else None, redoc_url=None,
              openapi_url="/openapi.json" if settings.api_docs else None)
origins = [origin.strip() for origin in settings.backend_cors_origins.split(",") if origin.strip()]


class RateLimiter:
    """Sliding one-minute windows kept in memory (one process). Behind several instances, add limits at
    the gateway as well."""

    def __init__(self) -> None:
        self.hits: dict[str, deque] = {}

    def allow(self, key: str, limit: int, now: float) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        window = self.hits.get(key)
        if window is None:
            if len(self.hits) > 50_000:
                for stale in [k for k, w in self.hits.items() if not w or now - w[-1] >= 60]:
                    del self.hits[stale]
            window = self.hits[key] = deque()
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= limit:
            return False, max(1, int(60 - (now - window[0])) + 1)
        window.append(now)
        return True, 0


limiter = RateLimiter()
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,80}$")


def _client_address(request: Request) -> str:
    if settings.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def _rate_limit(path: str, method: str) -> tuple[str, int]:
    if path == "/api/admin/session":
        return "sign-in", settings.rate_limit_sign_in_per_minute
    if path == "/api/search" and method == "POST":
        return "search", settings.rate_limit_search_per_minute
    if path.startswith("/api/"):
        return "api", settings.rate_limit_per_minute
    return "", 0


@app.middleware("http")
async def platform_middleware(request: Request, call_next):
    """Request ids, body size and rate limits, security headers and one access-log line per request."""
    started = time.perf_counter()
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
    request.state.request_id = request_id
    path, client = request.url.path, _client_address(request)
    response = None
    if request.method != "OPTIONS":
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > settings.max_request_bytes:
            response = JSONResponse({"detail": "The request is too large."}, status_code=413)
        else:
            group, limit = _rate_limit(path, request.method)
            if group:
                bearer = request.headers.get("authorization", "")
                who = "t:" + hash_key(bearer)[:24] if bearer and group != "sign-in" else "ip:" + client
                allowed, retry = limiter.allow(f"{group}|{who}", limit, time.monotonic())
                if not allowed:
                    response = JSONResponse({"detail": "Too many requests. Please wait a moment and try again."},
                                            status_code=429, headers={"Retry-After": str(retry)})
    if response is None:
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error")
            log_event("error", logging.ERROR, request_id=request_id, method=request.method, path=path)
            response = JSONResponse({"detail": "Something went wrong on the server.", "request_id": request_id},
                                    status_code=500)
    response.headers["X-Request-ID"] = request_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif path.startswith("/_next/static/"):  # dashboard build files: the name changes with the content
        response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    elif path.startswith("/embed/") or path == "/monitor.js":  # host apps pick up a new widget within minutes
        response.headers.setdefault("Cache-Control", "public, max-age=300")
    if settings.is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if path not in ("/health", "/ready") and (path.startswith("/api/") or response.status_code >= 400):
        log_event("request", request_id=request_id, method=request.method, path=path, status=response.status_code,
                  ms=round((time.perf_counter() - started) * 1000), client=client)
    return response


# Added after the platform middleware so it wraps it: 413/429 answers carry CORS headers too.
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type", "X-Api-Key", "X-Request-ID"],
                   expose_headers=["Content-Length", "X-Request-ID", "Retry-After"])


def root():
    """The API's front page when no dashboard is bundled (see the end of this module)."""
    return {"name": "QueryPilot", "status": "running", "version": APP_VERSION,
            "docs": "/docs" if settings.api_docs else None, "health": "/health", "ready": "/ready"}


@app.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok", "version": APP_VERSION, "environment": ENVIRONMENT, "ai": "ollama",
            "database": engine.dialect.name, "sql_planner": "structured-v6", "navigation": True,
            "learning": settings.search_learning_enabled}


@app.get("/ready")
def ready():
    """Readiness: the database answers. Load balancers should send traffic only when this is 200."""
    try:
        with engine.connect() as connection:
            connection.execute(sql_text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "unavailable", "database": False}, status_code=503)
    return {"status": "ready", "database": True}


# Administrators ------------------------------------------------------------------------------

def _require_platform_admin(request: Request) -> dict:
    session = admin_session(request)
    if not session:
        raise HTTPException(401, "Sign in to the dashboard as an administrator.")
    request.state.actor = session.get("sub") or "platform-admin"
    return session


def _require_admin(request: Request, public_id: str) -> dict:
    """A signed-in platform administrator, or a user token for this workspace with the admin role."""
    session = admin_session(request)
    if session:
        request.state.actor = session.get("sub") or "platform-admin"
        return session
    identity = get_identity(request)
    if identity.get("workspace") != public_id or "admin" not in (identity.get("roles") or []):
        raise HTTPException(403, "An admin token for this workspace is required")
    request.state.actor = identity.get("sub") or "admin"
    return identity


def _require_any_admin(request: Request) -> None:
    session = admin_session(request)
    if session:
        request.state.actor = session.get("sub") or "platform-admin"
        return
    identity = get_identity(request)
    if "admin" not in (identity.get("roles") or []):
        raise HTTPException(403, "An admin token is required")
    request.state.actor = identity.get("sub") or "admin"


def _actor(request: Request) -> str:
    return str(getattr(request.state, "actor", "") or "unknown")[:160]


def _audit(db: Session, workspace_id: int, request: Request, action: str, detail: dict | None = None) -> None:
    db.add(models.AuditEvent(workspace_id=workspace_id, actor_id=_actor(request), action=action[:80], detail=detail or {}))


@app.get("/api/admin/status")
def admin_status():
    """What the dashboard needs before signing in. Holds no secrets and no configuration details."""
    return {"version": APP_VERSION, "environment": ENVIRONMENT, "sign_in": "open" if settings.open_sign_in else "key"}


@app.post("/api/admin/session")
def admin_sign_in(body: AdminSignIn, request: Request):
    """Sign in to the dashboard with ADMIN_API_KEY. In development with no key set, no key is needed."""
    if not settings.open_sign_in and not same_secret(body.key.strip(), settings.admin_api_key):
        log_event("admin.sign_in_refused", logging.WARNING, client=_client_address(request),
                  request_id=getattr(request.state, "request_id", ""))
        raise HTTPException(401, "That admin key is not correct.")
    log_event("admin.sign_in", client=_client_address(request), request_id=getattr(request.state, "request_id", ""))
    return {"access_token": issue_admin_session("platform-admin"), "token_type": "bearer",
            "expires_in": settings.admin_session_minutes * 60, "environment": ENVIRONMENT}


@app.get("/api/admin/checks")
def admin_checks(request: Request):
    """The deployment checklist for the dashboard: what blocks production and what is advised."""
    _require_platform_admin(request)
    return {"version": APP_VERSION, "environment": ENVIRONMENT, "sign_in": "open" if settings.open_sign_in else "key",
            "problems": settings.problems(), "advice": settings.advice(), "api_docs": settings.api_docs,
            "database": engine.dialect.name, "token_minutes": settings.embed_token_minutes,
            "rate_limits": {"api": settings.rate_limit_per_minute, "search": settings.rate_limit_search_per_minute,
                            "sign_in": settings.rate_limit_sign_in_per_minute}}


def _new_key(db: Session, workspace: models.Workspace, name: str, request: Request) -> tuple[models.WorkspaceKey, str]:
    key, prefix, digest = new_server_key()
    row = models.WorkspaceKey(workspace_id=workspace.id, name=name.strip()[:120], prefix=prefix, key_hash=digest,
                              created_by=_actor(request))
    db.add(row)
    return row, key


def _key_item(row: models.WorkspaceKey) -> dict:
    return {"id": row.id, "name": row.name, "prefix": row.prefix,
            "created_at": row.created_at.isoformat() if row.created_at else None, "created_by": row.created_by,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            "revoked": row.revoked_at is not None}


@app.post("/api/workspaces")
def create_workspace(body: WorkspaceCreate, request: Request, db: Session = Depends(get_db)):
    """A new workspace, with its first server key (shown once) for the host app's token route."""
    _require_platform_admin(request)
    workspace = models.Workspace(name=body.name, public_id=secrets.token_urlsafe(18))
    db.add(workspace); db.flush()
    _, key = _new_key(db, workspace, "Default", request)
    _audit(db, workspace.id, request, "workspace.create", {"name": workspace.name})
    db.commit(); db.refresh(workspace)
    return {"id": workspace.id, "name": workspace.name, "public_id": workspace.public_id, "server_key": key}


@app.get("/api/workspaces")
def list_workspaces(request: Request, db: Session = Depends(get_db)):
    _require_platform_admin(request)
    return [{"id": w.id, "name": w.name, "public_id": w.public_id} for w in db.scalars(select(models.Workspace)).all()]


@app.get("/api/workspaces/{public_id}/keys")
def list_keys(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rows = db.scalars(select(models.WorkspaceKey).where(models.WorkspaceKey.workspace_id == workspace.id)
                      .order_by(models.WorkspaceKey.id.desc())).all()
    return [_key_item(r) for r in rows]


@app.post("/api/workspaces/{public_id}/keys")
def create_key(public_id: str, body: KeyCreate, request: Request, db: Session = Depends(get_db)):
    """A new server key. The response is the only time the key itself is shown; only its hash is stored."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    active = db.scalar(select(func.count()).select_from(models.WorkspaceKey).where(
        models.WorkspaceKey.workspace_id == workspace.id, models.WorkspaceKey.revoked_at.is_(None))) or 0
    if active >= 20:
        raise HTTPException(422, "A workspace can have at most 20 active server keys. Revoke one first.")
    row, key = _new_key(db, workspace, body.name, request)
    db.flush()
    _audit(db, workspace.id, request, "key.create", {"id": row.id, "name": row.name, "prefix": row.prefix})
    db.commit(); db.refresh(row)
    return {**_key_item(row), "key": key}


@app.delete("/api/workspaces/{public_id}/keys/{key_id}")
def revoke_key(public_id: str, key_id: int, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    row = db.get(models.WorkspaceKey, key_id)
    if not row or row.workspace_id != workspace.id:
        raise HTTPException(404, "Server key not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
        _audit(db, workspace.id, request, "key.revoke", {"id": row.id, "name": row.name, "prefix": row.prefix})
        db.commit()
    return _key_item(row)


@app.get("/api/workspaces/{public_id}/audit-events")
def audit_events(public_id: str, request: Request, limit: int = 200, db: Session = Depends(get_db)):
    """Who changed what: sources, policies, rules, documents, learned reports, keys."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rows = db.scalars(select(models.AuditEvent).where(models.AuditEvent.workspace_id == workspace.id)
                      .order_by(models.AuditEvent.id.desc()).limit(max(1, min(limit, 1000)))).all()
    return [{"id": r.id, "actor": r.actor_id, "action": r.action, "detail": r.detail or {},
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]


def workspace_or_404(db: Session, public_id: str):
    workspace = db.scalar(select(models.Workspace).where(models.Workspace.public_id == public_id))
    if not workspace:
        raise HTTPException(404, "Workspace not found")
    return workspace


@app.post("/api/discovery/openapi")
async def discover_openapi(body: DiscoveryRequest, request: Request):
    _require_any_admin(request)
    try:
        return await discover_api(body.base_url, body.credential)
    except Exception as exc:
        raise HTTPException(422, str(exc)[:240]) from exc


@app.post("/api/workspaces/{public_id}/discovered-api")
def save_discovered_api(public_id: str, body: EndpointSelection, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    if len(body.endpoints) > 100:
        raise HTTPException(422, "Select at most 100 endpoints")
    endpoints = []
    try:
        for item in body.endpoints:
            method = str(item.get("method", "")).upper()
            path = str(item.get("path", ""))
            if method not in {"GET", "POST"} or not path.startswith("/") or ".." in path:
                raise ValueError("Only safe GET/POST absolute paths can be configured")
            endpoints.append({"base_url": item.get("_base_url"), "name": str(item.get("name", f"{method} {path}"))[:120], "method": method,
                              "path": path, "description": str(item.get("description", ""))[:1000],
                              "parameters": item.get("parameters", [])[:30],
                              "response_key": item.get("response_key")})
        base = normalize_api_base(str(body.endpoints[0].get("_base_url") or "")) if body.endpoints[0].get("_base_url") else None
    except Exception as exc:
        raise HTTPException(422, str(exc)) from exc
    # The admin repeats the discovered, validated origin when saving the reviewed endpoint list.
    if not base:
        raise HTTPException(422, "Missing validated API base URL")
    from .connectors import validate_public_http_url
    try:
        base = validate_public_http_url(base)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    encrypted = Fernet(settings.effective_credential_key.encode()).encrypt(body.credential.encode()).decode() if body.credential else None
    source = models.DataSource(workspace_id=workspace.id, name=body.name, kind="api",
                               config={"base_url": base, "discovered": True, "auth_mode": body.auth_mode,
                                       "forward_user_id": body.forward_user_id,
                                       "forward_roles": body.forward_roles,
                                       "forward_attributes": body.forward_attributes}, secret_ciphertext=encrypted)
    db.add(source); db.flush()
    for item in endpoints:
        db.add(models.Endpoint(source_id=source.id, name=item["name"], method=item["method"], path=item["path"],
                                description=item["description"], response_key=item.get("response_key"),
                                schema_info={"parameters": item["parameters"]}))
    _audit(db, workspace.id, request, "source.create", {"id": source.id, "name": source.name, "kind": "api",
                                                         "endpoints": len(endpoints)})
    db.commit(); db.refresh(source)
    return {"id": source.id, "name": source.name, "kind": source.kind, "enabled": source.enabled,
            "config": source.config, "endpoints": len(endpoints)}


@app.get("/api/workspaces/{public_id}/endpoints")
def list_endpoints(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    sources = db.scalars(select(models.DataSource).where(models.DataSource.workspace_id == workspace.id)).all()
    ids = [s.id for s in sources]
    items = db.scalars(select(models.Endpoint).where(models.Endpoint.source_id.in_(ids or [-1]))).all()
    return [{"id": e.id, "source_id": e.source_id, "name": e.name, "method": e.method,
             "path": e.path, "description": e.description, "enabled": e.enabled,
             "parameters": (e.schema_info or {}).get("parameters", [])} for e in items]


@app.post("/api/telemetry/events")
def ingest_telemetry(body: TelemetryBatch, request: Request, db: Session = Depends(get_db)):
    # Browser telemetry is anonymous and is only for aggregate route diagnostics. Never trust
    # user IDs or permission claims supplied by the snippet; those come from signed search tokens.
    workspace = workspace_or_404(db, body.workspace_id)
    origin = request.headers.get("origin", "")
    if origin and origin not in origins:
        raise HTTPException(403, "Origin is not allowed")
    for event in body.events:
        method = (event.method or "").upper()
        if method and method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}:
            continue
        route = (event.route or "")[:500]
        if "?" in route or "@" in route:
            route = route.split("?", 1)[0]
        db.add(models.TelemetryRecord(workspace_id=workspace.id, actor_id=None,
                                      event_type=event.type[:40], route=route or None,
                                      method=method or None, status=event.status,
                                      duration_ms=max(0, min(event.duration_ms or 0, 3_600_000)),
                                      detail={"page": (event.page or "")[:300], "event": (event.event or "")[:80]}))
    db.commit()
    return {"accepted": len(body.events), "identity": "anonymous"}


@app.get("/api/workspaces/{public_id}/observed-endpoints")
def observed_endpoints(public_id: str, request: Request, db: Session = Depends(get_db)):
    """Return route/method metadata learned from frontend requests; never includes headers or bodies."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    records = db.scalars(select(models.TelemetryRecord).where(
        models.TelemetryRecord.workspace_id == workspace.id,
        models.TelemetryRecord.event_type == "api_request").order_by(models.TelemetryRecord.created_at.desc()).limit(5000)).all()
    grouped: dict[tuple[str, str], dict] = {}
    for record in records:
        route = (record.route or "")[:500]
        method = (record.method or "GET").upper()
        if not route or route.startswith("/api/telemetry/") or "/api/search" in route or "/api/tokens" in route:
            continue
        key = (method, route)
        item = grouped.setdefault(key, {"method": method, "route": route, "request_count": 0,
                                        "last_status": record.status, "last_seen": record.created_at.isoformat() if record.created_at else None,
                                        "avg_duration_ms": 0, "_duration_total": 0})
        item["request_count"] += 1
        item["_duration_total"] += record.duration_ms or 0
    result = []
    for item in grouped.values():
        item["avg_duration_ms"] = round(item.pop("_duration_total") / max(item["request_count"], 1))
        result.append(item)
    return sorted(result, key=lambda x: (x["request_count"], x["route"]), reverse=True)


@app.post("/api/workspaces/{public_id}/sources")
def create_source(public_id: str, body: SourceCreate, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    if body.kind == "api":
        from .connectors import validate_public_http_url
        try:
            body.config["base_url"] = validate_public_http_url(body.config["base_url"])
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
    if body.kind in {"mysql", "sqlserver", "oracle"} and (not body.config.get("url") or not body.config.get("tables")):
        raise HTTPException(422, "Database URL and allowlisted tables are required")
    encrypted = Fernet(settings.effective_credential_key.encode()).encrypt(body.credential.encode()).decode() if body.credential else None
    source = models.DataSource(workspace_id=workspace.id, name=body.name, kind=body.kind,
                               config=body.config, secret_ciphertext=encrypted)
    db.add(source); db.flush()
    _audit(db, workspace.id, request, "source.create", {"id": source.id, "name": source.name, "kind": source.kind})
    db.commit(); db.refresh(source)
    return {"id": source.id, "name": source.name, "kind": source.kind, "config": source.config, "enabled": source.enabled}


@app.get("/api/workspaces/{public_id}/sources")
def list_sources(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rows = db.scalars(select(models.DataSource).where(models.DataSource.workspace_id == workspace.id)).all()
    return [{"id": r.id, "name": r.name, "kind": r.kind, "config": r.config, "enabled": r.enabled} for r in rows]


@app.put("/api/workspaces/{public_id}/sources/{source_id}")
def update_source(public_id: str, source_id: int, body: SourceCreate, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    source = db.scalar(select(models.DataSource).where(
        models.DataSource.id == source_id, models.DataSource.workspace_id == workspace.id))
    if not source:
        raise HTTPException(404, "Data source not found")
    if body.kind == "api":
        from .connectors import validate_public_http_url
        try:
            body.config["base_url"] = validate_public_http_url(body.config["base_url"])
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
    if body.kind in {"mysql", "sqlserver", "oracle"} and (not body.config.get("url") or not body.config.get("tables")):
        raise HTTPException(422, "Database URL and allowlisted tables are required")
    # An empty credential means retain the currently encrypted secret.
    if body.credential:
        source.secret_ciphertext = Fernet(settings.effective_credential_key.encode()).encrypt(body.credential.encode()).decode()
    source.name = body.name
    source.kind = body.kind
    source.config = body.config
    _audit(db, workspace.id, request, "source.update", {"id": source.id, "name": source.name, "kind": source.kind,
                                                         "credential_changed": bool(body.credential)})
    db.commit(); db.refresh(source)
    return {"id": source.id, "name": source.name, "kind": source.kind, "config": source.config, "enabled": source.enabled}


@app.post("/api/workspaces/{public_id}/policies")
def upsert_policy(public_id: str, body: PolicyCreate, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    policy = db.scalar(select(models.Policy).where(models.Policy.workspace_id == workspace.id, models.Policy.role == body.role))
    if not policy:
        policy = models.Policy(workspace_id=workspace.id, role=body.role); db.add(policy)
    policy.allowed_source_ids = body.allowed_source_ids
    policy.allowed_reports = body.allowed_reports
    policy.row_filter = body.row_filter
    policy.user_attribute_rules = body.user_attribute_rules
    _audit(db, workspace.id, request, "policy.update", {"role": policy.role, "sources": policy.allowed_source_ids,
                                                         "reports": policy.allowed_reports})
    db.commit()
    return {"role": policy.role, "allowed_source_ids": policy.allowed_source_ids,
            "allowed_reports": policy.allowed_reports, "row_filter": policy.row_filter,
            "user_attribute_rules": policy.user_attribute_rules}


def _server_key(db: Session, key: str) -> models.WorkspaceKey | None:
    if not key.startswith(KEY_PREFIX) or len(key) > 120:
        return None
    return db.scalar(select(models.WorkspaceKey).where(models.WorkspaceKey.key_hash == hash_key(key),
                                                        models.WorkspaceKey.revoked_at.is_(None)))


@app.post("/api/tokens")
def create_token(body: TokenRequest, request: Request, db: Session = Depends(get_db)):
    """A short-lived user token for the widget. The host app's backend calls this with the workspace's
    server key in X-Api-Key, after signing the user in its own way. A signed-in platform admin may also
    call it (the dashboard's test token). In development with no ADMIN_API_KEY set, no key is needed."""
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        key = _server_key(db, api_key)
        workspace = db.get(models.Workspace, key.workspace_id) if key else None
        if not key or not workspace or workspace.public_id != body.workspace_id:
            raise HTTPException(401, "That server key is not valid for this workspace.")
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if key.last_used_at is None or (now - key.last_used_at).total_seconds() > 300:
            key.last_used_at = now
            db.commit()
    elif admin_session(request):
        workspace_or_404(db, body.workspace_id)
    elif settings.open_sign_in:
        workspace_or_404(db, body.workspace_id)
    else:
        raise HTTPException(401, "Send the workspace's server key in the X-Api-Key header "
                                 "(create one on the dashboard's Security tab).")
    return {"access_token": issue_token(body.workspace_id, body.user_id, body.roles, body.attributes, body.api_tokens),
            "token_type": "bearer", "expires_in": settings.embed_token_minutes * 60}


def decrypt_credential(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    try:
        return Fernet(settings.effective_credential_key.encode()).decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise HTTPException(500, "Could not decrypt configured source credential") from exc


def safe_database_error(exc: Exception, config: dict, dialect: str) -> str:
    """Return useful connection diagnostics without exposing URL credentials or SQL."""
    raw = str(exc)
    raw = re.sub(r"(://[^:/@]+:)[^@/]+@", r"\1[redacted]@", raw)
    raw = re.sub(r"(?i)(password\s*[=:]\s*)[^\s,;]+", r"\1[redacted]", raw)
    if dialect == "oracle" and "10013" in raw:
        parsed = urlparse(config.get("url", ""))
        host = parsed.hostname or "(host missing)"
        port = parsed.port or 1521
        return (f"Oracle TCP socket access was denied by Windows (WinError 10013) while connecting to "
                f"{host}:{port}. This happens before Oracle authentication, so check the Windows "
                "firewall or endpoint-security rules for the Python process running AiPlugin. "
                "Test-NetConnection only verifies PowerShell's network access. Restart AiPlugin "
                "after changing firewall rules. Underlying driver message: " + raw[:500])
    return raw[:800]


SQL_SOURCE_KINDS = {"mysql", "sqlserver", "oracle"}


def _field_type(value) -> str:
    if isinstance(value, bool):
        return "text"
    if isinstance(value, (int, float, Decimal)):
        return "number"
    if isinstance(value, (datetime, date)):
        return "date"
    return "text"


def _result_fields(rows: list, planned: list[dict] | None) -> list[dict]:
    """Display metadata (key, label, type) for each result column, matched to the keys the driver returned."""
    keys = list(rows[0].keys()) if rows and isinstance(rows[0], dict) else [f["key"] for f in planned or []]
    by_key = {str(f["key"]).lower(): f for f in planned or []}
    fields = []
    for key in keys:
        known = by_key.get(str(key).lower())
        if known:
            fields.append({**known, "key": key})
            continue
        sample = next((row.get(key) for row in rows if isinstance(row, dict) and row.get(key) is not None), None)
        fields.append({"key": key, "label": humanize(str(key)), "type": _field_type(sample)})
    return fields


def _ensure_schema(db: Session, db_source: models.DataSource) -> None:
    """Cache column metadata for the allowlisted tables; the planner can only choose real columns."""
    configured = db_source.config.get("tables", [])
    wildcard = "*" in configured
    wanted = {str(t).lower() for t in configured if t != "*"}
    cached = {str(t.get("name", "")).lower() for t in db_source.config.get("schema") or [] if isinstance(t, dict)}
    if not wildcard and cached and wanted <= cached:
        return
    try:
        schema = discover_database_schema(db_source.config, decrypt_credential(db_source.secret_ciphertext), db_source.kind)
    except Exception as exc:
        raise HTTPException(400, f"Could not read database schema for source '{db_source.name}': "
                                f"{safe_database_error(exc, db_source.config, db_source.kind)}") from exc
    if not wildcard:
        schema = [table for table in schema if table["name"].lower() in wanted]
    if not schema:
        raise HTTPException(422, f"No readable tables were found in source '{db_source.name}'. Check the database user and schema.")
    db_source.config = {**db_source.config, "tables": [t["name"] for t in schema] if wildcard else configured, "schema": schema}
    db.add(db_source)


async def _run_plan(plan_data: dict, sources: list, endpoint_by_id: dict, identity: dict,
                    timeout_seconds: int = 5) -> tuple:
    chosen_endpoint = endpoint_by_id.get(plan_data.get("source_id"))
    source = next((s for s in sources if (chosen_endpoint and s.id == chosen_endpoint.source_id) or s.id == plan_data.get("source_id")), None)
    if not source:
        raise HTTPException(422, "The planner did not select an authorized source")
    query = str(plan_data.get("query", "")).strip()
    if source.kind in SQL_SOURCE_KINDS and not re.match(r"select\s", query, re.IGNORECASE):
        planner_error = plan_data.get("planner_error") or "the model did not return a query plan"
        raise HTTPException(422, f"Ollama could not return a valid query plan. Planner diagnostic: {planner_error}.")
    roles, claims = identity.get("roles", []), identity.get("attributes", {})
    try:
        if source.kind == "api":
            if source.config.get("discovered") and not chosen_endpoint:
                raise ValueError("Planner must select a configured endpoint")
            rows = await fetch_api(source.config, decrypt_credential(source.secret_ciphertext),
                                   {"path": chosen_endpoint.path, "method": chosen_endpoint.method,
                                    "response_key": chosen_endpoint.response_key,
                                    "parameters": (chosen_endpoint.schema_info or {}).get("parameters", [])} if chosen_endpoint else None,
                                   {"user_id": identity.get("sub"), "roles": roles, "attributes": claims,
                                    "upstream_token": (identity.get("api_tokens") or {}).get(str(source.id))})
        else:
            fetch = {"sqlserver": fetch_sqlserver, "oracle": fetch_oracle}.get(source.kind, fetch_mysql)
            rows = fetch(source.config, decrypt_credential(source.secret_ciphertext), query, plan_data.get("params") or {},
                         timeout_seconds)
    except Exception as exc:
        raise HTTPException(400, f"Source query failed: {str(exc)[:240]}") from exc
    return source, rows


@app.post("/api/search", response_model=SearchResponse)
async def search(body: SearchRequest, request: Request, db: Session = Depends(get_db)):
    started = time.perf_counter()
    identity = get_identity(request)
    if identity.get("workspace") != body.workspace_id:
        raise HTTPException(403, "Token workspace mismatch")
    workspace = workspace_or_404(db, body.workspace_id)
    roles = identity.get("roles", [])
    elapsed = lambda: round((time.perf_counter() - started) * 1000)

    # Learn the host app's menu from the page the question was asked on, then handle "open X page"
    # instantly (no model call). Opening a page grants nothing: the host app still checks access.
    remember_pages(db, workspace.id, body.page, roles)
    page_path = current_path(body.page)
    navigation = navigation_target(body.question)
    if navigation:
        target, explicit = navigation
        current_links = {clean_path(link.href) for link in body.page.links} if body.page else set()
        best, others = match_pages(db, workspace.id, target, roles, current_links)
        if best or explicit:
            record(db, workspace.id, identity["sub"], body.question, source_id=None, plan=None, sql=None,
                   status="ok" if best else "error", error=None if best else "no matching page",
                   row_count=None, duration_ms=elapsed(), planner="navigation", page_path=page_path)
            if best:
                return SearchResponse(answer=f"Opening {best.label}.", action="navigate", navigation=page_link(best),
                                      suggestions=[page_link(p) for p in others], planner="navigation",
                                      duration_ms=elapsed())
            answer = (f"I couldn't find a page called “{target}”."
                      + (" Did you mean one of these?" if others else
                         " Open it once from the app's menu so the assistant can learn it."))
            return SearchResponse(answer=answer, action="message", suggestions=[page_link(p) for p in others],
                                  planner="navigation", duration_ms=elapsed())

    # Admin rules checked before anything is planned or run.
    rules = rules_mod.load(db, workspace.id)

    def refuse(answer: str, reason: str) -> SearchResponse:
        record(db, workspace.id, identity["sub"], body.question, source_id=None, plan=None, sql=None,
               status="blocked", error=reason, row_count=None, duration_ms=elapsed(), planner="validation",
               page_path=page_path)
        return SearchResponse(answer=answer, action="message", planner="validation", duration_ms=elapsed())

    blocked = rules_mod.blocked_term(body.question, rules)
    if blocked:
        return refuse(f"Questions about “{blocked}” are not allowed here: your administrator has restricted this topic.",
                      f"blocked term: {blocked}")
    if rules_mod.too_short(body.question, rules) and body.action_id is None:
        return refuse("Please describe what you want to see in a few more words, for example "
                      "“sales by month in 2025”.", "question too short")

    policies, allowed_ids = _user_policies(db, workspace.id, identity)
    claims = identity.get("attributes", {})
    # A report the host app runs, learned from real use, answers instantly with the same call.
    learned_answer = await _answer_with_action(db, workspace, body, identity, rules, policies, allowed_ids,
                                               page_path, elapsed)
    if learned_answer:
        return learned_answer

    sources = db.scalars(select(models.DataSource).where(models.DataSource.workspace_id == workspace.id,
                                                          models.DataSource.enabled.is_(True))).all()
    sources = [s for s in sources if s.id in allowed_ids]
    if not sources:
        raise HTTPException(403, "No data sources are permitted for this user")
    for db_source in sources:
        if db_source.kind in SQL_SOURCE_KINDS:
            _ensure_schema(db, db_source)
    db.commit()
    endpoints = db.scalars(select(models.Endpoint).where(models.Endpoint.source_id.in_([s.id for s in sources]),
                                                          models.Endpoint.enabled.is_(True))).all()
    endpoint_by_id = {e.id: e for e in endpoints}
    metadata = [{"id": e.id, "source_id": e.source_id, "name": e.name, "kind": "api",
                 "method": e.method, "path": e.path, "description": e.description,
                 "parameters": (e.schema_info or {}).get("parameters", [])}
                for e in endpoints]
    metadata += [{"id": s.id, "name": s.name, "kind": "api", "base_url": s.config.get("base_url"),
                  "path": s.config.get("path", "/"), "method": s.config.get("method", "GET"),
                  "description": s.config.get("description", "")}
                 for s in sources if s.kind == "api" and not s.config.get("discovered")]
    for s in sources:
        if s.kind in SQL_SOURCE_KINDS:
            allowlisted = {str(t).lower() for t in s.config.get("tables", [])}
            metadata.append({"id": s.id, "name": s.name, "kind": s.kind,
                             "tables": [t for t in s.config.get("schema", []) if str(t.get("name", "")).lower() in allowlisted]})

    # Hidden columns are removed before planning: the model can neither show nor filter on them.
    metadata = rules_mod.hide_columns(metadata, rules)
    # Business terms from uploaded documents, linked to the schema this user can see.
    terms = knowledge.relink(knowledge.match_terms(body.question, _workspace_terms(db, workspace.id)), metadata)

    # A repeated question that worked before reuses its plan (no model call); similar ones become examples.
    # The page the question was asked on is a hint for which tables it is about ("pending ones here").
    context = " ".join(part for part in (body.page.title if body.page else "", page_path or "") if part)
    reuse, examples = recall(db, workspace.id, body.question, {s.id for s in sources if s.kind in SQL_SOURCE_KINDS},
                             page_path)
    strict = rules["completeness"] in ("strict", "block")
    plan_data, planner = (compile_plan(reuse, metadata) if reuse else None), "reused"
    if plan_data and strict:
        learned_for = {(reuse.get("source_id"), reuse.get("table"))}
        if rules_mod.unapplied(recognized_values(body.question, metadata, learned_for, context, terms),
                               plan_data.get("applied_filters", [])):
            plan_data = None  # learned before strict mode and missing a condition: plan it again
    if not plan_data:
        plan_data, planner = await plan(body.question, metadata, examples, context, strict=strict, glossary=terms), "model"

    def log(status: str, error: str | None = None, source_id: int | None = None, row_count: int | None = None):
        return record(db, workspace.id, identity["sub"], body.question, source_id=source_id,
                      plan=plan_data.get("plan"), sql=plan_data.get("query") or None, status=status, error=error,
                      row_count=row_count, duration_ms=elapsed(), planner=planner, page_path=page_path)

    views = rules_mod.allowed_views(policies)
    warnings: list[str] = []
    planned = plan_data.get("plan") if plan_data.get("query") else None
    if planned:
        try:  # row scopes: e.g. a branch manager only ever sees their own branch's rows
            scopes = rules_mod.scopes_for(planned["table"], roles, claims, rules)
        except PermissionError as exc:
            log("blocked", str(exc), plan_data.get("source_id"))
            raise HTTPException(403, str(exc)) from exc
        if scopes:
            scoped = compile_plan(planned, metadata, scopes)
            if not scoped:
                log("blocked", "row scope column missing", plan_data.get("source_id"))
                raise HTTPException(422, f"A row access rule for {planned['table']} names a column that table does not "
                                         "have, so the search was not run. Ask your administrator to check the rules.")
            plan_data = {**plan_data, **scoped}
        required = rules_mod.missing_required(planned["table"], plan_data.get("applied_filters", []), rules)
        if required:
            log("blocked", required, plan_data.get("source_id"))
            return SearchResponse(answer=required, action="message", planner="validation", duration_ms=elapsed())
        if rules["completeness"] != "off":
            recognized = plan_data.get("recognized_values")
            if recognized is None:  # a reused plan
                recognized = recognized_values(body.question, metadata, {(planned["source_id"], planned["table"])},
                                               context, terms)
            missing = rules_mod.unapplied(recognized, plan_data.get("applied_filters", []))
            quoted = ", ".join(f"“{value}”" for value in missing)
            if missing and rules["completeness"] == "block":
                log("blocked", "conditions not applied: " + ", ".join(missing), plan_data.get("source_id"))
                return SearchResponse(answer=f"I could not apply every condition in your question ({quoted}), so I did not "
                                             f"run it. Try naming the field, for example “status is {missing[0]}”.",
                                      action="message", planner="validation", duration_ms=elapsed())
            if missing:
                warnings.append(f"Not applied: {quoted}. The results may include rows that do not match "
                                f"{'it' if len(missing) == 1 else 'them'}.")
    try:
        source, rows = await _run_plan(plan_data, sources, endpoint_by_id, identity, rules["query_timeout_seconds"])
    except HTTPException as exc:
        log("error", str(exc.detail), plan_data.get("source_id"))
        raise
    rows = rules_mod.strip_hidden(rows, planned["table"] if planned else None, rules)
    if len(rows) > rules["max_rows"]:
        rows = rows[:rules["max_rows"]]
        warnings.append(f"Showing the first {rules['max_rows']} rows, the most your administrator allows.")
    search_id = log("ok", source_id=source.id, row_count=len(rows))
    audit = models.AuditEvent(workspace_id=workspace.id, actor_id=identity["sub"], action="search",
                              detail={"source_id": source.id, "question_length": len(body.question), "rows": len(rows)})
    db.add(audit); db.commit()
    fields = _result_fields(rows, plan_data.get("fields"))
    return SearchResponse(answer=plan_data.get("explanation", "Results from the connected source."),
                          rows=rows, columns=[f["key"] for f in fields], fields=fields, sources=[source.name],
                          chart=plan_data.get("chart"), search_id=search_id, row_count=len(rows), planner=planner,
                          duration_ms=round((time.perf_counter() - started) * 1000), warnings=warnings,
                          views=views, export=rules["allow_export"], checks=_value_checks(rules, fields),
                          terms=[{"term": t["term"], "meaning": t["meaning"][:200]} for t in terms])


def _user_policies(db: Session, workspace_id: int, identity: dict) -> tuple[list, set[int]]:
    """The user's policies (by role, narrowed by attribute rules) and the source ids they grant."""
    roles = identity.get("roles", [])
    policies = db.scalars(select(models.Policy).where(models.Policy.workspace_id == workspace_id,
                                                       models.Policy.role.in_(roles or ["__none__"]))).all()
    claims = identity.get("attributes", {})
    policies = [p for p in policies if all(claims.get(key) == value for key, value in (p.user_attribute_rules or {}).items())]
    return policies, (set().union(*(set(p.allowed_source_ids or []) for p in policies)) if policies else set())


def _action_usable(action: models.ReportAction, roles: list[str], allowed_ids: set[int]) -> bool:
    """Roles the admin allowed (empty: everyone); a server-mode report also needs its API source granted,
    because the backend calls it with the source's own credential."""
    wanted = set(actions_mod.effective_config(action).get("roles") or [])
    if wanted and not wanted & set(roles):
        return False
    return action.mode != "server" or action.source_id in allowed_ids


async def _answer_with_action(db: Session, workspace: models.Workspace, body: SearchRequest, identity: dict,
                              rules: dict, policies: list, allowed_ids: set[int], page_path: str | None,
                              elapsed) -> SearchResponse | None:
    """Answer with a learned report when the question names one (or the options bar runs one again)."""
    roles = identity.get("roles", [])
    approved = db.scalars(select(models.ReportAction).where(models.ReportAction.workspace_id == workspace.id,
                                                            models.ReportAction.status == "approved")).all()
    usable = [a for a in approved if _action_usable(a, roles, allowed_ids)]
    if body.action_id is None and not usable:
        return None
    terms = knowledge.match_terms(body.question, _workspace_terms(db, workspace.id))
    if body.action_id is not None:
        action = next((a for a in usable if a.id == body.action_id), None)
        if not action:
            raise HTTPException(404, "This report is not available to you.")
        if body.picked and actions_mod.reinforce(action, body.question, "picked", terms):
            db.commit()  # the user said which report the question means: remember it
    else:
        ranked = actions_mod.rank(body.question, usable, terms)
        if not ranked:
            return None
        action, score, sure = ranked[0]
        close = [item[0] for item in ranked[1:4] if item[1] >= score - 0.05]
        if close and not sure:  # two reports fit equally well: ask instead of guessing
            options = [action, *close]
            record(db, workspace.id, identity["sub"], body.question, source_id=None, plan=None, sql=None,
                   status="blocked", error="asked which report", row_count=None, duration_ms=elapsed(),
                   planner="action", page_path=page_path)
            return SearchResponse(answer="More than one report fits your question. Which one do you mean?",
                                  action="message", planner="action", duration_ms=elapsed(),
                                  choices=[{"action_id": a.id, "name": a.name or "Report",
                                            "description": (actions_mod.effective_config(a).get("description") or "")[:200]}
                                           for a in options])
    config = actions_mod.effective_config(action)
    name = action.name or "Report"
    server = action.mode == "server"

    def log(status: str, error: str | None = None, row_count: int | None = None, arguments: dict | None = None):
        return record(db, workspace.id, identity["sub"], body.question, source_id=action.source_id if server else None,
                      plan={"action_id": action.id, "action": name, "arguments": arguments or {}}, sql=None,
                      status=status, error=error, row_count=row_count, duration_ms=elapsed(), planner="action",
                      page_path=page_path)

    def ask_for_options(answer: str, entered: dict | None = None, used: list | None = None,
                        needed: list | None = None) -> SearchResponse:
        form = actions_mod.options_form(config, {})
        for item in form:
            item["value"] = (entered or {}).get(item["name"], item["value"])
        log("blocked", answer[:240])
        return SearchResponse(answer=answer, action="message", planner="action", duration_ms=elapsed(),
                              report={"action_id": action.id, "name": name, "options": form, "used": used or [],
                                      "missing": needed or []})

    try:
        filled = actions_mod.fill(config, body.question, body.arguments)
        if filled["missing"]:
            entered = {**filled["prefill"], **(body.arguments or {}),
                       **{item["name"]: item["value"] for item in filled["used"]}}
            return ask_for_options(f"To run {name}, choose {', '.join(filled['missing'])} below, then press Run.",
                                   entered, filled["used"], filled["needed"])
        call = actions_mod.build_call(action, config, filled["values"])
    except actions_mod.OptionError as exc:
        return ask_for_options(str(exc), body.arguments)

    arguments = {item["name"]: item["value"] for item in filled["used"]}
    report = {"action_id": action.id, "name": name, "used": filled["used"],
              "options": actions_mod.options_form(config, filled["values"])}
    hidden = set(call["hidden"]) | {f["key"] for f in config.get("fields") or [] if rules_mod.is_hidden(None, f["key"], rules)}
    call["hidden"] = sorted(hidden)
    call["max_rows"] = rules["max_rows"]
    fields = [{"key": f["key"], "label": f.get("label") or humanize(f["key"]), "type": f.get("type", "text"),
               "group": f.get("group", "")}
              for f in config.get("fields") or [] if f.get("show", True) and f["key"] not in hidden]
    answer = actions_mod.describe(name, config, filled["used"])
    common = dict(answer=answer, columns=[f["key"] for f in fields], fields=fields, planner="action", report=report,
                  views=rules_mod.allowed_views(policies), export=rules["allow_export"],
                  checks=_value_checks(rules, fields))
    if not server:  # the widget makes the call with the user's own session; the host app checks access
        return SearchResponse(**common, action="call", call=call, sources=[name], duration_ms=elapsed(),
                              search_id=log("sent", arguments=arguments))
    source = db.get(models.DataSource, action.source_id)
    if not source or source.workspace_id != workspace.id or source.kind != "api" or not source.enabled:
        log("error", "API source missing", arguments=arguments)
        raise HTTPException(422, "The API source for this report is not available. Ask your administrator to check it.")
    try:
        payload = await call_api(source.config, decrypt_credential(source.secret_ciphertext), call,
                                 {"user_id": identity.get("sub"), "roles": roles, "attributes": identity.get("attributes", {}),
                                  "upstream_token": (identity.get("api_tokens") or {}).get(str(source.id))},
                                 rules["query_timeout_seconds"])
    except Exception as exc:
        log("error", str(exc)[:240], arguments=arguments)
        raise HTTPException(400, f"The report call failed: {str(exc)[:240]}") from exc
    rows = [{k: v for k, v in row.items() if k not in hidden} for row in actions_mod.rows_at(payload, call["rows_path"])]
    warnings = []
    if len(rows) > rules["max_rows"]:
        rows = rows[:rules["max_rows"]]
        warnings.append(f"Showing the first {rules['max_rows']} rows, the most your administrator allows.")
    actions_mod.reinforce(action, body.question, "ran", terms)
    return SearchResponse(**common, action="results", rows=rows, row_count=len(rows), sources=[source.name],
                          warnings=warnings, duration_ms=elapsed(), search_id=log("ok", row_count=len(rows), arguments=arguments))


def _value_checks(rules: dict, fields: list[dict]) -> list[dict]:
    """The admin's value checks, each tied to the result column it applies to (totals included:
    a check on amount also applies to "sum_amount")."""
    checks = []
    for check in rules.get("value_checks") or []:
        column = check["column"].lower()
        for field in fields:
            key = str(field["key"]).lower()
            if key == column or (key.endswith("_" + column) and key.split("_", 1)[0] in ("sum", "avg", "min", "max")):
                checks.append({**check, "key": field["key"]})
    return checks


def _workspace_terms(db: Session, workspace_id: int) -> list[dict]:
    """Glossary terms of the enabled documents, newest document first (it wins on duplicates)."""
    documents = db.scalars(select(models.KnowledgeDocument).where(models.KnowledgeDocument.workspace_id == workspace_id,
                                                                  models.KnowledgeDocument.enabled.is_(True))
                           .order_by(models.KnowledgeDocument.id.desc())).all()
    terms, seen = [], set()
    for document in documents:
        for term in document.terms or []:
            if isinstance(term, dict) and term.get("term") and term["term"].lower() not in seen:
                seen.add(term["term"].lower())
                terms.append(term)
    return terms


def _cached_metadata(db: Session, workspace_id: int) -> list[dict]:
    """Allowlisted tables of the workspace's SQL sources from the cached schema (no database call)."""
    sources = db.scalars(select(models.DataSource).where(models.DataSource.workspace_id == workspace_id)).all()
    metadata = []
    for source in sources:
        if source.kind in SQL_SOURCE_KINDS:
            allowlisted = {str(t).lower() for t in source.config.get("tables", [])}
            metadata.append({"id": source.id, "name": source.name, "kind": source.kind,
                             "tables": [t for t in source.config.get("schema") or []
                                        if isinstance(t, dict) and str(t.get("name", "")).lower() in allowlisted]})
    return metadata


def _learn_from(db: Session, workspace: models.Workspace, entry: models.SearchLog, signal: str) -> None:
    """Teach the learned report that answered a search how it went (ran, helpful, not helpful)."""
    if entry.planner != "action" or not isinstance(entry.plan, dict) or not entry.plan.get("action_id"):
        return
    action = db.get(models.ReportAction, entry.plan["action_id"])
    if action and action.workspace_id == workspace.id:
        actions_mod.reinforce(action, entry.question, signal,
                              knowledge.match_terms(entry.question, _workspace_terms(db, workspace.id)))


@app.post("/api/search/{search_id}/feedback")
def search_feedback(search_id: int, body: FeedbackRequest, request: Request, db: Session = Depends(get_db)):
    """Thumbs up/down from the user who ran the search; a thumbs-down stops that plan being reused."""
    identity = get_identity(request)
    if identity.get("workspace") != body.workspace_id:
        raise HTTPException(403, "Token workspace mismatch")
    workspace = workspace_or_404(db, body.workspace_id)
    entry = db.get(models.SearchLog, search_id)
    if not entry or entry.workspace_id != workspace.id or entry.actor_id != identity.get("sub"):
        raise HTTPException(404, "Search not found")
    previous, entry.feedback = entry.feedback, 1 if body.helpful else -1
    if entry.feedback != previous:
        _learn_from(db, workspace, entry, "helpful" if body.helpful else "not_helpful")
    db.commit()
    return {"search_id": entry.id, "feedback": entry.feedback}


@app.post("/api/search/{search_id}/outcome")
def search_outcome(search_id: int, body: SearchOutcome, request: Request, db: Session = Depends(get_db)):
    """The widget reports how a learned report it ran in the browser went (row count or error)."""
    identity = get_identity(request)
    if identity.get("workspace") != body.workspace_id:
        raise HTTPException(403, "Token workspace mismatch")
    workspace = workspace_or_404(db, body.workspace_id)
    entry = db.get(models.SearchLog, search_id)
    if (not entry or entry.workspace_id != workspace.id or entry.actor_id != identity.get("sub")
            or entry.planner != "action" or entry.status != "sent"):
        raise HTTPException(404, "Search not found")
    entry.status = "ok" if body.ok else "error"
    entry.row_count = body.row_count if body.ok else None
    entry.error = None if body.ok else (body.error or "the host app refused the call")[:500]
    if body.ok:
        _learn_from(db, workspace, entry, "ran")
    db.commit()
    return {"search_id": entry.id, "status": entry.status}


@app.get("/api/workspaces/{public_id}/search-history")
def search_history(public_id: str, request: Request, limit: int = 200, db: Session = Depends(get_db)):
    """Recent searches and learning stats for admins. Questions can be sensitive, so a token is required."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    in_workspace = models.SearchLog.workspace_id == workspace.id

    def count(*conditions) -> int:
        return db.scalar(select(func.count()).select_from(models.SearchLog).where(in_workspace, *conditions)) or 0

    entries = db.scalars(select(models.SearchLog).where(in_workspace).order_by(models.SearchLog.id.desc())
                         .limit(max(1, min(limit, 1000)))).all()
    return {"learning_enabled": settings.search_learning_enabled,
            "retention_days": settings.search_log_retention_days,
            "summary": {"searches": count(), "succeeded": count(models.SearchLog.status == "ok"),
                        "failed": count(models.SearchLog.status == "error"),
                        "reused": count(models.SearchLog.planner == "reused"),
                        "helpful": count(models.SearchLog.feedback == 1),
                        "not_helpful": count(models.SearchLog.feedback == -1)},
            "searches": [{"id": e.id, "question": e.question, "status": e.status, "error": e.error,
                          "table": e.plan.get("table") if isinstance(e.plan, dict) else None,
                          "row_count": e.row_count, "duration_ms": e.duration_ms, "planner": e.planner,
                          "feedback": e.feedback, "created_at": e.created_at.isoformat() if e.created_at else None}
                         for e in entries]}


@app.get("/api/workspaces/{public_id}/training-data.jsonl")
def training_data(public_id: str, request: Request, db: Session = Depends(get_db)):
    """Question -> plan -> SQL pairs that worked (minus thumbs-down), for fine-tuning on a GPU machine."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    entries = db.scalars(select(models.SearchLog).where(models.SearchLog.workspace_id == workspace.id,
                                                        models.SearchLog.status.in_(["ok", "sent"]))
                         .order_by(models.SearchLog.id)).all()
    lines = [json.dumps({"question": e.question, "plan": e.plan, "sql": e.sql_text, "helpful": e.feedback == 1})
             for e in entries if isinstance(e.plan, dict) and e.plan.get("table") and e.feedback != -1]
    # Questions answered by a learned report: question -> report and the options it ran with.
    lines += [json.dumps({"question": e.question, "report": e.plan.get("action"), "action_id": e.plan.get("action_id"),
                          "arguments": e.plan.get("arguments") or {}, "helpful": e.feedback == 1})
              for e in entries if isinstance(e.plan, dict) and e.plan.get("action_id") and e.feedback != -1]
    return PlainTextResponse("".join(line + "\n" for line in lines), media_type="application/x-ndjson",
                             headers={"Content-Disposition": 'attachment; filename="querypilot-training.jsonl"'})


def _page_item(page_row: models.AppPage) -> dict:
    return {"id": page_row.id, "label": page_row.label, "path": page_row.path, "source": page_row.source,
            "roles": page_row.roles or [], "enabled": page_row.enabled,
            "last_seen": page_row.last_seen.isoformat() if page_row.last_seen else None}


@app.get("/api/workspaces/{public_id}/pages")
def list_pages(public_id: str, request: Request, db: Session = Depends(get_db)):
    """Host-app pages learned from menus (or added by an admin) that "open … page" can navigate to."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rows = db.scalars(select(models.AppPage).where(models.AppPage.workspace_id == workspace.id)
                      .order_by(models.AppPage.label)).all()
    return [_page_item(p) for p in rows]


@app.post("/api/workspaces/{public_id}/pages")
def add_page(public_id: str, body: PageCreate, request: Request, db: Session = Depends(get_db)):
    """Add or overwrite a page by hand, e.g. for menus built from buttons rather than links."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    path = clean_path(body.path)
    if not path:
        raise HTTPException(422, "Use a path within the app, starting with /")
    page_row = db.scalar(select(models.AppPage).where(models.AppPage.workspace_id == workspace.id,
                                                      models.AppPage.path == path))
    if page_row is None:
        page_row = models.AppPage(workspace_id=workspace.id, path=path)
        db.add(page_row)
    page_row.label, page_row.source, page_row.enabled = body.label.strip(), "manual", True
    page_row.roles = sorted({r.strip() for r in body.roles if r.strip()})  # empty = everyone
    db.commit()
    return _page_item(page_row)


@app.put("/api/workspaces/{public_id}/pages/{page_id}")
def update_page(public_id: str, page_id: int, body: PageUpdate, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    page_row = db.get(models.AppPage, page_id)
    if not page_row or page_row.workspace_id != workspace.id:
        raise HTTPException(404, "Page not found")
    page_row.enabled = body.enabled
    db.commit()
    return _page_item(page_row)


@app.get("/api/workspaces/{public_id}/policies")
def list_policies(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    policies = db.scalars(select(models.Policy).where(models.Policy.workspace_id == workspace.id)).all()
    return [{"role": p.role, "allowed_source_ids": p.allowed_source_ids,
             "allowed_reports": p.allowed_reports, "row_filter": p.row_filter,
             "user_attribute_rules": p.user_attribute_rules} for p in policies]


# Validation rules -----------------------------------------------------------------------------

def _rule_problems(rules: dict, metadata: list[dict]) -> list[str]:
    """Rules that name a table or column no SQL source has (they would never apply, or would block)."""
    tables: dict[str, set[str]] = {}
    for source in metadata:
        for table in source.get("tables", []):
            tables.setdefault(str(table.get("name", "")).lower(), set()).update(
                str(c.get("name", "")).lower() for c in table.get("columns", []) if isinstance(c, dict))
    if not tables:
        return []
    problems = []
    for kind, items in (("Required condition", rules["required_filters"]), ("Row scope", rules["row_scopes"])):
        for item in items:
            if item["table"].lower() not in tables:
                problems.append(f"{kind}: no table named {item['table']}.")
            elif item["column"].lower() not in tables[item["table"].lower()]:
                problems.append(f"{kind}: {item['table']} has no column {item['column']}.")
    every_column = set().union(*tables.values())
    for item in rules["hidden_columns"]:
        table, _, column = item.lower().rpartition(".")
        if (table and column not in tables.get(table, set())) or (not table and column not in every_column):
            problems.append(f"Hidden column: {item} was not found.")
    return problems


@app.get("/api/workspaces/{public_id}/rules")
def get_rules(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rules = rules_mod.load(db, workspace.id)
    return {"rules": rules, "problems": _rule_problems(rules, _cached_metadata(db, workspace.id))}


@app.put("/api/workspaces/{public_id}/rules")
def put_rules(public_id: str, body: WorkspaceRulesBody, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rules = rules_mod.save(db, workspace.id, body)
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id=_actor(request), action="rules.update",
                             detail={"completeness": rules["completeness"], "max_rows": rules["max_rows"]}))
    db.commit()
    return {"rules": rules, "problems": _rule_problems(rules, _cached_metadata(db, workspace.id))}


# Document training ----------------------------------------------------------------------------

def _document_item(document: models.KnowledgeDocument, with_terms: bool = True) -> dict:
    item = {"id": document.id, "name": document.name, "enabled": document.enabled,
            "term_count": len(document.terms or []), "characters": len(document.content or ""),
            "created_at": document.created_at.isoformat() if document.created_at else None}
    if with_terms:
        item["terms"] = document.terms or []
    return item


@app.get("/api/workspaces/{public_id}/documents")
def list_documents(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    documents = db.scalars(select(models.KnowledgeDocument).where(models.KnowledgeDocument.workspace_id == workspace.id)
                           .order_by(models.KnowledgeDocument.id.desc())).all()
    return [_document_item(d) for d in documents]


@app.post("/api/workspaces/{public_id}/documents")
def add_document(public_id: str, body: DocumentCreate, request: Request, db: Session = Depends(get_db)):
    """Upload a glossary (text, Markdown, CSV/TSV or JSON); its terms are extracted and linked to tables."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    try:
        terms = knowledge.extract_terms(body.name, body.content, _cached_metadata(db, workspace.id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not terms:
        raise HTTPException(422, "No terms were found. Write one term per line as “Term: meaning”, use “## Term” "
                                 "headings followed by a paragraph, or upload a CSV with term and meaning columns.")
    document = models.KnowledgeDocument(workspace_id=workspace.id, name=body.name.strip(), content=body.content,
                                        terms=terms)
    db.add(document)
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id=_actor(request), action="document.add",
                             detail={"name": body.name[:120], "terms": len(terms)}))
    db.commit(); db.refresh(document)
    return _document_item(document)


@app.put("/api/workspaces/{public_id}/documents/{document_id}")
def update_document(public_id: str, document_id: int, body: PageUpdate, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    document = db.get(models.KnowledgeDocument, document_id)
    if not document or document.workspace_id != workspace.id:
        raise HTTPException(404, "Document not found")
    document.enabled = body.enabled
    db.commit()
    return _document_item(document, with_terms=False)


@app.delete("/api/workspaces/{public_id}/documents/{document_id}")
def delete_document(public_id: str, document_id: int, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    document = db.get(models.KnowledgeDocument, document_id)
    if not document or document.workspace_id != workspace.id:
        raise HTTPException(404, "Document not found")
    db.delete(document)
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id=_actor(request), action="document.delete",
                             detail={"name": document.name[:120]}))
    db.commit()
    return {"deleted": document_id}


@app.post("/api/workspaces/{public_id}/glossary/test")
def test_glossary(public_id: str, body: GlossaryTest, request: Request, db: Session = Depends(get_db)):
    """Which uploaded terms a question would use, and the tables they point the planner to."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    matched = knowledge.relink(knowledge.match_terms(body.question, _workspace_terms(db, workspace.id)),
                               _cached_metadata(db, workspace.id))
    return {"terms": matched}


# Learned reports --------------------------------------------------------------------------------

@app.post("/api/actions/observe")
def observe_actions(body: ObservationBatch, request: Request, db: Session = Depends(get_db)):
    """Report calls the host app made while a signed-in user worked (widget with data-learn="true").
    Each is merged into a learned report that an admin must approve before the assistant uses it."""
    identity = get_identity(request)
    if identity.get("workspace") != body.workspace_id:
        raise HTTPException(403, "Token workspace mismatch")
    workspace = workspace_or_404(db, body.workspace_id)
    origin = request.headers.get("origin", "")
    if origin and origin not in origins:
        raise HTTPException(403, "Origin is not allowed")
    if not rules_mod.load(db, workspace.id)["learn_from_use"]:
        return {"accepted": 0, "learning": False}
    accepted = 0
    for observation in body.observations:
        if actions_mod.acceptable(observation) and actions_mod.observe(db, workspace.id, observation,
                                                                       identity.get("roles", [])):
            accepted += 1
            db.flush()
    db.commit()
    return {"accepted": accepted, "learning": True}


def _action_item(action: models.ReportAction) -> dict:
    return {"id": action.id, "name": action.name, "method": action.method, "route": action.route,
            "origin": action.origin, "status": action.status, "mode": action.mode, "source_id": action.source_id,
            "observations": action.observations,
            "first_seen": action.first_seen.isoformat() if action.first_seen else None,
            "last_seen": action.last_seen.isoformat() if action.last_seen else None,
            "config": actions_mod.effective_config(action), "suggested": actions_mod.suggest_config(action),
            "learned": actions_mod.summary(action)}


def _action_or_404(db: Session, workspace: models.Workspace, action_id: int) -> models.ReportAction:
    action = db.get(models.ReportAction, action_id)
    if not action or action.workspace_id != workspace.id:
        raise HTTPException(404, "Learned report not found")
    return action


@app.get("/api/workspaces/{public_id}/actions")
def list_actions(public_id: str, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    rows = db.scalars(select(models.ReportAction).where(models.ReportAction.workspace_id == workspace.id)
                      .order_by(models.ReportAction.last_seen.desc(), models.ReportAction.id.desc())).all()
    return {"learning": rules_mod.load(db, workspace.id)["learn_from_use"], "actions": [_action_item(a) for a in rows]}


@app.put("/api/workspaces/{public_id}/actions/{action_id}")
def update_action(public_id: str, action_id: int, body: ActionUpdate, request: Request, db: Session = Depends(get_db)):
    """Approve, edit or ignore a learned report: its name, options, columns, roles and how it is called."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    action = _action_or_404(db, workspace, action_id)
    if body.mode == "server":
        source = db.get(models.DataSource, body.source_id) if body.source_id else None
        if not source or source.workspace_id != workspace.id or source.kind != "api":
            raise HTTPException(422, "Choose the API source the backend should call this report through.")
    names = {p.name for p in body.params}
    missing_path = [n for n in re.findall(r"\{([^}]+)\}", action.route) if n not in names]
    if missing_path:
        raise HTTPException(422, f"Keep the address option {missing_path[0]}: the report's address needs it.")
    for param in body.params:
        if param.type == "enum" and not param.choices and not param.fixed:
            raise HTTPException(422, f"{param.label or param.name}: a list option needs at least one choice.")
        if param.type in ("date", "month") and param.default and not (
                actions_mod.resolve_rule(param.default, date.today()) or
                actions_mod.parse_value(param.default, param.format or "YYYY-MM-DD")):
            raise HTTPException(422, f"{param.label or param.name}: the default must be a date or a rule such as "
                                     "today, start_of_month or days:-30.")
    action.status, action.name, action.mode = body.status, body.name.strip(), body.mode
    action.source_id = body.source_id if body.mode == "server" else None
    action.config = {"params": [p.model_dump() for p in body.params], "fields": [f.model_dump() for f in body.fields],
                     "rows_path": body.rows_path, "roles": body.roles, "keywords": body.keywords,
                     "description": body.description}
    if body.forget_learning:
        actions_mod.forget_questions(action)
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id=_actor(request), action="report.update",
                             detail={"id": action.id, "status": action.status, "mode": action.mode,
                                     "forgot_questions": body.forget_learning}))
    db.commit()
    return _action_item(action)


@app.delete("/api/workspaces/{public_id}/actions/{action_id}")
def delete_action(public_id: str, action_id: int, request: Request, db: Session = Depends(get_db)):
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    action = _action_or_404(db, workspace, action_id)
    db.delete(action)
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id=_actor(request), action="report.delete",
                             detail={"id": action_id, "name": action.name[:120]}))
    db.commit()
    return {"deleted": action_id}


@app.post("/api/workspaces/{public_id}/actions/test")
def test_actions(public_id: str, body: GlossaryTest, request: Request, db: Session = Depends(get_db)):
    """Which learned report a question would run (approved or still waiting), and with which options."""
    _require_admin(request, public_id)
    workspace = workspace_or_404(db, public_id)
    candidates = db.scalars(select(models.ReportAction).where(models.ReportAction.workspace_id == workspace.id,
                                                              models.ReportAction.status != "ignored")).all()
    terms = knowledge.match_terms(body.question, _workspace_terms(db, workspace.id))
    ranked = actions_mod.rank(body.question, candidates, terms)
    if not ranked:
        return {"action": None}
    action, score, sure = ranked[0]
    close = [item for item in ranked[1:4] if item[1] >= score - 0.05]
    config = actions_mod.effective_config(action)
    try:
        filled = actions_mod.fill(config, body.question)
        call = None if filled["missing"] else actions_mod.build_call(action, config, filled["values"])
    except actions_mod.OptionError as exc:
        filled, call = {"used": [], "missing": [str(exc)], "prefill": {}}, None
    return {"action": {"id": action.id, "name": action.name, "status": action.status}, "score": score, "sure": sure,
            "ask_which": bool(close and not sure),
            "others": [{"id": a.id, "name": a.name, "score": s} for a, s, _ in ranked[1:4]],
            "used": filled["used"], "missing": filled["missing"], "prefill": filled.get("prefill", {}),
            "call": {k: call[k] for k in ("method", "path", "query", "body")} if call else None}


# The all-in-one Docker image bundles the dashboard and the widget (frontend static export) and
# serves them here, so one port runs everything. Mounted last: every API route above wins.
def _dashboard_dir() -> Path | None:
    folder = Path(settings.static_dir) if settings.static_dir else Path(__file__).resolve().parents[1] / "static"
    return folder if (folder / "index.html").is_file() else None


DASHBOARD_DIR = _dashboard_dir()
if DASHBOARD_DIR:
    app.mount("/", StaticFiles(directory=DASHBOARD_DIR, html=True), name="dashboard")
else:
    app.add_api_route("/", root, methods=["GET"], include_in_schema=False)
