"""Tables for Sections 7.3 and 7.4 and Appendix B of the thesis and Section VI of the journal article,
computed from the pilot result files (no model needed).

Strict score: the rule fixed before the first run (same rows, extra columns allowed).
Adjusted score: added after round 1, because a correct comparison can also be laid out side by side in one row.
It also accepts answers that contain exactly the correct numbers in another layout or with other labels.
  backend/.venv/Scripts/python.exe docs/thesis/pilot_summary.py
"""
import json
import math
import statistics
from collections import Counter

import pilot_accuracy as P
from app import ai
from pilot_round2 import NEW_QUESTIONS

ITEMS = {item[0]: item for item in P.QUESTIONS + NEW_QUESTIONS}
GROUPS = ("With a condition", "Without a condition", "Beyond design")


def group(qid: str) -> str:
    if qid.startswith("B"):
        return GROUPS[2]
    return GROUPS[0] if " WHERE " in ITEMS[qid][4] else GROUPS[1]


def numbers(rows) -> Counter:
    return Counter(P._cell(v) for row in rows for v in row if isinstance(v, (int, float)))


def adjusted(db, result: dict) -> bool:
    if result["correct"] or not result["ran"] or ITEMS[result["id"]][3] != "value":
        return result["correct"]
    params = {k: v[:10] if len(v) == 19 and v[4] == "-" else v for k, v in result["params"].items()}
    return numbers(P.run(db, result["sql"], params)) == numbers(P.run(db, ITEMS[result["id"]][4]))


def values_used(result: dict) -> int:
    """How many filters of the plan reached the query (a year becomes two bound dates, and >= or < only one)."""
    plan = {**result["plan"], "filters": []}
    count = 0
    for item in result["plan"].get("filters") or []:
        compiled = ai.compile_plan({**plan, "filters": [item]}, [P.source()])
        count += bool(compiled and compiled["params"])
    return count


def mcnemar(first: dict, second: dict) -> tuple[int, int, float]:
    """Exact two-sided McNemar test on paired right/wrong answers."""
    gained = sum(second[q] and not first[q] for q in first)
    lost = sum(first[q] and not second[q] for q in first)
    n, k = gained + lost, min(gained, lost)
    return gained, lost, min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def table(db, title: str, results: list[dict]) -> None:
    print(f"\n{title}")
    arms = list(dict.fromkeys(r["arm"] for r in results))
    for label, key in (("type", lambda r: r["type"]), ("group", lambda r: group(r["id"]))):
        for name in dict.fromkeys(key(r) for r in results):
            print(f"  {name:20}", *(f"{a}: {sum(r['correct'] for r in results if r['arm'] == a and key(r) == name)}"
                                   f"/{sum(r['arm'] == a and key(r) == name for r in results)}" for a in arms))
    for a in arms:
        mine = [r for r in results if r["arm"] == a]
        seconds = [r["seconds"] for r in mine]
        print(f"  {a:8} strict {sum(r['correct'] for r in mine)}/{len(mine)}, adjusted {sum(adjusted(db, r) for r in mine)}, "
              f"ran {sum(r['ran'] for r in mine)}, wrong but ran {sum(r['ran'] and not r['correct'] for r in mine)}, "
              f"seconds {min(seconds)} / {statistics.median(seconds):.1f} / {max(seconds)}; "
              f"adjusted only: {[r['id'] for r in mine if adjusted(db, r) and not r['correct']]}")
    right = {a: {r["id"]: r["correct"] for r in results if r["arm"] == a} for a in arms}
    for i, a in enumerate(arms):
        for b in arms[i + 1:]:
            if right[a].keys() == right[b].keys():
                print(f"  {a} -> {b}: gained {mcnemar(right[a], right[b])[0]}, lost {mcnemar(right[a], right[b])[1]}, "
                      f"exact McNemar p = {mcnemar(right[a], right[b])[2]:.4f}")


if __name__ == "__main__":
    db = P.build_database()
    load = lambda name: json.loads((P.HERE / name).read_text(encoding="utf-8"))["results"]
    first, second = load("pilot_results.json"), load("pilot_results_round2.json")
    main = [r for r in first if r["arm"] != "bangla"]
    table(db, "Round 1", main)
    print("  Bangla:", {r["id"]: r["correct"] for r in first if r["arm"] == "bangla"})
    table(db, "Round 2, new questions", [r for r in second if r["set"] == "new"])
    table(db, "First questions again, corrected planner", [r for r in main if r["arm"] == "plugin"] + [r for r in second if r["set"] == "first"])
    if (P.HERE / "pilot_results_round3.json").exists():
        third = load("pilot_results_round3.json")
        complete = [{**r, "arm": "complete"} for r in second if r["arm"] == "revised" and group(r["id"]) == GROUPS[0]]
        ablation = [r for r in third if r["part"] == "ablation"]
        table(db, "Round 3, ablation on the questions with a condition (both sets)", ablation + complete)
        for arm in dict.fromkeys(r["arm"] for r in ablation):
            mine = [r for r in ablation if r["arm"] == arm]
            empty = [r["id"] for r in mine if r["plan"] is not None and not r["plan"].get("filters")]
            lost = [r["id"] for r in mine if r["plan"] and r["plan"].get("filters") and len(r["plan"]["filters"]) > values_used(r)]
            print(f"  {arm}: the model left the filter list empty in {len(empty)}; the compiler skipped a written filter in {lost}")
        table(db, "Round 3, second model on the new questions", [r for r in third if r["part"] == "second"])
