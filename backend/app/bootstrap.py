"""Start the all-in-one Docker image: create first-run secrets in the data volume, then the API server.

The image runs `python -m app.bootstrap`. On the first start it writes JWT_SECRET,
CREDENTIAL_ENCRYPTION_KEY and ADMIN_API_KEY to $QUERYPILOT_SECRETS_FILE (/data/secrets.env,
readable by this user only). It prints the admin key once. Values set as environment variables
always win, so a secret manager can supply them instead. Later starts reuse the file, so the
admin key and stored source passwords keep working across restarts and image upgrades.
"""
import os
import secrets
import sys
from pathlib import Path

GENERATED = ("JWT_SECRET", "CREDENTIAL_ENCRYPTION_KEY", "ADMIN_API_KEY")
HEADER = ("# Created by QueryPilot on first start. Keep it with the database (same volume): without it,\n"
          "# stored source passwords cannot be read and the admin key changes. Never commit or share it.\n")


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip()
    return values


def new_value(name: str) -> str:
    if name == "CREDENTIAL_ENCRYPTION_KEY":
        from cryptography.fernet import Fernet
        return Fernet.generate_key().decode()
    return secrets.token_urlsafe(48 if name == "JWT_SECRET" else 32)


def ensure_secrets(path: Path, environ=os.environ) -> dict[str, str]:
    """Create the secrets that neither the environment nor the file has. Returns what was created."""
    stored = read_env_file(path)
    created = {name: new_value(name) for name in GENERATED if not environ.get(name) and not stored.get(name)}
    if created:
        path.parent.mkdir(parents=True, exist_ok=True)
        first = not path.exists()
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            if first:
                handle.write(HEADER)
            handle.writelines(f"{name}={value}\n" for name, value in created.items())
        os.chmod(path, 0o600)
    return created


def writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".querypilot-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def server_command() -> list[str]:
    return [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0",
            "--port", os.environ.get("PORT", "8000"),
            "--workers", os.environ.get("WEB_CONCURRENCY", "1"),
            "--proxy-headers", "--forwarded-allow-ips=" + os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
            "--no-access-log"]  # the app writes its own access log (JSON by default)


def main() -> int:
    data = Path(os.environ.get("QUERYPILOT_DATA", "/data"))
    secrets_file = Path(os.environ.get("QUERYPILOT_SECRETS_FILE", str(data / "secrets.env")))
    os.environ["QUERYPILOT_SECRETS_FILE"] = str(secrets_file)  # read by app.config
    if not writable(secrets_file.parent):
        uid = getattr(os, "getuid", lambda: 10001)()
        print(f"QueryPilot cannot write to {secrets_file.parent}. Use a named volume "
              f"(-v querypilot-data:{data}), or give the folder you mounted to user id {uid} "
              f"(sudo chown -R {uid} <folder>).", file=sys.stderr)
        return 1
    created = ensure_secrets(secrets_file)

    from .config import settings  # only now: it reads the secrets file created above
    if settings.is_production and settings.problems():
        print("QueryPilot will not start in production until these are fixed:", file=sys.stderr)
        for problem in settings.problems():
            print(f"  - {problem}", file=sys.stderr)
        return 1

    line = "=" * 78
    print(line)
    print(f"  QueryPilot ({'production' if settings.is_production else 'development'}) is starting on port "
          f"{os.environ.get('PORT', '8000')} inside the container.")
    print("  Open the dashboard at http://localhost:8000 (or the host port you published).")
    if "ADMIN_API_KEY" in created:
        print("  Admin key for the dashboard (shown this once, kept in the data volume):")
        print(f"      {created['ADMIN_API_KEY']}")
    elif settings.admin_api_key:
        print("  Sign in with your admin key. Show it again: docker exec <container> python -m app.manage admin-key")
    if settings.database_url.startswith("sqlite"):
        print(f"  Data: SQLite in {data}. For many users, set DATABASE_URL to MySQL.")
    print(f"  AI model: {settings.ollama_model} at {settings.ollama_base_url} (reports learned from your app work without it).")
    print(line, flush=True)

    command = server_command()
    os.execv(command[0], command)
    return 0  # not reached


if __name__ == "__main__":
    sys.exit(main())
