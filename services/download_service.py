"""Files an instructor can download from an exam: results, each student's answers, item
analysis, the follow-up list, a printable class record, and every test set in one ZIP."""
import csv
import io
import zipfile
from datetime import datetime, timedelta

from flask import current_app
from fpdf import FPDF

from services import exam_service, export_service, follow_up
from services.export_service import pdf_safe

KINDS = {   # file ending -> (label, mime type)
    "results.csv": ("Results (CSV, opens in Excel)", "text/csv"),
    "results.pdf": ("Class record (PDF, for printing)", "application/pdf"),
    "answers.csv": ("Each student's answers (CSV)", "text/csv"),
    "analysis.csv": ("Item analysis (CSV)", "text/csv"),
    "follow-up.csv": ("Failed students and follow-up (CSV)", "text/csv"),
    "papers.zip": ("All test sets and answer keys (ZIP of PDFs)", "application/zip"),
}


def _csv(rows) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return ("\ufeff" + out.getvalue()).encode("utf-8")        # BOM so Excel shows accents right


def _result_word(s) -> str:
    return ("Passed" if s["passed"] else "Failed") if s["submitted_at"] else "Not submitted"


def answers_csv(conn, exam) -> bytes:
    data = exam_service.results(conn, exam)
    rows = [["Name", "Email", "Set", "No.", "Question", "Answer given", "Correct answer", "Result", "Points"]]
    for s in data["submissions"]:
        if not s["submitted_at"]:
            continue
        entries = {e["no"]: e for e in exam_service.set_entries(exam["test"], s["set_label"])}
        for a in conn.execute("SELECT no, given, is_correct, points FROM answers WHERE submission_id = ? ORDER BY no",
                              (s["id"],)):
            e = entries.get(a["no"], {})
            word = {1: "Right", 0: "Wrong"}.get(a["is_correct"], "To mark")
            rows.append([s["student_name"], s["email"] or "", s["set_label"], a["no"], e.get("stem", ""),
                         a["given"], e.get("answer", ""), word, a["points"] if a["is_correct"] == 1 else 0])
    return _csv(rows)


def analysis_csv(conn, exam) -> bytes:
    data = exam_service.results(conn, exam)
    rows = [["Question", "Kind", "Lesson", "Difficulty you set", "Answered", "Right",
             "Difficulty index (p)", "Found difficulty", "Discrimination (D)", "Meaning", "Check label"]]
    for i in data["items"]:
        rows.append([i["stem"], exam_service.TYPE_WORDS.get(i["item_type"], i["item_type"]), i["topic"], i["label"],
                     i["answered"], i["right"], "" if i["p"] is None else round(i["p"], 2), i["found"] or "",
                     "" if i["d"] is None else round(i["d"], 2), i["d_word"] or "", "Yes" if i["mismatch"] else ""])
    rows += [[], ["Lesson", "Answers", "Right", "Percent right"]]
    rows += [[l["topic"], l["n"], l["right"], round(100 * l["p"], 1)] for l in data["lessons"]]
    return _csv(rows)


def follow_up_csv(conn, exam) -> bytes:
    rows = [["Name", "Email", "Score %", "Lessons to review", "What to do", "Follow-up", "Last email", "Private note"]]
    for f in follow_up.failed_students(conn, exam):
        lessons = "; ".join(f"{l['topic']} ({l['wrong']}/{l['n']} wrong)" for l in f["lessons"])
        mail = f["last_mail"]
        rows.append([f["student_name"], f["email"] or "", f["pct"], lessons,
                     follow_up.NEXT_STEPS.get(f["next_step"], ""), f["status_words"],
                     f"{mail['status']} {mail['created_at']}" if mail else "", f.get("follow_up_note") or ""])
    return _csv(rows)


class _RecordPDF(FPDF):
    def __init__(self, title):
        super().__init__(orientation="L", format="A4")
        self.title_text = pdf_safe(title)
        self.set_auto_page_break(auto=True, margin=16)
        self.set_margins(14, 14, 14)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, f"NexTest  |  {self.title_text}  |  Page {self.page_no()} of {{nb}}", align="C")


def results_pdf(conn, exam) -> bytes:
    data = exam_service.results(conn, exam)
    s = data["summary"]
    pdf = _RecordPDF(exam["name"])
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, pdf_safe(exam["name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    now = datetime.utcnow() + timedelta(hours=current_app.config.get("DISPLAY_UTC_OFFSET_HOURS", 8))
    pdf.cell(0, 6, pdf_safe(f"{exam['test']['title']}  |  Code {exam['code']}  |  Passing score {exam['passing_pct']}%  |  "
                            f"Printed {now:%B} {now.day}, {now.year}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Answered {s['taken']}   Passed {s['passed']}   Failed {s['failed']}   "
                   f"Average {s['average']}%   Highest {s['highest']}%   Lowest {s['lowest']}%",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    cols = [("No.", 12), ("Name", 70), ("Email", 72), ("Set", 12), ("How", 18), ("Score", 24), ("%", 18), ("Result", 26), ("To mark", 17)]
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(225, 243, 233)
    for name, w in cols:
        pdf.cell(w, 8, name, border=1, fill=True, align="C")
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for n, b in enumerate(data["submissions"], 1):
        score = f"{b['score']:g} / {b['total']:g}" if b["submitted_at"] else "-"
        cells = [str(n), b["student_name"], b["email"] or "", b["set_label"], "Online" if b["source"] == "online" else "Paper",
                 score, f"{b['pct']}" if b["submitted_at"] else "-", _result_word(b), str(b["to_check"] or "")]
        failed = b["submitted_at"] and not b["passed"]
        for (name, w), value in zip(cols, cells):
            if name == "Result" and failed:
                pdf.set_text_color(176, 53, 42)
            pdf.cell(w, 7, pdf_safe(value)[:48], border=1, align="L" if name in ("Name", "Email") else "C")
            pdf.set_text_color(0, 0, 0)
        pdf.ln()
    pdf.ln(12)
    pdf.cell(90, 6, "_______________________________", new_x="RIGHT")
    pdf.ln(6)
    pdf.cell(90, 6, "Instructor's signature over printed name")
    return bytes(pdf.output())


def papers_zip(test: dict, prep: dict = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in test["sets"]:
            z.writestr(f"set-{s['label']}.pdf", export_service.test_pdf(test, s, False, prep))
            z.writestr(f"set-{s['label']}-answer-key.pdf", export_service.test_pdf(test, s, True, prep))
    return buf.getvalue()


def build(conn, exam, kind: str) -> bytes:
    if kind == "results.csv":
        return ("\ufeff" + exam_service.results_csv(conn, exam)).encode("utf-8")
    if kind == "results.pdf":
        return results_pdf(conn, exam)
    if kind == "answers.csv":
        return answers_csv(conn, exam)
    if kind == "analysis.csv":
        return analysis_csv(conn, exam)
    if kind == "follow-up.csv":
        return follow_up_csv(conn, exam)
    if kind == "papers.zip":
        from services.user_service import print_info
        return papers_zip(exam["test"], print_info(conn, exam["created_by"]))
    raise KeyError(kind)
