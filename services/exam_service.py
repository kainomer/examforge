"""Giving a generated test to students and checking their answers.

An exam session is one sitting of a test. Students answer it online with the
session code, or on the printed bubble sheet that is scanned afterwards. Both
end up as the same rows (submissions and answers), so the results and the
item analysis do not care how a student answered.
"""
import difflib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from models.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from services import test_service

CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O or 1/I/L to mix up
LETTERS = "ABCDEF"
LATE_GRACE = timedelta(minutes=2)
TIME_UP_SLACK = timedelta(seconds=20)    # the browser clock may be a little ahead of the server


class BlankAnswersError(ValidationError):
    def __init__(self, numbers):
        self.numbers = numbers
        shown = ", ".join(map(str, numbers[:15])) + ("..." if len(numbers) > 15 else "")
        super().__init__(f"Answer every question before you submit. Still blank: {shown}.")


# ---- sessions -------------------------------------------------------------
def _new_code(conn) -> str:
    while True:
        code = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
        if not conn.execute("SELECT 1 FROM exam_sessions WHERE code = ?", (code,)).fetchone():
            return code


def _whole(value, low, high, label):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} must be a whole number.") from None
    if not low <= number <= high:
        raise ValidationError(f"{label} must be from {low} to {high}.")
    return number


