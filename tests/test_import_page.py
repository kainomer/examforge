"""Adding questions from a Word, PowerPoint, PDF, Excel or text file.

Word, PowerPoint and Excel files are built in memory; the PDF is made with fpdf2,
so text extraction is tested for real."""
import io
import unittest
import zipfile
from unittest import mock

from fpdf import FPDF

from models.exceptions import ValidationError
from services.question_file import excel_template, parse_questions, read_question_file, read_xlsx, word_template
from tests.helpers import AppTestCase, PASSWORD

TEXT = """Quiz on lists

1. Which function returns the length of a list?
a. len()
b. size()
c. count()
Answer: a

2) A Python list can hold values
of different types.
Ans: T
Difficulty: difficult

3. What method adds one value to the end of a list?
Answer: append
"""
DEFAULTS = {"topic": "Lesson 1", "difficulty": "easy", "bloom": "remember"}


def make_pptx(slides):
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, lines in enumerate(slides, start=1):
            paras = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
            z.writestr(f"ppt/slides/slide{n}.xml", f"<p:sld xmlns:p='urn:p' {ns}><a:txBody>{paras}</a:txBody></p:sld>")
    return buf.getvalue()


def make_pdf(text):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in text.splitlines():
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


class TestQuestionParser(unittest.TestCase):
    def test_numbered_format_gives_each_type(self):
        rows = parse_questions(TEXT, DEFAULTS)
        self.assertEqual([r["item_type"] for r in rows], ["mcq", "tf", "identification"])
        self.assertEqual(rows[0]["choices"], "len()|size()|count()")
        self.assertEqual(rows[0]["answer"], "len()")                      # letter turned into the choice
        self.assertEqual(rows[1]["stem"], "A Python list can hold values of different types.")
        self.assertEqual((rows[1]["answer"], rows[1]["difficulty"]), ("True", "difficult"))
        self.assertEqual((rows[2]["answer"], rows[2]["difficulty"]), ("append", "easy"))
        self.assertTrue(all(r["topic"] == "Lesson 1" and r["source"] == "file" for r in rows))

    def test_word_powerpoint_pdf_and_text_files(self):
        lines = TEXT.splitlines()
        for name, data in (("q.docx", word_template()), ("q.txt", TEXT.encode()),
                           ("q.pptx", make_pptx([lines[:8], lines[8:]])), ("q.pdf", make_pdf(TEXT))):
            with self.subTest(name):
                rows = read_question_file(name, data, "Lesson 1")
                self.assertEqual(len(rows), 3)
                self.assertEqual(rows[0]["item_type"], "mcq")

    def test_excel_rows(self):
        table = read_xlsx(excel_template())
        self.assertEqual(table[0][:6], ["Question", "A", "B", "C", "D", "Answer"])
        rows = read_question_file("q.xlsx", excel_template(), "Lesson 1")
        self.assertEqual([r["item_type"] for r in rows], ["mcq", "tf", "identification"])
        self.assertEqual(rows[0]["answer"], "len()")
        self.assertEqual(rows[0]["_row"], 2)  # Excel row number, for error messages

    def test_lecture_slides_become_questions_with_answers_from_the_file(self):
        slides = [["PART 02 SOAP Web Services", "1. Request Dispatch: Client sends XML message over HTTP network.",
                   "2. Contract Parsing: Server validates payload against WSDL definitions."],
                  ["3. Execution &amp; Response: Backend processes query and returns response.",
                   "PART 03 XML and Databases", "WSDL – An XML file that describes what a web service offers.",
                   "Note: review this before the quiz."]]
        rows = read_question_file("lecture.pptx", make_pptx(slides), "Lesson 1")
        self.assertEqual([r["answer"] for r in rows],
                         ["Request Dispatch", "Contract Parsing", "Execution & Response", "WSDL"])
        for r in rows:
            choices = r["choices"].split("|")
            self.assertEqual((r["item_type"], len(choices)), ("mcq", 4))
            self.assertIn(r["answer"], choices)
            self.assertNotIn(r["answer"], r["stem"])  # the answer is not given away
        self.assertEqual(rows, read_question_file("lecture.pptx", make_pptx(slides), "Lesson 1"))  # same each time
        few = read_question_file("n.txt", b"Kernel: The core of the operating system that manages hardware.",
                                 "Lesson 1")
        self.assertEqual((few[0]["item_type"], few[0]["answer"]), ("identification", "Kernel"))

    def test_notes_without_terms_or_answers_are_explained(self):
        with self.assertRaises(ValidationError) as ctx:
            read_question_file("n.txt", b"1. What is XML?\n2. What is WSDL?", "Lesson 1")
        self.assertIn("none has an answer", ctx.exception.message)

    def test_bad_files_give_clear_reasons(self):
        cases = [("old.doc", b"x", "saved in the new format"), ("q.docx", b"", "empty"),
                 ("q.docx", b"not a zip", "could not be opened"), ("q.txt", b"just some notes", "No questions were found")]
        for name, data, reason in cases:
            with self.subTest(name):
                with self.assertRaises(ValidationError) as ctx:
                    read_question_file(name, data, "Lesson 1")
                self.assertIn(reason, ctx.exception.message)
        with mock.patch("services.question_file.read_xlsx", return_value=[["Pregunta", "Sagot"], ["x", "y"]]):
            with self.assertRaises(ValidationError) as ctx:
                read_question_file("q.xlsx", excel_template(), "Lesson 1")
        self.assertIn("\"Question\" and \"Answer\" are required", ctx.exception.message)


