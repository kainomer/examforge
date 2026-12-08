"""Accounts: registration, login and the chair's user management."""
from models.exceptions import (AuthenticationError, NotFoundError,
                               PermissionDeniedError, ValidationError)
from models.user import ROLE_CLASSES, User, user_from_row


def get_user(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError("User not found.")
    return user_from_row(row)


def find_by_username(conn, username: str):
    row = conn.execute("SELECT * FROM users WHERE username = ?",
                       ((username or "").strip().lower(),)).fetchone()
    return user_from_row(row)


def authenticate(conn, username: str, password: str):
    user = find_by_username(conn, username)
    # Same message for "no such user" and "wrong password" so usernames cannot be guessed.
    if user is None or not user.check_password(password):
        raise AuthenticationError("Incorrect username or password.")
    return user


def create_user(conn, username, full_name, email, password, role="instructor",
                department="", confirm=None):
    errors = User.validate_fields(username, full_name, email, role)
    try:
        User.validate_password(password)
    except ValidationError as exc:
        errors["password"] = exc.message
    if confirm is not None and confirm != password:
        errors["confirm"] = "Passwords do not match."
    username = (username or "").strip().lower()
    email = (email or "").strip().lower()
    if not errors.get("username") and find_by_username(conn, username):
        errors["username"] = "That username is already taken."
    if not errors.get("email") and conn.execute(
            "SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        errors["email"] = "That email is already registered."
    if errors:
        raise ValidationError("Please fix the highlighted fields.", errors)

    user = ROLE_CLASSES[role](None, username, " ".join(full_name.split()), email,
                              (department or "").strip())
    user.set_password(password)
    cur = conn.execute(
        """INSERT INTO users (username, full_name, email, role, department, password_hash)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user.username, user.full_name, user.email, user.role, user.department,
         user.password_hash_for_storage()))
    conn.commit()
    return get_user(conn, cur.lastrowid)


def list_users(conn, role=None) -> list:
    sql = """SELECT u.id, u.username, u.full_name, u.email, u.role, u.department, u.created_at,
                    (SELECT COUNT(*) FROM items i WHERE i.author_id = u.id) AS item_count,
                    (SELECT COUNT(*) FROM tests t WHERE t.created_by = u.id) AS test_count
             FROM users u"""
    params = []
    if role:
        sql += " WHERE u.role = ?"
        params.append(role)
    sql += " ORDER BY u.role, u.full_name"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def delete_user(conn, user_id: int, actor) -> None:
    if not actor.can_manage_users():
        raise PermissionDeniedError("Only the program chair can delete accounts.")
    if user_id == actor.id:
        raise ValidationError("You cannot delete your own account.")
    get_user(conn, user_id)
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()


def role_counts(conn) -> dict:
    return {r["role"]: r["n"] for r in
            conn.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
