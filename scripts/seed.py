"""Load realistic sample data. Safe to run again: it rebuilds the database.

    python -m scripts.seed            (delete and rebuild data/examforge.db)
    python -m scripts.seed --keep     (only seed if the database is empty)

Creates 21 program chairs and 21 instructors (one demo account of each plus 20
sample users), 30 topics, about 400 items (imported through the pipeline in one
run per lesson), 22 tables of specifications, 22 generated tests with their
sets, answer keys and item usage history. Names and emails are made up.
"""
import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone

from config import Config
from db import connect, init_schema, table_counts
from models.user import Instructor, ProgramChair
from pipeline.acquire import CsvAcquire, ListAcquire
from pipeline.run import run_pipeline
from scripts.item_bank import SUBJECT, TOPIC_TREE, build_bank
from services import generator, tos_service, topic_service

DEMO_PASSWORD = "ExamForge2026"
FIRST = ["Andrea", "Benjie", "Carmela", "Dante", "Elaine", "Francis", "Gwen", "Hector", "Isabel", "Jomar",
         "Karla", "Leonardo", "Marites", "Noel", "Olivia", "Paolo", "Queenie", "Rafael", "Sheila", "Tristan",
         "Ursula", "Vince", "Wilma", "Xander", "Yvonne", "Zaldy", "Analyn", "Bryan", "Celine", "Darwin",
         "Erika", "Fernando", "Giselle", "Herbert", "Ivy", "Jerome", "Kristine", "Lorenzo", "Mylene", "Nestor"]
LAST = ["Abalos", "Bautista", "Castillo", "Dizon", "Estrada", "Fernandez", "Garcia", "Hernandez", "Ilagan",
        "Javier", "Katigbak", "Lopez", "Mendoza", "Navarro", "Ocampo", "Pascual", "Quinto", "Ramos", "Santos",
        "Tolentino", "Umali", "Villanueva", "Yap", "Zamora", "Aquino", "Bernardo", "Cruz", "De Leon",
        "Evangelista", "Flores", "Gonzales", "Lim", "Manalo", "Natividad", "Ortiz", "Perez", "Reyes", "Salazar",
        "Torres", "Valdez"]
DEPARTMENTS = ["Information Technology", "Computer Science", "Information Systems"]


def stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def seed_users(conn, rng) -> dict:
    created = {"chair": [], "instructor": []}
    accounts = [("chair", "Ma. Lourdes Fernandez", "chair", ProgramChair),
                ("instructor", "Juan Carlo Dela Cruz", "instructor", Instructor)]
    names = rng.sample([(f, l) for f in FIRST for l in LAST], 40)
    for index, (first, last) in enumerate(names):
        role = "chair" if index < 20 else "instructor"
        cls = ProgramChair if role == "chair" else Instructor
        username = f"{first}.{last}".lower().replace(" ", "")
        accounts.append((username, f"{first} {last}", role, cls))

    now = datetime.now(timezone.utc)
    for username, full_name, role, cls in accounts:
        user = cls(None, username, full_name, f"{username}@examforge.test", rng.choice(DEPARTMENTS))
        user.set_password(DEMO_PASSWORD)  # hashed with scrypt before it is stored
        joined = stamp(now - timedelta(days=rng.randint(130, 400)))
        cur = conn.execute(
            """INSERT INTO users (username, full_name, email, role, department, password_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user.username, user.full_name, user.email, role, user.department,
             user.password_hash_for_storage(), joined))
        user.id = cur.lastrowid
        created[role].append(user)
    conn.commit()
    return created


def seed_topics(conn) -> None:
    descriptions = {"Computer Science Trivia": "Sample items imported from Open Trivia DB."}
    for unit, lessons in TOPIC_TREE:
        unit_id = topic_service.create_topic(conn, unit, SUBJECT, descriptions.get(unit, f"{unit} lessons"))
        for lesson in lessons:
            topic_service.create_topic(conn, lesson, SUBJECT, f"Lesson under {unit}", unit_id)


def seed_items(conn, users, rng) -> None:
    bank = build_bank()
    by_topic = {}
    for row in bank:
        by_topic.setdefault(row["topic"], []).append(row)
    instructors, chairs = users["instructor"], users["chair"]
    for topic, rows in by_topic.items():
        author = rng.choice(instructors)
        run_pipeline(conn, ListAcquire(rows), Config.PROCESSED_DIR, None, user=author,
                     source="seed", auto_approve=True)
    # A run with deliberately bad rows so the Pipeline page shows rejections.
    run_pipeline(conn, CsvAcquire(path=Config.RAW_DIR / "items_bad_rows.csv"), Config.PROCESSED_DIR,
                 None, user=rng.choice(instructors), source="csv", auto_approve=False)

    # Reviewer on approved items; some items stay pending or get rejected for the review queue demo.
    rows = conn.execute(
        """SELECT i.id, i.topic_id, i.difficulty FROM items i
           WHERE i.status = 'approved' AND i.difficulty IN ('easy', 'average') AND i.source = 'seed'""").fetchall()
    cell_size = {}
    for r in rows:
        cell_size[(r["topic_id"], r["difficulty"])] = cell_size.get((r["topic_id"], r["difficulty"]), 0) + 1
    rows = list(rows)
    rng.shuffle(rows)
    ids = []
    for r in rows:  # only take items from cells that keep at least 7 approved items
        key = (r["topic_id"], r["difficulty"])
        if cell_size[key] > 7:
            cell_size[key] -= 1
            ids.append(r["id"])
    for item_id in ids[:22]:
        conn.execute("UPDATE items SET status = 'pending', reviewed_by = NULL WHERE id = ?", (item_id,))
    reasons = ["Two choices can be argued as correct; rewrite the distractors.",
               "Question gives away the answer in the wording.",
               "Code sample is too long for a printed test.",
               "Duplicate idea of an item already used in the prelim.",
               "Answer depends on the Python version; make it version-independent."]
    for item_id, reason in zip(ids[22:27], reasons):
        conn.execute("UPDATE items SET status = 'rejected', review_note = ?, reviewed_by = ? WHERE id = ?",
                     (reason, rng.choice(chairs).id, item_id))
    conn.execute("""UPDATE items SET reviewed_by = ? WHERE status = 'approved' AND reviewed_by IS NULL""",
                 (chairs[0].id,))
    conn.commit()


TOS_PLANS = [
    # (title, total, [(topic, weight)], (easy, average, difficult), template?)
    ("Prelim Examination: Units 1 and 2", 40, [("Unit 1: Python Basics", 50), ("Unit 2: Strings and Control Flow", 50)], (40, 40, 20), True),
    ("Midterm Examination: Units 3 and 4", 50, [("Unit 3: Data Structures", 50), ("Unit 4: Functions and Modules", 50)], (30, 50, 20), True),
    ("Pre-final Examination: Units 5 and 6", 40, [("Unit 5: Errors and Files", 40), ("Unit 6: Object-Oriented Programming", 60)], (30, 50, 20), True),
    ("Final Examination: All Units", 60, [("Unit 1: Python Basics", 14), ("Unit 2: Strings and Control Flow", 14),
                                          ("Unit 3: Data Structures", 15), ("Unit 4: Functions and Modules", 15),
                                          ("Unit 5: Errors and Files", 14), ("Unit 6: Object-Oriented Programming", 14),
                                          ("Unit 7: Tools and Practice", 14)], (30, 50, 20), True),
    ("Long Quiz: Data Structures", 20, [("Lists", 25), ("Tuples", 25), ("Dictionaries", 25), ("Sets", 25)], (50, 30, 20), True),
    ("Long Quiz: Object-Oriented Programming", 20, [("Classes and Objects", 25), ("Inheritance", 25), ("Polymorphism", 25), ("Access Modifiers", 25)], (40, 40, 20), True),
    ("Quiz 1: Operators and Data Types", 15, [("Arithmetic Operators", 60), ("Variables and Data Types", 40)], (40, 40, 20), False),
    ("Quiz 2: Strings", 15, [("Strings and String Methods", 100)], (40, 40, 20), False),
    ("Quiz 3: Selection and Loops", 20, [("Selection Statements", 50), ("Loops", 50)], (40, 40, 20), False),
    ("Quiz 4: Lists and Tuples", 15, [("Lists", 60), ("Tuples", 40)], (40, 40, 20), False),
    ("Quiz 5: Dictionaries and Sets", 15, [("Dictionaries", 60), ("Sets", 40)], (40, 40, 20), False),
    ("Quiz 6: Functions", 15, [("Functions", 100)], (40, 40, 20), False),
    ("Quiz 7: Recursion", 10, [("Recursion", 100)], (40, 40, 20), False),
    ("Quiz 8: Modules and Virtual Environments", 10, [("Modules and Packages", 100)], (50, 30, 20), False),
    ("Quiz 9: Exceptions", 12, [("Exceptions", 100)], (50, 40, 10), False),
    ("Quiz 10: File Input and Output", 10, [("File Input and Output", 100)], (50, 30, 20), False),
    ("Quiz 11: Classes and Objects", 12, [("Classes and Objects", 100)], (40, 40, 20), False),
    ("Quiz 12: Inheritance and Polymorphism", 16, [("Inheritance", 50), ("Polymorphism", 50)], (40, 40, 20), False),
    ("Quiz 13: Git and GitHub", 10, [("Git and GitHub", 100)], (50, 30, 20), False),
    ("Quiz 14: Unit Testing", 10, [("Unit Testing", 100)], (50, 40, 10), False),
    ("Quiz 15: REST APIs and Flask", 10, [("REST APIs and Flask", 100)], (50, 30, 20), False),
    ("Diagnostic Test: Python Fundamentals", 25, [("Unit 1: Python Basics", 40), ("Unit 2: Strings and Control Flow", 30),
                                                  ("Unit 3: Data Structures", 30)], (50, 30, 20), False),
]


def seed_tos_and_tests(conn, users, rng) -> None:
    lookup = topic_service.topic_lookup(conn)
    chairs, instructors = users["chair"], users["instructor"]
    now = datetime.now(timezone.utc)
    plans = list(enumerate(TOS_PLANS))
    for index, (title, total, weights, split, template) in plans:
        owner = chairs[index % 5] if template else instructors[index % len(instructors)]
        payload = {"title": title, "subject": SUBJECT, "total_items": total,
                   "topic_weights": [{"topic_id": lookup[name.lower()], "weight": w} for name, w in weights],
                   "difficulty_split": dict(zip(("easy", "average", "difficult"), split)),
                   "is_template": template}
        tos_id = tos_service.create_tos(conn, payload, owner)
        created = stamp(now - timedelta(days=150 - index * 2))
        conn.execute("UPDATE tos SET created_at = ? WHERE id = ?", (created, tos_id))

        # One generated test per TOS, spread over the last few months (oldest first).
        maker = owner if not template else instructors[(index * 3) % len(instructors)]
        days_ago = 125 - index * 5 if index < 19 else 12 - (index - 19) * 4
        test = generator.generate(conn, tos_id, maker, title=f"{title} (SY 2026-2027)",
                                  num_sets=rng.choice([2, 3, 3]), mode="shuffle", exclude_days=0,
                                  allow_reuse=True, seed=1000 + index)
        when = stamp(now - timedelta(days=days_ago, hours=rng.randint(0, 8)))
        conn.execute("UPDATE tests SET created_at = ? WHERE id = ?", (when, test.id))
        conn.execute("UPDATE item_usage SET used_at = ? WHERE test_id = ?", (when, test.id))
    conn.execute("""UPDATE items SET last_used_at =
                    (SELECT MAX(used_at) FROM item_usage u WHERE u.item_id = items.id)
                    WHERE times_used > 0""")
    conn.execute("UPDATE pipeline_runs SET started_at = datetime(started_at, '-160 days'), "
                 "finished_at = datetime(finished_at, '-160 days') WHERE source = 'seed'")
    spread_item_dates(conn, rng, now)
    conn.commit()


def spread_item_dates(conn, rng, now) -> None:
    """Spread when the sample questions were written over the school term, so the dashboard's
    monthly chart looks like real use instead of every question added today.
    A question is written before its first use in a test; questions still waiting for review are recent."""
    rows = conn.execute("""SELECT i.id, i.status, MIN(u.used_at) AS first_used
                           FROM items i LEFT JOIN item_usage u ON u.item_id = i.id GROUP BY i.id""").fetchall()
    for r in rows:
        if r["status"] == "pending":
            when = now - timedelta(days=rng.randint(0, 20), hours=rng.randint(0, 23))
        elif r["first_used"]:
            first = datetime.strptime(r["first_used"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            when = first - timedelta(days=rng.randint(3, 40), hours=rng.randint(0, 23))
        else:
            when = now - timedelta(days=rng.randint(5, 175), hours=rng.randint(0, 23))
        conn.execute("UPDATE items SET created_at = ?, updated_at = ? WHERE id = ?", (stamp(when), stamp(when), r["id"]))


def seed(conn, seed_value: int = 42) -> dict:
    rng = random.Random(seed_value)
    init_schema(conn)
    users = seed_users(conn, rng)
    seed_print_info(conn)
    seed_topics(conn)
    seed_items(conn, users, rng)
    from scripts import catalog
    catalog.load(conn, user=users["chair"][0])  # the BSIT subjects with ready questions
    catalog.make_blueprints(conn, users["chair"][0])
    seed_tos_and_tests(conn, users, rng)
    seed_demo_exam(conn, users["instructor"][0])
    return table_counts(conn)


def seed_if_empty(conn) -> bool:
    init_schema(conn)
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed(conn)
        return True
    return False


DEMO_ROSTER = "1, Ana Reyes, ana.reyes@examforge.test\n2, Mark Santos, mark.santos@examforge.test\n3, Bea Cruz, bea.cruz@examforge.test"


def seed_demo_exam(conn, instructor) -> int | None:
    """A ready paper exam for the demo instructor, so scanning can be tried right after a fresh start
    (the free host wipes its disk on restart, so anything made by hand disappears)."""
    from services import exam_service
    row = conn.execute("SELECT id FROM tests WHERE created_by = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                       (instructor.id,)).fetchone()
    if row is None:
        return None
    session_id = exam_service.create_session(conn, row["id"], instructor, name="BSIT 3A Paper Quiz (demo)",
                                             minutes=30, passing_pct=60)
    conn.execute("UPDATE exam_sessions SET roster = ? WHERE id = ?", (DEMO_ROSTER, session_id))
    conn.commit()
    return session_id


def seed_print_info(conn) -> None:
    """What the demo accounts print on their papers, plus a demo signature for the instructor."""
    from pathlib import Path
    sig = Path(__file__).resolve().parent.parent / "static" / "img" / "demo-signature.png"
    common = ("College of Computing Sciences", "Pangasinan State University")
    conn.execute("UPDATE users SET position = 'Instructor I', college = ?, school = ?, signature = ? WHERE username = 'instructor'",
                 (*common, sig.read_bytes() if sig.exists() else None))
    conn.execute("UPDATE users SET position = 'Program Chair', college = ?, school = ? WHERE username = 'chair'", common)
    conn.commit()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Load NexTest sample data.")
    parser.add_argument("--keep", action="store_true", help="only seed when the database is empty")
    parser.add_argument("--yes", action="store_true", help="do not ask before deleting the database")
    args = parser.parse_args(argv)
    path = Config.DATABASE_PATH
    if not args.keep and os.path.exists(path):
        if not args.yes and sys.stdin.isatty():
            answer = input(f"This deletes {path} and loads fresh sample data. Continue? [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                print("Cancelled. Nothing was changed.")
                return 1
        os.remove(path)
    conn = connect(path)
    if args.keep and not seed_if_empty(conn):
        print("Database already has data; nothing to do.")
        return 0
    if not args.keep:
        counts = seed(conn)
    else:
        counts = table_counts(conn)
    roles = {r["role"]: r["n"] for r in conn.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
    conn.close()
    print("Sample data loaded into", path)
    for table, n in counts.items():
        print(f"  {table:<14}{n:>6}")
    print("  users by role:", ", ".join(f"{k}={v}" for k, v in roles.items()))
    print(f"\nDemo logins (password {DEMO_PASSWORD}): chair / instructor")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
