import jwt
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
from .config import settings

ALGORITHM = "HS256"


def issue_token(workspace_id: str, user_id: str, roles: list[str], attributes: dict | None = None,
                api_tokens: dict[str, str] | None = None) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"iss": "querypilot", "aud": "querypilot-embed", "sub": user_id,
                       "workspace": workspace_id, "roles": roles, "attributes": attributes or {},
                       "api_tokens": api_tokens or {}, "iat": now,
                       "exp": now + timedelta(minutes=10)}, settings.jwt_secret, algorithm=ALGORITHM)


def get_identity(request: Request) -> dict:
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "A short-lived bearer token is required")
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM],
                          audience="querypilot-embed", issuer="querypilot")
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired token") from exc
