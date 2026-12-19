"""Giving a test to students: online answers, scanned answer sheets, results.

Instructor pages need a sign-in. The /take pages are for students and need
only the exam code; they never show the answer key.
"""
from flask import (Blueprint, Response, abort, flash, jsonify, make_response, redirect, render_template,
                   request, session, url_for)
from flask import g

from db import get_db
from models.exceptions import ExamForgeError as AppError, NotFoundError, ValidationError
from security import login_required
from services import answer_sheet, exam_service, follow_up

exams_bp = Blueprint("exams", __name__)
MAX_SCAN_BYTES = 8 * 1024 * 1024


# ---- instructor ---------------------------------------------------------------
@exams_bp.post("/tests/<int:test_id>/exams")
@login_required
def create(test_id):
    try:
        sid = exam_service.create_session(get_db(), test_id, g.user, request.form.get("name"),
                                          request.form.get("minutes", 60), request.form.get("passing_pct", 60))
    except ValidationError as err:
        flash(str(err), "error")
        return redirect(url_for("pages.test_detail", test_id=test_id) + "#give")
    return redirect(url_for("exams.detail", session_id=sid))


@exams_bp.get("/exams/<int:session_id>")
@login_required
def detail(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    data = exam_service.results(conn, exam)
    try:
        pages = len(answer_sheet.build_layout(exam["test"]))
        sheet_error = ""
    except ValidationError as err:
        pages, sheet_error = 0, str(err)
    roster = exam_service.parse_roster(exam["roster"])
    failed = follow_up.failed_students(conn, exam)
    teacher, rem_url = follow_up.teacher_of(conn, exam), _remedial_url(conn, exam)
    letters = []
    for f in failed:
        if f["next_step"] in follow_up.NEXT_STEPS and f["email"] and not f["mailed"] and not f["handled"]:
            mail = follow_up.compose(exam, f, "", rem_url, teacher, live=True)
            letters.append(dict(mail, parts=follow_up.letter_parts(mail["body"]), student=f))
    parent = conn.execute("SELECT id, name FROM exam_sessions WHERE id = ?", (exam["remedial_of"],)).fetchone() \
        if exam["remedial_of"] else None
    return render_template("exams/detail.html", exam=exam, test=exam["test"], data=data, pages=pages,
                           phone_hint=_phone_hint(), practice_n=len(exam_service.practice_scans(conn, session_id)),
                           sheet_error=sheet_error, roster_count=len(roster),
                           failed=failed, follow_open=sum(1 for f in failed if f["status"] == "needs"),
                           remedials=follow_up.remedials(conn, exam), next_steps=follow_up.NEXT_STEPS,
                           weak=follow_up.weak_lessons(conn, [f for f in failed if f["next_step"] == "remedial"]),
                           email_ready=follow_up.email_ready(), default_message=follow_up.DEFAULT_MESSAGE,
                           parent=parent, today=_today(), letters=letters, progress=follow_up.progress(failed), note_templates=follow_up.templates(conn, g.user),
                           take_url=url_for("exams.take_start", code=exam["code"], _external=True),
                           tab=request.args.get("tab", "results"))


@exams_bp.post("/exams/<int:session_id>/settings")
@login_required
def settings(session_id):
    try:
        exam_service.update_session(get_db(), session_id, g.user, request.form)
        message = "Saved."
        if "roster" in request.form:
            # Sheets scanned before the class list was saved get their names and emails now.
            done = exam_service.apply_roster(get_db(), session_id)
            if done["updated"]:
                message = (f"Class list saved. {done['updated']} scanned sheet{'s' if done['updated'] != 1 else ''} "
                           "now show the student's name and email.")
            if done["skipped"]:
                message += (" Not changed (that email is already used by another student here): class no. "
                            + ", ".join(f"{n:02d}" for n in done["skipped"]) + ".")
        flash(message, "success")
    except ValidationError as err:
        flash(str(err), "error")
    return redirect(url_for("exams.detail", session_id=session_id, tab=request.form.get("tab", "results")))


@exams_bp.post("/exams/<int:session_id>/delete")
@login_required
def delete(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    exam_service.delete_session(conn, session_id, g.user)
    flash("The exam and its answers were deleted.", "success")
    return redirect(url_for("pages.test_detail", test_id=exam["test_id"]) + "#give")


@exams_bp.get("/scan")
@login_required
def scan_home():
    """Scan papers: pick the exam, then open the phone scanner. Reachable from the sidebar."""
    return render_template("exams/scan_home.html", exams=exam_service.my_exams(get_db(), g.user))


@exams_bp.get("/exams/<int:session_id>/scanner")
@login_required
def scanner(session_id):
    """Full-screen phone scanner: point the camera at a sheet and it is read and checked by itself."""
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    done = [dict(r) for r in conn.execute(
        """SELECT id, student_name, student_no, set_label, score, total, to_check FROM submissions
           WHERE session_id = ? AND source = 'scan' ORDER BY id DESC LIMIT 50""", (session_id,))]
    return render_template("exams/scanner.html", exam=exam, test=exam["test"], done=done)


def _phone_hint():
    """On localhost a phone cannot follow the QR code; suggest this laptop's Wi-Fi address instead."""
    host = request.host.split(":")[0]
    if host not in ("localhost", "127.0.0.1"):
        return None
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))           # picks the Wi-Fi interface; sends nothing
            ip = sock.getsockname()[0]
    except OSError:
        ip = "your-laptop-ip"
    return f"https://{ip}:5443"


