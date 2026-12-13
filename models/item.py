"""Exam items.

Item is the base class. MultipleChoiceItem, TrueFalseItem and
IdentificationItem override validate(), check_answer(), shuffled_choices()
and answer_label(), so the generator, the printer and the API can treat any
item the same way (polymorphism).
"""
import re
import string

from models.exceptions import InvalidItemError

DIFFICULTIES = ("easy", "average", "difficult")
ITEM_TYPES = ("mcq", "tf", "identification")
BLOOM_LEVELS = ("remember", "understand", "apply", "analyze")
STATUSES = ("pending", "approved", "rejected", "retired")
LETTERS = string.ascii_uppercase  # "ABCD..."

MIN_STEM, MAX_STEM = 10, 600
_SPACE_RE = re.compile(r"\s+")
_END_PUNCT_RE = re.compile(r"[.,;:!?]+(?=\s|$)")
_SYMBOL_RE = re.compile(r"([^\w\s])")


def tidy_stem(stem) -> str:
    """Clean a question while keeping any code sample intact.

    The question text (before the first blank line) has its spaces collapsed.
    A code sample after the blank line keeps its line breaks and indentation;
    only trailing spaces and extra blank lines are removed.
    """
    text = str(stem or "").strip()
    question, _, code = text.partition("\n\n")
    question = "\n".join(" ".join(line.split()) for line in question.splitlines() if line.strip())
    if not code.strip():
        return question
    out = []
    for line in code.strip("\n").splitlines():
        line = line.rstrip()
        if line == "" and out and out[-1] == "":
            continue
        out.append(line)
    return question + "\n\n" + "\n".join(out)


def normalize_stem(stem: str) -> str:
    """Build the duplicate key for a question.

    Case, spacing and sentence punctuation at the end of words are ignored,
    so "What is a set?" and "what  is a SET" match. Symbols inside code are
    kept, so print(7 // 2) and print(7 % 2), or x[1:] and x[:1], stay
    different questions. Two items with the same key are duplicates
    (checked by the Clean stage with a set, O(1) lookup).
    """
    text = (stem or "").lower().replace('"', "'")
    text = _END_PUNCT_RE.sub(" ", text)
    text = _SYMBOL_RE.sub(r" \1 ", text)
    return _SPACE_RE.sub(" ", text).strip()


class Item:
    """Base class shared by every item type."""

    item_type = "base"
    type_label = "Item"

    def __init__(self, stem, answer, topic_id=None, difficulty="average",
                 bloom="remember", points=1, choices=None, item_id=None,
                 status="pending", source="manual", author_id=None, **extra):
        self.id = item_id
        self.stem = tidy_stem(stem)
        self.answer = str(answer if answer is not None else "").strip()
        self.topic_id = topic_id
        self.difficulty = (difficulty or "").strip().lower()
        self.bloom = (bloom or "remember").strip().lower()
        self.points = points
        self.choices = list(choices or [])
        self.status = status
        self.source = source
        self.author_id = author_id
        self.extra = extra

    # ---- shared validation ------------------------------------------
    def validate(self) -> None:
        if not (MIN_STEM <= len(self.stem) <= MAX_STEM):
            raise InvalidItemError(f"Question must be {MIN_STEM} to {MAX_STEM} characters long.")
        if self.difficulty not in DIFFICULTIES:
            raise InvalidItemError("Difficulty must be easy, average or difficult.")
        if self.bloom not in BLOOM_LEVELS:
            raise InvalidItemError("Bloom level must be remember, understand, apply or analyze.")
        try:
            pts = int(self.points)
        except (TypeError, ValueError):
            raise InvalidItemError("Points must be a whole number.") from None
        if not 1 <= pts <= 10:
            raise InvalidItemError("Points must be from 1 to 10.")
        self.points = pts
        if not self.answer:
            raise InvalidItemError("Answer is required.")

    # ---- behaviour that subclasses override -------------------------
    def check_answer(self, response: str) -> bool:
        raise NotImplementedError

    def shuffled_choices(self, rng):
        """Return (choices_in_print_order, answer_label). Base: no choices."""
        return [], self.answer

    def answer_label(self) -> str:
        return self.answer

    @property
    def stem_key(self) -> str:
        return normalize_stem(self.stem)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "item_type": self.item_type,
            "type_label": self.type_label,
            "stem": self.stem,
            "choices": self.choices,
            "answer": self.answer,
            "topic_id": self.topic_id,
            "difficulty": self.difficulty,
            "bloom": self.bloom,
            "points": self.points,
            "status": self.status,
            "source": self.source,
            "author_id": self.author_id,
            **{k: v for k, v in self.extra.items() if k not in ("password_hash",)},
        }

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} #{self.id} {self.stem[:30]!r}>"


