"""Run the same checks against the AI slop generator and the engineered generator.

    python ai-slop/compare.py

Writes docs/slop-comparison.json, which the Compare page and the README show.
tests/test_slop_comparison.py runs the same checks inside the unit test suite.
"""
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from models.exceptions import ExamForgeError, InsufficientItemsError  # noqa: E402
from models.item import LETTERS, item_from_dict  # noqa: E402
from models.tos import TableOfSpecifications  # noqa: E402
from services.generator import build_set, select_for_cells  # noqa: E402
import slop_generator  # noqa: E402

DIFFS = ("easy", "average", "difficult")


def make_bank(per_cell=6, topics=(1, 2), pending_every=7):
    """MCQ items for each topic and difficulty; every 7th item is still pending."""
    bank, next_id = [], 1
    for topic in topics:
        for diff in DIFFS:
            for n in range(per_cell):
                choices = [f"T{topic} {diff} q{n} right", f"wrong a {next_id}", f"wrong b {next_id}", f"wrong c {next_id}"]
                bank.append({"id": next_id, "topic_id": topic, "difficulty": diff, "item_type": "mcq",
                             "stem": f"Topic {topic} {diff} question number {n}?", "choices": choices,
                             "answer": choices[0], "answer_index": 0,
                             "status": "pending" if next_id % pending_every == 0 else "approved"})
                next_id += 1
    return bank


def tos_spec(total=12, weights=((1, 50), (2, 50)), split=(50, 25, 25)):
    return {"total_items": total, "topic_weights": [{"topic_id": t, "weight": w} for t, w in weights],
            "difficulty_split": dict(zip(DIFFS, split))}


# ---- adapters: same call shape for both generators ----------------------
def slop(items, tos, num_sets=2, seed=None, recent_ids=None):
    if seed is not None:
        random.seed(seed)
    return slop_generator.generate_test(items, tos, num_sets, seed, recent_ids)


def engineered(items, tos, num_sets=2, seed=None, recent_ids=None):
    spec = TableOfSpecifications("Comparison", tos["total_items"], tos["topic_weights"], tos["difficulty_split"])
    cells = spec.compute_cells()  # validates weights and split
    objects = []
    for row in items:
        if row["status"] != "approved":
            continue
        data = {k: row[k] for k in ("id", "item_type", "stem", "choices", "answer", "topic_id", "difficulty")}
        objects.append(item_from_dict(data))
    pools = {i: [it for it in objects if it.topic_id == c["topic_id"] and it.difficulty == c["difficulty"]]
             for i, c in enumerate(cells)}
    rng = random.Random(seed)
    chosen, shortages = select_for_cells(cells, pools, set(recent_ids or ()), rng)
    if shortages:
        raise InsufficientItemsError("Not enough approved items.", shortages)
    sets = []
    for label in LETTERS[:num_sets]:
        test_set = build_set(label, chosen, rng)
        sets.append([{"no": e["no"], "item_id": e["item_id"], "choices": e["choices"], "answer": e["answer"]}
                     for e in test_set.entries])
    return sets


# ---- checks: each returns True when the generator behaves correctly -----
def check_total(gen):
    sets = gen(make_bank(), tos_spec(12), 2, seed=1)
    return all(len(s) == 12 for s in sets)


def check_honors_tos(gen):
    bank = make_bank()
    by_id = {b["id"]: b for b in bank}
    sets = gen(bank, tos_spec(12, split=(50, 25, 25)), 1, seed=2)
    counts = Counter((by_id[e["item_id"]]["topic_id"], by_id[e["item_id"]]["difficulty"]) for e in sets[0])
    expected = {(t, "easy"): 3 for t in (1, 2)} | {(t, "average"): 2 for t in (1, 2)}
    expected |= {(1, "difficult"): 1, (2, "difficult"): 1}
    # The rounding of 1.5 goes to two cells; accept any split that keeps each topic at 6 and each level right.
    per_topic = Counter(by_id[e["item_id"]]["topic_id"] for e in sets[0])
    per_level = Counter(by_id[e["item_id"]]["difficulty"] for e in sets[0])
    return per_topic == Counter({1: 6, 2: 6}) and per_level == Counter({"easy": 6, "average": 3, "difficult": 3}) \
        and sum(counts.values()) == sum(expected.values())


