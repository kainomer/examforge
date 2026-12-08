# ExamForge processing pipeline

Every item import (CSV upload, Open Trivia DB, optional Gemini items from a lesson file or a topic name) goes through the same six stages.
Each stage is its own class in `pipeline/` and inherits from `PipelineStage` (overriding `run()`).
`pipeline/run.py` runs them in order and saves one row in `pipeline_runs` plus one row in
`pipeline_errors` for every rejected record. Run it from the command line:

```bash
python -m pipeline.run                                      # imports data/raw/items_sample.csv
python -m pipeline.run --file data/raw/items_bad_rows.csv   # shows rejected rows and reasons
python -m pipeline.run --source trivia --amount 10 --difficulty easy
```

```mermaid
flowchart LR
  A["1 Acquire<br/>CSV upload, Open Trivia DB API, AI drafts"] --> B{"2 Validate<br/>required fields, types, ranges"}
  B -->|valid| C["3 Clean<br/>trim, standardize, dedupe with sets"]
  B -->|invalid| X[("pipeline_errors<br/>row + reason")]
  C -->|duplicate| X
  C --> D["4 Process<br/>map topics, typed Item classes, quality flags"]
  D -->|unknown topic| X
  D --> E[("5 Store<br/>SQLite items table")]
  E --> F["6 Serve<br/>processed CSV, summary JSON, REST API"]
  F --> G["Review queue, item bank, dashboard charts"]
  G --> H["Test generator: TOS, random sets, answer keys, usage history"]
```

| # | Stage | Module / class | Input | Output | Rejects when |
|---|-------|----------------|-------|--------|--------------|
| 1 | Acquire | `pipeline/acquire.py` `CsvAcquire`, `TriviaAcquire`, `ListAcquire` | CSV text or file, API JSON, list of dicts | list of raw row dicts with `_row` numbers | file missing, columns missing, API down (whole run fails with a message) |
| 2 | Validate | `pipeline/validate.py` `ValidateStage` | raw rows | rows that pass every rule | missing field, unknown type or difficulty, question not 10 to 600 characters, points not 1 to 10, MCQ with fewer than 3 choices or answer not in choices, TF answer not True/False |
| 3 | Clean | `pipeline/clean.py` `CleanStage` | valid rows | tidy rows with standard values and a `stem_key` | the question already exists in the bank, or repeats earlier in the same file (both checked with sets) |
| 4 | Process | `pipeline/process.py` `ProcessStage` | tidy rows | `MultipleChoiceItem` / `TrueFalseItem` / `IdentificationItem` objects with quality flags | topic name not found, item's own `validate()` fails |
| 5 | Store | `pipeline/store.py` `StoreStage` | Item objects | the same objects with database ids | a unique-key clash at insert time |
| 6 | Serve | `pipeline/serve.py` `ServeStage` | stored items | `data/processed/last_import.csv`, `last_summary.json`; data read by `/api/pipeline/runs/latest` and the Pipeline page | never |

Stage 5 in the course guide (Model) is for machine-learning projects only, so ExamForge does not have it.

**What happens to a bad row?** Example from `data/raw/items_bad_rows.csv`: row 13 has `points = -3`.
`ValidateStage` calls `check_row()`, which raises `InvalidItemError("Points -3 is outside 1 to 10.")`.
The stage catches it, calls `ctx.reject()`, and moves on. The row and reason are saved in `pipeline_errors`
and shown on the Pipeline page (`/pipeline`) and in `GET /api/pipeline/runs/<id>`.
