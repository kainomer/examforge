"""What happens after a student fails: result email, remedial quiz and follow-up status.

Emails go out only after the instructor has seen them (preview first), and they
never contain the questions or the answer key, so the test stays safe to reuse.
"""
import math
from datetime import datetime, timedelta

import requests
from flask import current_app

from models.exceptions import ExamForgeError, ValidationError
from services import exam_service, quick_test

STATUSES = {"consulted": "Consulted", "settled": "Settled"}   # set by the instructor
# Nothing happens to a failed student until the instructor picks one of these for them.
NEXT_STEPS = {"email": "Email only", "consult": "Talk with them", "remedial": "Remedial quiz"}
WAITING = {"email": "To email", "consult": "To talk with", "remedial": "To give a remedial quiz"}
# Ready-made notes; instructors can save their own next to these.
PRESETS = [
    ("Review and consultation", "Please review the lessons above. You may see me during consultation hours "
                                "if you have questions before the remedial quiz."),
    ("Remedial quiz", "You can take a short remedial quiz on the lessons above. Use the link below and the same "
                      "email address you used in the exam. Review the lessons first."),
    ("Encouragement", "One exam does not define you. Look at the lessons above, ask me about anything that is "
                      "unclear, and I am sure you will do better next time."),
    ("Please see me", "Please see me during consultation hours so we can talk about your result and a plan "
                      "to catch up."),
]
DEFAULT_MESSAGE = ("Please review the lessons above before our next assessment. "
                   "I know you can do better, and I am here to help.")


# ---- sending ----------------------------------------------------------------

def mail_service() -> str:
    """Which email service is set up: mailjet, brevo, or an empty string for none."""
    cfg = current_app.config
    if not cfg.get("MAIL_FROM"):
        return ""
    if cfg.get("MAILJET_API_KEY") and cfg.get("MAILJET_SECRET_KEY"):
        return "mailjet"
    return "brevo" if cfg.get("BREVO_API_KEY") else ""


def email_ready() -> bool:
    return bool(mail_service())


def _send_mailjet(cfg, to, subject, text, reply_to):
    message = {"From": {"Email": cfg["MAIL_FROM"], "Name": cfg.get("MAIL_FROM_NAME") or "NexTest"},
               "To": [{"Email": to}], "Subject": subject, "TextPart": text}
    if reply_to:
        message["ReplyTo"] = {"Email": reply_to}           # replies go to the instructor
    res = requests.post("https://api.mailjet.com/v3.1/send",
                        auth=(cfg["MAILJET_API_KEY"], cfg["MAILJET_SECRET_KEY"]),
                        json={"Messages": [message]}, timeout=cfg.get("HTTP_TIMEOUT", 6))
    if res.status_code >= 300:
        if res.status_code == 401:
            return "failed", "The email service refused the keys (401). Check MAILJET_API_KEY and MAILJET_SECRET_KEY."
        try:
            why = res.json()["Messages"][0]["Errors"][0]["ErrorMessage"]
        except (ValueError, KeyError, IndexError, TypeError):
            why = ""
        return "failed", f"The email service refused it ({res.status_code}){': ' + why if why else '.'}"
    return "sent", ""


def send_email(to: str, subject: str, text: str, reply_to: str = "") -> tuple:
    """Send one plain-text email. Returns (status, detail); status is sent, not_sent or failed."""
    service = mail_service()
    if not service:
        return "not_sent", "Email is not set up on this server, so it was not sent."
    cfg = current_app.config
    if service == "mailjet":
        try:
            return _send_mailjet(cfg, to, subject, text, reply_to)
        except requests.RequestException:
            return "failed", "Could not reach the email service."
    try:
        res = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": cfg["BREVO_API_KEY"], "accept": "application/json"},
            json={"sender": {"email": cfg["MAIL_FROM"], "name": cfg.get("MAIL_FROM_NAME") or "NexTest"},
                  "to": [{"email": to}], "subject": subject, "textContent": text,
                  **({"replyTo": {"email": reply_to}} if reply_to else {})},   # replies go to the instructor
            timeout=cfg.get("HTTP_TIMEOUT", 6))
    except requests.RequestException:
        return "failed", "Could not reach the email service."
    if res.status_code >= 300:
        return "failed", f"The email service refused it ({res.status_code})."
    return "sent", ""


