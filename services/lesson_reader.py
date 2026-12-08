"""Read an uploaded lesson file so the AI can write exam items from it.

Supported files and how each is read:
  * PDF, PNG, JPG, WEBP: sent to Gemini as they are (Gemini reads them natively,
    including scanned pages and pictures of slides).
  * Word (.docx) and PowerPoint (.pptx): these are ZIP archives of XML files,
    so their text is pulled out with the standard library (zipfile + ElementTree).
    No extra packages are needed.
  * Plain text (.txt) and Markdown (.md): decoded as UTF-8.

The result is a Lesson object: either extracted text, or raw bytes plus a MIME
type for Gemini's inline_data part.
"""
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from xml.etree import ElementTree

from models.exceptions import LessonFileError

MAX_LESSON_BYTES = 10 * 1024 * 1024  # 10 MB (Gemini accepts up to 20 MB inline)
MAX_TEXT_CHARS = 60_000             # about 15k words: plenty for one lesson
MIN_TEXT_CHARS = 200                # shorter than this is not enough to write questions from

INLINE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".webp": "image/webp"}
TEXT_TYPES = (".txt", ".md")
OFFICE_TYPES = (".docx", ".pptx")
ACCEPTED = tuple(INLINE_TYPES) + TEXT_TYPES + OFFICE_TYPES
ACCEPT_ATTR = ",".join(ACCEPTED)  # for <input type="file" accept="...">

_W_TEXT = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
_W_PARA = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
_A_TEXT = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"
_A_PARA = "{http://schemas.openxmlformats.org/drawingml/2006/main}p"
_SLIDE_RE = re.compile(r"ppt/slides/slide(\d+)\.xml$")


@dataclass
class Lesson:
    """What the AI receives: text, or file bytes with a MIME type."""

    filename: str
    text: str = ""
    data: bytes = b""
    mime_type: str = ""

    @property
    def is_inline(self) -> bool:
        return bool(self.data)


def extension(filename: str) -> str:
    name = (filename or "").lower().strip()
    return name[name.rfind("."):] if "." in name else ""


def read_lesson(filename: str, data: bytes) -> Lesson:
    """Turn an uploaded file into a Lesson, or raise LessonFileError with a clear reason."""
    ext = extension(filename)
    if ext not in ACCEPTED:
        raise LessonFileError("Upload a PDF, Word (.docx), PowerPoint (.pptx), text (.txt, .md) "
                              "or image (.png, .jpg) file. Old .doc and .ppt files must be saved "
                              "as .docx or .pptx first.")
    if not data:
        raise LessonFileError("The file is empty.")
    if len(data) > MAX_LESSON_BYTES:
        raise LessonFileError("The lesson file is larger than 10 MB. Split it or save a smaller copy.")
    if ext in INLINE_TYPES:
        return Lesson(filename=filename, data=data, mime_type=INLINE_TYPES[ext])
    if ext in TEXT_TYPES:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise LessonFileError("The text file must be saved as UTF-8.") from exc
    else:
        text = _office_text(data, ext)
    return Lesson(filename=filename, text=_check_text(text))


def _check_text(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text or "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < MIN_TEXT_CHARS:
        raise LessonFileError("The file has too little text to write questions from "
                              f"(at least {MIN_TEXT_CHARS} characters are needed).")
    return text[:MAX_TEXT_CHARS]


def _office_text(data: bytes, ext: str) -> str:
    try:
        archive = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise LessonFileError(f"This {ext} file could not be opened. Save it again and retry.") from exc
    with archive:
        if ext == ".docx":
            if "word/document.xml" not in archive.namelist():
                raise LessonFileError("This .docx file has no document text.")
            return _xml_text(archive.read("word/document.xml"), _W_PARA, _W_TEXT)
        slides = sorted((int(m.group(1)), name) for name in archive.namelist()
                        if (m := _SLIDE_RE.search(name)))
        if not slides:
            raise LessonFileError("This .pptx file has no slides.")
        parts = [f"Slide {num}:\n" + _xml_text(archive.read(name), _A_PARA, _A_TEXT) for num, name in slides]
        return "\n\n".join(parts)


def _xml_text(xml: bytes, para_tag: str, text_tag: str) -> str:
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise LessonFileError("The file's contents could not be read.") from exc
    lines = []
    for para in root.iter(para_tag):
        line = "".join(node.text or "" for node in para.iter(text_tag)).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)
