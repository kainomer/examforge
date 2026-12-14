"""Business logic for the item bank: create, read, update, delete, review."""
import json

from models.exceptions import (DuplicateItemError, NotFoundError,
                               PermissionDeniedError, ValidationError)
from models.item import DIFFICULTIES, ITEM_TYPES, STATUSES, item_from_dict
from services import topic_service

ITEM_COLUMNS = """i.id, i.topic_id, i.author_id, i.item_type, i.stem, i.stem_key,
    i.choices_json, i.answer, i.difficulty, i.bloom, i.points, i.status, i.source,
    i.review_note, i.reviewed_by, i.reviewed_at, i.times_used, i.last_used_at, i.created_at,
    i.updated_at, t.name AS topic_name, u.full_name AS author_name"""
ITEM_FROM = """FROM items i JOIN topics t ON t.id = i.topic_id
    LEFT JOIN users u ON u.id = i.author_id"""
SORTS = {"newest": "i.id DESC", "oldest": "i.id ASC", "most_used": "i.times_used DESC, i.id DESC",
         "least_used": "i.times_used ASC, i.id ASC", "topic": "t.name, i.id",
         # Approved most recently first; questions approved when they were added count from then.
         "recently_approved": "COALESCE(i.reviewed_at, i.created_at) DESC, i.id DESC"}


def row_to_dict(row) -> dict:
    data = dict(row)
    data["choices"] = json.loads(data.pop("choices_json") or "[]")
    return data


def row_to_item(row):
    data = row_to_dict(row)
    keep = {k: data[k] for k in ("id", "item_type", "stem", "answer", "topic_id",
                                 "difficulty", "bloom", "points", "choices",
                                 "status", "source", "author_id")}
    return item_from_dict(keep)


def get_item(conn, item_id: int) -> dict:
    row = conn.execute(f"SELECT {ITEM_COLUMNS} {ITEM_FROM} WHERE i.id = ?", (item_id,)).fetchone()
    if row is None:
        raise NotFoundError("Item not found.")
    return row_to_dict(row)


def list_items(conn, topic_id=None, difficulty=None, status=None, item_type=None,
               q=None, author_id=None, sort="newest", page=1, limit=20, subject=None) -> dict:
    where, params = [], []
    if subject:
        where.append("t.subject = ?")
        params.append(subject)
    if topic_id:
        mapping = topic_service.children_map(conn)
        ids = topic_service.collect_topic_ids(int(topic_id), mapping)
        where.append(f"i.topic_id IN ({','.join('?' * len(ids))})")
        params.extend(ids)
    if difficulty:
        if difficulty not in DIFFICULTIES:
            raise ValidationError("Unknown difficulty filter.")
        where.append("i.difficulty = ?")
        params.append(difficulty)
    if status:
        if status not in STATUSES:
            raise ValidationError("Unknown status filter.")
        where.append("i.status = ?")
        params.append(status)
    if item_type:
        if item_type not in ITEM_TYPES:
            raise ValidationError("Unknown item type filter.")
        where.append("i.item_type = ?")
        params.append(item_type)
    if author_id:
        where.append("i.author_id = ?")
        params.append(int(author_id))
    if q:
        where.append("(i.stem LIKE ? OR i.answer LIKE ?)")
        params.extend([f"%{q.strip()}%"] * 2)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    order = SORTS.get(sort, SORTS["newest"])

    try:
        page = max(1, int(page))
        limit = min(100, max(1, int(limit)))
    except (TypeError, ValueError):
        raise ValidationError("page and limit must be whole numbers.") from None
    total = conn.execute(f"SELECT COUNT(*) {ITEM_FROM} {clause}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT {ITEM_COLUMNS} {ITEM_FROM} {clause} ORDER BY {order} LIMIT ? OFFSET ?",
        params + [limit, (page - 1) * limit]).fetchall()
    pages = (total + limit - 1) // limit  # ceiling division
    return {"items": [row_to_dict(r) for r in rows], "total": total, "page": page,
            "pages": max(pages, 1), "limit": limit}


def _parse_payload(payload: dict, author_id=None):
    """Turn a form/API payload into a validated Item object."""
    choices = payload.get("choices") or []
    if isinstance(choices, str):
        choices = [c for c in choices.splitlines() if c.strip()]
    try:
        topic_id = int(payload.get("topic_id"))
    except (TypeError, ValueError):
        raise ValidationError("Choose a topic.") from None
    item = item_from_dict({
        "item_type": payload.get("item_type"),
        "stem": payload.get("stem"),
        "answer": payload.get("answer"),
        "choices": choices,
        "topic_id": topic_id,
        "difficulty": payload.get("difficulty"),
        "bloom": payload.get("bloom") or "remember",
        "points": payload.get("points") or 1,
        "author_id": author_id,
    })
    item.validate()
    return item


