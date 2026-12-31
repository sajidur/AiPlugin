import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# The README starts the API from backend/, but .env lives at the project root. Without it the
# default JWT_SECRET is used and stored source credentials can no longer be decrypted.
_PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"
# The Docker image keeps the secrets it creates on first start in its data volume (app/bootstrap.py).
# Lowest priority: .env files and environment variables override it.
_SECRETS_ENV = os.environ.get("QUERYPILOT_SECRETS_FILE", "")
_ENV_FILES = ((Path(_SECRETS_ENV),) if _SECRETS_ENV else ()) + (_PROJECT_ENV, Path(".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILES, extra="ignore")
    database_url: str = "sqlite:///./aiplugin.db"
    jwt_secret: str = "development-only-change-this-secret-before-deploying"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "gemma3:4b"
    # CPU-only inference of a 4B model takes about a minute per plan; GPUs answer in seconds.
    ollama_timeout_seconds: float = 300.0
    ollama_keep_alive: str = "30m"
    # Learning from past searches stores each question and its plan (never result rows).
    search_learning_enabled: bool = True
    search_log_retention_days: int = 90
    backend_cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173"
    credential_encryption_key: str = ""

    # Deployment. "production" refuses to start with an unsafe configuration (see problems()).
    app_env: str = "development"
    # Signs administrators in to the dashboard and can mint tokens for any workspace. In development
    # with no key set, the dashboard signs in without one.
    admin_api_key: str = ""
    admin_session_minutes: int = 480
    embed_token_minutes: int = 10
    # Requests per minute per client (per bearer token, else per IP address). 0 turns a limit off.
    rate_limit_per_minute: int = 600
    rate_limit_search_per_minute: int = 60
    rate_limit_sign_in_per_minute: int = 10
    # Read the client address from X-Forwarded-For (only behind a proxy you control).
    trust_proxy: bool = False
    max_request_bytes: int = 2_000_000
    # Interactive API docs at /docs. Default: on in development, off in production.
    enable_api_docs: bool | None = None
    log_format: str = "json"  # json or text
    # Built dashboard files served at / (the all-in-one Docker image). Empty: backend/static when present.
    static_dir: str = ""

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in ("production", "prod")

    @property
    def open_sign_in(self) -> bool:
        """Development without an admin key: the dashboard and demo tokens need no key."""
        return not self.is_production and not self.admin_api_key

    @property
    def api_docs(self) -> bool:
        return (not self.is_production) if self.enable_api_docs is None else self.enable_api_docs

    def problems(self) -> list[str]:
        """What makes this configuration unsafe to run in production (names only, never values)."""
        found = []

        def placeholder(value: str) -> bool:
            return any(word in value.lower() for word in ("development-only", "replace-with", "change-this", "changeme"))

        if placeholder(self.jwt_secret) or len(self.jwt_secret) < 32:
            found.append("JWT_SECRET must be a random value of at least 32 characters")
        if placeholder(self.admin_api_key) or len(self.admin_api_key) < 24:
            found.append("ADMIN_API_KEY must be set to a random value of at least 24 characters")
        if not self.credential_encryption_key:
            found.append("CREDENTIAL_ENCRYPTION_KEY must be set, so rotating JWT_SECRET keeps stored credentials readable")
        else:
            from cryptography.fernet import Fernet
            try:
                Fernet(self.credential_encryption_key.encode())
            except (ValueError, TypeError):
                found.append("CREDENTIAL_ENCRYPTION_KEY must be a Fernet key (python -m app.manage secrets makes one)")
        origins = [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]
        if not origins or "*" in origins:
            found.append("BACKEND_CORS_ORIGINS must list your app and dashboard origins (no *)")
        return found

    def advice(self) -> list[str]:
        """Not fatal, but worth fixing before going live."""
        found = []
        origins = [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]
        if any(o.startswith("http://") and "localhost" not in o and "127.0.0.1" not in o for o in origins):
            found.append("BACKEND_CORS_ORIGINS should use https:// origins")
        if self.database_url.startswith("sqlite"):
            found.append("DATABASE_URL should point to MySQL (or another server database), not SQLite")
        return found

    @property
    def effective_credential_key(self) -> str:
        import base64
        import hashlib
        if self.credential_encryption_key:
            return self.credential_encryption_key
        return base64.urlsafe_b64encode(hashlib.sha256(self.jwt_secret.encode()).digest()).decode()


settings = Settings()
