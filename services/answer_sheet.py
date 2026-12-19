"""Printable bubble answer sheet, and reading a photo or scan of a filled one.

The same layout (positions in millimetres on an A4 page) is used to draw the
PDF and to read it back, so the two always agree.

How reading works, step by step:
1. Find the four black corner squares in the photo.
2. Straighten the page with a perspective transform (Pillow does the pixel
   work), so every bubble is back at its known position.
3. Read the small code squares at the top: which exam session and page this is.
4. Measure how dark each bubble is. One clearly dark bubble in a row is the
   answer; none is blank; two or more are flagged for the instructor.
5. Cut out each identification box as a small picture for the instructor to mark.

Only Pillow is needed, which the app already uses.
"""
import io
from dataclasses import dataclass, field

from fpdf import FPDF
from PIL import Image, ImageOps

from models.exceptions import ValidationError

PAGE_W, PAGE_H = 210.0, 297.0
MARK = 8.0                                   # corner square size (mm)
MARK_CENTERS = ((14.0, 14.0), (196.0, 14.0), (14.0, 283.0), (196.0, 283.0))
CODE_BITS = 16                               # 12 bits session id, 2 bits page, 2 bits check
CODE_Y, CODE_X0, CODE_STEP, CODE_SIZE = 14.0, 44.0, 8.0, 3.4
BUBBLE_R = 2.1
BUBBLE_STEP = 7.0
SET_Y, TENS_Y, ONES_Y = 50.0, 60.0, 68.0
HEADER_BUBBLE_X0 = 46.0
AREA_TOP, AREA_BOTTOM = 82.0, 274.0
COLUMNS_X = (14.0, 76.0, 138.0)
COLUMN_W = 58.0
ROW_H, WRITE_H, HEAD_H = 6.2, 11.0, 6.5
LETTERS = "ABCDEF"
SCALE = 5.0                                  # pixels per mm on the straightened page


@dataclass
class Row:
    no: int
    kind: str                                 # "choice" or "write"
    x: float
    y: float
    options: list = field(default_factory=list)   # labels printed in the bubbles
    values: list = field(default_factory=list)    # what each bubble means ("A".., "True")

    def centers(self):
        return [(self.x + 10.0 + i * BUBBLE_STEP, self.y) for i in range(len(self.options))]

    def box(self):
        return (self.x + 8.0, self.y - WRITE_H / 2 + 1.0, COLUMN_W - 9.0, WRITE_H - 2.0)


@dataclass
class Page:
    index: int
    rows: list = field(default_factory=list)
    heads: list = field(default_factory=list)      # (text, x, y)


def build_layout(test: dict) -> list:
    """Pages of rows for a generated test. Every set has the same parts in the
    same order, so one sheet works for all sets."""
    sets = test["sets"]
    if not sets:
        raise ValidationError("This test has no sets.")
    kinds = [e["item_type"] for e in sets[0]["items"]]
    for s in sets[1:]:
        if [e["item_type"] for e in s["items"]] != kinds:
            raise ValidationError("The sets of this test do not share the same parts, so one answer sheet cannot fit them.")
    max_choices = max([len(e.get("choices") or []) for s in sets for e in s["items"]
                       if e["item_type"] == "mcq"] or [4])
    max_choices = min(max(max_choices, 2), len(LETTERS))
    titles = {"tf": "True or False", "mcq": "Multiple choice", "identification": "Identification"}

    pages, col, y = [Page(0)], 0, AREA_TOP

    def room(height):
        nonlocal col, y
        if y + height > AREA_BOTTOM:
            col += 1
            y = AREA_TOP
            if col == len(COLUMNS_X):
                pages.append(Page(len(pages)))
                col = 0

    previous = None
    for no, kind in enumerate(kinds, start=1):
        if kind != previous:
            room(HEAD_H + ROW_H)
            pages[-1].heads.append((titles.get(kind, kind), COLUMNS_X[col], y + 1.5))
            y += HEAD_H
            previous = kind
        height = WRITE_H if kind == "identification" else ROW_H
        room(height)
        x, cy = COLUMNS_X[col], y + height / 2
        if kind == "tf":
            pages[-1].rows.append(Row(no, "choice", x, cy, ["T", "F"], ["True", "False"]))
        elif kind == "mcq":
            letters = list(LETTERS[:max_choices])
            pages[-1].rows.append(Row(no, "choice", x, cy, letters, letters))
        else:
            pages[-1].rows.append(Row(no, "write", x, cy))
        y += height
    if len(pages) > 4:
        raise ValidationError("This test is too long for the answer sheet (4 pages at most).")
    return pages


