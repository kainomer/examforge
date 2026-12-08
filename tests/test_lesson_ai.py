"""Generating exam items from an uploaded lesson file with Gemini.

The Gemini API is never called for real: requests.post is mocked. Word and
PowerPoint files are built in memory so the text extraction is tested for real."""
import io
import json

import requests
import unittest
import zipfile
from unittest import mock

from models.exceptions import AIDraftServiceError, LessonFileError, ValidationError
from services.gemini import GeminiDrafter
from services.lesson_reader import MIN_TEXT_CHARS, read_lesson
from tests.helpers import AppTestCase, PASSWORD

LESSON_TEXT = ("A Python list is an ordered, changeable collection written with square brackets. "
               "Lists can hold items of different types. The append() method adds one item to the end, "
               "and len() returns how many items a list holds. Lists are indexed from zero. ") * 2

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def make_docx(paragraphs) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def make_pptx(slides) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, lines in enumerate(slides, start=1):
            paras = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in lines)
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:p="p" xmlns:a="{A_NS}"><a:txBody>{paras}</a:txBody></p:sld>')
    return buf.getvalue()


def gemini_reply(items) -> mock.Mock:
    reply = mock.Mock(status_code=200)
    reply.raise_for_status.return_value = None
    reply.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(items)}]}}]}
    return reply


GOOD_ITEMS = [
    {"item_type": "mcq", "stem": "Which method adds one item to the end of a Python list?",
     "choices": ["append()", "add()", "push()", "insert_end()"], "answer": "append()",
     "difficulty": "easy", "bloom": "remember"},
    {"item_type": "tf", "stem": "Python lists are indexed starting from one.", "choices": [],
     "answer": "False", "difficulty": "average", "bloom": "understand"},
]


class TestLessonReader(unittest.TestCase):
    def test_reads_word_paragraphs(self):
        lesson = read_lesson("Lesson 3 Lists.DOCX", make_docx(["Python Lists", LESSON_TEXT]))
        self.assertFalse(lesson.is_inline)
        self.assertTrue(lesson.text.startswith("Python Lists\n"))
        self.assertIn("append()", lesson.text)

    def test_reads_powerpoint_slides_in_order(self):
        data = make_pptx([["Slide one title", LESSON_TEXT]] + [[f"Point {n}"] for n in range(2, 12)])
        lesson = read_lesson("week3.pptx", data)
        self.assertIn("Slide 1:\nSlide one title", lesson.text)
        # slide 10 must come after slide 2 (numeric order, not text order)
        self.assertLess(lesson.text.index("Slide 2:"), lesson.text.index("Slide 10:"))

    def test_pdf_and_images_are_sent_as_files(self):
        lesson = read_lesson("notes.pdf", b"%PDF-1.4 fake")
        self.assertTrue(lesson.is_inline)
        self.assertEqual(lesson.mime_type, "application/pdf")
        self.assertEqual(read_lesson("board.JPG", b"\xff\xd8").mime_type, "image/jpeg")

    def test_plain_text(self):
        self.assertIn("square brackets", read_lesson("lesson.md", LESSON_TEXT.encode()).text)

    def test_rejects_bad_files(self):
        with self.assertRaises(LessonFileError):
            read_lesson("old.doc", b"binary")
        with self.assertRaises(LessonFileError):
            read_lesson("empty.pdf", b"")
        with self.assertRaises(LessonFileError):
            read_lesson("short.txt", b"Too short.")
        with self.assertRaises(LessonFileError):
            read_lesson("broken.docx", b"not a zip")
        with self.assertRaises(LessonFileError):
            read_lesson("huge.pdf", b"x" * (10 * 1024 * 1024 + 1))
        self.assertGreater(MIN_TEXT_CHARS, 0)


