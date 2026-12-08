"""Sign-in, role checks and CSRF protection shared by pages and the API."""
import hmac
import secrets
from functools import wraps

from flask import abort, flash, g, jsonify, make_response, redirect, request, session, url_for

from db import get_db
from services import user_service

CSRF_SESSION_KEY = "_csrf"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_EXEMPT = {"/api/auth/login", "/login", "/register"}


def load_current_user() -> None:
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    try:
        g.user = user_service.get_user(get_db(), user_id)
    except Exception:  # stale session (user deleted): sign out quietly
        session.clear()


def csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def check_csrf(app) -> None:
    if not app.config.get("CSRF_ENABLED", True):
        return
    if request.method not in UNSAFE_METHODS or request.path in CSRF_EXEMPT:
        return
    expected = session.get(CSRF_SESSION_KEY, "")
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(expected, sent):
        if request.path.startswith("/api/"):
            abort(make_response(jsonify({"error": "Missing or invalid CSRF token. Reload the page and try again."}), 403))
        abort(400, description="Your form expired. Reload the page and try again.")


def wants_json() -> bool:
    return request.path.startswith("/api/")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.get("user") is None:
            if wants_json():
                return jsonify({"error": "Sign in first."}), 401
            flash("Please sign in to continue.", "info")
            return redirect(url_for("pages.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper


def chair_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not g.user.can_review():
            if wants_json():
                return jsonify({"error": "Only the program chair can do this."}), 403
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def safe_next(target: str) -> str:
    """Only allow redirects to paths on this site (no open redirects)."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("pages.dashboard")