def code_bits(session_id: int, page: int) -> list:
    value = (session_id % 4096) | (page << 12)
    bits = [(value >> i) & 1 for i in range(14)]
    check = sum(bits) % 4
    return bits + [check & 1, (check >> 1) & 1]


def decode_bits(bits: list):
    value = sum(b << i for i, b in enumerate(bits[:14]))
    check = bits[14] | (bits[15] << 1)
    if sum(bits[:14]) % 4 != check:
        return None
    return value & 4095, value >> 12


# ---- drawing ---------------------------------------------------------------
class _SheetPDF(FPDF):
    pass


def render_pdf(test: dict, session: dict, copies: int = 1, prep: dict = None) -> bytes:
    from services.export_service import pdf_safe
    pages = build_layout(test)
    labels = [s["label"] for s in test["sets"]]
    pdf = _SheetPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(False)
    pdf.set_margins(0, 0, 0)
    for _ in range(max(1, min(int(copies), 200))):
        for page in pages:
            pdf.add_page()
            _draw_page(pdf, page, len(pages), test, session, labels, pdf_safe, prep)
    return bytes(pdf.output())


def _bubble(pdf, x, y, label):
    pdf.set_draw_color(40, 40, 40)
    pdf.set_line_width(0.3)
    pdf.ellipse(x - BUBBLE_R, y - BUBBLE_R, BUBBLE_R * 2, BUBBLE_R * 2, style="D")
    pdf.set_text_color(165, 165, 165)
    pdf.set_font("Helvetica", "", 6.5)
    pdf.set_xy(x - BUBBLE_R, y - 1.6)
    pdf.cell(BUBBLE_R * 2, 3.2, label, align="C")


def _sheet_prepared_by(pdf, prep, safe):
    """Prepared by, signature, name, position and college: right side of the header, clear of the bubbles."""
    if not prep or not prep.get("full_name"):
        return
    x, w = 128, 62
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 7)
    pdf.set_xy(118, 58)
    pdf.cell(20, 3, "Prepared by:")
    if prep.get("signature"):
        try:
            img = Image.open(io.BytesIO(prep["signature"]))
            h = 8.0
            sw = min(40.0, h * img.width / img.height)
            h = sw * img.height / img.width
            pdf.image(io.BytesIO(prep["signature"]), x=x + (w - sw) / 2, y=69.2 - h, w=sw, h=h)
        except Exception:  # noqa: BLE001 - a bad picture must not stop the sheet
            pass
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_xy(x, 69.2)
    pdf.cell(w, 3.4, safe(prep["full_name"].upper())[:48], align="C")
    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.2)
    pdf.line(x + 4, 72.7, x + w - 4, 72.7)
    pdf.set_font("Helvetica", "", 6.5)
    pdf.set_xy(x - 6, 73.2)
    pdf.cell(w + 12, 2.8, safe(", ".join(filter(None, [prep.get("position"), prep.get("department")])))[:70], align="C")
    if prep.get("college"):
        pdf.set_xy(x - 6, 75.8)
        pdf.cell(w + 12, 2.8, safe(prep["college"])[:70], align="C")