# ---- remedial quizzes ---------------------------------------------------------

def remedials(conn, exam: dict) -> list:
    return [dict(r) for r in conn.execute(
        """SELECT s.*, COUNT(b.id) AS taken FROM exam_sessions s
           LEFT JOIN submissions b ON b.session_id = s.id AND b.submitted_at IS NOT NULL
           WHERE s.remedial_of = ? GROUP BY s.id ORDER BY s.id DESC""", (exam["id"],))]


def _remedial_results(conn, exam: dict) -> dict:
    """Best remedial result per student, by email (or name when there is no email)."""
    best = {}
    for r in conn.execute(
            """SELECT b.student_name, b.email, b.score, b.total, s.passing_pct FROM submissions b
               JOIN exam_sessions s ON s.id = b.session_id
               WHERE s.remedial_of = ? AND b.submitted_at IS NOT NULL""", (exam["id"],)):
        pct = round(100 * r["score"] / r["total"], 1) if r["total"] else 0
        for key in filter(None, [(r["email"] or "").lower(), "name:" + r["student_name"].strip().lower()]):
            if key not in best or pct > best[key]["pct"]:
                best[key] = {"pct": pct, "passed": pct >= r["passing_pct"]}
    return best


def weak_lessons(conn, failed: list, limit=5) -> list:
    """Lessons the failed students missed the most, together."""
    total = {}
    for f in failed:
        for lesson in f["lessons"]:
            t = total.setdefault(lesson["topic_id"], {"topic_id": lesson["topic_id"], "topic": lesson["topic"],
                                                     "wrong": 0, "students": 0})
            t["wrong"] += lesson["wrong"]
            t["students"] += 1
    return sorted([t for t in total.values() if t["topic_id"]], key=lambda t: (-t["students"], -t["wrong"]))[:limit]


def make_remedial(conn, exam: dict, user, form) -> int:
    """A short quiz on the weakest lessons, with other questions, given as a new exam."""
    failed = [f for f in failed_students(conn, exam) if f["next_step"] == "remedial"]
    if not failed:
        raise ValidationError("Choose \"Remedial quiz\" for at least one student in the table first.")
    lessons = weak_lessons(conn, failed)
    chosen = [int(t) for t in form.getlist("topic_ids") if str(t).isdigit()] or [t["topic_id"] for t in lessons]
    items = exam_service._whole(form.get("items") or 10, 5, 50, "Number of questions")
    minutes = exam_service._whole(form.get("minutes") or 30, 5, 300, "Time limit")
    in_exam = {e["item_id"] for st in exam["test"]["sets"] for e in st["items"]}
    test, reused, last_error = None, False, None
    # Best: questions not in the exam and not used lately. Then: not in the exam. Last: any approved question.
    for avoid, days in ((in_exam, 30), (in_exam, 0), (set(), 0)):
        for mix in ("balanced", "easier", "average", "harder"):
            try:
                test = quick_test.generate(conn, {"topic_ids": chosen, "total_items": items, "mix": mix}, user,
                                           title=f"Remedial: {exam['name']}"[:120], num_sets=1,
                                           exclude_days=days, avoid_ids=avoid)
                break
            except ExamForgeError as err:
                last_error = err
        if test:
            reused = not avoid
            break
    if test is None:
        raise ValidationError("Not enough approved questions in these lessons for a remedial quiz of "
                              f"{items} questions. Choose fewer questions or more lessons. ({last_error})")
    sid = exam_service.create_session(conn, test.id, user, name=f"Remedial: {exam['name']}"[:80],
                                      minutes=minutes, passing_pct=exam["passing_pct"])
    # Only the chosen students may answer it: their names and emails become its class list.
    roster = "\n".join(f"{n}, {f['student_name'].replace(',', ' ')}, {f['email'] or ''}".rstrip(", ")
                       for n, f in enumerate(failed, 1))
    conn.execute("UPDATE exam_sessions SET remedial_of = ?, online_open = 1, opened_at = datetime('now'), roster = ? WHERE id = ?",
                 (exam["id"], roster, sid))
    conn.commit()
    return sid, reused


