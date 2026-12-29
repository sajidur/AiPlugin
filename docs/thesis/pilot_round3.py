"""Third round of the pilot, for the journal article: which part of the correction matters, and does it hold for another model?

Part 1, ablation with the configured model, on the 30 questions (both sets) whose correct query has a condition:
  original   the planner as built, asked again to record its raw plans
  prompt     the original plan grammar (filters optional), but the prompt asks for every value to be used
  rules      filters optional; wording decides the operator and values only fit columns of a matching type
  mandatory  every value has its own required slot; any column and any operator allowed, original prompt
Part 2, second model, on the 30 questions of round 2: plugin, direct and revised, exactly as in rounds 1 and 2.
Every plan is stored as the model wrote it, before the compiler, because the compiler skips a filter whose value does
not fit the column type. A missing condition can therefore be traced to the model or to the compiler.
The variants and the second model were chosen before this script's first run. That run was stopped after a few dozen answers
to add the recording of plans and the "original" arm; nothing else was changed, and all results come from the complete second run.
  backend/.venv/Scripts/python.exe docs/thesis/pilot_round3.py [second-model]      Results: pilot_results_round3.json
"""
import asyncio
import json
import sys

import pilot_accuracy as P
import pilot_round2 as R
from app import ai
from app.config import settings

SECOND = sys.argv[1] if len(sys.argv) > 1 else "deepseek-coder:6.7b"
CONDITION = [q for q in P.QUESTIONS + R.NEW_QUESTIONS if " WHERE " in q[4] and not q[0].startswith("B")]


def _operators() -> list[str]:
    return [">"] if R._MORE.search(R._question) else ["<"] if R._LESS.search(R._question) else ["!="] if R._NOT.search(R._question) else ["=", "contains"]


def _rules_schema(offered, index, api_ids, values, intent):
    """The revised limits on column and operator, but the list of filters may still be empty."""
    schema = R._plan_schema(offered, index, api_ids, values, intent)
    for option in schema.get("anyOf", [schema]):
        properties = option["properties"]
        if "filters" in properties:
            columns, types = properties["columns"]["items"]["enum"], index[properties["source_id"]["const"]][properties["table"]["const"]]
            properties["filters"] = {"type": "array", "maxItems": ai._MAX_FILTERS, "items": {"anyOf": [
                {"type": "object", "additionalProperties": False, "required": ["column", "op", "value"], "properties": {
                    "column": {"enum": R._fitting_columns(v, columns, types)},
                    "op": {"enum": ["="] if ai._date_span(v) and _operators() == ["=", "contains"] else _operators()},
                    "value": {"const": v}}} for v in values]}}
    return schema


def _mandatory_schema(offered, index, api_ids, values, intent):
    """One required slot per value, with the original freedom of column and operator."""
    schema = R._plan_schema(offered, index, api_ids, values, intent)
    for option in schema.get("anyOf", [schema]):
        properties = option["properties"]
        if "filters" in properties:
            slots = [{"type": "object", "additionalProperties": False, "required": ["column", "op", "value"], "properties": {
                      "column": {"enum": properties["columns"]["items"]["enum"]}, "op": {"enum": list(ai._OPERATORS)},
                      "value": {"const": v}}} for v in values[:ai._MAX_FILTERS]]
            properties["filters"] = {"type": "array", "prefixItems": slots, "minItems": len(slots), "maxItems": len(slots)}
    return schema


VARIANTS = {"original": (R._plan_schema, R._build_prompt), "prompt": (R._plan_schema, R._revised_prompt), "rules": (_rules_schema, R._build_prompt),
            "mandatory": (_mandatory_schema, R._build_prompt)}


async def ask_variant(db, src, item, name):
    R._question = item[2]
    ai._plan_schema, ai._build_prompt = VARIANTS[name]
    ai._filter_values = R._filter_values if name == "original" else R._revised_values
    try:
        return {**await P.ask(db, src, "plugin", item, item[2]), "arm": name}
    finally:
        ai._filter_values, ai._plan_schema, ai._build_prompt = R._filter_values, R._plan_schema, R._build_prompt


async def recorded(call):
    """Run one question and keep the raw plan beside its result."""
    seen, compile_plan = [], ai.compile_plan
    ai.compile_plan = lambda plan, sources: seen.append(json.loads(json.dumps(plan))) or compile_plan(plan, sources)
    try:
        result = await call
    finally:
        ai.compile_plan = compile_plan
    return {**result, "plan": seen[0] if seen else None}


async def main():
    db, src, results = P.build_database(), P.source(), []
    first_model = settings.ollama_model

    def keep(part, result):
        results.append({**result, "part": part, "model": settings.ollama_model})
        (P.HERE / "pilot_results_round3.json").write_text(json.dumps({"results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(part, result["arm"], result["id"], "OK" if result["correct"] else "WRONG" if result["ran"] else "FAILED", result["seconds"], flush=True)

    print(len(CONDITION), "questions with a condition; models", first_model, SECOND, flush=True)
    await P.ask(db, src, "plugin", P.QUESTIONS[0], "show suppliers")  # load the model before timing
    for name in ("original", "mandatory", "rules", "prompt"):
        for item in CONDITION:
            keep("ablation", await recorded(ask_variant(db, src, item, name)))
    settings.ollama_model = SECOND
    await P.ask(db, src, "plugin", P.QUESTIONS[0], "show suppliers")
    for item in R.NEW_QUESTIONS:
        for arm in ("plugin", "direct", "revised"):
            keep("second", await recorded(R.ask_revised(db, src, item) if arm == "revised" else P.ask(db, src, arm, item, item[2])))


if __name__ == "__main__":
    asyncio.run(main())
