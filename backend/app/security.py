import hashlib
import hmac
import secrets
import jwt
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
from .config import settings

ALGORITHM = "HS256"
EMBED_AUDIENCE = "querypilot-embed"    # widget and host-app user tokens (short-lived)
ADMIN_AUDIENCE = "querypilot-admin"    # dashboard sign-in sessions of platform administrators
KEY_PREFIX = "qpk_"


def issue_token(workspace_id: str, user_id: str, roles: list[str], attributes: dict | None = None,
                api_tokens: dict[str, str] | None = None) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"iss": "querypilot", "aud": EMBED_AUDIENCE, "sub": user_id,
                       "workspace": workspace_id, "roles": roles, "attributes": attributes or {},
                       "api_tokens": api_tokens or {}, "iat": now,
                       "exp": now + timedelta(minutes=settings.embed_token_minutes)}, settings.jwt_secret,
                      algorithm=ALGORITHM)


def issue_admin_session(actor: str) -> str:
    """A dashboard session for a platform administrator. It cannot be used as a widget token."""
    now = datetime.now(timezone.utc)
    return jwt.encode({"iss": "querypilot", "aud": ADMIN_AUDIENCE, "sub": actor, "platform_admin": True,
                       "iat": now, "exp": now + timedelta(minutes=settings.admin_session_minutes)},
                      settings.jwt_secret, algorithm=ALGORITHM)


def _bearer(request: Request) -> str:
    return request.headers.get("authorization", "").removeprefix("Bearer ").strip()


def get_identity(request: Request) -> dict:
    token = _bearer(request)
    if not token:
        raise HTTPException(401, "A short-lived bearer token is required")
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM],
                          audience=EMBED_AUDIENCE, issuer="querypilot")
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired token") from exc


def admin_session(request: Request) -> dict | None:
    """The platform administrator's session, when the bearer token is one; otherwise None."""
    token = _bearer(request)
    if not token:
        return None
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], audience=ADMIN_AUDIENCE,
                            issuer="querypilot")
    except jwt.PyJWTError:
        return None
    return claims if claims.get("platform_admin") is True else None


def same_secret(given: str, expected: str) -> bool:
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def new_server_key() -> tuple[str, str, str]:
    """(key, prefix, sha256 hash). Only the hash is stored; the key is shown once."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[:12], hash_key(key)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
