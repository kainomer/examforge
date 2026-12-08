"""REST API endpoints through the Flask test client: status codes, JSON bodies,
validation, roles, CSRF and the single error format."""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from models.exceptions import TriviaServiceError
from tests.helpers import AppTestCase


class TestAuthAPI(AppTestCase):
    def test_requires_sign_in(self):
        res = self.client.get("/api/items")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.get_json(), {"error": "Sign in first."})

    def test_login_success_and_failure(self):
        bad = self.login(password="nope")
        self.assertEqual(bad.status_code, 401)
        self.assertIn("error", bad.get_json())
        good = self.login()
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.get_json()["user"]["role"], "instructor")
        self.assertNotIn("password_hash", good.get_json()["user"])
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

    def test_csrf_token_required_for_changes(self):
        self.login()
        res = self.client.post("/api/items", json={"stem": "x"})        # no X-CSRF-Token header
        self.assertEqual(res.status_code, 403)
        self.assertIn("CSRF", res.get_json()["error"])

    def test_health_is_public(self):
        self.assertEqual(self.client.get("/api/health").get_json()["status"], "ok")

    def test_logout(self):
        self.login()
        self.assertEqual(self.api("POST", "/api/auth/logout").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)


class TestItemsAPI(AppTestCase):
    def body(self, **kw):
        data = {"item_type": "mcq", "topic_id": self.topics["Lesson 1"], "stem": "Which keyword starts a loop over items?",
                "choices": ["for", "loop", "each"], "answer": "for", "difficulty": "easy"}
        data.update(kw)
        return data

    def test_crud_flow(self):
        self.login()
        created = self.api("POST", "/api/items", self.body())
        self.assertEqual(created.status_code, 201)
        item = created.get_json()["item"]
        self.assertEqual(item["status"], "pending")
        got = self.client.get(f"/api/items/{item['id']}")
        self.assertEqual(got.status_code, 200)
        updated = self.api("PUT", f"/api/items/{item['id']}", {"difficulty": "average"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["item"]["difficulty"], "average")
        self.assertEqual(self.api("DELETE", f"/api/items/{item['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/items/{item['id']}").status_code, 404)

    def test_validation_errors_are_400_with_one_format(self):
        self.login()
        res = self.api("POST", "/api/items", self.body(answer="while"))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(list(res.get_json()), ["error"])
        res = self.api("POST", "/api/items", self.body(stem="short"))
        self.assertEqual(res.status_code, 400)
        res = self.client.open("/api/items", method="POST", data="not json",
                               headers={"X-CSRF-Token": self.token, "Content-Type": "text/plain"})
        self.assertEqual(res.status_code, 400)

    def test_duplicate_is_409(self):
        self.login()
        self.api("POST", "/api/items", self.body())
        res = self.api("POST", "/api/items", self.body())
        self.assertEqual(res.status_code, 409)
        self.assertIn("duplicate_of", res.get_json()["details"])

    def test_list_filters_and_bad_filter(self):
        self.login()
        res = self.client.get(f"/api/items?topic_id={self.topics['Unit A']}&difficulty=easy&limit=5&page=2")
        data = res.get_json()
        self.assertEqual(data["total"], 12)
        self.assertEqual(data["page"], 2)
        self.assertEqual(self.client.get("/api/items?status=lost").status_code, 400)

    def test_other_instructor_cannot_edit_403(self):
        self.login()
        item_id = self.api("POST", "/api/items", self.body()).get_json()["item"]["id"]
        self.login("teacher.two")
        self.assertEqual(self.api("PUT", f"/api/items/{item_id}", {"difficulty": "easy"}).status_code, 403)

    def test_review_is_chair_only(self):
        self.login()
        item_id = self.api("POST", "/api/items", self.body()).get_json()["item"]["id"]
        self.assertEqual(self.api("PUT", f"/api/items/{item_id}/review", {"status": "approved"}).status_code, 403)
        self.login("chair.one")
        res = self.api("PUT", f"/api/items/{item_id}/review", {"status": "approved", "note": ""})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["item"]["status"], "approved")
        self.assertEqual(self.client.get(f"/api/items/{item_id}/usage").get_json(), {"usage": []})

    def test_chair_approves_several_items_at_once(self):
        self.login()
        ids = [self.api("POST", "/api/items", self.body(stem=f"Bulk question number {n} about lists?")).get_json()["item"]["id"]
               for n in range(3)]
        self.assertEqual(self.api("PUT", "/api/items/review", {"ids": ids}).status_code, 403)
        self.login("chair.one")
        res = self.api("PUT", "/api/items/review", {"ids": ids[:2] + [ids[0], 999999]})
        self.assertEqual(res.get_json(), {"approved": 2})
        statuses = [self.client.get(f"/api/items/{i}").get_json()["item"]["status"] for i in ids]
        self.assertEqual(statuses, ["approved", "approved", "pending"])
        self.assertEqual(self.api("PUT", "/api/items/review", {"ids": []}).status_code, 400)
        waiting = self.client.get("/api/items?status=pending&subject=No+such+subject").get_json()
        self.assertEqual(waiting["total"], 0)


