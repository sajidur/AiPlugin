"""Learning from past searches.

An exact repeat of a question that worked reuses its plan without calling the model (seconds instead
of a minute on CPU). Similar questions that worked are shown to the model as examples, and their tables
are always offered. A thumbs-down removes that question/plan pair from both.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from . import models
from .ai import normalize_plan, tokens
from .config import settings

_MAX_CANDIDATES = 400
_MIN_SIMILARITY = 0.34
_MAX_EXAMPLES = 2


# Questions that point at the current page ("show pending ones here") mean different things on
# different pages, so their remembered answers are kept per page.
_DEICTIC = re.compile(r"\b(this|these|here|current|ones|page)\b")


def question_key(question: str, page_path: str | None = None) -> str:
    key = " ".join(re.findall(r"[a-z0-9]+", question.lower()))
    if page_path and _DEICTIC.search(key):
        key += " @" + page_path.split("?")[0].lower()
    return key[:500]


def _plan_id(plan: dict) -> str:
    return json.dumps(normalize_plan(plan), sort_keys=True, default=str)


def recall(db: Session, workspace_id: int, question: str, source_ids: set[int],
           page_path: str | None = None) -> tuple[dict | None, list[dict]]:
    """Return (a plan to reuse for this exact question, worked examples for similar questions)."""
    if not settings.search_learning_enabled or not source_ids:
        return None, []
    rows = db.scalars(select(models.SearchLog).where(
        models.SearchLog.workspace_id == workspace_id,
        models.SearchLog.status == "ok",
        models.SearchLog.source_id.in_(source_ids),
    ).order_by(models.SearchLog.id.desc()).limit(_MAX_CANDIDATES)).all()
    rows = [row for row in rows if isinstance(row.plan, dict) and row.plan.get("table")]
    rejected = {(row.question_key, _plan_id(row.plan)) for row in rows if row.feedback == -1}
    key, words = question_key(question, page_path), tokens(question)
    reuse, scored, seen = None, [], set()
    for row in rows:  # newest first
        plan_id = _plan_id(row.plan)
        if row.feedback == -1 or (row.question_key, plan_id) in rejected:
            continue
        if row.question_key == key:
            reuse = reuse or row.plan
            continue
        other = tokens(row.question)
        if not words or not other or plan_id in seen:
            continue
        score = len(words & other) / len(words | other) + (0.2 if row.feedback == 1 else 0.0)
        if score >= _MIN_SIMILARITY:
            seen.add(plan_id)
            scored.append((score, row.id, {"question": row.question, "plan": normalize_plan(row.plan)}))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    return reuse, [item[2] for item in scored[:_MAX_EXAMPLES]]


def record(db: Session, workspace_id: int, actor_id: str, question: str, *, source_id: int | None,
           plan: dict | None, sql: str | None, status: str, error: str | None, row_count: int | None,
           duration_ms: int, planner: str, page_path: str | None = None) -> int | None:
    """Store one search outcome and prune entries past the retention window. Returns the search id."""
    if not settings.search_learning_enabled:
        return None
    entry = models.SearchLog(workspace_id=workspace_id, actor_id=actor_id[:160], question=question,
                             question_key=question_key(question, page_path), source_id=source_id,
                             plan=(normalize_plan(plan) if plan.get("table") or "action_id" not in plan else plan) if plan else None, sql_text=sql, status=status,
                             error=(error or "")[:500] or None, row_count=row_count,
                             duration_ms=max(0, duration_ms), planner=planner)
    db.add(entry)
    if settings.search_log_retention_days > 0:
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=settings.search_log_retention_days)
        db.execute(delete(models.SearchLog).where(models.SearchLog.workspace_id == workspace_id,
                                                  models.SearchLog.created_at < cutoff))
    db.commit()
    return entry.id
