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
        self.assertIn("No answers were found", ctx.exception.message)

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


class TestImportPage(AppTestCase):
    def sign_in(self, username="teacher.one"):
        self.form_post("/login", {"username": username, "password": PASSWORD})

    def upload(self, filename="quiz.txt", data=TEXT.encode(), **fields):
        form = {"source": "file", "topic_id": str(self.topics["Lesson 1"]), "difficulty": "average",
                "bloom": "remember", "file": (io.BytesIO(data), filename)}
        form.update(fields)
        return self.form_post("/import", form, content_type="multipart/form-data")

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
        self.assertIn(b"Review them now", page)
        page = self.client.get(self.upload("q.xlsx", excel_template()).headers["Location"]).data
        self.assertIn(b"No new questions were added", page)
        self.assertIn(b"Already in the question bank", page)

    def test_bad_upload_shows_reason(self):
        self.sign_in()
        self.upload("old.ppt", b"binary")
        self.assertIn(b"saved in the new format", self.client.get("/import").data)
        self.upload(topic_id="")
        self.assertIn(b"Choose the topic", self.client.get("/import").data)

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
        self.upload(topic_id="new", new_subject="", new_lesson="Parts of the Cell")
        self.assertIn(b"Type the subject", self.client.get("/import").data)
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
        res = self.form_post("/import", form, content_type="multipart/form-data")
        self.assertIn("/import/done/", res.headers["Location"])
        rows = self.conn.execute("SELECT difficulty FROM items WHERE source = 'file'").fetchall()
        self.assertEqual(len(rows), 3)
        form["pasted"] = "   "
        self.form_post("/import", form, content_type="multipart/form-data")
        self.assertIn(b"type or paste your questions", self.client.get("/import").data)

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