class ImportHelpers:
    """Sign in and upload helpers shared by the import page tests."""

    def sign_in(self, username="teacher.one"):
        self.form_post("/login", {"username": username, "password": PASSWORD})

    def upload(self, filename="quiz.txt", data=TEXT.encode(), **fields):
        form = {"source": "file", "topic_id": str(self.topics["Lesson 1"]), "difficulty": "average",
                "bloom": "remember", "file": (io.BytesIO(data), filename)}
        form.update(fields)
        return self.save(self.form_post("/import", form, content_type="multipart/form-data"))

    def save(self, res):
        """Uploads now stop at a preview; press Save like the user would."""
        if res.status_code == 200 and b"Nothing is saved yet." in res.data:
            return self.form_post("/import/save", {})
        return res


class TestImportPage(ImportHelpers, AppTestCase):
    def test_page_offers_file_upload_templates_and_trivia(self):
        self.sign_in()
        page = self.client.get("/import").data
        for text in (b'value="file"', b".docx,.pptx,.pdf,.xlsx,.txt", b"Word template", b"Excel template",
                     b'value="trivia"', b"Type a question"):
            self.assertIn(text, page)
        self.assertNotIn(b"Gemini", page)
        self.assertNotIn(b"CSV", page)

    def test_templates_download(self):
        self.sign_in()
        for kind in ("docx", "xlsx"):
            res = self.client.get(f"/templates/questions.{kind}")
            self.assertEqual(res.status_code, 200)
            self.assertIn(f"nextest-questions.{kind}", res.headers["Content-Disposition"])
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(res.data)))
        self.assertEqual(self.client.get("/templates/questions.exe").status_code, 404)

    def test_upload_saves_pending_items_under_the_chosen_topic(self):
        self.sign_in()
        res = self.upload()
        self.assertIn("/import/done/", res.headers["Location"])
        rows = self.conn.execute("SELECT item_type, status, topic_id FROM items WHERE source = 'file'").fetchall()
        self.assertEqual(sorted(r["item_type"] for r in rows), ["identification", "mcq", "tf"])
        self.assertTrue(all(r["status"] == "pending" and r["topic_id"] == self.topics["Lesson 1"] for r in rows))
        page = self.client.get(res.headers["Location"]).data  # instructor: link to their pending items
        self.assertIn(b"waiting for the program chair", page)
        self.assertIn(b"mine=1", page)

    def test_chair_is_sent_to_review_and_duplicates_are_explained(self):
        self.sign_in("chair.one")
        page = self.client.get(self.upload("q.xlsx", excel_template()).headers["Location"]).data
        self.assertIn(b"Approve all 3", page)
        page = self.client.get(self.upload("q.xlsx", excel_template()).headers["Location"]).data
        self.assertIn(b"No new questions were added", page)
        self.assertIn(b"Already in the question bank", page)

    def test_bad_upload_shows_reason(self):
        self.sign_in()
        self.assertIn(b"saved in the new format", self.upload("old.ppt", b"binary").data)  # shown right away
        self.assertIn(b"Choose the topic", self.upload(topic_id="").data)

    def test_upload_into_a_new_subject_creates_the_subject_and_lesson(self):
        self.sign_in()
        self.upload(topic_id="new", new_subject="General Biology", new_lesson="Parts of the Cell", new_unit="")
        lesson = self.conn.execute("SELECT * FROM topics WHERE name = 'Parts of the Cell'").fetchone()
        unit = self.conn.execute("SELECT * FROM topics WHERE id = ?", (lesson["parent_id"],)).fetchone()
        self.assertEqual((unit["name"], unit["subject"], lesson["subject"]),
                         ("General Biology", "General Biology", "General Biology"))
        count = self.conn.execute("SELECT COUNT(*) FROM items WHERE topic_id = ?", (lesson["id"],)).fetchone()[0]
        self.assertEqual(count, 3)

    def test_new_subject_needs_names_and_bad_file_leaves_no_topic(self):
        self.sign_in()
        self.assertIn(b"Type the subject", self.upload(topic_id="new", new_subject="", new_lesson="Parts of the Cell").data)
        self.upload("notes.txt", b"no questions here", topic_id="new", new_subject="General Biology",
                    new_lesson="Parts of the Cell")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM topics WHERE name = 'Parts of the Cell'").fetchone())

    def test_generate_and_blueprint_pages_are_grouped_by_subject(self):
        self.sign_in()
        self.upload(topic_id="new", new_subject="General Biology", new_lesson="Parts of the Cell")
        self.create_tos(user=self.teacher)
        page = self.client.get("/generate").data
        self.assertIn(b'id="subject-filter"', page)
        self.assertIn(b'<option value="General Biology">', page)
        self.assertIn(b"Create a blueprint for this subject", page)
        form = self.client.get("/tos/new?subject=General+Biology").data
        self.assertIn(b'value="General Biology"', form)
        self.assertIn(b'data-subject="General Biology"', form)
        self.assertIn(b"Parts of the Cell", form)

    def test_typed_questions_are_saved_without_a_file(self):
        self.sign_in()
        form = {"source": "file", "topic_id": str(self.topics["Lesson 1"]), "difficulty": "easy",
                "bloom": "remember", "pasted": TEXT}
        res = self.save(self.form_post("/import", form, content_type="multipart/form-data"))
        self.assertIn("/import/done/", res.headers["Location"])
        rows = self.conn.execute("SELECT difficulty FROM items WHERE source = 'file'").fetchall()
        self.assertEqual(len(rows), 3)
        form["pasted"] = "   "
        res = self.form_post("/import", form, content_type="multipart/form-data")
        self.assertIn(b"type or paste your questions", res.data)

    def test_pages_show_the_three_steps_and_link_a_new_subject(self):
        self.sign_in()
        self.create_tos(user=self.teacher)
        for url in ("/import", "/generate", "/tos"):
            page = self.client.get(url).data
            self.assertIn(b"Make a blueprint (TOS)", page)
        page = self.client.get("/generate").data
        self.assertIn(b'value="__new"', page)
        self.assertIn(b"Add questions for this subject", page)
        self.assertIn(b'"General Biology"', self.client.get("/import?subject=General+Biology").data)

    def test_lesson_ai_is_gone(self):
        self.sign_in()
        self.assertEqual(self.form_post("/import", {"source": "lesson"}).status_code, 400)
        self.assertEqual(self.client.get("/api/ai/status").status_code, 404)


