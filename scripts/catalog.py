"""Ready-to-use subjects of the BSIT curriculum, each with lessons and approved questions.

The questions live in scripts/catalog/*.json. Loading is safe to repeat: a subject that is
already in the database is skipped, and the pipeline never adds the same question twice.

    python -m scripts.catalog          # add the subjects that are missing

Each subject also gets a shared template blueprint ("Quiz: <subject>", 15 questions) so it
can be generated from the Test Blueprints page right away.
"""
import json
import sys
from pathlib import Path

from config import Config
from db import connect, init_schema
from pipeline.acquire import ListAcquire
from pipeline.run import run_pipeline
from services import topic_service, tos_service

QUIZ_ITEMS = 15                                    # 5 per lesson: 2 easy, 2 average, 1 difficult
QUIZ_SPLIT = {"easy": 40, "average": 40, "difficult": 20}

FOLDER = Path(__file__).with_name("catalog")
TYPES = {"mcq": "mcq", "tf": "tf", "identification": "identification"}


def subjects() -> list:
    """Every subject in the catalog files, in file order."""
    found = []
    for path in sorted(FOLDER.glob("*.json")):
        found.extend(json.loads(path.read_text(encoding="utf-8"))["subjects"])
    return found


def _lesson_name(conn, name: str, subject: str) -> str:
    """Topic names are unique, so a lesson that clashes with another subject's topic
    gets the subject added in brackets."""
    row = conn.execute("SELECT subject FROM topics WHERE lower(name) = lower(?)", (name,)).fetchone()
    if row is None or row["subject"] == subject:
        return name
    return f"{name} ({subject})"


def _rows(subject: dict, lesson_names: dict) -> list:
    rows = []
    for lesson in subject["lessons"]:
        for q in lesson["questions"]:
            rows.append({
                "item_type": TYPES[q["type"]], "topic": lesson_names[lesson["name"]], "stem": q["q"].strip(),
                "choices": "|".join(q.get("choices") or []), "answer": q["answer"].strip(),
                "difficulty": q["difficulty"], "bloom": q.get("bloom", "remember"), "points": "1",
                "source": "catalog"})
    return rows


def missing_subjects(conn) -> list:
    """Catalog entries with at least one lesson that is not in the database yet.
    An entry may add lessons to a subject that already exists (it then names its "unit")."""
    todo = []
    for s in subjects():
        for lesson in s["lessons"]:
            final = _lesson_name(conn, lesson["name"], s["subject"])
            if conn.execute("SELECT 1 FROM topics WHERE lower(name) = lower(?) AND subject = ?",
                            (final, s["subject"])).fetchone() is None:
                todo.append(s)
                break
    return todo


def load(conn, user=None, only_missing=True) -> dict:
    """Add the catalog subjects (by default only those not in the database yet).
    Questions are saved as approved so they can be used in tests right away."""
    todo = missing_subjects(conn) if only_missing else subjects()
    if user is None:
        user = _chair(conn)
    added = {"subjects": 0, "lessons": 0, "questions": 0}
    for subject in todo:
        name = subject["subject"]
        unit_id = topic_service.get_or_create_topic(conn, subject.get("unit", name), name)
        lesson_names = {}
        for lesson in subject["lessons"]:
            final = _lesson_name(conn, lesson["name"], name)
            topic_service.get_or_create_topic(conn, final, name, unit_id)
            lesson_names[lesson["name"]] = final
            added["lessons"] += 1
        summary = run_pipeline(conn, ListAcquire(_rows(subject, lesson_names)), Config.PROCESSED_DIR, None,
                               user=user, source="catalog", auto_approve=True)
        added["subjects"] += 1
        added["questions"] += summary["records_out"]
    return added


def make_blueprints(conn, user) -> int:
    """A shared template blueprint for every catalog subject that has none yet.
    Only kept when the bank really has enough approved questions for every cell."""
    made = 0
    have = {r[0] for r in conn.execute(  # blueprints made behind the scenes by Quick test do not count
        "SELECT DISTINCT subject FROM tos WHERE subject != '' AND title NOT LIKE 'Quick test:%'")}
    for subject in subjects():
        name = subject["subject"]
        if name in have or "unit" in subject:  # entries that only add lessons get no blueprint of their own
            continue
        unit = conn.execute("SELECT id FROM topics WHERE name = ? AND parent_id IS NULL", (name,)).fetchone()
        if unit is None:
            continue
        lessons = [r[0] for r in conn.execute("SELECT id FROM topics WHERE parent_id = ? ORDER BY id", (unit[0],))]
        if not lessons:
            continue
        share = [100 // len(lessons)] * len(lessons)
        share[0] += 100 - sum(share)
        tos_id = tos_service.create_tos(conn, {
            "title": f"Quiz: {name}", "subject": name, "total_items": QUIZ_ITEMS,
            "topic_weights": [{"topic_id": t, "weight": w} for t, w in zip(lessons, share)],
            "difficulty_split": QUIZ_SPLIT, "is_template": True}, user)
        if all(c["ok_with_reuse"] for c in tos_service.availability(conn, tos_service.get_tos(conn, tos_id))):
            made += 1
        else:  # not enough questions for this mix: leave no broken blueprint behind
            conn.execute("DELETE FROM tos WHERE id = ?", (tos_id,))
            conn.commit()
    return made


def _chair(conn):
    from services.user_service import get_user
    row = conn.execute("SELECT id FROM users WHERE role = 'chair' ORDER BY id LIMIT 1").fetchone()
    return get_user(conn, row["id"]) if row else None


def main() -> int:
    conn = connect(Config.DATABASE_PATH)
    init_schema(conn)
    added = load(conn)
    chair = _chair(conn)
    blueprints = make_blueprints(conn, chair) if chair else 0
    print(f"Added {added['subjects']} subjects, {added['lessons']} lessons, {added['questions']} approved "
          f"questions and {blueprints} blueprints.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
