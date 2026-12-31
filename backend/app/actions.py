"""Report actions learned from real use of the host application.

With the widget embedded as data-learn="true", every report the host app loads (an API call whose
response holds rows) is summarized in the browser and sent here: the route, the options the user
chose (query string or form/JSON body values, with the label and the choices of the form control
each value came from), where the rows sit in the response, the column names and types, and the layout
of the table the page drew (header rows, labels, column order). Response values are never sent, and
options with secret-looking names (password, token, ...) are dropped in the browser and again here.

Observations of the same method and route (ids and dates in the path become {placeholders}) are merged
into one ReportAction. An admin reviews it. Once approved, a question that names the report ("sales
summary for Dhaka last month") runs the same call with the options taken from the question (no model
call), and the result is drawn with the host app's own column labels and header groups. The options
are returned with the result so the user can change them and run the report again, as on the host page.
"""
import calendar
import copy
import re
from datetime import date, datetime, timedelta, timezone
from statistics import median
from urllib.parse import quote
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from . import models
from .ai import humanize, tokens

MAX_ACTIONS = 300  # per workspace, so a chatty app cannot grow the table without bound
_MAX_VALUES = 30   # distinct values remembered per option
_MAX_KEYS = 120

# Option names whose values are never learned. Anti-forgery tokens are not learned either; the widget
# reads the current one from the page when it replays the call.
_SECRET = re.compile(r"pass|pwd|secret|token|auth(?!or)|sessionid|session_id|jsessionid|phpsessid|signature|otp|"
                     r"\bpin\b|cvv|card.?num|ssn|api.?key|private", re.I)
_PAGE_TOKEN = re.compile(r"csrf|xsrf|verificationtoken|antiforgery", re.I)
# Never learned: sign-in and token routes, and POST routes that change data.
_UNSAFE_ROUTE = re.compile(r"log.?in|log.?out|sign.?in|sign.?out|password|token|oauth|/auth\b|session", re.I)
_UNSAFE_POST = re.compile(r"create|add(?![a-z]*ress)|insert|save|update|edit|delete|remove|upload|import|approve|"
                          r"reject|submit|send|pay|transfer|cancel|register", re.I)
_SAFE_ROUTE = re.compile(r"^/[A-Za-z0-9_\-./~%{}:@,;=+!$]*$")
_ORIGIN = re.compile(r"^[A-Za-z0-9.-]+(:\d{1,5})?$")

# Words that shape a question rather than name a report.
_GENERIC = {"show", "get", "give", "me", "report", "reports", "list", "all", "data", "please", "need", "want", "see",
            "view", "open", "run", "display", "find", "my", "our", "details", "detail", "info", "information",
            "can", "you", "how", "many", "much", "us", "let", "make", "pull", "fetch", "load", "api", "get"}
# Button texts that say nothing about which report it is.
_GENERIC_LABELS = {"search", "show", "submit", "go", "view", "load", "apply", "filter", "refresh", "ok", "run",
                   "find", "get", "report", "generate", "preview", "display", "next", "previous", "prev", "more",
                   "print", "export", "excel", "pdf", "csv", "download", "show report", "view report",
                   "get report", "generate report", "search report"}
_ROUTE_NOISE = {"api", "rest", "service", "services", "svc", "json", "ajax", "data", "get", "list", "index", "aspx",
                "php", "do", "action", "handler", "ashx", "asmx", "cgi", "bin"}

DATE_FORMATS = ("YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "DD-MM-YYYY", "MM-DD-YYYY", "DD.MM.YYYY", "YYYY/MM/DD",
                "DD-MMM-YYYY", "YYYYMMDD", "YYYY-MM-DDTHH:mm:ss")
MONTH_FORMATS = ("YYYY-MM", "MM/YYYY", "MM-YYYY")
_MONTH_ABBR = [m.lower() for m in calendar.month_abbr]  # "", "jan", ...
_MONTHS = {**{m: i for i, m in enumerate(_MONTH_ABBR) if m}, **{m.lower(): i for i, m in enumerate(calendar.month_name) if m},
           "sept": 9}
_MONTH_RE = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _bump(counter: dict, key: str, cap: int = 20) -> None:
    if key in counter or len(counter) < cap:
        counter[key] = counter.get(key, 0) + 1


def _top(counter: dict | None) -> str | None:
    return max(counter.items(), key=lambda item: (item[1], item[0]))[0] if counter else None


# ---------- routes ----------------------------------------------------------------------------------

_ID_SEGMENT = re.compile(r"^(\d+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|"
                         r"[0-9a-fA-F]{16,}|(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{12,})$")
_DATE_SEGMENT = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


def route_template(path: str) -> tuple[str, list[tuple[str, str]]]:
    """/api/branches/12/sales/2025-11 -> ("/api/branches/{branch_id}/sales/{month}", [("branch_id", "12"), ...])."""
    out, found, previous = [], [], ""
    for segment in path.split("/"):
        if segment and (_DATE_SEGMENT.match(segment) or _ID_SEGMENT.match(segment)):
            if _DATE_SEGMENT.match(segment):
                name = "date" if segment.count("-") == 2 else "month"
            else:
                stem = re.sub(r"[^a-z0-9]", "", previous.lower())
                stem = stem[:-3] + "y" if stem.endswith("ies") else stem[:-1] if stem.endswith("s") and len(stem) > 3 else stem
                name = f"{stem}_id" if stem and not stem.isdigit() else "id"
            base, n = name, 2
            while any(existing == name for existing, _ in found):
                name, n = f"{base}{n}", n + 1
            found.append((name, segment))
            out.append("{" + name + "}")
        else:
            out.append(segment)
            previous = segment or previous
    return "/".join(out), found


def acceptable(observation) -> bool:
    """Only report-like reads are learned: GET/POST, a safe absolute path, not sign-in or a write, with columns."""
    route = observation.route
    if observation.method not in ("GET", "POST") or not route.startswith("/") or ".." in route or "//" in route:
        return False
    if not _SAFE_ROUTE.match(route) or _UNSAFE_ROUTE.search(route):
        return False
    if observation.method == "POST" and _UNSAFE_POST.search(route):
        return False
    if observation.origin and not _ORIGIN.match(observation.origin):
        return False
    return bool(observation.fields)


