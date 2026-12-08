"""Stage 6: Serve and visualize. Write the processed rows to data/processed as
CSV and a JSON summary that the Pipeline page, the REST API
(/api/pipeline/runs/latest) and the dashboard charts read."""
import csv
import json
from collections import Counter
from pathlib import Path

from pipeline.base import PipelineStage


class ServeStage(PipelineStage):
    name = "Serve"
    description = "Write processed CSV and summary for the API and charts"

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)

    def run(self, records, ctx):
        self.out_dir.mkdir(parents=True, exist_ok=True)
        csv_path = self.out_dir / "last_import.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["id", "item_type", "topic_id", "difficulty", "status", "stem"])
            for item in records:
                writer.writerow([item.id, item.item_type, item.topic_id, item.difficulty,
                                 item.status, item.stem])
        summary = {
            "source": ctx.source,
            "stored": len(records),
            "by_difficulty": dict(Counter(item.difficulty for item in records)),
            "by_type": dict(Counter(item.item_type for item in records)),
            "flagged": sum(1 for item in records if item.extra.get("flags")),
            "rejected": len(ctx.errors),
        }
        with (self.out_dir / "last_summary.json").open("w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
        return records
