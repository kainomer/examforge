"""Tests for the wrong-result fixes: duplicate keys for code questions,
seed reproducibility, unit-plus-lesson blueprints, one bad import value,
and the pop-up confirmations."""
from db import refresh_stem_keys
from models.exceptions import TOSConstraintError, ValidationError
from models.item import normalize_stem
from pipeline.acquire import CsvAcquire
from pipeline.run import run_pipeline
from services import generator, tos_service
from tests.helpers import AppTestCase, DBTestCase, PASSWORD

HEADER = "item_type,topic,stem,choices,answer,difficulty,bloom,points\n"


class TestDuplicateKey(DBTestCase):
    def test_code_operators_make_different_questions(self):
        self.assertNotEqual(normalize_stem("What does print(7 // 2) show?"),
                            normalize_stem("What does print(7 % 2) show?"))
        self.assertNotEqual(normalize_stem("What does x[1:] return?"),
                            normalize_stem("What does x[:1] return?"))
        self.assertNotEqual(normalize_stem("What is 2 + 3?"), normalize_stem("What is 2 * 3?"))

    def test_case_spacing_and_end_punctuation_still_match(self):
        self.assertEqual(normalize_stem("  What   IS a Set?? "), "what is a set")
        self.assertEqual(normalize_stem("What is a list, really?"), normalize_stem("what is a list really"))
        self.assertEqual(normalize_stem("What is 2+2?"), normalize_stem("what is 2 + 2"))
        self.assertEqual(normalize_stem('Print "hi".'), normalize_stem("print 'hi'"))

    def test_import_keeps_both_code_questions(self):
        csv_text = (HEADER +
                    "mcq,Lesson 1,What does print(7 // 2) show?,3|1|3.5,3,easy,,1\n"
                    "mcq,Lesson 1,What does print(7 % 2) show?,3|1|3.5,1,easy,,1\n")
        summary = run_pipeline(self.conn, CsvAcquire(text=csv_text), self.tmp / "p", user=self.teacher)
        self.assertEqual(summary["records_out"], 2)

    def test_old_keys_are_refreshed(self):
        item_id = self.conn.execute("SELECT id FROM items LIMIT 1").fetchone()["id"]
        self.conn.execute("UPDATE items SET stem = ?, stem_key = ? WHERE id = ?",
                          ("What does x[1:] return?", "what does x 1 return", item_id))
        self.assertGreaterEqual(refresh_stem_keys(self.conn), 1)
        key = self.conn.execute("SELECT stem_key FROM items WHERE id = ?", (item_id,)).fetchone()[0]
        self.assertEqual(key, normalize_stem("What does x[1:] return?"))


class TestSeedRebuild(AppTestCase):
    def test_same_seed_after_saving_gives_same_items(self):
        tos_id = self.create_tos()
        first = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=0, seed=42)
        again = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=0, seed=42,
                                   save=False)
        self.assertEqual(first.sets[0].item_ids(), again.sets[0].item_ids())

    def test_text_seed_is_a_clear_error(self):
        tos_id = self.create_tos()
        with self.assertRaises(ValidationError):
            generator.generate(self.conn, tos_id, self.teacher, seed="abc", save=False)


class TestUnitAndLesson(AppTestCase):
    def overlap_weights(self):
        return [{"topic_id": self.topics["Unit A"], "weight": 50},
                {"topic_id": self.topics["Lesson 1"], "weight": 50}]

    def test_unit_with_its_own_lesson_is_refused(self):
        with self.assertRaises(TOSConstraintError) as ctx:
            self.create_tos(weights=self.overlap_weights())
        self.assertIn("Lesson 1", ctx.exception.message)

    def test_unit_with_other_units_lesson_is_fine(self):
        self.create_tos(weights=[{"topic_id": self.topics["Unit A"], "weight": 50},
                                 {"topic_id": self.topics["Lesson 3"], "weight": 50}])

    def test_old_overlapping_blueprint_cannot_generate(self):
        tos_id = self.create_tos()
        self.conn.execute("UPDATE tos SET topic_weights_json = ? WHERE id = ?",
                          (__import__("json").dumps(self.overlap_weights()), tos_id))
        with self.assertRaises(TOSConstraintError):
            generator.generate(self.conn, tos_id, self.teacher, save=False)


class TestOneBadValue(DBTestCase):
    def test_superscript_points_skip_only_that_row(self):
        csv_text = (HEADER +
                    "mcq,Lesson 1,Which method sorts a list in place?,sort()|sorted()|order(),sort(),easy,,²\n"
                    "tf,Lesson 2,Tuples can be changed after they are created.,,False,average,,1\n")
        summary = run_pipeline(self.conn, CsvAcquire(text=csv_text), self.tmp / "p", user=self.teacher)
        self.assertNotEqual(summary["status"], "failed")
        self.assertEqual(summary["records_out"], 1)
        self.assertEqual(summary["rejected"], 1)


class TestConfirmations(AppTestCase):
    def test_success_message_is_marked_as_a_pop_up(self):
        res = self.client.post("/login", data={"username": "teacher.one", "password": PASSWORD},
                               follow_redirects=True)
        html = res.get_data(as_text=True)
        self.assertIn("data-flash-toast", html)
        self.assertIn("Welcome back", html)


class TestDashboardAndLogin(AppTestCase):
    def test_login_page_has_no_sign_in_notice(self):
        res = self.client.get("/dashboard", follow_redirects=True)
        self.assertIn("/login", res.request.path)
        self.assertNotIn("Please sign in to continue", res.get_data(as_text=True))

    def test_dashboard_for_instructor_and_chair(self):
        for username in ("teacher.one", "chair.one"):
            self.client.post("/login", data={"username": username, "password": PASSWORD})
            html = self.client.get("/dashboard").get_data(as_text=True)
            for part in ("Questions by subject", "Recently created tests", "Keep going!", "Ctrl + K", "side-divider"):
                self.assertIn(part, html)
            self.client.post("/logout")

    def test_subject_share_adds_up_to_100(self):
        from services import stats_service
        data = stats_service.questions_by_subject(self.conn)
        self.assertEqual(sum(p["pct"] for p in data["parts"]), 100)
        self.assertEqual(data["total"], self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])
        ranges = stats_service.activity_ranges(self.conn)
        self.assertEqual(len(ranges["1y"]["labels"]), 12)
