"""Randomized test generator.

Steps:
1. Turn the TOS into cells (topic x difficulty x count).
2. For every cell, build the pool of approved items in the topic subtree.
3. Skip items used in the last N days (a set lookup) unless reuse is allowed.
4. Pick items at random with a seeded Random. Candidates are sorted by id
   first, so the same seed and the same item bank rebuild the same test even
   after saving changes the items' last-used dates.
5. Build Sets A, B, C...: "shuffle" mode keeps the same items in a new order
   with shuffled choices; "unique" mode gives each set different items.
6. Save the test, its sets, the answer keys and the item usage history.
"""
import json
import random
import secrets

from models.exceptions import InsufficientItemsError, ValidationError
from models.test_set import SET_LABELS, GeneratedTest, TestSet
from services import topic_service, tos_service
from services.item_service import ITEM_COLUMNS, ITEM_FROM, row_to_item

PART_ORDER = ("tf", "mcq", "identification")  # Test I, Test II, Test III
PART_TITLES = {"tf": "True or False", "mcq": "Multiple Choice",
               "identification": "Identification"}
MODES = ("shuffle", "unique")


def recent_item_ids(conn, days: int) -> set:
    """Items used in a test within the last `days` days."""
    if days <= 0:
        return set()
    rows = conn.execute(
        "SELECT id FROM items WHERE last_used_at IS NOT NULL AND last_used_at >= datetime('now', ?)",
        (f"-{int(days)} days",)).fetchall()
    return {r["id"] for r in rows}


def load_pool(conn, cell: dict, mapping: dict) -> list:
    ids = topic_service.collect_topic_ids(cell["topic_id"], mapping)
    rows = conn.execute(
        f"""SELECT {ITEM_COLUMNS} {ITEM_FROM}
            WHERE i.status = 'approved' AND i.difficulty = ?
              AND i.topic_id IN ({','.join('?' * len(ids))})
            ORDER BY i.last_used_at IS NOT NULL, i.last_used_at, i.id""",
        [cell["difficulty"], *ids]).fetchall()
    return [row_to_item(r) for r in rows]


def select_for_cells(cells, pools, recent_ids, rng, allow_reuse=False, exclude_ids=None):
    """Pick items for every cell. Pure function (no database) so it is easy to test.

    cells: [{topic_id, difficulty, count}]; pools: {index: [Item, ...]}
    Returns (chosen_items, shortages). Pools are ordered least-recently-used first.
    """
    taken = set(exclude_ids or ())
    chosen, shortages = [], []
    for index, cell in enumerate(cells):
        pool = [it for it in pools.get(index, []) if it.id not in taken]
        # Sort by id so the pick depends only on the seed, not on usage dates.
        fresh = sorted((it for it in pool if it.id not in recent_ids), key=lambda it: it.id)
        need = cell["count"]
        picked = rng.sample(fresh, need) if len(fresh) >= need else list(fresh)
        if len(picked) < need and allow_reuse:
            used = [it for it in pool if it.id in recent_ids]  # already LRU ordered
            picked.extend(used[:need - len(picked)])
        if len(picked) < need:
            shortages.append({"topic_id": cell["topic_id"], "difficulty": cell["difficulty"],
                              "needed": need, "available": len(picked)})
        for item in picked:
            taken.add(item.id)
        chosen.extend(picked)
    return chosen, shortages


def build_set(label, items, rng) -> TestSet:
    """Group items into parts (TF, MCQ, ID), shuffle each part and each MCQ's choices."""
    test_set = TestSet(label)
    for part in PART_ORDER:
        part_items = [it for it in items if it.item_type == part]
        rng.shuffle(part_items)
        for item in part_items:
            choices, answer = item.shuffled_choices(rng)
            test_set.add(item, choices, answer)
    return test_set


