"""Validation rules an admin imposes on the assistant, checked on every search.

Before planning: blocked words and a minimum question length. While planning: hidden columns are
removed from the schema the model sees, so they can be neither shown nor filtered on. After planning:
row scopes (rows limited to the user's own branch, region, ...) are added to the SQL as bound
parameters, required conditions are checked, and the completeness check reports any value written in
the question that the plan does not use. After the query: hidden columns are dropped again (API
sources) and the row limit is applied. Value checks and the export switch are passed to the widget.
"""
import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models
from .schemas import WorkspaceRulesBody

REPORT_VIEWS = ("table", "summary", "grouped", "pivot", "chart")
# Policies saved before report formats could be chosen all stored this fixed list: treat it as "all".
_LEGACY_REPORTS = {"table", "summary", "chart"}


def load(db: Session, workspace_id: int) -> dict:
    """The workspace's rules with defaults filled in."""
    row = db.scalar(select(models.WorkspaceRules).where(models.WorkspaceRules.workspace_id == workspace_id))
    try:
        return WorkspaceRulesBody(**(row.rules if row and isinstance(row.rules, dict) else {})).model_dump()
    except ValueError:  # stored by an older version with a field that no longer validates
        return WorkspaceRulesBody().model_dump()


def save(db: Session, workspace_id: int, body: WorkspaceRulesBody) -> dict:
    row = db.scalar(select(models.WorkspaceRules).where(models.WorkspaceRules.workspace_id == workspace_id))
    if not row:
        row = models.WorkspaceRules(workspace_id=workspace_id)
        db.add(row)
    row.rules = body.model_dump()
    db.commit()
    return row.rules


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def blocked_term(question: str, rules: dict) -> str | None:
    """The first blocked word or phrase the question contains (whole words, any case)."""
    padded = " " + " ".join(_words(question)) + " "
    for term in rules.get("blocked_terms") or []:
        phrase = " ".join(_words(term))
        if phrase and f" {phrase} " in padded:
            return term
    return None


def too_short(question: str, rules: dict) -> bool:
    return len(_words(question)) < int(rules.get("min_question_words") or 1)


def _hidden(rules: dict) -> tuple[set[str], set[tuple[str, str]]]:
    anywhere, per_table = set(), set()
    for item in rules.get("hidden_columns") or []:
        table, _, column = item.lower().rpartition(".")
        if table:
            per_table.add((table, column))
        else:
            anywhere.add(column)
    return anywhere, per_table


def is_hidden(table: str | None, column: str, rules: dict) -> bool:
    anywhere, per_table = _hidden(rules)
    return column.lower() in anywhere or (str(table or "").lower(), column.lower()) in per_table


def hide_columns(metadata: list[dict], rules: dict) -> list[dict]:
    """A copy of the planner metadata without hidden columns (tables left with no columns are dropped)."""
    if not rules.get("hidden_columns"):
        return metadata
    result = []
    for source in metadata:
        if "tables" not in source:
            result.append(source)
            continue
        tables = []
        for table in source["tables"]:
            columns = [c for c in table.get("columns", [])
                       if not (isinstance(c, dict) and is_hidden(table.get("name"), str(c.get("name", "")), rules))]
            if columns:
                tables.append({**table, "columns": columns})
        result.append({**source, "tables": tables})
    return result


def strip_hidden(rows: list, table: str | None, rules: dict) -> list:
    if not rules.get("hidden_columns"):
        return rows
    return [{k: v for k, v in row.items() if not is_hidden(table, str(k), rules)} if isinstance(row, dict) else row
            for row in rows]


def scopes_for(table: str, roles: list[str], attributes: dict, rules: dict) -> list[tuple[str, object]]:
    """(column, value) pairs every query on `table` must match for this user.
    Raises PermissionError when a scope applies but the user's token lacks the attribute."""
    scopes = []
    for scope in rules.get("row_scopes") or []:
        if scope["table"].lower() != str(table).lower() or set(scope.get("exempt_roles") or []) & set(roles):
            continue
        value = attributes.get(scope["attribute"])
        if value is None or value == "" or isinstance(value, (dict, list)):
            raise PermissionError(f"Your account has no '{scope['attribute']}' attribute, which is required "
                                  f"to search {table}. Ask your administrator.")
        scopes.append((scope["column"], value))
    return scopes


def missing_required(table: str, applied: list[dict], rules: dict) -> str | None:
    """The message for the first required condition the plan does not apply, else None."""
    used = {str(f.get("column", "")).lower() for f in applied}
    for rule in rules.get("required_filters") or []:
        if rule["table"].lower() == str(table).lower() and rule["column"].lower() not in used:
            return rule.get("message") or (f"Please add a condition on {rule['column'].replace('_', ' ')} when asking "
                                           f"about {table.replace('_', ' ')}, for example a year or a name.")
    return None


def unapplied(recognized: list[str], applied: list[dict]) -> list[str]:
    """Values written in the question that no applied filter uses."""
    used = {str(f.get("value", "")).strip().lower() for f in applied}
    return [value for value in recognized if value.strip().lower() not in used]


def allowed_views(policies: list) -> list[str]:
    """Union of the report formats the user's policies allow; all of them when none are set."""
    granted = set()
    for policy in policies:
        reports = {str(r).lower() for r in policy.allowed_reports or []}
        granted |= set(REPORT_VIEWS) if not reports or reports == _LEGACY_REPORTS else reports
    views = [v for v in REPORT_VIEWS if v in granted] if policies else list(REPORT_VIEWS)
    return views or ["table"]
