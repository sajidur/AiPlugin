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
    # Run a learned report again with options the user changed in the widget's options bar.
    action_id: int | None = None
    arguments: dict[str, Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=40)
    # The user picked this report from the "Which report?" choices: the question is learned for it.
    picked: bool = False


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
    # Header group shown above the label (a learned report's multi-row header), "" for none.
    group: str = ""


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
    planner: Literal["model", "reused", "navigation", "validation", "action"] = "model"
    # "results": rows to show; "navigate": open navigation.url in the host app;
    # "message": nothing to run (e.g. no page matched), see answer and suggestions;
    # "call": run `call` (a learned host-app report) in the browser with the user's own session.
    action: Literal["results", "navigate", "message", "call"] = "results"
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
    # A learned report: the host API call to make (method, path, query, body, rows_path, hidden columns).
    call: dict[str, Any] | None = None
    # The learned report that answered: {action_id, name, options: the options bar, used: values and where
    # they came from (question, default, you), missing: options the user must choose before it runs}.
    report: dict[str, Any] | None = None
    # Two or more learned reports fit the question equally well: [{action_id, name, description}].
    # Run the chosen one with action_id and picked=true.
    choices: list[dict[str, Any]] = Field(default_factory=list)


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
    # Learn the host app's reports from real use (widget with data-learn="true"); each still needs approval.
    learn_from_use: bool = True


class ObservedParam(BaseModel):
    """One option of an observed report call, and the form control on the host page it came from."""
    name: str = Field(min_length=1, max_length=120)
    location: Literal["query", "body", "path"] = "query"
    value: str = Field(default="", max_length=200)
    label: str = Field(default="", max_length=120)
    control: Literal["", "select", "date", "number", "text", "checkbox", "radio"] = ""
    choices: list[Annotated[list[Annotated[str, Field(max_length=120)]], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list, max_length=500)
    # For JSON bodies: the value's JSON type, so it is sent back as a number or true/false, not as text.
    json_type: Literal["", "string", "number", "boolean"] = ""


class ObservedField(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    type: Literal["number", "date", "text", "boolean"] = "text"


class ObservedHeader(BaseModel):
    text: str = Field(default="", max_length=120)
    span: int = Field(default=1, ge=1, le=80)
    rows: int = Field(default=1, ge=1, le=4)


class ObservedLayout(BaseModel):
    """The table the host page drew from the response: header rows (top first), and for each column in
    display order the response key it shows (null if none matched), its label and its group header."""
    title: str = Field(default="", max_length=160)
    headers: list[list[ObservedHeader]] = Field(default_factory=list, max_length=4)
    keys: list[Annotated[str, Field(max_length=120)] | None] = Field(default_factory=list, max_length=80)
    labels: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=80)
    groups: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=80)


class Observation(BaseModel):
    """A report call the host app made, summarized in the browser. No response values, no headers
    except X-Requested-With, and no option whose name looks secret."""
    method: Literal["GET", "POST"]
    route: str = Field(min_length=1, max_length=500)
    origin: str = Field(default="", max_length=200)
    body_kind: Literal["", "json", "form"] = ""
    headers: dict[str, Annotated[str, Field(max_length=40)]] = Field(default_factory=dict, max_length=3)
    params: list[ObservedParam] = Field(default_factory=list, max_length=40)
    rows_path: str = Field(default="", max_length=200)
    row_count: int = Field(default=0, ge=0)
    fields: list[ObservedField] = Field(default_factory=list, max_length=80)
    layout: ObservedLayout | None = None
    label: str = Field(default="", max_length=120)
    page: str = Field(default="", max_length=300)
    title: str = Field(default="", max_length=200)


class ObservationBatch(BaseModel):
    workspace_id: str
    observations: list[Observation] = Field(min_length=1, max_length=20)


_PARAM_NAME = r"^[A-Za-z0-9_.\[\]$@-]{1,120}$"


class ActionParam(BaseModel):
    name: str = Field(pattern=_PARAM_NAME)
    location: Literal["query", "body", "path"] = "query"
    label: str = Field(default="", max_length=120)
    type: Literal["date", "month", "year", "number", "enum", "text", "boolean"] = "text"
    format: str = Field(default="", max_length=40)
    role: Literal["", "start", "end"] = ""
    required: bool = False
    fixed: bool = False
    from_page: bool = False
    default: str = Field(default="", max_length=200)
    choices: list[Annotated[list[Annotated[str, Field(max_length=120)]], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list, max_length=500)
    json_type: Literal["", "string", "number", "boolean"] = ""
    # When the question does not say, show the options (filled with the default) and wait for the user.
    ask: bool = False


class ActionField(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    label: str = Field(default="", max_length=120)
    type: Literal["number", "date", "text"] = "text"
    group: str = Field(default="", max_length=120)
    show: bool = True


class ActionUpdate(BaseModel):
    status: Literal["pending", "approved", "ignored"]
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    mode: Literal["browser", "server"] = "browser"
    source_id: int | None = None
    roles: list[ShortText] = Field(default_factory=list, max_length=50)
    keywords: list[ShortText] = Field(default_factory=list, max_length=30)
    rows_path: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9_$.-]*$")
    params: list[ActionParam] = Field(default_factory=list, max_length=40)
    fields: list[ActionField] = Field(default_factory=list, max_length=120)
    # Forget the words and questions learned from people's questions and feedback.
    forget_learning: bool = False


class AdminSignIn(BaseModel):
    key: str = Field(default="", max_length=400)


class KeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class SearchOutcome(BaseModel):
    """What happened when the widget ran a learned report in the browser."""
    workspace_id: str
    ok: bool
    row_count: int = Field(default=0, ge=0)
    error: str = Field(default="", max_length=300)


class DocumentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=200_000)


class GlossaryTest(BaseModel):
    question: str = Field(min_length=1, max_length=1500)
