"""External APIs with unittest.mock.patch so the tests never use the internet."""
import tempfile
import unittest
from unittest import mock

import requests

from models.exceptions import TriviaServiceError
from services.trivia import TriviaClient

SAMPLE = {"response_code": 0, "results": [
    {"type": "multiple", "difficulty": "medium", "category": "Science: Computers",
     "question": "What does &quot;HTML&quot; stand for?", "correct_answer": "Hypertext Markup Language",
     "incorrect_answers": ["Hyper Tool Markup Language", "Home Text Making Language", "High Text Mark Language"]},
    {"type": "boolean", "difficulty": "easy", "category": "Science: Computers",
     "question": "Linux was first created as an alternative to Windows XP.", "correct_answer": "False",
     "incorrect_answers": ["True"]},
]}


def fake_response(status=200, payload=None):
    res = mock.Mock()
    res.status_code = status
    res.json.return_value = payload if payload is not None else SAMPLE
    if status >= 400:
        res.raise_for_status.side_effect = requests.HTTPError(f"{status} error")
    else:
        res.raise_for_status.return_value = None
    return res


class TestTriviaClient(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp()
        self.client = TriviaClient("https://opentdb.com/api.php", self.cache, cache_hours=24, timeout=2)

    @mock.patch("services.trivia.requests.get")
    def test_maps_questions_and_unescapes_html(self, get):
        get.return_value = fake_response()
        rows = self.client.fetch(2, 18, "average")
        self.assertEqual(rows[0]["stem"], 'What does "HTML" stand for?')
        self.assertEqual(rows[0]["item_type"], "mcq")
        self.assertEqual(rows[0]["difficulty"], "average")
        self.assertEqual(rows[1]["item_type"], "tf")
        self.assertEqual(get.call_args.kwargs["params"]["difficulty"], "medium")
        self.assertEqual(get.call_args.kwargs["timeout"], 2)

    @mock.patch("services.trivia.requests.get")
    def test_second_call_uses_cache(self, get):
        get.return_value = fake_response()
        self.client.fetch(2, 18)
        self.client.fetch(2, 18)
        self.assertEqual(get.call_count, 1)

    @mock.patch("services.trivia.requests.get", side_effect=requests.Timeout("slow"))
    def test_timeout_gives_friendly_error(self, _get):
        with self.assertRaises(TriviaServiceError) as ctx:
            self.client.fetch(5, 18, use_cache=False)
        self.assertIn("took too long", ctx.exception.message)

    @mock.patch("services.trivia.requests.get")
    def test_http_error_and_rate_limit(self, get):
        get.return_value = fake_response(status=500)
        with self.assertRaises(TriviaServiceError):
            self.client.fetch(5, 18, use_cache=False)
        get.return_value = fake_response(status=429)
        with self.assertRaises(TriviaServiceError) as ctx:
            self.client.fetch(5, 18, use_cache=False)
        self.assertIn("rate limit", ctx.exception.message)

    @mock.patch("services.trivia.requests.get")
    def test_api_response_code_errors(self, get):
        get.return_value = fake_response(payload={"response_code": 1, "results": []})
        with self.assertRaises(TriviaServiceError):
            self.client.fetch(50, 18, use_cache=False)

    def test_amount_boundaries(self):
        for bad in (0, 51):
            with self.assertRaises(TriviaServiceError):
                self.client.fetch(bad)


if __name__ == "__main__":
    unittest.main()
