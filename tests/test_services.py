"""Business logic: topics (recursion), items, TOS availability, the generator,
users and exports."""
import random

from models.exceptions import (AuthenticationError, DuplicateItemError, InsufficientItemsError,
                               InvalidItemError, NotFoundError, PermissionDeniedError,
                               ValidationError)
from models.item import TrueFalseItem
from services import (export_service, generator, item_service, test_service, topic_service,
                      tos_service, user_service)
from tests.helpers import AppTestCase, DBTestCase, make_items


class TestTopicRecursion(DBTestCase):
    def test_leaf_returns_itself(self):
        mapping = topic_service.children_map(self.conn)
        self.assertEqual(topic_service.collect_topic_ids(self.topics["Lesson 1"], mapping), [self.topics["Lesson 1"]])

    def test_unit_collects_all_descendants(self):
        sub = topic_service.create_topic(self.conn, "Lesson 1.1", "", "", self.topics["Lesson 1"])
        mapping = topic_service.children_map(self.conn)
        ids = topic_service.collect_topic_ids(self.topics["Unit A"], mapping)
        self.assertEqual(set(ids), {self.topics["Unit A"], self.topics["Lesson 1"], self.topics["Lesson 2"], sub})

    def test_cycle_does_not_recurse_forever(self):
        self.assertEqual(sorted(topic_service.collect_topic_ids(1, {1: [2], 2: [1]})), [1, 2])

    def test_depth_and_tree(self):
        parents = {self.topics["Lesson 1"]: self.topics["Unit A"]}
        self.assertEqual(topic_service.topic_depth(self.topics["Lesson 1"], parents), 1)
        tree = topic_service.build_tree(topic_service.list_topics(self.conn))
        unit_a = next(t for t in tree if t["name"] == "Unit A")
        self.assertEqual(len(unit_a["children"]), 2)

    def test_create_topic_validation(self):
        with self.assertRaises(ValidationError):
            topic_service.create_topic(self.conn, "ab")
        with self.assertRaises(ValidationError):
            topic_service.create_topic(self.conn, "lesson 1")   # duplicate, any case


class TestItemService(DBTestCase):
    def payload(self, **kw):
        data = {"item_type": "mcq", "topic_id": self.topics["Lesson 1"], "stem": "Which loop runs at least once?",
                "choices": "while\nfor\nnone of them", "answer": "none of them", "difficulty": "average"}
        data.update(kw)
        return data

    def test_instructor_items_wait_for_review(self):
        item_id = item_service.create_item(self.conn, self.payload(), self.teacher)
        self.assertEqual(item_service.get_item(self.conn, item_id)["status"], "pending")

    def test_chair_items_are_approved(self):
        item_id = item_service.create_item(self.conn, self.payload(), self.chair)
        self.assertEqual(item_service.get_item(self.conn, item_id)["status"], "approved")

    def test_duplicate_question_rejected(self):
        item_service.create_item(self.conn, self.payload(), self.teacher)
        with self.assertRaises(DuplicateItemError):
            item_service.create_item(self.conn, self.payload(stem="which LOOP runs at least once"), self.teacher)

    def test_invalid_payload(self):
        with self.assertRaises(InvalidItemError):
            item_service.create_item(self.conn, self.payload(answer="until"), self.teacher)
        with self.assertRaises(ValidationError):
            item_service.create_item(self.conn, self.payload(topic_id=""), self.teacher)

    def test_only_author_or_chair_can_edit(self):
        item_id = item_service.create_item(self.conn, self.payload(), self.teacher)
        with self.assertRaises(PermissionDeniedError):
            item_service.update_item(self.conn, item_id, {"difficulty": "easy"}, self.teacher2)
        updated = item_service.update_item(self.conn, item_id, {"difficulty": "easy"}, self.chair)
        self.assertEqual(updated["difficulty"], "easy")

    def test_review_rules(self):
        item_id = item_service.create_item(self.conn, self.payload(), self.teacher)
        with self.assertRaises(PermissionDeniedError):
            item_service.review_item(self.conn, item_id, "approved", "", self.teacher)
        with self.assertRaises(ValidationError):
            item_service.review_item(self.conn, item_id, "rejected", "no", self.chair)   # reason too short
        reviewed = item_service.review_item(self.conn, item_id, "rejected", "Two answers fit.", self.chair)
        self.assertEqual(reviewed["status"], "rejected")

    def test_delete_and_not_found(self):
        item_id = item_service.create_item(self.conn, self.payload(), self.teacher)
        item_service.delete_item(self.conn, item_id, self.teacher)
        with self.assertRaises(NotFoundError):
            item_service.get_item(self.conn, item_id)

    def test_list_filters_and_paging(self):
        result = item_service.list_items(self.conn, topic_id=self.topics["Unit A"], difficulty="easy", limit=5)
        self.assertEqual(result["total"], 12)          # 6 easy items in each of 2 lessons under Unit A
        self.assertEqual(len(result["items"]), 5)
        self.assertEqual(result["pages"], 3)
        with self.assertRaises(ValidationError):
            item_service.list_items(self.conn, difficulty="extreme")