# ---------- option values ---------------------------------------------------------------------------

_DATE_NAME = re.compile(r"date|day|from|^to|to$|start|end|since|until|till|dt$|^dt|as_?of|period", re.I)
_YEAR_NAME = re.compile(r"year|yr|fy", re.I)


def value_type(name: str, value: str) -> tuple[str, str]:
    """(kind, format) of one option value: date/month/year with their format, number, boolean or text.
    An ambiguous day/month order (03/04/2025) gets a format ending in "?"."""
    v = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return "date", "YYYY-MM-DD"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?", v):
        return "date", "YYYY-MM-DDTHH:mm:ss"
    if re.fullmatch(r"\d{4}/\d{2}/\d{2}", v):
        return "date", "YYYY/MM/DD"
    match = re.fullmatch(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4})", v)
    if match:
        a, sep, b = int(match.group(1)), match.group(2), int(match.group(3))
        if a > 12 and b <= 12:
            return "date", f"DD{sep}MM{sep}YYYY"
        if b > 12 and a <= 12:
            return "date", f"MM{sep}DD{sep}YYYY"
        if a <= 12 and b <= 12:
            return "date", f"DD{sep}MM{sep}YYYY?"
    if re.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{4}", v) and v.split("-")[1].lower() in _MONTHS:
        return "date", "DD-MMM-YYYY"
    if re.fullmatch(r"(19|20)\d{6}", v) and _DATE_NAME.search(name) and parse_value(v, "YYYYMMDD"):
        return "date", "YYYYMMDD"
    if re.fullmatch(r"\d{4}-\d{2}", v) and 1 <= int(v[5:]) <= 12:
        return "month", "YYYY-MM"
    if re.fullmatch(r"\d{1,2}[/-]\d{4}", v) and 1 <= int(re.split(r"[/-]", v)[0]) <= 12:
        return "month", "MM/YYYY" if "/" in v else "MM-YYYY"
    if re.fullmatch(r"(19|20)\d{2}", v) and (_YEAR_NAME.search(name) or _DATE_NAME.search(name)):
        return "year", "YYYY"
    if v.lower() in ("true", "false"):
        return "boolean", ""
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return "number", ""
    return "text", ""


def _resolve_format(formats: dict) -> str:
    """The format most observations used; DD/MM vs MM/DD is settled by any unambiguous value seen."""
    if not formats:
        return ""
    plain = {f.rstrip("?"): 0 for f in formats}
    for f, n in formats.items():
        plain[f.rstrip("?")] += n
    for sep in "/.-":
        dm, md = f"DD{sep}MM{sep}YYYY", f"MM{sep}DD{sep}YYYY"
        if md in formats and dm not in formats and f"{dm}?" in formats:  # only unambiguous US values seen
            plain[md] += plain.pop(dm, 0)
    return _top(plain) or ""


def parse_value(value: str, fmt: str):
    """A learned option value back to a date (or (year, month), or year), or None."""
    v, fmt = value.strip(), fmt.rstrip("?")
    try:
        if fmt == "YYYY-MM-DDTHH:mm:ss":
            return date(int(v[:4]), int(v[5:7]), int(v[8:10]))
        if fmt == "DD-MMM-YYYY":
            day, mon, year = v.split("-")
            return date(int(year), _MONTHS[mon.lower()], int(day))
        if fmt == "YYYYMMDD":
            return date(int(v[:4]), int(v[4:6]), int(v[6:8]))
        if fmt in MONTH_FORMATS:
            parts = re.split(r"[/-]", v)
            year, month = (int(parts[0]), int(parts[1])) if fmt == "YYYY-MM" else (int(parts[1]), int(parts[0]))
            return date(year, month, 1)
        if fmt == "YYYY":
            return date(int(v), 1, 1)
        sep = next((c for c in "/.-" if c in fmt), "-")
        parts = [int(p) for p in v.split(sep)]
        order = [p for p in fmt.split(sep)]
        values = dict(zip(order, parts))
        return date(values["YYYY"], values["MM"], values["DD"])
    except (ValueError, KeyError, IndexError):
        return None


def format_date(day: date, fmt: str, end: bool = False) -> str:
    fmt = fmt.rstrip("?") or "YYYY-MM-DD"
    if fmt == "YYYY-MM-DDTHH:mm:ss":
        return day.isoformat() + ("T23:59:59" if end else "T00:00:00")
    if fmt == "DD-MMM-YYYY":
        return f"{day.day:02d}-{calendar.month_abbr[day.month]}-{day.year}"
    if fmt == "YYYYMMDD":
        return f"{day.year:04d}{day.month:02d}{day.day:02d}"
    if fmt == "YYYY-MM":
        return f"{day.year:04d}-{day.month:02d}"
    if fmt in ("MM/YYYY", "MM-YYYY"):
        return f"{day.month:02d}{fmt[2]}{day.year:04d}"
    if fmt == "YYYY":
        return str(day.year)
    return fmt.replace("YYYY", f"{day.year:04d}").replace("MM", f"{day.month:02d}").replace("DD", f"{day.day:02d}")


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def relative_rule(day: date, today: date) -> tuple[str, int]:
    """How a date the user chose relates to the day they chose it: "today", "start_of_month", "days:-30" ..."""
    offset = (day - today).days
    last_month_end = today.replace(day=1) - timedelta(days=1)
    rules = (("today", today), ("start_of_month", today.replace(day=1)), ("end_of_month", _month_end(today)),
             ("start_of_last_month", last_month_end.replace(day=1)), ("end_of_last_month", last_month_end),
             ("start_of_year", date(today.year, 1, 1)), ("end_of_year", date(today.year, 12, 31)))
    for name, value in rules:
        if day == value:
            return name, offset
    return f"days:{offset}", offset


def resolve_rule(rule: str, today: date) -> date | None:
    last_month_end = today.replace(day=1) - timedelta(days=1)
    fixed = {"today": today, "start_of_month": today.replace(day=1), "end_of_month": _month_end(today),
             "start_of_last_month": last_month_end.replace(day=1), "end_of_last_month": last_month_end,
             "start_of_year": date(today.year, 1, 1), "end_of_year": date(today.year, 12, 31)}
    if rule in fixed:
        return fixed[rule]
    match = re.fullmatch(r"days:(-?\d{1,5})", rule or "")
    return today + timedelta(days=int(match.group(1))) if match else None