def _draw_page(pdf, page, page_count, test, session, labels, safe, prep=None):
    pdf.set_fill_color(0, 0, 0)
    for cx, cy in MARK_CENTERS:
        pdf.rect(cx - MARK / 2, cy - MARK / 2, MARK, MARK, style="F")
    for i, bit in enumerate(code_bits(session["id"], page.index)):
        x = CODE_X0 + i * CODE_STEP
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.2)
        pdf.rect(x - CODE_SIZE / 2, CODE_Y - CODE_SIZE / 2, CODE_SIZE, CODE_SIZE,
                 style="F" if bit else "D")

    pdf.set_text_color(0, 0, 0)
    if prep and (prep.get("school") or prep.get("college")):
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_xy(54, 17)
        pdf.cell(102, 3.5, safe(" | ".join(filter(None, [prep.get("school"), prep.get("college")])))[:110], align="C")
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_xy(22, 21)
    pdf.cell(166, 6, safe(f"Answer sheet: {test['title']}"), align="C")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_xy(22, 27)
    pdf.cell(166, 4, safe(f"{session['name']}  |  Code {session['code']}  |  Page {page.index + 1} of {page_count}"), align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(14, 34)
    pdf.cell(182, 6, "Name: ________________________________________   Section: ______________   Date: ____________")

    pdf.set_font("Helvetica", "B", 9)
    for text, y in (("Set", SET_Y), ("Class no. tens", TENS_Y), ("Class no. ones", ONES_Y)):
        pdf.set_xy(14, y - 2)
        pdf.cell(26, 4, text)
    pdf.set_font("Helvetica", "", 6.5)
    pdf.set_text_color(90, 90, 90)
    pdf.set_xy(14, SET_Y + 1.6)
    pdf.cell(30, 3, "(on your test paper)")
    for i, label in enumerate(labels):
        _bubble(pdf, HEADER_BUBBLE_X0 + i * BUBBLE_STEP, SET_Y, label)
    for d in range(10):
        _bubble(pdf, HEADER_BUBBLE_X0 + d * BUBBLE_STEP, TENS_Y, str(d))
        _bubble(pdf, HEADER_BUBBLE_X0 + d * BUBBLE_STEP, ONES_Y, str(d))
    pdf.set_text_color(60, 60, 60)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.set_xy(118, 43)
    pdf.multi_cell(78, 3.4, "Shade the SET written on your test paper and your class number "
                   "(for example 07). Shade ONE circle fully per item with a dark pen. Write "
                   "identification answers inside the box. Do not fold; keep the four black squares clear.")
    _sheet_prepared_by(pdf, prep, safe)

    pdf.set_draw_color(200, 200, 200)
    pdf.line(14, AREA_TOP - 2.6, 196, AREA_TOP - 2.6)
    for text, x, y in page.heads:
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_xy(x, y - 1.5)
        pdf.cell(COLUMN_W, 4, safe(text))
    for row in page.rows:
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_xy(row.x, row.y - 2)
        pdf.cell(7, 4, f"{row.no}.", align="R")
        if row.kind == "choice":
            for (cx, cy), label in zip(row.centers(), row.options):
                _bubble(pdf, cx, cy, label)
        else:
            bx, by, bw, bh = row.box()
            pdf.set_draw_color(90, 90, 90)
            pdf.set_line_width(0.25)
            pdf.rect(bx, by, bw, bh, style="D")


# ---- practice sheet (shown on a screen, so the scanner can be tried without printing) ----
PRACTICE_CLASS_NO = 99


def practice_answers(entries: list, seed: int, right_share: float = 0.75) -> dict:
    """Pretend answers: most right, some wrong, so the score shows the scanner really checks."""
    import random
    rng = random.Random(seed)
    out = {}
    for e in entries:
        if e["item_type"] == "identification":
            out[e["no"]] = e["answer"] if rng.random() < right_share else "not sure"
            continue
        if e["item_type"] == "tf":
            options, right = ["True", "False"], e["answer"]
        else:
            from services.exam_service import right_letter
            options = list(LETTERS[:len(e.get("choices") or [])] or "ABCD")
            right = right_letter(e)
        out[e["no"]] = right if rng.random() < right_share else rng.choice([o for o in options if o != right])
    return out


def practice_svg(test: dict, session: dict, page_index: int, label: str, answers: dict,
                 class_no: int = PRACTICE_CLASS_NO, name: str = "Practice sheet") -> str:
    """One page of a filled answer sheet as SVG (units are mm), drawn from the same layout as the PDF."""
    from html import escape
    page = build_layout(test)[page_index]
    labels = [st["label"] for st in test["sets"]]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 210 297" role="img" '
           f'aria-label="Practice answer sheet, Set {escape(label)}, page {page_index + 1}">',
           '<rect width="210" height="297" fill="#fff"/>']
    for cx, cy in MARK_CENTERS:
        out.append(f'<rect x="{cx - MARK / 2}" y="{cy - MARK / 2}" width="{MARK}" height="{MARK}" fill="#000"/>')
    for i, bit in enumerate(code_bits(session["id"], page.index)):
        x = CODE_X0 + i * CODE_STEP - CODE_SIZE / 2
        out.append(f'<rect x="{x}" y="{CODE_Y - CODE_SIZE / 2}" width="{CODE_SIZE}" height="{CODE_SIZE}" '
                   f'fill="{"#000" if bit else "#fff"}" stroke="#000" stroke-width="0.2"/>')

    def text(x, y, t, size=3, weight="normal", anchor="start", fill="#000", family="Helvetica, Arial, sans-serif"):
        out.append(f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}" fill="{fill}">{escape(str(t))}</text>')

    def bubble(x, y, lab, filled):
        out.append(f'<circle cx="{x}" cy="{y}" r="{BUBBLE_R}" fill="{"#111" if filled else "#fff"}" stroke="#282828" stroke-width="0.3"/>')
        if not filled:
            text(x, y + 0.8, lab, 2.3, anchor="middle", fill="#a5a5a5")

    text(105, 25.5, f"PRACTICE SHEET: {test['title']}", 3.9, "bold", "middle")
    text(105, 30.5, f"{session['name']}  |  Code {session['code']}  |  Page {page.index + 1}", 2.9, anchor="middle")
    text(14, 41, f"Name:  {name[:40]}", 3.4, family="'Segoe Print', 'Comic Sans MS', cursive")
    for t, y in (("Set", SET_Y), ("Class no. tens", TENS_Y), ("Class no. ones", ONES_Y)):
        text(14, y + 1, t, 3, "bold")
    for i, lab in enumerate(labels):
        bubble(HEADER_BUBBLE_X0 + i * BUBBLE_STEP, SET_Y, lab, lab == label)
    for d in range(10):
        bubble(HEADER_BUBBLE_X0 + d * BUBBLE_STEP, TENS_Y, str(d), d == class_no // 10)
        bubble(HEADER_BUBBLE_X0 + d * BUBBLE_STEP, ONES_Y, str(d), d == class_no % 10)
    out.append(f'<line x1="14" y1="{AREA_TOP - 2.6}" x2="196" y2="{AREA_TOP - 2.6}" stroke="#c8c8c8" stroke-width="0.3"/>')
    for t, x, y in page.heads:
        text(x, y + 1.4, t, 2.9, "bold")
    for row in page.rows:
        text(row.x + 7, row.y + 1, f"{row.no}.", 2.9, "bold", "end")
        given = answers.get(row.no)
        if row.kind == "choice":
            for (cx, cy), lab, value in zip(row.centers(), row.options, row.values):
                bubble(cx, cy, lab, value == given)
        else:
            bx, by, bw, bh = row.box()
            out.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" fill="#fff" stroke="#5a5a5a" stroke-width="0.25"/>')
            if given:
                size = min(4.6, (bw - 4) / (len(given[:30]) * 0.55))     # long answers get smaller writing
                text(bx + 2, by + bh / 2 + 1.8, given[:30], round(size, 2), "bold", fill="#0a1240",
                     family="'Segoe Print', 'Comic Sans MS', cursive")
    out.append("</svg>")
    return "".join(out)


# ---- reading -----------------------------------------------------------------
@dataclass
class SheetRead:
    session_id: int | None
    page: int | None
    set_label: str | None
    class_no: int | None
    answers: dict                 # no -> {"given", "flag", "image"}
    problems: list


def open_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        return img.convert("L")
    except Exception:
        raise ValidationError("This file is not a picture that can be read.") from None


def images_from_upload(filename: str, data: bytes) -> list:
    """A photo gives one image; a scanned PDF gives the picture on each page."""
    if filename.lower().endswith(".pdf") or data[:4] == b"%PDF":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            out = []
            for page in reader.pages:
                pics = sorted(page.images, key=lambda p: len(p.data), reverse=True)
                if pics:
                    out.append(open_image(pics[0].data))
        except Exception:
            raise ValidationError("This PDF could not be read.") from None
        if not out:
            raise ValidationError("This PDF has no scanned pages in it. Upload photos or a scan instead.")
        return out
    return [open_image(data)]


def _otsu(img: Image.Image) -> int:
    hist = img.histogram()
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    best, threshold, w_b, sum_b = -1.0, 128, 0, 0
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, threshold = between, t
    return threshold


def _components(mask: bytes, w: int, h: int) -> list:
    """Connected dark areas from run lengths: [(min_x, min_y, max_x, max_y, pixels)]."""
    parent = []

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    boxes, prev = [], []
    for y in range(h):
        row = mask[y * w:(y + 1) * w]
        runs, x = [], 0
        while True:
            start = row.find(b"\xff", x)
            if start < 0:
                break
            end = row.find(b"\x00", start)
            end = w if end < 0 else end
            label = len(parent)
            parent.append(label)
            boxes.append([start, y, end - 1, y, end - start])
            for ps, pe, pl in prev:
                if ps <= end - 1 and pe >= start:
                    ra, rb = find(pl), find(label)
                    if ra != rb:
                        parent[rb] = ra
            runs.append((start, end - 1, label))
            x = end
        prev = runs
    merged = {}
    for label, b in enumerate(boxes):
        root = find(label)
        m = merged.get(root)
        if m is None:
            merged[root] = list(b)
        else:
            m[0], m[1] = min(m[0], b[0]), min(m[1], b[1])
            m[2], m[3] = max(m[2], b[2]), max(m[3], b[3])
            m[4] += b[4]
    return list(merged.values())


def find_marks(img: Image.Image):
    """Centres of the four corner squares (TL, TR, BL, BR) in img's pixels."""
    small = img.copy()
    small.thumbnail((800, 800))
    k = img.width / small.width
    t = _otsu(small)
    mask = small.point(lambda v: 255 if v < t else 0).tobytes()
    candidates = []
    for x0, y0, x1, y1, n in _components(mask, small.width, small.height):
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        if bw < 6 or bh < 6 or not 0.6 <= bw / bh <= 1.65:
            continue
        if n / (bw * bh) < 0.6 or max(bw, bh) > small.width * 0.12:  # a tilted square fills less of its box
            continue
        candidates.append(((x0 + x1) / 2, (y0 + y1) / 2, n))
    if len(candidates) < 4:
        return None
    biggest = max(c[2] for c in candidates)
    big = [c for c in candidates if c[2] >= biggest * 0.35]
    if len(big) < 4:
        return None
    tl = min(big, key=lambda c: c[0] + c[1])
    br = max(big, key=lambda c: c[0] + c[1])
    tr = max(big, key=lambda c: c[0] - c[1])
    bl = max(big, key=lambda c: c[1] - c[0])
    if len({tl, tr, bl, br}) < 4:
        return None
    return [(c[0] * k, c[1] * k) for c in (tl, tr, bl, br)]


def _solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise ValidationError("The four corner squares could not be lined up.")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def perspective_coeffs(dst_pts, src_pts):
    """Coefficients for Image.transform(PERSPECTIVE): output (dst) pixel -> input (src) pixel."""
    a, b = [], []
    for (x, y), (u, v) in zip(dst_pts, src_pts):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y]); b.append(v)
    return _solve(a, b)


