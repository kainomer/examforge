"""Open Trivia DB client (https://opentdb.com/api_config.php).

Used by the pipeline's Acquire stage to import sample items. No API key is
needed. The client sets a timeout, checks the HTTP status and the API's own
response_code, unescapes HTML entities, and caches results on disk for
OPENTDB_CACHE_HOURS so repeated imports stay within the free rate limit
(about one request every 5 seconds per IP).
"""
import hashlib
import html
import json
import time
from pathlib import Path

import requests

from models.exceptions import TriviaServiceError

CATEGORIES = {9: "General Knowledge", 18: "Science: Computers", 19: "Science: Mathematics",
              30: "Science: Gadgets"}
DIFFICULTY_MAP = {"easy": "easy", "medium": "average", "hard": "difficult"}
REVERSE_DIFFICULTY = {v: k for k, v in DIFFICULTY_MAP.items()}
RESPONSE_CODES = {
    1: "Open Trivia DB has no questions for that combination. Try fewer items or another difficulty.",
    2: "Open Trivia DB rejected the request parameters.",
    3: "Open Trivia DB session token not found.",
    4: "Open Trivia DB session token has run out of questions.",
    5: "Open Trivia DB rate limit reached. Wait 5 seconds and try again.",
}
USER_AGENT = "ExamForge/1.0 (ELEC4 case study; educational use)"


class TriviaClient:
    def __init__(self, base_url: str, cache_dir, cache_hours: int = 24, timeout: float = 6.0):
        self.base_url = base_url
        self._cache_dir = Path(cache_dir)
        self._cache_seconds = cache_hours * 60 * 60
        self._timeout = timeout

    # ---- cache ------------------------------------------------------
    def _cache_path(self, params: dict) -> Path:
        key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]
        return self._cache_dir / f"opentdb_{key}.json"

    def _read_cache(self, params):
        path = self._cache_path(params)
        if not path.exists():
            return None
        if time.time() - path.stat().st_mtime > self._cache_seconds:
            return None
        try:
            with path.open(encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    def _write_cache(self, params, data) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            with self._cache_path(params).open("w", encoding="utf-8") as fh:
                json.dump(data, fh)
        except OSError:
            pass  # caching is best effort; never fail the request because of it

    # ---- API call ---------------------------------------------------
    def fetch(self, amount: int = 10, category: int = 18, difficulty: str = "",
              use_cache: bool = True) -> list:
        """Return a list of raw item dicts ready for the pipeline."""
        if not 1 <= int(amount) <= 50:
            raise TriviaServiceError("Amount must be from 1 to 50.")
        params = {"amount": int(amount), "category": int(category)}
        api_difficulty = REVERSE_DIFFICULTY.get(difficulty, difficulty)
        if api_difficulty in DIFFICULTY_MAP:
            params["difficulty"] = api_difficulty

        if use_cache:
            cached = self._read_cache(params)
            if cached is not None:
                return cached

        try:
            res = requests.get(self.base_url, params=params, timeout=self._timeout,
                               headers={"User-Agent": USER_AGENT})
            if res.status_code == 429:
                raise TriviaServiceError(RESPONSE_CODES[5])
            res.raise_for_status()
            payload = res.json()
        except TriviaServiceError:
            raise
        except requests.Timeout as exc:
            raise TriviaServiceError("Open Trivia DB took too long to answer. Try again later.") from exc
        except (requests.RequestException, ValueError) as exc:
            raise TriviaServiceError("Open Trivia DB is unavailable right now. Try again later.") from exc

        code = payload.get("response_code", 0)
        if code != 0:
            raise TriviaServiceError(RESPONSE_CODES.get(code, "Open Trivia DB returned an error."))
        items = [self.to_raw_item(q, params["category"]) for q in payload.get("results", [])]
        self._write_cache(params, items)
        return items

    @staticmethod
    def to_raw_item(question: dict, category: int) -> dict:
        """Map one Open Trivia DB question to our CSV-like raw row."""
        correct = html.unescape(question["correct_answer"])
        wrong = [html.unescape(a) for a in question.get("incorrect_answers", [])]
        is_boolean = question.get("type") == "boolean"
        return {
            "item_type": "tf" if is_boolean else "mcq",
            "stem": html.unescape(question["question"]),
            "choices": "" if is_boolean else "|".join([correct] + wrong),
            "answer": correct,
            "difficulty": DIFFICULTY_MAP.get(question.get("difficulty"), "average"),
            "topic": "Computer Science Trivia",
            "bloom": "remember",
            "points": "1",
            "source": "opentdb",
            "category": CATEGORIES.get(category, str(category)),
        }


def client_from_config(config) -> TriviaClient:
    return TriviaClient(config["OPENTDB_BASE_URL"], config["CACHE_DIR"],
                        config["OPENTDB_CACHE_HOURS"], config["HTTP_TIMEOUT"])
