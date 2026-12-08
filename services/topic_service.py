"""Topics are organised as a tree: units (parents) and their lessons (children).

collect_topic_ids() is the system's justified use of recursion: a TOS row can
point at a whole unit, and the generator needs every lesson under it, at any
depth. Base case: a topic with no children returns only itself.
"""
from models.exceptions import NotFoundError, ValidationError


def list_topics(conn) -> list:
    rows = conn.execute(
        """SELECT t.id, t.name, t.subject, t.description, t.parent_id,
                  p.name AS parent_name,
                  (SELECT COUNT(*) FROM items i WHERE i.topic_id = t.id) AS item_count,
                  (SELECT COUNT(*) FROM items i WHERE i.topic_id = t.id
                                                 AND i.status = 'approved') AS approved_count
           FROM topics t LEFT JOIN topics p ON p.id = t.parent_id
           ORDER BY COALESCE(t.parent_id, t.id), t.parent_id IS NOT NULL, t.name"""
    ).fetchall()
    return [dict(r) for r in rows]


def get_topic(conn, topic_id: int) -> dict:
    row = conn.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone()
    if row is None:
        raise NotFoundError("Topic not found.")
    return dict(row)


def children_map(conn) -> dict:
    """{parent_id: [child_id, ...]} built in one query."""
    mapping = {}
    for row in conn.execute("SELECT id, parent_id FROM topics"):
        mapping.setdefault(row["parent_id"], []).append(row["id"])
    return mapping


def collect_topic_ids(topic_id: int, mapping: dict, _seen=None) -> list:
    """Return topic_id plus all of its descendants (recursive, depth-first).

    _seen guards against a cycle in bad data so recursion always ends.
    """
    seen = _seen if _seen is not None else set()
    if topic_id in seen:          # cycle guard
        return []
    seen.add(topic_id)
    result = [topic_id]
    children = mapping.get(topic_id, [])
    if not children:              # base case: a leaf topic
        return result
    for child in children:        # recursive case
        result.extend(collect_topic_ids(child, mapping, seen))
    return result


def topic_depth(topic_id: int, parents: dict) -> int:
    """Depth of a topic in the tree (0 for a unit). Also recursive."""
    parent = parents.get(topic_id)
    if parent is None:
        return 0
    return 1 + topic_depth(parent, parents)


def build_tree(topics: list) -> list:
    """Nest topics as [{..., 'children': [...]}] for the UI."""
    by_id = {t["id"]: {**t, "children": []} for t in topics}
    roots = []
    for topic in by_id.values():
        parent = by_id.get(topic["parent_id"])
        (parent["children"] if parent else roots).append(topic)
    return roots


def create_topic(conn, name: str, subject: str = "", description: str = "",
                 parent_id=None) -> int:
    name = " ".join((name or "").split())
    if len(name) < 3:
        raise ValidationError("Topic name must be at least 3 characters.")
    if parent_id:
        get_topic(conn, int(parent_id))
    exists = conn.execute("SELECT 1 FROM topics WHERE lower(name) = lower(?)", (name,)).fetchone()
    if exists:
        raise ValidationError("A topic with that name already exists.")
    cur = conn.execute(
        "INSERT INTO topics (name, subject, description, parent_id) VALUES (?, ?, ?, ?)",
        (name, subject.strip(), description.strip(), parent_id or None))
    conn.commit()
    return cur.lastrowid


def topic_groups(conn) -> list:
    """Topics a new item can be filed under, grouped by unit for a <select> with <optgroup>s.

    Returns [{"unit": unit_row, "topics": [lesson rows]}]. A unit with no lessons
    (for example "Computer Science Trivia") is offered as its own single choice."""
    all_topics = list_topics(conn)
    groups = []
    for unit in (t for t in all_topics if t["parent_id"] is None):
        lessons = [t for t in all_topics if t["parent_id"] == unit["id"]]
        groups.append({"unit": unit, "topics": lessons or [unit]})
    return groups


def subjects(conn) -> list:
    """Distinct subject names already in use, for suggestions."""
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT subject FROM topics WHERE subject <> '' ORDER BY subject")]


def subject_counts(conn) -> dict:
    """Approved and pending question counts for each subject, for the Generate test page."""
    counts = {}
    for subject, status, n in conn.execute(
            "SELECT t.subject, i.status, COUNT(*) FROM items i JOIN topics t ON t.id = i.topic_id "
            "WHERE t.subject <> '' AND i.status IN ('approved', 'pending') GROUP BY t.subject, i.status"):
        counts.setdefault(subject, {"approved": 0, "pending": 0})[status] = n
    return counts


def check_new_topic(subject: str, lesson_name: str, unit_name: str = "") -> dict:
    """Validate a new subject / lesson typed on the Add questions form, without saving.
    The unit is optional; when blank the lesson is filed under a unit named after the subject."""
    subject = " ".join((subject or "").split())
    lesson_name = " ".join((lesson_name or "").split())
    unit_name = " ".join((unit_name or "").split()) or subject
    if len(subject) < 2:
        raise ValidationError("Type the subject (for example General Biology).")
    if len(lesson_name) < 3:
        raise ValidationError("Type the lesson name (at least 3 characters).")
    if len(unit_name) < 2:
        raise ValidationError("Unit name must be at least 2 characters.")
    if lesson_name.lower() == unit_name.lower():
        raise ValidationError("Give the lesson a different name from its unit or subject.")
    return {"subject": subject, "unit_name": unit_name, "lesson_name": lesson_name}


def save_new_topic(conn, plan: dict) -> int:
    """Create the unit (if new) and the lesson from check_new_topic(). Reuses topics
    that already exist with the same name. Returns the lesson's id."""
    unit_id = get_or_create_topic(conn, plan["unit_name"], plan["subject"])
    return get_or_create_topic(conn, plan["lesson_name"], plan["subject"], unit_id)


def subject_groups(conn) -> list:
    """Units and lessons grouped by subject: [{"subject", "units": [{"unit", "lessons"}]}]."""
    all_topics = list_topics(conn)
    by_subject = {}
    for unit in (t for t in all_topics if t["parent_id"] is None):
        lessons = [t for t in all_topics if t["parent_id"] == unit["id"]]
        by_subject.setdefault(unit["subject"] or "Other", []).append({"unit": unit, "lessons": lessons})
    return [{"subject": name, "units": units} for name, units in sorted(by_subject.items())]


def get_or_create_topic(conn, name: str, subject: str = "", parent_id=None) -> int:
    row = conn.execute("SELECT id FROM topics WHERE lower(name) = lower(?)", (name.strip(),)).fetchone()
    if row:
        return row["id"]
    return create_topic(conn, name, subject, "", parent_id)


def topic_lookup(conn) -> dict:
    """{lowercase name: id} used by the CSV pipeline to resolve topic names."""
    return {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM topics")}