class MultipleChoiceItem(Item):
    item_type = "mcq"
    type_label = "Multiple choice"
    MIN_CHOICES, MAX_CHOICES = 3, 6

    def validate(self) -> None:
        super().validate()
        cleaned = [" ".join(str(c).split()) for c in self.choices if str(c).strip()]
        if not self.MIN_CHOICES <= len(cleaned) <= self.MAX_CHOICES:
            raise InvalidItemError(
                f"Multiple choice needs {self.MIN_CHOICES} to {self.MAX_CHOICES} choices.")
        lowered = [c.lower() for c in cleaned]
        if len(set(lowered)) != len(lowered):
            raise InvalidItemError("Choices must not repeat.")
        if self.answer.lower() not in lowered:
            raise InvalidItemError("The answer must be one of the choices.")
        self.choices = cleaned
        self.answer = cleaned[lowered.index(self.answer.lower())]

    def check_answer(self, response: str) -> bool:
        response = (response or "").strip()
        if len(response) == 1 and response.upper() in LETTERS[:len(self.choices)]:
            response = self.choices[LETTERS.index(response.upper())]
        return response.lower() == self.answer.lower()

    def shuffled_choices(self, rng):
        order = list(self.choices)
        rng.shuffle(order)
        label = LETTERS[order.index(self.answer)]
        return order, label

    def answer_label(self) -> str:
        return LETTERS[self.choices.index(self.answer)] if self.answer in self.choices else "?"


class TrueFalseItem(Item):
    item_type = "tf"
    type_label = "True or false"
    TRUE_WORDS = {"true", "t", "yes", "1"}
    FALSE_WORDS = {"false", "f", "no", "0"}

    def __init__(self, stem, answer, **kwargs):
        kwargs["choices"] = ["True", "False"]
        super().__init__(stem, answer, **kwargs)

    def validate(self) -> None:
        super().validate()
        word = self.answer.lower()
        if word in self.TRUE_WORDS:
            self.answer = "True"
        elif word in self.FALSE_WORDS:
            self.answer = "False"
        else:
            raise InvalidItemError("True or false answer must be True or False.")
        self.choices = ["True", "False"]

    def check_answer(self, response: str) -> bool:
        word = (response or "").strip().lower()
        if self.answer == "True":
            return word in self.TRUE_WORDS
        return word in self.FALSE_WORDS

    def shuffled_choices(self, rng):
        return ["True", "False"], self.answer  # never shuffled: True stays first


class IdentificationItem(Item):
    """Short-answer item. Alternative accepted answers are separated by |."""

    item_type = "identification"
    type_label = "Identification"

    def __init__(self, stem, answer, **kwargs):
        kwargs["choices"] = []
        super().__init__(stem, answer, **kwargs)

    def validate(self) -> None:
        super().validate()
        if len(self.answer) > 120:
            raise InvalidItemError("Identification answer must be 120 characters or fewer.")

    def accepted_answers(self) -> set:
        return {a.strip().lower() for a in self.answer.split("|") if a.strip()}

    def check_answer(self, response: str) -> bool:
        return (response or "").strip().lower() in self.accepted_answers()

    def answer_label(self) -> str:
        return self.answer.split("|")[0].strip()

    def shuffled_choices(self, rng):
        return [], self.answer_label()


ITEM_CLASSES = {"mcq": MultipleChoiceItem, "tf": TrueFalseItem,
                "identification": IdentificationItem}


def item_from_dict(data: dict) -> Item:
    """Factory: build the right Item subclass from a dict or database row."""
    data = dict(data)
    item_type = (data.pop("item_type", "") or "").strip().lower()
    cls = ITEM_CLASSES.get(item_type)
    if cls is None:
        raise InvalidItemError("Item type must be mcq, tf or identification.")
    stem = data.pop("stem", "")
    answer = data.pop("answer", "")
    if "id" in data:
        data["item_id"] = data.pop("id")
    if cls is not MultipleChoiceItem:
        data.pop("choices", None)
    return cls(stem, answer, **data)