class TestGenerator(AppTestCase):
    def test_shuffle_mode_same_items_new_order(self):
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=3, exclude_days=0, seed=11)
        ids = [set(s.item_ids()) for s in test.sets]
        self.assertTrue(ids[0] == ids[1] == ids[2])
        self.assertEqual(len(test.sets[0].entries), 12)
        self.assertNotEqual(test.sets[0].item_ids(), test.sets[1].item_ids())

    def test_unique_mode_sets_share_no_items(self):
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=2, mode="unique", exclude_days=0, seed=3)
        self.assertFalse(set(test.sets[0].item_ids()) & set(test.sets[1].item_ids()))

    def test_parts_are_grouped_tf_mcq_identification(self):
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=0, seed=5)
        types = [e["item_type"] for e in test.sets[0].entries]
        order = {"tf": 0, "mcq": 1, "identification": 2}
        self.assertEqual(types, sorted(types, key=order.get))

    def test_same_seed_same_test(self):
        tos_id = self.create_tos(total=12)
        a = generator.generate(self.conn, tos_id, self.teacher, exclude_days=0, seed=77, save=False)
        b = generator.generate(self.conn, tos_id, self.teacher, exclude_days=0, seed=77, save=False)
        self.assertEqual([s.entries for s in a.sets], [s.entries for s in b.sets])

    def test_usage_is_logged_and_recent_items_held_back(self):
        tos_id = self.create_tos(total=12)
        first = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=30, seed=1)
        used = first.all_item_ids()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM item_usage").fetchone()[0], 12)
        second = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=30, seed=2)
        self.assertFalse(used & second.all_item_ids())

    def test_insufficient_items_raise_clear_error(self):
        tos_id = self.create_tos(total=60)            # each lesson has only 18 items
        with self.assertRaises(InsufficientItemsError) as ctx:
            generator.generate(self.conn, tos_id, self.teacher, exclude_days=0)
        self.assertIn("need", ctx.exception.message)
        self.assertTrue(ctx.exception.details)

    def test_allow_reuse_fills_short_cells(self):
        tos_id = self.create_tos(total=24)
        generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=30, seed=1)
        with self.assertRaises(InsufficientItemsError):
            generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=30, seed=2)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=30,
                                  allow_reuse=True, seed=2)
        self.assertEqual(test.item_count, 24)

    def test_input_boundaries(self):
        tos_id = self.create_tos(total=12)
        generator.generate(self.conn, tos_id, self.teacher, num_sets=5, exclude_days=365, allow_reuse=True, save=False)
        for kwargs in ({"num_sets": 0}, {"num_sets": 6}, {"exclude_days": -1}, {"mode": "random"}):
            with self.assertRaises(ValidationError):
                generator.generate(self.conn, tos_id, self.teacher, **kwargs)

    def test_select_for_cells_pure_function(self):
        items = [TrueFalseItem(f"Statement number {i} here.", "True", item_id=i) for i in range(1, 6)]
        chosen, short = generator.select_for_cells([{"topic_id": 1, "difficulty": "easy", "count": 3}],
                                                   {0: items}, {1, 2}, random.Random(1))
        self.assertEqual(short, [])
        self.assertEqual({it.id for it in chosen}, {3, 4, 5})
        chosen, short = generator.select_for_cells([{"topic_id": 1, "difficulty": "easy", "count": 4}],
                                                   {0: items}, {1, 2}, random.Random(1))
        self.assertEqual(short[0]["available"], 3)

    def test_test_service_reads_and_deletes(self):
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=2, exclude_days=0)
        detail = test_service.get_test(self.conn, test.id, self.teacher)
        self.assertEqual(len(detail["sets"]), 2)
        self.assertEqual(detail["sets"][0]["parts"][0]["roman"], "I")
        with self.assertRaises(PermissionDeniedError):
            test_service.get_test(self.conn, test.id, self.teacher2)
        self.assertNotIn("answer", test_service.get_test(self.conn, test.id, include_key=False)["sets"][0]["items"][0])
        test_service.delete_test(self.conn, test.id, self.teacher)
        with self.assertRaises(NotFoundError):
            test_service.get_test(self.conn, test.id)


