"""Stage 2: Validate. Reject rows with missing required fields, wrong types or
out-of-range values. Each check raises InvalidItemError; the stage catches it,
logs the row with the reason, and keeps going with the next row."""
import re

from models.exceptions import InvalidItemError
from models.item import BLOOM_LEVELS, ITEM_TYPES, MAX_STEM, MIN_STEM
from pipeline.base import PipelineStage

REQUIRED = ("item_type", "topic", "stem", "answer", "difficulty")
DIFFICULTY_WORDS = {"easy": "easy", "average": "average", "medium": "average",
                    "moderate": "average", "difficult": "difficult", "hard": "difficult"}
WHOLE_NUMBER = re.compile(r"-?[0-9]+")  # ASCII digits only: "²" or "١" are not points
TYPE_WORDS = {"mcq": "mcq", "multiple choice": "mcq", "tf": "tf", "true/false": "tf",
              "true or false": "tf", "boolean": "tf", "identification": "identification",
              "id": "identification", "short answer": "identification"}


def check_row(row: dict) -> None:
    """Raise InvalidItemError with a readable reason if the row is not usable."""
    if row.get("_problem"):  # the file reader already found what is wrong with this line
        raise InvalidItemError(row["_problem"])
    for field in REQUIRED:
        if not str(row.get(field, "")).strip():
            raise InvalidItemError(f"Missing required field: {field}.")

    item_type = str(row["item_type"]).strip().lower()
    if item_type not in TYPE_WORDS:
        raise InvalidItemError(f"Unknown item type '{row['item_type']}'. Use {', '.join(ITEM_TYPES)}.")
    if str(row["difficulty"]).strip().lower() not in DIFFICULTY_WORDS:
        raise InvalidItemError(f"Unknown difficulty '{row['difficulty']}'. Use easy, average or difficult.")

    stem_length = len(" ".join(str(row["stem"]).split()))
    if stem_length < MIN_STEM or stem_length > MAX_STEM:
        raise InvalidItemError(f"Question length {stem_length} is outside {MIN_STEM} to {MAX_STEM} characters.")

    points = str(row.get("points", "") or "1").strip()
    if not WHOLE_NUMBER.fullmatch(points):
        raise InvalidItemError(f"Points '{points}' is not a whole number.")
    if not 1 <= int(points) <= 10:
        raise InvalidItemError(f"Points {points} is outside 1 to 10.")

    bloom = str(row.get("bloom", "") or "").strip().lower()
    if bloom and bloom not in BLOOM_LEVELS:
        raise InvalidItemError(f"Unknown Bloom level '{bloom}'.")

    kind = TYPE_WORDS[item_type]
    if kind == "mcq":
        choices = [c for c in str(row.get("choices", "")).split("|") if c.strip()]
        if len(choices) < 3:
            raise InvalidItemError("Multiple choice needs at least 3 choices separated by |.")
        if str(row["answer"]).strip().lower() not in {c.strip().lower() for c in choices}:
            raise InvalidItemError("The answer is not one of the choices.")
    elif kind == "tf":
        if str(row["answer"]).strip().lower() not in {"true", "false", "t", "f"}:
            raise InvalidItemError("True or false answer must be True or False.")


class ValidateStage(PipelineStage):
    name = "Validate"
    description = "Reject missing fields, wrong types and out-of-range values"

    def run(self, records, ctx):
        valid = []
        for row in records:
            try:
                check_row(row)
            except InvalidItemError as exc:
                ctx.reject(self.name, row, exc.message)
                continue
            except Exception:  # one odd row must never stop the whole import
                ctx.reject(self.name, row, "This row has a value NexTest could not read.")
                continue
            valid.append(row)
        return valid