if __name__ == "__main__":
    unittest.main()


class TestSkippedGroups(ImportHelpers, AppTestCase):
    """Skipped rows are split: ones to fix, and copies that need nothing."""

    def test_copy_in_the_same_file_names_the_saved_row(self):
        self.sign_in()
        text = ("1. What does len() return?\na. the length\nb. the sum\nc. the last item\nAnswer: a\n\n"
                "2. What does len() return?\na. the length\nb. the sum\nc. the last item\nAnswer: a\n\n"
                "3. What keyword makes a function?\na. def\nb. fun\nc. func\n")
        page = self.client.get(self.upload(data=text.encode()).headers["Location"]).get_data(as_text=True)
        self.assertIn("No action needed", page)
        self.assertIn("Same question as row #1", page)
        self.assertIn("Row #1 was saved", page)
        self.assertIn("Need fixing", page)          # question 3 has no answer
        self.assertIn("No answer was given", page)


class TestInlineAnswers(ImportHelpers, AppTestCase):
    """ "Question? (answer)" lines, as teachers often paste them."""

    PASTE = ("Computer Science Fundamentals — 25 Questions\n\n"
             "1. What is an algorithm? (Step-by-step procedure for solving a problem)\n"
             "2. What is O(1) complexity? (Constant time — does not depend on input size)\n"
             "3. What is a stack? (Last In, First Out (LIFO) data structure)\n\n"
             "OOP Concepts — 20 Questions\n\n"
             "1. What is a class? (Blueprint/template for creating objects)\n")

    def test_answer_in_brackets_is_read(self):
        rows = read_question_file("typed.txt", self.PASTE.encode(), "Lesson 1")
        self.assertEqual([(r["stem"], r["answer"]) for r in rows], [
            ("What is an algorithm?", "Step-by-step procedure for solving a problem"),
            ("What is O(1) complexity?", "Constant time — does not depend on input size"),
            ("What is a stack?", "Last In, First Out (LIFO) data structure"),
            ("What is a class?", "Blueprint/template for creating objects")])
        self.assertFalse(any(r.get("_from_notes") for r in rows))  # not turned into "Which term matches..."

    def test_pasted_questions_are_all_saved(self):
        self.sign_in()
        res = self.save(self.form_post("/import", {"source": "file", "topic_id": str(self.topics["Lesson 1"]),
                                                   "difficulty": "average", "bloom": "remember", "pasted": self.PASTE}))
        self.assertIn("/import/done/", res.headers["Location"])
        stems = [r[0] for r in self.conn.execute("SELECT stem FROM items WHERE source = 'file'")]
        self.assertEqual(len(stems), 4)
        self.assertIn("What is a stack?", stems)


