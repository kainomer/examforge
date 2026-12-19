"""Giving a test to students: online answers, scanned answer sheets, results."""
import io
import random
import re

from PIL import Image, ImageDraw

from services import answer_sheet as A
from services import exam_service, generator, test_service
from tests.helpers import AppTestCase, PASSWORD, make_items


class ExamCase(AppTestCase):
    def setUp(self):
        super().setUp()
        for lesson in ("Lesson 1", "Lesson 2"):
            make_items(self.conn, self.topics[lesson], self.teacher.id, per_level=6, tag="mix", item_type="mix")
        tos_id = self.create_tos(total=12)
        self.test_id = generator.generate(self.conn, tos_id, self.teacher, num_sets=2, exclude_days=0).id
        self.test = test_service.get_test(self.conn, self.test_id)

    def sign_in(self, username="teacher.one"):
        self.form_post("/login", {"username": username, "password": PASSWORD})

    def new_exam(self, **extra):
        self.sign_in()
        res = self.form_post(f"/tests/{self.test_id}/exams", {"name": "BSIT 3A Midterm", "minutes": "30",
                                                             "passing_pct": "60", **extra})
        sid = int(res.headers["Location"].rstrip("/").split("/")[-1])
        return exam_service.get_session(self.conn, sid)

    def key(self, label):
        return {e["no"]: e for e in exam_service.set_entries(self.test, label)}

    def right_answers(self, label):
        out = {}
        for no, e in self.key(label).items():
            out[f"a{no}"] = exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"]
        return out


class TestChecking(ExamCase):
    def test_letters_true_false_and_close_typed_answers(self):
        mcq = {"item_type": "mcq", "choices": ["x", "y", "z"], "answer": "B"}
        self.assertEqual(exam_service.check(mcq, "b"), (1, ""))
        self.assertEqual(exam_service.check(mcq, "A"), (0, ""))
        old = {"item_type": "mcq", "choices": ["x", "y", "z"], "answer": "z"}   # older data stores the text
        self.assertEqual(exam_service.check(old, "C"), (1, ""))
        self.assertEqual(exam_service.check({"item_type": "tf", "answer": "False"}, "false"), (1, ""))
        ident = {"item_type": "identification", "answer": "Encapsulation"}
        self.assertEqual(exam_service.check(ident, "  encapsulation. "), (1, ""))
        self.assertEqual(exam_service.check(ident, "encapsolation"), (None, "close to the answer"))
        self.assertEqual(exam_service.check(ident, "inheritance"), (0, ""))
        self.assertEqual(exam_service.check(ident, ""), (0, ""))


class TestOnline(ExamCase):
    def start(self, exam, email="ana@school.edu", name="Ana Reyes"):
        self.form_post("/logout", {})
        return self.form_post(f"/take/{exam['code']}", {"name": name, "email": email, "section": "BSIT 3A"})

    def test_students_cannot_start_until_it_is_opened(self):
        exam = self.new_exam()
        page = self.start(exam).get_data(as_text=True)
        self.assertIn("not open yet", page)

    def test_a_student_answers_online_and_gets_checked(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"online_open": "1"})
        self.assertIn("/exam", self.start(exam).headers["Location"])
        page = self.client.get(f"/take/{exam['code']}/exam").get_data(as_text=True)
        sub = self.conn.execute("SELECT * FROM submissions").fetchone()
        self.assertEqual(sub["set_label"], "A")
        for e in self.key("A").values():          # the answer key is never sent to the student
            if e["item_type"] == "identification":
                self.assertNotIn(e["answer"], page)
        answers = self.right_answers("A")
        first = sorted(answers)[0]
        answers[first] = "wrong on purpose"
        self.form_post(f"/take/{exam['code']}/exam", answers)
        done = self.client.get(f"/take/{exam['code']}/done").get_data(as_text=True)
        sub = self.conn.execute("SELECT * FROM submissions").fetchone()
        self.assertEqual(sub["score"], sub["total"] - self.key("A")[int(first[1:])]["points"])
        self.assertIn("Submitted", done)
        again = self.form_post(f"/take/{exam['code']}", {"name": "Ana Reyes", "email": "ana@school.edu"})
        self.assertIn("already submitted", again.get_data(as_text=True))

    def test_back_button_after_submitting_does_not_show_the_exam_again(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"online_open": "1"})
        self.start(exam)
        page = self.client.get(f"/take/{exam['code']}/exam")
        self.assertIn("no-store", page.headers["Cache-Control"])     # the browser keeps no copy for Back
        self.form_post(f"/take/{exam['code']}/exam", self.right_answers("A"))
        again = self.client.get(f"/take/{exam['code']}/exam")
        self.assertIn("/done", again.headers["Location"])
        self.assertTrue(self.client.get(f"/take/{exam['code']}/alive").get_json()["submitted"])

    def test_closing_stops_new_students_but_not_those_answering(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"online_open": "1"})
        self.start(exam)
        self.conn.execute("UPDATE exam_sessions SET online_open = 0 WHERE id = ?", (exam["id"],))
        self.conn.commit()
        self.assertEqual(self.client.get(f"/take/{exam['code']}/exam").status_code, 200)   # can still finish
        self.form_post(f"/take/{exam['code']}/exam", self.right_answers("A"))
        self.assertIsNotNone(self.conn.execute("SELECT submitted_at FROM submissions").fetchone()[0])
        late = self.start(exam, "late@x.edu", "Late Student").get_data(as_text=True)
        self.assertIn("not open", late)

    def test_blank_answers_are_refused_until_the_time_is_up(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"online_open": "1"})
        self.start(exam)
        answers = self.right_answers("A")
        answers.pop(sorted(answers)[0])                       # leave one blank
        res = self.form_post(f"/take/{exam['code']}/exam", answers)
        self.assertIn("/exam", res.headers["Location"])     # sent back to answer it
        self.assertIn("Still blank", self.client.get(res.headers["Location"]).get_data(as_text=True))
        self.assertIsNone(self.conn.execute("SELECT submitted_at FROM submissions").fetchone()[0])
        # once the time is over, what is there is saved, blanks included
        self.conn.execute("UPDATE submissions SET started_at = datetime('now', '-31 minutes')")
        self.conn.commit()
        res = self.form_post(f"/take/{exam['code']}/exam", dict(answers, time_up="1"))
        self.assertIn("/done", res.headers["Location"])
        self.assertIsNotNone(self.conn.execute("SELECT submitted_at FROM submissions").fetchone()[0])

    def test_the_next_student_gets_the_next_set(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"online_open": "1"})
        self.start(exam, "a@x.edu")
        self.start(exam, "b@x.edu", "Ben Cruz")
        labels = [r[0] for r in self.conn.execute("SELECT set_label FROM submissions ORDER BY id")]
        self.assertEqual(labels, ["A", "B"])

    def test_another_instructor_cannot_open_the_exam(self):
        exam = self.new_exam()
        self.form_post("/logout", {})
        self.sign_in("teacher.two")
        res = self.client.get(f"/exams/{exam['id']}")
        self.assertNotEqual(res.status_code, 200)


