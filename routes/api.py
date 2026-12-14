"""RESTful API under /api. JSON in, JSON out, one error format: {"error": "..."}.

The site's own pages call these endpoints with fetch() (item bank, review queue,
test generation, deletes). Mutating requests need the X-CSRF-Token header;
POST /api/auth/login returns the token for API clients such as Postman.
"""
from flask import Blueprint, current_app, g, jsonify, request, session

import security
from db import get_db, table_counts
from models.exceptions import ValidationError
from pipeline.acquire import CsvAcquire, TriviaAcquire
from pipeline.run import latest_run, list_runs, run_detail, run_pipeline
from security import chair_required, login_required
from services import (generator, item_service, stats_service, test_service,
                      topic_service, tos_service, user_service)
from services import quick_test
from services.trivia import client_from_config

api_bp = Blueprint("api", __name__)


def body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        if request.form:
            return request.form.to_dict()
        raise ValidationError("Send a JSON body with Content-Type: application/json.")
    if not isinstance(data, dict):
        raise ValidationError("The JSON body must be an object.")
    return data


# ---- health and auth --------------------------------------------------
@api_bp.get("/health")
def health():
    return jsonify({"status": "ok", "service": "examforge"})


@api_bp.post("/auth/login")
def api_login():
    data = body()
    user = user_service.authenticate(get_db(), data.get("username"), data.get("password"))
    session.clear()
    session["user_id"] = user.id
    return jsonify({"user": user.to_dict(), "csrf_token": security.csrf_token()})


@api_bp.post("/auth/logout")
@login_required
def api_logout():
    session.clear()
    return "", 204


@api_bp.get("/auth/me")
@login_required
def me():
    return jsonify({"user": g.user.to_dict(), "csrf_token": security.csrf_token()})


# ---- users (program chair) --------------------------------------------
@api_bp.get("/users")
@chair_required
def users_index():
    role = request.args.get("role")
    return jsonify({"users": user_service.list_users(get_db(), role or None)})


@api_bp.post("/users")
@chair_required
def users_create():
    data = body()
    user = user_service.create_user(get_db(), data.get("username"), data.get("full_name"),
                                    data.get("email"), data.get("password"),
                                    data.get("role", "instructor"), data.get("department", ""))
    return jsonify({"user": user.to_dict()}), 201


@api_bp.delete("/users/<int:user_id>")
@chair_required
def users_delete(user_id):
    user_service.delete_user(get_db(), user_id, g.user)
    return "", 204


# ---- topics -----------------------------------------------------------
@api_bp.get("/topics")
@login_required
def topics_index():
    topics = topic_service.list_topics(get_db())
    if request.args.get("tree") == "1":
        return jsonify({"topics": topic_service.build_tree(topics)})
    return jsonify({"topics": topics})


@api_bp.get("/topics/<int:topic_id>")
@login_required
def topics_show(topic_id):
    conn = get_db()
    topic = topic_service.get_topic(conn, topic_id)
    topic["subtree_ids"] = topic_service.collect_topic_ids(topic_id, topic_service.children_map(conn))
    return jsonify({"topic": topic})


@api_bp.post("/topics")
@chair_required
def topics_create():
    data = body()
    conn = get_db()
    topic_id = topic_service.create_topic(conn, data.get("name"), data.get("subject", ""),
                                          data.get("description", ""), data.get("parent_id"))
    return jsonify({"topic": topic_service.get_topic(conn, topic_id)}), 201


# ---- items ------------------------------------------------------------
@api_bp.get("/items")
@login_required
def items_index():
    a = request.args
    result = item_service.list_items(
        get_db(), topic_id=a.get("topic_id") or None, difficulty=a.get("difficulty") or None,
        status=a.get("status") or None, item_type=a.get("item_type") or None, q=a.get("q") or None,
        author_id=g.user.id if a.get("mine") == "1" else (a.get("author_id") or None),
        sort=a.get("sort", "newest"),
        page=a.get("page", 1), limit=a.get("limit", 20), subject=a.get("subject") or None)
    return jsonify(result)


@api_bp.get("/items/<int:item_id>")
@login_required
def items_show(item_id):
    return jsonify({"item": item_service.get_item(get_db(), item_id)})


@api_bp.post("/items")
@login_required
def items_create():
    conn = get_db()
    item_id = item_service.create_item(conn, body(), g.user)
    return jsonify({"item": item_service.get_item(conn, item_id)}), 201


