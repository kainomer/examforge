"""Read exam questions from an uploaded Word, PowerPoint, PDF, Excel or text file.

Documents (.docx, .pptx, .pdf, .txt) use a simple numbered format that teachers
already use for quizzes:

    1. Which function returns the length of a list?
    a. len()
    b. size()
    c. count()
    Answer: a

    2. A Python list can hold values of different types.
    Answer: True

    3. What keyword starts a function definition?
    Answer: def

    4. What is a stack? (Last In, First Out data structure)

The answer may also sit in brackets right after the question mark, as in 4.

A question with choices is multiple choice, an answer of True or False makes it
true or false, and anything else is identification. "Difficulty:" and "Bloom:"
lines under a question override the defaults chosen on the upload form.

Excel (.xlsx) files use one row per question with the columns
Question, A, B, C, D, Answer and optional Difficulty, Bloom, Points and Topic.

Lecture notes with no Answer lines are also accepted. When no question in a
document has an answer, every "Term: description" line (for example
"Request Dispatch: Client sends an XML message over HTTP") becomes a question
whose answer is the term, taken straight from the file. With four or more terms
the questions are multiple choice and the other terms are the wrong choices;
with fewer they are identification. No AI is used, so nothing is made up.

Word, PowerPoint and Excel files are ZIP archives of XML, so they are read with
the standard library (zipfile + ElementTree). PDF text is read with pypdf.
The rows returned here go through the normal six-stage pipeline, which checks
every question and reports rejected rows with their number.
"""
import random
import re
import zipfile
from io import BytesIO
from xml.etree import ElementTree

from models.exceptions import ValidationError

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
ACCEPTED = (".docx", ".pptx", ".pdf", ".xlsx", ".txt")
ACCEPT_ATTR = ",".join(ACCEPTED)  # for <input type="file" accept="...">
LETTERS = "abcdefgh"

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SLIDE_RE = re.compile(r"ppt/slides/slide(\d+)\.xml$")

_QUESTION_RE = re.compile(r"^\s*(?:Q\s*)?(\d{1,3})\s*[.)]\s*(.+)$", re.I)
_CHOICE_RE = re.compile(r"^\s*\(?([A-Ha-h])\s*[.)]\s*(.+)$")
_FIELD_RE = re.compile(r"^\s*(answer|ans|correct answer|key|difficulty|bloom|points)\s*[:=\-]\s*(.*)$", re.I)
_TRUE_FALSE = {"true": "True", "t": "True", "false": "False", "f": "False"}


def extension(filename: str) -> str:
    name = (filename or "").lower().strip()
    return name[name.rfind("."):] if "." in name else ""


