"""The BSIT subjects that ship with ready (approved) questions."""
from scripts import catalog
from tests.helpers import AppTestCase


class TestCatalog(AppTestCase):
    def test_every_subject_has_three_lessons_of_eight_questions(self):
        subjects = [s for s in catalog.subjects() if "unit" not in s]
        self.assertEqual(len(subjects), 21)
        for s in subjects:
            self.assertEqual(len(s["lessons"]), 3, s["subject"])
            for lesson in s["lessons"]:
                self.assertEqual(len(lesson["questions"]), 8, lesson["name"])

    def test_load_adds_approved_questions_once(self):
        added = catalog.load(self.conn, user=self.chair)
        self.assertEqual(added["subjects"], 22)  # 21 subjects + the uploaded ELEC4 lessons
        self.assertEqual(added["questions"], 504 + 99)
        statuses = {r[0] for r in self.conn.execute("SELECT status FROM items WHERE source = 'catalog'")}
        self.assertEqual(statuses, {"approved"})
        again = catalog.load(self.conn, user=self.chair)
        self.assertEqual(again["subjects"], 0)
        count = self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'catalog'").fetchone()[0]
        self.assertEqual(count, 504 + 99)

    def test_each_subject_gets_a_blueprint_that_can_be_generated(self):
        from services import generator, tos_service
        catalog.load(self.conn, user=self.chair)
        self.assertEqual(catalog.make_blueprints(self.conn, self.chair), 21)
        self.assertEqual(catalog.make_blueprints(self.conn, self.chair), 0)  # not twice
        row = self.conn.execute("SELECT id FROM tos WHERE title = 'Quiz: Networking 1'").fetchone()
        self.assertTrue(all(c["ok"] for c in tos_service.availability(self.conn, tos_service.get_tos(self.conn, row["id"]))))

    def test_uploaded_lessons_go_under_their_own_unit(self):
        catalog.load(self.conn, user=self.chair)
        row = self.conn.execute(
            """SELECT p.name, t.subject, COUNT(i.id) FROM topics t JOIN topics p ON p.id = t.parent_id
               JOIN items i ON i.topic_id = t.id WHERE t.name = 'OOP Concepts' GROUP BY t.id""").fetchone()
        self.assertEqual(tuple(row), ("Unit 1: Python Basics", "ELEC4 Python Programming", 23))


class TestCatalogOnStart(AppTestCase):
    def test_app_start_adds_missing_subjects_once(self):
        import factory
        from flask import Flask
        app = Flask("x")
        factory._add_new_catalog_subjects(app, self.conn)
        first = self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'catalog'").fetchone()[0]
        self.assertEqual(first, 504 + 99)
        factory._add_new_catalog_subjects(app, self.conn)  # second start adds nothing
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'catalog'").fetchone()[0], first)
