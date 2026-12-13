"""Quick test: make a test straight from chosen lessons, without opening the blueprint page.

The user picks lessons, how many questions and a difficulty mix. NexTest builds the
blueprint (TOS) for them behind the scenes, then generates the test with the normal
generator, so every rule still applies: approved questions only, the TOS limits,
recently used questions held back, and Sets A, B, C with answer keys.

The blueprint is saved as the user's own (never a template) so the test keeps a link
to it. If the user makes the same quick test again, the saved blueprint is reused
instead of piling up copies. If generating fails (for example not enough questions),
a blueprint made just now is removed again.
"""
import json

from models.exceptions import ValidationError
from models.item import DIFFICULTIES
from services import generator, topic_service, tos_service

QUICK_PREFIX = "Quick test"

# Difficulty mixes offered on the page (easy / average / difficult, in percent).
MIXES = {
    "balanced": {"easy": 30, "average": 50, "difficult": 20},
    "easier": {"easy": 50, "average": 30, "difficult": 20},
    "harder": {"easy": 20, "average": 40, "difficult": 40},
    "easy": {"easy": 100, "average": 0, "difficult": 0},
    "average": {"easy": 0, "average": 100, "difficult": 0},
    "difficult": {"easy": 0, "average": 0, "difficult": 100},
}


def is_quick(tos: dict) -> bool:
    """A blueprint made behind the scenes by Quick test (kept out of the main lists)."""
    return not tos.get("is_template") and str(tos.get("title", "")).startswith(QUICK_PREFIX + ":")


def lesson_counts(conn) -> dict:
    """Approved questions per topic and difficulty: {topic_id: {"easy": n, ..., "total": n}}."""
    counts = {}
    for topic_id, difficulty, n in conn.execute(
            "SELECT topic_id, difficulty, COUNT(*) FROM items WHERE status = 'approved' "
            "GROUP BY topic_id, difficulty"):
        row = counts.setdefault(topic_id, {level: 0 for level in DIFFICULTIES} | {"total": 0})
        row[difficulty] = n
        row["total"] += n
    return counts


def _even_weights(topic_ids: list) -> list:
    """Split 100% as evenly as possible; the first lessons get the leftover points."""
    base, extra = divmod(100, len(topic_ids))
    return [{"topic_id": tid, "weight": base + (1 if i < extra else 0)} for i, tid in enumerate(topic_ids)]


def build_payload(conn, data: dict) -> dict:
    """Turn the quick-test choices into a normal blueprint payload (not saved)."""
    raw = data.get("topic_ids") or []
    if isinstance(raw, (str, int)):
        raw = [raw]
    try:
        topic_ids = list(dict.fromkeys(int(t) for t in raw))  # keep order, drop repeats
    except (TypeError, ValueError):
        raise ValidationError("Choose the lessons again.") from None
    if not topic_ids:
        raise ValidationError("Choose at least one lesson.")
    if len(topic_ids) > 100:
        raise ValidationError("Choose at most 100 lessons.")
    mix = data.get("mix") or "balanced"
    if mix not in MIXES:
        raise ValidationError("Choose a difficulty mix.")
    lessons = [topic_service.get_topic(conn, tid) for tid in topic_ids]
    names = ", ".join(t["name"] for t in lessons)
    if len(names) > 80:
        names = names[:77].rstrip(", ") + "..."
    subjects = {t["subject"] for t in lessons if t["subject"]}
    return {
        "title": f"{QUICK_PREFIX}: {names}",
        "subject": subjects.pop() if len(subjects) == 1 else "",
        "total_items": data.get("total_items"),
        "topic_weights": _even_weights(topic_ids),
        "difficulty_split": dict(MIXES[mix]),
    }


def check(conn, data: dict, exclude_days: int = 0) -> dict:
    """What the quick test would need, cell by cell, without saving anything."""
    tos = tos_service.parse_payload(build_payload(conn, data))
    tos_service.check_no_overlap(conn, tos)
    return {"tos": tos.to_dict(), "cells": tos_service.availability(conn, tos, exclude_days)}


def _find_same(conn, user, payload) -> int | None:
    """An earlier quick-test blueprint of this user with exactly the same settings."""
    row = conn.execute(
        """SELECT id FROM tos WHERE owner_id = ? AND is_template = 0 AND title = ?
           AND total_items = ? AND topic_weights_json = ? AND difficulty_json = ?
           ORDER BY id DESC LIMIT 1""",
        (user.id, payload["title"], int(payload["total_items"]),
         json.dumps(payload["topic_weights"]), json.dumps(payload["difficulty_split"]))).fetchone()
    return row["id"] if row else None


def generate(conn, data: dict, user, **options):
    """Build (or reuse) the blueprint, then generate the test. Returns the GeneratedTest."""
    payload = build_payload(conn, data)
    tos_service.parse_payload(dict(payload))          # validate before touching the database
    payload["total_items"] = int(payload["total_items"])
    tos_id = _find_same(conn, user, payload)
    made_now = tos_id is None
    if made_now:
        tos_id = tos_service.create_tos(conn, payload, user)
    try:
        title = (options.pop("title", "") or "").strip() or payload["title"]
        return generator.generate(conn, tos_id, user, title=title, **options)
    except Exception:
        if made_now:  # do not leave an unused blueprint behind
            conn.execute("DELETE FROM tos WHERE id = ?", (tos_id,))
            conn.commit()
        raise