class TestBadFormatIsReported(ImportHelpers, AppTestCase):
    """A wrong format is reported question by question, never turned into made-up questions."""

    def test_questions_with_no_answers_are_refused_with_the_reason(self):
        text = ("Computer Science \u2014 25 Questions\n"
                "1. What is O(1) complexity? Constant time \u2014 does not depend on input size\n"
                "2. What is a queue? First In, First Out data structure\n")
        with self.assertRaises(ValidationError) as ctx:
            read_question_file("typed.txt", text.encode(), "Lesson 1")
        self.assertIn("2 question(s) were found, but none has an answer", ctx.exception.message)
        self.assertIn("Nothing was saved", ctx.exception.message)

    def test_some_answered_some_not_lists_the_ones_to_fix(self):
        self.sign_in()
        text = ("1. What is a stack? (Last In, First Out data structure)\n"
                "2. What is a queue?\n"
                "What is a deque? (Double-ended queue)\n"   # no number, but the answer is there: read
                "What is a heap?\n")                          # no number and no answer: reported
        res = self.save(self.form_post("/import", {"source": "file", "topic_id": str(self.topics["Lesson 1"]),
                                                   "difficulty": "average", "bloom": "remember", "pasted": text}))
        page = self.client.get(res.headers["Location"]).get_data(as_text=True)
        self.assertIn("2 questions added", page)
        self.assertIn("Need fixing", page)
        self.assertIn("No answer was given", page)                       # question 2
        self.assertIn("Not read as a question (no number in front)", page)  # the heap line
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'file'").fetchone()[0], 2)