def straighten(img: Image.Image):
    marks = find_marks(img)
    if marks is None:
        return None
    dst = [(x * SCALE, y * SCALE) for x, y in MARK_CENTERS]
    coeffs = perspective_coeffs(dst, marks)
    size = (int(PAGE_W * SCALE), int(PAGE_H * SCALE))
    return img.transform(size, Image.PERSPECTIVE, coeffs, Image.BILINEAR, fillcolor=255)


def _circle_offsets(radius_px):
    r2 = radius_px * radius_px
    rng = range(-int(radius_px), int(radius_px) + 1)
    return [(dx, dy) for dy in rng for dx in rng if dx * dx + dy * dy <= r2]


_INNER = _circle_offsets(BUBBLE_R * SCALE * 0.62)


def _darkness(px, w, h, cx_mm, cy_mm, white, offsets=_INNER):
    cx, cy = cx_mm * SCALE, cy_mm * SCALE
    total, count = 0, 0
    for dx, dy in offsets:
        x, y = int(cx + dx), int(cy + dy)
        if 0 <= x < w and 0 <= y < h:
            total += px[x, y]
            count += 1
    if not count:
        return 0.0
    return max(0.0, 1.0 - (total / count) / white)


def _pick(values: list):
    """(index or None, flag) from the darkness of the bubbles in one row."""
    order = sorted(range(len(values)), key=lambda i: values[i], reverse=True)
    top = values[order[0]]
    second = values[order[1]] if len(order) > 1 else 0.0
    if top < 0.30:
        return None, ""
    if second >= 0.38 and top - second < 0.2:
        return None, "more than one shaded"
    if top < 0.42:
        return order[0], "light mark"
    return order[0], ""


