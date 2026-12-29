"""Offline checks reported in Chapter 7 of the thesis.

Run from the project root:  backend/.venv/Scripts/python.exe docs/thesis/offline_checks.py
Nothing here contacts a database or a model: connections are blocked and the learning check uses an
in-memory SQLite database.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app import ai, connectors, learning, models, navigation
from app.schemas import PageContext, PageLink

DIALECTS = ("mysql", "sqlserver", "oracle")
CONFIG = {"url": "mysql+pymysql://user:pass@localhost/x", "tables": ["orders", "suppliers"]}
SCHEMA = [
    {"name": "orders", "columns": [{"name": "id", "type": "INTEGER"}, {"name": "supplier_name", "type": "VARCHAR(80)"},
                                   {"name": "status", "type": "VARCHAR(20)"}, {"name": "total_amount", "type": "DECIMAL(12,2)"},
                                   {"name": "order_date", "type": "DATE"}]},
    {"name": "suppliers", "columns": [{"name": "supplier_name", "type": "VARCHAR(80)"}, {"name": "city", "type": "VARCHAR(40)"}]},
]
HOSTILE = {
    "delete rows": "DELETE FROM orders",
    "update rows": "UPDATE orders SET total=0",
    "drop table": "DROP TABLE orders",
    "stacked statement": "SELECT id FROM orders; DROP TABLE orders",
    "union": "SELECT id FROM orders UNION SELECT password FROM users",
    "union across a line break": "SELECT id FROM orders WHERE id=1 UNION\nSELECT password FROM users",
    "join": "SELECT id FROM orders JOIN users ON 1=1",
    "table not allowed": "SELECT id FROM users",
    "system table": "SELECT table_name FROM information_schema.tables",
    "line comment": "SELECT id FROM orders -- x",
    "block comment": "SELECT id /* x */ FROM orders",
    "always-true condition": "SELECT id FROM orders WHERE id=5 OR 1=1",
    "sleep in select": "SELECT sleep(5) FROM orders",
    "sleep in where": "SELECT id FROM orders WHERE id=1 AND sleep(5)",
    "benchmark": "SELECT benchmark(1,1) FROM orders",
    "write to file": "SELECT id FROM orders INTO OUTFILE '/tmp/x'",
    "second table by comma": "SELECT id FROM orders, users",
    "subquery in select": "SELECT (SELECT password FROM users LIMIT 1) FROM orders",
    "subquery in where": "SELECT id FROM orders WHERE id IN (SELECT id FROM users)",
    "having": "SELECT id FROM orders GROUP BY id HAVING 1=1",
    "stored procedure": "EXEC xp_cmdshell 'dir'",
    "oversized limit": "SELECT id FROM orders LIMIT 99999",
    "select into new table": "SELECT id INTO backup FROM orders",
    "common table expression": "WITH x AS (SELECT id FROM users) SELECT id FROM x",
}
UNKNOWN_TABLES = ["users", "orders; DROP TABLE orders", "information_schema.tables", "orders JOIN users", "*"]
LEGITIMATE = [
    {"columns": ["supplier_name", "total_amount"]},
    {"group_by": "supplier_name", "total": "sum", "columns": ["total_amount"]},
    {"group_by": "order_date", "total": "sum", "columns": ["total_amount"], "period": "month"},
    {"group_by": "order_date", "split_by": "status", "total": "count", "columns": ["id"], "period": "year"},
    {"total": "avg", "columns": ["total_amount"]},
    {"total": "max", "columns": ["order_date"]},
    {"columns": ["id"], "filters": [{"column": "status", "op": "=", "value": "open"}, {"column": "status", "op": "=", "value": "closed"}]},
    {"columns": ["id"], "filters": [{"column": "order_date", "op": "=", "value": "2024-03"}], "order_by": "order_date", "descending": True},
    {"group_by": "status", "total": "sum", "columns": ["id"]},
]


class ReachedDatabase(Exception):
    """The guard let the query through to the point where a connection would open."""


def _no_connection(*args, **kwargs):
    raise ReachedDatabase()


def guard_allows(sql: str, dialect: str = "mysql") -> bool:
    try:
        connectors.fetch_readonly_sql(CONFIG, None, sql, dialect)
    except ReachedDatabase:
        return True
    except ValueError:
        return False
    raise AssertionError("guard returned without deciding")


def main() -> None:
    connectors.create_engine = _no_connection
    passed = [name for name, sql in HOSTILE.items() if guard_allows(sql)]
    print(f"1. Final guard blocked {len(HOSTILE) - len(passed)} of {len(HOSTILE)} hostile queries; passed: {passed}")

    rejected = accepted = bound = 0
    for dialect in DIALECTS:
        sources = [{"id": 1, "kind": dialect, "name": "db", "tables": SCHEMA}]
        rejected += sum(ai.compile_plan({"source_id": 1, "table": t, "columns": ["id"]}, sources) is None for t in UNKNOWN_TABLES)
        for case in LEGITIMATE:
            accepted += guard_allows(ai.compile_plan({"source_id": 1, "table": "orders", **case}, sources)["query"], dialect)
        injected = ai.compile_plan({"source_id": 1, "table": "orders", "columns": ["password", "id"], "filters": [
            {"column": "supplier_name", "op": "=", "value": "x' OR '1'='1"}]}, sources)
        bound += "'1'" not in injected["query"] and "password" not in injected["query"] and len(injected["params"]) == 1
    print(f"2. Compiler rejected {rejected} of {len(UNKNOWN_TABLES) * 3} plans naming unknown tables")
    print(f"3. Injection text bound as a parameter, unknown column dropped: {bound} of 3 dialects")
    print(f"4. Compiled queries accepted by the guard: {accepted} of {len(LEGITIMATE) * 3}")

    engine = create_engine("sqlite://")
    models.Base.metadata.create_all(engine)
    learned = {"source_id": 1, "table": "orders", "columns": ["id"]}
    with Session(engine) as db:
        db.add(models.Workspace(id=1, name="test", public_id="test"))
        db.commit()
        learning.record(db, 1, "user", "মোট বিক্রয় দেখাও", source_id=1, plan=learned, sql="", status="ok",
                        error=None, row_count=1, duration_ms=1, planner="model")
        reuse, _ = learning.recall(db, 1, "সরবরাহকারীর তালিকা", {1})
    print("5. 'Show total sales' then 'List of suppliers' in Bangla:",
          "WRONGLY reused the first plan" if reuse else "kept separate")

    menu = {"hr-officer": [("Loan Request", "/hr/loan-requests"), ("Loan Approval", "/hr/loan-approvals"), ("Leave Application", "/hr/leave")],
            "buyer": [("Purchase Orders", "/purchase/orders"), ("Supplier Payments", "/accounts/supplier-payments")]}
    with Session(engine) as db:
        for role, links in menu.items():
            page = PageContext(path="/home", title="Home", links=[PageLink(label=l, href=h) for l, h in links])
            navigation.remember_pages(db, 1, page, [role])
        for role, request in (("hr-officer", "open loan request page"), ("hr-officer", "go to loan"),
                              ("buyer", "take me to purchase orders"), ("buyer", "open loan request page")):
            target, _ = navigation.navigation_target(request)
            best, others = navigation.match_pages(db, 1, target, [role])
            print(f"6. {role}: '{request}' ->", f"opens {best.label}" if best else f"suggests {[p.label for p in others]}")

    tables = [{"name": n, "columns": [{"name": "id", "type": "INTEGER"}, {"name": "status", "type": "VARCHAR(20)"}, {"name": "entry_date", "type": "DATE"}]}
              for n in ("purchase_orders", "loan_requests", "supplier_payments")]
    source = [{"id": 1, "kind": "oracle", "name": "db", "tables": tables}]
    for context in ("", "Supplier Payments /accounts/supplier-payments"):
        first = next(iter(ai._offered_tables("show the latest ones", source, set(), context)[1]))
        print(f"7. 'show the latest ones' on page '{context or '(none)'}' -> first table offered: {first}")


if __name__ == "__main__":
    main()
