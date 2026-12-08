"""Stage 4: Process (business logic). Resolve topic names to topic IDs, build the
right Item subclass for each row (polymorphism), run the item's own validate(),
and add item-writing quality flags that the program chair sees during review."""
from models.exceptions import InvalidItemError
from models.item import item_from_dict
from pipeline.base import PipelineStage

NEGATIVE_WORDS = (" not ", " except ", " never ")
CATCH_ALL = ("all of the above", "none of the above")


def quality_flags(item) -> list:
    """Common item-writing problems taught in test construction."""
    flags = []
    stem = f" {item.stem.lower()} "
    if any(word in stem for word in NEGATIVE_WORDS):
        flags.append("Negative wording in the question: make NOT or EXCEPT stand out.")
    if item.item_type == "mcq":
        lowered = [c.lower() for c in item.choices]
        if any(c in CATCH_ALL for c in lowered):
            flags.append("Uses 'all/none of the above'.")
        lengths = [len(c) for c in item.choices]
        if len(lengths) > 1 and len(item.answer) == max(lengths) and lengths.count(max(lengths)) == 1:
            longest_ratio = max(lengths) / max(1, sorted(lengths)[-2])
            if longest_ratio >= 1.5:
                flags.append("The answer is clearly the longest choice (a test-wise clue).")
    if item.item_type == "tf" and any(w in stem for w in (" always ", " never ", " all ")):
        flags.append("Absolute word (always, never, all) in a true or false statement.")
    return flags


class ProcessStage(PipelineStage):
    name = "Process"
    description = "Map topics, build typed items, check item-writing quality"

    def run(self, records, ctx):
        topics = ctx.options.get("topic_lookup", {})
        auto_approve = bool(ctx.options.get("auto_approve"))
        processed = []
        for row in records:
            topic_id = topics.get(row["topic"].lower())
            if topic_id is None:
                ctx.reject(self.name, row, f"Unknown topic '{row['topic']}'. Add the topic first.")
                continue
            try:
                item = item_from_dict({
                    "item_type": row["item_type"], "stem": row["stem"], "answer": row["answer"],
                    "choices": row["choices"], "topic_id": topic_id,
                    "difficulty": row["difficulty"], "bloom": row["bloom"],
                    "points": row["points"], "source": row["source"],
                    "author_id": ctx.user.id if ctx.user else None,
                })
                item.validate()
            except InvalidItemError as exc:
                ctx.reject(self.name, row, exc.message)
                continue
            item.status = "approved" if auto_approve else "pending"
            item.extra["flags"] = quality_flags(item)
            item.extra["_row"] = row["_row"]
            processed.append(item)
        return processed