# ---- who needs follow-up --------------------------------------------------------

def _offset_hours() -> int:
    try:
        return current_app.config.get("DISPLAY_UTC_OFFSET_HOURS", 8)
    except RuntimeError:                      # called outside a request, e.g. from a script
        return 8


def _short_when(value) -> str:
    try:
        moment = datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S") + timedelta(hours=_offset_hours())
    except (TypeError, ValueError):
        return ""
    return f"{moment:%b} {moment.day}"


def _status(sub: dict, emailed, remedial) -> tuple:
    """(key, words) for the follow-up column, most advanced step first."""
    if remedial and remedial["passed"]:
        return "passed_remedial", f"Passed the remedial: {sub['pct']}% \u2192 {remedial['pct']}%"
    if remedial:
        return "failed_remedial", f"Remedial still below: {sub['pct']}% \u2192 {remedial['pct']}%"
    if sub["follow_up"] in STATUSES:
        return sub["follow_up"], STATUSES[sub["follow_up"]]
    mail = sub.get("_mail")
    if mail and mail["status"] in ("sent", "not_sent"):
        when = _short_when(mail["created_at"])
        if mail["status"] == "not_sent":
            return "saved", f"Email saved {when}, not sent yet"
        words = {"consult": "Invited to talk", "remedial": "Sent the quiz link"}.get(sub["next_step"], "Emailed")
        return "emailed", f"{words} {when}"
    if sub["next_step"] in WAITING:
        return "chosen", WAITING[sub["next_step"]]
    return "needs", "Not decided yet"


def failed_students(conn, exam: dict) -> list:
    data = exam_service.results(conn, exam)
    mails = {}
    for r in conn.execute("""SELECT submission_id, status, created_at FROM email_log
                             WHERE session_id = ? ORDER BY id""", (exam["id"],)):
        mails[r["submission_id"]] = dict(r)          # keeps the latest
    rem = _remedial_results(conn, exam)
    out = []
    for s in data["submissions"]:
        if not s["submitted_at"] or s["passed"]:
            continue
        mail = mails.get(s["id"])
        emailed = mail if mail and mail["status"] == "sent" else None
        remedial = rem.get((s["email"] or "").lower()) or rem.get("name:" + s["student_name"].strip().lower())
        key, words = _status(dict(s, _mail=mail), emailed, remedial)
        mailed = bool(mail and mail["status"] in ("sent", "not_sent"))
        # Emailing finishes "Email only". Talk and remedial still wait for the meeting or the quiz.
        handled = key not in ("needs", "chosen", "saved") and not (key == "emailed" and s["next_step"] in ("consult", "remedial"))
        out.append(dict(s, lessons=exam_service.failed_lessons(conn, s["id"]),
                        all_lessons=exam_service.failed_lessons(conn, s["id"], limit=None),
                        types=exam_service.type_breakdown(conn, s["id"]), last_mail=mail,
                        status=key, status_words=words, remedial=remedial, mailed=mailed,
                        handled=handled))
    return out


def progress(failed: list) -> dict:
    done = sum(1 for f in failed if f["handled"])
    return {"done": done, "total": len(failed), "pct": round(100 * done / len(failed)) if failed else 0}