@api_bp.put("/items/<int:item_id>")
@login_required
def items_update(item_id):
    return jsonify({"item": item_service.update_item(get_db(), item_id, body(), g.user)})


@api_bp.delete("/items/<int:item_id>")
@login_required
def items_delete(item_id):
    item_service.delete_item(get_db(), item_id, g.user)
    return "", 204


@api_bp.put("/items/review")
@chair_required
def items_review_many():
    """Approve several waiting items at once: {"ids": [1, 2, 3]}."""
    approved = item_service.approve_many(get_db(), body().get("ids"), g.user)
    return jsonify({"approved": approved})


@api_bp.put("/items/<int:item_id>/review")
@chair_required
def items_review(item_id):
    data = body()
    item = item_service.review_item(get_db(), item_id, data.get("status"), data.get("note", ""), g.user)
    return jsonify({"item": item})


@api_bp.get("/items/<int:item_id>/usage")
@login_required
def items_usage(item_id):
    return jsonify({"usage": item_service.item_usage(get_db(), item_id)})


# ---- tables of specifications -----------------------------------------
@api_bp.get("/tos")
@login_required
def tos_index():
    return jsonify({"tos": tos_service.list_tos(get_db(), g.user)})


@api_bp.get("/tos/<int:tos_id>")
@login_required
def tos_show(tos_id):
    conn = get_db()
    tos = tos_service.get_tos(conn, tos_id)
    exclude = request.args.get("exclude_days", current_app.config["DEFAULT_EXCLUDE_DAYS"])
    try:
        exclude = int(exclude)
    except ValueError:
        raise ValidationError("exclude_days must be a whole number.") from None
    return jsonify({"tos": tos.to_dict(), "cells": tos_service.availability(conn, tos, exclude)})


@api_bp.post("/tos")
@login_required
def tos_create():
    conn = get_db()
    tos_id = tos_service.create_tos(conn, body(), g.user)
    return jsonify({"tos": tos_service.get_tos(conn, tos_id).to_dict()}), 201


@api_bp.put("/tos/<int:tos_id>")
@login_required
def tos_update(tos_id):
    return jsonify({"tos": tos_service.update_tos(get_db(), tos_id, body(), g.user).to_dict()})


@api_bp.delete("/tos/<int:tos_id>")
@login_required
def tos_delete(tos_id):
    tos_service.delete_tos(get_db(), tos_id, g.user)
    return "", 204


# ---- generated tests --------------------------------------------------
@api_bp.get("/tests")
@login_required
def tests_index():
    return jsonify({"tests": test_service.list_tests(get_db(), g.user)})


@api_bp.post("/tests")
@login_required
def tests_create():
    data = body()
    if not data.get("tos_id"):
        raise ValidationError("Choose a table of specifications.")
    conn = get_db()
    test = generator.generate(
        conn, data["tos_id"], g.user, title=data.get("title", ""), num_sets=data.get("num_sets", 3),
        mode=data.get("mode", "shuffle"),
        exclude_days=data.get("exclude_days", current_app.config["DEFAULT_EXCLUDE_DAYS"]),
        allow_reuse=str(data.get("allow_reuse", "")).lower() in ("1", "true", "on", "yes"),
        seed=data.get("seed") or None)
    detail = test_service.get_test(conn, test.id, g.user)
    return jsonify({"test": detail, "url": f"/tests/{test.id}"}), 201


def _gen_options(data):
    """Set count, mode, hold-back days, reuse and seed, shared by both ways of generating."""
    return dict(num_sets=data.get("num_sets", 3), mode=data.get("mode", "shuffle"),
                exclude_days=data.get("exclude_days", current_app.config["DEFAULT_EXCLUDE_DAYS"]),
                allow_reuse=str(data.get("allow_reuse", "")).lower() in ("1", "true", "on", "yes"),
                seed=data.get("seed") or None)


@api_bp.post("/tests/quick/check")
@login_required
def tests_quick_check():
    """How many questions a quick test needs per lesson and difficulty, and how many are ready."""
    data = body()
    try:
        exclude = int(data.get("exclude_days", current_app.config["DEFAULT_EXCLUDE_DAYS"]))
    except (TypeError, ValueError):
        raise ValidationError("exclude_days must be a whole number.") from None
    return jsonify(quick_test.check(get_db(), data, exclude))


@api_bp.post("/tests/quick")
@login_required
def tests_quick_create():
    """Quick test: lessons + number of questions + difficulty mix, generated in one step."""
    data = body()
    conn = get_db()
    test = quick_test.generate(conn, data, g.user, title=data.get("title", ""), **_gen_options(data))
    detail = test_service.get_test(conn, test.id, g.user)
    return jsonify({"test": detail, "url": f"/tests/{test.id}"}), 201


