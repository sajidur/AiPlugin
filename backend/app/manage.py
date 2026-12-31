"""Operations commands for administrators. Run from the backend folder:

    python -m app.manage check                     configuration checklist (exit code 1 if production is unsafe)
    python -m app.manage secrets                   new random values for JWT_SECRET, ADMIN_API_KEY, CREDENTIAL_ENCRYPTION_KEY
    python -m app.manage credential-key            the credential key in use now (pin it before rotating JWT_SECRET)
    python -m app.manage admin-key                 the dashboard admin key in use (Docker: created on first start)
    python -m app.manage create-workspace "ERP"    a workspace and its first server key
    python -m app.manage create-key <workspace id> [name]
    python -m app.manage revoke-key <workspace id> <key prefix>

Keys and secrets are printed once, to this terminal only. Store them in your secret manager.
"""
import secrets
import sys
from datetime import datetime, timezone
from cryptography.fernet import Fernet
from sqlalchemy import select
from .config import settings


def _db():
    from . import models
    from .db import SessionLocal, engine
    models.Base.metadata.create_all(bind=engine)
    return models, SessionLocal()


def check() -> int:
    environment = "production" if settings.is_production else "development"
    print(f"Environment: {environment}")
    print(f"Dashboard sign-in: {'open (development, no ADMIN_API_KEY)' if settings.open_sign_in else 'admin key'}")
    problems, advice = settings.problems(), settings.advice()
    label = "Blocks production" if settings.is_production else "Fix before production"
    for item in problems:
        print(f"  [{label}] {item}")
    for item in advice:
        print(f"  [Advice] {item}")
    if not problems and not advice:
        print("  Ready for production.")
    return 1 if settings.is_production and problems else 0


def new_secrets() -> int:
    print("# Add these to the deployment's secret store or .env. Never commit them.")
    print(f"JWT_SECRET={secrets.token_urlsafe(48)}")
    print(f"ADMIN_API_KEY={secrets.token_urlsafe(32)}")
    print(f"CREDENTIAL_ENCRYPTION_KEY={Fernet.generate_key().decode()}")
    print("# An existing installation already has stored credentials: keep its credential key")
    print("# (python -m app.manage credential-key) instead of the new one above.")
    return 0


def credential_key() -> int:
    print(settings.effective_credential_key)
    return 0


def admin_key() -> int:
    if not settings.admin_api_key:
        print("No ADMIN_API_KEY is set: the dashboard signs in without one (development only).", file=sys.stderr)
        return 1
    print(settings.admin_api_key)
    return 0


def _workspace(models, db, public_id: str):
    workspace = db.scalar(select(models.Workspace).where(models.Workspace.public_id == public_id))
    if not workspace:
        print(f"No workspace with id {public_id}", file=sys.stderr)
    return workspace


def _add_key(models, db, workspace, name: str) -> str:
    from .security import new_server_key
    key, prefix, digest = new_server_key()
    db.add(models.WorkspaceKey(workspace_id=workspace.id, name=name[:120], prefix=prefix, key_hash=digest,
                               created_by="cli"))
    db.add(models.AuditEvent(workspace_id=workspace.id, actor_id="cli", action="key.create",
                             detail={"name": name[:120], "prefix": prefix}))
    return key


def create_workspace(name: str) -> int:
    models, db = _db()
    with db:
        workspace = models.Workspace(name=name[:120], public_id=secrets.token_urlsafe(18))
        db.add(workspace)
        db.flush()
        key = _add_key(models, db, workspace, "Default")
        db.add(models.AuditEvent(workspace_id=workspace.id, actor_id="cli", action="workspace.create",
                                 detail={"name": workspace.name}))
        db.commit()
        print(f"Workspace: {workspace.name}")
        print(f"Workspace id (data-workspace): {workspace.public_id}")
        print(f"Server key (X-Api-Key, shown once): {key}")
    return 0


def create_key(public_id: str, name: str = "Server") -> int:
    models, db = _db()
    with db:
        workspace = _workspace(models, db, public_id)
        if not workspace:
            return 1
        key = _add_key(models, db, workspace, name)
        db.commit()
        print(f"Server key (X-Api-Key, shown once): {key}")
    return 0


def revoke_key(public_id: str, prefix: str) -> int:
    models, db = _db()
    with db:
        workspace = _workspace(models, db, public_id)
        if not workspace:
            return 1
        rows = db.scalars(select(models.WorkspaceKey).where(models.WorkspaceKey.workspace_id == workspace.id,
                                                             models.WorkspaceKey.prefix == prefix,
                                                             models.WorkspaceKey.revoked_at.is_(None))).all()
        for row in rows:
            row.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.add(models.AuditEvent(workspace_id=workspace.id, actor_id="cli", action="key.revoke",
                                     detail={"id": row.id, "name": row.name, "prefix": row.prefix}))
        db.commit()
        print(f"Revoked {len(rows)} key(s).")
    return 0 if rows else 1


COMMANDS = {"check": (check, 0), "secrets": (new_secrets, 0), "credential-key": (credential_key, 0),
            "admin-key": (admin_key, 0),
            "create-workspace": (create_workspace, 1), "create-key": (create_key, 1), "revoke-key": (revoke_key, 2)}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        return 2
    command, needed = COMMANDS[argv[0]]
    args = argv[1:]
    if len(args) < needed:
        print(__doc__)
        return 2
    return command(*args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
