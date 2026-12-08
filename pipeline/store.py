"""Stage 5: Store. Insert processed items into SQLite inside one transaction
using ? placeholders. A unique-key clash is logged as a rejected row."""
import json
import sqlite3

from models.exceptions import PipelineError
from pipeline.base import PipelineStage


class StoreStage(PipelineStage):
    name = "Store"
    description = "Insert items into the SQLite database"

    def run(self, records, ctx):
        if ctx.conn is None:
            raise PipelineError("No database connection.")
        stored = []
        for item in records:
            note = " ".join(item.extra.get("flags", []))
            try:
                cur = ctx.conn.execute(
                    """INSERT INTO items (topic_id, author_id, item_type, stem, stem_key,
                           choices_json, answer, difficulty, bloom, points, status, source,
                           review_note)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (item.topic_id, item.author_id, item.item_type, item.stem, item.stem_key,
                     json.dumps(item.choices), item.answer, item.difficulty, item.bloom,
                     item.points, item.status, item.source, note))
            except sqlite3.IntegrityError:
                ctx.reject(self.name, {"_row": item.extra.get("_row", 0), "stem": item.stem},
                           "Duplicate: this question is already in the bank.")
                continue
            item.id = cur.lastrowid
            ctx.inserted_ids.append(item.id)
            stored.append(item)
        ctx.conn.commit()
        return stored