class TestTOSServiceAndUsers(AppTestCase):
    def test_availability_reports_short_cells(self):
        tos_id = self.create_tos(total=60)
        cells = tos_service.availability(self.conn, tos_service.get_tos(self.conn, tos_id), 0)
        self.assertTrue(any(not c["ok"] for c in cells))

    def test_instructor_cannot_publish_template(self):
        tos_id = tos_service.create_tos(self.conn, {"title": "Quiz", "total_items": 10, "is_template": True,
                                                    "topic_weights": [{"topic_id": self.topics["Lesson 1"], "weight": 100}],
                                                    "difficulty_split": {"easy": 50, "average": 30, "difficult": 20}},
                                        self.teacher)
        self.assertFalse(tos_service.get_tos(self.conn, tos_id).is_template)
        with self.assertRaises(PermissionDeniedError):
            tos_service.delete_tos(self.conn, tos_id, self.teacher2)

    def test_user_registration_and_login(self):
        user = user_service.create_user(self.conn, "new.teacher", "New Teacher", "new@examforge.test", "Passw0rd!")
        self.assertEqual(user.role, "instructor")
        self.assertEqual(user_service.authenticate(self.conn, "NEW.TEACHER", "Passw0rd!").id, user.id)
        with self.assertRaises(AuthenticationError):
            user_service.authenticate(self.conn, "new.teacher", "wrong")
        with self.assertRaises(ValidationError) as ctx:
            user_service.create_user(self.conn, "new.teacher", "Other", "new@examforge.test", "Passw0rd!")
        self.assertIn("username", ctx.exception.details)
        self.assertIn("email", ctx.exception.details)

    def test_exports(self):
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=1, exclude_days=0)
        found = test_service.get_set(self.conn, test.id, "a", self.teacher)
        self.assertTrue(export_service.test_pdf(found["test"], found["set"]).startswith(b"%PDF"))
        self.assertTrue(export_service.test_pdf(found["test"], found["set"], with_key=True).startswith(b"%PDF"))
        self.assertEqual(export_service.pdf_safe("\u201cquote\u201d \u2014 dash"), '"quote" - dash')
        csv_text = export_service.usage_csv(test_service.usage_log(self.conn))
        self.assertTrue(csv_text.startswith("used_at,item_id"))
        self.assertEqual(len(csv_text.strip().splitlines()), 13)

    def test_make_items_helper_counts(self):
        ids = make_items(self.conn, self.topics["Lesson 3"], self.teacher.id, per_level=2, tag="extra")
        self.assertEqual(len(ids), 6)
