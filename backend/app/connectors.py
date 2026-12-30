import ipaddress
import socket
import re
from urllib.parse import urlparse
import httpx
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from .config import settings

BLOCKED_TABLES = {"mysql", "information_schema", "performance_schema", "sys"}


def normalize_api_base(value: str) -> str:
    """Accept local HTTP or deployed HTTPS API origins and OpenAPI document URLs."""
    value = value.strip().rstrip("/")
    for suffix in ("/openapi.json", "/swagger.json", "/api-docs"):
        if value.lower().endswith(suffix):
            value = value[:-len(suffix)]
            break
    return validate_public_http_url(value)


async def discover_api(base_url: str, credential: str | None = None) -> dict:
    base = normalize_api_base(base_url)
    headers = {"Accept": "application/json"}
    if credential:
        headers["Authorization"] = f"Bearer {credential}"
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        response = None
        for path in ("/openapi.json", "/swagger.json", "/api-docs"):
            candidate = await client.get(base + path, headers=headers)
            if candidate.status_code == 200:
                try:
                    payload = candidate.json()
                except ValueError:
                    continue
                if isinstance(payload, dict) and isinstance(payload.get("paths"), dict):
                    response = payload
                    break
        if response is None:
            raise ValueError("No OpenAPI/Swagger document found at the common documentation paths")
    found = []
    for path, operations in response["paths"].items():
        if not isinstance(operations, dict) or not path.startswith("/") or ".." in path:
            continue
        for method, operation in operations.items():
            if method.lower() not in {"get", "post"} or not isinstance(operation, dict):
                continue
            # Exclude destructive or ambiguous operations; parameters and responses remain admin-reviewed metadata.
            found.append({"name": str(operation.get("summary") or operation.get("operationId") or f"{method.upper()} {path}")[:120],
                          "method": method.upper(), "path": path,
                          "description": str(operation.get("description") or "")[:1000],
                          "parameters": operation.get("parameters", [])[:30] if isinstance(operation.get("parameters", []), list) else [],
                          "response_schema": operation.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {}).get("schema", {})})
    if not found:
        raise ValueError("The API specification contains no supported GET or POST endpoints")
    return {"base_url": base, "title": response.get("info", {}).get("title", "Discovered API"), "endpoints": found[:100]}


def validate_public_http_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("API base URL must use HTTP or HTTPS without embedded credentials")
    if parsed.scheme == "http":
        if parsed.hostname.lower() not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("HTTP is enabled for localhost testing only. Use HTTPS for remote APIs.")
        return value.rstrip("/")
    # Prevent common SSRF targets. Production deployments should also enforce network egress policy.
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
        for item in addresses:
            addr = ipaddress.ip_address(item[4][0])
            if not addr.is_global:
                raise ValueError("API host resolves to a non-public address")
    except socket.gaierror as exc:
        raise ValueError("API host could not be resolved") from exc
    return value.rstrip("/")


async def fetch_api(config: dict, credential: str | None, endpoint: dict | None = None,
                    user_context: dict | None = None) -> list[dict]:
    base = validate_public_http_url(config["base_url"])
    path = (endpoint or config).get("path", "/")
    if not path.startswith("/") or ".." in path:
        raise ValueError("Endpoint path must be an absolute path without traversal")
    method = (endpoint or config).get("method", "GET").upper()
    if method not in {"GET", "POST"}:
        raise ValueError("Only GET and POST are supported")
    headers = _api_headers(config, credential, user_context or {})
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        params = {}
        # Only safe path parameters and declared query parameters are forwarded from user claims.
        for item in (endpoint or {}).get("parameters", []):
            if item.get("in") == "query" and item.get("name") in (config.get("query_parameters") or []):
                params[item["name"]] = config.get("query_parameter_values", {}).get(item["name"])
        response = await client.request(method, base + path, headers=headers,
                                        params={**config.get("params", {}), **params},
                                        json=config.get("body") if method == "POST" else None)
        response.raise_for_status()
        payload = response.json()
    if isinstance(payload, list):
        return payload[:200]
    if isinstance(payload, dict):
        key = (endpoint or {}).get("response_key") or config.get("results_key")
        rows = payload.get(key) if key else payload.get("results", payload.get("data", [payload]))
        return rows[:200] if isinstance(rows, list) else [rows]
    return []