class TestUploadPreview(ImportHelpers, AppTestCase):
    """Uploads are checked first; nothing is saved until Save is pressed."""

    TEXT = ("CS Fundamentals — 3 Questions\n"
            "1. What is an algorithm? (Step-by-step procedure for solving a problem)\n"
            "2. What is a stack? (Last In, First Out data structure)\n"
            "3. What is a queue?\n"
            "OOP Concepts — 2 Questions\n"
            "1. What is a class? (Blueprint for creating objects)\n"
            "2. What is an object? (Instance of a class)\n")

    def post(self, **extra):
        form = {"source": "file", "topic_id": str(self.topics["Lesson 1"]), "difficulty": "average",
                "bloom": "remember", "pasted": self.TEXT, **extra}
        return self.form_post("/import", form)

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'file'").fetchone()[0]

    def test_preview_lists_ready_and_fix_and_saves_nothing(self):
        self.sign_in()
        res = self.post()
        self.assertEqual(res.status_code, 200)  # the preview is shown right away, no redirect
        page = res.get_data(as_text=True)
        self.assertIn("5 questions found. Nothing is saved yet.", page)
        self.assertIn("<b>4</b> ready", page)
        self.assertIn("No answer", page)
        self.assertEqual(self.count(), 0)
        self.form_post("/import/save", {})
        self.assertEqual(self.count(), 4)

    def test_go_back_keeps_the_typed_text(self):
        self.sign_in()
        self.post()
        page = self.client.get("/import/back").get_data(as_text=True)
        self.assertIn("What is a queue?", page)  # the text box is filled in again
        self.assertIn('action="/import"', page)  # sending it again goes to the upload, not /import/back

    def test_error_keeps_the_typed_text(self):
        self.sign_in()
        res = self.form_post("/import", {"source": "file", "topic_id": str(self.topics["Lesson 1"]),
                                         "pasted": "1. What is a class?\n2. What is an object?\n"})
        page = res.get_data(as_text=True)
        self.assertIn("none has an answer", page)
        self.assertIn("2. What is an object?", page)

    def test_headings_become_lessons_and_answers_can_become_choices(self):
        self.sign_in()
        self.post(split_headings="1", make_mcq="1")
        page = self.client.get("/import/preview").get_data(as_text=True)
        self.assertIn("CS Fundamentals", page)
        self.assertIn("Multiple choice", page)
        self.form_post("/import/save", {})
        lesson = self.conn.execute("SELECT * FROM topics WHERE name = 'OOP Concepts'").fetchone()
        base = self.conn.execute("SELECT parent_id FROM topics WHERE id = ?", (self.topics["Lesson 1"],)).fetchone()
        self.assertEqual(lesson["parent_id"], base["parent_id"])  # same unit as the chosen lesson
        rows = self.conn.execute("SELECT item_type, choices_json FROM items WHERE topic_id = ?", (lesson["id"],)).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["item_type"] == "mcq" for r in rows))

    def test_another_user_cannot_save_my_preview(self):
        self.sign_in()
        self.post()
        token = None
        with self.client.session_transaction() as sess:
            token = sess["upload_token"]
        self.client.post("/logout", data={"csrf_token": "form-token"})
        self.sign_in("chair.one")
        with self.client.session_transaction() as sess:
            sess["upload_token"] = token
        self.form_post("/import/save", {})
        self.assertEqual(self.count(), 0)

    def draft_from(self, page):
        import re
        return re.search(r'name="draft" value="([^"]+)"', page).group(1)

    def wipe_server_copies(self):
        import shutil
        shutil.rmtree(self.app.config["CACHE_DIR"] / "uploads", ignore_errors=True)

    def test_save_still_works_after_the_server_lost_its_files(self):
        """A free host wipes its disk on restart; the page's signed copy is used instead."""
        self.sign_in()
        draft = self.draft_from(self.post().get_data(as_text=True))
        self.wipe_server_copies()
        self.form_post("/import/save", {"draft": draft})
        self.assertEqual(self.count(), 4)

    def test_fix_and_back_still_work_after_the_server_lost_its_files(self):
        self.sign_in()
        draft = self.draft_from(self.post().get_data(as_text=True))
        self.wipe_server_copies()
        page = self.form_post("/import/back", {"draft": draft}).get_data(as_text=True)
        self.assertIn("What is a queue?", page)

    def test_a_changed_page_copy_is_refused(self):
        self.sign_in()
        draft = self.draft_from(self.post().get_data(as_text=True))
        self.wipe_server_copies()
        res = self.form_post("/import/save", {"draft": draft[:-3] + "abc"})
        self.assertEqual(self.count(), 0)
        self.assertIn("/import", res.headers["Location"])

    def test_another_user_cannot_use_my_page_copy(self):
        self.sign_in()
        draft = self.draft_from(self.post().get_data(as_text=True))
        self.wipe_server_copies()
        self.client.post("/logout", data={"csrf_token": "form-token"})
        self.sign_in("chair.one")
        self.form_post("/import/save", {"draft": draft})
        self.assertEqual(self.count(), 0)


