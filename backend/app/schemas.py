from typing import Annotated, Any, Literal
from pydantic import BaseModel, Field, HttpUrl


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class SourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["mysql", "sqlserver", "oracle", "api"]
    config: dict[str, Any] = Field(default_factory=dict)
    credential: str | None = None


class DiscoveryRequest(BaseModel):
    base_url: str = Field(min_length=8, max_length=500)
    credential: str | None = None


class EndpointSelection(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    endpoints: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    credential: str | None = None
    auth_mode: Literal["service", "user_token"] = "service"
    forward_user_id: bool = False
    forward_roles: bool = False
    forward_attributes: list[str] = Field(default_factory=list, max_length=20)


class PolicyCreate(BaseModel):
    role: str = Field(min_length=1, max_length=80)
    allowed_source_ids: list[int] = Field(default_factory=list)
    allowed_reports: list[str] = Field(default_factory=list)
    row_filter: str | None = None
    user_attribute_rules: dict[str, Any] = Field(default_factory=dict)


class TokenRequest(BaseModel):
    workspace_id: str
    user_id: str = Field(min_length=1, max_length=160)
    roles: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    api_tokens: dict[str, str] = Field(default_factory=dict)


class PageLink(BaseModel):
    label: str = Field(max_length=160)
    href: str = Field(max_length=500)


class PageContext(BaseModel):
    """The host page the question was asked on: its path, title and visible menu links."""
    path: str = Field(default="", max_length=500)
    title: str = Field(default="", max_length=200)
    links: list[PageLink] = Field(default_factory=list, max_length=400)


class SearchRequest(BaseModel):
    workspace_id: str
    question: str = Field(min_length=2, max_length=1500)
    page: PageContext | None = None


class PageCreate(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    path: str = Field(min_length=1, max_length=500)
    roles: list[str] = Field(default_factory=list, max_length=50)


class PageUpdate(BaseModel):
    enabled: bool


class ResultField(BaseModel):
    key: str
    label: str
    type: Literal["number", "date", "text"] = "text"


class SearchResponse(BaseModel):
    answer: str
    rows: list[dict[str, Any]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    # Display mapping for each column, in order, so host apps can render a table without guessing.
    fields: list[ResultField] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    chart: dict[str, Any] | None = None
    row_count: int = 0
    # Pass back to /api/search/{search_id}/feedback; null when learning is disabled.
    search_id: int | None = None
    planner: Literal["model", "reused", "navigation", "validation"] = "model"
    # "results": rows to show; "navigate": open navigation.url in the host app;
    # "message": nothing to run (e.g. no page matched), see answer and suggestions.
    action: Literal["results", "navigate", "message"] = "results"
    navigation: dict[str, str] | None = None
    suggestions: list[dict[str, str]] = Field(default_factory=list)
    duration_ms: int = 0
    # Validation results: conditions the planner could not apply, rows cut by the row limit, and so on.
    warnings: list[str] = Field(default_factory=list)
    # Report formats this user's policy allows (table, summary, grouped, pivot, chart) and whether to export.
    views: list[str] = Field(default_factory=list)
    export: bool = True
    # Admin value checks the widget highlights in the results, e.g. stock below 10 is "critical".
    checks: list[dict[str, Any]] = Field(default_factory=list)
    # Business terms from uploaded documents that helped interpret the question.
    terms: list[dict[str, str]] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    workspace_id: str
    helpful: bool


class TelemetryEvent(BaseModel):
    type: str = Field(max_length=40)
    method: str | None = Field(default=None, max_length=10)
    route: str | None = Field(default=None, max_length=500)
    status: int | None = None
    duration_ms: int | None = None
    failed: bool = False
    occurred_at: str | None = None
    page: str | None = Field(default=None, max_length=300)
    event: str | None = Field(default=None, max_length=80)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TelemetryBatch(BaseModel):
    workspace_id: str
    events: list[TelemetryEvent] = Field(max_length=50)


_IDENT = r"^[A-Za-z_][A-Za-z0-9_]*$"
Ident = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENT)]
ShortText = Annotated[str, Field(min_length=1, max_length=60)]


class RequiredFilter(BaseModel):
    table: Ident
    column: Ident
    message: str = Field(default="", max_length=200)


class RowScope(BaseModel):
    """Rows of `table` are limited to `column` = the user's token attribute `attribute`."""
    table: Ident
    column: Ident
    attribute: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")
    exempt_roles: list[ShortText] = Field(default_factory=list, max_length=20)


class ValueCheck(BaseModel):
    column: Ident
    op: Literal[">", ">=", "<", "<=", "=", "!=", "empty"]
    value: str = Field(default="", max_length=60)
    level: Literal["good", "warning", "critical"] = "warning"
    label: str = Field(default="", max_length=80)


class WorkspaceRulesBody(BaseModel):
    # off: no check; warn: tell the user which conditions were not applied; strict: the planner must place
    # every value written in the question; block: strict, and refuse to answer when a value is still unused.
    completeness: Literal["off", "warn", "strict", "block"] = "warn"
    max_rows: int = Field(default=200, ge=1, le=200)
    query_timeout_seconds: int = Field(default=10, ge=1, le=60)
    min_question_words: int = Field(default=1, ge=1, le=10)
    blocked_terms: list[ShortText] = Field(default_factory=list, max_length=100)
    hidden_columns: list[Annotated[str, Field(min_length=1, max_length=257,
                                              pattern=r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")]] = Field(
        default_factory=list, max_length=200)
    required_filters: list[RequiredFilter] = Field(default_factory=list, max_length=50)
    row_scopes: list[RowScope] = Field(default_factory=list, max_length=50)
    value_checks: list[ValueCheck] = Field(default_factory=list, max_length=50)
    allow_export: bool = True


class DocumentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=200_000)


class GlossaryTest(BaseModel):
    question: str = Field(min_length=1, max_length=1500)