def draw_sheet(test, session_id, label, class_no, choose, seed=1, tilt=5, header_text=False):
    """A filled sheet drawn straight from the layout, then tilted like a photo."""
    k = 4.0                                     # px per mm
    img = Image.new("L", (int(A.PAGE_W * k), int(A.PAGE_H * k)), 250)
    d = ImageDraw.Draw(img)
    if header_text:                             # school line and instructor line, where the PDF prints them
        d.text((54 * k, 17 * k), "Pangasinan State University | College of Computing Sciences", fill=0, font_size=int(3 * k))
        d.text((118 * k, 58 * k), "Prepared by:", fill=0, font_size=int(2.5 * k))
        sig = Image.open("static/img/demo-signature.png").convert("RGBA")
        sig.thumbnail((int(40 * k), int(8 * k)))
        img.paste(sig.convert("L"), (int(140 * k), int(61 * k)), sig)
        d.text((140 * k, 69.2 * k), "JUAN CARLO DELA CRUZ", fill=0, font_size=int(3 * k))
        d.line([(132 * k, 72.7 * k), (186 * k, 72.7 * k)], fill=0, width=2)
    for cx, cy in A.MARK_CENTERS:
        d.rectangle([(cx - A.MARK / 2) * k, (cy - A.MARK / 2) * k, (cx + A.MARK / 2) * k, (cy + A.MARK / 2) * k], fill=0)
    for i, bit in enumerate(A.code_bits(session_id, 0)):
        x, s = A.CODE_X0 + i * A.CODE_STEP, A.CODE_SIZE / 2
        d.rectangle([(x - s) * k, (A.CODE_Y - s) * k, (x + s) * k, (A.CODE_Y + s) * k], fill=0 if bit else None, outline=0)

    def ring(x, y, fill=False):
        r = A.BUBBLE_R * k
        d.ellipse([x * k - r, y * k - r, x * k + r, y * k + r], outline=40, fill=30 if fill else None)

    labels = [s["label"] for s in test["sets"]]
    for i, l in enumerate(labels):
        ring(A.HEADER_BUBBLE_X0 + i * A.BUBBLE_STEP, A.SET_Y, l == label)
    for dgt in range(10):
        ring(A.HEADER_BUBBLE_X0 + dgt * A.BUBBLE_STEP, A.TENS_Y, dgt == class_no // 10)
        ring(A.HEADER_BUBBLE_X0 + dgt * A.BUBBLE_STEP, A.ONES_Y, dgt == class_no % 10)
    for row in A.build_layout(test)[0].rows:
        if row.kind == "choice":
            pick = choose.get(row.no)
            for (x, y), value in zip(row.centers(), row.values):
                ring(x, y, value == pick)
        else:
            bx, by, bw, bh = row.box()
            d.rectangle([bx * k, by * k, (bx + bw) * k, (by + bh) * k], outline=60)
            if choose.get(row.no):
                d.text(((bx + 2) * k, (by + 2) * k), choose[row.no], fill=10, font_size=int(5 * k))
    canvas = Image.new("L", (img.width + 200, img.height + 200), 130)
    canvas.paste(img, (100, 100))
    return canvas.rotate(tilt, fillcolor=120, expand=True)


def png(img):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


class TestPaperSheets(ExamCase):
    def test_class_list_saved_after_scanning_fills_in_names_and_emails(self):
        exam = self.new_exam()
        def scanned(no, name, email=None, note=""):
            self.conn.execute("""INSERT INTO submissions (session_id, set_label, student_name, student_no, email, source, note, submitted_at)
                                 VALUES (?, 'A', ?, ?, ?, 'scan', ?, datetime('now'))""", (exam["id"], name, f"#{no:02d}", email, note))
        scanned(1, "Class no. 1", note="Class no. 01 is not in the class list.")
        scanned(2, "Maria (typed by hand)")                    # a name typed by the instructor is kept
        scanned(3, "Class no. 3", email="own@x.edu")            # an email typed by hand is kept
        scanned(4, "Class no. 4")                               # not in the list: left alone
        self.conn.commit()
        res = self.form_post(f"/exams/{exam['id']}/settings", {"tab": "paper", "roster":
                             "1, Ana Reyes, ana@x.edu\n2, Maria Santos, maria@x.edu\n3, Bea Cruz, bea@x.edu"})
        rows = {r["student_no"]: r for r in self.conn.execute(
            "SELECT student_no, student_name, email, note FROM submissions WHERE session_id = ?", (exam["id"],))}
        self.assertEqual((rows["#01"]["student_name"], rows["#01"]["email"]), ("Ana Reyes", "ana@x.edu"))
        self.assertEqual(rows["#01"]["note"], "")                                   # the old warning is gone
        self.assertEqual((rows["#02"]["student_name"], rows["#02"]["email"]), ("Maria (typed by hand)", "maria@x.edu"))
        self.assertEqual((rows["#03"]["student_name"], rows["#03"]["email"]), ("Bea Cruz", "own@x.edu"))
        self.assertEqual((rows["#04"]["student_name"], rows["#04"]["email"]), ("Class no. 4", None))
        self.assertIn("/exams/", res.headers["Location"])

    def test_answer_sheet_pdf(self):
        exam = self.new_exam()
        res = self.client.get(f"/exams/{exam['id']}/answer-sheet.pdf?copies=3")
        self.assertEqual(res.mimetype, "application/pdf")
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO(res.data)).pages), 3)

    def test_code_bits_round_trip_and_catch_damage(self):
        bits = A.code_bits(1234, 2)
        self.assertEqual(A.decode_bits(bits), (1234, 2))
        bits[3] ^= 1
        self.assertIsNone(A.decode_bits(bits))

    def test_a_photo_is_read_and_checked(self):
        exam = self.new_exam(minutes="30")
        self.form_post(f"/exams/{exam['id']}/settings", {"roster": "7, Ana Reyes, ana@school.edu\n8, Ben Cruz"})
        key = self.key("B")
        choose = {}
        rng = random.Random(3)
        wrong = []
        for no, e in key.items():
            if e["item_type"] == "identification":
                choose[no] = e["answer"]
            else:
                right = exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"]
                if rng.random() < 0.25:
                    options = ["True", "False"] if e["item_type"] == "tf" else list("ABCDEF"[:len(e["choices"])])
                    right = next(o for o in options if o != right)
                    wrong.append(no)
                choose[no] = right
        photo = draw_sheet(self.test, exam["id"], "B", 7, choose)
        res = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "sheet.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data")
        out = res.get_json()["results"][0]
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["student"], "Ana Reyes")
        sub = self.conn.execute("SELECT * FROM submissions WHERE id = ?", (out["submission_id"],)).fetchone()
        self.assertEqual((sub["set_label"], sub["email"], sub["source"]), ("B", "ana@school.edu", "scan"))
        rows = {r["no"]: r for r in self.conn.execute("SELECT * FROM answers WHERE submission_id = ?", (sub["id"],))}
        for no, e in key.items():
            if e["item_type"] == "identification":
                self.assertIsNone(rows[no]["is_correct"])        # a person marks handwriting
                self.assertIsNotNone(rows[no]["image"])
            else:
                self.assertEqual(rows[no]["given"], choose[no], f"item {no}")
                self.assertEqual(rows[no]["is_correct"], 0 if no in wrong else 1, f"item {no}")
        # the instructor marks a handwritten answer right: the score goes up
        open_ids = [r["id"] for r in rows.values() if r["is_correct"] is None]
        if open_ids:
            before = sub["score"]
            self.form_post(f"/exams/answers/{sub['id']}/mark", {"answer_id": str(open_ids[0]), "correct": "1"})
            after = self.conn.execute("SELECT score FROM submissions WHERE id = ?", (sub["id"],)).fetchone()[0]
            self.assertGreater(after, before)
        self.assertEqual(self.client.get(f"/exams/answers/{sub['id']}").status_code, 200)

    def test_a_sheet_for_another_exam_is_refused(self):
        exam = self.new_exam()
        photo = draw_sheet(self.test, exam["id"] + 1, "A", 3, {})
        res = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "x.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data")
        out = res.get_json()["results"][0]
        self.assertFalse(out["ok"])
        self.assertIn("another exam", out["error"])

    def test_a_picture_without_the_corner_squares_is_explained(self):
        exam = self.new_exam()
        blank = Image.new("L", (800, 1100), 240)
        res = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(blank)), "x.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data")
        self.assertIn("corner squares", res.get_json()["results"][0]["error"])

    def _csrf(self):
        with self.client.session_transaction() as sess:
            sess.setdefault("_csrf", "form-token")
            return sess["_csrf"]


