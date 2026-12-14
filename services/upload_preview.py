"""Check an upload before anything is saved, and keep it until the user presses Save.

The Add questions page reads the file (or pasted text) into rows, then shows a preview:
which questions are ready, which need fixing and why, which are copies, and which
headings will become lessons. The rows wait in a small JSON file under the cache
folder (one per upload, named by a random token kept in the user's session) so the
file does not have to be sent again. Save runs the normal six-stage pipeline on them.

The preview page also carries a signed, compressed copy of the same data in its forms
(pack / unpack). On a free host the disk is wiped whenever the server restarts, so if the
JSON file is gone the copy from the page is used instead and nothing the user typed is lost.
The signature (the app's SECRET_KEY) stops anyone from changing the copy by hand.
"""
import json
import secrets
import time
from pathlib import Path

from itsdangerous import BadSignature, URLSafeTimedSerializer

from models.exceptions import InvalidItemError
from models.item import normalize_stem
from pipeline.validate import check_row

KEEP_SECONDS = 6 * 60 * 60  # old previews are cleaned up after six hours


def _folder(cache_dir) -> Path:
    folder = Path(cache_dir) / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(cache_dir, data: dict) -> str:
    """Store one upload and return its token."""
    folder = _folder(cache_dir)
    now = time.time()
    for old in folder.glob("*.json"):  # tidy up previews nobody saved
        try:
            if now - old.stat().st_mtime > KEEP_SECONDS:
                old.unlink()
        except OSError:
            pass
    token = secrets.token_urlsafe(16)
    (folder / f"{token}.json").write_text(json.dumps(data), encoding="utf-8")
    return token


def _signer(secret: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret, salt="upload-preview")


def pack(secret: str, data: dict) -> str:
    """A signed, compressed copy of the upload for the preview page's forms."""
    return _signer(secret).dumps(data)


def unpack(secret: str, blob: str):
    """The upload from a page copy, or None if it is missing, changed or too old."""
    if not blob:
        return None
    try:
        return _signer(secret).loads(blob, max_age=KEEP_SECONDS)
    except (BadSignature, ValueError):
        return None


def load(cache_dir, token: str):
    if not token or not token.replace("-", "").replace("_", "").isalnum():
        return None
    path = _folder(cache_dir) / f"{token}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def discard(cache_dir, token: str) -> None:
    try:
        (_folder(cache_dir) / f"{token}.json").unlink()
    except (OSError, ValueError):
        pass


def check(conn, rows: list) -> list:
    """For every row: ("ready" | "fix" | "copy" | "exists", reason). Nothing is saved."""
    existing = {r[0] for r in conn.execute("SELECT stem_key FROM items")}
    seen, report = {}, []
    for row in rows:
        try:
            check_row(row)
        except InvalidItemError as exc:
            report.append({"row": row, "status": "fix", "reason": exc.message})
            continue
        key = normalize_stem(row["stem"])
        if key in existing:
            report.append({"row": row, "status": "exists", "reason": "Already in the question bank."})
        elif key in seen:
            report.append({"row": row, "status": "copy",
                           "reason": f"Same question as row #{seen[key]}, which will be saved."})
        else:
            seen[key] = row.get("_row", 0)
            report.append({"row": row, "status": "ready", "reason": ""})
    return report


def update(cache_dir, token: str, data: dict) -> str:
    """Write a changed upload back under the same token (a new one if the file is gone)."""
    if load(cache_dir, token) is None:
        return save(cache_dir, data)
    (_folder(cache_dir) / f"{token}.json").write_text(json.dumps(data), encoding="utf-8")
    return token


def edit_row(data: dict, row_no: int, stem: str, answer: str, choices_text: str) -> dict:
    """Fix one question in the preview. The type is worked out again the same way the file
    reader does it: choices make it multiple choice, True/False makes it true or false."""
    from services.question_file import _row
    for index, row in enumerate(data["rows"]):
        if row.get("_row") == row_no:
            choices = [line.strip() for line in (choices_text or "").splitlines() if line.strip()]
            q = {"stem": " ".join((stem or "").split()), "answer": (answer or "").strip(), "choices": choices,
                 "heading": row.get("_heading", ""), "topic": row["topic"], "difficulty": row["difficulty"],
                 "bloom": row["bloom"], "points": row.get("points") or "1"}
            new = _row(q, {"topic": row["topic"], "difficulty": row["difficulty"], "bloom": row["bloom"]}, row_no)
            new.pop("_inline", None)
            data["rows"][index] = new
            return new
    return None


def remove_row(data: dict, row_no: int) -> bool:
    before = len(data["rows"])
    data["rows"] = [r for r in data["rows"] if r.get("_row") != row_no]
    return len(data["rows"]) < before
