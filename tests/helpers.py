"""Shared fixtures for the unit tests: a temporary database with a small,
known data set, plus helpers to sign in and call the API with a CSRF token."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from config import TestConfig
from db import connect, init_schema
from factory import create_app
from models.user import Instructor, ProgramChair

PASSWORD = "Secret123"
DIFFS = ("easy", "average", "difficult")


def make_items(conn, topic_id, author_id, per_level=6, status="approved", tag="", item_type="mcq"):
    """Insert simple, unique MCQ/TF/ID items for one topic. Returns the new ids."""
    ids = []
    for diff in DIFFS:
        for n in range(per_level):
            kind = ("mcq", "tf", "identification")[n % 3] if item_type == "mix" else item_type
            stem = f"Question {tag} topic {topic_id} {diff} number {n} about Python?"
            choices = [f"Right {topic_id}{diff}{n}", f"Wrong A {n}", f"Wrong B {n}", f"Wrong C {n}"] if kind == "mcq" else []
            answer = choices[0] if kind == "mcq" else ("True" if kind == "tf" else f"answer{n}")
            from models.item import normalize_stem
            cur = conn.execute(
                """INSERT INTO items (topic_id, author_id, item_type, stem, stem_key, choices_json, answer,
                                      difficulty, bloom, points, status, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'remember', 1, ?, 'test')""",
                (topic_id, author_id, kind, stem, normalize_stem(stem), json.dumps(choices), answer, diff, status))
            ids.append(cur.lastrowid)
    conn.commit()
    return ids


def build_fixture(conn) -> dict:
    """Two users, a small topic tree (Unit A > L1, L2; Unit B > L3) and 18 approved items per lesson."""
    init_schema(conn)
    users = {}
    for cls, username in ((ProgramChair, "chair.one"), (Instructor, "teacher.one"), (Instructor, "teacher.two")):
        user = cls(None, username, username.replace(".", " ").title(), f"{username}@examforge.test", "IT")
        user.set_password(PASSWORD)
        cur = conn.execute(
            "INSERT INTO users (username, full_name, email, role, department, password_hash) VALUES (?, ?, ?, ?, ?, ?)",
            (user.username, user.full_name, user.email, user.role, user.department, user.password_hash_for_storage()))
        user.id = cur.lastrowid
        users[username] = user
    topics = {}
    for name, parent in (("Unit A", None), ("Lesson 1", "Unit A"), ("Lesson 2", "Unit A"),
                         ("Unit B", None), ("Lesson 3", "Unit B"), ("Computer Science Trivia", None)):
        cur = conn.execute("INSERT INTO topics (name, subject, parent_id) VALUES (?, 'Test', ?)",
                           (name, topics.get(parent)))
        topics[name] = cur.lastrowid
    conn.commit()
    teacher = users["teacher.one"].id
    for lesson in ("Lesson 1", "Lesson 2", "Lesson 3"):
        make_items(conn, topics[lesson], teacher, per_level=6, item_type="mix", tag=lesson)
    return {"users": users, "topics": topics}


class DBTestCase(unittest.TestCase):
    """A fresh temporary SQLite database per test."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="examforge-test-"))
        self.conn = connect(str(self.tmp / "test.db"))
        self.fx = build_fixture(self.conn)
        self.chair = self.fx["users"]["chair.one"]
        self.teacher = self.fx["users"]["teacher.one"]
        self.teacher2 = self.fx["users"]["teacher.two"]
        self.topics = self.fx["topics"]

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class AppTestCase(DBTestCase):
    """DBTestCase plus a Flask app and test client on the same database."""

    def setUp(self):
        super().setUp()
        self.app = create_app(TestConfig, DATABASE_PATH=str(self.tmp / "test.db"),
                              PROCESSED_DIR=self.tmp / "processed", LOG_DIR=self.tmp / "logs",
                              CACHE_DIR=self.tmp / "cache", DATA_DIR=self.tmp)
        self.client = self.app.test_client()
        self.token = None

    def login(self, username="teacher.one", password=PASSWORD):
        res = self.client.post("/api/auth/login", json={"username": username, "password": password})
        if res.status_code == 200:
            self.token = res.get_json()["csrf_token"]
        return res

    def api(self, method, url, json_body=None, **kwargs):
        headers = kwargs.pop("headers", {})
        if self.token:
            headers["X-CSRF-Token"] = self.token
        return self.client.open(url, method=method, json=json_body, headers=headers, **kwargs)

    def form_post(self, url, data, **kwargs):
        with self.client.session_transaction() as sess:
            token = sess.get("_csrf") or "form-token"
            sess["_csrf"] = token
        data = dict(data, csrf_token=token)
        return self.client.post(url, data=data, **kwargs)

    def create_tos(self, total=12, split=(50, 25, 25), weights=None, user=None):
        from services import tos_service
        weights = weights or [{"topic_id": self.topics["Lesson 1"], "weight": 50},
                              {"topic_id": self.topics["Lesson 2"], "weight": 50}]
        return tos_service.create_tos(self.conn, {"title": "Test TOS", "total_items": total,
                                                  "topic_weights": weights,
                                                  "difficulty_split": dict(zip(DIFFS, split))},
                                      user or self.teacher)