def _ensure_unique(conn, stem_key: str, exclude_id=None):
    row = conn.execute("SELECT id FROM items WHERE stem_key = ? AND id IS NOT ?",
                       (stem_key, exclude_id)).fetchone()
    if row:
        raise DuplicateItemError(f"A similar question already exists (item #{row['id']}).",
                                 {"duplicate_of": row["id"]})


def create_item(conn, payload: dict, user, source="manual", status=None) -> int:
    item = _parse_payload(payload, user.id if user else None)
    topic_service.get_topic(conn, item.topic_id)
    _ensure_unique(conn, item.stem_key)
    # Chairs' own items are approved immediately; instructors' items wait for review.
    if status is None:
        status = "approved" if user is not None and user.can_review() else "pending"
    cur = conn.execute(
        """INSERT INTO items (topic_id, author_id, item_type, stem, stem_key, choices_json,
                              answer, difficulty, bloom, points, status, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (item.topic_id, item.author_id, item.item_type, item.stem, item.stem_key,
         json.dumps(item.choices), item.answer, item.difficulty, item.bloom,
         item.points, status, source))
    conn.commit()
    return cur.lastrowid


def _check_owner(existing: dict, user):
    if user.can_review():
        return
    if existing["author_id"] != user.id:
        raise PermissionDeniedError("You can only change items you wrote.")


def update_item(conn, item_id: int, payload: dict, user) -> dict:
    existing = get_item(conn, item_id)
    _check_owner(existing, user)
    merged = {**existing, **{k: v for k, v in payload.items() if v is not None}}
    item = _parse_payload(merged, existing["author_id"])
    topic_service.get_topic(conn, item.topic_id)
    _ensure_unique(conn, item.stem_key, exclude_id=item_id)
    # An instructor's edit sends the item back to review.
    status = existing["status"] if user.can_review() else "pending"
    conn.execute(
        """UPDATE items SET topic_id = ?, item_type = ?, stem = ?, stem_key = ?,
               choices_json = ?, answer = ?, difficulty = ?, bloom = ?, points = ?,
               status = ?, updated_at = datetime('now')
           WHERE id = ?""",
        (item.topic_id, item.item_type, item.stem, item.stem_key, json.dumps(item.choices),
         item.answer, item.difficulty, item.bloom, item.points, status, item_id))
    conn.commit()
    return get_item(conn, item_id)


def delete_item(conn, item_id: int, user) -> None:
    existing = get_item(conn, item_id)
    _check_owner(existing, user)
    if existing["times_used"] > 0 and not user.can_review():
        raise PermissionDeniedError(
            "This item already appears in a generated test. Ask the program chair to retire it.")
    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()


def review_item(conn, item_id: int, status: str, note: str, reviewer) -> dict:
    if not reviewer.can_review():
        raise PermissionDeniedError("Only the program chair can review items.")
    if status not in ("approved", "rejected", "retired", "pending"):
        raise ValidationError("Status must be approved, rejected, retired or pending.")
    note = (note or "").strip()
    if status == "rejected" and len(note) < 5:
        raise ValidationError("Give a reason (at least 5 characters) when rejecting an item.")
    get_item(conn, item_id)
    conn.execute(
        """UPDATE items SET status = ?, review_note = ?, reviewed_by = ?,
               reviewed_at = datetime('now'), updated_at = datetime('now') WHERE id = ?""",
        (status, note, reviewer.id, item_id))
    conn.commit()
    return get_item(conn, item_id)


def approve_many(conn, item_ids, reviewer) -> int:
    """Approve several waiting items at once (the review queue's "Approve selected").
    Only items still waiting for review change; returns how many were approved."""
    if not reviewer.can_review():
        raise PermissionDeniedError("Only the program chair can review items.")
    try:
        ids = sorted({int(i) for i in item_ids or []})
    except (TypeError, ValueError):
        raise ValidationError("Item ids must be numbers.") from None
    if not ids:
        raise ValidationError("Select at least one item to approve.")
    if len(ids) > 200:
        raise ValidationError("Approve at most 200 items at a time.")
    cur = conn.execute(
        f"""UPDATE items SET status = 'approved', review_note = '', reviewed_by = ?,
               reviewed_at = datetime('now'), updated_at = datetime('now')
            WHERE status = 'pending' AND id IN ({','.join('?' * len(ids))})""", (reviewer.id, *ids))
    conn.commit()
    return cur.rowcount


def item_usage(conn, item_id: int) -> list:
    get_item(conn, item_id)
    rows = conn.execute(
        """SELECT u.id, u.test_id, u.set_label, u.used_at, t.title AS test_title,
                  us.full_name AS used_by_name
           FROM item_usage u LEFT JOIN tests t ON t.id = u.test_id
           LEFT JOIN users us ON us.id = u.used_by
           WHERE u.item_id = ? ORDER BY u.used_at DESC, u.id DESC""", (item_id,)).fetchall()
    return [dict(r) for r in rows]


def pending_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM items WHERE status = 'pending'").fetchone()[0]