class TestResults(ExamCase):
    def add(self, exam, name, label, right_nos):
        cur = self.conn.execute(
            "INSERT INTO submissions (session_id, set_label, student_name, source, submitted_at) "
            "VALUES (?, ?, ?, 'scan', datetime('now'))", (exam["id"], label, name))
        entries = exam_service.set_entries(self.test, label)
        given = {}
        for e in entries:
            good = exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"]
            given[e["no"]] = {"given": good if e["no"] in right_nos else "zzz"}
        exam_service.save_answers(self.conn, cur.lastrowid, entries, given)

    def test_pass_fail_and_item_analysis(self):
        exam = self.new_exam()
        n = self.test["item_count"]
        everything = set(range(1, n + 1))
        self.add(exam, "Top", "A", everything - {1})
        self.add(exam, "Good", "A", everything - {1, 4})
        self.add(exam, "Weak", "A", {1, 2})
        self.add(exam, "Low", "A", {1})
        exam = exam_service.get_session(self.conn, exam["id"])
        data = exam_service.results(self.conn, exam)
        self.assertEqual((data["summary"]["taken"], data["summary"]["passed"], data["summary"]["failed"]), (4, 2, 2))
        by_item = {i["item_id"]: i for i in data["items"]}
        first = by_item[self.key("A")[1]["item_id"]]
        self.assertEqual(first["p"], 0.5)                  # 2 of 4 right, both of them weak students
        self.assertLess(first["d"], 0)                     # weaker students did better: check the key
        self.assertEqual(first["d_word"], "check the key")
        third = by_item[self.key("A")[3]["item_id"]]
        self.assertEqual((third["p"], third["found"]), (0.5, "average"))
        self.assertEqual(third["d"], 1.0)                  # only the stronger students got it
        page = self.client.get(f"/exams/{exam['id']}?tab=analysis").get_data(as_text=True)
        self.assertIn("check the key", page)
        csv_text = self.client.get(f"/exams/{exam['id']}/results.csv").get_data(as_text=True)
        self.assertIn("Top", csv_text)
        self.assertIn("Failed", csv_text)
        for tab in ("results", "online", "paper", "settings"):
            self.assertEqual(self.client.get(f"/exams/{exam['id']}?tab={tab}").status_code, 200, tab)

    def test_roster_lines_are_checked(self):
        self.assertEqual(exam_service.parse_roster("1\tAna\tana@x.edu\n\n2, Ben")[2]["name"], "Ben")
        from models.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            exam_service.parse_roster("Ana, ana@x.edu")


