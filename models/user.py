"""User accounts: a base User class with Instructor and ProgramChair roles.

Shows constructors, instance variables, protected (_email) and private
(__password_hash) attributes, inheritance and polymorphism (each role
overrides can_review(), can_manage_users() and dashboard_title()).
"""
import re

from werkzeug.security import check_password_hash, generate_password_hash

from models.exceptions import ValidationError

ROLES = ("instructor", "chair")
USERNAME_RE = re.compile(r"^[a-z0-9._]{4,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)


class User:
    """Base class for every account in the system."""

    role = "user"
    role_label = "User"

    def __init__(self, user_id, username, full_name, email, department="",
                 password_hash=None, created_at=None):
        self.id = user_id
        self.username = username
        self.full_name = full_name
        self._email = email                    # protected: read through the property
        self.department = department
        self.created_at = created_at
        self.__password_hash = password_hash   # private: name-mangled to _User__password_hash

    # ---- properties -------------------------------------------------
    @property
    def email(self) -> str:
        return self._email

    @email.setter
    def email(self, value: str) -> None:
        value = (value or "").strip().lower()
        if not EMAIL_RE.match(value):
            raise ValidationError("Enter a valid email address.")
        self._email = value

    @property
    def initials(self) -> str:
        parts = [p for p in self.full_name.split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or "?"

    # ---- password handling (private hash never leaves the object) ---
    def set_password(self, raw: str) -> None:
        User.validate_password(raw)
        self.__password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        if not self.__password_hash:
            return False
        return check_password_hash(self.__password_hash, raw or "")

    def password_hash_for_storage(self) -> str:
        return self.__password_hash

    # ---- polymorphic permissions -----------------------------------
    def can_review(self) -> bool:
        return False

    def can_manage_users(self) -> bool:
        return False

    def can_manage_templates(self) -> bool:
        return False

    def dashboard_title(self) -> str:
        return "Dashboard"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "email": self.email,
            "department": self.department,
            "role": self.role,
            "created_at": self.created_at,
        }

    # ---- validation helpers ----------------------------------------
    @staticmethod
    def validate_password(raw: str) -> None:
        raw = raw or ""
        if len(raw) < 8:
            raise ValidationError("Password must be at least 8 characters.")
        has_letter = any(ch.isalpha() for ch in raw)
        has_digit = any(ch.isdigit() for ch in raw)
        if not (has_letter and has_digit):
            raise ValidationError("Password must contain letters and numbers.")

    @staticmethod
    def validate_fields(username: str, full_name: str, email: str, role: str) -> dict:
        """Clean and check registration fields; returns a dict of errors."""
        errors = {}
        username = (username or "").strip().lower()
        full_name = " ".join((full_name or "").split())
        if not USERNAME_RE.match(username):
            errors["username"] = "Username must be 4 to 30 characters: letters, numbers, dot or underscore."
        if len(full_name) < 3:
            errors["full_name"] = "Full name must be at least 3 characters."
        if not EMAIL_RE.match((email or "").strip()):
            errors["email"] = "Enter a valid email address."
        if role not in ROLES:
            errors["role"] = "Role must be instructor or chair."
        return errors

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} {self.username}>"


class Instructor(User):
    """Writes items, builds tables of specifications and generates tests."""

    role = "instructor"
    role_label = "Instructor"

    def dashboard_title(self) -> str:
        return "Instructor dashboard"


class ProgramChair(User):
    """Reviews items, manages TOS templates and user accounts."""

    role = "chair"
    role_label = "Program Chair"

    def can_review(self) -> bool:
        return True

    def can_manage_users(self) -> bool:
        return True

    def can_manage_templates(self) -> bool:
        return True

    def dashboard_title(self) -> str:
        return "Program chair dashboard"


ROLE_CLASSES = {"instructor": Instructor, "chair": ProgramChair}


def user_from_row(row) -> User:
    """Build the right subclass from a database row (polymorphic factory)."""
    if row is None:
        return None
    cls = ROLE_CLASSES.get(row["role"], User)
    return cls(row["id"], row["username"], row["full_name"], row["email"],
               row["department"], row["password_hash"], row["created_at"])
