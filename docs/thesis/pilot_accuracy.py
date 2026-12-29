"""Pilot accuracy study reported in Chapter 7 of the thesis.

Compares two ways of using the same local model on a synthetic legacy ERP database:
  plugin  QueryPilot's own planner (wording rules + grammar-limited plan + compiled SQL)
  direct  the model writes SQLite SQL itself, given the same candidate tables plus column types
and adds a few Bangla questions ("bangla") for the plug-in only.

Run from the project root with Ollama running:
  backend/.venv/Scripts/python.exe docs/thesis/pilot_accuracy.py            (full run)
  backend/.venv/Scripts/python.exe docs/thesis/pilot_accuracy.py --check    (no model: validates the test data)
Questions and correct queries were fixed before the first model run. Results: docs/thesis/pilot_results.json
"""
import asyncio
import itertools
import json
import random
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
import httpx
from app import ai
from app.config import settings

TODAY = date(2026, 12, 15)
TABLES = {
    "suppliers": "id INTEGER, supplier_name VARCHAR(80), city VARCHAR(40), country VARCHAR(40), status VARCHAR(20), credit_days INTEGER",
    "purchase_orders": "id INTEGER, po_no VARCHAR(20), supplier_id INTEGER, business_unit VARCHAR(40), order_date DATE, status VARCHAR(20), total_amount DECIMAL(14,2)",
    "supplier_payments": "id INTEGER, voucher_no VARCHAR(20), supplier_name VARCHAR(80), payment_date DATE, payment_mode VARCHAR(20), amount DECIMAL(14,2), status VARCHAR(20)",
    "customers": "id INTEGER, customer_name VARCHAR(80), region VARCHAR(40), credit_limit DECIMAL(14,2), status VARCHAR(20)",
    "sales_orders": "id INTEGER, so_no VARCHAR(20), customer_id INTEGER, customer_name VARCHAR(80), region VARCHAR(40), order_date DATE, status VARCHAR(20), total_amount DECIMAL(14,2)",
    "sales_invoices": "id INTEGER, invoice_no VARCHAR(20), customer_name VARCHAR(80), invoice_date DATE, due_date DATE, net_amount DECIMAL(14,2), paid_amount DECIMAL(14,2), status VARCHAR(20)",
    "items": "id INTEGER, item_code VARCHAR(20), item_name VARCHAR(80), category VARCHAR(40), unit_price DECIMAL(12,2), reorder_level INTEGER",
    "stock_balance": "id INTEGER, item_code VARCHAR(20), item_name VARCHAR(80), warehouse VARCHAR(40), balance_qty INTEGER, last_receipt_date DATE",
    "employees": "id INTEGER, emp_code VARCHAR(20), emp_name VARCHAR(80), department VARCHAR(40), designation VARCHAR(40), joining_date DATE, basic_salary DECIMAL(12,2), status VARCHAR(20)",
    "loan_requests": "id INTEGER, request_no VARCHAR(20), emp_name VARCHAR(80), department VARCHAR(40), request_date DATE, loan_amount DECIMAL(12,2), status VARCHAR(20)",
    "leave_applications": "id INTEGER, emp_name VARCHAR(80), department VARCHAR(40), leave_type VARCHAR(30), from_date DATE, days INTEGER, status VARCHAR(20)",
    "machine_downtime": "id INTEGER, machine_name VARCHAR(40), section VARCHAR(40), downtime_date DATE, minutes INTEGER, reason VARCHAR(40)",
}
# (id, type, question, scoring, correct SQLite query). Scoring: rows = same records; latest = same first
# records in order; value = same values, extra columns allowed; best = first row holds the correct value.
QUESTIONS = [
    ("L1", "List", "Which loan requests are still pending?", "rows", "SELECT id FROM loan_requests WHERE status='Pending'"),
    ("L2", "List", "List suppliers in Dhaka", "rows", "SELECT id FROM suppliers WHERE city='Dhaka'"),
    ("L3", "List", "Show employees in the Production department", "rows", "SELECT id FROM employees WHERE department='Production'"),
    ("L4", "List", "purchase orders above 900000", "rows", "SELECT id FROM purchase_orders WHERE total_amount > 900000"),
    ("L5", "List", "Show me the latest supplier payments", "latest", "SELECT id FROM supplier_payments ORDER BY payment_date DESC LIMIT 10"),
    ("L6", "List", "stock items with balance below 50", "rows", "SELECT id FROM stock_balance WHERE balance_qty < 50"),
    ("T1", "Total", "How many employees are active?", "value", "SELECT COUNT(*) FROM employees WHERE status='Active'"),
    ("T2", "Total", "What was our total sales order amount in 2025?", "value", "SELECT SUM(total_amount) FROM sales_orders WHERE order_date LIKE '2025%'"),
    ("T3", "Total", "average loan amount", "value", "SELECT AVG(loan_amount) FROM loan_requests"),
    ("T4", "Total", "How many leave applications are approved?", "value", "SELECT COUNT(*) FROM leave_applications WHERE status='Approved'"),
    ("T5", "Total", "What is the highest purchase order amount?", "best", "SELECT MAX(total_amount) FROM purchase_orders"),
    ("T6", "Total", "total machine downtime minutes in 2026", "value", "SELECT SUM(minutes) FROM machine_downtime WHERE downtime_date LIKE '2026%'"),
    ("G1", "Group", "total sales order amount by region", "value", "SELECT region, SUM(total_amount) FROM sales_orders GROUP BY region"),
    ("G2", "Group", "How many employees does each department have?", "value", "SELECT department, COUNT(*) FROM employees GROUP BY department"),
    ("G3", "Group", "total supplier payment amount by payment mode", "value", "SELECT payment_mode, SUM(amount) FROM supplier_payments GROUP BY payment_mode"),
    ("G4", "Group", "What are the total downtime minutes for each reason?", "value", "SELECT reason, SUM(minutes) FROM machine_downtime GROUP BY reason"),
    ("G5", "Group", "average basic salary by designation", "value", "SELECT designation, AVG(basic_salary) FROM employees GROUP BY designation"),
    ("G6", "Group", "count of purchase orders by status", "value", "SELECT status, COUNT(*) FROM purchase_orders GROUP BY status"),
    ("P1", "Trend", "monthly sales order amount in 2025", "value", "SELECT substr(order_date,1,7), SUM(total_amount) FROM sales_orders WHERE order_date LIKE '2025%' GROUP BY 1"),
    ("P2", "Trend", "yearly total of supplier payments", "value", "SELECT substr(payment_date,1,4), SUM(amount) FROM supplier_payments GROUP BY 1"),
    ("P3", "Trend", "purchase order amount by month for 2026", "value", "SELECT substr(order_date,1,7), SUM(total_amount) FROM purchase_orders WHERE order_date LIKE '2026%' GROUP BY 1"),
    ("P4", "Trend", "daily machine downtime minutes in 2026-11", "value", "SELECT downtime_date, SUM(minutes) FROM machine_downtime WHERE downtime_date LIKE '2026-11%' GROUP BY 1"),
    ("P5", "Trend", "monthly number of loan requests in 2026", "value", "SELECT substr(request_date,1,7), COUNT(*) FROM loan_requests WHERE request_date LIKE '2026%' GROUP BY 1"),
    ("C1", "Comparison", "compare sales order amount 2024 vs 2025", "value", "SELECT substr(order_date,1,4), SUM(total_amount) FROM sales_orders WHERE substr(order_date,1,4) IN ('2024','2025') GROUP BY 1"),
    ("C2", "Comparison", "compare total supplier payment amount of Cash vs Cheque", "value", "SELECT payment_mode, SUM(amount) FROM supplier_payments WHERE payment_mode IN ('Cash','Cheque') GROUP BY 1"),
    ("C3", "Comparison", "total sales order amount by region and status", "value", "SELECT region, status, SUM(total_amount) FROM sales_orders GROUP BY 1, 2"),
    ("B1", "Beyond design", "total purchase order amount by supplier name", "value", "SELECT s.supplier_name, SUM(p.total_amount) FROM purchase_orders p JOIN suppliers s ON s.id=p.supplier_id GROUP BY 1"),
    ("B2", "Beyond design", "Which customers have no sales orders?", "rows", "SELECT id FROM customers WHERE id NOT IN (SELECT customer_id FROM sales_orders)"),
    ("B3", "Beyond design", "What percentage of loan requests are approved?", "value", "SELECT 100.0*SUM(status='Approved')/COUNT(*) FROM loan_requests"),
    ("B4", "Beyond design", "purchase orders placed last month", "rows", "SELECT id FROM purchase_orders WHERE order_date LIKE '2026-11%'"),
]
BANGLA = [("L1", "কোন ঋণের আবেদনগুলো এখনো অপেক্ষমাণ?"), ("T1", "কতজন কর্মচারী সক্রিয় আছেন?"),
          ("T3", "গড় ঋণের পরিমাণ কত?"), ("G2", "প্রতিটি বিভাগে কতজন কর্মচারী আছেন?")]