class TestApproveAll(ImportHelpers, AppTestCase):
    def test_chair_approves_a_whole_upload_in_one_step(self):
        self.sign_in("chair.one")
        done = self.upload().headers["Location"]
        run_id = int(done.rstrip("/").split("/")[-1])
        self.form_post(f"/import/done/{run_id}/approve", {})
        statuses = {r[0] for r in self.conn.execute("SELECT status FROM items WHERE source = 'file'")}
        self.assertEqual(statuses, {"approved"})
        self.assertNotIn(b"Approve all", self.client.get(done).data)  # nothing left to approve

    def test_instructor_cannot_approve(self):
        self.sign_in()
        done = self.upload().headers["Location"]
        self.assertNotIn(b"Approve all", self.client.get(done).data)
        run_id = int(done.rstrip("/").split("/")[-1])
        self.form_post(f"/import/done/{run_id}/approve", {})
        self.assertEqual({r[0] for r in self.conn.execute("SELECT status FROM items WHERE source = 'file'")}, {"pending"})


class TestUnnumberedInlineQuestions(ImportHelpers, AppTestCase):
    """Numbers are often lost when a list is copied from a web page."""

    def test_questions_without_numbers_are_still_read(self):
        from services.question_file import read_question_file, made_from_notes
        text = ("Computer Science Fundamentals \u2014 3 Questions\r\n"
                "What is an algorithm? (Step-by-step procedure for solving a problem)\r\n"
                "What is O(1) complexity? (Constant time \u2014 does not depend on input size)\r\n"
                "What is a stack? (Last In, First Out (LIFO) data structure)\r\n")
        rows = read_question_file("typed.txt", text.encode(), "Lesson 1")
        self.assertEqual(len(rows), 3)
        self.assertFalse(made_from_notes(rows))
        self.assertEqual(rows[1]["answer"], "Constant time \u2014 does not depend on input size")
        self.assertEqual(rows[0]["_heading"], "Computer Science Fundamentals")


class TestFixOnPreview(ImportHelpers, AppTestCase):
    TEXT = ("1. What is a stack? (Last In, First Out data structure)\n"
            "2. What is a queue?\n"
            "3. What is a heap? (Tree-based structure)\n")

    def start(self):
        self.sign_in()
        self.form_post("/import", {"source": "file", "topic_id": str(self.topics["Lesson 1"]),
                                   "difficulty": "average", "bloom": "remember", "pasted": self.TEXT})

    def test_fix_one_question_without_uploading_again(self):
        self.start()
        page = self.client.get("/import/preview").get_data(as_text=True)
        self.assertIn("Fix it here", page)
        res = self.form_post("/import/preview/fix", {"row": "2", "stem": "What is a queue?",
                                                     "answer": "First In, First Out data structure", "choices": ""})
        page = res.get_data(as_text=True)
        self.assertIn('getElementById("row-2")', page)  # the page scrolls to the fixed question
        self.assertIn("<b>3</b> ready", page)
        self.form_post("/import/save", {})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM items WHERE source = 'file'").fetchone()[0], 3)

    def test_fix_can_make_multiple_choice_and_remove(self):
        self.start()
        self.form_post("/import/preview/fix", {"row": "2", "stem": "What is a queue?", "answer": "b",
                                               "choices": "LIFO\nFIFO\nRandom"})
        self.form_post("/import/preview/fix", {"row": "3", "action": "remove"})
        self.form_post("/import/save", {})
        rows = self.conn.execute("SELECT stem, item_type, answer FROM items WHERE source = 'file' ORDER BY id").fetchall()
        self.assertEqual([(r["stem"], r["item_type"], r["answer"]) for r in rows],
                         [("What is a stack?", "identification", "Last In, First Out data structure"),
                          ("What is a queue?", "mcq", "FIFO")])
