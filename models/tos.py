"""Table of specifications (TOS).

A TOS says how many items a test needs from each topic and at each difficulty.
Instructors give topic weights (percent) and a difficulty split (percent);
compute_cells() turns them into whole-number item counts that always add up
to the requested total, using the largest remainder method with integer
arithmetic (// and %).
"""
from models.exceptions import TOSConstraintError
from models.item import DIFFICULTIES

PERCENT_SCALE = 100 * 100  # topic % times difficulty % = 10 ** 4


def largest_remainder(total: int, weights: list) -> list:
    """Split `total` by percentage weights (summing to 100) into whole numbers
    that add up to exactly `total`. Biggest remainders get the leftover units."""
    shares = [total * w // 100 for w in weights]
    remainders = [total * w % 100 for w in weights]
    leftover = total - sum(shares)
    for index in sorted(range(len(weights)), key=lambda i: remainders[i], reverse=True):
        if leftover <= 0:
            break
        if remainders[index] > 0:
            shares[index] += 1
            leftover -= 1
    return shares


class TableOfSpecifications:
    MIN_ITEMS, MAX_ITEMS = 5, 150

    def __init__(self, title, total_items, topic_weights, difficulty_split,
                 tos_id=None, owner_id=None, subject="", is_template=False,
                 created_at=None):
        self.id = tos_id
        self.title = " ".join((title or "").split())
        self.subject = (subject or "").strip()
        self.total_items = total_items
        # topic_weights: list of {"topic_id": int, "weight": int}
        self.topic_weights = [dict(t) for t in (topic_weights or [])]
        # difficulty_split: {"easy": 30, "average": 50, "difficult": 20}
        self.difficulty_split = dict(difficulty_split or {})
        self.owner_id = owner_id
        self.is_template = bool(is_template)
        self.created_at = created_at
        self._cells_cache = None  # protected cache of computed cells

    def validate(self) -> None:
        if len(self.title) < 3:
            raise TOSConstraintError("Title must be at least 3 characters.")
        try:
            self.total_items = int(self.total_items)
        except (TypeError, ValueError):
            raise TOSConstraintError("Total items must be a whole number.") from None
        if not self.MIN_ITEMS <= self.total_items <= self.MAX_ITEMS:
            raise TOSConstraintError(
                f"Total items must be from {self.MIN_ITEMS} to {self.MAX_ITEMS}.")
        if not self.topic_weights:
            raise TOSConstraintError("Add at least one topic.")

        seen_topics = set()
        weight_sum = 0
        for row in self.topic_weights:
            try:
                row["topic_id"] = int(row["topic_id"])
                row["weight"] = int(row["weight"])
            except (KeyError, TypeError, ValueError):
                raise TOSConstraintError("Every topic row needs a topic and a whole-number weight.") from None
            if row["topic_id"] in seen_topics:
                raise TOSConstraintError("Each topic may appear only once.")
            if row["weight"] <= 0:
                raise TOSConstraintError("Topic weights must be greater than 0.")
            seen_topics.add(row["topic_id"])
            weight_sum += row["weight"]
        if weight_sum != 100:
            raise TOSConstraintError(f"Topic weights must add up to 100% (now {weight_sum}%).")

        split_sum = 0
        for level in DIFFICULTIES:
            try:
                value = int(self.difficulty_split.get(level, 0))
            except (TypeError, ValueError):
                raise TOSConstraintError("Difficulty percentages must be whole numbers.") from None
            if value < 0:
                raise TOSConstraintError("Difficulty percentages cannot be negative.")
            self.difficulty_split[level] = value
            split_sum += value
        extra = set(self.difficulty_split) - set(DIFFICULTIES)
        if extra:
            raise TOSConstraintError(f"Unknown difficulty: {', '.join(sorted(extra))}.")
        if split_sum != 100:
            raise TOSConstraintError(f"Difficulty split must add up to 100% (now {split_sum}%).")
        self._cells_cache = None

    def compute_cells(self) -> list:
        """Return [{topic_id, difficulty, count}] whose counts sum to total_items.

        Controlled rounding: topic totals follow the topic weights and level
        totals follow the difficulty split (both by largest remainder), then
        each cell gets its floor plus extra items, largest fraction first,
        without breaking either total.
        """
        if self._cells_cache is not None:
            return [dict(c) for c in self._cells_cache]
        self.validate()
        topic_targets = largest_remainder(self.total_items, [r["weight"] for r in self.topic_weights])
        level_targets = largest_remainder(self.total_items, [self.difficulty_split[l] for l in DIFFICULTIES])

        cells = []
        for r_index, row in enumerate(self.topic_weights):
            for c_index, level in enumerate(DIFFICULTIES):
                numerator = self.total_items * row["weight"] * self.difficulty_split[level]
                cells.append({"topic_id": row["topic_id"], "difficulty": level,
                              "count": numerator // PERCENT_SCALE, "_rem": numerator % PERCENT_SCALE,
                              "_r": r_index, "_c": c_index})
        row_left = list(topic_targets)
        col_left = list(level_targets)
        for cell in cells:
            row_left[cell["_r"]] -= cell["count"]
            col_left[cell["_c"]] -= cell["count"]

        ordered = sorted(cells, key=lambda c: c["_rem"], reverse=True)
        for need_fraction in (True, False):          # pass 1: real fractions; pass 2: any cell
            for cell in ordered:
                if need_fraction and cell["_rem"] == 0:
                    continue
                if row_left[cell["_r"]] > 0 and col_left[cell["_c"]] > 0:
                    cell["count"] += 1
                    row_left[cell["_r"]] -= 1
                    col_left[cell["_c"]] -= 1
        for cell in ordered:                           # last resort: keep topic totals exact
            while row_left[cell["_r"]] > 0 and self.difficulty_split[cell["difficulty"]] > 0:
                cell["count"] += 1
                row_left[cell["_r"]] -= 1

        result = [{"topic_id": c["topic_id"], "difficulty": c["difficulty"], "count": c["count"]}
                  for c in cells if c["count"] > 0]
        self._cells_cache = result
        return [dict(c) for c in result]

    def topic_totals(self) -> dict:
        totals = {}
        for cell in self.compute_cells():
            totals[cell["topic_id"]] = totals.get(cell["topic_id"], 0) + cell["count"]
        return totals

    def difficulty_totals(self) -> dict:
        totals = {level: 0 for level in DIFFICULTIES}
        for cell in self.compute_cells():
            totals[cell["difficulty"]] += cell["count"]
        return totals

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "subject": self.subject,
            "total_items": self.total_items,
            "topic_weights": self.topic_weights,
            "difficulty_split": self.difficulty_split,
            "owner_id": self.owner_id,
            "is_template": self.is_template,
            "created_at": self.created_at,
        }
