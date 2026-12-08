"""Every pipeline stage: one positive, one negative and one boundary case each,
plus the base class, the full run and the run log."""
import json
import unittest

from models.exceptions import PipelineError
from models.item import MultipleChoiceItem
from pipeline.acquire import CsvAcquire, ListAcquire, TriviaAcquire, read_csv_text
from pipeline.base import PipelineContext, PipelineStage
from pipeline.clean import CleanStage
from pipeline.process import ProcessStage, quality_flags
from pipeline.run import Pipeline, latest_run, list_runs, run_pipeline
from pipeline.serve import ServeStage
from pipeline.store import StoreStage
from pipeline.validate import ValidateStage, check_row
from models.exceptions import InvalidItemError, TriviaServiceError
from tests.helpers import DBTestCase

HEADER = "item_type,topic,stem,choices,answer,difficulty,bloom,points\n"


def row(**kw):
    data = {"item_type": "mcq", "topic": "Lesson 1", "stem": "Which method adds to the end of a list?",
            "choices": "append()|add()|insert()", "answer": "append()", "difficulty": "easy",
            "bloom": "remember", "points": "1", "_row": 2}
    data.update(kw)
    return data


class TestAcquire(unittest.TestCase):
    def test_reads_csv_rows_with_row_numbers(self):
        rows = CsvAcquire(text=HEADER + "mcq,Lesson 1,Question one here?,a|b|c,a,easy,,1\n").run([], PipelineContext())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["_row"], 2)

    def test_missing_columns_raise(self):
        with self.assertRaises(PipelineError):
            read_csv_text("stem,answer\nx,y\n")

    def test_header_only_gives_zero_rows(self):
        self.assertEqual(read_csv_text(HEADER), [])

    def test_missing_file_raises(self):
        with self.assertRaises(PipelineError):
            CsvAcquire(path="does/not/exist.csv").run([], PipelineContext())

    def test_trivia_failure_becomes_pipeline_error(self):
        class Down:
            def fetch(self, *a):
                raise TriviaServiceError("Open Trivia DB is unavailable right now.")
        with self.assertRaises(PipelineError):
            TriviaAcquire(Down()).run([], PipelineContext())

    def test_list_acquire_numbers_rows(self):
        rows = ListAcquire([{"stem": "a"}, {"stem": "b"}]).run([], PipelineContext())
        self.assertEqual([r["_row"] for r in rows], [1, 2])


class TestValidate(unittest.TestCase):
    def test_valid_row_passes(self):
        ctx = PipelineContext()
        self.assertEqual(len(ValidateStage().run([row()], ctx)), 1)
        self.assertEqual(ctx.errors, [])

    def test_invalid_rows_are_rejected_with_reason(self):
        ctx = PipelineContext()
        out = ValidateStage().run([row(stem=""), row(difficulty="extreme"), row(answer="push()")], ctx)
        self.assertEqual(out, [])
        reasons = [e.reason for e in ctx.errors]
        self.assertIn("Missing required field: stem.", reasons)
        self.assertTrue(any("Unknown difficulty" in r for r in reasons))
        self.assertTrue(any("not one of the choices" in r for r in reasons))

    def test_points_and_stem_boundaries(self):
        check_row(row(points="10"))
        check_row(row(points=""))                       # blank means the default of 1
        check_row(row(stem="x" * 10))                   # 10 characters is the minimum
        for bad in (row(points="0"), row(points="11"), row(points="1.5"), row(stem="x" * 9)):
            with self.assertRaises(InvalidItemError):
                check_row(bad)

    def test_synonyms_are_accepted(self):
        check_row(row(difficulty="Medium", item_type="Multiple Choice"))
        check_row(row(item_type="boolean", answer="F", choices=""))


class TestClean(unittest.TestCase):
    def test_standardizes_values(self):
        ctx = PipelineContext()
        out = CleanStage().run([row(stem="  which   method adds to a list?  ", difficulty="Hard",
                                    choices=" append() | add() |append()| insert() ")], ctx)
        self.assertEqual(out[0]["stem"], "Which method adds to a list?")
        self.assertEqual(out[0]["difficulty"], "difficult")
        self.assertEqual(out[0]["choices"], ["append()", "add()", "insert()"])  # repeated choice removed

    def test_duplicates_removed_with_sets(self):
        ctx = PipelineContext(existing_keys={"which method adds to the end of a list"})
        out = CleanStage().run([row(), row(stem="Brand new question number one?"),
                                row(stem="brand NEW question number one!!")], ctx)
        self.assertEqual(len(out), 1)
        self.assertEqual(len(ctx.errors), 2)
        self.assertTrue(all(e.stage == "Clean" for e in ctx.errors))

    def test_code_at_start_is_not_capitalized(self):
        out = CleanStage().run([row(stem="int(input()) fails when the user types 3.5."),
                                row(stem="lists can hold mixed types in Python.")], PipelineContext())
        self.assertTrue(out[0]["stem"].startswith("int(input())"))
        self.assertTrue(out[1]["stem"].startswith("Lists"))

    def test_empty_input_returns_empty(self):
        self.assertEqual(CleanStage().run([], PipelineContext()), [])


