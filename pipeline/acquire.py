"""Stage 1: Acquire. Read raw item rows from a CSV file, an upload, Open Trivia DB
or a list (for example seed rows). Every row gets a _row number for error logs."""
import csv
import io
from pathlib import Path

from models.exceptions import ExternalServiceError, PipelineError
from pipeline.base import PipelineStage

EXPECTED_COLUMNS = ("item_type", "topic", "stem", "choices", "answer", "difficulty")
OPTIONAL_COLUMNS = ("bloom", "points")


def read_csv_text(text: str) -> list:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if reader.fieldnames is None:
        raise PipelineError("The CSV file is empty.")
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = [c for c in EXPECTED_COLUMNS if c not in headers]
    if missing:
        raise PipelineError(f"The CSV file is missing columns: {', '.join(missing)}.")
    rows = []
    for number, row in enumerate(reader, start=2):  # row 1 is the header
        clean = {(k or "").strip().lower(): (v if v is not None else "") for k, v in row.items()}
        clean["_row"] = number
        rows.append(clean)
    return rows


class CsvAcquire(PipelineStage):
    name = "Acquire"
    description = "Read rows from a CSV file or upload"

    def __init__(self, path=None, text=None):
        self.path = path
        self.text = text

    def run(self, records, ctx):
        text = self.text
        if text is None:
            path = Path(self.path)
            try:
                with path.open(encoding="utf-8-sig") as fh:
                    text = fh.read()
            except FileNotFoundError:
                raise PipelineError(f"File not found: {path.name}") from None
            except UnicodeDecodeError:
                raise PipelineError("The file must be UTF-8 text (save it as CSV UTF-8).") from None
        return read_csv_text(text)


class TriviaAcquire(PipelineStage):
    name = "Acquire"
    description = "Fetch sample items from Open Trivia DB"

    def __init__(self, client, amount=10, category=18, difficulty=""):
        self.client = client
        self.amount = amount
        self.category = category
        self.difficulty = difficulty

    def run(self, records, ctx):
        try:
            rows = self.client.fetch(self.amount, self.category, self.difficulty)
        except ExternalServiceError as exc:
            raise PipelineError(exc.message) from exc
        return [{**row, "_row": index} for index, row in enumerate(rows, start=1)]


class ListAcquire(PipelineStage):
    name = "Acquire"
    description = "Take rows that were already collected (for example seed rows)"

    def __init__(self, rows):
        self.rows = rows

    def run(self, records, ctx):
        return [{**row, "_row": row.get("_row", index)} for index, row in enumerate(self.rows, start=1)]
