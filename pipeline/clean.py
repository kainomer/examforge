"""Stage 3: Clean. Trim and collapse spaces, turn synonyms into standard values,
fill defaults, split choices, and drop duplicates using sets (duplicates inside
the file and questions that already exist in the bank)."""
import re

from models.item import normalize_stem, tidy_stem
from pipeline.base import PipelineStage
from pipeline.validate import DIFFICULTY_WORDS, TYPE_WORDS


def tidy(text) -> str:
    return " ".join(str(text or "").split())


CODE_START = re.compile(r"^[a-z_][a-z0-9_]*[(.\[_=]")


def should_capitalize(stem: str) -> bool:
    """Capitalize a sentence, but never code such as int(input()) or s.upper()."""
    return bool(stem) and stem[0].islower() and not CODE_START.match(stem)


def clean_row(row: dict) -> dict:
    kind = TYPE_WORDS[str(row["item_type"]).strip().lower()]
    answer = tidy(row["answer"])
    choices = []
    if kind == "mcq":
        seen, choices = set(), []
        for choice in str(row.get("choices", "")).split("|"):
            choice = tidy(choice)
            if choice and choice.lower() not in seen:   # drop repeated choices
                seen.add(choice.lower())
                choices.append(choice)
    elif kind == "tf":
        answer = "True" if answer.lower() in ("true", "t") else "False"
    stem = tidy_stem(row["stem"])
    if should_capitalize(stem):
        stem = stem[0].upper() + stem[1:]
    return {
        "_row": row.get("_row", 0),
        "item_type": kind,
        "topic": tidy(row["topic"]),
        "stem": stem,
        "choices": choices,
        "answer": answer,
        "difficulty": DIFFICULTY_WORDS[str(row["difficulty"]).strip().lower()],
        "bloom": tidy(row.get("bloom")).lower() or "remember",
        "points": int(str(row.get("points") or "1").strip()),
        "source": tidy(row.get("source")) or "csv",
    }


class CleanStage(PipelineStage):
    name = "Clean"
    description = "Standardize values and remove duplicates with sets"

    def run(self, records, ctx):
        seen_keys = {}   # stem key -> row number of the first copy (dict keeps the set lookup speed)
        cleaned = []
        for row in records:
            try:
                item = clean_row(row)
            except (KeyError, TypeError, ValueError):  # skip one odd row, keep the rest
                ctx.reject(self.name, row, "This row has a value NexTest could not read.")
                continue
            key = normalize_stem(item["stem"])
            if key in ctx.existing_keys:
                ctx.reject(self.name, row, "Duplicate: this question is already in the bank.")
                continue
            if key in seen_keys:
                ctx.reject(self.name, row, "Duplicate: the same question appears earlier in this file"
                                           f" (row {seen_keys[key]}).")
                continue
            seen_keys[key] = row.get("_row", 0)
            item["stem_key"] = key
            cleaned.append(item)
        return cleaned