def check_answer_key(gen):
    bank = make_bank()
    by_id = {b["id"]: b for b in bank}
    for test_set in gen(bank, tos_spec(12), 3, seed=3):
        for e in test_set:
            idx = LETTERS.index(e["answer"])
            if e["choices"][idx] != by_id[e["item_id"]]["answer"]:
                return False
    return True


def check_rejects_bad_weights(gen):
    try:
        gen(make_bank(), tos_spec(12, weights=((1, 70), (2, 50))), 1, seed=4)
    except ExamForgeError:
        return True
    except Exception:
        return False
    return False


def check_clear_error_when_short(gen):
    try:
        gen(make_bank(per_cell=1), tos_spec(30), 1, seed=5)
    except InsufficientItemsError:
        return True
    except Exception:  # a crash such as ValueError from random.sample is not a clear error
        return False
    return False


def check_reproducible(gen):
    bank = make_bank()
    a = gen(bank, tos_spec(12), 2, seed=99)
    random.seed()  # disturb the global random state between calls
    b = gen(bank, tos_spec(12), 2, seed=99)
    return a == b


def check_no_duplicates(gen):
    return all(len({e["item_id"] for e in s}) == len(s) for s in gen(make_bank(), tos_spec(12), 3, seed=6))


def check_skips_recent(gen):
    bank = make_bank(per_cell=8)
    recent = {b["id"] for b in bank if b["id"] % 2 == 0}
    sets = gen(bank, tos_spec(12), 1, seed=7, recent_ids=recent)
    return not any(e["item_id"] in recent for e in sets[0])


def check_only_approved(gen):
    bank = make_bank()
    pending = {b["id"] for b in bank if b["status"] != "approved"}
    for seed in range(5):
        for s in gen(bank, tos_spec(12), 2, seed=seed):
            if any(e["item_id"] in pending for e in s):
                return False
    return True


def check_sets_differ(gen):
    sets = gen(make_bank(), tos_spec(12), 2, seed=8)
    return [e["item_id"] for e in sets[0]] != [e["item_id"] for e in sets[1]]


CHECKS = [
    ("Builds the requested number of items", check_total),
    ("Follows the TOS counts per topic and difficulty", check_honors_tos),
    ("Answer key letter matches the shuffled choices", check_answer_key),
    ("Rejects topic weights that do not add up to 100%", check_rejects_bad_weights),
    ("Gives a clear error (not a crash) when the bank is too small", check_clear_error_when_short),
    ("Same seed rebuilds the same test", check_reproducible),
    ("No repeated item inside a set", check_no_duplicates),
    ("Skips recently used items", check_skips_recent),
    ("Uses approved items only", check_only_approved),
    ("Sets A and B are in a different order", check_sets_differ),
]


def run_all() -> dict:
    rows = []
    for name, check in CHECKS:
        result = {"check": name}
        for label, gen in (("slop", slop), ("engineered", engineered)):
            try:
                result[label] = bool(check(gen))
            except Exception:
                result[label] = False
        rows.append(result)
    return {"rows": rows, "total": len(rows),
            "slop_passed": sum(r["slop"] for r in rows),
            "engineered_passed": sum(r["engineered"] for r in rows)}


if __name__ == "__main__":
    report = run_all()
    out = ROOT / "docs" / "slop-comparison.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    width = max(len(r["check"]) for r in report["rows"])
    print(f"{'Check':<{width}}  Slop   Engineered")
    for r in report["rows"]:
        print(f"{r['check']:<{width}}  {'PASS' if r['slop'] else 'FAIL':<6} {'PASS' if r['engineered'] else 'FAIL'}")
    print(f"\nSlop passed {report['slop_passed']}/{report['total']}; "
          f"engineered passed {report['engineered_passed']}/{report['total']}. Saved {out.relative_to(ROOT)}")
