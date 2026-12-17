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
from services import follow_up, question_file, quick_test, upload_preview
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
            flash(f"Welcome back, {user.full_name}. You are signed in.", "success")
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
        monthly=stats_service.monthly_activity(conn), ranges=stats_service.activity_ranges(conn),
        subjects=stats_service.questions_by_subject(conn),
        recent_tests=test_service.list_tests(conn, g.user, limit=3),
        next_steps=stats_service.next_steps(conn, g.user),
        follow_ups=follow_up.needing_follow_up(conn, g.user))


# ---- item bank -----------------------------------------------------------
@pages_bp.route("/items")
@login_required
def items():
    conn = get_db()
    pending = conn.execute("SELECT COUNT(*) FROM items WHERE status = 'pending'").fetchone()[0]
    return render_template("items/index.html", topics=topic_service.list_topics(conn),
                           subject_groups=topic_service.subject_groups(conn),
                           difficulties=DIFFICULTIES, item_types=ITEM_TYPES, pending_count=pending,
                           authors=conn.execute(
                               """SELECT u.id, u.full_name, COUNT(i.id) AS n FROM users u
                                  JOIN items i ON i.author_id = u.id GROUP BY u.id ORDER BY u.full_name""").fetchall())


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
    every = tos_service.list_tos(get_db(), g.user)
    quick = [t for t in every if quick_test.is_quick(t)]
    show_quick = request.args.get("quick") == "1"
    shown = quick if show_quick else [t for t in every if not quick_test.is_quick(t)]
    # The subject of each blueprint, for the filter: its own subject, else its lessons' subjects.
    topic_rows = {r["id"]: r for r in get_db().execute("SELECT id, name, subject FROM topics")}
    subject_of = {i: r["subject"] for i, r in topic_rows.items()}
    for t in shown:
        t["lesson_names"] = [topic_rows[int(w["topic_id"])]["name"] for w in t["topic_weights"]
                             if int(w["topic_id"]) in topic_rows]
        names = {t["subject"]} if t.get("subject") else {subject_of.get(int(w["topic_id"])) for w in t["topic_weights"]}
        t["subjects"] = sorted(n for n in names if n)
    return render_template("tos/index.html", show_quick=show_quick, quick_count=len(quick), tos_list=shown,
                           filter_subjects=[(n, sum(1 for t in shown if n in t["subjects"]))
                                            for n in sorted(set(topic_service.subjects(get_db()))
                                                            | {n for t in shown for n in t["subjects"]})],
                           filter_owners=sorted({t["owner_name"] for t in shown if t.get("owner_name")}))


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
    tos_list = [t for t in tos_service.list_tos(conn, g.user) if not quick_test.is_quick(t)]
    subjects = sorted(set(topic_service.subjects(conn)) | {t["subject"] for t in tos_list if t["subject"]})
    return render_template("tests/generate.html", tos_list=tos_list, subjects=subjects,
                           subject_counts=topic_service.subject_counts(conn),
                           topic_groups=topic_service.topic_groups(conn),
                           lesson_counts=quick_test.lesson_counts(conn),
                           start_mode="blueprint" if request.args.get("tos_id") else "quick",
                           selected=request.args.get("tos_id", type=int),
                           default_exclude=current_app.config["DEFAULT_EXCLUDE_DAYS"])


