"""Reading and deleting generated tests."""
import json

from models.exceptions import NotFoundError, PermissionDeniedError
from services.generator import PART_TITLES


_TEST_SORTS = {
    "newest": "t.id DESC",
    "oldest": "t.id ASC",
    "title": "t.title COLLATE NOCASE ASC, t.id DESC",
    "items": "item_count DESC, t.id DESC",
}


def list_tests(conn, user=None, limit=100, q=None, mode=None, tos_id=None, created_by=None,
               date_from=None, date_to=None, sort="newest", offset=0) -> list:
    """Generated tests the user may see, newest first. Optional filters combine (AND)."""
    sql = """SELECT t.*, u.full_name AS created_by_name, tos.title AS tos_title,
                    (SELECT COUNT(*) FROM item_usage iu WHERE iu.test_id = t.id) AS item_count
             FROM tests t LEFT JOIN users u ON u.id = t.created_by
             LEFT JOIN tos ON tos.id = t.tos_id"""
    where, params = _test_filters(user, q, mode, tos_id, created_by, date_from, date_to)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY " + _TEST_SORTS.get(sort, _TEST_SORTS["newest"]) + " LIMIT ? OFFSET ?"
    params += [int(limit), max(0, int(offset))]
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def count_tests(conn, user=None, q=None, mode=None, tos_id=None, created_by=None,
                date_from=None, date_to=None) -> int:
    """How many tests match the same filters as list_tests (for paging)."""
    where, params = _test_filters(user, q, mode, tos_id, created_by, date_from, date_to)
    sql = "SELECT COUNT(*) FROM tests t LEFT JOIN tos ON tos.id = t.tos_id"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return conn.execute(sql, params).fetchone()[0]


def _test_filters(user, q, mode, tos_id, created_by, date_from, date_to):
    where, params = [], []
    if user is not None and not user.can_review():
        where.append("t.created_by = ?")
        params.append(user.id)
    if q:
        where.append("(t.title LIKE ? OR tos.title LIKE ?)")
        params += [f"%{q.strip()}%", f"%{q.strip()}%"]
    if mode in ("shuffle", "unique"):
        where.append("t.mode = ?")
        params.append(mode)
    if tos_id:
        where.append("t.tos_id = ?")
        params.append(int(tos_id))
    if created_by:
        where.append("t.created_by = ?")
        params.append(int(created_by))
    if date_from:
        where.append("date(t.created_at) >= date(?)")
        params.append(date_from)
    if date_to:
        where.append("date(t.created_at) <= date(?)")
        params.append(date_to)
    return where, params


def get_test(conn, test_id: int, user=None, include_key=True) -> dict:
    row = conn.execute(
        """SELECT t.*, u.full_name AS created_by_name, tos.title AS tos_title
           FROM tests t LEFT JOIN users u ON u.id = t.created_by
           LEFT JOIN tos ON tos.id = t.tos_id WHERE t.id = ?""", (test_id,)).fetchone()
    if row is None:
        raise NotFoundError("Test not found.")
    test = dict(row)
    if user is not None and not user.can_review() and test["created_by"] != user.id:
        raise PermissionDeniedError("You can only open tests you generated.")
    sets = []
    for s in conn.execute("SELECT * FROM test_sets WHERE test_id = ? ORDER BY label", (test_id,)):
        entries = json.loads(s["items_json"])
        if not include_key:
            entries = [{k: v for k, v in e.items() if k != "answer"} for e in entries]
        data = {"label": s["label"], "items": entries, "parts": group_parts(entries)}
        if include_key:
            data["answer_key"] = json.loads(s["key_json"])
        sets.append(data)
    test["sets"] = sets
    test["item_count"] = len(sets[0]["items"]) if sets else 0
    return test


def group_parts(entries: list) -> list:
    """[{title, item_type, items}] keeping the print order."""
    parts, current = [], None
    for entry in entries:
        if current is None or current["item_type"] != entry["item_type"]:
            current = {"item_type": entry["item_type"],
                       "title": PART_TITLES.get(entry["item_type"], entry["item_type"]),
                       "items": []}
            parts.append(current)
        current["items"].append(entry)
    roman = ("I", "II", "III", "IV")
    for index, part in enumerate(parts):
        part["roman"] = roman[index] if index < len(roman) else str(index + 1)
    return parts


def get_set(conn, test_id: int, label: str, user=None) -> dict:
    test = get_test(conn, test_id, user)
    for test_set in test["sets"]:
        if test_set["label"] == label.upper():
            return {"test": test, "set": test_set}
    raise NotFoundError(f"Set {label} not found in this test.")


def delete_test(conn, test_id: int, user) -> None:
    test = get_test(conn, test_id, user)
    if not user.can_review() and test["created_by"] != user.id:
        raise PermissionDeniedError("You can only delete tests you generated.")
    conn.execute("DELETE FROM tests WHERE id = ?", (test_id,))
    conn.commit()


def usage_log(conn, limit=200, item_id=None, user_id=None, q=None, topic_id=None,
              difficulty=None, date_from=None, date_to=None, test_state=None) -> list:
    """Usage history, newest first. Every filter is optional and they combine (AND)."""
    sql = """SELECT u.id, u.item_id, u.test_id, u.set_label, u.used_at,
                    i.stem, i.difficulty, tp.name AS topic_name, t.title AS test_title,
                    us.full_name AS used_by_name
             FROM item_usage u JOIN items i ON i.id = u.item_id
             JOIN topics tp ON tp.id = i.topic_id
             LEFT JOIN tests t ON t.id = u.test_id
             LEFT JOIN users us ON us.id = u.used_by"""
    where, params = [], []
    if item_id:
        where.append("u.item_id = ?")
        params.append(int(item_id))
    if user_id:
        where.append("u.used_by = ?")
        params.append(int(user_id))
    if q:
        q = str(q).strip()
        if q.lstrip("#").isdigit():
            where.append("u.item_id = ?")
            params.append(int(q.lstrip("#")))
        else:
            where.append("(i.stem LIKE ? OR t.title LIKE ?)")
            params += [f"%{q}%", f"%{q}%"]
    if topic_id:
        # A unit also matches the lessons under it.
        where.append("(i.topic_id = ? OR tp.parent_id = ?)")
        params += [int(topic_id), int(topic_id)]
    if difficulty:
        where.append("i.difficulty = ?")
        params.append(difficulty)
    if date_from:
        where.append("date(u.used_at) >= date(?)")
        params.append(date_from)
    if date_to:
        where.append("date(u.used_at) <= date(?)")
        params.append(date_to)
    if test_state == "live":
        where.append("t.id IS NOT NULL")
    elif test_state == "deleted":
        where.append("t.id IS NULL")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY u.used_at DESC, u.id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]