def build_database() -> sqlite3.Connection:
    """Invented data from a fixed seed; no real organisation's records are used."""
    rng = random.Random(2026)
    db = sqlite3.connect(":memory:")
    db.create_function("DATE_FORMAT", 2, lambda value, fmt: None if value is None else
                       datetime.strptime(value[:10], "%Y-%m-%d").strftime(fmt))
    for name, columns in TABLES.items():
        db.execute(f"CREATE TABLE {name} ({columns})")
    start = date(2023, 1, 1)
    day = lambda: (start + timedelta(days=rng.randrange((date(2026, 12, 1) - start).days))).isoformat()
    money = lambda low, high: round(rng.uniform(low, high), 2)
    put = lambda table, rows: db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
    cities = ["Dhaka", "Chattogram", "Khulna", "Singapore", "Guangzhou", "Mumbai"]
    regions = ["North", "South", "East", "West"]
    departments = ["Production", "Accounts", "HR", "Stores", "Sales", "Maintenance"]
    suppliers = [(i, f"Supplier {i:02d} Trading", rng.choice(cities), rng.choice(["Bangladesh", "China", "India", "Singapore"]),
                  rng.choice(["Active", "Active", "Blocked"]), rng.choice([15, 30, 45, 60])) for i in range(1, 41)]
    put("suppliers", suppliers)
    put("purchase_orders", [(i, f"PO-{i:05d}", rng.randrange(1, 41), rng.choice(["Yarn", "Fabric", "Garments"]), day(),
                             rng.choice(["Open", "Approved", "Closed", "Cancelled"]), money(5000, 1000000)) for i in range(1, 601)])
    payments = [(i, f"PV-{i:05d}", rng.choice(suppliers)[1], day(), rng.choice(["Cash", "Cheque", "Bank Transfer"]),
                 money(1000, 400000), rng.choice(["Posted", "Draft"])) for i in range(1, 501)]
    for k in range(12):  # distinct most recent dates, so "latest" has one correct order
        payments[k] = payments[k][:3] + ((date(2026, 12, 14) - timedelta(days=k)).isoformat(),) + payments[k][4:]
    put("supplier_payments", payments)
    customers = [(i, f"Customer {i:02d} Ltd", rng.choice(regions), money(50000, 900000), rng.choice(["Active", "Inactive"])) for i in range(1, 51)]
    put("customers", customers)
    buyers = customers[:43]  # the last seven customers never order
    sales = []
    for i in range(1, 801):
        c = rng.choice(buyers)
        sales.append((i, f"SO-{i:05d}", c[0], c[1], c[2], day(), rng.choice(["Open", "Shipped", "Cancelled"]), money(2000, 300000)))
    put("sales_orders", sales)
    put("sales_invoices", [(i, f"INV-{i:05d}", s[3], s[5], s[5], s[7], round(s[7] * rng.choice([0, 0.5, 1]), 2), rng.choice(["Paid", "Unpaid"]))
                           for i, s in enumerate(sales[:500], 1)])
    items = [(i, f"ITM{i:03d}", f"Item {i:03d}", rng.choice(["Yarn", "Dyes", "Spares", "Packing"]), money(10, 5000), rng.choice([20, 50, 100])) for i in range(1, 81)]
    put("items", items)
    put("stock_balance", [(i, it[1], it[2], rng.choice(["Main", "Dyeing", "Finishing"]), rng.randrange(0, 600), day()) for i, it in enumerate(items, 1)])
    employees = [(i, f"E{i:04d}", f"Employee {i:03d}", rng.choice(departments), rng.choice(["Manager", "Officer", "Operator", "Helper"]), day(),
                  money(12000, 120000), rng.choice(["Active", "Active", "Active", "Resigned"])) for i in range(1, 241)]
    put("employees", employees)
    staff = lambda: rng.choice(employees)
    loans = []
    for i in range(1, 181):
        e = staff()
        loans.append((i, f"LR-{i:04d}", e[2], e[3], day(), money(5000, 200000), rng.choice(["Pending", "Approved", "Rejected"])))
    put("loan_requests", loans)
    leaves = []
    for i in range(1, 401):
        e = staff()
        leaves.append((i, e[2], e[3], rng.choice(["Casual", "Sick", "Annual"]), day(), rng.randrange(1, 15), rng.choice(["Pending", "Approved", "Rejected"])))
    put("leave_applications", leaves)
    put("machine_downtime", [(i, f"Loom {rng.randrange(1, 25):02d}", rng.choice(["Weaving", "Dyeing", "Finishing"]), day(), rng.randrange(5, 240),
                              rng.choice(["Breakdown", "Power", "Maintenance", "No operator"])) for i in range(1, 901)])
    return db