# ---------- learning --------------------------------------------------------------------------------

def observe(db: Session, workspace_id: int, observation, roles: list[str], today: date | None = None):
    """Merge one observed report call into its ReportAction (created pending on first sight)."""
    today = today or date.today()
    template, path_values = route_template(observation.route)
    origin = observation.origin or ""
    signature = f"{observation.method} {origin}{template}"[:600]
    action = db.scalar(select(models.ReportAction).where(models.ReportAction.workspace_id == workspace_id,
                                                         models.ReportAction.signature == signature))
    if action is None:
        count = db.scalar(select(func.count()).select_from(models.ReportAction)
                          .where(models.ReportAction.workspace_id == workspace_id)) or 0
        if count >= MAX_ACTIONS:
            return None
        action = models.ReportAction(workspace_id=workspace_id, signature=signature, method=observation.method,
                                     route=template[:500], origin=origin, name="", learned={}, config={},
                                     status="pending", mode="browser", observations=0)
        db.add(action)
    learned = copy.deepcopy(action.learned or {})
    learned["observations"] = learned.get("observations", 0) + 1
    params = learned.setdefault("params", {})
    seen: set[str] = set()
    items = [(p.name, p.location, p.value, p.label, p.choices, p.control, p.json_type) for p in observation.params]
    items += [(name, "path", value, "", [], "", "") for name, value in path_values]
    for name, location, value, label, choices, control, json_type in items:
        if name == "_" or name in seen or (_SECRET.search(name) and not _PAGE_TOKEN.search(name)):
            continue  # "_" is jQuery's cache buster
        seen.add(name)
        if name not in params and len(params) >= 40:
            continue
        entry = params.setdefault(name, {"location": location, "count": 0, "empty": 0, "types": {}, "formats": {},
                                         "values": {}, "rules": {}, "offsets": [], "labels": {}, "controls": {},
                                         "choices": []})
        entry["count"] += 1
        if _PAGE_TOKEN.search(name):
            entry["page_token"] = True
            continue
        if json_type:
            _bump(entry.setdefault("json_types", {}), json_type, 4)
        if label:
            _bump(entry["labels"], label[:120], 5)
        if control:
            _bump(entry["controls"], control, 5)
        if choices:
            entry["choices"] = [[str(v)[:120], str(t)[:120]] for v, t in choices[:500]]
        value = (value or "").strip()
        if not value:
            entry["empty"] += 1
            continue
        kind, fmt = value_type(name, value)
        _bump(entry["types"], kind, 8)
        if fmt:
            _bump(entry["formats"], fmt, 8)
        _bump(entry["values"], value[:200], _MAX_VALUES)
        if kind in ("date", "month"):
            parsed = parse_value(value, fmt)
            if parsed:
                rule, offset = relative_rule(parsed, today)
                _bump(entry["rules"], rule, 12)
                entry["offsets"] = (entry["offsets"] + [offset])[-30:]
    fields = learned.setdefault("fields", {})
    for field in observation.fields:
        if field.key in fields or len(fields) < _MAX_KEYS:
            item = fields.setdefault(field.key, {"count": 0, "types": {}})
            item["count"] += 1
            _bump(item["types"], field.type, 5)
    learned["field_order"] = [f.key for f in observation.fields][:_MAX_KEYS]
    _bump(learned.setdefault("rows_path", {}), observation.rows_path, 5)
    learned["row_counts"] = (learned.get("row_counts", []) + [observation.row_count])[-20:]
    if observation.layout and any(observation.layout.keys):
        learned["layout"] = observation.layout.model_dump()
    for key, value in (("labels", observation.label), ("pages", observation.page), ("titles", observation.title)):
        if value and value.strip():
            _bump(learned.setdefault(key, {}), value.strip()[:200])
    for role in roles[:20]:
        _bump(learned.setdefault("roles", {}), str(role)[:80], 50)
    if observation.body_kind:
        learned["body_kind"] = observation.body_kind
    if observation.headers.get("X-Requested-With") == "XMLHttpRequest":
        learned["headers"] = {"X-Requested-With": "XMLHttpRequest"}
    action.learned = learned
    action.observations = learned["observations"]
    action.last_seen = _now()
    if action.status == "pending" and (action.config or {}).get("params") is None:  # not yet edited by an admin
        action.name = suggest_name(action.route, learned)
    return action


def suggest_name(route: str, learned: dict) -> str:
    layout_title = ((learned.get("layout") or {}).get("title") or "").strip()
    if layout_title:
        return layout_title[:160]
    labels = sorted((learned.get("labels") or {}).items(), key=lambda item: -item[1])
    for label, _ in labels:
        if label.strip().lower() not in _GENERIC_LABELS and 2 < len(label) <= 80:
            return label.strip()[:160]
    words = [w for w in re.split(r"[/_\-.]+|(?<=[a-z])(?=[A-Z])", route) if w and not w.startswith("{")]
    words = [w for w in words if w.lower() not in _ROUTE_NOISE and not re.fullmatch(r"v\d+", w.lower())]
    return humanize(" ".join(words[-3:]).lower())[:160] or route[:160]


def _field_type(item: dict) -> str:
    kind = _top(item.get("types")) or "text"
    return kind if kind in ("number", "date") else "text"


