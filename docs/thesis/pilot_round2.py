"""Second round of the pilot (thesis, Section 7.4): a corrected planner, tested on new questions.

Round 1 showed that the model often leaves "filters" empty, so conditions in the question are ignored.
"revised" keeps QueryPilot's planner but changes three things, without editing the product:
  1. every value found in the question must be used in a filter (each gets its own slot in the grammar);
  2. the wording decides the comparison ("above" is >, "below" is <, otherwise equals or contains);
  3. a value may only be matched with columns of a fitting type (years with dates, words with text).
Common English filler words are also no longer treated as values.

The new questions, their correct queries and this correction were fixed before this script's first run.
  backend/.venv/Scripts/python.exe docs/thesis/pilot_round2.py [--check]      Results: pilot_results_round2.json
"""
import asyncio
import json
import re
import sys

import pilot_accuracy as P
from app import ai
from app.config import settings

NEW_QUESTIONS = [
    ("L7", "List", "Show rejected leave applications from the HR department", "rows", "SELECT id FROM leave_applications WHERE status='Rejected' AND department='HR'"),
    ("L8", "List", "customers in the West region", "rows", "SELECT id FROM customers WHERE region='West'"),
    ("L9", "List", "Which suppliers are blocked?", "rows", "SELECT id FROM suppliers WHERE status='Blocked'"),
    ("L10", "List", "loan requests over 190000", "rows", "SELECT id FROM loan_requests WHERE loan_amount > 190000"),
    ("L11", "List", "List the newest supplier payments", "latest", "SELECT id FROM supplier_payments ORDER BY payment_date DESC LIMIT 10"),
    ("L12", "List", "items in the Dyes category", "rows", "SELECT id FROM items WHERE category='Dyes'"),
    ("T7", "Total", "How many purchase orders are still open?", "value", "SELECT COUNT(*) FROM purchase_orders WHERE status='Open'"),
    ("T8", "Total", "total supplier payments made in cash", "value", "SELECT SUM(amount) FROM supplier_payments WHERE payment_mode='Cash'"),
    ("T9", "Total", "What is the average credit limit of our customers?", "value", "SELECT AVG(credit_limit) FROM customers"),
    ("T10", "Total", "number of sales invoices that are unpaid", "value", "SELECT COUNT(*) FROM sales_invoices WHERE status='Unpaid'"),
    ("T11", "Total", "maximum basic salary in the Stores department", "value", "SELECT MAX(basic_salary) FROM employees WHERE department='Stores'"),
    ("T12", "Total", "total leave days in 2025", "value", "SELECT SUM(days) FROM leave_applications WHERE from_date LIKE '2025%'"),
    ("G7", "Group", "How many suppliers do we have in each city?", "value", "SELECT city, COUNT(*) FROM suppliers GROUP BY city"),
    ("G8", "Group", "total loan amount by department", "value", "SELECT department, SUM(loan_amount) FROM loan_requests GROUP BY department"),
    ("G9", "Group", "average unit price by category", "value", "SELECT category, AVG(unit_price) FROM items GROUP BY category"),
    ("G10", "Group", "total balance quantity by warehouse", "value", "SELECT warehouse, SUM(balance_qty) FROM stock_balance GROUP BY warehouse"),
    ("G11", "Group", "number of leave applications by leave type", "value", "SELECT leave_type, COUNT(*) FROM leave_applications GROUP BY leave_type"),
    ("G12", "Group", "sum of downtime minutes by section", "value", "SELECT section, SUM(minutes) FROM machine_downtime GROUP BY section"),
    ("P6", "Trend", "monthly supplier payment amount in 2024", "value", "SELECT substr(payment_date,1,7), SUM(amount) FROM supplier_payments WHERE payment_date LIKE '2024%' GROUP BY 1"),
    ("P7", "Trend", "yearly number of purchase orders", "value", "SELECT substr(order_date,1,4), COUNT(*) FROM purchase_orders GROUP BY 1"),
    ("P8", "Trend", "sales invoice net amount by month for 2025", "value", "SELECT substr(invoice_date,1,7), SUM(net_amount) FROM sales_invoices WHERE invoice_date LIKE '2025%' GROUP BY 1"),
    ("P9", "Trend", "monthly leave days in 2026", "value", "SELECT substr(from_date,1,7), SUM(days) FROM leave_applications WHERE from_date LIKE '2026%' GROUP BY 1"),
    ("P10", "Trend", "loan amount per year", "value", "SELECT substr(request_date,1,4), SUM(loan_amount) FROM loan_requests GROUP BY 1"),
    ("C4", "Comparison", "compare purchase order amount 2025 vs 2026", "value", "SELECT substr(order_date,1,4), SUM(total_amount) FROM purchase_orders WHERE substr(order_date,1,4) IN ('2025','2026') GROUP BY 1"),
    ("C5", "Comparison", "compare total sales order amount of North vs South", "value", "SELECT region, SUM(total_amount) FROM sales_orders WHERE region IN ('North','South') GROUP BY 1"),
    ("C6", "Comparison", "number of employees by department and status", "value", "SELECT department, status, COUNT(*) FROM employees GROUP BY 1, 2"),
    ("B5", "Beyond design", "How many purchase orders went to suppliers in Singapore?", "value", "SELECT COUNT(*) FROM purchase_orders p JOIN suppliers s ON s.id=p.supplier_id WHERE s.city='Singapore'"),
    ("B6", "Beyond design", "Which departments have more than 40 employees?", "value", "SELECT department, COUNT(*) FROM employees GROUP BY department HAVING COUNT(*) > 40"),
    ("B7", "Beyond design", "What percentage of sales orders were cancelled?", "value", "SELECT 100.0*SUM(status='Cancelled')/COUNT(*) FROM sales_orders"),
    ("B8", "Beyond design", "supplier payments in the last 30 days", "rows", "SELECT id FROM supplier_payments WHERE payment_date >= '2026-11-15'"),
]
_FILLER = set("""am was were been being be will would should could can may might must shall did done doing had having
still yet already now just also very really actually currently we us you your they them he she it its this these those some such
other another same own which whose whom what while during within without into onto out off up down back again
made make makes taken took take went go going gone come came given gave placed put received sent used using need want
please kindly tell see look looking let like about around near through between among across if then else because so but or nor
here there where when how why percentage percent share ratio""".split())
_MORE = re.compile(r"\b(above|over|exceed(?:s|ing)?|more than|greater than|higher than|after|since)\b", re.I)
_LESS = re.compile(r"\b(below|under|less than|lower than|fewer than|before)\b", re.I)
_NOT = re.compile(r"\b(not|except|excluding|other than)\b", re.I)
_plan_schema, _filter_values, _build_prompt = ai._plan_schema, ai._filter_values, ai._build_prompt
_question = ""