def read_sheet(img: Image.Image, test: dict) -> SheetRead:
    page_img = straighten(img)
    if page_img is None:
        return SheetRead(None, None, None, None, {},
                         ["The four black corner squares were not found. Take the photo from above "
                          "with the whole sheet inside the picture, on a plain surface."])
    px, w, h = page_img.load(), page_img.width, page_img.height
    hist = page_img.histogram()
    seen, white = 0, 255
    for v in range(255, -1, -1):                 # brightest 40% of pixels = paper
        seen += hist[v]
        if seen >= w * h * 0.4:
            white = max(v, 60)
            break
    problems = []
    square = _circle_offsets(CODE_SIZE * SCALE * 0.3)
    bits = [1 if _darkness(px, w, h, CODE_X0 + i * CODE_STEP, CODE_Y, white, square) > 0.5 else 0
            for i in range(CODE_BITS)]
    decoded = decode_bits(bits)
    session_id, page_no = decoded if decoded else (None, None)
    if decoded is None:
        problems.append("The code at the top could not be read.")

    labels = [s["label"] for s in test["sets"]]
    set_vals = [_darkness(px, w, h, HEADER_BUBBLE_X0 + i * BUBBLE_STEP, SET_Y, white) for i in range(len(labels))]
    i, flag = _pick(set_vals)
    set_label = labels[i] if i is not None and not flag.startswith("more") else None
    if set_label is None:
        problems.append("The set was not shaded clearly.")
    digits = []
    for y in (TENS_Y, ONES_Y):
        vals = [_darkness(px, w, h, HEADER_BUBBLE_X0 + d * BUBBLE_STEP, y, white) for d in range(10)]
        d, flag = _pick(vals)
        digits.append(d if d is not None and not flag.startswith("more") else None)
    class_no = digits[0] * 10 + digits[1] if None not in digits else None
    if class_no is None:
        problems.append("The class number was not shaded clearly.")

    answers = {}
    layout = build_layout(test)
    page = layout[page_no] if page_no is not None and page_no < len(layout) else layout[0]
    for row in page.rows:
        if row.kind == "choice":
            vals = [_darkness(px, w, h, cx, cy, white) for cx, cy in row.centers()]
            idx, flag = _pick(vals)
            answers[row.no] = {"given": row.values[idx] if idx is not None else "", "flag": flag, "image": None}
        else:
            bx, by, bw, bh = row.box()
            crop = page_img.crop((int(bx * SCALE) + 3, int(by * SCALE) + 3,
                                  int((bx + bw) * SCALE) - 3, int((by + bh) * SCALE) - 3))
            ink = sum(crop.histogram()[: int(white * 0.55)]) / max(1, crop.width * crop.height)
            buf = io.BytesIO()
            crop.save(buf, "PNG", optimize=True)
            answers[row.no] = {"given": "", "flag": "" if ink > 0.004 else "blank",
                               "image": buf.getvalue() if ink > 0.004 else None}
    return SheetRead(session_id, page_no, set_label, class_no, answers, problems)
