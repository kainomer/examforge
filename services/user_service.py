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


# ---- what is printed on test papers and answer sheets ------------------------------
PRINT_FIELDS = {"full_name": 120, "position": 80, "department": 120, "college": 120, "school": 120}


def print_info(conn, user_id) -> dict:
    """Name, position, department, college and school of the person who prepared a paper."""
    row = conn.execute("SELECT full_name, position, department, college, school, signature FROM users WHERE id = ?",
                       (user_id,)).fetchone() if user_id else None
    return dict(row) if row else dict({k: "" for k in PRINT_FIELDS}, signature=None)


def update_print_info(conn, user, form) -> None:
    values = {k: (form.get(k) or "").strip()[:n] for k, n in PRINT_FIELDS.items()}
    if not values["full_name"]:
        raise ValidationError("Your name is printed on the papers, so it cannot be empty.")
    conn.execute("UPDATE users SET full_name = ?, position = ?, department = ?, college = ?, school = ? WHERE id = ?",
                 (*values.values(), user.id))
    conn.commit()


SIGNATURE_MAX_BYTES = 2 * 1024 * 1024


def clean_signature(data: bytes) -> bytes:
    """Turn an uploaded photo or scan of a signature into a small PNG: the paper becomes
    transparent, the ink stays dark, and empty space around it is cut off."""
    import io
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not data:
        raise ValidationError("Choose a picture of your signature.")
    if len(data) > SIGNATURE_MAX_BYTES:
        raise ValidationError("The picture is too big. Use one under 2 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise ValidationError("That file is not a picture. Use a PNG or JPG of your signature.")
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        white = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, img)
    gray = ImageOps.autocontrast(img.convert("L"))
    ink = gray.point(lambda v: 255 if v < 150 else 0)             # where the pen is
    box = ink.getbbox()
    if not box:
        raise ValidationError("No signature was found in the picture. Sign with a dark pen on white paper.")
    pad = 8
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(gray.width, box[2] + pad), min(gray.height, box[3] + pad))
    gray, ink = gray.crop(box), ink.crop(box)
    gray.thumbnail((900, 300), Image.LANCZOS)
    # soft edges: the darker the pixel, the more ink shows, so lines stay smooth when printed
    alpha = gray.point(lambda v: 255 if v < 90 else 0 if v > 190 else int((190 - v) * 255 / 100))
    out = Image.new("RGBA", gray.size, (18, 32, 92, 0))            # dark blue ink
    out.putalpha(alpha)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def save_signature(conn, user, data) -> None:
    png = clean_signature(data) if data is not None else None
    conn.execute("UPDATE users SET signature = ? WHERE id = ?", (png, user.id))
    conn.commit()