@api_bp.get("/tests/<int:test_id>")
@login_required
def tests_show(test_id):
    include_key = request.args.get("key", "1") != "0"
    return jsonify({"test": test_service.get_test(get_db(), test_id, g.user, include_key)})


@api_bp.get("/tests/<int:test_id>/sets/<label>/key")
@login_required
def tests_key(test_id, label):
    found = test_service.get_set(get_db(), test_id, label, g.user)
    return jsonify({"test_id": test_id, "label": found["set"]["label"],
                    "answer_key": found["set"]["answer_key"]})


@api_bp.delete("/tests/<int:test_id>")
@login_required
def tests_delete(test_id):
    test_service.delete_test(get_db(), test_id, g.user)
    return "", 204


# ---- usage history and stats ------------------------------------------
@api_bp.get("/usage")
@login_required
def usage_index():
    a = request.args
    rows = test_service.usage_log(get_db(), limit=min(int(a.get("limit", 100)), 500),
                                  item_id=a.get("item_id") or None)
    return jsonify({"usage": rows})


@api_bp.get("/stats/summary")
@login_required
def stats_summary():
    conn = get_db()
    return jsonify({"summary": stats_service.summary(conn, g.user),
                    "by_difficulty": stats_service.by_difficulty(conn),
                    "by_type": stats_service.by_type(conn),
                    "tests_per_month": stats_service.tests_per_month(conn),
                    "table_counts": table_counts(conn),
                    "users_by_role": user_service.role_counts(conn)})


@api_bp.get("/stats/coverage")
@chair_required
def stats_coverage():
    return jsonify({"coverage": stats_service.coverage(get_db())})


# ---- pipeline and external API ---------------------------
@api_bp.get("/pipeline/runs")
@login_required
def pipeline_runs():
    return jsonify({"runs": list_runs(get_db())})


@api_bp.get("/pipeline/runs/latest")
@login_required
def pipeline_latest():
    return jsonify({"run": latest_run(get_db())})


@api_bp.get("/pipeline/runs/<int:run_id>")
@login_required
def pipeline_run_show(run_id):
    run = run_detail(get_db(), run_id)
    if run is None:
        return jsonify({"error": "Pipeline run not found."}), 404
    return jsonify({"run": run})


def _run(stage, source):
    cfg = current_app.config
    summary = run_pipeline(get_db(), stage, cfg["PROCESSED_DIR"], cfg["LOG_DIR"], user=g.user,
                           source=source, auto_approve=False)
    status = 201 if summary["records_out"] else 200
    if summary["status"] == "failed":
        failed = next(s for s in summary["stages"] if s["status"] == "failed")
        return jsonify({"error": failed["message"], "run": summary}), 502 if source == "trivia" else 400
    return jsonify({"run": summary}), status


@api_bp.post("/pipeline/run")
@login_required
def pipeline_run():
    """Run the import pipeline on an uploaded CSV (multipart field 'file')
    or on Open Trivia DB (JSON {"source": "trivia", "amount": 10, "difficulty": "easy"})."""
    upload = request.files.get("file")
    if upload is not None and upload.filename:
        if not upload.filename.lower().endswith(".csv"):
            raise ValidationError("Upload a .csv file.")
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError("The file must be UTF-8 text (save it as CSV UTF-8).") from None
        return _run(CsvAcquire(text=text), "csv")
    data = body()
    if data.get("source") != "trivia":
        raise ValidationError("Upload a CSV file or send {\"source\": \"trivia\"}.")
    try:
        amount = int(data.get("amount", 10))
    except (TypeError, ValueError):
        raise ValidationError("Amount must be a whole number.") from None
    if not 1 <= amount <= 50:
        raise ValidationError("Amount must be from 1 to 50.")
    client = client_from_config(current_app.config)
    return _run(TriviaAcquire(client, amount, 18, data.get("difficulty", "")), "trivia")


@api_bp.get("/external/trivia/preview")
@login_required
def trivia_preview():
    try:
        amount = min(10, max(1, int(request.args.get("amount", 5))))
    except ValueError:
        raise ValidationError("Amount must be a whole number.") from None
    client = client_from_config(current_app.config)
    items = client.fetch(amount, 18, request.args.get("difficulty", ""))
    return jsonify({"source": "Open Trivia DB", "items": items})

