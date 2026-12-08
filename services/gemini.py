"""Optional AI drafting with the Gemini API free tier.

Status: Inactive unless GEMINI_API_KEY is set in .env. The key is used only
on the server. Two ways to draft:
  * draft(): a few items about a topic name (source "gemini").
  * generate_from_lesson(): up to 30 items written from an uploaded lesson file
    (PDF, Word, PowerPoint, text or image; source "lesson").
Every drafted item is saved as "pending", so the program chair must review it
before it can appear in a test.
"""
import base64
import json
import logging
import re
import time

import requests

from models.exceptions import AIDraftServiceError, ValidationError
from models.item import BLOOM_LEVELS, DIFFICULTIES, ITEM_TYPES

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# The free tier often answers 503 ("model is overloaded") for a few seconds. Those
# errors are retried once, then tried once more on a lighter backup model.
RETRY_STATUSES = (500, 502, 503, 504)
RETRY_DELAYS = (2,)  # seconds to wait before each retry on the same model
FALLBACK_MODEL = "gemini-2.5-flash-lite"
log = logging.getLogger(__name__)
PROMPT = """You write exam items for a college course.
Topic: {topic}. Difficulty: {difficulty}. Item type: {item_type}.
Write {count} items. Reply with JSON only: a list of objects with keys
"stem", "choices" (list of 4 strings for mcq, empty list otherwise), "answer".
For tf the answer is "True" or "False". Do not number the items."""
_JSON_RE = re.compile(r"\[.*\]", re.DOTALL)

TYPE_NAMES = {"mcq": "multiple choice (4 choices)", "tf": "true or false",
              "identification": "identification (short answer)"}
MAX_LESSON_ITEMS = 30
LESSON_PROMPT = """You are an experienced college instructor writing a fair exam.
Read the lesson material provided{source} and write exactly {count} exam items about it.

Rules:
- Every item must be answerable from the lesson material only. Do not use outside facts.
- Item types to use: {types}. {type_mix}
- Difficulty: {difficulty}.
- Bloom level: {bloom}.
- Each question (stem) is 10 to 600 characters, clear, and has exactly one correct answer.
- Multiple choice: exactly 4 different choices; the answer must be copied exactly from the choices.
  Do not use "all of the above" or "none of the above".
- True or false: choices is an empty list and the answer is "True" or "False". Mix true and false answers.
- Identification: choices is an empty list and the answer is a short term of 1 to 4 words.
- Do not repeat questions. Do not number them.

Reply with JSON only: a list of objects with the keys
"item_type" (one of: {type_keys}), "stem", "choices", "answer",
"difficulty" (easy, average or difficult) and "bloom" (remember, understand, apply or analyze).
{text_block}"""