def create_session(conn, test_id: int, user, name="", minutes=60, passing_pct=60) -> int:
    test = test_service.get_test(conn, test_id, user)
    name = (name or "").strip()[:80] or f"{test['title']} - {datetime.now():%b %d}"
    cur = conn.execute(
        """INSERT INTO exam_sessions (test_id, code, name, minutes, passing_pct, created_by)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (test_id, _new_code(conn), name, _whole(minutes, 5, 300, "Time limit"),
         _whole(passing_pct, 1, 100, "Passing score"), user.id))
    conn.commit()
    return cur.lastrowid


def get_session(conn, session_id: int, user=None) -> dict:
    row = conn.execute("SELECT * FROM exam_sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise NotFoundError("Exam not found.")
    session = dict(row)
    session["test"] = test_service.get_test(conn, session["test_id"], user)   # checks who may open it
    return session


def session_by_code(conn, code: str) -> dict:
    code = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    row = conn.execute("SELECT * FROM exam_sessions WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise NotFoundError("No exam has that code. Check the code your instructor gave.")
    session = dict(row)
    session["test"] = test_service.get_test(conn, session["test_id"])
    return session


def list_sessions(conn, test_id: int) -> list:
    return [dict(r) for r in conn.execute(
        """SELECT s.*, COUNT(b.id) AS taken, SUM(b.submitted_at IS NOT NULL) AS done
           FROM exam_sessions s LEFT JOIN submissions b ON b.session_id = s.id
           WHERE s.test_id = ? GROUP BY s.id ORDER BY s.id DESC""", (test_id,))]


def my_exams(conn, user, limit=60) -> list:
    """Every exam this person made, newest first, with how many sheets were scanned."""
    return [dict(r) for r in conn.execute(
        """SELECT s.id, s.name, s.code, s.created_at, s.remedial_of, s.online_open, t.title AS test_title, t.id AS test_id,
                  SUM(b.source = 'scan') AS scanned, COUNT(b.id) AS taken, SUM(b.to_check > 0) AS to_mark
           FROM exam_sessions s JOIN tests t ON t.id = s.test_id
           LEFT JOIN submissions b ON b.session_id = s.id
           WHERE s.created_by = ? GROUP BY s.id ORDER BY s.id DESC LIMIT ?""", (user.id, limit))]


def update_session(conn, session_id: int, user, form) -> None:
    get_session(conn, session_id, user)
    fields, params = [], []
    if "name" in form:
        name = (form.get("name") or "").strip()[:80]
        if not name:
            raise ValidationError("Give the exam a name.")
        fields.append("name = ?"); params.append(name)
    if "minutes" in form:
        fields.append("minutes = ?"); params.append(_whole(form.get("minutes"), 5, 300, "Time limit"))
    if "passing_pct" in form:
        fields.append("passing_pct = ?"); params.append(_whole(form.get("passing_pct"), 1, 100, "Passing score"))
    if "online_open" in form:
        fields.append("online_open = ?"); params.append(1 if form.get("online_open") == "1" else 0)
        if form.get("online_open") == "1":
            fields.append("opened_at = datetime('now')")
    if "consult_date" in form:
        sched = parse_schedule(form)
        for key in ("consult_when", "consult_date", "consult_from", "consult_to", "consult_place"):
            fields.append(f"{key} = ?"); params.append(sched[key])
    if "show_score" in form:
        fields.append("show_score = ?"); params.append(1 if form.get("show_score") == "1" else 0)
    if "roster" in form:
        parse_roster(form.get("roster") or "")      # refuse a list that cannot be read
        fields.append("roster = ?"); params.append((form.get("roster") or "").strip()[:20000])
    if fields:
        conn.execute(f"UPDATE exam_sessions SET {', '.join(fields)} WHERE id = ?", (*params, session_id))
        conn.commit()
    if "passing_pct" in form:
        pass  # pass/fail is worked out when results are shown, so nothing else to update


def _clock(hhmm: str) -> str:
    return datetime.strptime(hhmm, "%H:%M").strftime("%I:%M %p").lstrip("0")


def parse_schedule(form) -> dict:
    """Consultation date, start and end time, and place, picked on the page. Empty date = no schedule."""
    day = (form.get("consult_date") or "").strip()
    start, end = (form.get("consult_from") or "").strip(), (form.get("consult_to") or "").strip()
    place = " ".join((form.get("consult_place") or "").split())[:60]
    if not day:
        return {"consult_when": "", "consult_date": "", "consult_from": "", "consult_to": "", "consult_place": ""}
    try:
        when = datetime.strptime(day, "%Y-%m-%d")
        for t in filter(None, (start, end)):
            datetime.strptime(t, "%H:%M")
    except ValueError:
        raise ValidationError("Pick the consultation date and time again.") from None
    if when.date() < (datetime.now(timezone.utc) + timedelta(hours=8)).date():
        raise ValidationError("The consultation date has already passed. Pick today or a later day.")
    if end and not start:
        raise ValidationError("Pick the start time of the consultation too.")
    if start and end and end <= start:
        raise ValidationError("The consultation must end after it starts.")
    text = f"{when:%A}, {when:%B} {when.day}, {when.year}"
    if start:
        text += f", {_clock(start)}" + (f" to {_clock(end)}" if end else "")
    if place:
        text += f", {place}"
    return {"consult_when": text, "consult_date": day, "consult_from": start, "consult_to": end, "consult_place": place}


def delete_session(conn, session_id: int, user) -> None:
    get_session(conn, session_id, user)
    conn.execute("DELETE FROM exam_sessions WHERE id = ?", (session_id,))
    conn.commit()


def parse_roster(text: str) -> dict:
    """Class list, one student per line: "class no, name, email" (email optional).
    Commas or tabs (pasted from Excel) both work. Returns {class_no: {...}}."""
    roster = {}
    for line_no, line in enumerate((text or "").splitlines(), start=1):
        if not line.strip():
            continue
        parts = [p.strip() for p in re.split(r"[,\t;]", line) if p.strip()]
        if len(parts) < 2 or not parts[0].isdigit():
            raise ValidationError(f"Class list line {line_no}: write it as \"class no, name, email\".")
        number = int(parts[0])
        if not 1 <= number <= 99:
            raise ValidationError(f"Class list line {line_no}: class numbers go from 1 to 99.")
        email = next((p for p in parts[2:] if "@" in p), "")
        roster[number] = {"class_no": number, "name": parts[1], "email": email.lower()}
    return roster


# ---- checking ---------------------------------------------------------------
def normalize(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .")


def right_letter(entry: dict) -> str:
    """Sets store the right choice as its letter; older data may store the text."""
    answer = str(entry.get("answer", ""))
    choices = entry.get("choices") or []
    if len(answer) == 1 and answer.upper() in LETTERS[:max(len(choices), 1)]:
        return answer.upper()
    return LETTERS[choices.index(answer)] if answer in choices else answer


def check(entry: dict, given: str):
    """(is_correct, flag). is_correct is None when a person should decide."""
    given = (given or "").strip()
    if not given:
        return 0, ""
    kind = entry["item_type"]
    if kind == "mcq":
        return (1 if given.upper() == right_letter(entry) else 0), ""
    if kind == "tf":
        return (1 if given.lower() == str(entry["answer"]).lower() else 0), ""
    want, got = normalize(entry["answer"]), normalize(given)
    if want == got:
        return 1, ""
    if difflib.SequenceMatcher(None, want, got).ratio() >= 0.8:
        return None, "close to the answer"
    return 0, ""


def set_entries(test: dict, label: str) -> list:
    for s in test["sets"]:
        if s["label"] == label:
            return s["items"]
    raise ValidationError(f"Set {label} is not in this test.")


def save_answers(conn, submission_id: int, entries: list, given: dict) -> None:
    """given: {no: {"given": str, "flag": str, "image": bytes|None}} for every question."""
    conn.execute("DELETE FROM answers WHERE submission_id = ?", (submission_id,))
    for entry in entries:
        g = given.get(entry["no"], {})
        text = g.get("given", "")
        correct, flag = check(entry, text)
        if g.get("flag"):
            flag = g["flag"]
            if flag == "more than one shaded":
                correct = 0
        if entry["item_type"] == "identification" and g.get("image") is not None:
            correct, flag = None, "handwritten"          # a person reads the picture
        conn.execute(
            """INSERT INTO answers (submission_id, no, item_id, given, is_correct, points, flag, image)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (submission_id, entry["no"], entry.get("item_id"), text, correct,
             entry.get("points", 1), flag, g.get("image")))
    rescore(conn, submission_id)