@exams_bp.get("/exams/<int:session_id>/practice")
@login_required
def practice(session_id):
    """A filled answer sheet on the screen: point the phone scanner at it to try scanning without printing."""
    import random
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    labels = [st["label"] for st in exam["test"]["sets"]]
    label = request.args.get("set") if request.args.get("set") in labels else random.choice(labels)
    try:
        seed = int(request.args.get("seed", ""))
    except ValueError:
        seed = random.randint(1, 99999)
    # The class number shaded on the sheet: 99 is "Practice sheet"; a number from the class list
    # makes the scan count as that student, to try the class list and emails without printing.
    roster = sorted(exam_service.parse_roster(exam["roster"]).values(), key=lambda s: s["class_no"])
    try:
        class_no = int(request.args.get("no", answer_sheet.PRACTICE_CLASS_NO))
    except ValueError:
        class_no = answer_sheet.PRACTICE_CLASS_NO
    if not 1 <= class_no <= 99:
        class_no = answer_sheet.PRACTICE_CLASS_NO
    student = next((s for s in roster if s["class_no"] == class_no), None)
    entries = exam_service.set_entries(exam["test"], label)
    given = answer_sheet.practice_answers(entries, seed)
    pages = len(answer_sheet.build_layout(exam["test"]))
    svgs = [answer_sheet.practice_svg(exam["test"], exam, i, label, given, class_no=class_no,
                                     name=student["name"] if student else "Practice sheet") for i in range(pages)]
    right = sum(e["points"] for e in entries if e["item_type"] != "identification"
                and given.get(e["no"]) == (exam_service.right_letter(e) if e["item_type"] == "mcq" else e["answer"]))
    written = [e for e in entries if e["item_type"] == "identification"]
    return render_template("exams/practice.html", exam=exam, test=exam["test"], label=label, labels=labels,
                           seed=seed, svgs=svgs, right=right, total=sum(e["points"] for e in entries),
                           roster=roster, class_no=class_no, student=student,
                           written=len(written), written_points=sum(e["points"] for e in written),
                           practice_n=len(exam_service.practice_scans(conn, session_id)), phone_hint=_phone_hint())


@exams_bp.post("/exams/<int:session_id>/practice/clear")
@login_required
def practice_clear(session_id):
    n = exam_service.clear_practice(get_db(), session_id, g.user)
    flash("Practice results removed." if n else "There were no practice results to remove.", "success")
    return redirect(request.form.get("next") or url_for("exams.detail", session_id=session_id, tab="paper"))


@exams_bp.get("/exams/<int:session_id>/phone-qr.svg")
@login_required
def phone_qr(session_id):
    """QR code of the scan page, so the teacher can open it on a phone and use its camera."""
    import io
    import segno
    exam_service.get_session(get_db(), session_id, g.user)
    url = url_for("exams.scanner", session_id=session_id, _external=True)
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=5, border=2, dark="#0b3d2a")
    return Response(buf.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "private, max-age=300"})


