"""Checks for learned reports: learning from observed host-app calls, review, matching questions,
filling options and running the same call (in the browser, or through an API source).

Runs without Ollama, a database server or the network. Run from the backend folder:

    .venv/Scripts/python.exe tests/test_actions.py     (or: python -m pytest tests)
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

_DB = Path(tempfile.mkdtemp()) / "actions-test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"
os.environ["APP_ENV"] = "development"
os.environ["ADMIN_API_KEY"] = ""  # development sign-in needs no key
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from app import actions, main, models  # noqa: E402
from app.db import SessionLocal  # noqa: E402

client = TestClient(main.app)
main.log.setLevel("WARNING")  # no access-log line per test request
TODAY = date.today()
ROUTE = "/api/reports/sales-summary"
API_CALLS: list[dict] = []


async def fake_call_api(config, credential, call, user_context=None, timeout_seconds=12):
    API_CALLS.append({"base": config["base_url"], **call})
    return {"data": {"items": [{"invoice_no": "INV-1", "customer": {"name": "Acme"}, "amount": 100, "vat": 15,
                                "invoice_date": "2025-11-03", "internal_id": 9},
                               {"invoice_no": "INV-2", "customer": {"name": "Bolt"}, "amount": 50, "vat": 7.5,
                                "invoice_date": "2025-11-04", "internal_id": 10}]}}


main.call_api = fake_call_api


def token(workspace: str, roles: list[str], user: str = "") -> dict:
    response = client.post("/api/tokens", json={"workspace_id": workspace, "user_id": user or "u-" + "-".join(roles),
                                                "roles": roles})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


ADMIN = {"Authorization": "Bearer " + client.post("/api/admin/session", json={}).json()["access_token"]}


def new_workspace(name: str) -> str:
    return client.post("/api/workspaces", json={"name": name}, headers=ADMIN).json()["public_id"]


def observation(branch: str = "1", start: date | None = None, end: date | None = None, **extra) -> dict:
    start = start or TODAY.replace(day=1)
    end = end or TODAY
    params = [
        {"name": "branch", "value": branch, "label": "Branch", "control": "select",
         "choices": [["1", "Dhaka"], ["2", "Chattogram"], ["3", "Sylhet"]]},
        {"name": "from", "value": start.isoformat(), "label": "From date", "control": "date"},
        {"name": "to", "value": end.isoformat(), "label": "To date", "control": "date"},
        {"name": "pageSize", "value": "50"},
        {"name": "_", "value": "1767000000000"},
        {"name": "password", "value": "secret-value-123"},
        {"name": "__RequestVerificationToken", "value": "csrf-value-456"},
    ]
    base = {"method": "GET", "route": ROUTE, "params": params, "rows_path": "data.items", "row_count": 2,
            "fields": [{"key": "invoice_no", "type": "text"}, {"key": "customer.name", "type": "text"},
                       {"key": "amount", "type": "number"}, {"key": "vat", "type": "number"},
                       {"key": "invoice_date", "type": "date"}, {"key": "internal_id", "type": "number"}],
            "layout": {"title": "Sales Summary",
                       "headers": [[{"text": "Invoice", "span": 2}, {"text": "Amount", "span": 2}, {"text": "Date", "span": 1}],
                                   [{"text": "No."}, {"text": "Customer"}, {"text": "Net"}, {"text": "VAT"}]],
                       "keys": ["invoice_no", "customer.name", "amount", "vat", "invoice_date"],
                       "labels": ["No.", "Customer", "Net", "VAT", "Date"],
                       "groups": ["Invoice", "Invoice", "Amount", "Amount", ""]},
            "label": "Show report", "page": "/reports/sales", "title": "Sales Summary - ERP",
            "headers": {"X-Requested-With": "XMLHttpRequest"}}
    base.update(extra)
    return base


def learn(workspace: str, roles: list[str], observations: list[dict]) -> dict:
    response = client.post("/api/actions/observe", headers=token(workspace, roles),
                           json={"workspace_id": workspace, "observations": observations})
    assert response.status_code == 200, response.text
    return response.json()


def first_action(workspace: str) -> dict:
    data = client.get(f"/api/workspaces/{workspace}/actions", headers=token(workspace, ["admin"])).json()
    assert len(data["actions"]) == 1, data
    return data["actions"][0]


def approve(workspace: str, action: dict, **changes) -> dict:
    config = action["config"]
    body = {"status": "approved", "name": action["name"], "mode": "browser", "source_id": None,
            "roles": config["roles"], "keywords": config["keywords"], "rows_path": config["rows_path"],
            "params": config["params"], "fields": config["fields"], "description": ""}
    body.update(changes)
    response = client.put(f"/api/workspaces/{workspace}/actions/{action['id']}", headers=token(workspace, ["admin"]),
                          json=body)
    assert response.status_code == 200, response.text
    return response.json()


def search(workspace: str, roles: list[str], question: str, **extra):
    return client.post("/api/search", headers=token(workspace, roles),
                       json={"workspace_id": workspace, "question": question, **extra})


def test_observe_learns_options_and_layout():
    ws = new_workspace("Learn")
    no_token = client.post("/api/actions/observe", json={"workspace_id": ws, "observations": [observation()]})
    assert no_token.status_code == 401
    unsafe = [observation(method="POST", route="/api/orders/create"), observation(route="/api/auth/token"),
              observation(route="/api/reports/../admin"), observation(fields=[])]
    result = learn(ws, ["staff"], [observation("1"), observation("1"), observation("2")] + unsafe)
    assert result == {"accepted": 3, "learning": True}, result
    assert client.get(f"/api/workspaces/{ws}/actions", headers=token(ws, ["staff"])).status_code == 403

    action = first_action(ws)
    assert action["status"] == "pending" and action["name"] == "Sales Summary" and action["observations"] == 3
    params = {p["name"]: p for p in action["config"]["params"]}
    assert set(params) == {"branch", "from", "to", "pageSize", "__RequestVerificationToken"}, params.keys()
    assert params["branch"]["type"] == "enum" and params["branch"]["label"] == "Branch"
    assert params["branch"]["choices"][1] == ["2", "Chattogram"] and params["branch"]["default"] == "1"
    assert params["branch"]["ask"] and not params["from"]["ask"]  # two of three: a habit, but not strong enough
    assert params["from"]["type"] == "date" and params["from"]["role"] == "start" and params["from"]["format"] == "YYYY-MM-DD"
    assert params["from"]["default"] in ("start_of_month", "today"), params["from"]
    assert params["to"]["role"] == "end" and params["to"]["default"] == "today"
    assert params["pageSize"]["fixed"] and params["pageSize"]["default"] == "50"
    assert params["__RequestVerificationToken"]["from_page"] and params["__RequestVerificationToken"]["fixed"]
    fields = action["config"]["fields"]
    assert [f["key"] for f in fields if f["show"]] == ["invoice_no", "customer.name", "amount", "vat", "invoice_date"]
    assert fields[2] == {"key": "amount", "label": "Net", "type": "number", "group": "Amount", "show": True}
    assert {"key": "internal_id", "show": False}.items() <= next(f for f in fields if f["key"] == "internal_id").items()
    assert action["config"]["roles"] == ["staff"]

    with SessionLocal() as db:  # secrets never stored: the password, the anti-forgery token, the cache buster
        stored = json.dumps(db.get(models.ReportAction, action["id"]).learned)
    assert "secret-value-123" not in stored and "csrf-value-456" not in stored and "password" not in stored
    assert "1767000000000" not in stored


def test_approval_then_browser_call():
    ws = new_workspace("Browser")
    learn(ws, ["staff"], [observation("1"), observation("1"), observation("2")])
    # Waiting for review: not used (with no data sources either, the search is refused)
    assert search(ws, ["staff"], "sales summary for Chattogram in November 2025").status_code == 403
    approve(ws, first_action(ws))

    data = search(ws, ["staff"], "sales summary for Chattogram in November 2025").json()
    assert data["action"] == "call" and data["planner"] == "action", data
    call = data["call"]
    assert call["method"] == "GET" and call["path"] == ROUTE and call["rows_path"] == "data.items"
    assert call["query"] == {"branch": "2", "from": "2025-11-01", "to": "2025-11-30", "pageSize": "50"}, call["query"]
    assert call["from_page"] == [{"name": "__RequestVerificationToken", "location": "query"}]
    assert call["headers"] == {"X-Requested-With": "XMLHttpRequest"} and "internal_id" in call["hidden"]
    assert data["answer"] == "Sales Summary: Branch Chattogram, From date 2025-11-01, To date 2025-11-30.", data["answer"]
    assert [f["label"] for f in data["fields"]] == ["No.", "Customer", "Net", "VAT", "Date"]
    assert data["fields"][0]["group"] == "Invoice"
    options = {o["name"]: o for o in data["report"]["options"]}
    assert set(options) == {"branch", "from", "to"} and options["branch"]["value"] == "2"
    assert [u["from"] for u in data["report"]["used"]] == ["question", "question", "question"]

    # The widget reports how the call went; only once, and only for the same user
    sid = data["search_id"]
    other = client.post(f"/api/search/{sid}/outcome", headers=token(ws, ["staff"], "someone-else"),
                        json={"workspace_id": ws, "ok": True, "row_count": 2})
    assert other.status_code == 404
    done = client.post(f"/api/search/{sid}/outcome", headers=token(ws, ["staff"]),
                       json={"workspace_id": ws, "ok": True, "row_count": 2})
    assert done.json() == {"search_id": sid, "status": "ok"}
    assert client.post(f"/api/search/{sid}/outcome", headers=token(ws, ["staff"]),
                       json={"workspace_id": ws, "ok": True}).status_code == 404

    # Options bar: run again with changed options (the question no longer matters)
    again = search(ws, ["staff"], "x y", action_id=data["report"]["action_id"],
                   arguments={"branch": "3", "from": "2025-10-01", "to": "2025-10-31"}).json()
    assert again["call"]["query"]["branch"] == "3" and again["call"]["query"]["from"] == "2025-10-01"
    assert [u["from"] for u in again["report"]["used"]] == ["you", "you", "you"]
    bad = search(ws, ["staff"], "x y", action_id=data["report"]["action_id"], arguments={"branch": "99"}).json()
    assert bad["action"] == "message" and "choose one of the listed values" in bad["answer"]
    assert {o["name"]: o["value"] for o in bad["report"]["options"]}["branch"] == "99"

    # No dates in the question: the learned habit (first of this month to today)
    plain = search(ws, ["staff"], "sales summary for Dhaka").json()
    assert plain["call"]["query"]["branch"] == "1" and plain["call"]["query"]["to"] == TODAY.isoformat()
    assert plain["call"]["query"]["from"] in (TODAY.replace(day=1).isoformat(), TODAY.isoformat())
    assert {u["name"]: u["from"] for u in plain["report"]["used"]}["from"] == "default"

    # Training export includes the question -> report pairs
    lines = client.get(f"/api/workspaces/{ws}/training-data.jsonl", headers=token(ws, ["admin"])).text.splitlines()
    first = json.loads(lines[0])
    assert first["report"] == "Sales Summary" and first["arguments"]["branch"] == "2"


def test_roles_server_mode_and_rules():
    ws = new_workspace("Server")
    learn(ws, ["staff"], [observation("1"), observation("2"), observation("1")])
    action = first_action(ws)
    approve(ws, action, roles=["manager"])
    assert search(ws, ["staff"], "sales summary for Dhaka").status_code == 403  # not offered to staff
    assert search(ws, ["manager"], "sales summary for Dhaka").json()["action"] == "call"

    source = client.post(f"/api/workspaces/{ws}/sources", headers=ADMIN, json={
        "name": "ERP API", "kind": "api", "config": {"base_url": "http://localhost:9"}}).json()
    rejected = client.put(f"/api/workspaces/{ws}/actions/{action['id']}", headers=token(ws, ["admin"]),
                          json={**{k: action["config"][k] for k in ("params", "fields", "rows_path", "keywords")},
                                "status": "approved", "name": "Sales Summary", "mode": "server", "source_id": None})
    assert rejected.status_code == 422
    approve(ws, action, mode="server", source_id=source["id"], roles=[])
    # Server mode calls with the source's credential, so the user's policy must grant that source
    assert search(ws, ["manager"], "sales summary for Dhaka").status_code == 403
    client.post(f"/api/workspaces/{ws}/policies", headers=ADMIN,
                json={"role": "manager", "allowed_source_ids": [source["id"]]})
    client.put(f"/api/workspaces/{ws}/rules", headers=token(ws, ["admin"]), json={"hidden_columns": ["vat"]})
    data = search(ws, ["manager"], "sales summary for Sylhet last month").json()
    assert data["action"] == "results" and data["row_count"] == 2 and data["sources"] == ["ERP API"], data
    assert data["rows"][0] == {"invoice_no": "INV-1", "customer.name": "Acme", "amount": 100,
                               "invoice_date": "2025-11-03"}, data["rows"][0]
    assert [f["key"] for f in data["fields"]] == ["invoice_no", "customer.name", "amount", "invoice_date"]
    last_month_end = TODAY.replace(day=1) - timedelta(days=1)
    assert API_CALLS[-1]["query"]["branch"] == "3" and API_CALLS[-1]["query"]["to"] == last_month_end.isoformat()

    client.put(f"/api/workspaces/{ws}/rules", headers=token(ws, ["admin"]), json={"learn_from_use": False})
    assert learn(ws, ["staff"], [observation()]) == {"accepted": 0, "learning": False}


def actions_by_name(workspace: str) -> dict:
    data = client.get(f"/api/workspaces/{workspace}/actions", headers=token(workspace, ["admin"])).json()
    return {a["name"]: a for a in data["actions"]}


def test_needed_options_are_asked():
    ws = new_workspace("Needed")
    learn(ws, ["staff"], [observation("1")])  # one use: no habit for the branch yet
    action = first_action(ws)
    params = {p["name"]: p for p in action["config"]["params"]}
    assert params["branch"]["default"] == "" and params["branch"]["ask"], params["branch"]
    approve(ws, action)

    asked = search(ws, ["staff"], "sales summary for November 2025").json()
    assert asked["action"] == "message" and asked["report"]["missing"] == ["branch"], asked
    assert "choose Branch" in asked["answer"]
    values = {o["name"]: o["value"] for o in asked["report"]["options"]}
    assert values == {"branch": "", "from": "2025-11-01", "to": "2025-11-30"}, values
    assert {u["name"]: u["from"] for u in asked["report"]["used"]} == {"from": "question", "to": "question"}
    ran = search(ws, ["staff"], "sales summary for Sylhet in November 2025").json()
    assert ran["action"] == "call" and ran["call"]["query"]["branch"] == "3"

    # Asking with the usual value filled in, when the admin wants a check before every run
    params["branch"].update(default="2", ask=True)
    approve(ws, action, params=list(params.values()))
    asked = search(ws, ["staff"], "sales summary this month").json()
    assert asked["report"]["missing"] == ["branch"]
    assert {o["name"]: o["value"] for o in asked["report"]["options"]}["branch"] == "2"
    params["branch"]["ask"] = False
    approve(ws, action, params=list(params.values()))
    assert search(ws, ["staff"], "sales summary this month").json()["call"]["query"]["branch"] == "2"


def test_which_report_and_learning_from_questions():
    ws = new_workspace("Choices")
    detail_layout = {**observation()["layout"], "title": "Sales Detail"}
    learn(ws, ["staff"], [observation("1"), observation("1"), observation("1"),
                          observation("1", route="/api/reports/sales-lines", layout=detail_layout)])
    named = actions_by_name(ws)
    assert set(named) == {"Sales Summary", "Sales Detail"}, named.keys()
    for item in named.values():
        approve(ws, item)
    summary_id, detail_id = named["Sales Summary"]["id"], named["Sales Detail"]["id"]

    # Both fit "sales for Dhaka last month" equally: the user is asked which one
    question = "sales for Dhaka last month"
    which = search(ws, ["staff"], question).json()
    assert which["action"] == "message" and {c["action_id"] for c in which["choices"]} == {summary_id, detail_id}, which
    # Naming the report is enough
    assert search(ws, ["staff"], "sales detail for Dhaka last month").json()["call"]["path"] == "/api/reports/sales-lines"

    # The user picks Sales Detail: the same question now runs it straight away
    picked = search(ws, ["staff"], question, action_id=detail_id, picked=True).json()
    assert picked["action"] == "call" and picked["call"]["path"] == "/api/reports/sales-lines"
    again = search(ws, ["staff"], "Sales for Chattogram last month").json()
    assert again["action"] == "call" and again["call"]["path"] == "/api/reports/sales-lines", again
    assert again["call"]["query"]["branch"] == "2"
    done = client.post(f"/api/search/{again['search_id']}/outcome", headers=token(ws, ["staff"]),
                       json={"workspace_id": ws, "ok": True, "row_count": 4})
    assert done.status_code == 200
    learned = actions_by_name(ws)["Sales Detail"]["learned"]
    assert learned["phrases"] == ["sale"] and learned["questions"] == 1 and learned["runs"] == 1, learned
    with SessionLocal() as db:  # topic words only: no branch names or dates
        stored = json.dumps(db.get(models.ReportAction, detail_id).learned.get("questions"))
    assert "dhaka" not in stored.lower() and "chattogram" not in stored.lower() and "month" not in stored

    # Not helpful: that question never runs Sales Detail again
    client.post(f"/api/search/{again['search_id']}/feedback", headers=token(ws, ["staff"]),
                json={"workspace_id": ws, "helpful": False})
    after = search(ws, ["staff"], question).json()
    assert after["action"] == "call" and after["call"]["path"] == ROUTE, after
    assert actions_by_name(ws)["Sales Detail"]["learned"]["rejected"] == 1

    # The admin can make it forget what it learned from questions
    approve(ws, actions_by_name(ws)["Sales Detail"], forget_learning=True)
    assert actions_by_name(ws)["Sales Detail"]["learned"]["questions"] == 0
    assert search(ws, ["staff"], question).json()["choices"]


def test_routes_and_values():
    assert actions.route_template("/api/customers/42/orders/2025-11") == (
        "/api/customers/{customer_id}/orders/{month}", [("customer_id", "42"), ("month", "2025-11")])
    assert actions.route_template("/api/v1/items/3f2a9c1e-1111-2222-3333-444455556666")[0] == "/api/v1/items/{item_id}"
    cases = {("from", "2025-11-05"): ("date", "YYYY-MM-DD"), ("from", "25/11/2025"): ("date", "DD/MM/YYYY"),
             ("from", "11/25/2025"): ("date", "MM/DD/YYYY"), ("from", "03/04/2025"): ("date", "DD/MM/YYYY?"),
             ("d", "05-Nov-2025"): ("date", "DD-MMM-YYYY"), ("start_date", "20251105"): ("date", "YYYYMMDD"),
             ("period", "2025-11"): ("month", "YYYY-MM"), ("year", "2025"): ("year", "YYYY"),
             ("qty", "2025"): ("number", ""), ("active", "true"): ("boolean", ""), ("name", "Acme"): ("text", "")}
    for (name, value), expected in cases.items():
        assert actions.value_type(name, value) == expected, (name, value, actions.value_type(name, value))
    assert actions._resolve_format({"DD/MM/YYYY?": 3, "MM/DD/YYYY": 1}) == "MM/DD/YYYY"
    assert actions._resolve_format({"DD/MM/YYYY?": 3}) == "DD/MM/YYYY"
    day = date(2025, 11, 5)
    assert [actions.format_date(day, f) for f in ("DD/MM/YYYY", "MM-DD-YYYY", "DD-MMM-YYYY", "YYYYMMDD", "YYYY-MM")] == \
        ["05/11/2025", "11-05-2025", "05-Nov-2025", "20251105", "2025-11"]
    assert actions.format_date(day, "YYYY-MM-DDTHH:mm:ss", end=True) == "2025-11-05T23:59:59"

    # Two customers' order lists are one learned report with an address option
    ws = new_workspace("Routes")
    learn(ws, ["staff"], [observation(route="/api/customers/42/orders"), observation(route="/api/customers/77/orders")])
    action = first_action(ws)
    assert action["route"] == "/api/customers/{customer_id}/orders" and action["observations"] == 2
    param = next(p for p in action["config"]["params"] if p["name"] == "customer_id")
    assert param["location"] == "path"


def test_date_habits():
    # One look at last year's figures is not a habit: this month so far
    ws = new_workspace("Habits")
    learn(ws, ["staff"], [observation(start=date(2025, 11, 1), end=date(2025, 11, 30))])
    params = {p["name"]: p for p in first_action(ws)["config"]["params"]}
    assert (params["from"]["default"], params["to"]["default"]) == ("start_of_month", "today"), params["from"]
    # Always the last 40 days: learned as a habit (named, e.g. "start_of_last_month", when it falls on one)
    ws = new_workspace("Habits 2")
    learn(ws, ["staff"], [observation(start=TODAY - timedelta(days=40), end=TODAY) for _ in range(3)])
    params = {p["name"]: p for p in first_action(ws)["config"]["params"]}
    assert actions.resolve_rule(params["from"]["default"], TODAY) == TODAY - timedelta(days=40), params["from"]
    assert params["to"]["default"] == "today"


def test_periods():
    today = date(2026, 12, 30)
    expect = {
        "last month": ("2026-11-01", "2026-11-30"), "in 2025": ("2025-01-01", "2025-12-31"),
        "Q3 2025": ("2025-07-01", "2025-09-30"), "on 5 Nov 2025": ("2025-11-05", "2025-11-05"),
        "between 1 Nov 2025 and 15 Nov 2025": ("2025-11-01", "2025-11-15"), "last 7 days": ("2026-12-24", "2026-12-30"),
        "November 2025": ("2025-11-01", "2025-11-30"), "2025-11-05": ("2025-11-05", "2025-11-05"),
        "05/11/2025": ("2025-11-05", "2025-11-05"), "this year": ("2026-01-01", "2026-12-30"),
        "since March 2025": ("2025-03-01", "2026-12-30"), "in March": ("2026-03-01", "2026-03-31"),
        "from Jan 2025 to Mar 2025": ("2025-01-01", "2025-03-31"), "yesterday": ("2026-12-29", "2026-12-29"),
        "last quarter": ("2026-07-01", "2026-09-30"), "first quarter of 2026": ("2026-01-01", "2026-03-31"),
    }
    for text, (start, end) in expect.items():
        period, _ = actions.find_period(f"sales {text}", today)
        assert period and (period[0].isoformat(), period[1].isoformat()) == (start, end), (text, period)
    assert actions.find_period("05/11/2025", today, month_first=True)[0][0] == date(2025, 5, 11)
    assert actions.find_period("top 10 customers", today)[0] is None

    config = {"params": [{"name": "branch", "type": "enum", "label": "Branch", "required": True, "default": "",
                          "choices": [["1", "Dhaka"]]},
                         {"name": "from", "type": "date", "role": "start", "format": "DD/MM/YYYY", "default": "days:-30"}]}
    filled = actions.fill(config, "sales", today=today)
    assert filled["missing"] == ["Branch"] and filled["values"]["from"] == date(2026, 11, 30)


def test_matching():
    class Fake:
        def __init__(self, id_, name, route, labels, observations=1):
            self.id, self.name, self.route, self.observations, self.config = id_, name, route, observations, {}
            self.learned = {"labels": {label: 1 for label in labels}, "params": {}, "fields": {}}
    sales = Fake(1, "Sales summary", "/api/reports/sales-summary", ["Show report"])
    stock = Fake(2, "Stock balance", "/Inventory/GetStockBalance", ["Stock position"])
    dues = Fake(3, "Customer dues", "/api/reports/receivables", ["Due list"])
    every = [sales, stock, dues]
    assert actions.match("sales summary last month", every)[0] is sales
    assert actions.match("show me the stock balance for warehouse 2", every)[0] is stock
    assert actions.match("customer dues in 2025", every)[0] is dues
    assert actions.match("top 10 products by margin", every)[0] is None
    assert actions.match("how many employees joined", every)[0] is None
    glossary = [{"term": "Receivables", "synonyms": ["debtors"], "matched": "debtors"}]
    assert actions.match("debtors this year", every, glossary)[0] is dues  # through the glossary
    assert actions.match("debtors this year", every)[0] is None


if __name__ == "__main__":
    tests = [value for name, value in list(globals().items()) if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok ", test.__name__)
    print(f"{len(tests)} checks passed")
