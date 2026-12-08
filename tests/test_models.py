"""Domain classes: User hierarchy, Item hierarchy, TOS rounding, TestSet."""
import random
import unittest

from models.exceptions import (ExamForgeError, InsufficientItemsError, InvalidItemError,
                               NotFoundError, TOSConstraintError, TriviaServiceError,
                               ValidationError)
from models.item import (IdentificationItem, Item, MultipleChoiceItem, TrueFalseItem,
                         item_from_dict, normalize_stem, tidy_stem)
from models.test_set import GeneratedTest, TestSet
from models.tos import TableOfSpecifications, largest_remainder
from models.user import Instructor, ProgramChair, User, user_from_row


class TestUserModel(unittest.TestCase):
    def setUp(self):
        self.chair = ProgramChair(1, "chair", "Ma Lourdes Fernandez", "chair@examforge.test")
        self.teacher = Instructor(2, "teacher", "Juan Dela Cruz", "teacher@examforge.test")

    def test_password_is_hashed_and_checked(self):
        self.teacher.set_password("Secret123")
        self.assertNotIn("Secret123", self.teacher.password_hash_for_storage())
        self.assertTrue(self.teacher.check_password("Secret123"))
        self.assertFalse(self.teacher.check_password("wrong123"))

    def test_private_hash_is_name_mangled(self):
        self.teacher.set_password("Secret123")
        self.assertFalse(hasattr(self.teacher, "__password_hash"))
        self.assertTrue(hasattr(self.teacher, "_User__password_hash"))

    def test_password_rules(self):
        with self.assertRaises(ValidationError):
            User.validate_password("short1")          # 6 characters
        with self.assertRaises(ValidationError):
            User.validate_password("lettersonly")
        User.validate_password("abcdefg1")            # boundary: exactly 8 characters

    def test_polymorphic_permissions(self):
        self.assertTrue(self.chair.can_review())
        self.assertFalse(self.teacher.can_review())
        self.assertTrue(self.chair.can_manage_users())
        self.assertNotEqual(self.chair.dashboard_title(), self.teacher.dashboard_title())
        self.assertIsInstance(self.chair, User)

    def test_email_setter_validates(self):
        self.teacher.email = "  NEW@Examforge.Test "
        self.assertEqual(self.teacher.email, "new@examforge.test")
        with self.assertRaises(ValidationError):
            self.teacher.email = "not-an-email"

    def test_validate_fields_reports_each_error(self):
        errors = User.validate_fields("ab", "x", "bad", "admin")
        self.assertEqual(set(errors), {"username", "full_name", "email", "role"})
        self.assertEqual(User.validate_fields("juan.cruz", "Juan Cruz", "j@x.com", "instructor"), {})

    def test_user_from_row_builds_subclass(self):
        row = {"id": 5, "role": "chair", "username": "c", "full_name": "C D", "email": "c@x.com",
               "department": "", "password_hash": None, "created_at": None}
        self.assertIsInstance(user_from_row(row), ProgramChair)
        self.assertIsNone(user_from_row(None))
        self.assertEqual(self.teacher.initials, "JD")


class TestItemModels(unittest.TestCase):
    def mcq(self, **kw):
        data = dict(stem="Which keyword defines a function?", answer="def",
                    choices=["def", "func", "lambda", "define"], difficulty="easy")
        data.update(kw)
        return MultipleChoiceItem(data.pop("stem"), data.pop("answer"), **data)

    def test_mcq_valid(self):
        item = self.mcq()
        item.validate()
        self.assertEqual(item.answer_label(), "A")

    def test_mcq_answer_must_be_a_choice(self):
        with self.assertRaises(InvalidItemError):
            self.mcq(answer="fn").validate()

    def test_mcq_choice_count_boundaries(self):
        self.mcq(choices=["def", "a", "b"]).validate()                # 3 is the minimum
        with self.assertRaises(InvalidItemError):
            self.mcq(choices=["def", "a"]).validate()                 # 2 is too few
        with self.assertRaises(InvalidItemError):
            self.mcq(choices=["def", "a", "b", "c", "d", "e", "f"]).validate()  # 7 is too many

    def test_mcq_repeated_choices_rejected(self):
        with self.assertRaises(InvalidItemError):
            self.mcq(choices=["def", "DEF", "x"]).validate()

    def test_mcq_shuffle_keeps_answer_label_correct(self):
        item = self.mcq()
        item.validate()
        rng = random.Random(4)
        for _ in range(20):
            order, label = item.shuffled_choices(rng)
            self.assertEqual(order["ABCDEF".index(label)], "def")

    def test_mcq_check_answer_by_letter_or_text(self):
        item = self.mcq()
        self.assertTrue(item.check_answer("A"))
        self.assertTrue(item.check_answer("DEF"))
        self.assertFalse(item.check_answer("B"))

    def test_true_false_normalizes_answer(self):
        item = TrueFalseItem("Python lists are mutable objects.", "t")
        item.validate()
        self.assertEqual(item.answer, "True")
        self.assertTrue(item.check_answer("yes"))
        self.assertFalse(item.check_answer("false"))
        with self.assertRaises(InvalidItemError):
            TrueFalseItem("Python lists are mutable objects.", "maybe").validate()

    def test_identification_accepts_alternatives(self):
        item = IdentificationItem("What stops a recursive function?", "base case|stopping case")
        item.validate()
        self.assertTrue(item.check_answer(" Base Case "))
        self.assertTrue(item.check_answer("stopping case"))
        self.assertEqual(item.answer_label(), "base case")

    def test_shared_validation_in_base_class(self):
        with self.assertRaises(InvalidItemError):
            IdentificationItem("Too short", "x").validate()           # 9 characters
        IdentificationItem("Ten chars!", "x").validate()              # boundary: 10 characters
        with self.assertRaises(InvalidItemError):
            IdentificationItem("What is the answer here?", "x", difficulty="hard").validate()
        with self.assertRaises(InvalidItemError):
            IdentificationItem("What is the answer here?", "x", points=11).validate()

    def test_base_check_answer_must_be_overridden(self):
        with self.assertRaises(NotImplementedError):
            Item("What is the answer here?", "x").check_answer("x")

    def test_factory_builds_each_subclass(self):
        self.assertIsInstance(item_from_dict({"item_type": "mcq", "stem": "s", "answer": "a"}), MultipleChoiceItem)
        self.assertIsInstance(item_from_dict({"item_type": "tf", "stem": "s", "answer": "True"}), TrueFalseItem)
        self.assertIsInstance(item_from_dict({"item_type": "identification", "stem": "s", "answer": "a"}),
                              IdentificationItem)
        with self.assertRaises(InvalidItemError):
            item_from_dict({"item_type": "essay", "stem": "s", "answer": "a"})

    def test_normalize_and_tidy_stem(self):
        self.assertEqual(normalize_stem("  What   IS a Set?? "), "what is a set")
        self.assertEqual(tidy_stem("What  is   printed?\n\n\n\nx = 1   \nif x:\n    print(x)"),
                         "What is printed?\n\nx = 1\nif x:\n    print(x)")