class TestTosAndTestsAPI(AppTestCase):
    def tos_body(self, **kw):
        data = {"title": "Quiz on lessons", "total_items": 12,
                "topic_weights": [{"topic_id": self.topics["Unit A"], "weight": 100}],
                "difficulty_split": {"easy": 50, "average": 25, "difficult": 25}}
        data.update(kw)
        return data

    def test_tos_create_preview_update_delete(self):
        self.login()
        res = self.api("POST", "/api/tos", self.tos_body())
        self.assertEqual(res.status_code, 201)
        tos_id = res.get_json()["tos"]["id"]
        preview = self.client.get(f"/api/tos/{tos_id}?exclude_days=0").get_json()
        self.assertEqual(sum(c["count"] for c in preview["cells"]), 12)
        self.assertTrue(all(c["ok"] for c in preview["cells"]))
        self.assertEqual(self.api("PUT", f"/api/tos/{tos_id}", {"total_items": 10}).get_json()["tos"]["total_items"], 10)
        self.assertEqual(self.api("DELETE", f"/api/tos/{tos_id}").status_code, 204)

    def test_tos_weights_must_total_100(self):
        self.login()
        res = self.api("POST", "/api/tos", self.tos_body(topic_weights=[{"topic_id": self.topics["Unit A"], "weight": 90}]))
        self.assertEqual(res.status_code, 400)
        self.assertIn("100%", res.get_json()["error"])

    def test_generate_and_read_test(self):
        self.login()
        tos_id = self.api("POST", "/api/tos", self.tos_body()).get_json()["tos"]["id"]
        res = self.api("POST", "/api/tests", {"tos_id": tos_id, "num_sets": 2, "exclude_days": 0, "seed": 42})
        self.assertEqual(res.status_code, 201)
        test = res.get_json()["test"]
        self.assertEqual(len(test["sets"]), 2)
        key = self.client.get(f"/api/tests/{test['id']}/sets/B/key").get_json()
        self.assertEqual(len(key["answer_key"]), 12)
        hidden = self.client.get(f"/api/tests/{test['id']}?key=0").get_json()["test"]
        self.assertNotIn("answer_key", hidden["sets"][0])
        self.assertEqual(self.client.get(f"/api/tests/{test['id']}/sets/Z/key").status_code, 404)
        self.assertEqual(len(self.client.get("/api/tests").get_json()["tests"]), 1)
        self.assertEqual(self.api("DELETE", f"/api/tests/{test['id']}").status_code, 204)

    def test_generate_short_bank_is_409(self):
        self.login()
        tos_id = self.api("POST", "/api/tos", self.tos_body(total_items=100)).get_json()["tos"]["id"]
        res = self.api("POST", "/api/tests", {"tos_id": tos_id, "exclude_days": 0})
        self.assertEqual(res.status_code, 409)
        self.assertIn("Not enough approved items", res.get_json()["error"])

    def test_generate_requires_tos(self):
        self.login()
        self.assertEqual(self.api("POST", "/api/tests", {}).status_code, 400)
        self.assertEqual(self.api("POST", "/api/tests", {"tos_id": 999}).status_code, 404)