@exams_bp.get("/exams/<int:session_id>/answer-sheet.pdf")
@login_required
def sheet_pdf(session_id):
    exam = exam_service.get_session(get_db(), session_id, g.user)
    try:
        copies = int(request.args.get("copies", 1))
    except ValueError:
        copies = 1
    from services import user_service
    pdf = answer_sheet.render_pdf(exam["test"], exam, copies, user_service.print_info(get_db(), exam["created_by"]))
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": f'inline; filename="answer-sheet-{exam["code"]}.pdf"'})


@exams_bp.post("/exams/<int:session_id>/scan")
@login_required
def scan(session_id):
    """One photo or scanned PDF per request (the page sends them one by one)."""
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify({"error": "Choose a photo or a scanned PDF."}), 400
    data = upload.read(MAX_SCAN_BYTES + 1)
    if len(data) > MAX_SCAN_BYTES:
        return jsonify({"error": "This file is larger than 8 MB."}), 400
    out = []
    try:
        images = answer_sheet.images_from_upload(upload.filename, data)
    except ValidationError as err:
        return jsonify({"error": str(err)}), 400
    for number, img in enumerate(images, start=1):
        label = upload.filename + (f" page {number}" if len(images) > 1 else "")
        read = answer_sheet.read_sheet(img, exam["test"])
        if read.set_label is None and read.session_id is None:
            out.append({"file": label, "ok": False, "error": " ".join(read.problems)})
            continue
        try:
            saved = exam_service.add_scanned(conn, exam, read)
            sub = conn.execute("SELECT set_label, score, total, to_check, student_no FROM submissions WHERE id = ?",
                               (saved["submission_id"],)).fetchone()
            pct = round(100 * sub["score"] / sub["total"], 1) if sub["total"] else 0
            out.append({"file": label, "ok": True, **saved,
                        "set": sub["set_label"], "class_no": sub["student_no"],
                        "score": sub["score"], "total": sub["total"], "pct": pct,
                        "passed": pct >= exam["passing_pct"], "to_check": sub["to_check"],
                        "url": url_for("exams.answers", submission_id=saved["submission_id"])})
        except ValidationError as err:
            out.append({"file": label, "ok": False, "error": str(err)})
    return jsonify({"results": out})


@exams_bp.get("/exams/<int:session_id>/results.csv")
@login_required
def results_csv(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    return Response(exam_service.results_csv(conn, exam), mimetype="text/csv", headers={
        "Content-Disposition": f'attachment; filename="results-{exam["code"]}.csv"'})


@exams_bp.get("/exams/<int:session_id>/download/<kind>")
@login_required
def download(session_id, kind):
    from services import download_service
    if kind not in download_service.KINDS:
        abort(404)
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    data = download_service.build(conn, exam, kind)
    stem, ext = kind.rsplit(".", 1)
    return Response(data, mimetype=download_service.KINDS[kind][1], headers={
        "Content-Disposition": f'attachment; filename="{exam["code"]}-{stem}.{ext}"'})


# ---- after a student fails ----------------------------------------------------------
def _today():
    """Today in the display time zone, for date pickers."""
    from datetime import datetime, timedelta, timezone
    from flask import current_app
    return (datetime.now(timezone.utc) + timedelta(hours=current_app.config.get("DISPLAY_UTC_OFFSET_HOURS", 8))).strftime("%Y-%m-%d")
def _remedial_url(conn, exam):
    """{student email: remedial quiz link}, only for students on that quiz's list."""
    return follow_up.remedial_links(conn, exam, lambda code: url_for("exams.take_start", code=code, _external=True))


@exams_bp.post("/exams/<int:session_id>/emails/preview")
@login_required
def email_preview(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    message = request.form.get("message", "")
    try:
        if "consult_date" in request.form:
            exam.update(exam_service.parse_schedule(request.form))
        mails = follow_up.preview(conn, exam, request.form.getlist("ids"), message, _remedial_url(conn, exam))
    except ValidationError as err:
        flash(str(err), "error")
        back = request.form.get("back")
        if back and back.isdigit():
            return redirect(url_for("exams.answers", submission_id=int(back)) + "#follow")
        return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))
    return render_template("exams/emails.html", exam=exam, mails=mails, message=message,
                           email_ready=follow_up.email_ready())