def history(conn, exam: dict, sub: dict, follow: dict) -> list:
    """What has happened for one failed student, oldest first."""
    events = [{"at": sub["submitted_at"], "text": f"Took the exam: {follow['pct']}%", "tone": "red"}]
    if sub.get("next_step") and sub.get("next_step_at"):
        events.append({"at": sub["next_step_at"], "text": f"You chose: {NEXT_STEPS[sub['next_step']]}", "tone": "muted"})
    for m in conn.execute("SELECT status, created_at FROM email_log WHERE submission_id = ? ORDER BY id", (sub["id"],)):
        events.append({"at": m["created_at"], "tone": "green" if m["status"] == "sent" else "amber",
                       "text": {"sent": "Result emailed", "not_sent": "Email saved, not sent",
                                "failed": "Email could not be sent"}[m["status"]]})
    if sub.get("follow_up") in STATUSES and sub.get("follow_up_at"):
        events.append({"at": sub["follow_up_at"], "text": STATUSES[sub["follow_up"]], "tone": "green"})
    for r in conn.execute(
            """SELECT b.submitted_at, b.score, b.total, s.passing_pct FROM submissions b
               JOIN exam_sessions s ON s.id = b.session_id
               WHERE s.remedial_of = ? AND b.submitted_at IS NOT NULL
                 AND (lower(b.email) = lower(?) OR lower(trim(b.student_name)) = lower(trim(?)))""",
            (exam["id"], sub["email"] or "-", sub["student_name"])):
        pct = round(100 * r["score"] / r["total"], 1) if r["total"] else 0
        events.append({"at": r["submitted_at"], "tone": "green" if pct >= r["passing_pct"] else "amber",
                       "text": f"Remedial quiz: {pct}% ({'passed' if pct >= r['passing_pct'] else 'still below'})"})
    return sorted(events, key=lambda e: e["at"] or "")


def needing_follow_up(conn, user) -> list:
    """Exams of this instructor with failed students nobody has decided on yet."""
    out = []
    for r in conn.execute("""SELECT id FROM exam_sessions WHERE created_by = ? ORDER BY id DESC""", (user.id,)):
        exam = exam_service.get_session(conn, r["id"])
        failed = failed_students(conn, exam)
        waiting = [f for f in failed if not f["handled"]]
        if waiting:
            out.append({"id": exam["id"], "name": exam["name"], "waiting": len(waiting), "failed": len(failed),
                        "names": [f["student_name"] for f in waiting[:3]]})
    return out


# ---- saved notes ----------------------------------------------------------------

def templates(conn, user) -> list:
    own = [dict(r) for r in conn.execute(
        "SELECT id, name, body FROM email_templates WHERE owner_id = ? ORDER BY name COLLATE NOCASE", (user.id,))]
    return [{"id": None, "name": n, "body": b} for n, b in PRESETS] + own


def save_template(conn, user, name: str, body: str) -> None:
    name, body = (name or "").strip()[:60], (body or "").strip()[:2000]
    if not name or not body:
        raise ValidationError("Give the note a name and write the note first.")
    conn.execute("""INSERT INTO email_templates (owner_id, name, body) VALUES (?, ?, ?)
                    ON CONFLICT(owner_id, name) DO UPDATE SET body = excluded.body""", (user.id, name, body))
    conn.commit()


def delete_template(conn, user, template_id: int) -> None:
    conn.execute("DELETE FROM email_templates WHERE id = ? AND owner_id = ?", (template_id, user.id))
    conn.commit()


def status_for(conn, exam: dict, submission_id: int):
    return next((f for f in failed_students(conn, exam) if f["id"] == submission_id), None)


def set_next_steps(conn, exam: dict, user, choices: dict) -> int:
    """choices: {submission_id: step}. Only failed students of this exam are changed."""
    ids = {f["id"] for f in failed_students(conn, exam)}
    changed = 0
    for sid, step in choices.items():
        if sid in ids and (step in NEXT_STEPS or step == ""):
            changed += conn.execute("""UPDATE submissions SET next_step = ?, next_step_at = datetime('now')
                                       WHERE id = ? AND next_step != ?""", (step, sid, step)).rowcount
    conn.commit()
    return changed


def _pct_field(form, key, default):
    try:
        value = float(form.get(key, default))
    except (TypeError, ValueError):
        raise ValidationError("Type a number for the score limits.")
    if not 0 <= value <= 100:
        raise ValidationError("Score limits must be from 0 to 100.")
    return value