def generate(conn, tos_id, user, title="", num_sets=3, mode="shuffle",
             exclude_days=30, allow_reuse=False, seed=None, save=True, avoid_ids=None) -> GeneratedTest:
    """avoid_ids: items never to pick (e.g. the exam a remedial quiz is for)."""
    try:
        num_sets = int(num_sets)
        exclude_days = int(exclude_days)
    except (TypeError, ValueError):
        raise ValidationError("Number of sets and excluded days must be whole numbers.") from None
    if not 1 <= num_sets <= len(SET_LABELS):
        raise ValidationError(f"Number of sets must be from 1 to {len(SET_LABELS)}.")
    if not 0 <= exclude_days <= 365:
        raise ValidationError("Excluded days must be from 0 to 365.")
    if mode not in MODES:
        raise ValidationError("Mode must be shuffle or unique.")

    tos = tos_service.get_tos(conn, int(tos_id))
    tos_service.check_no_overlap(conn, tos)  # blueprints saved before this check
    cells = tos.compute_cells()
    if seed in (None, ""):
        seed = secrets.randbelow(900000) + 100000
    else:
        try:
            seed = int(seed)
        except (TypeError, ValueError):
            raise ValidationError("Seed must be a whole number.") from None
    rng = random.Random(seed)
    mapping = topic_service.children_map(conn)
    pools = {i: load_pool(conn, cell, mapping) for i, cell in enumerate(cells)}
    recent = recent_item_ids(conn, exclude_days)
    title = " ".join((title or "").split()) or tos.title

    test = GeneratedTest(title, tos.id, user.id, mode, seed, exclude_days)
    labels = SET_LABELS[:num_sets]
    if mode == "shuffle":
        items, shortages = select_for_cells(cells, pools, recent, rng, allow_reuse, avoid_ids)
        _raise_if_short(conn, shortages)
        test.sets = [build_set(label, items, rng) for label in labels]
    else:
        used = set(avoid_ids or ())
        for label in labels:
            items, shortages = select_for_cells(cells, pools, recent, rng, allow_reuse, used)
            _raise_if_short(conn, shortages, label)
            used.update(it.id for it in items)
            test.sets.append(build_set(label, items, rng))

    if save:
        test.id = save_test(conn, test, user)
    return test


def _raise_if_short(conn, shortages, label=None):
    if not shortages:
        return
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM topics")}
    for s in shortages:
        s["topic_name"] = names.get(s["topic_id"], "?")
    parts = [f"{s['topic_name']} ({s['difficulty']}): need {s['needed']}, have {s['available']}"
             for s in shortages]
    prefix = f"Set {label}: " if label else ""
    raise InsufficientItemsError(
        prefix + "Not enough approved items for the TOS. " + "; ".join(parts) +
        ". Add or approve items, lower the excluded days, or allow reuse.", shortages)


def save_test(conn, test: GeneratedTest, user) -> int:
    cur = conn.execute(
        """INSERT INTO tests (title, tos_id, created_by, mode, num_sets, seed, exclude_days,
                              total_points) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (test.title, test.tos_id, user.id, test.mode, len(test.sets), test.seed,
         test.exclude_days, test.sets[0].total_points if test.sets else 0))
    test_id = cur.lastrowid
    appearances = {}
    for test_set in test.sets:
        conn.execute("INSERT INTO test_sets (test_id, label, items_json, key_json) VALUES (?, ?, ?, ?)",
                     (test_id, test_set.label, json.dumps(test_set.entries),
                      json.dumps(test_set.answer_key())))
        for item_id in test_set.item_ids():
            appearances.setdefault(item_id, []).append(test_set.label)
    for item_id, labels in appearances.items():
        conn.execute("INSERT INTO item_usage (item_id, test_id, set_label, used_by) VALUES (?, ?, ?, ?)",
                     (item_id, test_id, ",".join(labels), user.id))
        conn.execute("""UPDATE items SET times_used = times_used + 1,
                        last_used_at = datetime('now') WHERE id = ?""", (item_id,))
    conn.commit()
    return test_id
