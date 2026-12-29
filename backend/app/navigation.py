"""In-app navigation: learn the host app's pages from its menus and open them on request.

The widget sends the menu links visible on the current page with each question. Links are stored with
the roles of the user who saw them, and a user is only offered pages that someone with one of their
roles had in their menu (admins can also add pages for everyone). Matching is deterministic word
overlap, so "open loan request page" is answered instantly without a model call.
"""
import re
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models
from .ai import tokens

# "go to X", "navigate to X", "take me to X" always mean navigation. "open X" may also be a data
# question ("open purchase orders" = orders with status open), so it only navigates on a clear match.
_EXPLICIT_VERBS = re.compile(r"^(?:go\s*to|navigate(?:\s+to)?|take\s+me\s+to|bring\s+me\s+to|visit|jump\s+to|switch\s+to)\s+(.+)$")
_OPEN_VERB = re.compile(r"^(?:open(?:\s+up)?|launch|load)\s+(.+)$")
_POLITE = re.compile(r"^(?:please|pls|kindly|can\s+you|could\s+you|would\s+you|i\s+want\s+to|i\s+need\s+to)\s+")
_PAGE_WORD = re.compile(r"\b(?:page|screen|menu|form|module|window|tab|section|view)s?\b")
_SHOW_PREFIX = re.compile(r"^(?:show\s+me|show|display|where\s+is|find)\s+(?:the\s+)?")
_FILLER = re.compile(r"\b(?:the|a|an|my|our|page|pages|screen|screens|menu|form|module|window|tab|section|view|please)\b")
# Never learn or offer links that change state when opened.
_UNSAFE = re.compile(r"log\s*-?\s*out|sign\s*-?\s*out|log\s*off|delete|remove|destroy", re.I)
# Record-specific paths (/loans/123, /orders/5f2b...) are not menu pages.
_ID_SEGMENT = re.compile(r"/(?:\d+|[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{24,})(?=/|$|\?|#)", re.I)
_TITLE_SPLIT = re.compile(r"\s+[|\-–—:]\s+")
_MAX_PAGES = 2000
_NO_ROLE = "*no-role*"


def navigation_target(question: str) -> tuple[str, bool] | None:
    """Return (page words, explicit) when the question asks to open a page, else None."""
    text = " ".join(question.lower().strip().rstrip(".!?").split())
    text = _POLITE.sub("", text)
    explicit = False
    match = _EXPLICIT_VERBS.match(text)
    if match:
        target, explicit = match.group(1), True
    elif (match := _OPEN_VERB.match(text)):
        target = match.group(1)
        explicit = bool(_PAGE_WORD.search(target))
    elif _PAGE_WORD.search(text) and re.search(r"(?:page|screen|menu|form|module|window)s?$", text):
        target, explicit = _SHOW_PREFIX.sub("", text), True  # "loan request page", "show loan request screen"
    else:
        return None
    target = " ".join(_FILLER.sub(" ", target).split())
    return (target, explicit) if target else None


def _role_keys(roles: list[str] | None) -> list[str]:
    return sorted({str(role)[:80] for role in roles or []}) or [_NO_ROLE]


def clean_path(href: str | None) -> str | None:
    """Only same-site relative paths are kept; the widget resolves links before sending them."""
    href = (href or "").strip()
    if not href.startswith("/") or href.startswith("//") or "\\" in href:
        return None
    return href[:500]


def current_path(page) -> str | None:
    """The page the user is on, without its query string: queries hold search terms and record state,
    not page identity (hash routes like "#/loans" are kept)."""
    path = clean_path(page.path) if page else None
    if not path or "?" not in path:
        return path
    base, _, rest = path.partition("?")
    return base + ("#" + rest.split("#", 1)[1] if "#" in rest else "")


def _label_from_title(title: str) -> str:
    return _TITLE_SPLIT.split(title.strip())[0][:160] if title else ""


def remember_pages(db: Session, workspace_id: int, page, roles: list[str] | None) -> None:
    """Store menu links (and the current page) the user can see, tagged with the user's roles."""
    if page is None:
        return
    entries = [(link.label, clean_path(link.href), "menu") for link in page.links]
    current = current_path(page)
    if current and not _ID_SEGMENT.search(current):
        entries.append((_label_from_title(page.title), current, "visited"))
    entries = [(" ".join(label.split())[:160], path, source) for label, path, source in entries
               if label and path and not _UNSAFE.search(label) and not _UNSAFE.search(path)]
    if not entries:
        return
    existing = {p.path: p for p in db.scalars(select(models.AppPage).where(models.AppPage.workspace_id == workspace_id)).all()}
    role_keys = _role_keys(roles)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for label, path, source in entries:
        page_row = existing.get(path)
        if page_row is None:
            if len(existing) >= _MAX_PAGES:
                continue
            page_row = models.AppPage(workspace_id=workspace_id, path=path, label=label, roles=role_keys,
                                      source=source, enabled=True, last_seen=now)
            db.add(page_row)
            existing[path] = page_row
            continue
        if source == "menu" and page_row.source != "manual" and (page_row.label != label or page_row.source != "menu"):
            page_row.label, page_row.source = label, "menu"  # menu text beats a page title
        merged = sorted(set(page_row.roles or []) | set(role_keys))
        if page_row.source != "manual" and merged != sorted(page_row.roles or []):
            page_row.roles = merged
        if not page_row.last_seen or now - page_row.last_seen > timedelta(hours=12):
            page_row.last_seen = now
    db.commit()


def _visible(page_row: models.AppPage, role_keys: set[str]) -> bool:
    if not page_row.enabled:
        return False
    if page_row.source == "manual" and not page_row.roles:
        return True  # admin-added page for everyone
    return bool(role_keys & set(page_row.roles or []))


def match_pages(db: Session, workspace_id: int, target: str, roles: list[str] | None,
                current_links: set[str] | None = None):
    """Return (best page or None, other likely pages) for the words naming a page. Among equally good
    matches, a link in the user's current menu wins (two modules may both have "Loan Request")."""
    wanted = tokens(target)
    if not wanted:
        return None, []
    role_keys = set(_role_keys(roles))
    pages = [p for p in db.scalars(select(models.AppPage).where(models.AppPage.workspace_id == workspace_id)).all()
             if _visible(p, role_keys)]
    scored = []
    for page_row in pages:
        if page_row.label.lower().strip() == target:
            score = 2.0
        else:
            label_terms = tokens(page_row.label)
            path_terms = tokens(re.sub(r"[/_\-?=&#.]", " ", page_row.path))
            coverage = len(wanted & (label_terms | path_terms)) / len(wanted)
            precision = len(wanted & label_terms) / len(label_terms) if label_terms else 0.0
            score = 0.7 * coverage + 0.3 * precision
        if current_links and page_row.path in current_links and score >= 0.3:
            score += 0.15
        scored.append((score, page_row))
    scored.sort(key=lambda item: (-item[0], len(item[1].path)))
    likely = [page_row for score, page_row in scored[:5] if score >= 0.3]
    if scored and scored[0][0] >= 0.6 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.1):
        return scored[0][1], [p for p in likely if p is not scored[0][1]][:4]
    return None, likely[:4]


def page_link(page_row: models.AppPage) -> dict[str, str]:
    return {"label": page_row.label, "url": page_row.path}