class TestAfterFailing(TestResults):
    def setUp(self):
        super().setUp()
        self.exam = self.new_exam()
        n = self.test["item_count"]
        self.add(self.exam, "Top", "A", set(range(1, n + 1)))
        self.add(self.exam, "Low", "A", {1})
        self.add(self.exam, "No Email", "A", {1, 2})
        self.conn.execute("UPDATE submissions SET email = lower(student_name) || '@x.edu' WHERE student_name != 'No Email'")
        self.conn.commit()
        self.exam = exam_service.get_session(self.conn, self.exam["id"])
        self.low = self.conn.execute("SELECT id FROM submissions WHERE student_name = 'Low'").fetchone()[0]
        self.none = self.conn.execute("SELECT id FROM submissions WHERE student_name = 'No Email'").fetchone()[0]

    def test_failed_students_are_listed_with_their_lessons(self):
        from services import follow_up
        failed = follow_up.failed_students(self.conn, self.exam)
        self.assertEqual([f["student_name"] for f in failed], ["Low", "No Email"])
        self.assertEqual(failed[0]["status"], "needs")       # nothing happens until the instructor chooses
        self.assertTrue(failed[0]["lessons"])
        page = self.client.get(f"/exams/{self.exam['id']}?tab=follow").get_data(as_text=True)
        self.assertIn("Not decided yet", page)
        self.assertNotIn("Save 1 email", page)
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "email", f"step_{self.none}": "consult"})
        page = self.client.get(f"/exams/{self.exam['id']}?tab=follow").get_data(as_text=True)
        self.assertIn("Save 1 email", page)
        self.assertIn("To talk with", page)
        self.assertEqual(follow_up.failed_students(self.conn, self.exam)[0]["status_words"], "To email")

    def test_preview_then_save_when_email_is_not_set_up(self):
        page = self.form_post(f"/exams/{self.exam['id']}/emails/preview",
                              {"ids": [str(self.low), str(self.none)], "message": "See me on Friday."})
        text = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("low@x.edu", text)
        self.assertIn("See me on Friday.", text)
        self.assertIn("has no email address", text)
        key = self.key("A")[1]
        self.assertNotIn(str(key["answer"]) + "\n", text)     # no answer key in the email body
        self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "See me on Friday."})
        row = self.conn.execute("SELECT status, to_email FROM email_log").fetchone()
        self.assertEqual(tuple(row), ("not_sent", "low@x.edu"))
        self.assertEqual(self.conn.execute("SELECT message FROM exam_sessions WHERE id = ?",
                                           (self.exam["id"],)).fetchone()[0], "See me on Friday.")

    def test_emails_go_through_brevo_when_set_up(self):
        from unittest import mock
        self.app.config.update(BREVO_API_KEY="test-key", MAIL_FROM="teacher@school.edu")
        try:
            with mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 201
                self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "Hi"})
            sent = post.call_args.kwargs["json"]
            self.assertEqual(sent["to"], [{"email": "low@x.edu"}])
            self.assertIn("WHAT TO REVIEW", sent["textContent"])
            self.assertIn("I am writing to you about your result", sent["textContent"])
            self.assertEqual(sent["replyTo"], {"email": self.teacher.email}) if getattr(self.teacher, "email", "") else None
            from services import follow_up
            self.assertEqual(follow_up.status_for(self.conn, self.exam, self.low)["status"], "emailed")
        finally:
            self.app.config.update(BREVO_API_KEY="", MAIL_FROM="")

    def test_emails_go_through_mailjet_when_its_keys_are_set(self):
        from unittest import mock
        self.app.config.update(MAILJET_API_KEY="mj-key", MAILJET_SECRET_KEY="mj-secret", MAIL_FROM="teacher@school.edu")
        try:
            with mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 200
                self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "Hi"})
            self.assertEqual(post.call_args.args[0], "https://api.mailjet.com/v3.1/send")
            self.assertEqual(post.call_args.kwargs["auth"], ("mj-key", "mj-secret"))
            msg = post.call_args.kwargs["json"]["Messages"][0]
            self.assertEqual(msg["To"], [{"Email": "low@x.edu"}])
            self.assertEqual(msg["From"]["Email"], "teacher@school.edu")
            self.assertIn("WHAT TO REVIEW", msg["TextPart"])
            from services import follow_up
            self.assertEqual(follow_up.status_for(self.conn, self.exam, self.low)["status"], "emailed")
        finally:
            self.app.config.update(MAILJET_API_KEY="", MAILJET_SECRET_KEY="", MAIL_FROM="")

    def test_a_refused_mailjet_key_is_explained(self):
        from unittest import mock
        from services import follow_up
        self.app.config.update(MAILJET_API_KEY="bad", MAILJET_SECRET_KEY="bad", MAIL_FROM="teacher@school.edu")
        try:
            with self.app.app_context(), mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 401
                status, why = follow_up.send_email("a@x.edu", "Hi", "Body")
            self.assertEqual(status, "failed")
            self.assertIn("MAILJET_API_KEY", why)
        finally:
            self.app.config.update(MAILJET_API_KEY="", MAILJET_SECRET_KEY="", MAIL_FROM="")

    def test_remedial_quiz_and_passing_it(self):
        res = self.form_post(f"/exams/{self.exam['id']}/remedial", {"items": "6", "minutes": "20"})
        self.assertFalse(self.conn.execute("SELECT 1 FROM exam_sessions WHERE remedial_of = ?", (self.exam["id"],)).fetchone())
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "remedial"})
        res = self.form_post(f"/exams/{self.exam['id']}/remedial", {"items": "6", "minutes": "20"})
        self.assertIn("tab=online", res.headers["Location"])
        rem = self.conn.execute("SELECT * FROM exam_sessions WHERE remedial_of = ?", (self.exam["id"],)).fetchone()
        self.assertEqual((rem["online_open"], rem["minutes"]), (1, 20))
        rtest = test_service.get_test(self.conn, rem["test_id"])
        used = {e["item_id"] for s in self.test["sets"] for e in s["items"]}
        self.assertFalse(used & {e["item_id"] for e in rtest["sets"][0]["items"]})   # other questions
        rem_exam = exam_service.session_by_code(self.conn, rem["code"])
        with self.assertRaises(Exception):                       # only the chosen students may take it
            exam_service.start_online(self.conn, rem_exam, "Top", "top@x.edu")
        cur = self.conn.execute("INSERT INTO submissions (session_id, set_label, student_name, email, source, submitted_at, score, total)"
                                " VALUES (?, 'A', 'Low', 'low@x.edu', 'online', datetime('now'), 6, 6)", (rem["id"],))
        self.conn.commit()
        from services import follow_up
        self.assertEqual(follow_up.status_for(self.conn, self.exam, self.low)["status"], "passed_remedial")
        self.assertIn("Remedial quiz for", self.client.get(f"/exams/{rem['id']}").get_data(as_text=True))

    def test_marking_consulted_and_the_answers_page(self):
        self.form_post(f"/exams/answers/{self.low}/follow-up", {"status": "consulted", "note": "Talked Dec 15"})
        page = self.client.get(f"/exams/answers/{self.low}").get_data(as_text=True)
        self.assertIn("Consulted", page)
        self.assertIn("Talked Dec 15", page)
        self.assertEqual(self.form_post(f"/exams/answers/{self.low}/follow-up", {"status": "bad"}).status_code, 302)
        self.assertEqual(self.conn.execute("SELECT follow_up FROM submissions WHERE id = ?", (self.low,)).fetchone()[0], "consulted")