@exams_bp.post("/exams/<int:session_id>/emails/send")
@login_required
def email_send(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    try:
        if "consult_date" in request.form:      # the schedule picked next to the note is kept for next time
            exam_service.update_session(conn, session_id, g.user, request.form)
            exam = exam_service.get_session(conn, session_id, g.user)
        n = follow_up.send(conn, exam, g.user, request.form.getlist("ids"), request.form.get("message", ""),
                           _remedial_url(conn, exam))
    except ValidationError as err:
        flash(str(err), "error")
        back = request.form.get("back")
        if back and back.isdigit():
            return redirect(url_for("exams.answers", submission_id=int(back)) + "#follow")
        return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))
    def who(key):
        people = n["names"][key]
        return people[0] if len(people) == 1 else ", ".join(people[:-1]) + " and " + people[-1]
    if n["sent"]:
        flash(f"Sent to {who('sent')}. They are now marked as emailed.", "success")
    if n["not_sent"]:
        flash(f"Saved the email{'s' if n['not_sent'] != 1 else ''} for {who('not_sent')}, but not sent: email is not set up "
              "on this server yet. They are marked \"saved, not sent\" so you can send them later.", "warning")
    if n["failed"]:
        flash(f"{n['failed']} email{'s' if n['failed'] != 1 else ''} could not be sent. {n['detail']}", "error")
    if n["no_email"]:
        flash(f"{n['no_email']} student{'s have' if n['no_email'] != 1 else ' has'} no email address. "
              "Add it on their answers page.", "warning")
    back = request.form.get("back")
    if back and back.isdigit():
        return redirect(url_for("exams.answers", submission_id=int(back)) + "#follow")
    return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))


@exams_bp.post("/email-notes")
@login_required
def save_note():
    try:
        follow_up.save_template(get_db(), g.user, request.form.get("name"), request.form.get("body"))
    except ValidationError as err:
        return jsonify({"error": str(err)}), 400
    return jsonify({"templates": follow_up.templates(get_db(), g.user)})


@exams_bp.post("/email-notes/<int:template_id>/delete")
@login_required
def delete_note(template_id):
    follow_up.delete_template(get_db(), g.user, template_id)
    return jsonify({"templates": follow_up.templates(get_db(), g.user)})


@exams_bp.post("/exams/<int:session_id>/next-steps")
@login_required
def next_steps(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    choices = {}
    for key, value in request.form.items():
        if key.startswith("step_") and key[5:].isdigit():
            choices[int(key[5:])] = value
    follow_up.set_next_steps(conn, exam, g.user, choices)
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify({"ok": True})
    back = request.form.get("back")
    flash("Saved." if back else "Saved what to do for each student.", "success")
    if back and back.isdigit():
        return redirect(url_for("exams.answers", submission_id=int(back)) + "#follow")
    return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))


@exams_bp.post("/exams/<int:session_id>/next-steps/suggest")
@login_required
def suggest_steps(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    try:
        counts = follow_up.suggest_steps(conn, exam, g.user, request.form)
    except ValidationError as err:
        flash(str(err), "error")
    else:
        done = [f"{follow_up.NEXT_STEPS[k]} for {n} student{'s' if n != 1 else ''}" for k, n in counts.items() if n]
        flash(("Filled in: " + ", ".join(done) + ". Check the table, then send the letters.") if done
              else "No student was changed. Tick \"Also change students I already chose\" to redo them.",
              "success" if done else "warning")
    return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))


@exams_bp.post("/exams/<int:session_id>/remedial")
@login_required
def remedial(session_id):
    conn = get_db()
    exam = exam_service.get_session(conn, session_id, g.user)
    try:
        sid, reused = follow_up.make_remedial(conn, exam, g.user, request.form)
    except ValidationError as err:
        flash(str(err), "error")
        back = request.form.get("back")
        if back and back.isdigit():
            return redirect(url_for("exams.answers", submission_id=int(back)) + "#follow")
        return redirect(url_for("exams.detail", session_id=session_id, tab="follow"))
    flash("Remedial quiz made and opened for online answers. Copy the link below, or print its answer sheet.",
          "success")
    if reused:
        flash("The bank did not have enough other questions on these lessons, so some questions from the "
              "first exam are in it. Add more questions to these lessons for a fairer remedial quiz.", "warning")
    return redirect(url_for("exams.detail", session_id=sid, tab="online"))