def suggest_config(action) -> dict:
    """How to call the report again, from what was learned: options (with labels, types, formats,
    defaults and choices), the columns to show with the host page's labels and groups, and the roles."""
    learned = action.learned or {}
    seen = max(1, learned.get("observations", 0))
    params = []
    for name, entry in (learned.get("params") or {}).items():
        values = entry.get("values") or {}
        present = entry.get("count", 0) - entry.get("empty", 0)
        control = _top(entry.get("controls")) or ""
        choices = entry.get("choices") or []
        kind = _top(entry.get("types")) or "text"
        common = _top(values) or ""
        share = (values.get(common, 0) / present) if present else 0
        habit = present >= 3 and share >= 0.6  # one use is not a habit: no default from it
        param = {"name": name, "location": entry.get("location", "query"),
                 "label": (_top(entry.get("labels")) or humanize(name.split(".")[-1]))[:120], "type": kind, "format": "",
                 "role": "", "required": present >= 0.9 * seen, "fixed": False, "from_page": False, "default": "",
                 "choices": [], "json_type": _top(entry.get("json_types")) or ""}
        if entry.get("page_token"):
            param.update(type="text", fixed=True, from_page=True, required=False)
        elif kind in ("date", "month", "year"):
            param["format"] = _resolve_format(entry.get("formats") or {})
            rules = entry.get("rules") or {}
            best = _top(rules)
            offsets = entry.get("offsets") or []
            if best and not best.startswith("days:") and rules[best] * 2 >= sum(rules.values()):
                param["default"] = best  # e.g. always the first of the month
            elif len(offsets) >= 3 and max(offsets) - min(offsets) <= 3:
                param["default"] = f"days:{int(median(offsets))}"  # always about N days back
            elif kind == "year" and common:
                param["default"] = common
        elif control == "select" or choices:
            param["type"] = "enum"
            param["choices"] = choices or [[v, v] for v in sorted(values)]
            param["default"] = common if habit else ""
        elif not control and len(values) <= 1:
            # set by the app's own code (page size, output format ...): always sent as it was
            param.update(fixed=True, default=common, type="text" if kind == "boolean" else kind)
        elif kind in ("text", "number") and 1 < len(values) <= 12 and seen >= 3 and len(values) < present:
            param.update(type="enum", choices=[[v, v] for v in sorted(values)], default=common if habit else "")
        else:
            param["default"] = common if habit else ""
        if re.search(r"start|from|begin|since|min", name, re.I) and param["type"] in ("date", "month"):
            param["role"] = "start"
        elif re.search(r"end|to$|^to|until|till|max", name, re.I) and param["type"] in ("date", "month"):
            param["role"] = "end"
        # Which branch, warehouse or customer: ask when the question does not say, unless people
        # nearly always choose the same one. Dates keep their learned habit ("this month so far").
        strong = present >= 3 and share >= 0.8
        param["ask"] = bool(param["required"] and not param["fixed"] and not param["from_page"]
                            and param["type"] in ("enum", "text", "number", "boolean") and not strong)
        params.append(param)
    dates = [p for p in params if p["type"] == "date" and not p["fixed"]]
    if len(dates) == 2 and not any(p["role"] for p in dates):
        def mean_offset(p):
            offsets = learned["params"][p["name"]].get("offsets") or [0]
            return sum(offsets) / len(offsets)
        first, second = sorted(dates, key=mean_offset)
        first["role"], second["role"] = "start", "end"
    for param in params:  # no habit learned yet: this month so far
        if param["type"] in ("date", "month") and not param["default"] and not param["fixed"]:
            param["default"] = "start_of_month" if param["role"] == "start" or param["type"] == "month" else "today"

    fields_learned = learned.get("fields") or {}
    order = [k for k in learned.get("field_order") or [] if k in fields_learned]
    order += [k for k in fields_learned if k not in order]
    layout = learned.get("layout") or {}
    keys, labels, groups = layout.get("keys") or [], layout.get("labels") or [], layout.get("groups") or []
    fields, placed = [], set()
    for i, key in enumerate(keys):
        if key and key in fields_learned and key not in placed:
            placed.add(key)
            label = (labels[i] if i < len(labels) else "") or humanize(key.split(".")[-1])
            fields.append({"key": key, "label": label[:120], "type": _field_type(fields_learned[key]),
                           "group": (groups[i] if i < len(groups) else "")[:120], "show": True})
    for key in order:
        if key not in placed:  # in the response but not on the host page's table: kept, hidden
            fields.append({"key": key, "label": humanize(key.split(".")[-1])[:120],
                           "type": _field_type(fields_learned[key]), "group": "", "show": not placed})
    return {"params": params, "fields": fields, "rows_path": _top(learned.get("rows_path")) or "",
            "roles": sorted(learned.get("roles") or {}), "keywords": [], "description": ""}


def effective_config(action) -> dict:
    config = action.config or {}
    return config if config.get("params") is not None else suggest_config(action)


# ---------- reading questions -----------------------------------------------------------------------

def _period_envelope(found: list[tuple[date, date]]) -> tuple[date, date] | None:
    if not found:
        return None
    return min(start for start, _ in found), max(end for _, end in found)


