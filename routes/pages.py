"""HTML pages. Forms post here; interactive pages (item bank, review queue,
generator, deletes) call the REST API in routes/api.py with fetch()."""
import json
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect,
                   render_template, request, send_file, session, url_for)

from db import get_db, table_counts
from models.exceptions import ExamForgeError, ValidationError
from models.item import BLOOM_LEVELS, DIFFICULTIES, ITEM_TYPES
from pipeline.acquire import CsvAcquire, ListAcquire, TriviaAcquire
from pipeline.run import STAGE_NAMES, latest_run, list_runs, run_pipeline
from security import chair_required, login_required, safe_next
from services import (export_service, item_service, stats_service, test_service,
                      topic_service, tos_service, user_service)
from services import question_file
from services.trivia import client_from_config

pages_bp = Blueprint("pages", __name__)
BASE_DIR = Path(__file__).resolve().parent.parent


def leaf_topics(conn):
    return [t for t in topic_service.list_topics(conn) if t["parent_id"] is not None
            or t["name"] == "Computer Science Trivia"]


# ---- public pages -------------------------------------------------------
@pages_bp.route("/")
def index():
    if g.user:
        return redirect(url_for("pages.dashboard"))
    return redirect(url_for("pages.login"))


@pages_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("pages.dashboard"))
    error, username = None, ""
    if request.method == "POST":
        username = request.form.get("username", "")
        try:
            user = user_service.authenticate(get_db(), username, request.form.get("password", ""))
        except ExamForgeError as exc:
            error = exc.message
        else:
            session.clear()
            session["user_id"] = user.id
            return redirect(safe_next(request.args.get("next", "")))
    return render_template("auth/login.html", error=error, username=username)