async def call_api(config: dict, credential: str | None, call: dict, user_context: dict | None = None,
                   timeout_seconds: int = 12):
    """Make a learned report call (see actions.build_call) against an API source; returns the JSON payload."""
    base = validate_public_http_url(config["base_url"])
    path = str(call.get("path") or "")
    if not path.startswith("/") or ".." in path or "//" in path or "://" in path:
        raise ValueError("Report path must be an absolute path without traversal")
    method = str(call.get("method") or "GET").upper()
    if method not in {"GET", "POST"}:
        raise ValueError("Only GET and POST are supported")
    headers = _api_headers(config, credential, user_context or {})
    if (call.get("headers") or {}).get("X-Requested-With") == "XMLHttpRequest":
        headers["X-Requested-With"] = "XMLHttpRequest"
    body = call.get("body") if method == "POST" else None
    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False) as client:
        response = await client.request(method, base + path, headers=headers, params=call.get("query") or {},
                                        data=body if call.get("body_kind") == "form" else None,
                                        json=body if call.get("body_kind") != "form" else None)
        response.raise_for_status()
        return response.json()


def _api_headers(config: dict, credential: str | None, user_context: dict) -> dict:
    """Accept JSON; the service credential or the user's own upstream token; forwarded user claims."""
    headers = {"Accept": "application/json"}
    auth_mode = config.get("auth_mode", "service")
    if auth_mode == "user_token":
        if not user_context.get("upstream_token"):
            raise ValueError("This API is configured for per-user authentication, but the host token contains no upstream token for this source")
        headers["Authorization"] = f"Bearer {user_context['upstream_token']}"
    elif credential:
        headers["Authorization"] = f"Bearer {credential}"
    if config.get("forward_user_id") and user_context.get("user_id"):
        headers["X-User-ID"] = str(user_context["user_id"])[:160]
    if config.get("forward_roles") and user_context.get("roles"):
        headers["X-User-Roles"] = ",".join(str(role)[:80] for role in user_context["roles"][:20])
    if config.get("forward_attributes"):
        for claim in config["forward_attributes"]:
            if claim in user_context.get("attributes", {}):
                header = "X-User-" + re.sub(r"[^A-Za-z0-9-]", "-", str(claim))[:60]
                headers[header] = str(user_context["attributes"][claim])[:200]
    return headers


def fetch_mysql(config: dict, credential: str | None, sql: str, params: dict | None = None,
                timeout_seconds: int = 5) -> list[dict]:
    return fetch_readonly_sql(config, credential, sql, "mysql", params, timeout_seconds)


def fetch_sqlserver(config: dict, credential: str | None, sql: str, params: dict | None = None,
                    timeout_seconds: int = 5) -> list[dict]:
    return fetch_readonly_sql(config, credential, sql, "sqlserver", params, timeout_seconds)


def fetch_oracle(config: dict, credential: str | None, sql: str, params: dict | None = None,
                 timeout_seconds: int = 5) -> list[dict]:
    return fetch_readonly_sql(config, credential, sql, "oracle", params, timeout_seconds)


def _database_url_with_credential(config: dict, credential: str | None) -> str:
    """Apply the separately stored secret to a SQLAlchemy URL without exposing it in logs/UI."""
    url = config["url"]
    if "{credential}" in url:
        from urllib.parse import quote_plus
        return url.replace("{credential}", quote_plus(credential or ""))
    if credential:
        parsed = make_url(url)
        if parsed.username and not parsed.password:
            return parsed.set(password=credential).render_as_string(hide_password=False)
    return url


def discover_database_schema(config: dict, credential: str | None, dialect: str) -> list[dict]:
    """Read database metadata only and return user tables with column names and types."""
    url = _database_url_with_credential(config, credential)
    if dialect == "sqlserver" and "+pyodbc" in url:
        connect_args = {"timeout": 8}
    elif dialect == "oracle" and "+oracledb" in url:
        connect_args = {"tcp_connect_timeout": 8}
    else:
        connect_args = {"connect_timeout": 5}
    engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
    try:
        inspector = inspect(engine)
        result = []
        for table in inspector.get_table_names()[:100]:
            if table.lower() in BLOCKED_TABLES or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
                continue
            columns = inspector.get_columns(table)[:80]
            result.append({"name": table, "columns": [
                {"name": str(col["name"]), "type": str(col["type"])[:80]} for col in columns
            ]})
        return result
    finally:
        engine.dispose()


# One GROUP BY item: a column (optionally quoted), or one of the date-period expressions the planner
# builds (Oracle TO_CHAR, MySQL DATE_FORMAT, SQL Server CONVERT). Matched against the lower-cased SQL.
_GROUP_ITEM = (r"(?:[\[\"`]?[a-z_][a-z0-9_]*[\]\"`]?"
               r"|to_char\(\s*\"?[a-z_][a-z0-9_]*\"?\s*,\s*'yyyy(?:-mm(?:-dd)?)?'\s*\)"
               r"|date_format\(\s*`?[a-z_][a-z0-9_]*`?\s*,\s*'%y(?:-%m(?:-%d)?)?'\s*\)"
               r"|convert\(\s*char\(\s*(?:4|7|10)\s*\)\s*,\s*\[?[a-z_][a-z0-9_]*\]?\s*,\s*120\s*\))")