def source() -> dict:
    schema = [{"name": name, "columns": [{"name": c.strip().split(" ", 1)[0], "type": c.strip().split(" ", 1)[1]}
                                         for c in re.split(r",\s(?=[a-z])", columns)]} for name, columns in TABLES.items()]
    return {"id": 1, "kind": "mysql", "name": "ERP", "tables": schema}


def run(db, sql: str, params: dict | None = None) -> list[tuple]:
    values = {k: v.date().isoformat() if isinstance(v, datetime) else v for k, v in (params or {}).items()}
    return db.execute(sql, values).fetchall()


def _cell(value):
    if isinstance(value, (int, float)):
        return round(float(value), 1)
    return str(value).strip().lower()


def _same_values(found: list[tuple], correct: list[tuple]) -> bool:
    """Same rows in any order; the answer may carry extra columns."""
    if len(found) != len(correct) or not found:
        return False
    width = len(correct[0])
    target = sorted(tuple(map(_cell, row)) for row in correct)
    return any(sorted(tuple(_cell(row[i]) for i in pick) for row in found) == target
               for pick in itertools.permutations(range(min(len(found[0]), 8)), width))


def score(db, scoring: str, correct_sql: str, sql: str, params: dict | None = None) -> bool:
    correct = run(db, correct_sql)
    if scoring in ("rows", "latest"):
        if re.search(r"\bgroup\s+by\b|\b(count|sum|avg|max|min)\s*\(", sql.split(" FROM ")[0] if " FROM " in sql else sql, re.I):
            return False
        # Compare which records come back, whatever columns were chosen for display.
        alias = re.search(r"\bfrom\s+[`\"]?(\w+)[`\"]?(?:\s+(?:as\s+)?(?!where|order|limit|join|left|inner|group)(\w+))?", sql, re.I)
        prefix = f"{alias.group(2)}." if alias and alias.group(2) else (f"{alias.group(1)}." if alias else "")
        ids = run(db, re.sub(r"(?is)^\s*select\s+(distinct\s+)?.*?\sfrom\s", lambda m: f"SELECT {prefix}id FROM ", sql, count=1), params)
        if scoring == "rows":
            return sorted(set(ids)) == sorted(set(correct))
        k = min(10, len(ids))
        return k >= 3 and ids[:k] == correct[:k]
    found = run(db, sql, params)
    if scoring == "best":
        return bool(found) and _cell(correct[0][0]) in [_cell(v) for v in found[0]]
    return _same_values(found, correct)