@pages_bp.route("/tests")
@login_required
def tests():
    conn = get_db()
    a = request.args
    f = {
        "q": a.get("q", "").strip() or None,
        "mode": a.get("mode") if a.get("mode") in ("shuffle", "unique") else None,
        "tos_id": a.get("tos_id", type=int),
        "created_by": a.get("by", type=int) if g.user.can_review() else None,
        "date_from": a.get("from", "") or None,
        "date_to": a.get("to", "") or None,
    }
    sort = a.get("sort", "newest")
    per_page = 20
    total = test_service.count_tests(conn, g.user, **f)
    pages = max(1, -(-total // per_page))
    page = min(max(1, a.get("page", 1, type=int)), pages)
    rows = test_service.list_tests(conn, g.user, limit=per_page, offset=(page - 1) * per_page, sort=sort, **f)
    authors = []
    if g.user.can_review():
        authors = [dict(r) for r in conn.execute(
            """SELECT DISTINCT u.id, u.full_name FROM tests t JOIN users u ON u.id = t.created_by
               ORDER BY u.full_name""").fetchall()]
    return render_template("tests/index.html", tests=rows, f=f, sort=sort, total=total,
                           page=page, pages=pages, filtered=any(v for v in f.values()),
                           blueprints=tos_service.list_tos(conn, g.user), authors=authors)


@pages_bp.route("/tests/<int:test_id>")
@login_required
def test_detail(test_id):
    from services import exam_service
    conn = get_db()
    test = test_service.get_test(conn, test_id, g.user)
    return render_template("tests/detail.html", test=test, exams=exam_service.list_sessions(conn, test_id))


@pages_bp.route("/tests/<int:test_id>/print/<label>")
@login_required
def test_print(test_id, label):
    found = test_service.get_set(get_db(), test_id, label, g.user)
    return render_template("tests/print.html", test=found["test"], set=found["set"],
                           with_key=request.args.get("key") == "1",
                           prep=user_service.print_info(get_db(), found["test"]["created_by"]))


@pages_bp.route("/tests/<int:test_id>/pdf/<label>")
@login_required
def test_pdf(test_id, label):
    found = test_service.get_set(get_db(), test_id, label, g.user)
    with_key = request.args.get("key") == "1"
    prep = user_service.print_info(get_db(), found["test"]["created_by"])
    data = export_service.test_pdf(found["test"], found["set"], with_key, prep)
    name = f"test-{test_id}-set-{found['set']['label']}{'-key' if with_key else ''}.pdf"
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@pages_bp.route("/tests/<int:test_id>/all-sets.zip")
@login_required
def test_zip(test_id):
    from services import download_service
    test = test_service.get_test(get_db(), test_id, g.user)          # also checks permission
    return Response(download_service.papers_zip(test, user_service.print_info(get_db(), test["created_by"])), mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="test-{test_id}-all-sets.zip"'})


# ---- usage history -------------------------------------------------------
@pages_bp.route("/settings")
@login_required
def settings():
    """Account details, day/night mode and sign out."""
    conn = get_db()
    return render_template("settings.html", summary=stats_service.summary(conn, g.user),
                           prep=user_service.print_info(conn, g.user.id))


@pages_bp.route("/settings/signature", methods=["POST"])
@login_required
def settings_signature():
    try:
        if request.form.get("remove") == "1":
            user_service.save_signature(get_db(), g.user, None)
            flash("Signature removed. Papers now show only the signature line.", "success")
        else:
            upload = request.files.get("signature")
            user_service.save_signature(get_db(), g.user, upload.read() if upload else b"")
            flash("Signature saved. It now prints above your name on your tests and answer keys.", "success")
    except ValidationError as err:
        flash(str(err), "error")
    return redirect(url_for("pages.settings") + "#print-info")


def _png(data):
    if not data:
        abort(404)
    return Response(data, mimetype="image/png", headers={"Cache-Control": "private, max-age=60"})


@pages_bp.route("/settings/signature.png")
@login_required
def my_signature():
    return _png(user_service.print_info(get_db(), g.user.id)["signature"])


@pages_bp.route("/tests/<int:test_id>/signature.png")
@login_required
def test_signature(test_id):
    test = test_service.get_test(get_db(), test_id, g.user)          # checks permission
    return _png(user_service.print_info(get_db(), test["created_by"])["signature"])


@pages_bp.route("/settings/print-info", methods=["POST"])
@login_required
def settings_print_info():
    try:
        user_service.update_print_info(get_db(), g.user, request.form)
    except ValidationError as err:
        flash(str(err), "error")
    else:
        flash("Saved. Your name, position, department and college now print on your tests and answer sheets.", "success")
    return redirect(url_for("pages.settings") + "#print-info")


def _usage_filters():
    """Read the Analytics filters from the address bar; blank ones are left out."""
    a = request.args
    diff = a.get("difficulty", "")
    state = a.get("state", "")
    return {
        "q": a.get("q", "").strip() or None,
        "item_id": a.get("item_id", type=int),
        "topic_id": a.get("topic_id", type=int),
        "difficulty": diff if diff in DIFFICULTIES else None,
        "date_from": a.get("from", "") or None,
        "date_to": a.get("to", "") or None,
        "test_state": state if state in ("live", "deleted") else None,
    }


@pages_bp.route("/usage")
@login_required
def usage():
    conn = get_db()
    f = _usage_filters()
    rows = test_service.usage_log(conn, limit=300, **f)
    return render_template("usage.html", rows=rows, f=f, item_id=f["item_id"],
                           filtered=any(v for v in f.values()),
                           topics=topic_service.list_topics(conn), difficulties=DIFFICULTIES,
                           subject_groups=topic_service.subject_groups(conn),
                           most_used=stats_service.most_used(conn, 10))


@pages_bp.route("/usage.csv")
@login_required
def usage_csv():
    rows = test_service.usage_log(get_db(), limit=5000, **_usage_filters())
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
            return _question_file_preview(conn)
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
        saved = summary["records_out"]
        if saved:
            flash(f"{saved} question{'s' if saved != 1 else ''} added to the bank.", "success")
        return redirect(url_for("pages.import_done", run_id=summary["run_id"]))
    return _render_import(conn)


def _render_import(conn, keep=None):
    """The Add questions page. `keep` refills the form (typed text, lesson, options) after a problem."""
    return render_template("import.html", topic_groups=topic_service.topic_groups(conn),
                           subjects=topic_service.subjects(conn),
                           difficulties=DIFFICULTIES, blooms=BLOOM_LEVELS,
                           accept=question_file.ACCEPT_ATTR,
                           bank_size=conn.execute("SELECT COUNT(*) FROM items").fetchone()[0],
                           preset_subject=request.args.get("subject", "").strip(), keep=keep or {})


@pages_bp.route("/import/done/<int:run_id>")
@login_required
def import_done(run_id):
    """Plain result of one upload: how many questions were saved, which were skipped and why."""
    from pipeline.run import run_detail
    run = run_detail(get_db(), run_id)
    if run is None:
        abort(404)
    waiting = _run_pending_ids(get_db(), run) if g.user.can_review() else []
    return render_template("import_done.html", run=run, waiting=waiting)


def _run_pending_ids(conn, run) -> list:
    """Questions from this upload that still wait for review: made by the same person,
    from the same source, while the upload was running. The window is a little wider
    because SQLite's clock can lag Python's by a few milliseconds on Windows."""
    return [r[0] for r in conn.execute(
        """SELECT id FROM items WHERE status = 'pending' AND author_id = ? AND source = ?
           AND created_at BETWEEN datetime(?, '-2 seconds') AND datetime(?, '+2 seconds')""",
        (run["triggered_by"], run["source"], run["started_at"], run["finished_at"]))]


@pages_bp.route("/import/done/<int:run_id>/approve", methods=["POST"])
@chair_required
def import_approve_all(run_id):
    """Program chair: approve every question from this upload in one step."""
    from pipeline.run import run_detail
    conn = get_db()
    run = run_detail(conn, run_id)
    if run is None:
        abort(404)
    ids, approved = _run_pending_ids(conn, run), 0
    for start in range(0, len(ids), 200):  # approve_many takes at most 200 at a time
        approved += item_service.approve_many(conn, ids[start:start + 200], g.user)
    flash(f"{approved} question{'s' if approved != 1 else ''} approved. They can now be used in tests.", "success")
    return redirect(url_for("pages.import_done", run_id=run_id))


def _form_keep(form) -> dict:
    """What the user chose on the Add questions form, to refill it after a problem."""
    return {key: form.get(key, "") for key in ("pasted", "topic_id", "new_subject", "new_lesson", "new_unit",
                                                "difficulty", "bloom", "split_headings", "make_mcq")}


def _question_file_preview(conn):
    """Read questions from an uploaded Word, PowerPoint, PDF, Excel or text file, or from text
    typed or pasted on the page, then show what will be saved. Nothing is saved yet."""
    form = request.form
    keep = _form_keep(form)
    upload = request.files.get("file")
    pasted = (form.get("pasted") or "").strip()
    if upload is not None and upload.filename:
        filename, data = upload.filename, upload.read()
    elif pasted:
        filename, data = "typed.txt", pasted.encode("utf-8")
    else:
        flash("Choose a file, or type or paste your questions.", "error")
        return _render_import(conn, keep)
    if not form.get("topic_id"):
        flash("Choose the topic for these questions.", "error")
        return _render_import(conn, keep)
    try:
        if form.get("topic_id") == "new":
            # Another subject: the subject and lesson are created only when the user presses Save.
            plan = topic_service.check_new_topic(form.get("new_subject"), form.get("new_lesson"),
                                                 form.get("new_unit"))
            topic = {"new": plan, "name": plan["lesson_name"], "subject": plan["subject"]}
        else:
            row = topic_service.get_topic(conn, int(form.get("topic_id")))
            topic = {"id": row["id"], "name": row["name"], "subject": row["subject"]}
        rows = question_file.read_question_file(filename, data, topic["name"],
                                                form.get("difficulty", "average"), form.get("bloom", "remember"))
    except ExamForgeError as exc:
        flash(exc.message + ("" if pasted else " Choose the file again after fixing it."), "error")
        return _render_import(conn, keep)
    except ValueError:
        flash("Choose the topic for these questions.", "error")
        return _render_import(conn, keep)
    made_mcq = question_file.make_multiple_choice(rows) if form.get("make_mcq") else 0
    token = upload_preview.save(current_app.config["CACHE_DIR"], {
        "rows": rows, "topic": topic, "keep": keep, "filename": filename, "made_mcq": made_mcq,
        "split_headings": bool(form.get("split_headings")), "from_notes": question_file.made_from_notes(rows),
        "user_id": g.user.id})
    session["upload_token"] = token
    # Shown right away (no redirect), so the preview never depends on the file surviving
    # until the next request: a free host can restart and wipe its disk at any time.
    data = upload_preview.load(current_app.config["CACHE_DIR"], token)
    return _show_preview(data)


def _pending_upload():
    """The upload waiting for Save: the server's copy, or else the signed copy the
    preview page sent back (used when the server restarted and lost its files)."""
    cfg = current_app.config
    data = upload_preview.load(cfg["CACHE_DIR"], session.get("upload_token", ""))
    if not data:
        data = upload_preview.unpack(cfg["SECRET_KEY"], request.form.get("draft", ""))
        if data and data.get("user_id") == g.user.id:
            session["upload_token"] = upload_preview.save(cfg["CACHE_DIR"], data)
    if not data or data.get("user_id") != g.user.id:
        return None
    return data


def _show_preview(data, scroll_to=None):
    report = upload_preview.check(get_db(), data["rows"])
    lessons = question_file.headings(data["rows"]) if data["split_headings"] else []
    counts = {k: sum(1 for r in report if r["status"] == k) for k in ("ready", "fix", "copy", "exists")}
    return render_template("import_preview.html", data=data, report=report, counts=counts, lessons=lessons,
                           draft=upload_preview.pack(current_app.config["SECRET_KEY"], data),
                           scroll_to=scroll_to)


def _upload_lost():
    flash("Your questions were not found on the server (it may have restarted). "
          "Nothing was saved. Please add them again.", "error")
    return redirect(url_for("pages.import_items"))


@pages_bp.route("/import/preview")
@login_required
def import_preview():
    """Step between reading the file and saving: ready, need fixing, copies, new lessons."""
    data = _pending_upload()
    if data is None:
        return _upload_lost()
    return _show_preview(data)


@pages_bp.route("/import/preview/fix", methods=["POST"])
@login_required
def import_preview_fix():
    """Fix or remove one question right on the preview page; the list is checked again."""
    cfg = current_app.config
    data = _pending_upload()
    if data is None:
        return _upload_lost()
    try:
        row_no = int(request.form.get("row", ""))
    except ValueError:
        return _show_preview(data)
    scroll_to = None
    if request.form.get("action") == "remove":
        upload_preview.remove_row(data, row_no)
        flash(f"Question #{row_no} removed from this upload.", "info")
    else:
        upload_preview.edit_row(data, row_no, request.form.get("stem", ""), request.form.get("answer", ""),
                                request.form.get("choices", ""))
        status = next((r for r in upload_preview.check(get_db(), data["rows"]) if r["row"]["_row"] == row_no), None)
        if status and status["status"] == "ready":
            flash(f"Question #{row_no} is fixed and ready to save.", "success")
        elif status:
            flash(f"Question #{row_no} still needs fixing: {status['reason']}", "error")
        scroll_to = f"row-{row_no}"
    session["upload_token"] = upload_preview.update(cfg["CACHE_DIR"], session.get("upload_token", ""), data)
    return _show_preview(data, scroll_to)


@pages_bp.route("/import/back", methods=["GET", "POST"])
@login_required
def import_back():
    """Back to the form with the typed text and choices still filled in."""
    data = _pending_upload()
    if data is None:
        return _upload_lost()
    if data["filename"] != "typed.txt":
        flash("Choose your file again after fixing it.", "info")
    return _render_import(get_db(), data["keep"])


@pages_bp.route("/import/save", methods=["POST"])
@login_required
def import_save():
    """Save the previewed upload through the normal six-stage pipeline."""
    conn, cfg = get_db(), current_app.config
    data = _pending_upload()
    if data is None:
        return _upload_lost()
    topic, rows = data["topic"], data["rows"]
    if topic.get("new"):
        topic["id"] = topic_service.save_new_topic(conn, topic["new"])
    if data["split_headings"]:
        base = topic_service.get_topic(conn, topic["id"])
        unit_id = base["parent_id"] or base["id"]
        made = {}
        for name in question_file.headings(rows):
            try:
                topic_service.get_or_create_topic(conn, name, base["subject"], unit_id)
                made[name] = name
            except ExamForgeError:
                continue  # an odd heading keeps the chosen lesson
        for row in rows:
            if row.get("_heading") in made:
                row["topic"] = made[row["_heading"]]
    summary = run_pipeline(conn, ListAcquire(rows), cfg["PROCESSED_DIR"], cfg["LOG_DIR"], user=g.user,
                           source="file")
    upload_preview.discard(cfg["CACHE_DIR"], session.pop("upload_token", ""))
    if summary["status"] == "failed":
        failed = next(s for s in summary["stages"] if s["status"] == "failed")
        flash(f"The questions could not be added: {failed['message']}", "error")
        return redirect(url_for("pages.import_items"))
    saved = summary["records_out"]
    if saved:
        flash(f"{saved} question{'s' if saved != 1 else ''} added to the bank.", "success")
    if data["from_notes"]:
        flash(f"Your file had no written questions, so NexTest made {len(rows)} from its \"Term: description\" "
              "lines. Each answer is the term from your file. Check them in the review queue before use.", "info")
    return redirect(url_for("pages.import_done", run_id=summary["run_id"]))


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
