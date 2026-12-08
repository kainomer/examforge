"""Reading and deleting generated tests."""
import json

from models.exceptions import NotFoundError, PermissionDeniedError
from services.generator import PART_TITLES


def list_tests(conn, user=None, limit=100) -> list:
    sql = """SELECT t.*, u.full_name AS created_by_name, tos.title AS tos_title,
                    (SELECT COUNT(*) FROM item_usage iu WHERE iu.test_id = t.id) AS item_count
             FROM tests t LEFT JOIN users u ON u.id = t.created_by
             LEFT JOIN tos ON tos.id = t.tos_id"""
    params = []
    if user is not None and not user.can_review():
        sql += " WHERE t.created_by = ?"
        params.append(user.id)
    sql += " ORDER BY t.id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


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


def usage_log(conn, limit=200, item_id=None, user_id=None) -> list:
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
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY u.used_at DESC, u.id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]