async def direct_sql(question: str, src: dict) -> str:
    offered = ai._offered_tables(question, [src], set())[1]
    tables = "\n".join(f"{name}({TABLES[name]})" for name in offered)
    prompt = (f"Write one SQLite SELECT statement that answers the question. Reply with the SQL only, no explanation. "
              f"Today is {TODAY.isoformat()}. Dates are stored as YYYY-MM-DD.\nTables:\n{tables}\nQuestion: {question}\nSQL:")
    async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
        response = await client.post(f"{settings.ollama_base_url}/api/generate", json={
            "model": settings.ollama_model, "prompt": prompt, "stream": False, "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 250}})
        response.raise_for_status()
    text = response.json()["response"]
    fenced = re.search(r"```(?:sqlite|sql)?\s*(.*?)```", text, re.S | re.I)
    return (fenced.group(1) if fenced else text).strip().rstrip(";").strip()


async def ask(db, src: dict, arm: str, item: tuple, question: str) -> dict:
    qid, kind, _, scoring, correct_sql = item
    started, error, sql, params = time.perf_counter(), None, "", {}
    try:
        if arm == "direct":
            sql = await direct_sql(question, src)
        else:
            plan = await ai.plan(question, [src])
            sql, params, error = plan.get("query", ""), plan.get("params") or {}, plan.get("planner_error")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    seconds = round(time.perf_counter() - started, 1)
    correct = ran = False
    if sql and not error:
        try:
            run(db, sql, params)
            ran = True
            correct = score(db, scoring, correct_sql, sql, params)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
    return {"arm": arm, "id": qid, "type": kind, "question": question, "correct": correct, "ran": ran, "seconds": seconds,
            "sql": sql, "params": {k: str(v) for k, v in params.items()}, "error": error}


async def main() -> None:
    db, src = build_database(), source()
    for item in QUESTIONS:
        answer = run(db, item[4])
        assert answer and score(db, item[3], item[4], item[4]), f"correct query for {item[0]} does not score itself"
        assert item[3] != "rows" or len(answer) <= 100, f"{item[0]} exceeds the 100-row listing limit"
    print(f"{len(QUESTIONS)} questions validated; model {settings.ollama_model}", flush=True)
    if "--check" in sys.argv:
        return
    await ask(db, src, "plugin", QUESTIONS[0], "show suppliers")  # load the model before timing
    results, out = [], HERE / "pilot_results.json"
    by_id = {item[0]: item for item in QUESTIONS}
    jobs = [(arm, item, item[2]) for item in QUESTIONS for arm in ("plugin", "direct")]
    jobs += [("bangla", by_id[qid], question) for qid, question in BANGLA]
    for arm, item, question in jobs:
        result = await ask(db, src, arm, item, question)
        results.append(result)
        out.write_text(json.dumps({"model": settings.ollama_model, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(arm, result["id"], "OK" if result["correct"] else "WRONG" if result["ran"] else "FAILED", result["seconds"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