def suggest_steps(conn, exam: dict, user, form) -> dict:
    """Fill in what to do for each failed student from score rules:
    score >= high -> step_high, score >= low -> step_mid, below low -> step_low.
    Students already chosen keep their step unless 'overwrite' is ticked."""
    high, low = _pct_field(form, "high", 50), _pct_field(form, "low", 25)
    if low > high:
        raise ValidationError("The lower limit must not be above the upper limit.")
    steps = {band: form.get(f"step_{band}", "") for band in ("high", "mid", "low")}
    if any(v not in NEXT_STEPS for v in steps.values()):
        raise ValidationError("Choose what to do for each score range.")
    overwrite = form.get("overwrite") == "1"
    counts = {k: 0 for k in NEXT_STEPS}
    choices = {}
    for f in failed_students(conn, exam):
        if f["handled"] or (f["next_step"] and not overwrite):
            continue
        band = "high" if f["pct"] >= high else ("mid" if f["pct"] >= low else "low")
        choices[f["id"]] = steps[band]
        counts[steps[band]] += 1
    set_next_steps(conn, exam, user, choices)
    return counts


def remedial_links(conn, exam: dict, make_url) -> dict:
    """{student email: link} for open remedial quizzes, only for students on that quiz's list."""
    links = {}
    for r in remedials(conn, exam):                       # newest first
        if not r["online_open"]:
            continue
        for entry in exam_service.parse_roster(r["roster"] or "").values():
            if entry["email"]:
                links.setdefault(entry["email"], make_url(r["code"]))
    return links


def set_status(conn, submission_id: int, user, status: str, note: str) -> None:
    exam_service.submission_detail(conn, submission_id, user)          # checks permission
    if status not in STATUSES and status != "":
        raise ValidationError("Choose a follow-up step.")
    conn.execute("""UPDATE submissions SET follow_up = ?, follow_up_note = ?, follow_up_at = datetime('now')
                    WHERE id = ?""", (status, (note or "").strip()[:500], submission_id))
    conn.commit()


# ---- the email itself --------------------------------------------------------------

ROLE_WORDS = {"instructor": "Instructor", "chair": "Program Chair"}
NOTE, WHEN = "\x00NOTE\x00", "\x00WHEN\x00"      # spots the page fills in as the instructor types


def teacher_of(conn, exam: dict) -> dict:
    row = conn.execute("SELECT full_name, email, role, department FROM users WHERE id = ?",
                       (exam["created_by"],)).fetchone()
    return dict(row) if row else {"full_name": "Your instructor", "email": "", "role": "", "department": ""}


def _taken_on(value) -> str:
    try:
        moment = datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S") + timedelta(
            hours=current_app.config.get("DISPLAY_UTC_OFFSET_HOURS", 8))
    except (TypeError, ValueError):
        return ""
    return f"{moment:%B} {moment.day}, {moment.year}"


