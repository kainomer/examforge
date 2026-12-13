"""Quick test: generate straight from chosen lessons, and the approved counts per lesson."""
from services import quick_test
from tests.helpers import AppTestCase


class TestQuickTestService(AppTestCase):
    def test_counts_per_lesson_and_difficulty(self):
        counts = quick_test.lesson_counts(self.conn)
        lesson = counts[self.topics["Lesson 1"]]
        self.assertEqual((lesson["easy"], lesson["average"], lesson["difficult"], lesson["total"]), (6, 6, 6, 18))

    def test_pending_questions_are_not_counted(self):
        lesson = self.topics["Lesson 1"]
        self.conn.execute("UPDATE items SET status = 'pending' WHERE id = "
                          "(SELECT id FROM items WHERE topic_id = ? AND difficulty = 'easy' LIMIT 1)", (lesson,))
        self.assertEqual(quick_test.lesson_counts(self.conn)[lesson]["easy"], 5)

    def test_weights_always_add_up_to_100(self):
        for n in (1, 2, 3, 7):
            weights = quick_test._even_weights(list(range(1, n + 1)))
            self.assertEqual(sum(w["weight"] for w in weights), 100)
            self.assertTrue(all(w["weight"] > 0 for w in weights))


class TestQuickTestApi(AppTestCase):
    def setUp(self):
        super().setUp()
        self.login()
        self.choice = {"topic_ids": [self.topics["Lesson 1"], self.topics["Lesson 2"]],
                       "total_items": 10, "mix": "balanced", "num_sets": 2, "exclude_days": 0}

    def tos_count(self):
        return self.conn.execute("SELECT COUNT(*) FROM tos").fetchone()[0]

    def test_makes_a_test_in_one_step(self):
        res = self.api("POST", "/api/tests/quick", self.choice)
        self.assertEqual(res.status_code, 201, res.get_json())
        test = res.get_json()["test"]
        self.assertEqual(len(test["sets"]), 2)
        self.assertEqual(len(test["sets"][0]["items"]), 10)
        tos = self.conn.execute("SELECT * FROM tos ORDER BY id DESC LIMIT 1").fetchone()
        self.assertTrue(tos["title"].startswith("Quick test: Lesson 1, Lesson 2"))
        self.assertEqual(tos["owner_id"], self.teacher.id)
        self.assertEqual(tos["is_template"], 0)

    def test_same_quick_test_reuses_its_blueprint(self):
        self.api("POST", "/api/tests/quick", self.choice)
        before = self.tos_count()
        res = self.api("POST", "/api/tests/quick", self.choice)
        self.assertEqual(res.status_code, 201)
        self.assertEqual(self.tos_count(), before)

    def test_not_enough_questions_leaves_no_blueprint(self):
        before = self.tos_count()
        res = self.api("POST", "/api/tests/quick", dict(self.choice, total_items=150, mix="difficult"))
        self.assertGreaterEqual(res.status_code, 400)
        self.assertEqual(self.tos_count(), before)

    def test_no_lesson_is_a_clear_error(self):
        res = self.api("POST", "/api/tests/quick", dict(self.choice, topic_ids=[]))
        self.assertEqual(res.status_code, 400)
        self.assertIn("lesson", res.get_json()["error"].lower())

    def test_check_reports_cells_without_saving(self):
        before = self.tos_count()
        res = self.api("POST", "/api/tests/quick/check", self.choice)
        self.assertEqual(res.status_code, 200)
        cells = res.get_json()["cells"]
        self.assertEqual(sum(c["count"] for c in cells), 10)
        self.assertTrue(all(c["ok"] for c in cells))
        self.assertEqual(self.tos_count(), before)

    def test_generate_page_offers_quick_test_with_counts(self):
        page = self.client.get("/generate").get_data(as_text=True)
        self.assertIn("Quick test", page)
        self.assertIn('name="topic_ids"', page)
        self.assertIn("<b>18</b> approved", page)


class TestLocalTimes(AppTestCase):
    def test_saved_utc_times_show_in_philippine_time(self):
        fmt = self.app.jinja_env.filters["dt"]
        self.assertEqual(fmt("2026-12-13 19:12:34", "%b %d, %Y %I:%M %p"), "Dec 14, 2026 03:12 AM")
        self.assertEqual(fmt("2026-12-13", "%b %d, %Y"), "Dec 13, 2026")   # a date alone is not moved
        self.assertEqual(fmt(None), "Never")


class TestQuickBlueprintsHidden(AppTestCase):
    def test_quick_blueprints_are_kept_out_of_the_lists(self):
        self.login()
        self.api("POST", "/api/tests/quick", {"topic_ids": [self.topics["Lesson 1"]], "total_items": 6,
                                              "mix": "balanced", "exclude_days": 0})
        with self.client.session_transaction() as sess:
            sess["user_id"] = self.teacher.id
        page = self.client.get("/tos").get_data(as_text=True)
        self.assertNotIn("Quick test: Lesson 1", page)
        self.assertIn("made by Quick test is hidden", page)
        self.assertIn("Quick test: Lesson 1", self.client.get("/tos?quick=1").get_data(as_text=True))
        self.assertNotIn('data-title="Quick test: Lesson 1"', self.client.get("/generate").get_data(as_text=True))


class TestLocalMonths(AppTestCase):
    def test_early_morning_on_the_first_counts_in_the_new_month(self):
        from datetime import date
        from services import stats_service
        # 2026-11-30 23:30 UTC is 2026-12-01 07:30 in UTC+8
        self.conn.execute("UPDATE items SET created_at = '2026-11-30 23:30:00'")
        self.conn.execute("UPDATE tests SET created_at = '2026-11-30 23:30:00'")
        with self.app.app_context():
            data = stats_service.monthly_activity(self.conn, months=2, today=date(2026, 12, 14))
        total = self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        self.assertEqual(data["labels"], ["Nov", "Dec"])
        self.assertEqual(data["questions"], [0, total])


class TestBlueprintFilters(AppTestCase):
    def test_blueprint_list_has_filters_and_row_data(self):
        self.create_tos(user=self.teacher)
        self.login()
        page = self.client.get("/tos").get_data(as_text=True)
        self.assertIn('id="tf-subject"', page)
        self.assertIn('data-type="own"', page)
        self.assertIn('data-mine="1"', page)
        self.assertIn("lesson 1", page)  # lesson names are searchable