class TestTableOfSpecifications(unittest.TestCase):
    def tos(self, total=40, weights=((1, 50), (2, 50)), split=(30, 50, 20)):
        return TableOfSpecifications("Midterm", total, [{"topic_id": t, "weight": w} for t, w in weights],
                                     dict(zip(("easy", "average", "difficult"), split)))

    def test_cells_add_up_to_total(self):
        cells = self.tos().compute_cells()
        self.assertEqual(sum(c["count"] for c in cells), 40)

    def test_topic_and_level_totals_follow_weights(self):
        tos = self.tos(total=12, split=(50, 25, 25))
        self.assertEqual(tos.topic_totals(), {1: 6, 2: 6})
        self.assertEqual(tos.difficulty_totals(), {"easy": 6, "average": 3, "difficult": 3})

    def test_odd_weights_still_exact(self):
        tos = self.tos(total=7, weights=((1, 33), (2, 33), (3, 34)), split=(34, 33, 33))
        self.assertEqual(sum(tos.topic_totals().values()), 7)
        self.assertEqual(sum(tos.difficulty_totals().values()), 7)

    def test_weights_must_total_100(self):
        with self.assertRaises(TOSConstraintError):
            self.tos(weights=((1, 70), (2, 50))).validate()

    def test_split_must_total_100(self):
        with self.assertRaises(TOSConstraintError):
            self.tos(split=(30, 30, 30)).validate()

    def test_total_item_boundaries(self):
        self.tos(total=5).validate()
        self.tos(total=150).validate()
        for bad in (4, 151, "ten"):
            with self.assertRaises(TOSConstraintError):
                self.tos(total=bad).validate()

    def test_duplicate_topic_rejected(self):
        with self.assertRaises(TOSConstraintError):
            self.tos(weights=((1, 50), (1, 50))).validate()

    def test_largest_remainder(self):
        self.assertEqual(largest_remainder(10, [33, 33, 34]), [3, 3, 4])
        self.assertEqual(sum(largest_remainder(7, [50, 50])), 7)


class TestTestSetAndExceptions(unittest.TestCase):
    def test_test_set_answer_key_and_points(self):
        item = TrueFalseItem("Sets keep only unique values.", "True", item_id=9, points=2)
        test_set = TestSet("A")
        test_set.add(item, ["True", "False"], "True")
        self.assertEqual(test_set.total_points, 2)
        self.assertEqual(test_set.answer_key()[0], {"no": 1, "item_id": 9, "answer": "True", "points": 2})
        self.assertNotIn("answer", test_set.to_dict(include_key=False)["items"][0])
        test = GeneratedTest("T", 1, 1, sets=[test_set])
        self.assertEqual(test.all_item_ids(), {9})

    def test_exception_hierarchy_and_status_codes(self):
        self.assertTrue(issubclass(InvalidItemError, ValidationError))
        self.assertTrue(issubclass(TriviaServiceError, ExamForgeError))
        self.assertEqual(InsufficientItemsError("x").status_code, 409)
        self.assertEqual(NotFoundError("x").status_code, 404)
        self.assertEqual(ValidationError("Bad", {"f": "y"}).to_dict(), {"error": "Bad", "details": {"f": "y"}})


if __name__ == "__main__":
    unittest.main()