def _revised_values(question, offered):
    return [v for v in _filter_values(question, offered) if v.lower() not in _FILLER]


def _fitting_columns(value: str, columns: list[str], types: dict[str, str]) -> list[str]:
    kinds = {c: ai._kind_of(types.get(c, "")) for c in columns}
    if ai._date_span(value):
        wanted = [c for c in columns if kinds[c] == "date"] or [c for c in columns if kinds[c] == "number"]
    elif re.fullmatch(r"\d[\d.,]*", value):
        wanted = [c for c in columns if kinds[c] == "number" and not ai._is_id(c)]
    else:
        wanted = [c for c in columns if kinds[c] == "text"]
    return wanted or columns


def _revised_schema(offered, index, api_ids, filter_values, intent):
    schema = _plan_schema(offered, index, api_ids, filter_values, intent)
    if not filter_values:
        return schema
    operators = [">"] if _MORE.search(_question) else ["<"] if _LESS.search(_question) else ["!="] if _NOT.search(_question) else ["=", "contains"]
    for option in schema.get("anyOf", [schema]):
        properties = option["properties"]
        if "filters" not in properties:
            continue
        table, columns = properties["table"]["const"], properties["columns"]["items"]["enum"]
        types = index[properties["source_id"]["const"]][table]
        slots = [{"type": "object", "additionalProperties": False, "required": ["column", "op", "value"], "properties": {
                  "column": {"enum": _fitting_columns(value, columns, types)},
                  "op": {"enum": ["="] if ai._date_span(value) and operators == ["=", "contains"] else operators},
                  "value": {"const": value}}} for value in filter_values[:ai._MAX_FILTERS]]
        properties["filters"] = {"type": "array", "prefixItems": slots, "minItems": len(slots), "maxItems": len(slots)}
    return schema


def _revised_prompt(*args):
    return _build_prompt(*args).replace(
        '"filters" restrict rows to values written in the question; use [] when the question names no specific value.',
        '"filters" restrict rows to the values written in the question: give each value the column it belongs to.')


async def ask_revised(db, src, item):
    global _question
    _question = item[2]
    ai._filter_values, ai._plan_schema, ai._build_prompt = _revised_values, _revised_schema, _revised_prompt
    try:
        return {**await P.ask(db, src, "plugin", item, item[2]), "arm": "revised"}
    finally:
        ai._filter_values, ai._plan_schema, ai._build_prompt = _filter_values, _plan_schema, _build_prompt


async def main():
    db, src = P.build_database(), P.source()
    for item in NEW_QUESTIONS:
        answer = P.run(db, item[4])
        assert answer and P.score(db, item[3], item[4], item[4]), f"correct query for {item[0]} does not score itself"
        assert item[3] != "rows" or len(answer) <= 100, f"{item[0]} exceeds the 100-row listing limit"
    print(f"{len(NEW_QUESTIONS)} new questions validated; model {settings.ollama_model}", flush=True)
    if "--check" in sys.argv:
        return
    await P.ask(db, src, "plugin", P.QUESTIONS[0], "show suppliers")  # load the model before timing
    jobs = [("new", item, arm) for item in NEW_QUESTIONS for arm in ("plugin", "direct", "revised")]
    jobs += [("first", item, "revised") for item in P.QUESTIONS]
    results = []
    for group, item, arm in jobs:
        result = await (ask_revised(db, src, item) if arm == "revised" else P.ask(db, src, arm, item, item[2]))
        results.append({**result, "set": group})
        (P.HERE / "pilot_results_round2.json").write_text(json.dumps(
            {"model": settings.ollama_model, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(group, arm, result["id"], "OK" if result["correct"] else "WRONG" if result["ran"] else "FAILED", result["seconds"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