def find_period(text: str, today: date, month_first: bool = False) -> tuple[tuple[date, date] | None, list[tuple[int, int]]]:
    """The date range a question names, and the spans of text that named it.
    Handles 2025-11-05, 05/11/2025, 5 Nov 2025, Nov 5 2025, November 2025, 2025-11, Q3 2025, 2025,
    today, yesterday, this/last week|month|quarter|year, last 30 days, year to date, since ..."""
    lower = text.lower()
    taken: list[tuple[int, int]] = []
    found: list[tuple[date, date]] = []

    def free(start, end):
        return all(end <= a or start >= b for a, b in taken)

    def add(match, span_value):
        taken.append(match.span())
        found.append(span_value)

    def safe(builder):
        try:
            return builder()
        except (ValueError, KeyError):
            return None

    singles = []
    patterns = [
        (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: date(int(m[1]), int(m[2]), int(m[3]))),
        (r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b",
         lambda m: date(int(m[3]), int(m[1]), int(m[2])) if month_first or int(m[2]) > 12 else date(int(m[3]), int(m[2]), int(m[1]))),
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH_RE}\.?,?\s+(\d{{4}})\b", lambda m: date(int(m[3]), _MONTHS[m[2][:3]], int(m[1]))),
        (rf"\b{_MONTH_RE}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", lambda m: date(int(m[3]), _MONTHS[m[1][:3]], int(m[2]))),
    ]
    for pattern, build in patterns:
        for match in re.finditer(pattern, lower):
            if free(*match.span()):
                day = safe(lambda: build(match))
                if day:
                    taken.append(match.span())
                    singles.append((match.start(), day))
    if singles:
        singles.sort()
        days = [d for _, d in singles]
        if len(days) == 1:
            before = lower[:singles[0][0]]
            if re.search(r"(since|from|after)\s*$", before):
                found.append((days[0], today))
            elif re.search(r"(until|till|before|up to)\s*$", before):
                found.append((date(days[0].year, 1, 1), days[0]))
            else:
                found.append((days[0], days[0]))
        else:
            found.append((min(days), max(days)))

    for match in re.finditer(rf"\b{_MONTH_RE}\.?,?\s+(\d{{4}})\b|\b(\d{{4}})-(\d{{2}})\b(?!-)", lower):
        if not free(*match.span()):
            continue
        year, month = (int(match[2]), _MONTHS[match[1][:3]]) if match[1] else (int(match[3]), int(match[4]))
        if 1 <= month <= 12:
            start = date(year, month, 1)
            add(match, (start, _month_end(start)))

    for match in re.finditer(r"\bq([1-4])\s*,?\s*((?:19|20)\d{2})?\b|\b(first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter(?:\s+of)?\s*((?:19|20)\d{2})?",
                             lower):
        if not free(*match.span()):
            continue
        quarter = int(match[1]) if match[1] else {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
                                                   "fourth": 4, "4th": 4}[match[3]]
        year = int(match[2] or match[4] or today.year)
        start = date(year, 3 * quarter - 2, 1)
        add(match, (start, _month_end(date(year, 3 * quarter, 1))))

    week_start = today - timedelta(days=today.weekday())
    quarter_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    last_quarter_end = quarter_start - timedelta(days=1)
    last_month_end = today.replace(day=1) - timedelta(days=1)
    relative = [
        (r"\btoday\b", (today, today)),
        (r"\byesterday\b", (today - timedelta(days=1), today - timedelta(days=1))),
        (r"\bthis week\b", (week_start, today)),
        (r"\blast week\b|\bprevious week\b", (week_start - timedelta(days=7), week_start - timedelta(days=1))),
        (r"\bthis month\b|\bmonth to date\b|\bmtd\b|\bcurrent month\b", (today.replace(day=1), today)),
        (r"\blast month\b|\bprevious month\b", (last_month_end.replace(day=1), last_month_end)),
        (r"\bthis quarter\b|\bcurrent quarter\b", (quarter_start, today)),
        (r"\blast quarter\b|\bprevious quarter\b",
         (date(last_quarter_end.year, 3 * ((last_quarter_end.month - 1) // 3) + 1, 1), last_quarter_end)),
        (r"\bthis year\b|\byear to date\b|\bytd\b|\bcurrent year\b", (date(today.year, 1, 1), today)),
        (r"\blast year\b|\bprevious year\b", (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))),
    ]
    for pattern, value in relative:
        for match in re.finditer(pattern, lower):
            if free(*match.span()):
                add(match, value)
    for match in re.finditer(r"\b(?:last|past|previous)\s+(\d{1,3})\s+(day|week|month|year)s?\b", lower):
        if free(*match.span()):
            n, unit = int(match[1]), match[2]
            days = {"day": 1, "week": 7}.get(unit)
            if days:
                start = today - timedelta(days=n * days - 1)
            else:
                months = n * (12 if unit == "year" else 1)
                y, m = divmod(today.year * 12 + today.month - 1 - months, 12)
                start = date(y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1])) + timedelta(days=1)
            add(match, (start, today))
    for match in re.finditer(rf"\b(?:in|for|during|of)\s+{_MONTH_RE}\b(?!\s*\d)", lower):
        if free(*match.span()):
            month = _MONTHS[match[1][:3]]
            year = today.year if month <= today.month else today.year - 1
            start = date(year, month, 1)
            add(match, (start, _month_end(start)))
    for match in re.finditer(r"(?<![\d/.-])\b((?:19|20)\d{2})\b(?![\d/.-])", lower):
        if free(*match.span()):
            year = int(match[1])
            add(match, (date(year, 1, 1), date(year, 12, 31)))
    if found and re.search(r"\bsince\b", lower) and len(found) == 1:
        found = [(found[0][0], today)]
    return _period_envelope(found), taken


def _words_with_spans(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", text)]


def _find_phrase(text: str, phrase: str) -> tuple[int, int] | None:
    words = re.findall(r"[^\W_]+", phrase.lower())
    if not words:
        return None
    match = re.search(r"(?<![^\W_])" + r"[\W_]+".join(re.escape(w) for w in words) + r"(?![^\W_])", text.lower())
    return match.span() if match else None


def _strip(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for i in range(start, min(end, len(chars))):
            chars[i] = " "
    return "".join(chars)


def _vocabulary(action, config: dict) -> dict[str, float]:
    learned = action.learned or {}
    words: dict[str, float] = {}

    def add(text, weight):
        for word in tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(text or ""))):
            if word not in _GENERIC and word not in _ROUTE_NOISE and not word.isdigit():
                words[word] = max(words.get(word, 0.0), weight)

    add(action.name, 3)
    for keyword in config.get("keywords") or []:
        add(keyword, 3)
    add((learned.get("layout") or {}).get("title"), 3)
    for counter, weight in (("labels", 2), ("titles", 1.5), ("pages", 1.5)):
        for text, _ in sorted((learned.get(counter) or {}).items(), key=lambda item: -item[1])[:3]:
            add(text if counter != "labels" or text.lower() not in _GENERIC_LABELS else "", weight)
    add(" ".join(re.split(r"[/_\-.{}]+", action.route)), 2)
    add(config.get("description"), 1)
    for field in config.get("fields") or []:
        if field.get("show", True):
            add(field.get("label"), 1)
    for param in config.get("params") or []:
        if not param.get("fixed"):
            add(param.get("label"), 0.5)
    # Words of questions this report answered well (or that people picked it for) count too.
    for word, score in (learned.get("phrases") or {}).items():
        if score > 0 and word not in _GENERIC:
            words[word] = max(words.get(word, 0.0), min(2.5, 1.0 + 0.5 * score))
    return words


def _enum_matches(question: str, config: dict) -> tuple[dict[str, str], list[tuple[int, int]]]:
    """Choices of enum options written in the question ("Dhaka" -> branch=3), longest label first."""
    values, spans = {}, []
    for param in config.get("params") or []:
        if param.get("type") != "enum" or param.get("fixed"):
            continue
        best = None
        for value, label in param.get("choices") or []:
            for phrase in {label, value} if not str(value).isdigit() else {label}:
                if len(str(phrase).strip()) < 2:
                    continue
                span = _find_phrase(question, str(phrase))
                if span and (best is None or span[1] - span[0] > best[1][1] - best[1][0]):
                    best = (value, span)
        if best:
            values[param["name"]] = best[0]
            spans.append(best[1])
    return values, spans


def _topic_units(question: str, spans: list[tuple[int, int]], terms: list[dict] | None) -> list[set[str]]:
    """The question's topic words, each with its singular form, once dates and option values are set
    aside. A glossary term the question uses ("debtors" for Accounts receivable) is one unit made of the
    term's own words, so a synonym never counts against a report named with the term."""
    text = _strip(question, spans)
    units = []
    for term in terms or []:
        span = _find_phrase(text, term.get("matched") or term.get("term", ""))
        if span:
            text = _strip(text, [span])
            words = set()
            for phrase in [term.get("term", ""), *term.get("synonyms", [])]:
                words |= tokens(phrase)
            if words - _GENERIC:
                units.append(words - _GENERIC)
    for word in re.findall(r"[^\W_]+", text.lower()):
        forms = tokens(word) - _GENERIC
        if forms and not word.isdigit():
            units.append(forms)
    return units


def _key(units: list[set[str]]) -> str:
    """A question's topic, order and plural forms aside: "sales summary for Dhaka" -> "sale summary"."""
    return " ".join(sorted({min(sorted(unit), key=len) for unit in units}))[:200]


def rank(question: str, actions: list, terms: list[dict] | None = None, today: date | None = None) -> list[tuple]:
    """Reports that fit the question, best first: [(action, score, sure)]. A report fits when the
    question's topic words (dates and option values set aside) are mostly its words. "sure" means the
    question names the report or is one it answered before; a question people marked as not helpful
    for a report never picks that report again."""
    today = today or date.today()
    period_spans = find_period(question, today)[1]
    ranked = []
    for action in actions:
        config = effective_config(action)
        _, enum_spans = _enum_matches(question, config)
        units = _topic_units(question, period_spans + enum_spans, terms)
        if not units:
            continue
        remembered = ((action.learned or {}).get("questions") or {}).get(_key(units), 0)
        if remembered < 0:
            continue
        vocabulary = _vocabulary(action, config)
        matched = [max(vocabulary.get(w, 0.0) for w in unit) for unit in units]
        score = sum(matched) / (3 * len(units)) + (0.1 if enum_spans else 0.0)
        named = len((action.name or "").strip()) > 2 and _find_phrase(_strip(question, period_spans), action.name) is not None
        if named:
            score += 0.3
        if remembered > 0:
            score = max(score, 1.2) + min(remembered, 20) * 0.01
        elif max(matched) < 2 or score < 0.45:
            continue
        ranked.append((action, round(score, 3), named or remembered > 0))
    ranked.sort(key=lambda item: (-item[1], -(item[0].observations or 0)))
    return ranked


def match(question: str, actions: list, terms: list[dict] | None = None, today: date | None = None):
    """The best-fitting report and its score, or (None, 0)."""
    ranked = rank(question, actions, terms, today)
    return (ranked[0][0], ranked[0][1]) if ranked else (None, 0.0)


# ---------- learning from questions -----------------------------------------------------------------

_MAX_PHRASES = 80
_MAX_QUESTIONS = 60
# (word weight, question weight). A question marked not helpful is never answered with the report again.
SIGNALS = {"ran": (1.0, 1), "picked": (2.0, 2), "helpful": (2.0, 1), "not_helpful": (-3.0, None)}


def topic_key(question: str, action, terms: list[dict] | None = None, today: date | None = None) -> tuple[str, list[str]]:
    today = today or date.today()
    config = effective_config(action)
    spans = find_period(question, today)[1] + _enum_matches(question, config)[1]
    units = _topic_units(question, spans, terms)
    return _key(units), sorted({min(sorted(unit), key=len) for unit in units})


def reinforce(action, question: str, signal: str, terms: list[dict] | None = None, today: date | None = None) -> bool:
    """Learn from how a question this report answered went: it ran, the user picked it from the
    choices, or marked it helpful / not helpful. Only topic words are kept (no option values or dates)."""
    word_weight, question_weight = SIGNALS[signal]
    key, words = topic_key(question, action, terms, today)
    if not words:
        return False
    learned = copy.deepcopy(action.learned or {})
    phrases = learned.setdefault("phrases", {})
    for word in words[:12]:
        if word in phrases or len(phrases) < _MAX_PHRASES:
            phrases[word] = max(-6.0, min(20.0, round(phrases.get(word, 0.0) + word_weight, 2)))
    learned["phrases"] = {w: s for w, s in phrases.items() if s != 0}
    questions = learned.setdefault("questions", {})
    if key in questions or len(questions) < _MAX_QUESTIONS:
        questions[key] = -1 if question_weight is None else max(questions.get(key, 0), 0) + question_weight
    if signal == "ran":
        learned["runs"] = learned.get("runs", 0) + 1
    action.learned = learned
    return True


def forget_questions(action) -> None:
    learned = copy.deepcopy(action.learned or {})
    for key in ("phrases", "questions", "runs"):
        learned.pop(key, None)
    action.learned = learned


# ---------- filling options and building the call ---------------------------------------------------

class OptionError(ValueError):
    pass


def _canonical(param: dict, raw: str, today: date):
    """A value typed in the options bar (ISO dates, YYYY-MM months) checked against the option's type."""
    raw = str(raw).strip()
    kind = param.get("type")
    label = param.get("label") or param["name"]
    if raw == "":
        return None
    if kind == "date":
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            parsed = parse_value(raw, param.get("format") or "")
            if parsed:
                return parsed
            raise OptionError(f"{label}: enter a date.")
    if kind == "month":
        match = re.fullmatch(r"(\d{4})-(\d{2})", raw) or re.fullmatch(r"(\d{4})-(\d{2})-\d{2}", raw)
        if not match or not 1 <= int(match[2]) <= 12:
            raise OptionError(f"{label}: enter a month.")
        return date(int(match[1]), int(match[2]), 1)
    if kind == "year":
        if not re.fullmatch(r"(19|20)\d{2}", raw):
            raise OptionError(f"{label}: enter a year.")
        return date(int(raw), 1, 1)
    if kind == "number":
        if not re.fullmatch(r"-?\d+(\.\d+)?", raw):
            raise OptionError(f"{label}: enter a number.")
        return raw
    if kind == "boolean":
        if raw.lower() not in ("true", "false"):
            raise OptionError(f"{label}: choose yes or no.")
        return raw.lower()
    if kind == "enum":
        allowed = {str(v) for v, _ in param.get("choices") or []}
        if allowed and raw not in allowed:
            raise OptionError(f"{label}: choose one of the listed values.")
        return raw
    if len(raw) > 200 or re.search(r"[\x00-\x1f]", raw):
        raise OptionError(f"{label}: the value is too long or has control characters.")
    return raw


def _text_value(question: str, param: dict) -> str | None:
    for phrase in {param.get("label") or "", param["name"]}:
        words = re.findall(r"[^\W_]+", phrase.lower())
        if not words:
            continue
        pattern = r"(?<![^\W_])" + r"[\W_]+".join(map(re.escape, words)) + \
                  r"\s*(?:is|=|:|named|called|like|no\.?|number|#)?\s*[\"“']?([^\s\"”',;]+(?:\s[^\s\"”',;]+)?)"
        found = re.search(pattern, question, re.I)
        if found:
            value = found.group(1).strip()
            value = re.split(r"\s+(?:in|for|from|between|and|on|at|by|this|last|since)\b", value, maxsplit=1)[0]
            if value and value.lower() not in _GENERIC:
                return value
    return None


def fill(config: dict, question: str, overrides: dict | None = None, today: date | None = None) -> dict:
    """Option values for one run of the report. Returns {"values": canonical values by option name,
    "used": [{name, label, value, from}], "missing": labels of options the user must still choose,
    "needed": their names, "prefill": usual values to show for them}. An option marked "ask" that the
    question does not set is left to the user rather than filled with its default.
    Values come from, in order: what the user typed in the options bar, the question, the default
    (the learned habit, e.g. "first day of this month"), or the fixed value the app always sends."""
    today = today or date.today()
    params = config.get("params") or []
    month_first = any((p.get("format") or "").startswith("MM") for p in params if p.get("type") == "date")
    period, _ = find_period(question, today, month_first)
    enums, _ = _enum_matches(question, config)
    top = re.search(r"\btop\s+(\d{1,4})\b", question, re.I)
    quoted = re.findall(r"[\"“]([^\"”]{1,120})[\"”]", question)
    values, used, missing, needed, prefill = {}, [], [], [], {}
    overrides = overrides or {}
    for param in params:
        name, kind = param["name"], param.get("type")
        value, origin = None, ""
        if param.get("from_page"):
            continue
        if name in overrides and not param.get("fixed"):
            value, origin = _canonical(param, overrides[name], today), "you"
            if value is None and not param.get("required"):
                values[name] = None
                continue
        elif param.get("fixed"):
            value, origin = param.get("default") or None, "fixed"
        else:
            if kind in ("date", "month", "year") and period:
                start, end = period
                role = param.get("role")
                value = end if role == "end" else start if role == "start" or start == end or kind != "date" else (
                    start if re.search(r"month|period|from|start", name, re.I) else end)
                if kind == "month" and role == "end":
                    value = end.replace(day=1)
                origin = "question"
            elif kind == "enum" and name in enums:
                value, origin = enums[name], "question"
            elif kind == "number" and top and re.search(r"top|limit|size|count|rows|max|take", name, re.I):
                value, origin = top.group(1), "question"
            elif kind == "text":
                text = quoted.pop(0) if quoted else _text_value(question, param)
                if text:
                    value, origin = text[:200], "question"
            if value is None and param.get("ask"):
                # The question did not say: show the option (with its usual value) and wait for the user.
                default = _default_value(param, today)
                if default is not None:
                    prefill[name] = display(param, default)
                missing.append(param.get("label") or name)
                needed.append(name)
                continue
            if value is None and param.get("default"):
                value = _default_value(param, today)
                origin = "default" if value is not None else ""
        if value is None:
            if param.get("required"):
                missing.append(param.get("label") or name)
                needed.append(name)
            continue
        values[name] = value
        if not param.get("fixed"):
            shown = display(param, value)
            used.append({"name": name, "label": param.get("label") or name, "value": shown, "from": origin,
                         "text": choice_label(param, shown) if kind == "enum" else shown})
    return {"values": values, "used": used, "missing": missing, "needed": needed, "prefill": prefill}


def _default_value(param: dict, today: date):
    default, kind = param.get("default") or "", param.get("type")
    if not default:
        return None
    if kind in ("date", "month"):
        value = resolve_rule(default, today) or parse_value(default, param.get("format") or "")
        return value.replace(day=1) if kind == "month" and value else value
    if kind == "year":
        return date(int(default), 1, 1) if re.fullmatch(r"(19|20)\d{2}", default) else None
    return default


def display(param: dict, value) -> str:
    """The options-bar form of a value: ISO date, YYYY-MM month, the year, or the raw value."""
    kind = param.get("type")
    if isinstance(value, date):
        return value.isoformat() if kind == "date" else f"{value.year:04d}-{value.month:02d}" if kind == "month" else str(value.year)
    return str(value)


def choice_label(param: dict, value: str) -> str:
    return next((label for v, label in param.get("choices") or [] if str(v) == str(value)), str(value))


def _wire(param: dict, value) -> str:
    """The value as the host API expects it, in the learned format."""
    if isinstance(value, date):
        kind = param.get("type")
        fmt = param.get("format") or ("YYYY-MM" if kind == "month" else "YYYY" if kind == "year" else "YYYY-MM-DD")
        return format_date(value, fmt, end=param.get("role") == "end")
    return str(value)


def _typed(param: dict, wire: str):
    """A JSON body value in the type the app sent it as (3, true), not as text ("3", "true")."""
    json_type = param.get("json_type")
    if json_type == "number" and re.fullmatch(r"-?\d+", wire):
        return int(wire)
    if json_type == "number" and re.fullmatch(r"-?\d+\.\d+", wire):
        return float(wire)
    if json_type == "boolean" and wire.lower() in ("true", "false"):
        return wire.lower() == "true"
    return wire


def _nest(flat: dict[str, str]) -> dict:
    """{"filter.branch": "3"} -> {"filter": {"branch": "3"}} for JSON bodies."""
    result: dict = {}
    for key, value in flat.items():
        node = result
        parts = key.split(".")
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = node[part] = {}
            node = child
        node[parts[-1]] = value
    return result


def build_call(action, config: dict, values: dict) -> dict:
    """The request the host app made, with this run's option values in their learned places and formats."""
    learned = action.learned or {}
    path = action.route
    query, body, from_page = {}, {}, []
    for param in config.get("params") or []:
        name = param["name"]
        if param.get("from_page"):
            from_page.append({"name": name, "location": param.get("location", "body")})
            continue
        if name not in values or values[name] is None:
            if param.get("location") == "path":
                raise OptionError(f"{param.get('label') or name} is needed to run this report.")
            continue
        wire = _wire(param, values[name])
        location = param.get("location", "query")
        if location == "path":
            if not re.fullmatch(r"[A-Za-z0-9_.~-]{1,120}", wire):
                raise OptionError(f"{param.get('label') or name}: that value cannot be used in the address.")
            path = path.replace("{" + name + "}", quote(wire, safe=""))
        elif location == "body":
            body[name] = _typed(param, wire) if (learned.get("body_kind") or "json") == "json" else wire
        else:
            query[name] = wire
    if re.search(r"\{[^}]*\}", path):
        raise OptionError("This report's address needs a value the assistant does not have.")
    body_kind = learned.get("body_kind") or ("json" if action.method == "POST" else "")
    hidden = [f["key"] for f in config.get("fields") or [] if not f.get("show", True)]
    return {"method": action.method, "origin": action.origin or "", "path": path, "query": query,
            "body": (_nest(body) if body_kind == "json" else body) if action.method == "POST" else None,
            "body_kind": body_kind if action.method == "POST" else "", "from_page": from_page,
            "headers": learned.get("headers") or {}, "rows_path": config.get("rows_path") or "", "hidden": hidden}


def options_form(config: dict, values: dict) -> list[dict]:
    """The report's options as the widget's options bar shows them, filled with this run's values."""
    form = []
    for param in config.get("params") or []:
        if param.get("fixed") or param.get("from_page"):
            continue
        value = values.get(param["name"])
        form.append({"name": param["name"], "label": param.get("label") or param["name"], "type": param.get("type", "text"),
                     "value": display(param, value) if value is not None else "", "required": bool(param.get("required")),
                     "choices": (param.get("choices") or [])[:500] if param.get("type") == "enum" else []})
    return form


def describe(name: str, config: dict, used: list[dict]) -> str:
    """"Sales summary: Branch Dhaka, From 2025-11-01, To 2025-11-30"."""
    by_name = {p["name"]: p for p in config.get("params") or []}
    parts = []
    for item in used[:6]:
        param = by_name.get(item["name"], {})
        value = choice_label(param, item["value"]) if param.get("type") == "enum" else item["value"]
        parts.append(f"{item['label']} {value}")
    return f"{name}: {', '.join(parts)}." if parts else f"{name}."


# ---------- responses (server mode) -----------------------------------------------------------------

def rows_at(payload, rows_path: str) -> list:
    """The rows of a report response: the array at rows_path ("data.items"), or the first array found."""
    node = payload
    for part in [p for p in (rows_path or "").split(".") if p]:
        node = node.get(part) if isinstance(node, dict) else None
    if isinstance(node, list):
        return [flatten(row) for row in node[:1000]]
    if isinstance(payload, dict):
        for key in ("data", "items", "results", "rows", "records", "value"):
            if isinstance(payload.get(key), list):
                return [flatten(row) for row in payload[key][:1000]]
    return [flatten(payload)] if isinstance(payload, dict) else []


_MS_DATE = re.compile(r"^/Date\((-?\d+)([+-]\d{4})?\)/$")


def _plain(value):
    """Legacy ASP.NET dates ("/Date(1700000000000)/") become ISO timestamps; other values are kept."""
    if isinstance(value, str):
        found = _MS_DATE.match(value)
        if found:
            moment = datetime.fromtimestamp(int(found.group(1)) / 1000, timezone.utc)
            return moment.strftime("%Y-%m-%d") if moment.time() == datetime.min.time() else moment.strftime("%Y-%m-%dT%H:%M:%S")
    return value


def flatten(row) -> dict:
    """One level of nesting becomes dotted keys ({"customer": {"name": "A"}} -> {"customer.name": "A"});
    a row sent as an array (DataTables' legacy format) gets the keys "0", "1", ..."""
    if isinstance(row, list):
        return {str(i): _plain(value) if not isinstance(value, (dict, list)) else str(value)[:200]
                for i, value in enumerate(row[:80])}
    if not isinstance(row, dict):
        return {"value": row}
    flat = {}
    for key, value in row.items():
        if isinstance(value, dict):
            for inner, item in value.items():
                flat[f"{key}.{inner}"] = _plain(item) if not isinstance(item, (dict, list)) else str(item)[:200]
        else:
            flat[key] = _plain(value) if not isinstance(value, list) else ", ".join(map(str, value[:20]))
    return flat


def summary(action) -> dict:
    """What an admin reviews: the learned options with example values, the columns and the page table."""
    learned = action.learned or {}
    params = []
    for name, entry in (learned.get("params") or {}).items():
        examples = [v for v, _ in sorted((entry.get("values") or {}).items(), key=lambda item: -item[1])[:5]]
        params.append({"name": name, "location": entry.get("location"), "seen": entry.get("count", 0),
                       "examples": [] if entry.get("page_token") else examples,
                       "kind": _top(entry.get("types")) or ("page token" if entry.get("page_token") else "empty"),
                       "control": _top(entry.get("controls")) or ""})
    layout = learned.get("layout") or {}
    return {"params": params, "fields": list((learned.get("fields") or {}).keys()),
            "layout": {"title": layout.get("title", ""), "headers": layout.get("headers", [])},
            "pages": [p for p, _ in sorted((learned.get("pages") or {}).items(), key=lambda item: -item[1])[:3]],
            "roles": sorted(learned.get("roles") or {}),
            "row_counts": learned.get("row_counts", [])[-5:],
            "phrases": [w for w, s in sorted((learned.get("phrases") or {}).items(), key=lambda item: -item[1]) if s > 0][:15],
            "questions": sum(1 for n in (learned.get("questions") or {}).values() if n > 0),
            "rejected": sum(1 for n in (learned.get("questions") or {}).values() if n < 0),
            "runs": learned.get("runs", 0)}