def read_question_file(filename: str, data: bytes, topic: str, difficulty: str = "average",
                       bloom: str = "remember") -> list:
    """Turn an uploaded file into pipeline rows, or raise ValidationError with a clear reason."""
    ext = extension(filename)
    if ext not in ACCEPTED:
        raise ValidationError("Upload a Word (.docx), PowerPoint (.pptx), PDF, Excel (.xlsx) or text (.txt) "
                              "file. Old .doc, .ppt and .xls files must be saved in the new format first.")
    if not data:
        raise ValidationError("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError("The file is larger than 10 MB.")
    defaults = {"topic": topic, "difficulty": difficulty, "bloom": bloom}
    if ext == ".xlsx":
        rows = _excel_rows(data, defaults)
    else:
        text = _document_text(data, ext)
        rows = parse_questions(text, defaults)
        if not any(r["answer"] for r in rows):
            if looks_like_notes(rows, text):
                rows = questions_from_notes(text, defaults) or rows  # lecture notes: make the questions
            elif any(not r.get("_problem") for r in rows):
                # Written questions with no answers: say so instead of inventing questions from them.
                first = next(r for r in rows if not r.get("_problem"))
                raise ValidationError(
                    f"{sum(1 for r in rows if not r.get('_problem'))} question(s) were found, but none has an "
                    f"answer (the first is \"{first['stem'][:70]}\"). Add an \"Answer:\" line under each "
                    "question, or put the answer in brackets after the question mark, for example "
                    "\"1. What is a stack? (Last In, First Out data structure)\". Nothing was saved.")
    if not rows:
        raise ValidationError("No questions were found. Number each question (1. 2. 3.), put choices "
                              "on their own lines (a. b. c.) and add an \"Answer:\" line, or upload notes "
                              "with \"Term: description\" lines. Download the template to see an example.")
    if not any(r["answer"] for r in rows):
        raise ValidationError("No answers were found. Add an \"Answer:\" line under each question, or write "
                              "your notes as \"Term: description\" lines (for example \"WSDL: describes what "
                              "a web service offers\") so NexTest can make the questions and answers.")
    return rows


def looks_like_notes(rows: list, text: str) -> bool:
    """Lecture notes ("Term: description" lines), not a list of written questions.

    Numbered lines that ask something ("?") are questions, so they are never turned into
    "Which term matches..." questions; neither is a list where most lines are not notes."""
    questions = [r for r in rows if not r.get("_problem")]
    if any("?" in r["stem"] for r in rows):  # includes lines that look like questions but had a problem
        return False
    return len(note_pairs(text)) >= 0.8 * len(questions)


def made_from_notes(rows: list) -> bool:
    """True when the rows were made from lecture notes rather than written questions."""
    return bool(rows) and all(r.get("_from_notes") for r in rows)


# ---- documents ---------------------------------------------------------------

def _document_text(data: bytes, ext: str) -> str:
    if ext == ".txt":
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("cp1252", errors="replace")
    if ext == ".pdf":
        return _pdf_text(data)
    archive = _open_zip(data, ext)
    with archive:
        if ext == ".docx":
            if "word/document.xml" not in archive.namelist():
                raise ValidationError("This .docx file has no text.")
            return _xml_lines(archive.read("word/document.xml"), _W + "p", _W + "t")
        slides = sorted((int(m.group(1)), name) for name in archive.namelist() if (m := _SLIDE_RE.search(name)))
        if not slides:
            raise ValidationError("This .pptx file has no slides.")
        return "\n".join(_xml_lines(archive.read(name), _A + "p", _A + "t") for _, name in slides)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError, KeyError) as exc:
        raise ValidationError("This PDF could not be opened. Save it again and retry.") from exc
    if not text.strip():
        raise ValidationError("This PDF has no readable text (it may be a scanned picture). "
                              "Upload the Word file instead.")
    return text


