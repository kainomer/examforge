"""Pipeline building blocks.

PipelineStage is the base class. Every stage subclass overrides run(); the
shared execute() method times the stage, counts records in and out, and
records the result (done or failed) using try/except/else/finally.
"""
import time
from dataclasses import dataclass, field

from models.exceptions import PipelineError


@dataclass
class RowError:
    stage: str
    row_number: int
    reason: str
    raw: dict

    def to_dict(self) -> dict:
        return {"stage": self.stage, "row_number": self.row_number,
                "reason": self.reason, "raw": self.raw}


@dataclass
class StageResult:
    name: str
    status: str = "pending"        # pending, done, failed, skipped
    records_in: int = 0
    records_out: int = 0
    rejected: int = 0
    duration_ms: int = 0
    message: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class PipelineContext:
    conn: object = None
    user: object = None
    source: str = "csv"
    options: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    inserted_ids: list = field(default_factory=list)
    existing_keys: set = field(default_factory=set)

    def reject(self, stage: str, row: dict, reason: str) -> None:
        self.errors.append(RowError(stage, row.get("_row", 0), reason,
                                    {k: v for k, v in row.items() if not k.startswith("_")}))


class PipelineStage:
    """Base class: subclasses set `name` and override run()."""

    name = "Stage"
    description = ""

    def run(self, records: list, ctx: PipelineContext) -> list:
        raise NotImplementedError(f"{self.__class__.__name__} must override run()")

    def execute(self, records: list, ctx: PipelineContext) -> tuple:
        result = StageResult(self.name, records_in=len(records))
        errors_before = len(ctx.errors)
        started = time.perf_counter()
        output = []
        try:
            output = self.run(records, ctx)
        except PipelineError as exc:
            result.status = "failed"
            result.message = exc.message
        except Exception as exc:  # unexpected bug: record it, never crash the web request
            result.status = "failed"
            result.message = f"Unexpected error: {exc.__class__.__name__}: {exc}"
        else:
            result.status = "done"
            result.records_out = len(output)
        finally:
            result.duration_ms = int((time.perf_counter() - started) * 1000)
            result.rejected = len(ctx.errors) - errors_before
        return output, result