class TestPipelineAndOtherAPI(AppTestCase):
    CSV = ("item_type,topic,stem,choices,answer,difficulty,bloom,points\n"
           "mcq,Lesson 1,Which function returns the length of a list?,len()|size()|count(),len(),easy,remember,1\n"
           "tf,Lesson 2,,,True,easy,remember,1\n")

    def test_csv_upload_runs_pipeline(self):
        self.login()
        res = self.api("POST", "/api/pipeline/run",
                       data={"file": (io.BytesIO(self.CSV.encode()), "items.csv")},
                       content_type="multipart/form-data")
        self.assertEqual(res.status_code, 201)
        run = res.get_json()["run"]
        self.assertEqual((run["records_in"], run["records_out"], run["rejected"]), (2, 1, 1))
        latest = self.client.get("/api/pipeline/runs/latest").get_json()["run"]
        self.assertEqual(latest["id"], run["run_id"])
        self.assertEqual(self.client.get("/api/pipeline/runs/9999").status_code, 404)

    def test_upload_must_be_csv(self):
        self.login()
        res = self.api("POST", "/api/pipeline/run", data={"file": (io.BytesIO(b"x"), "items.txt")},
                       content_type="multipart/form-data")
        self.assertEqual(res.status_code, 400)

    @mock.patch("services.trivia.TriviaClient.fetch")
    def test_trivia_import_success_and_failure(self, fetch):
        self.login()
        fetch.return_value = [{"item_type": "tf", "topic": "Computer Science Trivia", "stem": "A byte has eight bits in it.",
                               "choices": "", "answer": "True", "difficulty": "easy", "bloom": "remember",
                               "points": "1", "source": "opentdb"}]
        res = self.api("POST", "/api/pipeline/run", {"source": "trivia", "amount": 1})
        self.assertEqual(res.status_code, 201)
        fetch.side_effect = TriviaServiceError("Open Trivia DB is unavailable right now. Try again later.")
        res = self.api("POST", "/api/pipeline/run", {"source": "trivia", "amount": 1})
        self.assertEqual(res.status_code, 502)
        self.assertIn("unavailable", res.get_json()["error"])
        self.assertEqual(self.api("POST", "/api/pipeline/run", {"source": "trivia", "amount": 99}).status_code, 400)

    @mock.patch("services.trivia.TriviaClient.fetch", side_effect=TriviaServiceError("Open Trivia DB took too long to answer."))
    def test_trivia_preview_failure_is_friendly(self, _fetch):
        self.login()
        res = self.client.get("/api/external/trivia/preview")
        self.assertEqual(res.status_code, 502)
        self.assertEqual(list(res.get_json()), ["error"])

    def test_users_endpoints_are_chair_only(self):
        self.login()
        self.assertEqual(self.client.get("/api/users").status_code, 403)
        self.login("chair.one")
        res = self.api("POST", "/api/users", {"username": "maria.chair", "full_name": "Maria Chair",
                                              "email": "maria@examforge.test", "password": "Chair2026x", "role": "chair"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["user"]["role"], "chair")
        bad = self.api("POST", "/api/users", {"username": "x", "full_name": "", "email": "bad", "password": "1"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("username", bad.get_json()["details"])
        new_id = res.get_json()["user"]["id"]
        self.assertEqual(self.api("DELETE", f"/api/users/{new_id}").status_code, 204)

    def test_topics_and_stats(self):
        self.login("chair.one")
        self.assertEqual(len(self.client.get("/api/topics?tree=1").get_json()["topics"]), 3)
        res = self.api("POST", "/api/topics", {"name": "Lesson 4", "parent_id": self.topics["Unit B"]})
        self.assertEqual(res.status_code, 201)
        sub = self.client.get(f"/api/topics/{self.topics['Unit B']}").get_json()["topic"]["subtree_ids"]
        self.assertEqual(len(sub), 3)
        stats = self.client.get("/api/stats/summary").get_json()
        self.assertEqual(stats["summary"]["items_approved"], 54)
        self.assertIn("coverage", self.client.get("/api/stats/coverage").get_json())
        self.assertEqual(self.client.get("/api/nothing-here").status_code, 404)


class TestHostSecretGuard(unittest.TestCase):
    """On Railway or Render the app must not start with the development SECRET_KEY."""

    def test_refuses_default_secret_on_a_host(self):
        from config import TestConfig
        from factory import create_app
        db_path = str(Path(tempfile.mkdtemp()) / "guard.db")
        with mock.patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "production"}):
            with self.assertRaises(RuntimeError):
                create_app(TestConfig, TESTING=False, SECRET_KEY="dev-only-change-me", DATABASE_PATH=db_path)
            app = create_app(TestConfig, TESTING=False, SECRET_KEY="a-long-random-secret", DATABASE_PATH=db_path)
        self.assertEqual(app.test_client().get("/api/health").status_code, 200)
