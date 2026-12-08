"""Application factory. app.py calls create_app(); the tests call it with TestConfig."""
import logging
import os
from datetime import datetime

from flask import Flask, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

import security
from config import Config
from db import close_db, connect, init_schema
from models.exceptions import ExamForgeError


def create_app(config_class=Config, **overrides) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config.update(overrides)

    # On a real host (Railway or Render) refuse to run with the development secret:
    # anyone who knows it could forge a signed-in session.
    on_host = os.getenv("RAILWAY_ENVIRONMENT_NAME") or os.getenv("RENDER")
    if on_host and not app.config.get("TESTING") and app.config["SECRET_KEY"] == "dev-only-change-me":
        raise RuntimeError("SECRET_KEY is not set. Add a long random SECRET_KEY in the host's variables.")

    for folder in ("DATA_DIR", "PROCESSED_DIR", "CACHE_DIR", "LOG_DIR"):
        app.config[folder].mkdir(parents=True, exist_ok=True)

    # Create tables and, on a fresh free-tier disk, load the sample data automatically.
    conn = connect(app.config["DATABASE_PATH"])
    try:
        init_schema(conn)
        if app.config.get("AUTO_SEED"):
            from scripts.seed import seed_if_empty
            if seed_if_empty(conn):
                app.logger.info("Empty database: sample data loaded.")
    finally:
        conn.close()

    from routes.api import api_bp
    from routes.pages import pages_bp
    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    app.teardown_appcontext(close_db)

    @app.before_request
    def before():
        security.load_current_user()
        security.check_csrf(app)

    @app.after_request
    def headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.context_processor
    def inject():
        from services.item_service import pending_count
        pending = 0
        if g.get("user") is not None and g.user.can_review():
            from db import get_db
            pending = pending_count(get_db())
        return {"current_user": g.get("user"), "csrf_token": security.csrf_token,
                "pending_reviews": pending, "now": datetime.now()}

    @app.template_filter("dt")
    def format_dt(value, fmt="%b %d, %Y"):
        if not value:
            return "Never"
        try:
            return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S").strftime(fmt)
        except ValueError:
            return str(value)

    @app.template_filter("preview")
    def preview(stem, limit=110):
        """One-line preview of a question, including the start of any code sample."""
        text = " ".join(str(stem or "").split())
        return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"

    @app.template_filter("pct")
    def pct(value, total):
        return 0 if not total else round(value * 100 / total)

    # ---- errors: JSON for /api, friendly pages for everything else ----
    @app.errorhandler(ExamForgeError)
    def handle_domain_error(exc):
        if security.wants_json():
            return jsonify(exc.to_dict()), exc.status_code
        flash(exc.message, "error")
        return redirect(request.referrer or url_for("pages.dashboard"))

    @app.errorhandler(HTTPException)
    def handle_http(exc):
        if security.wants_json():
            return jsonify({"error": exc.description or exc.name}), exc.code
        return render_template("error.html", code=exc.code, title=exc.name,
                               message=exc.description), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        app.logger.exception("Unhandled error: %s", exc)
        if security.wants_json():
            return jsonify({"error": "Something went wrong on the server."}), 500
        return render_template("error.html", code=500, title="Server error",
                               message="Something went wrong on our side. Please try again."), 500

    return app

