"""Sample data requirements (20+ users per role, 20+ rows per main table) and the
AI slop vs engineered comparison (section 9 of the course guide)."""
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from db import MAIN_TABLES, connect, table_counts

ROOT = Path(__file__).resolve().parent.parent


def load_compare():
    spec = importlib.util.spec_from_file_location("slop_compare", ROOT / "ai-slop" / "compare.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSeedData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts.seed import seed
        cls.tmp = Path(tempfile.mkdtemp())
        cls.conn = connect(str(cls.tmp / "seed.db"))
        cls.counts = seed(cls.conn)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_at_least_20_users_per_role(self):
        for role in ("instructor", "chair"):
            n = self.conn.execute("SELECT COUNT(*) FROM users WHERE role = ?", (role,)).fetchone()[0]
            self.assertGreaterEqual(n, 20, role)

    def test_at_least_20_rows_in_every_main_table(self):
        counts = table_counts(self.conn)
        for table in MAIN_TABLES:
            self.assertGreaterEqual(counts[table], 20, table)

    def test_passwords_are_hashed(self):
        hashes = [r[0] for r in self.conn.execute("SELECT password_hash FROM users")]
        self.assertTrue(all(h.startswith(("scrypt:", "pbkdf2:")) for h in hashes))

    def test_demo_accounts_exist(self):
        names = {r[0] for r in self.conn.execute("SELECT username FROM users")}
        self.assertTrue({"chair", "instructor"} <= names)

    def test_demo_instructor_has_a_ready_paper_exam(self):
        # Scanning can be tried right after a fresh start, with a class list so names show.
        row = self.conn.execute("""SELECT s.code, s.roster FROM exam_sessions s JOIN users u ON u.id = s.created_by
                                    WHERE u.username = 'instructor'""").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(len(row["code"]), 6)
        self.assertIn("Ana Reyes", row["roster"])

    def test_seed_items_have_correct_answers(self):
        # Every seeded MCQ answer must be one of its own choices.
        import json
        for choices, answer in self.conn.execute("SELECT choices_json, answer FROM items WHERE item_type = 'mcq'"):
            self.assertIn(answer, json.loads(choices))


class TestSlopComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load_compare().run_all()

    def test_engineered_version_passes_every_check(self):
        failed = [r["check"] for r in self.report["rows"] if not r["engineered"]]
        self.assertEqual(failed, [])

    def test_slop_version_fails_the_important_checks(self):
        slop_failed = {r["check"] for r in self.report["rows"] if not r["slop"]}
        for name in ("Answer key letter matches the shuffled choices",
                     "Rejects topic weights that do not add up to 100%",
                     "Gives a clear error (not a crash) when the bank is too small",
                     "Uses approved items only"):
            self.assertIn(name, slop_failed)
        self.assertLess(self.report["slop_passed"], self.report["engineered_passed"])


if __name__ == "__main__":
    unittest.main()