class TestFollowUpExtras(TestAfterFailing):
    def test_one_click_send_uses_each_students_own_result(self):
        from unittest import mock
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "email"})
        self.conn.execute("UPDATE submissions SET email = 'none@x.edu' WHERE id = ?", (self.none,))
        self.conn.commit()
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.none}": "email"})
        self.app.config.update(BREVO_API_KEY="k", MAIL_FROM="t@school.edu")
        try:
            with mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 201
                self.form_post(f"/exams/{self.exam['id']}/emails/send",
                               {"ids": [str(self.low), str(self.none)], "message": "See me.",
                                "consult_date": "2099-12-18", "consult_from": "10:00", "consult_to": "11:30",
                                "consult_place": "Room 3"})
            bodies = [c.kwargs["json"]["textContent"] for c in post.call_args_list]
        finally:
            self.app.config.update(BREVO_API_KEY="", MAIL_FROM="")
        self.assertEqual(len(bodies), 2)
        self.assertIn("Dear Low,", bodies[0]); self.assertIn("Dear No Email,", bodies[1])
        self.assertTrue(all("CONSULTATION\n  Friday, December 18, 2099, 10:00 AM to 11:30 AM, Room 3" in b for b in bodies))
        self.assertTrue(all("more point" in b and "Respectfully," in b for b in bodies))
        self.assertTrue(all("Kind of question to practice" in b for b in bodies))
        self.assertEqual(self.conn.execute("SELECT consult_when FROM exam_sessions WHERE id = ?",
                                           (self.exam["id"],)).fetchone()[0],
                         "Friday, December 18, 2099, 10:00 AM to 11:30 AM, Room 3")

    def test_schedule_is_checked(self):
        from models.exceptions import ValidationError
        ok = exam_service.parse_schedule({"consult_date": "2099-01-05", "consult_from": "13:00", "consult_to": "", "consult_place": ""})
        self.assertEqual(ok["consult_when"], "Monday, January 5, 2099, 1:00 PM")
        self.assertEqual(exam_service.parse_schedule({"consult_date": ""})["consult_when"], "")
        for bad in ({"consult_date": "2000-01-01"}, {"consult_date": "2099-01-05", "consult_from": "10:00", "consult_to": "09:00"},
                    {"consult_date": "2099-01-05", "consult_to": "09:00"}, {"consult_date": "05/01/2099"}):
            with self.assertRaises(ValidationError):
                exam_service.parse_schedule(bad)

    def test_saved_notes_progress_history_and_navigation(self):
        from services import follow_up
        res = self.form_post("/email-notes", {"name": "Midterm", "body": "Come on Friday."})
        names = [t["name"] for t in res.get_json()["templates"]]
        self.assertIn("Midterm", names); self.assertIn("Encouragement", names)
        self.assertEqual(self.form_post("/email-notes", {"name": "", "body": "x"}).status_code, 400)
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "consult"})
        self.form_post(f"/exams/answers/{self.low}/follow-up", {"status": "consulted", "note": ""})
        failed = follow_up.failed_students(self.conn, self.exam)
        self.assertEqual(follow_up.progress(failed), {"done": 1, "total": 2, "pct": 50})
        page = self.client.get(f"/exams/answers/{self.low}").get_data(as_text=True)
        self.assertIn("You chose: Talk with them", page)
        self.assertIn("Failed student <b>1</b> of 2", page)
        self.assertIn(f"/exams/answers/{self.none}", page)       # Next goes to the other failed student
        self.assertIn("Midterm", page)
        dash = self.client.get("/dashboard").get_data(as_text=True)
        self.assertIn("Students needing follow-up", dash)
        self.assertIn("No Email", dash)