def _open_zip(data: bytes, ext: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile:
        raise ValidationError(f"This {ext} file could not be opened. Save it again and retry.") from None


def _xml(data: bytes):
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise ValidationError("The file's contents could not be read.") from None


def _xml_lines(xml: bytes, para_tag: str, text_tag: str) -> str:
    root = _xml(xml)
    lines = ("".join(node.text or "" for node in para.iter(text_tag)).strip() for para in root.iter(para_tag))
    return "\n".join(line for line in lines if line)


_HEADING_COUNT_RE = re.compile(r"\s*[\u2013\u2014:-]?\s*\(?\d+\s*(?:questions?|items?)\)?\s*$", re.I)


def clean_heading(line: str) -> str:
    """ "OOP Concepts \u2014 20 Questions" -> "OOP Concepts"."""
    name = _HEADING_COUNT_RE.sub("", line).strip(" \t-\u2013\u2014:#*")
    return " ".join(name.split())


def parse_questions(text: str, defaults: dict) -> list:
    """Parse the numbered question format described at the top of this module.

    A plain line between questions (no number, no question mark), such as
    "OOP Concepts \u2014 20 Questions", is kept as the heading of the questions below it."""
    rows, current, heading = [], None, ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        field = _FIELD_RE.match(line)
        if field and current is not None:
            key = field.group(1).lower()
            key = "answer" if key in ("ans", "correct answer", "key") else key
            current[key] = field.group(2).strip()
            continue
        choice = _CHOICE_RE.match(line)
        if choice and current is not None and "answer" not in current:
            current["choices"].append(choice.group(2).strip())
            continue
        question = _QUESTION_RE.match(line)
        if not question and split_inline_answer(line)[1]:
            # "What is a stack? (LIFO)" with no number in front (numbers are often lost when a
            # list is copied from a web page): the question and its answer are both there.
            stem, answer = split_inline_answer(line)
            current = {"number": len(rows) + 1, "stem": stem, "answer": answer, "inline": True,
                       "choices": [], "heading": heading}
            rows.append(current)
            continue
        if not question and "?" in line and (current is None or current.get("answer") or current["choices"]
                                             or current["stem"].rstrip().endswith("?")):
            # Looks like a question but has no number, so it would be silently lost: report it.
            rows.append({"stem": line, "choices": [], "_problem":
                         "Not read as a question: put a number in front (1. 2. 3.) and add its answer."})
            current = rows[-1]
            continue
        if question:
            current = {"number": int(question.group(1)), "stem": question.group(2).strip(), "choices": [],
                       "heading": heading}
            stem, answer = split_inline_answer(current["stem"])
            if answer:
                current["stem"], current["answer"], current["inline"] = stem, answer, True
            rows.append(current)
        elif ("?" not in line and 2 < len(clean_heading(line)) <= 80
              and (current is None or "answer" in current or current["choices"]
                   or current["stem"].rstrip().endswith("?") or _HEADING_COUNT_RE.search(line))):
            heading = clean_heading(line)  # a section title for the questions that follow
        elif current is not None and not current["choices"] and "answer" not in current:
            current["stem"] += " " + line  # a question that wraps onto the next line
    return [_row(q, defaults, index) for index, q in enumerate(rows, start=1)]


def split_inline_answer(text: str) -> tuple:
    """ "What is a stack? (Last In, First Out data structure)" -> (question, answer).

    The answer is everything inside the brackets that follow the first "? (", so an
    answer with its own brackets, such as "(First In, First Out (FIFO))", stays whole.
    Returns (text, "") when the line has no answer in brackets."""
    text = text.strip()
    at = text.find("? (")
    if at == -1 or not text.endswith(")"):
        return text, ""
    answer = text[at + 3:-1].strip()
    if answer.count("(") != answer.count(")") or not answer:
        return text, ""
    return text[:at + 1], answer


def _row(q: dict, defaults: dict, index: int) -> dict:
    choices = [c for c in q.get("choices", []) if c]
    answer = (q.get("answer") or "").strip()
    if choices:
        item_type = "mcq"
        if len(answer) == 1 and answer.lower() in LETTERS[:len(choices)]:
            answer = choices[LETTERS.index(answer.lower())]
        elif (m := re.match(r"^\(?([a-h])[.)]\s*(.*)$", answer, re.I)) and m.group(1).lower() in LETTERS[:len(choices)]:
            answer = choices[LETTERS.index(m.group(1).lower())]
    elif answer.lower() in _TRUE_FALSE:
        item_type, answer = "tf", _TRUE_FALSE[answer.lower()]
    else:
        item_type = "identification"
    extra = {"_problem": q["_problem"]} if q.get("_problem") else {}
    if q.get("heading"):
        extra["_heading"] = q["heading"]
    if q.get("inline") and not choices:
        extra["_inline"] = True
    return {**extra, "item_type": item_type, "topic": q.get("topic") or defaults["topic"], "stem": q["stem"],
            "choices": "|".join(choices), "answer": answer,
            "difficulty": (q.get("difficulty") or defaults["difficulty"]).lower(),
            "bloom": (q.get("bloom") or defaults["bloom"]).lower(), "points": q.get("points") or "1",
            "source": "file", "_row": index}


def make_multiple_choice(rows: list) -> int:
    """Turn questions whose answer was written in brackets into multiple choice.

    The wrong choices are three other answers from the same upload, so nothing is made
    up. Needs at least four such questions. Returns how many were changed."""
    pool = [r for r in rows if r.get("_inline") and r["item_type"] == "identification" and r["answer"]]
    answers = list(dict.fromkeys(r["answer"] for r in pool))
    if len(answers) < 4:
        return 0
    for r in pool:
        rng = random.Random(r["stem"].lower())  # same file, same choices
        choices = rng.sample([a for a in answers if a != r["answer"]], 3) + [r["answer"]]
        rng.shuffle(choices)
        r["item_type"], r["choices"] = "mcq", "|".join(choices)
    return len(pool)


def headings(rows: list) -> list:
    """Section titles found in the file, in order, each once."""
    return list(dict.fromkeys(r["_heading"] for r in rows if r.get("_heading")))


# ---- questions made from lecture notes -----------------------------------------

# "Term: description", "Term - description" or "Term – description", with an optional
# bullet or number in front. The term is short; the description is a real sentence.
_NOTE_RE = re.compile(r"^\s*(?:[-*\u2022\u25aa\u25cf\u2023>]+|\(?\d{1,3}[.)]|[A-Za-z][.)])?\s*"
                      r"(?P<term>[^:\u2013\u2014]{2,60}?)\s*(?::|\s[-\u2013\u2014]\s|[\u2013\u2014])\s*"
                      r"(?P<desc>\S.{11,})$")
_NOT_TERMS = {"answer", "ans", "difficulty", "bloom", "points", "note", "notes", "example", "e.g", "eg",
              "source", "reference", "references", "http", "https", "slide", "page", "part", "figure"}
MAX_DESCRIPTION = 260


def note_pairs(text: str) -> list:
    """(term, description) pairs found in lecture notes, in file order, each term once."""
    pairs, seen = [], set()
    for raw in (text or "").splitlines():
        m = _NOTE_RE.match(raw.strip())
        if not m:
            continue
        term = " ".join(m.group("term").split()).strip(" .,;*\"'")
        desc = " ".join(m.group("desc").split())
        words = term.split()
        if not 1 <= len(words) <= 7 or term.endswith("?") or term.lower().rstrip(".") in _NOT_TERMS:
            continue
        if not any(ch.isalpha() for ch in term) or term.lower() in seen:
            continue
        if len(desc) > MAX_DESCRIPTION:  # keep the first sentence or two
            cut = max(desc.rfind(". ", 0, MAX_DESCRIPTION), desc.rfind("; ", 0, MAX_DESCRIPTION))
            desc = desc[:cut + 1] if cut > 40 else desc[:MAX_DESCRIPTION].rsplit(" ", 1)[0] + "..."
        # do not give the answer away inside the question
        desc = re.sub(re.escape(term), "_____", desc, flags=re.I)
        seen.add(term.lower())
        pairs.append((term, desc))
    return pairs


def questions_from_notes(text: str, defaults: dict) -> list:
    """Make one question per "Term: description" line. The answer is the term itself.
    With four or more terms the question is multiple choice and three other terms
    from the same file are the wrong choices (picked the same way every time)."""
    pairs = note_pairs(text)
    terms = [t for t, _ in pairs]
    rows = []
    for index, (term, desc) in enumerate(pairs, start=1):
        rng = random.Random(term.lower())  # same file, same questions
        if len(terms) >= 4:
            wrong = rng.sample([t for t in terms if t != term], 3)
            choices = wrong + [term]
            rng.shuffle(choices)
            item_type, stem = "mcq", f"Which term matches this description? \u201c{desc}\u201d"
        else:
            choices, item_type = [], "identification"
            stem = f"What term matches this description? \u201c{desc}\u201d"
        rows.append({"item_type": item_type, "topic": defaults["topic"], "stem": stem,
                     "choices": "|".join(choices), "answer": term,
                     "difficulty": defaults["difficulty"].lower(), "bloom": defaults["bloom"].lower(),
                     "points": "1", "source": "file", "_row": index, "_from_notes": True})
    return rows


# ---- Excel -------------------------------------------------------------------

def _excel_rows(data: bytes, defaults: dict) -> list:
    table = read_xlsx(data)
    if not table:
        return []
    headers = [str(h).strip().lower() for h in table[0]]

    def col(*names):
        for name in names:
            if name in headers:
                return headers.index(name)
        return None

    q_col = col("question", "stem", "questions")
    a_col = col("answer", "correct answer", "key")
    if q_col is None or a_col is None:
        raise ValidationError("The first row of the Excel sheet must have the column names. "
                              "\"Question\" and \"Answer\" are required. Download the Excel template.")
    choice_cols = [i for i in (col(f"{x}", f"choice {x}", f"option {x}") for x in "abcdefgh") if i is not None]
    extra = {k: col(k) for k in ("difficulty", "bloom", "points", "topic")}
    rows = []
    for number, values in enumerate(table[1:], start=2):
        def cell(i):
            return str(values[i]).strip() if i is not None and i < len(values) else ""
        if not any(str(v).strip() for v in values):
            continue
        q = {"stem": cell(q_col), "answer": cell(a_col), "choices": [cell(i) for i in choice_cols]}
        q.update({k: cell(i) for k, i in extra.items() if cell(i)})
        row = _row(q, defaults, number)
        rows.append(row)
    return rows


def read_xlsx(data: bytes) -> list:
    """Return the first worksheet of an .xlsx file as a list of rows (lists of strings)."""
    archive = _open_zip(data, ".xlsx")
    with archive:
        names = archive.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in _xml(archive.read("xl/sharedStrings.xml")).iter(_S + "si"):
                shared.append("".join(t.text or "" for t in si.iter(_S + "t")))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise ValidationError("This Excel file has no worksheet.")
        root = _xml(archive.read(sheets[0]))
    table = []
    for row in root.iter(_S + "row"):
        values = {}
        for c in row.iter(_S + "c"):
            index = _column_index(c.get("r", ""), len(values))
            kind = c.get("t")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(_S + "t"))
            else:
                v = c.find(_S + "v")
                text = v.text if v is not None and v.text else ""
                if kind == "s" and text:
                    text = shared[int(text)]
                elif kind == "b":
                    text = "TRUE" if text == "1" else "FALSE"
                elif text.endswith(".0"):
                    text = text[:-2]
            values[index] = text
        if values:
            table.append([values.get(i, "") for i in range(max(values) + 1)])
    return table