def rescore(conn, submission_id: int) -> None:
    row = conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN is_correct = 1 THEN points END), 0) AS score,
                  COALESCE(SUM(points), 0) AS total, SUM(is_correct IS NULL) AS open
           FROM answers WHERE submission_id = ?""", (submission_id,)).fetchone()
    conn.execute("UPDATE submissions SET score = ?, total = ?, to_check = ? WHERE id = ?",
                 (row["score"], row["total"], row["open"] or 0, submission_id))
    conn.commit()


def mark_answer(conn, answer_id: int, user, correct) -> int:
    row = conn.execute(
        """SELECT a.submission_id, b.session_id FROM answers a JOIN submissions b ON b.id = a.submission_id
           WHERE a.id = ?""", (answer_id,)).fetchone()
    if row is None:
        raise NotFoundError("Answer not found.")
    get_session(conn, row["session_id"], user)
    value = None if correct in (None, "") else (1 if str(correct) in ("1", "true", "True") else 0)
    conn.execute("UPDATE answers SET is_correct = ?, flag = CASE WHEN ? IS NULL THEN flag ELSE '' END WHERE id = ?",
                 (value, value, answer_id))
    rescore(conn, row["submission_id"])
    return row["submission_id"]


def change_answer(conn, answer_id: int, user, given: str) -> int:
    """The instructor corrects what was read from a sheet; it is checked again."""
    row = conn.execute(
        """SELECT a.*, b.session_id, b.set_label FROM answers a JOIN submissions b ON b.id = a.submission_id
           WHERE a.id = ?""", (answer_id,)).fetchone()
    if row is None:
        raise NotFoundError("Answer not found.")
    session = get_session(conn, row["session_id"], user)
    entry = next(e for e in set_entries(session["test"], row["set_label"]) if e["no"] == row["no"])
    given = (given or "").strip()[:200]
    correct, flag = check(entry, given)
    conn.execute("UPDATE answers SET given = ?, is_correct = ?, flag = ? WHERE id = ?",
                 (given, correct, flag, answer_id))
    rescore(conn, row["submission_id"])
    return row["submission_id"]


# ---- online -----------------------------------------------------------------
def start_online(conn, session: dict, name: str, email: str, student_no="", section="") -> int:
    if not session["online_open"]:
        raise ValidationError("This exam is not open for online answers right now.")
    name, email = (name or "").strip()[:80], (email or "").strip().lower()[:120]
    if len(name) < 2:
        raise ValidationError("Write your full name.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValidationError("Write a valid email address.")
    if session.get("remedial_of"):
        allowed = {s["email"] for s in parse_roster(session["roster"]).values() if s["email"]}
        if allowed and email not in allowed:
            raise ValidationError("This remedial quiz is only for the students your instructor chose. "
                                  "Use the same email you used in the first exam.")
    row = conn.execute("SELECT * FROM submissions WHERE session_id = ? AND email = ?",
                       (session["id"], email)).fetchone()
    if row is not None:
        if row["submitted_at"]:
            raise ValidationError("This email has already submitted this exam.")
        return row["id"]                                # same student coming back: carry on
    labels = [s["label"] for s in session["test"]["sets"]]
    count = conn.execute("SELECT COUNT(*) FROM submissions WHERE session_id = ?", (session["id"],)).fetchone()[0]
    cur = conn.execute(
        """INSERT INTO submissions (session_id, set_label, student_name, student_no, email, section, source)
           VALUES (?, ?, ?, ?, ?, ?, 'online')""",
        (session["id"], labels[count % len(labels)], name, (student_no or "").strip()[:30],
         email, (section or "").strip()[:40]))
    conn.commit()
    return cur.lastrowid


def get_submission(conn, submission_id: int) -> dict:
    row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
    if row is None:
        raise NotFoundError("Answer sheet not found.")
    return dict(row)


def deadline(session: dict, submission: dict) -> datetime:
    started = datetime.strptime(submission["started_at"], "%Y-%m-%d %H:%M:%S")
    return started + timedelta(minutes=session["minutes"])


def submit_online(conn, session: dict, submission_id: int, form) -> dict:
    sub = get_submission(conn, submission_id)
    if sub["session_id"] != session["id"]:
        raise PermissionDeniedError("This answer sheet belongs to another exam.")
    if sub["submitted_at"]:
        raise ValidationError("You already submitted this exam.")
    entries = set_entries(session["test"], sub["set_label"])
    given = {e["no"]: {"given": (form.get(f"a{e['no']}") or "").strip()[:200]} for e in entries}
    late = datetime.now(timezone.utc).replace(tzinfo=None) - deadline(session, sub)
    blank = [no for no, g in given.items() if not g["given"]]
    # Every question must be answered, unless the time ran out (then what is there is kept).
    if blank and late < -TIME_UP_SLACK:
        raise BlankAnswersError(blank)
    save_answers(conn, submission_id, entries, given)
    note = f"Submitted {int(late.total_seconds() // 60)} min after the time limit." if late > LATE_GRACE else ""
    conn.execute("UPDATE submissions SET submitted_at = datetime('now'), note = ? WHERE id = ?", (note, submission_id))
    conn.commit()
    return get_submission(conn, submission_id)


# ---- scanned sheets -----------------------------------------------------------
def add_scanned(conn, session: dict, read) -> dict:
    """Save one read sheet. Returns {"submission_id", "student", "problems"}."""
    from services.answer_sheet import build_layout
    problems = list(read.problems)
    if read.session_id is not None and read.session_id != session["id"] % 4096:
        raise ValidationError("This sheet was printed for another exam. Upload it on that exam's page.")
    if read.set_label is None:
        raise ValidationError("The set (A, B, C...) is not shaded clearly on this sheet, so it cannot be checked. "
                              "Shade it and take the photo again.")
    roster = parse_roster(session["roster"])
    student = roster.get(read.class_no) if read.class_no else None
    name = student["name"] if student else (f"Class no. {read.class_no}" if read.class_no else "Unknown student")
    practice = student is None and read.class_no == 99      # the practice sheet shown on a screen
    if practice:
        name = PRACTICE_NAME
    email = student["email"] if student and student["email"] else None
    entries = set_entries(session["test"], read.set_label)
    pages = len(build_layout(session["test"]))

    existing = None
    if read.class_no:
        existing = conn.execute(
            "SELECT * FROM submissions WHERE session_id = ? AND source = 'scan' AND student_no = ?",
            (session["id"], f"#{read.class_no:02d}")).fetchone()
    if existing is not None and pages == 1:
        problems.append(f"Class no. {read.class_no:02d} was scanned before; the new sheet replaced it.")
    if existing is None:
        cur = conn.execute(
            """INSERT INTO submissions (session_id, set_label, student_name, student_no, email, source, submitted_at)
               VALUES (?, ?, ?, ?, ?, 'scan', datetime('now'))""",
            (session["id"], read.set_label, name, f"#{read.class_no:02d}" if read.class_no else "", email))
        submission_id = cur.lastrowid
        old = {}
    else:
        submission_id = existing["id"]
        conn.execute("UPDATE submissions SET set_label = ?, student_name = ?, email = COALESCE(?, email) WHERE id = ?",
                     (read.set_label, name, email, submission_id))
        old = {r["no"]: {"given": r["given"], "flag": r["flag"], "image": r["image"]}
               for r in conn.execute("SELECT * FROM answers WHERE submission_id = ?", (submission_id,))} if pages > 1 else {}
    old.update(read.answers)                # a later page adds its questions to the earlier ones
    if pages > 1:
        missing = [e for e in entries if e["no"] not in old]
        if missing:
            problems.append(f"Waiting for the other page(s): questions {missing[0]['no']} to {missing[-1]['no']} are not scanned yet.")
    save_answers(conn, submission_id, entries, old)
    if not read.class_no:
        problems.append("No class number, so the student's name is not known. Type it on the student's sheet.")
    elif student is None and session["roster"].strip() and not practice:
        problems.append(f"Class no. {read.class_no:02d} is not in the class list.")
    conn.execute("UPDATE submissions SET note = ? WHERE id = ?", ("; ".join(problems)[:500], submission_id))
    conn.commit()
    return {"submission_id": submission_id, "student": name, "problems": problems}


def apply_roster(conn, session_id: int) -> dict:
    """Give sheets scanned before the class list was saved their student's name and email.
    A name or email typed by hand is kept. Returns {"updated": n, "skipped": [class numbers]}."""
    import sqlite3
    row = conn.execute("SELECT roster FROM exam_sessions WHERE id = ?", (session_id,)).fetchone()
    roster = parse_roster(row["roster"] if row else "")
    updated, skipped = 0, []
    for sub in conn.execute("SELECT id, student_no, student_name, email, note FROM submissions "
                            "WHERE session_id = ? AND source = 'scan' AND student_no LIKE '#%'", (session_id,)).fetchall():
        try:
            number = int(sub["student_no"][1:])
        except ValueError:
            continue
        student = roster.get(number)
        if student is None:
            continue
        placeholder = sub["student_name"] in (f"Class no. {number}", f"Class no. {number:02d}", "Unknown student")
        name = student["name"] if placeholder else sub["student_name"]
        email = sub["email"] or student["email"] or None
        if name == sub["student_name"] and email == sub["email"]:
            continue
        note = "; ".join(p for p in (sub["note"] or "").split("; ")
                         if p and not p.endswith("is not in the class list.") and not p.startswith("No class number"))
        try:
            conn.execute("UPDATE submissions SET student_name = ?, email = ?, note = ? WHERE id = ?",
                         (name, email, note, sub["id"]))
            updated += 1
        except sqlite3.IntegrityError:          # that email already belongs to another student in this exam
            skipped.append(number)
    conn.commit()
    return {"updated": updated, "skipped": skipped}


def rename_submission(conn, submission_id: int, user, name: str, email: str) -> None:
    sub = get_submission(conn, submission_id)
    get_session(conn, sub["session_id"], user)
    email = (email or "").strip().lower() or None
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValidationError("Write a valid email address.")
    try:
        conn.execute("UPDATE submissions SET student_name = ?, email = ? WHERE id = ?",
                     ((name or "").strip()[:80] or sub["student_name"], email, submission_id))
    except Exception:
        raise ValidationError("Another student in this exam already has that email.") from None
    conn.commit()


PRACTICE_NAME = "Practice sheet"


def practice_scans(conn, session_id: int) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT id FROM submissions WHERE session_id = ? AND source = 'scan' AND student_no = '#99' AND student_name = ?",
        (session_id, PRACTICE_NAME))]


def clear_practice(conn, session_id: int, user) -> int:
    """Remove the practice-sheet results, so they do not count in the class results."""
    get_session(conn, session_id, user)
    cur = conn.execute("DELETE FROM submissions WHERE session_id = ? AND source = 'scan' AND student_no = '#99' AND student_name = ?",
                       (session_id, PRACTICE_NAME))
    conn.commit()
    return cur.rowcount


def delete_submission(conn, submission_id: int, user) -> int:
    sub = get_submission(conn, submission_id)
    get_session(conn, sub["session_id"], user)
    conn.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))
    conn.commit()
    return sub["session_id"]


def submission_detail(conn, submission_id: int, user) -> dict:
    sub = get_submission(conn, submission_id)
    session = get_session(conn, sub["session_id"], user)
    entries = {e["no"]: e for e in set_entries(session["test"], sub["set_label"])}
    rows = []
    for a in conn.execute("SELECT * FROM answers WHERE submission_id = ? ORDER BY no", (submission_id,)):
        a = dict(a)
        a["entry"] = entries.get(a["no"], {})
        e = a["entry"]
        if e.get("item_type") == "mcq":
            letter = right_letter(e)
            idx = LETTERS.find(letter)
            choices = e.get("choices") or []
            a["key"] = f"{letter}. {choices[idx]}" if 0 <= idx < len(choices) else letter
        else:
            a["key"] = e.get("answer", "")
        rows.append(a)
    return {"submission": sub, "session": session, "answers": rows}


# ---- results and item analysis ----------------------------------------------------
def band(p: float) -> str:
    """Difficulty from the share of students who got it right (difficulty index)."""
    if p >= 0.75:
        return "easy"
    if p >= 0.25:
        return "average"
    return "difficult"


def discrimination_word(d):
    if d is None:
        return ""
    if d < 0:
        return "check the key"
    if d < 0.2:
        return "poor"
    if d < 0.3:
        return "fair"
    if d < 0.4:
        return "good"
    return "very good"


def results(conn, session: dict) -> dict:
    subs = [dict(r) for r in conn.execute(
        "SELECT * FROM submissions WHERE session_id = ? ORDER BY student_name COLLATE NOCASE", (session["id"],))]
    done = [s for s in subs if s["submitted_at"]]
    for s in subs:
        s["pct"] = round(100 * s["score"] / s["total"], 1) if s["total"] else 0
        s["passed"] = bool(s["submitted_at"]) and s["pct"] >= session["passing_pct"]
    scores = [s["pct"] for s in done]
    summary = {
        "taken": len(done), "in_progress": len(subs) - len(done),
        "passed": sum(1 for s in done if s["passed"]), "failed": sum(1 for s in done if not s["passed"]),
        "average": round(sum(scores) / len(scores), 1) if scores else 0,
        "highest": max(scores) if scores else 0, "lowest": min(scores) if scores else 0,
        "to_check": sum(s["to_check"] for s in done),
    }

    # Upper and lower 27% of students by score, for the discrimination index.
    ranked = sorted(done, key=lambda s: s["pct"], reverse=True)
    group = max(1, round(len(ranked) * 0.27)) if len(ranked) >= 4 else 0
    upper = {s["id"] for s in ranked[:group]}
    lower = {s["id"] for s in ranked[-group:]} if group else set()

    info = {}
    for s in session["test"]["sets"]:
        for e in s["items"]:
            info.setdefault(e["item_id"], e)
    topics = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM topics")}
    stats = {}
    ids = [s["id"] for s in done]
    if ids:
        marks = ",".join("?" * len(ids))
        for a in conn.execute(f"SELECT submission_id, item_id, is_correct FROM answers "
                              f"WHERE submission_id IN ({marks}) AND is_correct IS NOT NULL", ids):
            st = stats.setdefault(a["item_id"], {"n": 0, "right": 0, "un": 0, "ur": 0, "ln": 0, "lr": 0})
            st["n"] += 1
            st["right"] += a["is_correct"]
            if a["submission_id"] in upper:
                st["un"] += 1; st["ur"] += a["is_correct"]
            if a["submission_id"] in lower:
                st["ln"] += 1; st["lr"] += a["is_correct"]
    items = []
    lessons = {}
    for item_id, e in info.items():
        st = stats.get(item_id)
        p = st["right"] / st["n"] if st and st["n"] else None
        d = (st["ur"] / st["un"] - st["lr"] / st["ln"]) if st and st["un"] and st["ln"] else None
        found = band(p) if p is not None else None
        items.append({
            "item_id": item_id, "stem": e["stem"], "item_type": e["item_type"],
            "topic": topics.get(e.get("topic_id"), ""), "label": e.get("difficulty", ""),
            "answered": st["n"] if st else 0, "right": st["right"] if st else 0,
            "p": p, "found": found, "d": d, "d_word": discrimination_word(d),
            "mismatch": found is not None and found != e.get("difficulty"),
        })
        if st:
            lesson = lessons.setdefault(e.get("topic_id"), {"topic": topics.get(e.get("topic_id"), ""), "n": 0, "right": 0})
            lesson["n"] += st["n"]; lesson["right"] += st["right"]
    for lesson in lessons.values():
        lesson["p"] = lesson["right"] / lesson["n"] if lesson["n"] else 0
    most_missed = sorted([i for i in items if i["p"] is not None], key=lambda i: i["p"])[:5]
    return {"submissions": subs, "summary": summary, "items": items, "most_missed": most_missed,
            "lessons": sorted(lessons.values(), key=lambda l: l["p"])}


def failed_lessons(conn, submission_id: int, limit=3) -> list:
    """Lessons where one student missed the most, for the follow-up."""
    sub = get_submission(conn, submission_id)
    session_row = conn.execute("SELECT test_id FROM exam_sessions WHERE id = ?", (sub["session_id"],)).fetchone()
    test = test_service.get_test(conn, session_row["test_id"])
    entries = {e["no"]: e for e in set_entries(test, sub["set_label"])}
    topics = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM topics")}
    per = {}
    for a in conn.execute("SELECT no, is_correct FROM answers WHERE submission_id = ?", (submission_id,)):
        e = entries.get(a["no"])
        if not e:
            continue
        t = per.setdefault(e.get("topic_id"), {"topic_id": e.get("topic_id"), "topic": topics.get(e.get("topic_id"), ""),
                                              "n": 0, "wrong": 0})
        t["n"] += 1
        t["wrong"] += 1 if a["is_correct"] == 0 else 0
    if limit is None:                         # every lesson, for strengths and weaknesses
        return list(per.values())
    ranked = sorted([t for t in per.values() if t["wrong"]], key=lambda t: t["wrong"] / t["n"], reverse=True)
    return ranked[:limit]


TYPE_WORDS = {"tf": "True or False", "mcq": "Multiple choice", "identification": "Identification"}


def type_breakdown(conn, submission_id: int) -> list:
    """Right and wrong per kind of question for one student, weakest first."""
    sub = get_submission(conn, submission_id)
    session_row = conn.execute("SELECT test_id FROM exam_sessions WHERE id = ?", (sub["session_id"],)).fetchone()
    entries = {e["no"]: e for e in set_entries(test_service.get_test(conn, session_row["test_id"]), sub["set_label"])}
    per = {}
    for a in conn.execute("SELECT no, is_correct FROM answers WHERE submission_id = ?", (submission_id,)):
        e = entries.get(a["no"])
        if not e or a["is_correct"] is None:
            continue
        t = per.setdefault(e["item_type"], {"type": TYPE_WORDS.get(e["item_type"], e["item_type"]), "n": 0, "wrong": 0})
        t["n"] += 1
        t["wrong"] += 1 - a["is_correct"]
    return sorted(per.values(), key=lambda t: t["wrong"] / t["n"] if t["n"] else 0, reverse=True)


def results_csv(conn, session: dict) -> str:
    import csv, io
    data = results(conn, session)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Name", "Class or student no.", "Email", "Section", "Set", "How", "Score", "Total",
                "Percent", "Result", "Still to check", "Note"])
    for s in data["submissions"]:
        w.writerow([s["student_name"], s["student_no"], s["email"] or "", s["section"], s["set_label"],
                    s["source"], s["score"], s["total"], s["pct"],
                    ("Passed" if s["passed"] else "Failed") if s["submitted_at"] else "Not submitted",
                    s["to_check"], s["note"]])
    return out.getvalue()


def json_safe(value):
    return json.loads(json.dumps(value, default=str))
