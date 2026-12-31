"""Checks for validation rules, document training and the planner changes behind them.

Runs without Ollama or a real database: the planner is replaced by fixed plans (compiled by the real
compiler) and queries run on an in-memory SQLite copy of a small schema. Run from the backend folder:

    .venv/Scripts/python.exe tests/test_rules_and_documents.py     (or: python -m pytest tests)
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

_DB = Path(tempfile.mkdtemp()) / "rules-test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB.as_posix()}"
os.environ["APP_ENV"] = "development"
os.environ["ADMIN_API_KEY"] = ""  # development sign-in needs no key
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from app import ai, knowledge, main  # noqa: E402

SCHEMA = [
    {"name": "orders", "columns": [{"name": "id", "type": "INT"}, {"name": "branch", "type": "VARCHAR(20)"},
                                   {"name": "customer", "type": "VARCHAR(80)"}, {"name": "status", "type": "VARCHAR(20)"},
                                   {"name": "amount", "type": "DECIMAL(12,2)"}, {"name": "order_date", "type": "DATE"},
                                   {"name": "card_number", "type": "VARCHAR(20)"}]},
    {"name": "stock", "columns": [{"name": "id", "type": "INT"}, {"name": "item", "type": "VARCHAR(80)"},
                                  {"name": "qty", "type": "INT"}]},
]
ROWS = [(1, "North", "Acme", "PAID", 1200, "2025-01-05", "4111"), (2, "North", "Bolt", "UNPAID", 300, "2025-02-11", "4222"),
        (3, "South", "Core", "PAID", 800, "2025-03-02", "4333"), (4, "North", "Dyna", "PAID", 50, "2025-04-20", "4444"),
        (5, "North", "Echo", "UNPAID", 75, "2025-05-09", "4555"), (6, "South", "Flux", "UNPAID", 990, "2025-06-30", "4666")]


engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
with engine.begin() as conn:
    conn.exec_driver_sql("CREATE TABLE orders (id INT, branch TEXT, customer TEXT, status TEXT, amount REAL, "
                         "order_date TEXT, card_number TEXT)")
    conn.exec_driver_sql("CREATE TABLE stock (id INT, item TEXT, qty INT)")
    conn.execute(text("INSERT INTO orders VALUES (:a,:b,:c,:d,:e,:f,:g)"),
                 [dict(zip("abcdefg", row)) for row in ROWS])
    conn.execute(text("INSERT INTO stock VALUES (1, 'Bolts', 4), (2, 'Nuts', 40)"))


SQL_SEEN: list[tuple[str, dict]] = []
PLAN_CALLS: list[dict] = []
PLANS = {  # what the "model" answers: deliberately leaves conditions out, as small models often do
    "show orders": {"table": "orders", "columns": ["customer", "amount", "card_number"], "filters": []},
    "show orders with status unpaid": {"table": "orders", "columns": ["customer", "status"], "filters": []},
    "show stock": {"table": "stock", "columns": ["item", "qty"], "filters": []},
    "show AR": {"table": "orders", "columns": ["customer", "amount"], "filters": []},
}


def fake_fetch(config, credential, sql, params=None, timeout_seconds=5):
    SQL_SEEN.append((sql, dict(params or {})))
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(sql), params or {}).mappings()]


async def fake_plan(question, sources, examples=None, context="", *, strict=False, glossary=None):
    PLAN_CALLS.append({"question": question, "strict": strict, "glossary": glossary or []})
    compiled = ai.compile_plan({"source_id": sources[0]["id"], **PLANS[question]}, sources)
    compiled["recognized_values"] = ai.recognized_values(question, sources, glossary=glossary)
    return compiled


main.fetch_mysql = fake_fetch
main.plan = fake_plan
client = TestClient(main.app)
main.log.setLevel("WARNING")  # no access-log line per test request


def token(workspace: str, roles: list[str], **attributes) -> dict:
    response = client.post("/api/tokens", json={"workspace_id": workspace, "user_id": "u-" + "-".join(roles),
                                                "roles": roles, "attributes": attributes})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


ADMIN = {"Authorization": "Bearer " + client.post("/api/admin/session", json={}).json()["access_token"]}


def setup_workspace() -> tuple[str, dict]:
    workspace = client.post("/api/workspaces", json={"name": "Rules test"}, headers=ADMIN).json()["public_id"]
    source = client.post(f"/api/workspaces/{workspace}/sources", headers=ADMIN, json={
        "name": "ERP", "kind": "mysql", "config": {"url": "mysql+pymysql://reader@db.example.com/erp",
                                                   "tables": ["orders", "stock"], "schema": SCHEMA}}).json()
    for role, reports in (("staff", ["table", "chart"]), ("admin", [])):
        client.post(f"/api/workspaces/{workspace}/policies", headers=ADMIN, json={"role": role, "allowed_source_ids": [source["id"]],
                                                                   "allowed_reports": reports})
    return workspace, token(workspace, ["admin"])


def search(workspace: str, question: str, headers: dict):
    return client.post("/api/search", json={"workspace_id": workspace, "question": question}, headers=headers)


RULES = {"completeness": "warn", "max_rows": 3, "hidden_columns": ["orders.card_number"], "blocked_terms": ["salary"],
         "required_filters": [{"table": "stock", "column": "item", "message": "Name an item, e.g. stock of bolts."}],
         "row_scopes": [{"table": "orders", "column": "branch", "attribute": "branch", "exempt_roles": ["admin"]}],
         "value_checks": [{"column": "amount", "op": ">", "value": "1000", "level": "critical", "label": "Large order"}]}


def test_rules_need_admin_and_validate():
    workspace, admin = setup_workspace()
    assert client.get(f"/api/workspaces/{workspace}/rules").status_code == 401
    staff = token(workspace, ["staff"], branch="North")
    assert client.get(f"/api/workspaces/{workspace}/rules", headers=staff).status_code == 403
    defaults = client.get(f"/api/workspaces/{workspace}/rules", headers=admin).json()
    assert defaults["rules"]["completeness"] == "warn" and defaults["rules"]["max_rows"] == 200
    assert client.put(f"/api/workspaces/{workspace}/rules", json={"max_rows": 0}, headers=admin).status_code == 422
    assert client.put(f"/api/workspaces/{workspace}/rules", json={"hidden_columns": ["drop table"]},
                      headers=admin).status_code == 422
    saved = client.put(f"/api/workspaces/{workspace}/rules", json=RULES, headers=admin).json()
    assert saved["problems"] == [], saved["problems"]
    wrong = client.put(f"/api/workspaces/{workspace}/rules", headers=admin, json={
        **RULES, "row_scopes": [{"table": "orders", "column": "region", "attribute": "region"}]}).json()
    assert wrong["problems"] == ["Row scope: orders has no column region."], wrong["problems"]


def test_search_enforces_rules():
    workspace, admin = setup_workspace()
    client.put(f"/api/workspaces/{workspace}/rules", json=RULES, headers=admin)
    north = token(workspace, ["staff"], branch="North")

    data = search(workspace, "show orders", north).json()
    sql, params = SQL_SEEN[-1]
    assert "branch = :s0" in sql and params["s0"] == "North", sql
    assert "card_number" not in sql and "card_number" not in data["columns"], "hidden column was queried"
    assert data["row_count"] == 3 and any("first 3 rows" in w for w in data["warnings"]), data["warnings"]
    assert {row["customer"] for row in data["rows"]} <= {"Acme", "Bolt", "Dyna", "Echo"}, "row scope leaked"
    assert data["views"] == ["table", "chart"] and data["export"] is True
    assert data["checks"] and data["checks"][0]["key"] == "amount" and data["checks"][0]["level"] == "critical"

    # The admin role is exempt from the branch scope; a user without the attribute is refused.
    search(workspace, "show orders", admin)
    assert ":s0" not in SQL_SEEN[-1][0]
    assert search(workspace, "show orders", token(workspace, ["staff"])).status_code == 403

    blocked = search(workspace, "show salary of staff", north).json()
    assert blocked["action"] == "message" and blocked["planner"] == "validation" and "salary" in blocked["answer"]

    required = search(workspace, "show stock", north).json()
    assert required["action"] == "message" and required["answer"] == "Name an item, e.g. stock of bolts."

    warned = search(workspace, "show orders with status unpaid", north).json()
    assert warned["action"] == "results" and any("“unpaid”" in w for w in warned["warnings"]), warned["warnings"]
    assert PLAN_CALLS[-1]["strict"] is False

    client.put(f"/api/workspaces/{workspace}/rules", json={**RULES, "completeness": "block"}, headers=admin)
    refused = search(workspace, "show orders with status unpaid", north).json()
    assert refused["action"] == "message" and "“unpaid”" in refused["answer"], refused
    assert PLAN_CALLS[-1]["strict"] is True


def test_documents_teach_terms():
    workspace, admin = setup_workspace()
    url = f"/api/workspaces/{workspace}/documents"
    empty = client.post(url, json={"name": "notes.txt", "content": "nothing useful here"}, headers=admin)
    assert empty.status_code == 422
    doc = client.post(url, headers=admin, json={"name": "glossary.md", "content": (
        "# Finance glossary\n\n- **AR**: accounts receivable, money customers still owe; see orders.amount. "
        "Also called receivables, debtors.\n- Stock on hand = quantity in the stock table\n")}).json()
    assert doc["term_count"] == 2, doc
    ar = next(t for t in doc["terms"] if t["term"] == "AR")
    assert (ar["table"], ar["column"], ar["linked"]) == ("orders", "amount", True), ar
    assert ar["synonyms"] == ["receivables", "debtors"], ar["synonyms"]
    on_hand = next(t for t in doc["terms"] if t["term"] == "Stock on hand")
    assert on_hand["table"] == "stock" and on_hand["column"] == "", on_hand

    matched = client.post(f"/api/workspaces/{workspace}/glossary/test", json={"question": "total debtors by branch"},
                          headers=admin).json()["terms"]
    assert [t["term"] for t in matched] == ["AR"] and matched[0]["matched"] == "debtors"

    data = search(workspace, "show AR", admin).json()

    assert PLAN_CALLS[-1]["glossary"][0]["table"] == "orders"
    assert data["terms"] == [{"term": "AR", "meaning": ar["meaning"]}]

    listed = client.get(url, headers=admin).json()
    assert len(listed) == 1 and client.delete(f"{url}/{listed[0]['id']}", headers=admin).status_code == 200
    assert client.get(url, headers=admin).json() == []


def test_document_formats():
    sources = [{"id": 1, "tables": SCHEMA}]
    csv_terms = knowledge.extract_terms("terms.csv", "Term,Definition,Table,Column,Synonyms\n"
                                        "Debtor,A customer who owes money,orders,customer,owing customer;client\n", sources)
    assert csv_terms[0]["synonyms"] == ["owing customer", "client"] and csv_terms[0]["column"] == "customer"
    table_terms = knowledge.extract_terms("terms.md", "| Term | Meaning |\n|---|---|\n| Backorder | Item with qty 0 in stock |\n", sources)
    assert table_terms[0]["term"] == "Backorder" and table_terms[0]["table"] == "stock"
    heading_terms = knowledge.extract_terms("notes.md", "## Net sales\nSales after returns, from the orders table.\n", sources)
    assert heading_terms[0]["term"] == "Net sales" and heading_terms[0]["table"] == "orders"
    json_terms = knowledge.extract_terms("terms.json", '{"VIP": "A customer with orders over 1000"}', sources)
    assert json_terms[0]["term"] == "VIP" and json_terms[0]["table"] == "orders"


def test_planner_changes():
    source = {"id": 1, "kind": "mysql", "name": "ERP", "tables": SCHEMA}
    # Row scopes are AND-ed, bound, and refused when the table lacks the column.
    compiled = ai.compile_plan({"source_id": 1, "table": "orders", "columns": ["customer"],
                                "filters": [{"column": "status", "op": "=", "value": "paid"},
                                            {"column": "status", "op": "=", "value": "unpaid"}]}, [source],
                               [("branch", "North")])
    assert "WHERE (((UPPER(status) = :p0) OR (UPPER(status) = :p1))) AND branch = :s0" in compiled["query"], compiled["query"]
    assert ai.compile_plan({"source_id": 1, "table": "stock", "columns": ["item"]}, [source], [("branch", "x")]) is None
    # The compiler reports which filters it applied (a word on a number column is skipped).
    skipped = ai.compile_plan({"source_id": 1, "table": "orders", "columns": ["customer"],
                               "filters": [{"column": "amount", "op": "=", "value": "unpaid"}]}, [source])
    assert skipped["applied_filters"] == []
    # Condition values: no filler words, no "top 5" counts.
    assert ai.condition_values("top 5 orders placed by Acme", ["5", "placed", "Acme"]) == ["Acme"]
    # Strict grammar: one required slot per value, columns of a fitting type, operator from the wording.
    offered = ai._offered_tables("orders above 500 in 2025", [source], set())
    values = ai.condition_values("orders above 500 in 2025", ai._filter_values("orders above 500 in 2025", offered))
    intent = ai._intent("orders above 500 in 2025")
    schema = ai._strict_schema(ai._plan_schema(offered, ai._schema_index([source]), [], values, intent),
                               ai._schema_index([source]), values, "orders above 500 in 2025")
    option = next(o for o in schema.get("anyOf", [schema]) if o["properties"]["table"]["const"] == "orders")
    slots = option["properties"]["filters"]["prefixItems"]
    assert [s["properties"]["value"]["const"] for s in slots] == values == ["500", "2025"], values
    assert option["properties"]["filters"]["minItems"] == 2
    by_value = {s["properties"]["value"]["const"]: s["properties"] for s in slots}
    assert by_value["2025"]["column"]["enum"] == ["order_date"] and by_value["2025"]["op"]["enum"] == ["="]
    assert by_value["500"]["op"]["enum"] == [">"]
    assert ai._value_operators("orders since 2024 not from Acme", "2024") == [">="]
    assert ai._value_operators("orders from Acme", "Acme") == ["=", "contains"]
    assert ai._value_operators("customers except North", "North") == ["!="]
    assert ai._value_operators("items with 10 or more units", "10") == [">="]
    assert "amount" in by_value["500"]["column"]["enum"] and "id" not in by_value["500"]["column"]["enum"]


def test_glossary_reaches_prompt():
    captured = {}

    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return {"response": '{"source_id":1,"table":"orders","group_by":"","total":"","columns":["customer"],'
                                            '"filters":[],"order_by":"","descending":false}'}

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, json): captured.update(json); return FakeResponse()

    real = ai.httpx.AsyncClient
    ai.httpx.AsyncClient = FakeClient
    try:
        glossary = [{"term": "AR", "meaning": "accounts receivable", "table": "orders", "column": "amount", "source_id": 1}]
        result = asyncio.run(ai.plan("show AR for Acme", [{"id": 1, "kind": "mysql", "name": "ERP", "tables": SCHEMA}],
                                     glossary=glossary, strict=True))
    finally:
        ai.httpx.AsyncClient = real
    prompt = captured["prompt"]
    assert "Business terms used in the question:\n- AR: accounts receivable (see orders.amount)\nSources: " in prompt
    assert "give each value the column it belongs to" in prompt
    assert result["recognized_values"] == ["Acme"] and result["applied_filters"] == []


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} checks passed")