def _column_index(ref: str, fallback: int) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return fallback
    index = 0
    for ch in letters.group(0):
        index = index * 26 + (ord(ch) - 64)
    return index - 1


# ---- templates for download ----------------------------------------------------

SAMPLE = [
    ("Which function returns the number of items in a list?", ["len()", "size()", "count()", "length()"], "a"),
    ("A Python list can hold values of different types.", [], "True"),
    ("What keyword starts a function definition in Python?", [], "def"),
]


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _zip(files: dict) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


def word_template() -> bytes:
    """A small .docx with instructions and three sample questions."""
    lines = [("NexTest question file", True),
             ("Number each question. Put choices on their own lines (a. b. c. d.). "
              "End each question with an Answer line. Delete these samples and type your own.", False), ("", False)]
    for n, (stem, choices, answer) in enumerate(SAMPLE, start=1):
        lines.append((f"{n}. {stem}", True))
        lines += [(f"{LETTERS[i]}. {c}", False) for i, c in enumerate(choices)]
        lines += [(f"Answer: {answer}", False), ("", False)]
    paras = "".join(
        f'<w:p><w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}<w:t xml:space="preserve">{_esc(t)}</w:t></w:r></w:p>'
        for t, bold in lines)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{_W[1:-1]}"><w:body>{paras}</w:body></w:document>')
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": doc,
    })