@exams_bp.post("/exams/answers/<int:submission_id>/follow-up")
@login_required
def set_follow_up(submission_id):
    try:
        follow_up.set_status(get_db(), submission_id, g.user, request.form.get("status", ""),
                             request.form.get("note", ""))
        flash("Follow-up saved.", "success")
    except ValidationError as err:
        flash(str(err), "error")
    if request.form.get("back") == "follow":
        sub = exam_service.get_submission(get_db(), submission_id)
        return redirect(url_for("exams.detail", session_id=sub["session_id"], tab="follow") + "#remedial")
    return redirect(url_for("exams.answers", submission_id=submission_id) + "#follow")


@exams_bp.get("/exams/answers/<int:submission_id>")
@login_required
def answers(submission_id):
    conn = get_db()
    data = exam_service.submission_detail(conn, submission_id, g.user)
    sub, exam = data["submission"], data["session"]
    pct = round(100 * sub["score"] / sub["total"], 1) if sub["total"] else 0
    mails = [dict(r) for r in conn.execute(
        "SELECT status, detail, created_at, to_email FROM email_log WHERE submission_id = ? ORDER BY id DESC",
        (submission_id,))]
    follow = follow_up.status_for(conn, exam, submission_id)
    draft = None
    if follow and sub["email"]:
        mail = follow_up.compose(exam, follow, "", _remedial_url(conn, exam), follow_up.teacher_of(conn, exam), live=True)
        draft = dict(mail, parts=follow_up.letter_parts(mail["body"]), student=follow)
    # Previous / next student: through the failed students when this one failed, else through everyone.
    order = [f["id"] for f in follow_up.failed_students(conn, exam)] if follow else \
        [r["id"] for r in conn.execute("SELECT id FROM submissions WHERE session_id = ? AND submitted_at IS NOT NULL "
                                       "ORDER BY student_name COLLATE NOCASE", (exam["id"],))]
    at = order.index(submission_id) if submission_id in order else -1
    nav = {"prev": order[at - 1] if at > 0 else None, "next": order[at + 1] if 0 <= at < len(order) - 1 else None,
           "at": at + 1, "total": len(order), "failed": bool(follow)}
    return render_template("exams/answers.html", data=data, sub=sub, exam=exam, pct=pct, draft=draft, nav=nav,
                           events=follow_up.history(conn, exam, sub, follow) if follow else [],
                           note_templates=follow_up.templates(conn, g.user), today=_today(),
                           passed=pct >= exam["passing_pct"],
                           weak=exam_service.failed_lessons(conn, submission_id),
                           follow=follow, mails=mails, email_ready=follow_up.email_ready(),
                           statuses=follow_up.STATUSES, default_message=follow_up.DEFAULT_MESSAGE,
                           next_steps=follow_up.NEXT_STEPS)


@exams_bp.post("/exams/answers/<int:submission_id>/mark")
@login_required
def mark(submission_id):
    conn = get_db()
    try:
        if "given" in request.form:
            exam_service.change_answer(conn, int(request.form["answer_id"]), g.user, request.form["given"])
        else:
            exam_service.mark_answer(conn, int(request.form["answer_id"]), g.user, request.form.get("correct"))
    except (ValueError, KeyError):
        abort(400)
    if request.headers.get("X-Requested-With") == "fetch":
        sub = exam_service.get_submission(conn, submission_id)
        return jsonify({"score": sub["score"], "total": sub["total"], "to_check": sub["to_check"]})
    return redirect(url_for("exams.answers", submission_id=submission_id) + f"#a{request.form.get('no', '')}")


@exams_bp.post("/exams/answers/<int:submission_id>/student")
@login_required
def rename(submission_id):
    try:
        exam_service.rename_submission(get_db(), submission_id, g.user,
                                       request.form.get("student_name"), request.form.get("email"))
        flash("Saved.", "success")
    except ValidationError as err:
        flash(str(err), "error")
    return redirect(url_for("exams.answers", submission_id=submission_id))


@exams_bp.post("/exams/answers/<int:submission_id>/delete")
@login_required
def delete_answers(submission_id):
    session_id = exam_service.delete_submission(get_db(), submission_id, g.user)
    flash("That student's answers were deleted.", "success")
    return redirect(url_for("exams.detail", session_id=session_id))


