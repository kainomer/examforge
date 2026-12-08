"""The Import page: CSV upload and where each role is sent afterwards."""
import io
import unittest

from tests.helpers import AppTestCase, PASSWORD

CSV = ("item_type,topic,stem,choices,answer,difficulty,bloom,points\n"
       "mcq,Lesson 1,Which function returns the length of a list?,len()|size()|count(),len(),easy,remember,1\n"
       "tf,Lesson 2,A Python list can hold values of different types.,,True,easy,remember,1\n")


class TestImportPage(AppTestCase):
    def sign_in(self, username="teacher.one"):
        self.form_post("/login", {"username": username, "password": PASSWORD})

    def upload_csv(self, text=CSV, filename="items.csv"):
        return self.form_post("/import", {"source": "csv", "file": (io.BytesIO(text.encode()), filename)},
                              content_type="multipart/form-data")

    def test_page_offers_typing_csv_and_trivia_without_ai(self):
        self.sign_in()
        page = self.client.get("/import").data
        self.assertIn(b"Type a question", page)
        self.assertIn(b'value="csv"', page)
        self.assertIn(b'value="trivia"', page)
        self.assertNotIn(b"Gemini", page)
        self.assertNotIn(b'value="lesson"', page)

    def test_lesson_source_is_no_longer_accepted(self):
        self.sign_in()
        self.assertEqual(self.form_post("/import", {"source": "lesson"}).status_code, 400)
        self.assertEqual(self.client.get("/api/ai/status").status_code, 404)

    def test_instructor_is_shown_their_pending_questions(self):
        self.sign_in()
        res = self.upload_csv()
        self.assertIn("/pipeline?run=", res.headers["Location"])
        page = self.client.get(res.headers["Location"]).data
        self.assertIn(b"waiting for the program chair", page)
        self.assertIn(b"status=pending", page)
        self.assertIn(b"mine=1", page)

    def test_chair_is_sent_to_review_and_duplicates_are_explained(self):
        self.sign_in("chair.one")
        page = self.client.get(self.upload_csv().headers["Location"]).data
        self.assertIn(b"Review them now", page)
        self.assertIn(b'href="/review"', page)
        page = self.client.get(self.upload_csv().headers["Location"]).data  # same rows again
        self.assertIn(b"No new questions were saved", page)
        self.assertNotIn(b"Review them now", page)

    def test_wrong_file_type_shows_reason(self):
        self.sign_in()
        self.upload_csv(filename="items.xlsx")
        self.assertIn(b"Upload a .csv file", self.client.get("/import").data)


if __name__ == "__main__":
    unittest.main()
