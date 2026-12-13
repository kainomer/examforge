"""Numbers for the dashboard, the chair's coverage report and charts."""
from models.item import DIFFICULTIES


def _local_month(column="created_at") -> str:
    """SQL for the month of a UTC time as seen in the school's time zone (UTC+8 by default),
    so a question added at 7 AM on the 1st counts in the new month, not the old one."""
    try:
        from flask import current_app
        hours = float(current_app.config.get("DISPLAY_UTC_OFFSET_HOURS", 8))
    except RuntimeError:  # outside a request (scripts)
        hours = 8.0
    return f"strftime('%Y-%m', datetime({column}, '{hours:+g} hours'))"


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
        f"""SELECT {_local_month()} AS month, COUNT(*) AS n
           FROM tests GROUP BY month ORDER BY month DESC LIMIT 6""")][::-1]


def _month_keys(months: int, today=None) -> list:
    """The last `months` months as 'YYYY-MM', oldest first."""
    from datetime import date
    today = today or date.today()
    y, m = today.year, today.month
    keys = []
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return keys[::-1]


def monthly_activity(conn, months=6, today=None) -> dict:
    """Questions added and tests created per month for the dashboard chart.
    Months with no activity are filled with zero so the chart has no gaps."""
    keys = _month_keys(months, today)

    def counts(table):
        month = _local_month()
        rows = conn.execute(f"SELECT {month} AS m, COUNT(*) FROM {table} "
                            f"WHERE {month} >= ? GROUP BY m", (keys[0],))
        found = dict(rows.fetchall())
        return [found.get(k, 0) for k in keys]

    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return {"labels": [names[int(k[5:]) - 1] for k in keys], "questions": counts("items"),
            "tests": counts("tests")}


def recent_activity(conn, limit=6) -> list:
    """Latest events across the system: tests generated, imports and questions written."""
    rows = conn.execute(
        """SELECT * FROM (
             SELECT 'test' AS kind, t.title AS title, t.created_at AS at, u.full_name AS who, t.id AS ref
               FROM tests t LEFT JOIN users u ON u.id = t.created_by
             UNION ALL
             SELECT 'import', r.source, r.started_at, u.full_name, r.records_out
               FROM pipeline_runs r LEFT JOIN users u ON u.id = r.triggered_by
             UNION ALL
             SELECT 'item', i.stem, i.created_at, u.full_name, i.id
               FROM items i LEFT JOIN users u ON u.id = i.author_id WHERE i.source = 'manual'
           ) ORDER BY at DESC LIMIT ?""", (limit,))
    return [dict(r) for r in rows]


def activity_ranges(conn, today=None) -> dict:
    """Chart data for the dashboard's Last 6 months / Last year / All time tabs.

    All time starts at the month of the oldest question or test (at least 6
    and at most 36 months, so the chart stays readable)."""
    from datetime import date
    today = today or date.today()
    oldest = conn.execute(
        f"SELECT MIN(m) FROM (SELECT MIN({_local_month()}) AS m FROM items "
        f"UNION ALL SELECT MIN({_local_month()}) FROM tests)").fetchone()[0]
    span = 6
    if oldest:
        span = (today.year - int(oldest[:4])) * 12 + today.month - int(oldest[5:7]) + 1
    span = max(6, min(36, span))
    ranges = {"6m": monthly_activity(conn, 6, today), "1y": monthly_activity(conn, 12, today),
              "all": monthly_activity(conn, span, today)}
    keys = _month_keys(span, today)
    if span > 12:  # add the year so "Jan" from two different years can be told apart
        ranges["all"]["labels"] = [f"{label} '{k[2:4]}" for label, k in zip(ranges["all"]["labels"], keys)]
    return ranges


def questions_by_subject(conn, top=3) -> dict:
    """Question count per subject for the dashboard donut: the biggest `top`
    subjects, then everything else as Others. Percentages add up to 100."""
    rows = conn.execute(
        """SELECT COALESCE(NULLIF(t.subject, ''), 'No subject') AS subject, COUNT(*) AS n
           FROM items i JOIN topics t ON t.id = i.topic_id
           GROUP BY subject ORDER BY n DESC, subject""").fetchall()
    total = sum(r["n"] for r in rows)
    parts = [{"name": r["subject"], "n": r["n"]} for r in rows[:top]]
    rest = sum(r["n"] for r in rows[top:])
    if rest:
        parts.append({"name": "Others", "n": rest})
    if total:
        raw = [p["n"] * 100 / total for p in parts]
        floors = [int(x) for x in raw]
        for i in sorted(range(len(raw)), key=lambda i: raw[i] - floors[i], reverse=True)[:100 - sum(floors)]:
            floors[i] += 1
        for p, pct in zip(parts, floors):
            p["pct"] = pct
    return {"total": total, "parts": parts}


def next_steps(conn, user) -> list:
    """What this user should do next, most useful first (at most three), for the dashboard card.

    Each step: {"tone": "warn" | "ok" | "info", "text": ..., "href": endpoint name, "args": {...}, "cta": ...}."""
    steps = []
    old = "datetime('now', '-14 days')"
    if user.can_review():
        waiting = conn.execute("SELECT COUNT(*) FROM items WHERE status = 'pending'").fetchone()[0]
        stale = conn.execute(f"SELECT COUNT(*) FROM items WHERE status = 'pending' AND created_at < {old}").fetchone()[0]
        if waiting:
            text = f"{waiting} question{'s' if waiting != 1 else ''} waiting for your approval"
            if stale:
                text += f", {stale} of them for more than 2 weeks"
            steps.append({"tone": "warn" if stale else "info", "text": text + ". Teachers cannot use them until you approve them.",
                          "href": "pages.review", "args": {}, "cta": "Review now"})
    else:
        mine = conn.execute("SELECT COUNT(*) FROM items WHERE status = 'pending' AND author_id = ?",
                            (user.id,)).fetchone()[0]
        if mine:
            steps.append({"tone": "info", "text": f"{mine} of your question{'s are' if mine != 1 else ' is'} waiting for "
                          "the program chair. You can make tests from approved questions meanwhile.",
                          "href": "pages.items", "args": {"status": "pending", "mine": "1"}, "cta": "See them"})
    empty = conn.execute(
        """SELECT COUNT(*) FROM topics t WHERE t.parent_id IS NOT NULL AND NOT EXISTS
           (SELECT 1 FROM items i WHERE i.topic_id = t.id AND i.status = 'approved')""").fetchone()[0]
    ready = conn.execute(
        """SELECT COUNT(DISTINCT topic_id) FROM items WHERE status = 'approved'""").fetchone()[0]
    if ready:
        steps.append({"tone": "ok", "text": f"Ready: you can make a Quick test from {ready} lesson{'s' if ready != 1 else ''} "
                      "with approved questions.", "href": "pages.generate", "args": {}, "cta": "Make a test"})
    if empty:
        steps.append({"tone": "info", "text": f"{empty} lesson{'s have' if empty != 1 else ' has'} no approved questions yet.",
                      "href": "pages.import_items", "args": {}, "cta": "Add questions"})
    if not steps:
        steps.append({"tone": "info", "text": "Start by adding questions to the bank.", "href": "pages.import_items",
                      "args": {}, "cta": "Add questions"})
    return steps[:3]