def compose(exam: dict, student: dict, message: str, take_url: str = "", teacher=None, live=False) -> dict:
    """The result letter for one student. With live=True the note and schedule are left as spots
    (NOTE, WHEN) so the page can show the instructor's typing in place."""
    teacher = teacher or {"full_name": "Your instructor", "role": "", "department": ""}
    total, score = student["total"] or 0, student["score"] or 0
    need = math.ceil(exam["passing_pct"] * total / 100 - 1e-9)
    short = max(0, need - score)
    taken = _taken_on(student.get("submitted_at"))
    lessons = student.get("all_lessons") or []
    strong = [l for l in lessons if l["n"] and (l["n"] - l["wrong"]) / l["n"] >= 0.75]
    weak_type = next((t for t in student.get("types", []) if t["wrong"]), None)

    lines = [f"Dear {student['student_name']},", "",
             f"I am writing to you about your result in {exam['name']}{' on ' + taken if taken else ''}. "
             "You did not reach the passing score this time, and I would like to help you catch up "
             "before the next assessment. This email is only for you.", "",
             "YOUR RESULT",
             f"  Score: {_num(score)} / {_num(total)} ({student['pct']}%)",
             f"  Passing score: {exam['passing_pct']}% ({_num(need)} of {_num(total)} points)"]
    if short:
        lines.append(f"  You needed {_num(short)} more point{'s' if short != 1 else ''} to pass.")
    if strong:
        lines += ["", "WHAT YOU DID WELL"]
        lines += [f"  - {l['topic']} ({l['n'] - l['wrong']} of {l['n']} right)" for l in strong[:3]]
    if student["lessons"] or weak_type:
        lines += ["", "WHAT TO REVIEW"]
        lines += [f"  - {l['topic']} ({l['wrong']} of {l['n']} wrong)" for l in student["lessons"]]
        if weak_type:
            lines.append(f"  Kind of question to practice: {weak_type['type']} ({weak_type['wrong']} of {weak_type['n']} wrong)")
    step = student.get("next_step") or "email"
    if isinstance(take_url, dict):                         # links per student email
        take_url = take_url.get((student.get("email") or "").lower(), "")
    if step == "consult":
        lines += ["", "LET'S TALK",
                  "I would like to meet with you to go over the lessons above and answer your questions."]
        if not live and not exam.get("consult_when"):
            lines.append("Please reply with a day and time that works for you this week.")
    if live:
        lines += ["", "WHAT TO DO NEXT", NOTE + WHEN]
    else:
        if message.strip():
            lines += ["", "WHAT TO DO NEXT", message.strip()]
        if exam.get("consult_when"):
            lines += ["", "CONSULTATION", f"  {exam['consult_when']}"]
    if step == "remedial":
        if take_url:
            lines += ["", "REMEDIAL QUIZ", "I made a short quiz on these lessons so you can show what you have learned.",
                      f"  {take_url}", "  Start it with the same email address you used in the exam."]
        else:
            lines += ["", "REMEDIAL QUIZ", "I will give you a short quiz on these lessons. I will send you the link soon."]
    lines += ["", "If you have questions, reply to this email or see me during consultation.", "",
              "Respectfully,", teacher["full_name"]]
    title = ", ".join(filter(None, [ROLE_WORDS.get(teacher.get("role"), ""), teacher.get("department", "")]))
    if title:
        lines.append(title)
    subject = (exam.get("test") or {}).get("subject")
    if subject:
        lines.append(subject)
    lines += ["", "--", "Sent through NexTest. The test questions and answer key are not included."]
    return {"to": student["email"], "subject": f"Your result in {exam['name']} and how to catch up",
            "body": "\n".join(lines), "reply_to": teacher.get("email", "")}


def letter_parts(body: str) -> list:
    """Split a live letter into ("text"|"note"|"when", text) pieces for the page."""
    parts = []
    for i, chunk in enumerate(body.split(NOTE)):
        if i:
            parts.append(("note", ""))
        pre, sep, post = chunk.partition(WHEN)
        parts.append(("text", pre))
        if sep:
            parts.append(("when", ""))
            parts.append(("text", post))
    return parts


def _num(value) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def preview(conn, exam: dict, ids: list, message: str, take_url: str = "") -> list:
    wanted = {int(i) for i in ids if str(i).isdigit()}
    picked = [f for f in failed_students(conn, exam) if f["id"] in wanted]
    if not picked:
        raise ValidationError("Choose at least one student.")
    teacher = teacher_of(conn, exam)
    return [dict(compose(exam, f, message, take_url, teacher), student=f) for f in picked]


def send(conn, exam: dict, user, ids: list, message: str, take_url: str = "") -> dict:
    message = (message or "").strip()[:2000]
    conn.execute("UPDATE exam_sessions SET message = ? WHERE id = ?", (message, exam["id"]))
    counts = {"sent": 0, "not_sent": 0, "failed": 0, "no_email": 0}
    names = {k: [] for k in counts}
    detail = ""
    for mail in preview(conn, exam, ids, message, take_url):
        if not mail["to"]:
            counts["no_email"] += 1
            names["no_email"].append(mail["student"]["student_name"])
            continue
        status, detail = send_email(mail["to"], mail["subject"], mail["body"], mail.get("reply_to", ""))
        counts[status] += 1
        names[status].append(mail["student"]["student_name"])
        conn.execute("""INSERT INTO email_log (session_id, submission_id, to_email, subject, body, status, detail, sent_by)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                     (exam["id"], mail["student"]["id"], mail["to"], mail["subject"], mail["body"],
                      status, detail, user.id))
    conn.commit()
    counts["detail"] = detail
    counts["names"] = names
    return counts