class GeminiDrafter:
    def __init__(self, api_key: str, model: str, timeout: float = 15.0):
        self.__api_key = api_key  # private: never sent to the browser
        self.model = model
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.__api_key)

    def _post(self, body: dict, timeout: float):
        """POST to Gemini, retrying when Google is briefly overloaded (5xx).

        Returns the first response that is not a 5xx; raises AIDraftServiceError with a
        message the user can act on. The key is sent in a header, never in the URL."""
        models = [self.model] + ([FALLBACK_MODEL] if self.model != FALLBACK_MODEL else [])
        last_status = None
        for model in models:
            for attempt in range(len(RETRY_DELAYS) + 1):
                try:
                    res = requests.post(ENDPOINT.format(model=model), json=body, timeout=timeout,
                                        headers={"x-goog-api-key": self.__api_key})
                except requests.Timeout as exc:
                    raise AIDraftServiceError("Gemini took too long to answer. Try a smaller file "
                                              "or fewer questions, then try again.") from exc
                except requests.ConnectionError as exc:
                    raise AIDraftServiceError("Cannot reach Gemini. Check your internet connection "
                                              "and try again.") from exc
                except requests.RequestException as exc:
                    raise AIDraftServiceError("Gemini is unavailable right now. Try again later.") from exc
                if res.status_code not in RETRY_STATUSES:
                    return res
                last_status = res.status_code
                log.warning("Gemini %s answered %s (try %s)", model, res.status_code, attempt + 1)
                if attempt < len(RETRY_DELAYS):
                    time.sleep(RETRY_DELAYS[attempt])
        raise AIDraftServiceError(f"Gemini is busy right now (error {last_status}). This happens on the "
                                  "free tier when many people use it; wait a minute and try again.")

    @staticmethod
    def _google_reason(res) -> str:
        """Google's own short error text, if the response carries one."""
        try:
            return str(res.json()["error"]["message"])[:200]
        except (ValueError, KeyError, TypeError, AttributeError):
            return ""

    def draft(self, topic: str, difficulty: str, item_type: str, count: int = 3) -> list:
        if not self.enabled:
            raise AIDraftServiceError("AI drafting is inactive. Set GEMINI_API_KEY in .env to enable it.")
        if not 1 <= int(count) <= 5:
            raise AIDraftServiceError("Draft 1 to 5 items at a time.")
        body = {"contents": [{"parts": [{"text": PROMPT.format(
            topic=topic, difficulty=difficulty, item_type=item_type, count=count)}]}]}
        res = self._post(body, self.timeout)
        try:
            res.raise_for_status()
            text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
        except requests.RequestException as exc:
            raise AIDraftServiceError(f"Gemini returned an error. {self._google_reason(res)}".strip()) from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise AIDraftServiceError("Gemini returned an unexpected response.") from exc
        return self.parse(text, difficulty, item_type, topic)

    def generate_from_lesson(self, lesson, topic: str, count: int, difficulty: str,
                             item_types, bloom: str = "any") -> list:
        """Write `count` items from an uploaded lesson (a services.lesson_reader.Lesson).

        difficulty: easy, average, difficult or "mixed"; item_types: any of mcq, tf,
        identification; bloom: one Bloom level or "any". Returns rows for the pipeline.
        """
        if not self.enabled:
            raise AIDraftServiceError("AI generation is inactive. Set GEMINI_API_KEY in .env to enable it.")
        wanted = set(item_types or ())
        item_types = [t for t in ITEM_TYPES if t in wanted]
        if not item_types:
            raise ValidationError("Choose at least one item type.")
        try:
            count = int(count)
        except (TypeError, ValueError):
            raise ValidationError("Number of items must be a whole number.") from None
        if not 1 <= count <= MAX_LESSON_ITEMS:
            raise ValidationError(f"Generate 1 to {MAX_LESSON_ITEMS} items at a time.")
        if difficulty not in DIFFICULTIES + ("mixed",):
            raise ValidationError("Choose a difficulty.")
        if bloom not in BLOOM_LEVELS + ("any",):
            raise ValidationError("Choose a Bloom level.")

        prompt = LESSON_PROMPT.format(
            source=" (the attached file)" if lesson.is_inline else " below",
            count=count,
            types=", ".join(TYPE_NAMES[t] for t in item_types),
            type_mix="Spread the items evenly across these types." if len(item_types) > 1 else "",
            type_keys=", ".join(item_types),
            difficulty=("a mix of about 30% easy, 50% average and 20% difficult" if difficulty == "mixed"
                        else f"every item is {difficulty}"),
            bloom=("a mix of remember, understand, apply and analyze" if bloom == "any"
                   else f"every item is at the {bloom} level"),
            text_block="" if lesson.is_inline else "\nLesson material:\n<<<\n" + lesson.text + "\n>>>",
        )
        parts = [{"text": prompt}]
        if lesson.is_inline:
            parts.append({"inline_data": {"mime_type": lesson.mime_type,
                                          "data": base64.b64encode(lesson.data).decode("ascii")}})
        body = {"contents": [{"parts": parts}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
        res = self._post(body, max(self.timeout, 120))
        if res.status_code == 429:
            raise AIDraftServiceError("The Gemini free-tier limit was reached. Wait a minute and try again.")
        if res.status_code in (400, 401, 403):
            log.warning("Gemini refused the lesson request: %s %s", res.status_code, self._google_reason(res))
            raise AIDraftServiceError(("Gemini refused the request. Check that GEMINI_API_KEY is valid "
                                       "and that the file is not damaged. " + self._google_reason(res)).strip())
        try:
            res.raise_for_status()
            text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
        except requests.RequestException as exc:
            log.warning("Gemini error on lesson request: %s %s", res.status_code, self._google_reason(res))
            raise AIDraftServiceError(f"Gemini returned error {res.status_code}. "
                                      f"{self._google_reason(res)}".strip()) from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise AIDraftServiceError("Gemini returned an unexpected response "
                                      "(the file may be unreadable or blocked).") from exc
        return self.parse_lesson(text, topic, item_types, difficulty, bloom, count)

    @staticmethod
    def parse_lesson(text: str, topic: str, item_types, difficulty: str, bloom: str, count: int) -> list:
        """Like parse(), but each object carries its own type, difficulty and Bloom level.
        Values outside what the user asked for are corrected; the pipeline validates the rest."""
        match = _JSON_RE.search(text or "")
        if not match:
            raise AIDraftServiceError("Gemini did not return a JSON list.")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise AIDraftServiceError("Gemini returned invalid JSON.") from exc
        rows = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("item_type", "")).strip().lower()
            if kind not in item_types:
                kind = "mcq" if entry.get("choices") and "mcq" in item_types else item_types[0]
            level = str(entry.get("difficulty", "")).strip().lower()
            if difficulty != "mixed":
                level = difficulty
            elif level not in DIFFICULTIES:
                level = "average"
            blm = str(entry.get("bloom", "")).strip().lower()
            if bloom != "any":
                blm = bloom
            elif blm not in BLOOM_LEVELS:
                blm = "understand"
            rows.append({
                "item_type": kind,
                "stem": str(entry.get("stem", "")).strip(),
                "choices": "|".join(str(c).strip() for c in entry.get("choices") or []) if kind == "mcq" else "",
                "answer": str(entry.get("answer", "")).strip(),
                "difficulty": level,
                "topic": topic,
                "bloom": blm,
                "points": "1",
                "source": "lesson",
            })
        if not rows:
            raise AIDraftServiceError("Gemini did not write any items from this file.")
        return rows[:count]

    @staticmethod
    def parse(text: str, difficulty: str, item_type: str, topic: str) -> list:
        match = _JSON_RE.search(text or "")
        if not match:
            raise AIDraftServiceError("Gemini did not return a JSON list.")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise AIDraftServiceError("Gemini returned invalid JSON.") from exc
        rows = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            rows.append({
                "item_type": item_type,
                "stem": str(entry.get("stem", "")),
                "choices": "|".join(str(c) for c in entry.get("choices") or []),
                "answer": str(entry.get("answer", "")),
                "difficulty": difficulty,
                "topic": topic,
                "bloom": "understand",
                "points": "1",
                "source": "gemini",
            })
        return rows


def drafter_from_config(config) -> GeminiDrafter:
    return GeminiDrafter(config["GEMINI_API_KEY"], config["GEMINI_MODEL"])