def excel_template() -> bytes:
    """A small .xlsx with the column names and three sample questions."""
    header = ["Question", "A", "B", "C", "D", "Answer", "Difficulty", "Bloom", "Points"]
    data = [header] + [[stem, *(choices + [""] * 4)[:4], answer, "easy", "remember", "1"]
                       for stem, choices, answer in SAMPLE]

    def cell(r, c, text):
        ref = f"{chr(65 + c)}{r}"
        style = ' s="1"' if r == 1 else ""
        return f'<c r="{ref}" t="inlineStr"{style}><is><t>{_esc(text)}</t></is></c>'

    rows = "".join(f'<row r="{r}">' + "".join(cell(r, c, t) for c, t in enumerate(vals) if t) + "</row>"
                   for r, vals in enumerate(data, start=1))
    widths = [60, 16, 16, 16, 16, 12, 12, 12, 8]
    cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, start=1))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             f'<worksheet xmlns="{_S[1:-1]}"><cols>{cols}</cols><sheetData>{rows}</sheetData></worksheet>')
    styles = (f'<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="{_S[1:-1]}">'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
              '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
              '<cellXfs count="2"><xf fontId="0"/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>')
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{_S[1:-1]}" xmlns:r="{rel}">'
        '<sheets><sheet name="Questions" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": styles,
    })