class TestProcess(DBTestCase):
    def ctx(self, **kw):
        return PipelineContext(user=self.teacher, options={"topic_lookup": {"lesson 1": self.topics["Lesson 1"]}, **kw})

    def cleaned(self, **kw):
        return CleanStage().run([row(**kw)], PipelineContext())

    def test_builds_typed_items(self):
        out = ProcessStage().run(self.cleaned(), self.ctx())
        self.assertIsInstance(out[0], MultipleChoiceItem)
        self.assertEqual(out[0].topic_id, self.topics["Lesson 1"])
        self.assertEqual(out[0].status, "pending")

    def test_unknown_topic_rejected(self):
        ctx = self.ctx()
        self.assertEqual(ProcessStage().run(self.cleaned(topic="Quantum"), ctx), [])
        self.assertIn("Unknown topic", ctx.errors[0].reason)

    def test_auto_approve_and_quality_flags(self):
        ctx = PipelineContext(user=self.teacher, options={"topic_lookup": {"lesson 1": self.topics["Lesson 1"]},
                                                         "auto_approve": True})
        out = ProcessStage().run(self.cleaned(stem="Which of these is NOT a list method?",
                                              choices="append()|pop()|all of the above",
                                              answer="all of the above"), ctx)
        self.assertEqual(out[0].status, "approved")
        flags = out[0].extra["flags"]
        self.assertTrue(any("Negative" in f for f in flags))
        self.assertTrue(any("all/none" in f for f in flags))

    def test_flags_empty_for_clean_item(self):
        item = MultipleChoiceItem("Which keyword defines a function?", "def", choices=["def", "fun", "let"])
        self.assertEqual(quality_flags(item), [])


class TestStoreAndServe(DBTestCase):
    def items(self, *stems):
        return [MultipleChoiceItem(s, "a", choices=["a", "b", "c"], topic_id=self.topics["Lesson 1"],
                                   difficulty="easy", status="pending", source="csv") for s in stems]

    def test_store_inserts_items(self):
        ctx = PipelineContext(conn=self.conn)
        stored = StoreStage().run(self.items("Stored question one?", "Stored question two?"), ctx)
        self.assertEqual(len(stored), 2)
        self.assertEqual(len(ctx.inserted_ids), 2)

    def test_store_rejects_duplicate_key(self):
        ctx = PipelineContext(conn=self.conn)
        StoreStage().run(self.items("Same question here?"), ctx)
        stored = StoreStage().run(self.items("Same question here?"), ctx)
        self.assertEqual(stored, [])
        self.assertIn("Duplicate", ctx.errors[0].reason)

    def test_store_without_connection_fails(self):
        with self.assertRaises(PipelineError):
            StoreStage().run([], PipelineContext())

    def test_serve_writes_summary(self):
        ctx = PipelineContext(conn=self.conn, source="csv")
        stored = StoreStage().run(self.items("Served question one?"), ctx)
        ServeStage(self.tmp / "out").run(stored, ctx)
        summary = json.loads((self.tmp / "out" / "last_summary.json").read_text())
        self.assertEqual(summary["stored"], 1)
        self.assertTrue((self.tmp / "out" / "last_import.csv").exists())

    def test_serve_with_no_records(self):
        ServeStage(self.tmp / "out2").run([], PipelineContext(source="csv"))
        self.assertEqual(json.loads((self.tmp / "out2" / "last_summary.json").read_text())["stored"], 0)


class TestPipelineRun(DBTestCase):
    def test_base_stage_must_override_run(self):
        _, result = PipelineStage().execute([], PipelineContext())
        self.assertEqual(result.status, "failed")
        self.assertIn("must override run()", result.message)

    def test_full_run_logs_counts_and_rejections(self):
        csv_text = (HEADER +
                    "mcq,Lesson 1,Which method sorts a list in place?,sort()|sorted()|order(),sort(),easy,,1\n"
                    "tf,Lesson 2,Tuples can be changed after they are created.,,False,average,,1\n"
                    "mcq,Lesson 1,,a|b|c,a,easy,,1\n"
                    "mcq,Nowhere,Which topic is this question from?,a|b|c,a,easy,,1\n")
        summary = run_pipeline(self.conn, CsvAcquire(text=csv_text), self.tmp / "p", self.tmp / "logs",
                               user=self.teacher)
        self.assertEqual(summary["records_in"], 4)
        self.assertEqual(summary["records_out"], 2)
        self.assertEqual(summary["rejected"], 2)
        self.assertEqual(summary["status"], "done_with_errors")
        self.assertEqual([s["name"] for s in summary["stages"]],
                         ["Acquire", "Validate", "Clean", "Process", "Store", "Serve"])
        latest = latest_run(self.conn)
        self.assertEqual(latest["id"], summary["run_id"])
        self.assertEqual(len(latest["errors"]), 2)
        self.assertTrue((self.tmp / "logs" / "pipeline.log").exists())
        self.assertEqual(list_runs(self.conn)[0]["id"], summary["run_id"])

    def test_failed_stage_skips_the_rest(self):
        summary = run_pipeline(self.conn, CsvAcquire(text="nothing,useful\n1,2\n"), self.tmp / "p")
        self.assertEqual(summary["status"], "failed")
        self.assertEqual(summary["stages"][0]["status"], "failed")
        self.assertTrue(all(s["status"] == "skipped" for s in summary["stages"][1:]))

    def test_pipeline_class_runs_stages_in_order(self):
        order = []

        class Mark(PipelineStage):
            def __init__(self, name):
                self.name = name

            def run(self, records, ctx):
                order.append(self.name)
                return records + [self.name]
        result = Pipeline([Mark("Acquire"), Mark("B"), Mark("C")]).run(PipelineContext())
        self.assertEqual(order, ["Acquire", "B", "C"])
        self.assertEqual(result["status"], "done")


if __name__ == "__main__":
    unittest.main()
