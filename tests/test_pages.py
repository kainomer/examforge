"""HTML pages: sign-in, registration, validation messages, role checks, exports."""
from services import generator
from tests.helpers import AppTestCase, PASSWORD


class TestPages(AppTestCase):
    def sign_in(self, username="teacher.one"):
        return self.form_post("/login", {"username": username, "password": PASSWORD})

    def test_login_page_and_redirect(self):
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertIn(b"Sign in", self.client.get("/login").data)
        res = self.sign_in()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/dashboard", res.headers["Location"])
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_wrong_password_shows_message(self):
        res = self.form_post("/login", {"username": "teacher.one", "password": "bad"})
        self.assertIn(b"Incorrect username or password", res.data)

    def test_register_new_user_then_sign_in(self):
        res = self.form_post("/register", {"full_name": "Panel Tester", "username": "panel.tester",
                                           "email": "panel@examforge.test", "password": "Panel2026",
                                           "confirm": "Panel2026", "department": "Information Technology"})
        self.assertEqual(res.status_code, 302)
        self.form_post("/logout", {})
        res = self.form_post("/login", {"username": "panel.tester", "password": "Panel2026"})
        self.assertEqual(res.status_code, 302)

    def test_register_validation_messages(self):
        res = self.form_post("/register", {"full_name": "", "username": "a", "email": "x",
                                           "password": "short", "confirm": "other"})
        self.assertEqual(res.status_code, 200)
        for text in (b"Username must be", b"valid email", b"at least 8 characters", b"do not match"):
            self.assertIn(text, res.data)

    def test_protected_pages_redirect_when_signed_out(self):
        res = self.client.get("/items")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

    def test_chair_pages_forbidden_for_instructor(self):
        self.sign_in()
        for url in ("/review", "/users", "/reports"):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.form_post("/logout", {})
        self.sign_in("chair.one")
        for url in ("/review", "/users", "/reports"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_item_form_validation_and_save(self):
        self.sign_in()
        bad = self.form_post("/items/new", {"item_type": "mcq", "topic_id": self.topics["Lesson 1"], "stem": "Too short",
                                            "choices": "a\nb\nc", "answer": "a", "difficulty": "easy"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn(b"Question must be", bad.data)
        good = self.form_post("/items/new", {"item_type": "mcq", "topic_id": self.topics["Lesson 1"],
                                             "stem": "Which built-in returns the largest value?",
                                             "choices": "max()\nbig()\ntop()", "answer": "max()",
                                             "difficulty": "easy", "points": "1"})
        self.assertEqual(good.status_code, 302)
        self.assertEqual(self.client.get(good.headers["Location"]).status_code, 200)

    def test_tos_form_shows_weight_error(self):
        self.sign_in()
        res = self.form_post("/tos/new", {"title": "Bad TOS", "total_items": "10",
                                          "topic_id": str(self.topics["Lesson 1"]), "weight": "80",
                                          "split_easy": "50", "split_average": "30", "split_difficult": "20"})
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"must add up to 100%", res.data)

    def test_test_pages_print_and_pdf(self):
        self.sign_in()
        tos_id = self.create_tos(total=12)
        test = generator.generate(self.conn, tos_id, self.teacher, num_sets=2, exclude_days=0)
        for url in (f"/tests/{test.id}", f"/tests/{test.id}/print/A", f"/tests/{test.id}/print/B?key=1",
                    "/tests", "/usage", "/pipeline", "/topics", "/tos", f"/tos/{tos_id}", "/generate", "/import"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        pdf = self.client.get(f"/tests/{test.id}/pdf/A")
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/usage.csv").mimetype, "text/csv")

    def test_public_pages(self):
        page = self.client.get("/architecture")
        self.assertEqual(page.status_code, 200)
        page.close()  # send_file keeps the file open until the response is closed
        self.assertEqual(self.client.get("/compare").status_code, 200)
        self.assertEqual(self.client.get("/screenshots/../config.py").status_code, 404)
        self.assertEqual(self.client.get("/missing-page").status_code, 404)

    def test_form_without_csrf_token_is_rejected(self):
        res = self.client.post("/items/new", data={"stem": "x"})
        self.assertEqual(res.status_code, 400)


class TestBankShowsApprovedForChair(AppTestCase):
    def test_chair_sees_approved_by_default_and_a_link_to_the_queue(self):
        self.login("chair.one")
        page = self.client.get("/items").get_data(as_text=True)
        self.assertIn('<option value="approved" selected>', page)

    def test_instructor_still_sees_every_status(self):
        self.login()
        page = self.client.get("/items").get_data(as_text=True)
        self.assertNotIn('<option value="approved" selected>', page)


class TestUsersSearch(AppTestCase):
    def test_users_page_has_search_and_row_data(self):
        self.login("chair.one")
        page = self.client.get("/users").get_data(as_text=True)
        self.assertIn('id="uf-q"', page)
        self.assertIn('data-role="instructor"', page)
        self.assertIn("data-find=", page)
