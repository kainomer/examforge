"""Numbers for the dashboard, the chair's coverage report and charts."""
from models.item import DIFFICULTIES


def summary(conn, user=None) -> dict:
    one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]  # noqa: E731
    data = {
        "items_total": one("SELECT COUNT(*) FROM items"),
        "items_approved": one("SELECT COUNT(*) FROM items WHERE status = 'approved'"),
        "items_pending": one("SELECT COUNT(*) FROM items WHERE status = 'pending'"),
        "tests_total": one("SELECT COUNT(*) FROM tests"),
        "topics_total": one("SELECT COUNT(*) FROM topics"),
        "tos_total": one("SELECT COUNT(*) FROM tos"),
        "never_used": one("SELECT COUNT(*) FROM items WHERE status = 'approved' AND times_used = 0"),
    }
    approved = data["items_approved"] or 1
    # Percentage of approved items that have appeared in at least one test.
    data["exposure_rate"] = round((approved - data["never_used"]) * 100 / approved, 1)
    if user is not None:
        data["my_items"] = one("SELECT COUNT(*) FROM items WHERE author_id = ?", user.id)
        data["my_tests"] = one("SELECT COUNT(*) FROM tests WHERE created_by = ?", user.id)
        data["my_pending"] = one(
            "SELECT COUNT(*) FROM items WHERE author_id = ? AND status = 'pending'", user.id)
    return data


def by_difficulty(conn) -> dict:
    counts = {level: 0 for level in DIFFICULTIES}
    for row in conn.execute("""SELECT difficulty, COUNT(*) AS n FROM items
                               WHERE status = 'approved' GROUP BY difficulty"""):
        counts[row["difficulty"]] = row["n"]
    return counts


def by_type(conn) -> dict:
    return {r["item_type"]: r["n"] for r in conn.execute(
        "SELECT item_type, COUNT(*) AS n FROM items WHERE status = 'approved' GROUP BY item_type")}


def coverage(conn) -> list:
    """Approved items per leaf topic and difficulty; flags thin cells (< 5 items)."""
    rows = conn.execute(
        """SELECT t.id, t.name, p.name AS unit,
                  SUM(CASE WHEN i.difficulty = 'easy' THEN 1 ELSE 0 END) AS easy,
                  SUM(CASE WHEN i.difficulty = 'average' THEN 1 ELSE 0 END) AS average,
                  SUM(CASE WHEN i.difficulty = 'difficult' THEN 1 ELSE 0 END) AS difficult,
                  COUNT(i.id) AS total
           FROM topics t LEFT JOIN topics p ON p.id = t.parent_id
           LEFT JOIN items i ON i.topic_id = t.id AND i.status = 'approved'
           WHERE t.parent_id IS NOT NULL OR NOT EXISTS
                 (SELECT 1 FROM topics c WHERE c.parent_id = t.id)
           GROUP BY t.id ORDER BY unit, t.name""").fetchall()
    result = []
    for r in rows:
        data = dict(r)
        data["thin"] = [lvl for lvl in DIFFICULTIES if (data[lvl] or 0) < 5]
        result.append(data)
    return result


def most_used(conn, limit=10) -> list:
    return [dict(r) for r in conn.execute(
        """SELECT i.id, i.stem, i.times_used, i.last_used_at, t.name AS topic_name
           FROM items i JOIN topics t ON t.id = i.topic_id
           WHERE i.times_used > 0 ORDER BY i.times_used DESC, i.id LIMIT ?""", (limit,))]


def tests_per_month(conn) -> list:
    return [dict(r) for r in conn.execute(
        """SELECT strftime('%Y-%m', created_at) AS month, COUNT(*) AS n
           FROM tests GROUP BY month ORDER BY month DESC LIMIT 6""")][::-1]