class TestGenerateFromLesson(unittest.TestCase):
    def setUp(self):
        self.lesson = read_lesson("lists.txt", LESSON_TEXT.encode())

    def test_inactive_without_key(self):
        with self.assertRaises(AIDraftServiceError):
            GeminiDrafter("", "m").generate_from_lesson(self.lesson, "Lists", 5, "mixed", ["mcq"])

    def test_validates_options_before_calling_gemini(self):
        drafter = GeminiDrafter("test-key", "m")
        with mock.patch("services.gemini.requests.post") as post:
            for args in ((5, "mixed", []), (0, "mixed", ["mcq"]), (31, "mixed", ["mcq"]),
                         ("ten", "mixed", ["mcq"]), (5, "extreme", ["mcq"])):
                with self.assertRaises(ValidationError):
                    drafter.generate_from_lesson(self.lesson, "Lists", *args)
            post.assert_not_called()

    @mock.patch("services.gemini.requests.post")
    def test_text_lesson_goes_in_the_prompt(self, post):
        post.return_value = gemini_reply(GOOD_ITEMS)
        rows = GeminiDrafter("test-key", "m").generate_from_lesson(
            self.lesson, "Lists", 2, "mixed", ["mcq", "tf"], "any")
        sent = post.call_args.kwargs["json"]
        prompt = sent["contents"][0]["parts"][0]["text"]
        self.assertIn("write exactly 2 exam items", prompt)
        self.assertIn("square brackets", prompt)
        self.assertEqual(sent["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "test-key")
        self.assertEqual([r["item_type"] for r in rows], ["mcq", "tf"])
        self.assertEqual(rows[0]["choices"], "append()|add()|push()|insert_end()")
        self.assertEqual(rows[1]["difficulty"], "average")
        self.assertTrue(all(r["source"] == "lesson" and r["topic"] == "Lists" for r in rows))

    @mock.patch("services.gemini.requests.post")
    def test_pdf_lesson_is_attached(self, post):
        post.return_value = gemini_reply(GOOD_ITEMS[:1])
        GeminiDrafter("k", "m").generate_from_lesson(read_lesson("a.pdf", b"%PDF"), "Lists", 1, "easy", ["mcq"])
        parts = post.call_args.kwargs["json"]["contents"][0]["parts"]
        self.assertEqual(parts[1]["inline_data"]["mime_type"], "application/pdf")
        self.assertEqual(parts[1]["inline_data"]["data"], "JVBERg==")  # base64 of %PDF

    def test_parse_forces_the_requested_options(self):
        text = json.dumps([dict(GOOD_ITEMS[0], difficulty="difficult", bloom="analyze", item_type="essay")] * 3)
        rows = GeminiDrafter.parse_lesson(text, "Lists", ["mcq"], "easy", "remember", 2)
        self.assertEqual(len(rows), 2)  # never more than asked for
        self.assertEqual({(r["item_type"], r["difficulty"], r["bloom"]) for r in rows}, {("mcq", "easy", "remember")})
        with self.assertRaises(AIDraftServiceError):
            GeminiDrafter.parse_lesson("[]", "Lists", ["mcq"], "easy", "any", 2)

    @mock.patch("services.gemini.requests.post")
    def test_rate_limit_message(self, post):
        post.return_value = mock.Mock(status_code=429)
        with self.assertRaises(AIDraftServiceError) as ctx:
            GeminiDrafter("k", "m").generate_from_lesson(self.lesson, "Lists", 3, "mixed", ["tf"])
        self.assertIn("limit", ctx.exception.message)


    @mock.patch("services.gemini.time.sleep")
    @mock.patch("services.gemini.requests.post")
    def test_busy_gemini_is_retried_then_backup_model_used(self, post, _sleep):
        busy = mock.Mock(status_code=503)
        post.side_effect = [busy, busy, gemini_reply(GOOD_ITEMS[:1])]
        rows = GeminiDrafter("k", "gemini-2.5-flash").generate_from_lesson(self.lesson, "Lists", 1, "easy", ["mcq"])
        self.assertEqual(len(rows), 1)
        urls = [c.args[0] for c in post.call_args_list]
        self.assertIn("gemini-2.5-flash:", urls[0])
        self.assertIn("gemini-2.5-flash-lite:", urls[2])

    @mock.patch("services.gemini.time.sleep")
    @mock.patch("services.gemini.requests.post")
    def test_busy_and_slow_gemini_give_clear_messages(self, post, _sleep):
        post.return_value = mock.Mock(status_code=503)
        with self.assertRaises(AIDraftServiceError) as ctx:
            GeminiDrafter("k", "m").generate_from_lesson(self.lesson, "Lists", 1, "easy", ["mcq"])
        self.assertIn("busy", ctx.exception.message)
        self.assertIn("503", ctx.exception.message)
        post.side_effect = requests.Timeout("slow")
        with self.assertRaises(AIDraftServiceError) as ctx:
            GeminiDrafter("k", "m").generate_from_lesson(self.lesson, "Lists", 1, "easy", ["mcq"])
        self.assertIn("too long", ctx.exception.message)

    @mock.patch("services.gemini.requests.post")
    def test_refused_request_shows_googles_reason(self, post):
        refused = mock.Mock(status_code=400)
        refused.json.return_value = {"error": {"message": "API key not valid."}}
        post.return_value = refused
        with self.assertRaises(AIDraftServiceError) as ctx:
            GeminiDrafter("k", "m").generate_from_lesson(self.lesson, "Lists", 1, "easy", ["mcq"])
        self.assertIn("refused", ctx.exception.message)
        self.assertIn("API key not valid.", ctx.exception.message)

class TestLessonImportPage(AppTestCase):
    def sign_in(self):
        self.form_post("/login", {"username": "teacher.one", "password": PASSWORD})

    def upload(self, filename, data, **fields):
        form = {"source": "lesson", "topic_id": str(self.topics["Lesson 1"]), "count": "2",
                "difficulty": "mixed", "item_types": ["mcq", "tf"], "bloom": "any",
                "lesson": (io.BytesIO(data), filename)}
        form.update(fields)
        return self.form_post("/import", form, content_type="multipart/form-data")

    def test_page_explains_setup_when_ai_is_off(self):
        self.sign_in()
        page = self.client.get("/import").data
        self.assertIn(b"Generate questions from a lesson", page)
        self.assertIn(b"GEMINI_API_KEY", page)

    def test_upload_creates_pending_items_through_the_pipeline(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.sign_in()
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.upload("lists.docx", make_docx([LESSON_TEXT]))
        self.assertEqual(res.status_code, 302)
        self.assertIn("/pipeline?run=", res.headers["Location"])
        rows = self.conn.execute("SELECT status, source, author_id FROM items WHERE source = 'lesson'").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["status"] == "pending" and r["author_id"] == self.teacher.id for r in rows))

    def new_topic_upload(self, **fields):
        base = {"topic_id": "new", "new_subject": "General Biology", "new_unit_id": "new",
                "new_unit_name": "Unit 1: The Cell", "new_lesson_name": "Parts of the Cell"}
        base.update(fields)
        return self.upload("cell.txt", LESSON_TEXT.encode(), **base)

    def test_chair_can_file_items_under_a_new_subject(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.form_post("/login", {"username": "chair.one", "password": PASSWORD})
        page = self.client.get("/import").data
        self.assertIn(b'<option value="new">+ New topic', page)
        self.assertIn(b'<optgroup label="Unit A', page)
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.new_topic_upload()
        self.assertIn("/pipeline?run=", res.headers["Location"])
        lesson = self.conn.execute("SELECT * FROM topics WHERE name = 'Parts of the Cell'").fetchone()
        unit = self.conn.execute("SELECT * FROM topics WHERE id = ?", (lesson["parent_id"],)).fetchone()
        self.assertEqual((unit["name"], unit["subject"], lesson["subject"]),
                         ("Unit 1: The Cell", "General Biology", "General Biology"))
        count = self.conn.execute("SELECT COUNT(*) FROM items WHERE topic_id = ?", (lesson["id"],)).fetchone()[0]
        self.assertEqual(count, 2)

    def test_new_topic_under_existing_unit_and_no_topic_left_when_ai_fails(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.form_post("/login", {"username": "chair.one", "password": PASSWORD})
        with mock.patch("services.gemini.requests.post", return_value=mock.Mock(status_code=429)):
            self.new_topic_upload(new_unit_id=str(self.topics["Unit B"]), new_lesson_name="Lesson Four")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM topics WHERE name = 'Lesson Four'").fetchone())
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            self.new_topic_upload(new_unit_id=str(self.topics["Unit B"]), new_lesson_name="Lesson Four")
        row = self.conn.execute("SELECT parent_id FROM topics WHERE name = 'Lesson Four'").fetchone()
        self.assertEqual(row["parent_id"], self.topics["Unit B"])

    def test_new_topic_needs_names(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.form_post("/login", {"username": "chair.one", "password": PASSWORD})
        with mock.patch("services.gemini.requests.post") as post:
            self.new_topic_upload(new_subject="")
            self.assertIn(b"Type the subject", self.client.get("/import").data)
            self.new_topic_upload(new_unit_name="")
            self.assertIn(b"Unit name must be", self.client.get("/import").data)
            post.assert_not_called()

    def test_instructor_can_add_a_new_topic_and_items_stay_pending(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.sign_in()  # instructor
        self.assertIn(b'<option value="new">+ New topic', self.client.get("/import").data)
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.new_topic_upload()
        self.assertIn("/pipeline?run=", res.headers["Location"])
        lesson = self.conn.execute("SELECT id FROM topics WHERE name = 'Parts of the Cell'").fetchone()
        self.assertIsNotNone(lesson)
        statuses = {r[0] for r in self.conn.execute(
            "SELECT status FROM items WHERE topic_id = ?", (lesson["id"],))}
        self.assertEqual(statuses, {"pending"})

    def test_after_generating_each_role_is_shown_where_the_questions_went(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.sign_in()  # instructor: no review queue, so link to their pending items
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.new_topic_upload()
        page = self.client.get(res.headers["Location"]).data
        self.assertIn(b"waiting for the program chair", page)
        self.assertIn(b"status=pending", page)
        self.assertIn(b"mine=1", page)

    def test_after_generating_the_chair_is_sent_to_the_review_queue(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.form_post("/login", {"username": "chair.one", "password": PASSWORD})
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.new_topic_upload()
        page = self.client.get(res.headers["Location"]).data
        self.assertIn(b"Review them now", page)
        self.assertIn(b'href="/review"', page)
        with mock.patch("services.gemini.requests.post", return_value=gemini_reply(GOOD_ITEMS)):
            res = self.new_topic_upload()  # same questions again: all duplicates
        page = self.client.get(res.headers["Location"]).data
        self.assertIn(b"No new questions were saved", page)
        self.assertNotIn(b"Review them now", page)

    def test_bad_file_shows_reason(self):
        self.app.config["GEMINI_API_KEY"] = "test-key"
        self.sign_in()
        res = self.upload("old.doc", b"binary", )
        self.assertEqual(res.status_code, 302)
        page = self.client.get("/import").data
        self.assertIn(b"saved as .docx or .pptx", page)


if __name__ == "__main__":
    unittest.main()