def fetch_readonly_sql(config: dict, credential: str | None, sql: str, dialect: str,
                       params: dict | None = None, timeout_seconds: int = 5) -> list[dict]:
    allowed = config.get("tables", [])
    lower = sql.lower().strip()
    if not lower.startswith("select ") or ";" in lower or any(word in lower for word in (" insert ", " update ", " delete ", " drop ", " alter ", " union ", " join ", " outfile ", " load_file ", " sleep(", " benchmark(")):
        raise ValueError("Only a single read-only SELECT is permitted")
    if not allowed:
        raise ValueError("No tables are allowlisted for this source")
    # Only use SQL generated from known table names, each safely quoted. A production query planner
    # should emit a structured AST and bind all user values, never raw model SQL.
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in allowed):
        raise ValueError("Replace the '*' table placeholder with real allowed table names, such as customers or orders")
    match = re.search(r"\bfrom\s+[\[\"`]?([A-Za-z_][A-Za-z0-9_]*)[\]\"`]?(?:\.([A-Za-z_][A-Za-z0-9_]*))?", lower)
    mentioned = [match.group(1)] if match else []
    mentioned_name = (match.group(2) or match.group(1)) if match else ""
    if len(mentioned) != 1 or mentioned_name not in {n.lower() for n in allowed} or mentioned_name in BLOCKED_TABLES:
        raise ValueError("Query does not reference an allowed table")
    if not re.fullmatch(r"select\s+.{1,2000}?\s+from\s+[\[\"`]?[a-z_][a-z0-9_]*[\]\"`]?(?:\.[\[\"`]?([a-z_][a-z0-9_]*)[\]\"`]?)?(?:\s+where\s+.{1,1000})?(?:\s+group\s+by\s+" + _GROUP_ITEM + r"(?:\s*,\s*" + _GROUP_ITEM + r")?)?(?:\s+order\s+by\s+[\[\"`]?([a-z_][a-z0-9_]*)[\]\"`]?(?:\s+(?:asc|desc))?)?(?:\s+(?:limit\s+\d{1,3}|fetch\s+first\s+\d{1,3}\s+rows?\s+only|offset\s+\d+\s+rows?(?:\s+fetch\s+next\s+\d+\s+rows?\s+only)?))?", lower, re.I):
        raise ValueError("Query uses unsupported SQL syntax")
    if re.search(r"--|/\*|\*/|#|\b(or|and)\s+\d+\s*=\s*\d+", lower):
        raise ValueError("Query contains unsupported expressions")
    if dialect == "mysql" and not re.search(r"\blimit\s+\d+\b", lower):
        sql = sql.rstrip() + " LIMIT 200"
    elif dialect == "sqlserver" and not re.match(r"(?is)^\s*select\s+top\s*\(", sql) and not re.search(r"\boffset\s+\d+\s+rows", lower):
        sql = re.sub(r"(?is)^\s*select\s+", "SELECT TOP (200) ", sql, count=1)
    elif dialect == "oracle" and not re.search(r"\b(fetch\s+first|offset)\s+\d+", lower):
        sql = sql.rstrip() + " FETCH FIRST 200 ROWS ONLY"
    url = _database_url_with_credential(config, credential)
    if dialect == "sqlserver" and "+pyodbc" in url:
        connect_args = {"timeout": 8}
    elif dialect == "oracle" and "+oracledb" in url:
        connect_args = {"tcp_connect_timeout": 8}
    else:
        connect_args = {"connect_timeout": 5}
    engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
    try:
        with engine.connect() as conn:
            # Stop long queries on the database side (an admin rule sets the limit, 1 to 60 seconds).
            seconds = max(1, min(int(timeout_seconds or 5), 60))
            raw = conn.connection.dbapi_connection
            if dialect == "mysql":
                conn.exec_driver_sql(f"SET SESSION MAX_EXECUTION_TIME={seconds * 1000}")
            elif dialect == "sqlserver" and hasattr(raw, "timeout"):
                raw.timeout = seconds  # pyodbc: query timeout in seconds
            elif dialect == "oracle" and hasattr(raw, "call_timeout"):
                raw.call_timeout = seconds * 1000  # python-oracledb: round-trip timeout in milliseconds
            # Filter values from the planner are always bound parameters, never SQL text.
            result = conn.execute(text(sql), params or {}).mappings().fetchmany(200)
            return [dict(row) for row in result]
    finally:
        engine.dispose()
