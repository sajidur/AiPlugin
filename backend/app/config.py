from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# The README starts the API from backend/, but .env lives at the project root. Without it the
# default JWT_SECRET is used and stored source credentials can no longer be decrypted.
_PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(_PROJECT_ENV, ".env"), extra="ignore")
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

    @property
    def effective_credential_key(self) -> str:
        import base64
        import hashlib
        if self.credential_encryption_key:
            return self.credential_encryption_key
        return base64.urlsafe_b64encode(hashlib.sha256(self.jwt_secret.encode()).digest()).decode()


settings = Settings()
