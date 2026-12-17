"""Application factory. app.py calls create_app(); the tests call it with TestConfig."""
import logging
import os
from datetime import datetime, timedelta

from flask import Flask, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

import security
from config import Config
from db import close_db, connect, init_schema
from models.exceptions import ExamForgeError


def _add_new_catalog_subjects(app, conn) -> None:
    """After a git pull, put new ready-made subjects (scripts/catalog/*.json) into this
    database too, so nobody has to remember to run `python -m scripts.catalog`.
    It only adds what is missing, and a problem here never stops the app from starting."""
    try:
        from scripts import catalog
        if not catalog.missing_subjects(conn):
            return
        chair = catalog._chair(conn)
        if chair is None:  # no program chair account yet: nobody to own the questions
            return
        added = catalog.load(conn, user=chair)
        blueprints = catalog.make_blueprints(conn, chair)
        app.logger.info("Added %s new subjects with %s ready questions and %s blueprints.",
                        added["subjects"], added["questions"], blueprints)
    except Exception:  # noqa: BLE001 - the app must still start
        app.logger.exception("Could not add the new catalog subjects.")


def create_app(config_class=Config, **overrides) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.config.update(overrides)

    # On a real host (Railway or Render) refuse to run with the development secret:
    # anyone who knows it could forge a signed-in session.
    on_host = os.getenv("RAILWAY_ENVIRONMENT_NAME") or os.getenv("RENDER")
    if on_host and not app.config.get("TESTING") and app.config["SECRET_KEY"] == "dev-only-change-me":
        raise RuntimeError("SECRET_KEY is not set. Add a long random SECRET_KEY in the host's variables.")

    if on_host:
        # The host's proxy talks to the app over plain HTTP. Trust its X-Forwarded headers so
        # links made for students (the exam link, remedial quiz links in emails) start with
        # https:// and the real host name, not http://localhost.
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        app.config["PREFERRED_URL_SCHEME"] = "https"
    app.config["ON_FREE_HOST"] = bool(os.getenv("RENDER"))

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
        if app.config.get("AUTO_CATALOG"):
            _add_new_catalog_subjects(app, conn)
    finally:
        conn.close()

    from services import keep_awake
    keep_awake.start(app)

    from routes.api import api_bp
    from routes.exams import exams_bp
    from routes.pages import pages_bp
    app.register_blueprint(pages_bp)
    app.register_blueprint(exams_bp)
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
        pending = my_pending = 0
        if g.get("user") is not None:
            from db import get_db
            if g.user.can_review():
                pending = pending_count(get_db())
            else:  # the bell shows an instructor's own questions waiting for approval
                my_pending = get_db().execute(
                    "SELECT COUNT(*) FROM items WHERE author_id = ? AND status = 'pending'",
                    (g.user.id,)).fetchone()[0]
        return {"current_user": g.get("user"), "csrf_token": security.csrf_token,
                "pending_reviews": pending, "my_pending": my_pending, "now": datetime.now()}

    @app.template_global("asset")
    def asset(filename):
        """Static file URL with ?v=<last change time>, so browsers fetch new CSS/JS after an edit
        instead of mixing a cached old stylesheet with a new page."""
        import os
        try:
            version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    @app.template_filter("dt")
    def format_dt(value, fmt="%b %d, %Y"):
        """Saved times are UTC; show them in local time (DISPLAY_UTC_OFFSET_HOURS)."""
        if not value:
            return "Never"
        text = str(value)
        try:
            if len(text) >= 19:
                moment = datetime.strptime(text[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
                moment += timedelta(hours=app.config.get("DISPLAY_UTC_OFFSET_HOURS", 0))
            else:  # a date with no time: nothing to convert
                moment = datetime.strptime(text[:10], "%Y-%m-%d")
            return moment.strftime(fmt)
        except ValueError:
            return text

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

