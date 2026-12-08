"""A generated test and its randomized sets (Set A, Set B, ...)."""
import string

SET_LABELS = tuple(string.ascii_uppercase[:5])  # ("A", "B", "C", "D", "E")


class TestSet:
    """One printable version of a test with its own order and answer key."""

    __test__ = False  # tell test runners this is not a test case

    def __init__(self, label, entries=None):
        self.label = label
        # entries: [{"no": 1, "item_id": 5, "choices": [...], "answer": "B", "points": 1}]
        self.entries = list(entries or [])

    def add(self, item, choices, answer_label):
        self.entries.append({
            "no": len(self.entries) + 1,
            "item_id": item.id,
            "item_type": item.item_type,
            "stem": item.stem,
            "choices": choices,
            "answer": answer_label,
            "points": item.points,
            "difficulty": item.difficulty,
            "topic_id": item.topic_id,
        })

    @property
    def total_points(self) -> int:
        return sum(e["points"] for e in self.entries)

    def answer_key(self) -> list:
        return [{"no": e["no"], "item_id": e["item_id"], "answer": e["answer"],
                 "points": e["points"]} for e in self.entries]

    def item_ids(self) -> list:
        return [e["item_id"] for e in self.entries]

    def to_dict(self, include_key=True) -> dict:
        data = {"label": self.label, "total_points": self.total_points,
                "items": [{k: v for k, v in e.items() if include_key or k != "answer"}
                          for e in self.entries]}
        if include_key:
            data["answer_key"] = self.answer_key()
        return data


class GeneratedTest:
    __test__ = False

    def __init__(self, title, tos_id, created_by, mode="shuffle", seed=0,
                 exclude_days=30, test_id=None, sets=None, created_at=None):
        self.id = test_id
        self.title = title
        self.tos_id = tos_id
        self.created_by = created_by
        self.mode = mode
        self.seed = seed
        self.exclude_days = exclude_days
        self.sets = list(sets or [])
        self.created_at = created_at
        self.warnings = []

    @property
    def item_count(self) -> int:
        return len(self.sets[0].entries) if self.sets else 0

    def all_item_ids(self) -> set:
        ids = set()
        for test_set in self.sets:
            ids.update(test_set.item_ids())
        return ids
