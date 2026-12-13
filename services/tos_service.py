"""Tables of specifications: storage and availability checks."""
import json

from models.exceptions import NotFoundError, PermissionDeniedError, TOSConstraintError, ValidationError
from models.item import DIFFICULTIES
from models.tos import TableOfSpecifications
from services import topic_service


def row_to_tos(row) -> TableOfSpecifications:
    return TableOfSpecifications(
        row["title"], row["total_items"], json.loads(row["topic_weights_json"]),
        json.loads(row["difficulty_json"]), tos_id=row["id"], owner_id=row["owner_id"],
        subject=row["subject"], is_template=bool(row["is_template"]),
        created_at=row["created_at"])


def get_tos(conn, tos_id: int) -> TableOfSpecifications:
    row = conn.execute("SELECT * FROM tos WHERE id = ?", (tos_id,)).fetchone()
    if row is None:
        raise NotFoundError("Table of specifications not found.")
    return row_to_tos(row)


def list_tos(conn, user=None) -> list:
    """Templates are visible to everyone; instructors also see their own."""
    if user is None or user.can_manage_templates():
        rows = conn.execute(
            """SELECT tos.*, u.full_name AS owner_name FROM tos
               LEFT JOIN users u ON u.id = tos.owner_id ORDER BY is_template DESC, tos.id DESC""")
    else:
        rows = conn.execute(
            """SELECT tos.*, u.full_name AS owner_name FROM tos
               LEFT JOIN users u ON u.id = tos.owner_id
               WHERE is_template = 1 OR owner_id = ? ORDER BY is_template DESC, tos.id DESC""",
            (user.id,))
    result = []
    for row in rows.fetchall():
        data = row_to_tos(row).to_dict()
        data["owner_name"] = row["owner_name"]
        result.append(data)
    return result


def parse_payload(payload: dict) -> TableOfSpecifications:
    weights = payload.get("topic_weights")
    if isinstance(weights, str):
        try:
            weights = json.loads(weights)
        except json.JSONDecodeError:
            raise ValidationError("Topic weights are not valid JSON.") from None
    split = payload.get("difficulty_split") or {
        level: payload.get(f"split_{level}", 0) for level in DIFFICULTIES}
    tos = TableOfSpecifications(payload.get("title"), payload.get("total_items"),
                                weights or [], split, subject=payload.get("subject", ""),
                                is_template=str(payload.get("is_template", "")).lower()
                                in ("1", "true", "on", "yes"))
    tos.validate()
    return tos


def _check_topics_exist(conn, tos):
    for row in tos.topic_weights:
        topic_service.get_topic(conn, row["topic_id"])
    check_no_overlap(conn, tos)


def check_no_overlap(conn, tos) -> None:
    """Refuse a TOS that lists a unit and one of its own lessons.

    A unit draws items from all its lessons, so listing a lesson as well
    would make both rows compete for the same items and cause shortages.
    """
    mapping = topic_service.children_map(conn)
    chosen = [row["topic_id"] for row in tos.topic_weights]
    names = {}
    for topic_id in chosen:
        inside = set(topic_service.collect_topic_ids(topic_id, mapping)) - {topic_id}
        for other in chosen:
            if other in inside:
                for tid in (topic_id, other):
                    if tid not in names:
                        names[tid] = topic_service.get_topic(conn, tid)["name"]
                raise TOSConstraintError(
                    f'"{names[other]}" is already part of "{names[topic_id]}". '
                    "Keep the unit or the lesson, not both.")


def create_tos(conn, payload: dict, user) -> int:
    tos = parse_payload(payload)
    if tos.is_template and not user.can_manage_templates():
        tos.is_template = False  # only the chair publishes templates
    _check_topics_exist(conn, tos)
    cur = conn.execute(
        """INSERT INTO tos (title, subject, owner_id, total_items, topic_weights_json,
                            difficulty_json, is_template) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (tos.title, tos.subject, user.id, tos.total_items, json.dumps(tos.topic_weights),
         json.dumps(tos.difficulty_split), int(tos.is_template)))
    conn.commit()
    return cur.lastrowid


def _check_owner(existing, user):
    if user.can_manage_templates():
        return
    if existing.owner_id != user.id:
        raise PermissionDeniedError("You can only change your own tables of specifications.")


def update_tos(conn, tos_id: int, payload: dict, user) -> TableOfSpecifications:
    existing = get_tos(conn, tos_id)
    _check_owner(existing, user)
    merged = {**existing.to_dict(), **{k: v for k, v in payload.items() if v is not None}}
    tos = parse_payload(merged)
    if tos.is_template and not user.can_manage_templates():
        tos.is_template = False
    _check_topics_exist(conn, tos)
    conn.execute(
        """UPDATE tos SET title = ?, subject = ?, total_items = ?, topic_weights_json = ?,
               difficulty_json = ?, is_template = ? WHERE id = ?""",
        (tos.title, tos.subject, tos.total_items, json.dumps(tos.topic_weights),
         json.dumps(tos.difficulty_split), int(tos.is_template), tos_id))
    conn.commit()
    return get_tos(conn, tos_id)


def delete_tos(conn, tos_id: int, user) -> None:
    existing = get_tos(conn, tos_id)
    _check_owner(existing, user)
    conn.execute("DELETE FROM tos WHERE id = ?", (tos_id,))
    conn.commit()


def availability(conn, tos: TableOfSpecifications, exclude_days: int = 0) -> list:
    """For each TOS cell: how many approved items exist and how many are fresh."""
    mapping = topic_service.children_map(conn)
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM topics")}
    report = []
    for cell in tos.compute_cells():
        ids = topic_service.collect_topic_ids(cell["topic_id"], mapping)
        marks = ",".join("?" * len(ids))
        approved = conn.execute(
            f"""SELECT COUNT(*) FROM items WHERE status = 'approved'
                AND difficulty = ? AND topic_id IN ({marks})""",
            [cell["difficulty"], *ids]).fetchone()[0]
        fresh = conn.execute(
            f"""SELECT COUNT(*) FROM items WHERE status = 'approved'
                AND difficulty = ? AND topic_id IN ({marks})
                AND (last_used_at IS NULL OR last_used_at < datetime('now', ?))""",
            [cell["difficulty"], *ids, f"-{int(exclude_days)} days"]).fetchone()[0]
        report.append({**cell, "topic_name": names.get(cell["topic_id"], "?"),
                       "approved": approved, "fresh": fresh,
                       "ok": fresh >= cell["count"], "ok_with_reuse": approved >= cell["count"]})
    return report
