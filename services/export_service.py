"""Printable exports: test paper and answer key as PDF, usage history as CSV."""
import csv
import io

from fpdf import FPDF

from models.item import LETTERS

REPLACEMENTS = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-",
                "\u2014": "-", "\u2026": "...", "\u00a0": " ", "\u2022": "*"}


def pdf_safe(text) -> str:
    """Core PDF fonts only support Latin-1, so swap or drop other characters."""
    text = str(text)
    for bad, good in REPLACEMENTS.items():
        text = text.replace(bad, good)
    return text.encode("latin-1", "replace").decode("latin-1")


class TestPaperPDF(FPDF):
    def __init__(self, header_text: str, footer_text: str):
        super().__init__(format="A4")
        self.header_text = pdf_safe(header_text)
        self.footer_text = pdf_safe(footer_text)
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(18, 16, 18)

    def header(self):
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, self.header_text, align="L")
        self.ln(8)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, f"{self.footer_text}   Page {self.page_no()} of {{nb}}", align="C")


def _school_head(pdf, width, prep) -> None:
    """School, college and department at the top of a paper (only the parts that are filled in)."""
    if not prep:
        return
    lines = [(prep.get("school"), "B", 11), (prep.get("college"), "", 10), (prep.get("department"), "", 9.5)]
    shown = False
    for text, style, size in lines:
        if text:
            pdf.set_font("Helvetica", style, size)
            pdf.cell(width, 5, pdf_safe(text), align="C", new_x="LMARGIN", new_y="NEXT")
            shown = True
    if shown:
        pdf.ln(3)