class TestFillInByScore(TestAfterFailing):
    def pcts(self):
        from services import follow_up
        return {f["student_name"]: (f["pct"], f["next_step"]) for f in follow_up.failed_students(self.conn, self.exam)}

    def test_rules_fill_in_each_student_and_keep_earlier_choices(self):
        p = self.pcts()
        cut = (p["Low"][0] + p["No Email"][0]) / 2                 # Low below, No Email above
        rules = {"high": "90", "low": f"{cut}", "step_high": "email", "step_mid": "consult", "step_low": "remedial"}
        self.form_post(f"/exams/{self.exam['id']}/next-steps/suggest", rules)
        p = self.pcts()
        self.assertEqual(p["Low"][1], "remedial"); self.assertEqual(p["No Email"][1], "consult")
        # chosen students stay unless "also change" is ticked
        self.form_post(f"/exams/{self.exam['id']}/next-steps/suggest", dict(rules, step_low="email"))
        self.assertEqual(self.pcts()["Low"][1], "remedial")
        self.form_post(f"/exams/{self.exam['id']}/next-steps/suggest", dict(rules, step_low="email", overwrite="1"))
        self.assertEqual(self.pcts()["Low"][1], "email")

    def test_bad_rules_are_refused(self):
        from models.exceptions import ValidationError
        from services import follow_up
        for bad in ({"high": "20", "low": "40"}, {"high": "abc"}, {"high": "150"},
                    {"high": "50", "low": "25", "step_high": "nothing"}):
            form = dict({"high": "50", "low": "25", "step_high": "email", "step_mid": "consult", "step_low": "remedial"}, **bad)
            with self.assertRaises(ValidationError):
                follow_up.suggest_steps(self.conn, self.exam, None, form)

    def test_letter_depends_on_each_students_step(self):
        from services import follow_up
        self.conn.execute("UPDATE submissions SET email = 'none@x.edu' WHERE id = ?", (self.none,))
        self.conn.commit()
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "remedial", f"step_{self.none}": "consult"})
        page = self.client.get(f"/exams/{self.exam['id']}?tab=follow").get_data(as_text=True)
        self.assertIn("Save 2 emails", page)                     # one send for everyone decided
        self.assertIn("is not made yet", page)                   # remedial link missing
        with self.app.app_context():
            mails = {m["student"]["student_name"]: m["body"] for m in
                     follow_up.preview(self.conn, self.exam, [self.low, self.none], "Study.")}
        self.assertIn("I will send you the link soon", mails["Low"])
        self.assertIn("LET'S TALK", mails["No Email"]); self.assertNotIn("REMEDIAL QUIZ", mails["No Email"])
        self.assertIn("Please reply with a day and time", mails["No Email"])
        self.assertIn("Dear Low,", mails["Low"]); self.assertIn("Dear No Email,", mails["No Email"])
        # once the quiz is made, only the student on its list gets the link
        self.form_post(f"/exams/{self.exam['id']}/remedial", {"topic_ids": [], "items": "5", "minutes": "20"})
        links = follow_up.remedial_links(self.conn, self.exam, lambda code: "LINK-" + code)
        self.assertEqual(list(links), ["low@x.edu"])
        with self.app.app_context():
            mails = {m["student"]["student_name"]: m["body"] for m in
                     follow_up.preview(self.conn, self.exam, [self.low, self.none], "Study.", links)}
        self.assertIn("LINK-", mails["Low"]); self.assertNotIn("LINK-", mails["No Email"])


class TestDownloadsAndHosting(TestAfterFailing):
    def test_every_download_works(self):
        import io, zipfile
        for kind, start in (("results.csv", b"\xef\xbb\xbfName"), ("results.pdf", b"%PDF"), ("answers.csv", b"\xef\xbb\xbfName"),
                            ("analysis.csv", b"\xef\xbb\xbfQuestion"), ("follow-up.csv", b"\xef\xbb\xbfName"), ("papers.zip", b"PK")):
            res = self.client.get(f"/exams/{self.exam['id']}/download/{kind}")
            self.assertEqual(res.status_code, 200, kind)
            self.assertTrue(res.data.startswith(start), kind)
            self.assertIn("attachment", res.headers["Content-Disposition"])
        self.assertIn(b"Low", self.client.get(f"/exams/{self.exam['id']}/download/answers.csv").data)
        names = zipfile.ZipFile(io.BytesIO(self.client.get(f"/exams/{self.exam['id']}/download/papers.zip").data)).namelist()
        self.assertIn("set-A.pdf", names); self.assertIn("set-A-answer-key.pdf", names)
        self.assertEqual(self.client.get(f"/exams/{self.exam['id']}/download/secret.db").status_code, 404)
        self.assertEqual(self.client.get(f"/tests/{self.test['id']}/all-sets.zip").status_code, 200)

    def test_alive_check_for_students(self):
        code = self.exam["code"]
        self.assertEqual(self.client.get("/take/NOPE00/alive").status_code, 404)
        self.assertEqual(self.client.get(f"/take/{code}/alive").status_code, 409)     # this browser did not start

    def test_keep_awake_only_while_an_exam_is_open(self):
        from services import keep_awake
        path = self.app.config["DATABASE_PATH"]
        self.conn.execute("UPDATE exam_sessions SET online_open = 0"); self.conn.commit()
        self.assertFalse(keep_awake.exam_is_open(path))
        self.form_post(f"/exams/{self.exam['id']}/settings", {"online_open": "1"})
        self.assertTrue(keep_awake.exam_is_open(path))
        self.conn.execute("UPDATE exam_sessions SET opened_at = datetime('now', '-5 days'), created_at = datetime('now', '-5 days')")
        self.conn.execute("UPDATE submissions SET started_at = datetime('now', '-1 day')"); self.conn.commit()
        self.assertFalse(keep_awake.exam_is_open(path))          # forgotten open exam: let the server sleep
        self.assertFalse(keep_awake.start(self.app))             # never in tests

    def test_links_use_https_behind_the_hosts_proxy(self):
        import os
        from unittest import mock
        from config import TestConfig
        from factory import create_app
        with mock.patch.dict(os.environ, {"RENDER": "true"}):
            app = create_app(TestConfig, DATABASE_PATH=self.app.config["DATABASE_PATH"])
        from flask import url_for
        app.add_url_rule("/_link", "link", lambda: url_for("exams.take_start", code="ABC123", _external=True))
        res = app.test_client().get("/_link", headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "nextest.onrender.com"})
        self.assertEqual(res.get_data(as_text=True), "https://nextest.onrender.com/take/ABC123")
        self.assertTrue(app.config["ON_FREE_HOST"])
        self.assertEqual(type(app.wsgi_app).__name__, "ProxyFix")