@exams_bp.get("/exams/answer-image/<int:answer_id>.png")
@login_required
def answer_image(answer_id):
    conn = get_db()
    row = conn.execute(
        """SELECT a.image, b.session_id FROM answers a JOIN submissions b ON b.id = a.submission_id
           WHERE a.id = ?""", (answer_id,)).fetchone()
    if row is None or row["image"] is None:
        abort(404)
    exam_service.get_session(conn, row["session_id"], g.user)
    return Response(row["image"], mimetype="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---- students -------------------------------------------------------------------
def _taking():
    return session.setdefault("taking", {})


@exams_bp.route("/take", methods=["GET", "POST"])
def take():
    if request.method == "POST":
        code = (request.form.get("code") or "").strip().upper().replace("-", "").replace(" ", "")
        return redirect(url_for("exams.take_start", code=code))
    return render_template("take/code.html", error=None)


@exams_bp.route("/take/<code>", methods=["GET", "POST"])
def take_start(code):
    conn = get_db()
    try:
        exam = exam_service.session_by_code(conn, code)
    except NotFoundError as err:
        return render_template("take/code.html", error=str(err)), 404
    form, error = request.form, None
    if request.method == "POST":
        try:
            sid = exam_service.start_online(conn, exam, form.get("name"), form.get("email"),
                                            form.get("student_no"), form.get("section"))
            _taking()[exam["code"]] = sid
            session.modified = True
            return redirect(url_for("exams.take_exam", code=exam["code"]))
        except ValidationError as err:
            error = str(err)
    return render_template("take/start.html", exam=exam, form=form, error=error)


def _my_submission(conn, exam):
    sid = _taking().get(exam["code"])
    if not sid:
        return None
    try:
        sub = exam_service.get_submission(conn, sid)
    except NotFoundError:
        return None
    return sub if sub["session_id"] == exam["id"] else None


@exams_bp.route("/take/<code>/exam", methods=["GET", "POST"])
def take_exam(code):
    conn = get_db()
    try:
        exam = exam_service.session_by_code(conn, code)
    except NotFoundError as err:
        return render_template("take/code.html", error=str(err)), 404
    sub = _my_submission(conn, exam)
    if sub is None:
        return redirect(url_for("exams.take_start", code=exam["code"]))
    if sub["submitted_at"]:
        return redirect(url_for("exams.take_done", code=exam["code"]))
    if request.method == "POST":
        try:
            exam_service.submit_online(conn, exam, sub["id"], request.form)
        except exam_service.BlankAnswersError as err:
            flash(str(err), "error")           # back to the exam; the answers are still kept in the browser
            return redirect(url_for("exams.take_exam", code=exam["code"]))
        except AppError as err:
            flash(str(err), "error")
        return redirect(url_for("exams.take_done", code=exam["code"]))
    # Closing the exam stops new students only; a student who already started can finish.
    from services.test_service import group_parts
    entries = [{k: v for k, v in e.items() if k != "answer"}
               for e in exam_service.set_entries(exam["test"], sub["set_label"])]
    ends = exam_service.deadline(exam, sub)
    page = make_response(render_template("take/exam.html", exam=exam, sub=sub, parts=group_parts(entries),
                                         ends_at=ends.strftime("%Y-%m-%dT%H:%M:%SZ")))
    # Never keep this page in the browser's history cache: after submitting, the Back button
    # must ask the server again (which sends the student to the done page), not show the old form.
    page.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return page


@exams_bp.get("/take/<code>/alive")
def take_alive(code):
    """The exam page calls this every few minutes. It keeps a sleeping free server awake
    while students answer, and tells the page if the exam or the student's start is gone
    (for example after the server restarted), so the student knows to tell the instructor."""
    conn = get_db()
    try:
        exam = exam_service.session_by_code(conn, code)
    except NotFoundError:
        return jsonify({"ok": False, "reason": "exam"}), 404
    sub = _my_submission(conn, exam)
    if sub is None:
        return jsonify({"ok": False, "reason": "start"}), 409
    return jsonify({"ok": True, "submitted": bool(sub["submitted_at"])})


@exams_bp.get("/take/<code>/done")
def take_done(code):
    conn = get_db()
    try:
        exam = exam_service.session_by_code(conn, code)
    except NotFoundError as err:
        return render_template("take/code.html", error=str(err)), 404
    sub = _my_submission(conn, exam)
    if sub is None or not sub["submitted_at"]:
        return redirect(url_for("exams.take_start", code=exam["code"]))
    pct = round(100 * sub["score"] / sub["total"], 1) if sub["total"] else 0
    return render_template("take/done.html", exam=exam, sub=sub, pct=pct)