@pages_bp.route("/register", methods=["GET", "POST"])
def register():
    errors, form = {}, {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            user = user_service.create_user(get_db(), form.get("username"), form.get("full_name"),
                                            form.get("email"), form.get("password"), "instructor",
                                            form.get("department", ""), form.get("confirm"))
        except ValidationError as exc:
            errors = exc.details or {"form": exc.message}
        else:
            session.clear()
            session["user_id"] = user.id
            flash("Account created. You are signed in as an instructor.", "success")
            return redirect(url_for("pages.dashboard"))
    return render_template("auth/register.html", errors=errors, form=form)


@pages_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have signed out.", "info")
    return redirect(url_for("pages.login"))


@pages_bp.route("/architecture")
def architecture():
    return send_file(BASE_DIR / "docs" / "architecture.html")


# ---- dashboard -----------------------------------------------------------
@pages_bp.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    return render_template(
        "dashboard.html", summary=stats_service.summary(conn, g.user),
        by_difficulty=stats_service.by_difficulty(conn), by_type=stats_service.by_type(conn),
        monthly=stats_service.monthly_activity(conn), activity=stats_service.recent_activity(conn, 6))


# ---- item bank -----------------------------------------------------------
@pages_bp.route("/items")
@login_required
def items():
    conn = get_db()
    return render_template("items/index.html", topics=topic_service.list_topics(conn),
                           difficulties=DIFFICULTIES, item_types=ITEM_TYPES)


def _item_form(item=None, errors=None, form=None):
    conn = get_db()
    return render_template("items/form.html", item=item, errors=errors or {}, form=form or {},
                           topics=leaf_topics(conn), difficulties=DIFFICULTIES,
                           item_types=ITEM_TYPES, blooms=BLOOM_LEVELS)


@pages_bp.route("/items/new", methods=["GET", "POST"])
@login_required
def item_new():
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            item_id = item_service.create_item(get_db(), form, g.user)
        except ExamForgeError as exc:
            return _item_form(errors={"form": exc.message}, form=form), 400
        flash("Item saved." + ("" if g.user.can_review() else " It is waiting for the program chair's review."),
              "success")
        return redirect(url_for("pages.item_detail", item_id=item_id))
    return _item_form()


@pages_bp.route("/items/<int:item_id>")
@login_required
def item_detail(item_id):
    conn = get_db()
    item = item_service.get_item(conn, item_id)
    return render_template("items/detail.html", item=item, usage=item_service.item_usage(conn, item_id))


@pages_bp.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
def item_edit(item_id):
    conn = get_db()
    item = item_service.get_item(conn, item_id)
    if not g.user.can_review() and item["author_id"] != g.user.id:
        abort(403)
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            item_service.update_item(conn, item_id, form, g.user)
        except ExamForgeError as exc:
            return _item_form(item, {"form": exc.message}, form), 400
        flash("Item updated.", "success")
        return redirect(url_for("pages.item_detail", item_id=item_id))
    form = {**item, "choices": "\n".join(item["choices"])}
    return _item_form(item, form=form)


@pages_bp.route("/review")
@chair_required
def review():
    return render_template("items/review.html", subjects=topic_service.subjects(get_db()))


# ---- topics --------------------------------------------------------------
@pages_bp.route("/topics", methods=["GET", "POST"])
@login_required
def topics():
    conn = get_db()
    error = None
    if request.method == "POST":
        if not g.user.can_review():
            abort(403)
        try:
            topic_service.create_topic(conn, request.form.get("name"), request.form.get("subject", ""),
                                       request.form.get("description", ""),
                                       request.form.get("parent_id") or None)
        except ExamForgeError as exc:
            error = exc.message
        else:
            flash("Topic added.", "success")
            return redirect(url_for("pages.topics"))
    all_topics = topic_service.list_topics(conn)
    mapping = topic_service.children_map(conn)
    by_id = {t["id"]: t for t in all_topics}
    for topic in all_topics:  # recursive totals for each unit
        ids = topic_service.collect_topic_ids(topic["id"], mapping)
        topic["subtree_items"] = sum(by_id[i]["item_count"] for i in ids)
        topic["subtree_approved"] = sum(by_id[i]["approved_count"] for i in ids)
    return render_template("topics.html", tree=topic_service.build_tree(all_topics),
                           units=[t for t in all_topics if t["parent_id"] is None], error=error,
                           subjects=topic_service.subjects(conn))


# ---- tables of specifications -------------------------------------------
@pages_bp.route("/tos")
@login_required
def tos_list():
    return render_template("tos/index.html", tos_list=tos_service.list_tos(get_db(), g.user))


def _tos_form(tos=None, error=None, form=None):
    conn = get_db()
    return render_template("tos/form.html", tos=tos, error=error, form=form,
                           subject_groups=topic_service.subject_groups(conn),
                           subjects=topic_service.subjects(conn), difficulties=DIFFICULTIES,
                           preset_subject=request.args.get("subject", ""))


def _tos_payload(form):
    topic_ids = request.form.getlist("topic_id")
    weights = request.form.getlist("weight")
    rows = [{"topic_id": t, "weight": w} for t, w in zip(topic_ids, weights) if t]
    return {"title": form.get("title"), "subject": form.get("subject", ""),
            "total_items": form.get("total_items"), "topic_weights": rows,
            "difficulty_split": {lvl: form.get(f"split_{lvl}", 0) for lvl in DIFFICULTIES},
            "is_template": form.get("is_template", "")}


@pages_bp.route("/tos/new", methods=["GET", "POST"])
@login_required
def tos_new():
    if request.method == "POST":
        payload = _tos_payload(request.form)
        try:
            tos_id = tos_service.create_tos(get_db(), payload, g.user)
        except ExamForgeError as exc:
            return _tos_form(error=exc.message, form=payload), 400
        flash("Table of specifications saved.", "success")
        return redirect(url_for("pages.tos_detail", tos_id=tos_id))
    copy_id = request.args.get("copy")
    form = None
    if copy_id:
        source = tos_service.get_tos(get_db(), int(copy_id)).to_dict()
        source["title"] = f"Copy of {source['title']}"
        source["is_template"] = False
        form = source
    return _tos_form(form=form)


@pages_bp.route("/tos/<int:tos_id>")
@login_required
def tos_detail(tos_id):
    conn = get_db()
    tos = tos_service.get_tos(conn, tos_id)
    exclude = current_app.config["DEFAULT_EXCLUDE_DAYS"]
    cells = tos_service.availability(conn, tos, exclude)
    names = {t["id"]: t["name"] for t in topic_service.list_topics(conn)}
    matrix = {}
    for cell in cells:
        matrix.setdefault(cell["topic_id"], {})[cell["difficulty"]] = cell
    owner = user_service.get_user(conn, tos.owner_id) if tos.owner_id else None
    return render_template("tos/detail.html", tos=tos, cells=cells, matrix=matrix, names=names,
                           difficulties=DIFFICULTIES, exclude=exclude, owner=owner,
                           topic_totals=tos.topic_totals(), diff_totals=tos.difficulty_totals())


@pages_bp.route("/tos/<int:tos_id>/edit", methods=["GET", "POST"])
@login_required
def tos_edit(tos_id):
    conn = get_db()
    tos = tos_service.get_tos(conn, tos_id)
    if not g.user.can_manage_templates() and tos.owner_id != g.user.id:
        abort(403)
    if request.method == "POST":
        payload = _tos_payload(request.form)
        try:
            tos_service.update_tos(conn, tos_id, payload, g.user)
        except ExamForgeError as exc:
            return _tos_form(tos, exc.message, payload), 400
        flash("Table of specifications updated.", "success")
        return redirect(url_for("pages.tos_detail", tos_id=tos_id))
    return _tos_form(tos, form=tos.to_dict())


# ---- generate and view tests ----------------------------------------------
@pages_bp.route("/generate")
@login_required
def generate():
    conn = get_db()
    tos_list = tos_service.list_tos(conn, g.user)
    subjects = sorted(set(topic_service.subjects(conn)) | {t["subject"] for t in tos_list if t["subject"]})
    return render_template("tests/generate.html", tos_list=tos_list, subjects=subjects,
                           subject_counts=topic_service.subject_counts(conn),
                           selected=request.args.get("tos_id", type=int),
                           default_exclude=current_app.config["DEFAULT_EXCLUDE_DAYS"])


@pages_bp.route("/tests")
@login_required
def tests():
    return render_template("tests/index.html", tests=test_service.list_tests(get_db(), g.user))


@pages_bp.route("/tests/<int:test_id>")
@login_required
def test_detail(test_id):
    test = test_service.get_test(get_db(), test_id, g.user)
    return render_template("tests/detail.html", test=test)


@pages_bp.route("/tests/<int:test_id>/print/<label>")
@login_required
def test_print(test_id, label):
    found = test_service.get_set(get_db(), test_id, label, g.user)
    return render_template("tests/print.html", test=found["test"], set=found["set"],
                           with_key=request.args.get("key") == "1")


@pages_bp.route("/tests/<int:test_id>/pdf/<label>")
@login_required
def test_pdf(test_id, label):
    found = test_service.get_set(get_db(), test_id, label, g.user)
    with_key = request.args.get("key") == "1"
    data = export_service.test_pdf(found["test"], found["set"], with_key)
    name = f"test-{test_id}-set-{found['set']['label']}{'-key' if with_key else ''}.pdf"
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- usage history -------------------------------------------------------
@pages_bp.route("/usage")
@login_required
def usage():
    item_id = request.args.get("item_id", type=int)
    rows = test_service.usage_log(get_db(), limit=300, item_id=item_id)
    return render_template("usage.html", rows=rows, item_id=item_id,
                           most_used=stats_service.most_used(get_db(), 10))


@pages_bp.route("/usage.csv")
@login_required
def usage_csv():
    rows = test_service.usage_log(get_db(), limit=5000)
    return Response(export_service.usage_csv(rows), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="item-usage-history.csv"'})


# ---- import, pipeline ----------------------------------------------------
@pages_bp.route("/import", methods=["GET", "POST"])
@login_required
def import_items():
    conn = get_db()
    cfg = current_app.config
    if request.method == "POST":
        source = request.form.get("source")
        if source == "csv":
            upload = request.files.get("file")
            if upload is None or not upload.filename:
                flash("Choose a CSV file to upload.", "error")
                return redirect(url_for("pages.import_items"))
            if not upload.filename.lower().endswith(".csv"):
                flash("Upload a .csv file.", "error")
                return redirect(url_for("pages.import_items"))
            raw = upload.read()
            if len(raw) > cfg["MAX_UPLOAD_BYTES"]:
                flash("The CSV file is larger than 2 MB.", "error")
                return redirect(url_for("pages.import_items"))
            try:
                stage = CsvAcquire(text=raw.decode("utf-8-sig"))
            except UnicodeDecodeError:
                flash("The file must be UTF-8 text (save it as CSV UTF-8).", "error")
                return redirect(url_for("pages.import_items"))
        elif source == "file":
            stage = _question_file_stage(conn)
            if stage is None:
                return redirect(url_for("pages.import_items"))
        elif source == "trivia":
            amount = request.form.get("amount", type=int) or 10
            if not 1 <= amount <= 50:
                flash("Amount must be from 1 to 50.", "error")
                return redirect(url_for("pages.import_items"))
            stage = TriviaAcquire(client_from_config(cfg), amount, 18, request.form.get("difficulty", ""))
        else:
            abort(400)
        summary = run_pipeline(conn, stage, cfg["PROCESSED_DIR"], cfg["LOG_DIR"], user=g.user, source=source)
        if summary["status"] == "failed":
            failed = next(s for s in summary["stages"] if s["status"] == "failed")
            flash(f"The questions could not be added: {failed['message']}", "error")
            return redirect(url_for("pages.import_items"))
        return redirect(url_for("pages.import_done", run_id=summary["run_id"]))
    return render_template("import.html", topic_groups=topic_service.topic_groups(conn),
                           subjects=topic_service.subjects(conn),
                           difficulties=DIFFICULTIES, blooms=BLOOM_LEVELS,
                           accept=question_file.ACCEPT_ATTR,
                           preset_subject=request.args.get("subject", "").strip())


@pages_bp.route("/import/done/<int:run_id>")
@login_required
def import_done(run_id):
    """Plain result of one upload: how many questions were saved, which were skipped and why."""
    from pipeline.run import run_detail
    run = run_detail(get_db(), run_id)
    if run is None:
        abort(404)
    return render_template("import_done.html", run=run)


def _question_file_stage(conn):
    """Read questions from an uploaded Word, PowerPoint, PDF, Excel or text file, or from text
    typed or pasted on the page. Flashes the reason and returns None when nothing can be used."""
    form = request.form
    upload = request.files.get("file")
    pasted = (form.get("pasted") or "").strip()
    if upload is not None and upload.filename:
        filename, data = upload.filename, upload.read()
    elif pasted:
        filename, data = "typed.txt", pasted.encode("utf-8")
    else:
        flash("Choose a file, or type or paste your questions.", "error")
        return None
    if not form.get("topic_id"):
        flash("Choose the topic for these questions.", "error")
        return None
    new_topic = None
    try:
        if form.get("topic_id") == "new":
            # Another subject: the subject and lesson are created only when the file is readable.
            new_topic = topic_service.check_new_topic(form.get("new_subject"), form.get("new_lesson"),
                                                      form.get("new_unit"))
            topic_name = new_topic["lesson_name"]
        else:
            topic_name = topic_service.get_topic(conn, int(form.get("topic_id")))["name"]
        rows = question_file.read_question_file(filename, data, topic_name,
                                                form.get("difficulty", "average"), form.get("bloom", "remember"))
    except ExamForgeError as exc:
        flash(exc.message, "error")
        return None
    except ValueError:
        flash("Choose the topic for these questions.", "error")
        return None
    if new_topic:
        topic_service.save_new_topic(conn, new_topic)
    if question_file.made_from_notes(rows):
        flash(f"Your file had no written questions, so NexTest made {len(rows)} from its \"Term: description\" "
              "lines. Each answer is the term from your file. Check them in the review queue before use.", "info")
    return ListAcquire(rows)


@pages_bp.route("/templates/questions.<kind>")
@login_required
def question_template(kind):
    if kind == "docx":
        data, mime = question_file.word_template(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif kind == "xlsx":
        data, mime = question_file.excel_template(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        abort(404)
    return Response(data, mimetype=mime,
                    headers={"Content-Disposition": f"attachment; filename=nextest-questions.{kind}"})


@pages_bp.route("/pipeline")
@login_required
def pipeline_page():
    from pipeline.run import run_detail
    conn = get_db()
    run_id = request.args.get("run", type=int)
    run = run_detail(conn, run_id) if run_id else latest_run(conn)
    return render_template("pipeline.html", run=run, runs=list_runs(conn, 15), stage_names=STAGE_NAMES)


@pages_bp.route("/sample-csv")
@login_required
def sample_csv():
    return send_file(current_app.config["RAW_DIR"] / "items_sample.csv", as_attachment=True,
                     download_name="examforge-items-template.csv")


# ---- compare (AI slop vs engineered) ---------------------------------------
@pages_bp.route("/compare")
def compare():
    results_path = BASE_DIR / "docs" / "slop-comparison.json"
    results = None
    if results_path.exists():
        with results_path.open(encoding="utf-8") as fh:
            results = json.load(fh)
    return render_template("compare.html", results=results)


@pages_bp.route("/screenshots/<path:name>")
def screenshot(name):
    folder = (BASE_DIR / "docs" / "screenshots").resolve()
    path = (folder / name).resolve()
    if folder not in path.parents or not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".webp"):
        abort(404)
    return send_file(path)


# ---- program chair: users and reports ------------------------------------
@pages_bp.route("/users", methods=["GET", "POST"])
@chair_required
def users():
    conn = get_db()
    errors, form = {}, {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            user_service.create_user(conn, form.get("username"), form.get("full_name"), form.get("email"),
                                     form.get("password"), form.get("role", "instructor"),
                                     form.get("department", ""))
        except ValidationError as exc:
            errors = exc.details or {"form": exc.message}
        else:
            flash(f"Account {form.get('username', '').lower()} created.", "success")
            return redirect(url_for("pages.users"))
    return render_template("users.html", users=user_service.list_users(conn), errors=errors, form=form,
                           counts=user_service.role_counts(conn))


@pages_bp.route("/users/<int:user_id>/delete", methods=["POST"])
@chair_required
def user_delete(user_id):
    user_service.delete_user(get_db(), user_id, g.user)
    flash("Account deleted.", "success")
    return redirect(url_for("pages.users"))


@pages_bp.route("/reports")
@chair_required
def reports():
    conn = get_db()
    return render_template("reports.html", coverage=stats_service.coverage(conn),
                           by_difficulty=stats_service.by_difficulty(conn),
                           by_type=stats_service.by_type(conn), counts=table_counts(conn),
                           roles=user_service.role_counts(conn), most_used=stats_service.most_used(conn, 10))