class TestAfterSending(TestAfterFailing):
    def test_sent_students_leave_the_to_send_list(self):
        from unittest import mock
        from services import follow_up
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "email"})
        page = self.client.get(f"/exams/{self.exam['id']}?tab=follow").get_data(as_text=True)
        self.assertIn("Save 1 email", page)
        # no email set up: saved, not sent, and shown that way
        res = self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "Hi."})
        page = self.client.get(res.headers["Location"]).get_data(as_text=True)
        self.assertIn("Saved the email for Low", page)
        self.assertNotIn("Save 1 email", page)
        self.assertIn("Already sent or saved", page)
        f = follow_up.failed_students(self.conn, self.exam)[0]
        self.assertEqual(f["status"], "saved"); self.assertFalse(f["handled"])
        # once email is set up, the saved one can be sent from the list
        self.app.config.update(BREVO_API_KEY="k", MAIL_FROM="t@school.edu")
        try:
            page = self.client.get(f"/exams/{self.exam['id']}?tab=follow").get_data(as_text=True)
            self.assertIn("Send the 1 saved email now", page)
            with mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 201
                res = self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "Hi."})
            page = self.client.get(res.headers["Location"]).get_data(as_text=True)
        finally:
            self.app.config.update(BREVO_API_KEY="", MAIL_FROM="")
        self.assertIn("Sent to Low", page)
        f = follow_up.failed_students(self.conn, self.exam)[0]
        self.assertEqual(f["status"], "emailed"); self.assertTrue(f["handled"])
        self.assertTrue(f["status_words"].startswith("Emailed"))

    def test_talk_students_still_wait_after_the_email(self):
        from unittest import mock
        from services import follow_up
        self.form_post(f"/exams/{self.exam['id']}/next-steps", {f"step_{self.low}": "consult"})
        self.app.config.update(BREVO_API_KEY="k", MAIL_FROM="t@school.edu")
        try:
            with mock.patch("services.follow_up.requests.post") as post:
                post.return_value.status_code = 201
                self.form_post(f"/exams/{self.exam['id']}/emails/send", {"ids": [str(self.low)], "message": "Hi."})
        finally:
            self.app.config.update(BREVO_API_KEY="", MAIL_FROM="")
        f = follow_up.failed_students(self.conn, self.exam)[0]
        self.assertTrue(f["status_words"].startswith("Invited to talk"))
        self.assertFalse(f["handled"])              # still needs the meeting



class TestPreparedBy(ExamCase):
    _csrf = TestPaperSheets._csrf

    def setUp(self):
        super().setUp()
        self.sign_in()
        self.form_post("/settings/print-info", {"full_name": "Teacher One", "position": "Instructor I",
                                                "department": "Information Technology",
                                                "college": "College of Computing Sciences",
                                                "school": "Pangasinan State University"})

    def pdf_text(self, data):
        from pypdf import PdfReader
        return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)

    def test_settings_are_saved_and_checked(self):
        from services import user_service
        info = user_service.print_info(self.conn, self.teacher.id)
        self.assertEqual(info["college"], "College of Computing Sciences")
        res = self.form_post("/settings/print-info", {"full_name": "  "})
        self.assertEqual(user_service.print_info(self.conn, self.teacher.id)["full_name"], "Teacher One")

    def test_names_are_on_every_paper(self):
        label = self.test["sets"][0]["label"]
        for url in (f"/tests/{self.test_id}/pdf/{label}", f"/tests/{self.test_id}/pdf/{label}?key=1"):
            text = self.pdf_text(self.client.get(url).data)
            for part in ("Pangasinan State University", "College of Computing Sciences", "Prepared by", "TEACHER ONE", "Instructor I"):
                self.assertIn(part, text, url)
        exam = self.new_exam()
        text = self.pdf_text(self.client.get(f"/exams/{exam['id']}/answer-sheet.pdf").data)
        self.assertIn("Prepared by", text); self.assertIn("TEACHER ONE", text)
        self.assertIn("College of Computing Sciences", text)
        page = self.client.get(f"/tests/{self.test_id}/print/{label}").get_data(as_text=True)
        self.assertIn("Prepared by", page); self.assertIn("College of Computing Sciences", page)

    def test_sheet_with_header_text_is_still_read(self):
        exam = self.new_exam()
        key = self.key("A")
        choose = {no: (exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"]) for no, e in key.items()}
        photo = draw_sheet(self.test, exam["id"], "A", 3, choose, header_text=True)
        res = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "sheet.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data")
        out = res.get_json()["results"][0]
        self.assertTrue(out["ok"], out)


class TestSignature(ExamCase):
    _csrf = TestPaperSheets._csrf

    def upload(self, data, name="sig.png"):
        return self.client.post("/settings/signature", data={"signature": (io.BytesIO(data), name), "csrf_token": self._csrf()},
                                content_type="multipart/form-data")

    def photo(self):
        img = Image.new("RGB", (600, 300), (235, 232, 225))      # greyish paper like a phone photo
        ImageDraw.Draw(img).line([(80, 200), (200, 90), (320, 210), (500, 100)], fill=(20, 20, 60), width=8)
        buf = io.BytesIO(); img.save(buf, "JPEG"); return buf.getvalue()

    def test_upload_clean_print_and_remove(self):
        self.sign_in()
        self.upload(self.photo())
        from services import user_service
        sig = user_service.print_info(self.conn, self.teacher.id)["signature"]
        self.assertTrue(sig.startswith(b"\x89PNG"))
        img = Image.open(io.BytesIO(sig))
        self.assertEqual(img.mode, "RGBA")
        self.assertEqual(img.getpixel((0, 0))[3], 0)              # the paper is see-through
        self.assertLess(img.width, 600)                           # empty space cut off
        self.assertEqual(self.client.get("/settings/signature.png").mimetype, "image/png")
        self.assertEqual(self.client.get(f"/tests/{self.test_id}/signature.png").status_code, 200)
        label = self.test["sets"][0]["label"]
        from pypdf import PdfReader
        page = PdfReader(io.BytesIO(self.client.get(f"/tests/{self.test_id}/pdf/{label}?key=1").data)).pages[-1]
        self.assertTrue(page.images)                              # the signature is drawn in the PDF
        self.assertIn("signature.png", self.client.get(f"/tests/{self.test_id}/print/{label}").get_data(as_text=True))
        self.client.post("/settings/signature", data={"remove": "1", "csrf_token": self._csrf()})
        self.assertIsNone(user_service.print_info(self.conn, self.teacher.id)["signature"])
        self.assertEqual(self.client.get("/settings/signature.png").status_code, 404)

    def test_bad_files_are_refused(self):
        self.sign_in()
        from services import user_service
        self.upload(b"not a picture", "x.png")
        self.upload(Image.new("RGB", (50, 50), "white").tobytes()[:0] or self._blank())
        self.assertIsNone(user_service.print_info(self.conn, self.teacher.id)["signature"])

    def _blank(self):
        buf = io.BytesIO(); Image.new("RGB", (300, 100), "white").save(buf, "PNG"); return buf.getvalue()


class TestLiveScanner(ExamCase):
    _csrf = TestPaperSheets._csrf

    def test_scanner_page_and_score_in_reply(self):
        self.sign_in()
        exam = self.new_exam()
        page = self.client.get(f"/exams/{exam['id']}/scanner").get_data(as_text=True)
        self.assertIn(f"/exams/{exam['id']}/scan", page)
        self.assertIn("getUserMedia", page)
        self.assertIn(f"/exams/{exam['id']}/scanner", self.client.get(f"/exams/{exam['id']}?tab=paper").get_data(as_text=True))
        key = self.key("A")
        choose = {no: (exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"])
                  for no, e in key.items() if e["item_type"] != "identification"}
        photo = draw_sheet(self.test, exam["id"], "A", 5, choose)
        out = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "camera.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data").get_json()["results"][0]
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["set"], "A")
        self.assertGreater(out["total"], 0)
        self.assertIn("pct", out); self.assertIn("passed", out)
        self.assertIn(f"Class no. 5", self.client.get(f"/exams/{exam['id']}/scanner").get_data(as_text=True))

    def test_another_teacher_cannot_open_the_scanner(self):
        self.sign_in()
        exam = self.new_exam()
        self.form_post("/logout", {})
        self.sign_in("teacher.two")
        self.assertNotEqual(self.client.get(f"/exams/{exam['id']}/scanner").status_code, 200)


