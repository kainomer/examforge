"""Run the processing pipeline: Acquire -> Validate -> Clean -> Process -> Store -> Serve.

Command line:
    python -m pipeline.run                                   (imports data/raw/items_sample.csv)
    python -m pipeline.run --file data/raw/items_bad_rows.csv
    python -m pipeline.run --source trivia --amount 10 --difficulty easy

Every run is saved in pipeline_runs (one row) and pipeline_errors (one row per
rejected record), and a line is appended to logs/pipeline.log.
"""
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from pipeline.acquire import CsvAcquire, ListAcquire, TriviaAcquire
from pipeline.base import PipelineContext, StageResult
from pipeline.clean import CleanStage
from pipeline.process import ProcessStage
from pipeline.serve import ServeStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage
from services import topic_service

STAGE_NAMES = ("Acquire", "Validate", "Clean", "Process", "Store", "Serve")


class Pipeline:
    def __init__(self, stages):
        self.stages = list(stages)

    def run(self, ctx: PipelineContext) -> dict:
        started_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        clock = time.perf_counter()
        records, results, failed = [], [], False
        records_in = 0
        for stage in self.stages:
            if failed:
                results.append(StageResult(stage.name, status="skipped",
                                           message="Skipped because an earlier stage failed."))
                continue
            records, result = stage.execute(records, ctx)
            if stage.name == "Acquire":
                records_in = result.records_out
            results.append(result)
            failed = result.status == "failed"
        return {
            "source": ctx.source,
            "status": "failed" if failed else ("done_with_errors" if ctx.errors else "done"),
            "records_in": records_in,
            "records_out": len(ctx.inserted_ids),
            "rejected": len(ctx.errors),
            "stages": [r.to_dict() for r in results],
            "errors": [e.to_dict() for e in ctx.errors],
            "inserted_ids": list(ctx.inserted_ids),
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "duration_ms": int((time.perf_counter() - clock) * 1000),
        }


def build_context(conn, user=None, source="csv", auto_approve=False) -> PipelineContext:
    keys = {r["stem_key"] for r in conn.execute("SELECT stem_key FROM items")}
    return PipelineContext(conn=conn, user=user, source=source, existing_keys=keys,
                           options={"topic_lookup": topic_service.topic_lookup(conn),
                                    "auto_approve": auto_approve})


def save_run(conn, summary: dict, user=None, log_dir=None) -> int:
    cur = conn.execute(
        """INSERT INTO pipeline_runs (source, status, records_in, records_out, rejected,
               stages_json, triggered_by, started_at, finished_at, duration_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (summary["source"], summary["status"], summary["records_in"], summary["records_out"],
         summary["rejected"], json.dumps(summary["stages"]), user.id if user else None,
         summary["started_at"], summary["finished_at"], summary["duration_ms"]))
    run_id = cur.lastrowid
    for error in summary["errors"]:
        conn.execute(
            "INSERT INTO pipeline_errors (run_id, stage, row_number, reason, raw_json) VALUES (?, ?, ?, ?, ?)",
            (run_id, error["stage"], error["row_number"], error["reason"], json.dumps(error["raw"])))
    conn.commit()
    if log_dir:
        write_log(Path(log_dir), run_id, summary)
    return run_id


def write_log(log_dir: Path, run_id: int, summary: dict) -> None:
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "pipeline.log").open("a", encoding="utf-8") as fh:
            stages = " | ".join(f"{s['name']} {s['status']} {s['records_in']}->{s['records_out']}"
                                for s in summary["stages"])
            fh.write(f"{summary['finished_at']} run={run_id} source={summary['source']} "
                     f"status={summary['status']} in={summary['records_in']} "
                     f"out={summary['records_out']} rejected={summary['rejected']} :: {stages}\n")
    except OSError:
        pass


def run_pipeline(conn, acquire_stage, processed_dir, log_dir=None, user=None,
                 source="csv", auto_approve=False) -> dict:
    ctx = build_context(conn, user, source, auto_approve)
    pipeline = Pipeline([acquire_stage, ValidateStage(), CleanStage(), ProcessStage(),
                         StoreStage(), ServeStage(processed_dir)])
    summary = pipeline.run(ctx)
    summary["run_id"] = save_run(conn, summary, user, log_dir)
    return summary


def latest_run(conn) -> dict:
    row = conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 1").fetchone()
    return run_detail(conn, row["id"]) if row else None


def run_detail(conn, run_id: int) -> dict:
    row = conn.execute(
        """SELECT r.*, u.full_name AS triggered_by_name FROM pipeline_runs r
           LEFT JOIN users u ON u.id = r.triggered_by WHERE r.id = ?""", (run_id,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["stages"] = json.loads(data.pop("stages_json"))
    data["errors"] = [dict(e) | {"raw": json.loads(e["raw_json"])} for e in conn.execute(
        "SELECT stage, row_number, reason, raw_json FROM pipeline_errors WHERE run_id = ? ORDER BY id",
        (run_id,))]
    for e in data["errors"]:
        e.pop("raw_json", None)
    return data


def list_runs(conn, limit=25) -> list:
    rows = conn.execute(
        """SELECT r.id, r.source, r.status, r.records_in, r.records_out, r.rejected,
                  r.started_at, r.duration_ms, u.full_name AS triggered_by_name
           FROM pipeline_runs r LEFT JOIN users u ON u.id = r.triggered_by
           ORDER BY r.id DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def main(argv=None) -> int:
    from config import Config
    from db import connect, init_schema
    from services.trivia import client_from_config

    parser = argparse.ArgumentParser(description="Run the ExamForge item import pipeline.")
    parser.add_argument("--source", choices=("csv", "trivia"), default="csv")
    parser.add_argument("--file", default=str(Config.RAW_DIR / "items_sample.csv"))
    parser.add_argument("--amount", type=int, default=10)
    parser.add_argument("--difficulty", default="")
    parser.add_argument("--approve", action="store_true", help="store items as approved")
    args = parser.parse_args(argv)

    conn = connect(Config.DATABASE_PATH)
    init_schema(conn)
    if args.source == "csv":
        stage = CsvAcquire(path=args.file)
    else:
        cfg = {k: getattr(Config, k) for k in ("OPENTDB_BASE_URL", "CACHE_DIR",
                                               "OPENTDB_CACHE_HOURS", "HTTP_TIMEOUT")}
        stage = TriviaAcquire(client_from_config(cfg), args.amount, 18, args.difficulty)
    summary = run_pipeline(conn, stage, Config.PROCESSED_DIR, Config.LOG_DIR,
                           source=args.source, auto_approve=args.approve)
    conn.close()

    print(f"\nPipeline run #{summary['run_id']}  source={summary['source']}  status={summary['status']}")
    print(f"{'Stage':<10}{'Status':<10}{'In':>6}{'Out':>6}{'Rejected':>10}{'ms':>8}")
    for s in summary["stages"]:
        print(f"{s['name']:<10}{s['status']:<10}{s['records_in']:>6}{s['records_out']:>6}"
              f"{s['rejected']:>10}{s['duration_ms']:>8}")
        if s["message"]:
            print(f"    {s['message']}")
    if summary["errors"]:
        print("\nRejected rows:")
        for e in summary["errors"]:
            print(f"  row {e['row_number']:>3} [{e['stage']}] {e['reason']}")
    print(f"\nStored {summary['records_out']} of {summary['records_in']} rows "
          f"in {summary['duration_ms']} ms.")
    return 0 if summary["status"] != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