def _prepared_by(pdf, width, prep) -> None:
    """Signature block at the end: Prepared by, name over the line, position under it."""
    if not prep or not prep.get("full_name"):
        return
    if pdf.get_y() > pdf.h - 60:
        pdf.add_page()
    pdf.ln(10)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(width, 6, "Prepared by:", new_x="LMARGIN", new_y="NEXT")
    if prep.get("signature"):
        # the signature sits on the line, over the name, like a hand-signed paper
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(prep["signature"]))
            h = 17.0
            w = min(70.0, h * img.width / img.height)
            h = w * img.height / img.width
            top = pdf.get_y()
            pdf.image(io.BytesIO(prep["signature"]), x=pdf.l_margin + (80 - w) / 2, y=top, w=w, h=h)
            pdf.set_y(top + h + 0.5)
        except Exception:  # noqa: BLE001 - a bad picture must not stop the paper
            pdf.ln(8)
    else:
        pdf.ln(8)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.cell(80, 5, pdf_safe(prep["full_name"].upper()), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(0, 0, 0)
    y = pdf.get_y()
    pdf.line(pdf.l_margin, y, pdf.l_margin + 80, y)
    pdf.set_font("Helvetica", "", 9)
    sub = ", ".join(filter(None, [prep.get("position"), prep.get("department")]))
    if sub:
        pdf.cell(80, 5, pdf_safe(sub), align="C", new_x="LMARGIN", new_y="NEXT")
    if prep.get("college"):
        pdf.cell(80, 5, pdf_safe(prep["college"]), align="C", new_x="LMARGIN", new_y="NEXT")


def test_pdf(test: dict, test_set: dict, with_key: bool = False, prep: dict = None) -> bytes:
    title = pdf_safe(test["title"])
    label = test_set["label"]
    pdf = TestPaperPDF(f"NexTest  |  {title}  |  Set {label}",
                       f"Set {label}" + ("  ANSWER KEY" if with_key else ""))
    pdf.alias_nb_pages()
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    if not with_key:
        # a big SET box, so students shade the same set on the answer sheet
        top = pdf.get_y()
        bx = pdf.w - pdf.r_margin - 22
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.6)
        pdf.rect(bx, top, 22, 15)
        pdf.set_line_width(0.2)
        pdf.set_xy(bx, top + 1.2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.cell(22, 3, "SET", align="C")
        pdf.set_xy(bx, top + 4.2)
        pdf.set_font("Helvetica", "B", 20)
        pdf.cell(22, 9, pdf_safe(label), align="C")
        pdf.set_xy(pdf.l_margin, top)
    _school_head(pdf, width, prep)
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(width, 8, title + (" - Answer Key" if with_key else ""), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    total = sum(e["points"] for e in test_set["items"])
    pdf.cell(width, 6, f"Set {label}   |   {len(test_set['items'])} items   |   {total} points",
             align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    if with_key:
        # No. | Answer | Points | Item ID: the answer gets most of the width
        cols = [("No.", width * 0.12), ("Answer", width * 0.52), ("Points", width * 0.16), ("Item ID", width * 0.20)]
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_fill_color(225, 242, 232)
        pdf.set_draw_color(120, 120, 120)
        for header, w in cols:
            pdf.cell(w, 8, header, border=1, align="C", fill=True)
        pdf.ln()
        pdf.set_font("Helvetica", "", 10)
        for i, row in enumerate(test_set["answer_key"]):
            pdf.set_fill_color(247, 250, 248)
            fill = i % 2 == 1  # light stripes make long keys easier to read
            answer = pdf_safe(row["answer"])
            while pdf.get_string_width(answer) > cols[1][1] - 4 and len(answer) > 4:
                answer = answer[:-4] + "..."
            pdf.cell(cols[0][1], 7, str(row["no"]), border=1, align="C", fill=fill)
            pdf.cell(cols[1][1], 7, answer, border=1, align="C", fill=fill)
            pdf.cell(cols[2][1], 7, str(row["points"]), border=1, align="C", fill=fill)
            pdf.cell(cols[3][1], 7, f"#{row['item_id']}", border=1, align="C", fill=fill)
            pdf.ln()
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(cols[0][1] + cols[1][1], 7, "Total", align="R")
        pdf.cell(cols[2][1], 7, str(total), align="C", new_x="LMARGIN", new_y="NEXT")
        _prepared_by(pdf, width, prep)
        return bytes(pdf.output())

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(width * 0.62, 7, "Name: ______________________________________")
    pdf.cell(width * 0.38, 7, "Score: ______ / " + str(total), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(width * 0.62, 7, "Section: ___________________")
    pdf.cell(width * 0.38, 7, "Date: ______________", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    instructions = {
        "tf": "Write TRUE if the statement is correct and FALSE if it is not.",
        "mcq": "Write the letter of the best answer on the blank before each number.",
        "identification": "Write the word or phrase that answers each question.",
    }
    for part in test_set["parts"]:
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, pdf_safe(f"Test {part['roman']}. {part['title']}"),
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "I", 9)
        pdf.multi_cell(width, 5, instructions.get(part["item_type"], ""), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
        for entry in part["items"]:
            pdf.set_font("Helvetica", "", 10)
            prefix = f"_____ {entry['no']}. "
            question, _, code = entry["stem"].partition("\n\n")  # same split as the web print page
            code_lines = code.rstrip().splitlines() if code.strip() else []
            choice_rows = len(entry["choices"]) if entry["item_type"] == "mcq" else 0
            needed = 6 + len(code_lines) * 4.4 + choice_rows * 5.2 + 4
            if code_lines and needed < 200 and pdf.get_y() + needed > pdf.page_break_trigger:
                pdf.add_page()  # keep a question, its code and its choices on one page
            pdf.multi_cell(width, 5.4, pdf_safe(prefix + question), new_x="LMARGIN", new_y="NEXT")
            if code_lines:
                # code in a monospaced font, indented, with a grey bar on the left
                pdf.set_font("Courier", "", 9)
                top = pdf.get_y() + 1
                pdf.set_y(top)
                for line in code_lines:
                    pdf.set_x(pdf.l_margin + 14)
                    pdf.cell(width - 14, 4.4, pdf_safe(line.replace("\t", "    ")), new_x="LMARGIN", new_y="NEXT")
                pdf.set_draw_color(150, 150, 150)
                pdf.set_line_width(0.5)
                if pdf.get_y() > top:  # a very long block may still cross a page
                    pdf.line(pdf.l_margin + 11.5, top, pdf.l_margin + 11.5, pdf.get_y())
                pdf.set_line_width(0.2)
                pdf.set_y(pdf.get_y() + 1.5)
                pdf.set_font("Helvetica", "", 10)
            if entry["item_type"] == "mcq":
                for index, choice in enumerate(entry["choices"]):
                    pdf.set_x(pdf.l_margin + 12)
                    pdf.multi_cell(width - 12, 5.2, pdf_safe(f"{LETTERS[index]}. {choice}"), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)
    _prepared_by(pdf, width, prep)
    return bytes(pdf.output())


def usage_csv(rows: list) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["used_at", "item_id", "topic", "difficulty", "test_id", "test_title",
                     "sets", "used_by", "question"])
    for r in rows:
        writer.writerow([r["used_at"], r["item_id"], r["topic_name"], r["difficulty"],
                         r["test_id"], r["test_title"], r["set_label"], r["used_by_name"],
                         r["stem"]])
    return buffer.getvalue()