class TestScanPapersEasyToFind(ExamCase):
    def test_sidebar_page_lists_my_exams_with_scanner_links(self):
        exam = self.new_exam()
        page = self.client.get("/scan").get_data(as_text=True)
        self.assertIn("Scan papers", page)
        self.assertIn(exam["name"], page)
        self.assertIn(f"/exams/{exam['id']}/scanner", page)
        self.assertIn('href="/scan"', self.client.get("/dashboard").get_data(as_text=True))
        self.assertIn(f"/exams/{exam['id']}/scanner", self.client.get(f"/tests/{self.test_id}").get_data(as_text=True))
        self.assertIn(f"/exams/{exam['id']}/scanner", self.client.get(f"/exams/{exam['id']}").get_data(as_text=True))
        self.form_post("/logout", {})
        self.sign_in("teacher.two")
        self.assertNotIn(exam["name"], self.client.get("/scan").get_data(as_text=True))


class TestPracticeSheet(ExamCase):
    _csrf = TestPaperSheets._csrf

    def test_practice_scan_matches_expected_score_and_can_be_removed(self):
        exam = self.new_exam()
        page = self.client.get(f"/exams/{exam['id']}/practice?set=B&seed=7").get_data(as_text=True)
        self.assertIn("<svg", page)
        self.assertIn("Set B", page)
        expected = re.search(r'class="big">([\d.]+) of', page).group(1)
        entries = exam_service.set_entries(self.test, "B")
        given = A.practice_answers(entries, 7)
        photo = draw_sheet(self.test, exam["id"], "B", 99, given)
        out = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "screen.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data").get_json()["results"][0]
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["student"], "Practice sheet")
        self.assertEqual(float(out["score"]), float(expected))
        self.assertIn("Remove practice results", self.client.get(f"/exams/{exam['id']}?tab=paper").get_data(as_text=True))
        self.form_post(f"/exams/{exam['id']}/practice/clear", {})
        self.assertEqual(exam_service.practice_scans(self.conn, exam["id"]), [])

    def test_practice_sheet_for_a_student_in_the_class_list(self):
        exam = self.new_exam()
        self.form_post(f"/exams/{exam['id']}/settings", {"tab": "paper", "roster": "5, Ana Reyes, ana@x.edu"})
        page = self.client.get(f"/exams/{exam['id']}/practice?set=A&seed=3&no=5").get_data(as_text=True)
        self.assertIn("Name:  Ana Reyes", page)                       # the sheet shows the student's name
        self.assertIn("class no. <b>05</b>", page)
        self.assertIn('value="5" selected', page)
        self.assertIn("class no. <b>99</b>", self.client.get(f"/exams/{exam['id']}/practice?no=500").get_data(as_text=True))
        given = A.practice_answers(exam_service.set_entries(self.test, "A"), 3)
        photo = draw_sheet(self.test, exam["id"], "A", 5, given)
        out = self.client.post(f"/exams/{exam['id']}/scan", data={"file": (io.BytesIO(png(photo)), "screen.jpg")},
                               headers={"X-CSRF-Token": self._csrf()}, content_type="multipart/form-data").get_json()["results"][0]
        self.assertEqual(out["student"], "Ana Reyes")                 # counts as the student, so emails can be tried
        self.assertEqual(self.conn.execute("SELECT email FROM submissions WHERE id = ?", (out["submission_id"],)).fetchone()[0], "ana@x.edu")

    def test_svg_has_the_marks_and_shaded_set(self):
        exam = self.new_exam()
        svg = A.practice_svg(self.test, exam, 0, "A", {})
        self.assertEqual(svg.count('fill="#000"/>'), 4)                                   # corner squares
        self.assertEqual(svg.count('fill="#000" stroke'), sum(A.code_bits(exam["id"], 0)))  # filled code bits
        self.assertIn('viewBox="0 0 210 297"', svg)
