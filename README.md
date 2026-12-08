# ExamForge: Exam Item Bank and Randomized Test Generator

A Python Flask system where instructors build a reviewed bank of exam items and generate randomized test sets (Set A, B, C...) with answer keys from a table of specifications.

**Live URL:** `https://YOUR-SERVICE.up.railway.app` (replace after deploying, see section 14)
**Case study:** CS-10, ELEC4 Python Case Study, Pangasinan State University, BSIT IV, 1st Semester SY 2026-2027
**Test accounts:** `chair` / `ExamForge2026` (program chair) and `instructor` / `ExamForge2026` (instructor)

![Python](https://img.shields.io/badge/Python-3.11%2B-1f4f8f) ![Flask](https://img.shields.io/badge/Flask-3.1-1f4f8f) ![Tests](https://img.shields.io/badge/unittest-159%20passing-1d7348) ![SQLite](https://img.shields.io/badge/DB-SQLite-5b3fa0)

---

## 2. Problem statement, objectives and intended users

**Problem.** Instructors keep reusing the same printed exams, so answers spread between sections. Questions live in scattered Word files with no record of when each was last used. Nobody checks whether a test follows the table of specifications (TOS), and making a second or third set by hand is slow and error-prone (answer letters get mixed up after reordering choices).

**Objectives.**
1. Keep one shared item bank organised by topic, difficulty, Bloom level and item type, with a review step by the program chair before an item can be used.
2. Turn a TOS (topic weights and difficulty split) into exact item counts and generate randomized sets with their own correct answer keys.
3. Record every use of every item and hold back items used recently, so tests do not repeat.
4. Import items in bulk through a documented, logged processing pipeline that rejects bad rows with a reason.
5. Export tests as printable pages and PDFs.

**Intended users.**

| Role | What they do |
|------|--------------|
| Instructor | Writes and imports items, builds a TOS, generates and prints tests, checks usage history. New items wait for review. |
| Program Chair | Everything an instructor does, plus the review queue (approve or reject with a reason), department TOS templates, the coverage report and user accounts. |

## 3. Features

| Feature | Screenshot |
|---------|------------|
| Sign in and self-registration for instructors, with validation messages | ![Login](docs/screenshots/login.png) |
| Role-based dashboard with charts (difficulty, item types, tests per month) | ![Dashboard](docs/screenshots/engineered-desktop.png) |
| Item bank: search, filter by topic, difficulty, type and status, page through results, edit, delete (loads from the REST API) | ![Item bank](docs/screenshots/item-bank.png) |
| Review queue for the program chair: approve, or reject with a required reason; pipeline quality flags shown | ![Review queue](docs/screenshots/review-queue.png) |
| TOS builder with live 100% checks and a rounding preview; copy any TOS or template | ![TOS builder](docs/screenshots/tos-builder.png) |
| TOS matrix: needed vs fresh items per topic and difficulty | ![TOS detail](docs/screenshots/tos-detail.png) |
| Test generator: 1 to 5 sets, shuffled or different items, hold-back days, optional seed, live availability check | ![Generate](docs/screenshots/generate.png) |
| Test view with a tab per set, answer key, print view and PDF downloads | ![Test](docs/screenshots/test-detail.png) |
| Printable A4 test paper (Test I True or False, Test II Multiple Choice, Test III Identification) | ![Print](docs/screenshots/print-set-a.png) |
| Item usage history with CSV export and most-exposed items | ![Usage](docs/screenshots/usage-history.png) |
| **AI question generation from a lesson:** upload a PDF, Word (.docx), PowerPoint (.pptx), text or image file, choose how many items (1 to 30), the difficulty (or a 30/50/20 mix), the item types and the Bloom level, and pick a topic or add a new subject, unit and lesson on the spot; Gemini writes the items and they enter the review queue through the pipeline (Inactive until `GEMINI_API_KEY` is set) | ![Import](docs/screenshots/import.png) |
| Other imports: CSV upload, Open Trivia DB, quick Gemini draft by topic name | ![Import](docs/screenshots/import.png) |
| Guided interface: a "path to a printed exam" on the dashboard that marks done and next steps, a short "How does this page work?" note on every page, tip of the day, animated logo and forest theme with night mode | ![Dashboard](docs/screenshots/engineered-desktop.png) |
| Pipeline page: diagram and last run per stage with rejected rows | ![Pipeline](docs/screenshots/pipeline.png) |
| Coverage report: thin topic and difficulty cells flagged | ![Coverage](docs/screenshots/coverage-report.png) |
| Topic tree (units and lessons), user management, dark mode, phone layout | ![Dark](docs/screenshots/dashboard-dark.png) |

Phone layout: ![Mobile](docs/screenshots/engineered-mobile.png)

## 4. Tech stack

| Part | Choice |
|------|--------|
| Language and runtime | Python 3.11 or newer (developed and tested on 3.12 and 3.13) |
| Framework | Flask 3.1 (Jinja2 templates), served by Gunicorn in production |
| Database | SQLite through the standard `sqlite3` module, SQL with `?` placeholders |
| Frontend | HTML, one CSS file (light and dark themes), vanilla JavaScript (`fetch` to the REST API), Chart.js 4 and Mermaid 10 from jsDelivr, Fraunces, Nunito and IBM Plex Mono fonts; animated SVG logo (`static/img/logo.svg`) and CSS animations that turn off for users who prefer reduced motion |
| PDF export | fpdf2 |
| External API calls | requests (timeouts, error handling, file cache) |
| Configuration | python-dotenv (`.env`) |
| Testing | unittest and unittest.mock (built in) |
| Hosting | Railway, connected to GitHub (`railway.json`), SQLite on a persistent volume |

**Installed Python modules** (`pip freeze`, identical to `requirements.txt`):

| Module | Version | Why |
|--------|---------|-----|
| Flask | 3.1.3 | Web framework |
| Werkzeug | 3.1.9 | Flask's request handling; password hashing (`generate_password_hash`) |
| Jinja2 | 3.1.6 | Templates |
| MarkupSafe | 3.0.4 | Safe HTML escaping |
| itsdangerous | 2.2.0 | Signed session cookies |
| click | 8.5.1 | `flask` command line |
| blinker | 1.9.0 | Flask signals |
| requests | 2.34.2 | Calls to Open Trivia DB and Gemini |
| urllib3 | 2.8.0 | Used by requests |
| idna | 3.21 | Used by requests |
| charset-normalizer | 3.5.3 | Used by requests |
| certifi | 2026.11.20 | HTTPS certificates for requests |
| python-dotenv | 1.2.4 | Loads `.env` |
| fpdf2 | 2.9.0 | PDF test papers and answer keys |
| fonttools | 4.69.1 | Used by fpdf2 |
| pillow | 13.0.0 | Used by fpdf2 |
| gunicorn | 27.0.1 | Production server on Railway |

Check them yourself with `pip list` (readable table) or `pip freeze` (exact `name==version` lines for requirements.txt).

## 5. System architecture

The full architecture page is part of the deployed system at **`/architecture`** and is in this repository as [`docs/architecture.html`](docs/architecture.html). It shows the status legend (Live, Inactive, Simulated, Planned), the six layers with their connectors, the build and deployment pipeline, the processing pipeline and three numbered runtime flows.

```mermaid
flowchart TB
  U["Users: Instructor, Program Chair, API client"] -->|HTTPS| H["Railway service: gunicorn app:app"]
  H --> F["Frontend: Jinja2 pages, app.css, app.js, Chart.js, Mermaid"]
  F -->|"fetch() JSON under /api"| B["Backend: Flask routes, security, services, pipeline, models"]
  B -->|"sqlite3 with ? placeholders"| D[("SQLite: users, topics, items, tos, tests, test_sets, item_usage, pipeline_runs")]
  B -->|"HTTPS, timeout, cache"| E["Open Trivia DB (Live), Gemini (Inactive)"]
```

```
examforge/
  app.py                 entry point (gunicorn app:app, flask --app app run)
  factory.py             create_app(): config, blueprints, error handlers, auto seed
  config.py              settings from .env
  db.py                  schema, connections, table counts
  security.py            sign-in, role checks, CSRF
  routes/pages.py        HTML pages
  routes/api.py          REST API under /api
  models/                User, Item, TableOfSpecifications, TestSet, custom exceptions
  services/              items, topics (recursion), TOS, generator, tests, users, stats, export, trivia, gemini,
                         lesson_reader (reads PDF, .docx, .pptx, text and images for AI generation)
  pipeline/              base.py, acquire.py, validate.py, clean.py, process.py, store.py, serve.py, run.py
  scripts/seed.py        sample data (python -m scripts.seed)
  scripts/item_bank.py   about 400 sample items; code answers computed by running the code
  data/raw/              items_sample.csv (30 rows), items_bad_rows.csv (24 rows, 12 bad on purpose)
  templates/  static/    pages, CSS, JavaScript
  tests/                 159 unit tests
  ai-slop/               unreviewed AI version (never deployed) and compare.py
  docs/                  architecture.html, pipeline.md, test-results.txt, screenshots/
```

## 6. Pipeline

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

| Stage | Class | Input | Output |
|-------|-------|-------|--------|
| 1 Acquire | `CsvAcquire`, `TriviaAcquire`, `ListAcquire` (`pipeline/acquire.py`) | CSV file or upload, Open Trivia DB JSON, AI draft list | raw row dicts numbered by row |
| 2 Validate | `ValidateStage` (`pipeline/validate.py`) | raw rows | rows that pass; bad rows rejected with `InvalidItemError` reasons (missing field, unknown type or difficulty, question length, points 1 to 10, answer not in choices) |
| 3 Clean | `CleanStage` (`pipeline/clean.py`) | valid rows | trimmed rows with standard values; duplicates against the bank and inside the file removed with sets |
| 4 Process | `ProcessStage` (`pipeline/process.py`) | clean rows | `MultipleChoiceItem` / `TrueFalseItem` / `IdentificationItem` objects with quality flags (negative wording, "all of the above", longest-answer clue) |
| 5 Store | `StoreStage` (`pipeline/store.py`) | Item objects | rows in `items` (status pending) |
| 6 Serve | `ServeStage` (`pipeline/serve.py`) | stored items | `data/processed/last_import.csv`, `last_summary.json`, data for `/api/pipeline/runs/latest`, the Pipeline page and charts |

Stage 5 of the course guide (Model) is for machine-learning projects only. Every run is saved in `pipeline_runs` and `pipeline_errors` and appended to `logs/pipeline.log`. Details: [`docs/pipeline.md`](docs/pipeline.md).

```bash
python -m pipeline.run                                      # import data/raw/items_sample.csv
python -m pipeline.run --file data/raw/items_bad_rows.csv   # see 12 rejected rows and reasons
python -m pipeline.run --source trivia --amount 10          # Open Trivia DB
```

## 7. Course topics map

| Syllabus topic | File and function where it is used |
|----------------|------------------------------------|
| Variables, data types, comments | Everywhere; for example `models/tos.py` `TableOfSpecifications.__init__` (str, int, list, dict, bool) |
| Input | `scripts/seed.py` `main()` asks `input("... Continue? [y/N]")` before deleting the database; web input through `request.form` / `request.get_json()` in `routes/` |
| Arithmetic operators `+ - * / // % **` | `models/tos.py` `largest_remainder()` and `compute_cells()` (`*`, `//`, `%`); `services/stats_service.py` `summary()` exposure rate (`-`, `*`, `/`); `services/item_service.py` `list_items()` page count `(total + limit - 1) // limit`; `config.py` `2 * 1024 ** 2` |
| Strings and string methods | `pipeline/validate.py` `check_row()` (`strip`, `lower`, `split`, `isdigit`, `lstrip`); `models/item.py` `normalize_stem()`, `tidy_stem()`; `pipeline/clean.py` `clean_row()` |
| Selection (if, if-else, if-elif-else) | `pipeline/validate.py` `check_row()` (`if kind == "mcq": ... elif kind == "tf":`); `models/item.py` `TrueFalseItem.validate()` |
| Loops (while, for, break, continue) | `for` with `continue`: `pipeline/validate.py` `ValidateStage.run()`, `pipeline/clean.py` `CleanStage.run()`; `break`: `models/tos.py` `largest_remainder()`; `while`: `models/tos.py` `compute_cells()` last-resort loop and `scripts/seed.py` |
| Lists, tuples, dictionaries | Tuples `DIFFICULTIES`, `ITEM_TYPES` (`models/item.py`), `PART_ORDER` (`services/generator.py`); dict `ITEM_CLASSES`, `RESPONSE_CODES` (`services/trivia.py`); list `TestSet.entries` (`models/test_set.py`) |
| Functions and modules | One class per pipeline stage in `pipeline/`; packages `models`, `services`, `pipeline`, `routes`, `scripts`; `services/generator.py` `select_for_cells()` |
| Sets | `pipeline/clean.py` `CleanStage.run()` (`seen_keys`, `existing_keys` for duplicates); `services/generator.py` `recent_item_ids()` and `select_for_cells()` (`taken`, `recent_ids`); `models/tos.py` `validate()` (`seen_topics`) |
| Exceptions (custom classes, try/except/else/finally) | `models/exceptions.py` (ExamForgeError family); `pipeline/base.py` `PipelineStage.execute()` uses try/except/else/finally; `services/trivia.py` `TriviaClient.fetch()`; handlers in `factory.py` `create_app()` |
| File input and output | `pipeline/acquire.py` `CsvAcquire.run()` (read CSV); `pipeline/serve.py` `ServeStage.run()` (write CSV and JSON); `pipeline/run.py` `write_log()` (append log); `services/trivia.py` `_read_cache()` / `_write_cache()`; `services/export_service.py` (PDF, CSV) |
| Recursion | `services/topic_service.py` `collect_topic_ids()` walks the unit to lesson tree (base case: a topic with no children; cycle guard); also `topic_depth()`. Used by the generator and item filters so a TOS can point at a whole unit |
| Classes, objects, constructors, instance variables, methods | `models/user.py`, `models/item.py`, `models/tos.py`, `models/test_set.py`, `services/trivia.py` `TriviaClient`, `services/gemini.py` `GeminiDrafter` |
| Access modifiers `_protected`, `__private` | `models/user.py` `User._email` (property with validating setter) and `User.__password_hash`; `models/tos.py` `_cells_cache`; `services/gemini.py` `GeminiDrafter.__api_key`; `services/trivia.py` `_cache_dir`, `_timeout` |
| Inheritance and polymorphism | `User` to `Instructor`, `ProgramChair` (override `can_review()`, `can_manage_users()`, `dashboard_title()`); `Item` to `MultipleChoiceItem`, `TrueFalseItem`, `IdentificationItem` (override `validate()`, `check_answer()`, `shuffled_choices()`, `answer_label()`); `PipelineStage` to six stage classes (override `run()`); exception hierarchy |
| Git and GitHub | This repository: feature branches, pull requests, every member in Contributors (section 17) |

## 8. RESTful API

All endpoints are under `/api`, take and return JSON, and use one error format: `{"error": "message"}` (plus `"details"` for field errors). Sign in first with `POST /api/auth/login`; it returns a `csrf_token`. Send it as the `X-CSRF-Token` header on every POST, PUT and DELETE (Postman: add it under Headers). Status codes used: 200, 201, 204, 400, 401, 403, 404, 409, 413, 500, 502.

| Method | Path | Description | Request body | Sample response | Role |
|--------|------|-------------|--------------|-----------------|------|
| GET | `/api/health` | Health check | none | `{"status": "ok", "service": "examforge"}` | public |
| POST | `/api/auth/login` | Sign in, get CSRF token | `{"username": "chair", "password": "ExamForge2026"}` | `{"user": {...}, "csrf_token": "..."}` | public |
| POST | `/api/auth/logout` | Sign out | none | 204 | any signed-in |
| GET | `/api/auth/me` | Current user | none | `{"user": {"id": 1, "role": "chair", ...}}` | any signed-in |
| GET | `/api/users?role=instructor` | List users | none | `{"users": [{"username": "...", "item_count": 9}]}` | chair |
| POST | `/api/users` | Create account | `{"username", "full_name", "email", "password", "role", "department"}` | 201 `{"user": {...}}` | chair |
| DELETE | `/api/users/:id` | Delete account | none | 204 | chair |
| GET | `/api/topics` (`?tree=1`) | Topics, flat or nested | none | `{"topics": [{"id": 2, "name": "Variables and Data Types", "parent_id": 1}]}` | any signed-in |
| GET | `/api/topics/:id` | One topic with all descendant ids (recursion) | none | `{"topic": {"id": 1, "subtree_ids": [1, 2, 3, 4]}}` | any signed-in |
| POST | `/api/topics` | Add topic | `{"name": "Generators", "parent_id": 11}` | 201 `{"topic": {...}}` | chair |
| GET | `/api/items` | List items. Query: `topic_id, difficulty, status, item_type, q, mine=1, sort, page, limit` | none | `{"items": [...], "total": 373, "page": 1, "pages": 19, "limit": 20}` | any signed-in |
| GET | `/api/items/:id` | One item | none | `{"item": {"id": 5, "stem": "...", "choices": [...], "answer": "...", "status": "approved"}}` | any signed-in |
| POST | `/api/items` | Create item (instructor: pending; chair: approved) | `{"item_type": "mcq", "topic_id": 8, "stem": "...", "choices": ["a", "b", "c"], "answer": "a", "difficulty": "easy", "bloom": "remember", "points": 1}` | 201 `{"item": {...}}`; 400 bad input; 409 duplicate | any signed-in |
| PUT | `/api/items/:id` | Update item (author or chair) | any item fields | `{"item": {...}}`; 403 not author | author, chair |
| DELETE | `/api/items/:id` | Delete item | none | 204; 403 if already used and not chair | author, chair |
| PUT | `/api/items/:id/review` | Approve, reject (reason required), retire | `{"status": "rejected", "note": "Two choices are correct."}` | `{"item": {"status": "rejected"}}` | chair |
| GET | `/api/items/:id/usage` | Usage history of one item | none | `{"usage": [{"test_id": 3, "set_label": "A,B,C", "used_at": "..."}]}` | any signed-in |
| GET | `/api/tos` | Tables of specifications visible to you | none | `{"tos": [{"id": 1, "title": "Prelim...", "total_items": 40}]}` | any signed-in |
| GET | `/api/tos/:id?exclude_days=30` | TOS with cell counts and availability | none | `{"tos": {...}, "cells": [{"topic_name": "...", "difficulty": "easy", "count": 8, "fresh": 17, "ok": true}]}` | any signed-in |
| POST | `/api/tos` | Create TOS | `{"title": "Quiz", "total_items": 20, "topic_weights": [{"topic_id": 7, "weight": 100}], "difficulty_split": {"easy": 50, "average": 30, "difficult": 20}, "is_template": false}` | 201 `{"tos": {...}}`; 400 if weights or split are not 100% | any signed-in |
| PUT | `/api/tos/:id` | Update TOS | any TOS fields | `{"tos": {...}}` | owner, chair |
| DELETE | `/api/tos/:id` | Delete TOS | none | 204 | owner, chair |
| GET | `/api/tests` | Generated tests (instructor: own; chair: all) | none | `{"tests": [{"id": 2, "title": "...", "num_sets": 3}]}` | any signed-in |
| POST | `/api/tests` | Generate a randomized test | `{"tos_id": 2, "title": "", "num_sets": 3, "mode": "shuffle", "exclude_days": 30, "allow_reuse": false, "seed": 1234}` | 201 `{"test": {...}, "url": "/tests/23"}`; 409 if the bank is short | any signed-in |
| GET | `/api/tests/:id` (`?key=0` hides answers) | Test with sets | none | `{"test": {"sets": [{"label": "A", "items": [...], "answer_key": [...]}]}}` | creator, chair |
| GET | `/api/tests/:id/sets/:label/key` | Answer key of one set | none | `{"label": "B", "answer_key": [{"no": 1, "answer": "C", "points": 1}]}` | creator, chair |
| DELETE | `/api/tests/:id` | Delete test (usage history kept) | none | 204 | creator, chair |
| GET | `/api/usage?item_id=&limit=` | Usage history | none | `{"usage": [{"item_id": 40, "test_title": "...", "used_at": "..."}]}` | any signed-in |
| GET | `/api/stats/summary` | Dashboard numbers and table counts | none | `{"summary": {...}, "by_difficulty": {...}, "table_counts": {...}, "users_by_role": {...}}` | any signed-in |
| GET | `/api/stats/coverage` | Approved items per lesson and difficulty | none | `{"coverage": [{"name": "Lists", "easy": 7, "thin": []}]}` | chair |
| GET | `/api/pipeline/runs` | Recent pipeline runs | none | `{"runs": [{"id": 23, "status": "done_with_errors", "records_in": 24}]}` | any signed-in |
| GET | `/api/pipeline/runs/latest` | Last run with stages and errors | none | `{"run": {"stages": [...], "errors": [...]}}` | any signed-in |
| GET | `/api/pipeline/runs/:id` | One run | none | `{"run": {...}}`; 404 | any signed-in |
| POST | `/api/pipeline/run` | Run the pipeline on a CSV (multipart field `file`) or on Open Trivia DB | multipart `file=@items.csv`, or `{"source": "trivia", "amount": 10, "difficulty": "easy"}` | 201 `{"run": {...}}`; 400 bad file; 502 API down | any signed-in |
| GET | `/api/external/trivia/preview?amount=5` | Preview Open Trivia DB questions | none | `{"source": "Open Trivia DB", "items": [...]}`; 502 friendly error | any signed-in |
| GET | `/api/ai/status` | Is Gemini drafting switched on | none | `{"provider": "Gemini", "enabled": false}` | any signed-in |
| POST | `/api/ai/draft` | Draft items with Gemini into the review queue | `{"topic_id": 8, "difficulty": "easy", "item_type": "mcq", "count": 3}` | 201 `{"run": {...}}`; 502 when inactive | any signed-in |

The site's own pages use these endpoints: the item bank and review queue (`GET /api/items`, `PUT /api/items/:id/review`), the generator (`GET /api/tos/:id`, `POST /api/tests`), all delete buttons, and AI drafting.

## 9. External APIs

| API | Link | What ExamForge uses it for | Key needed |
|-----|------|----------------------------|------------|
| Open Trivia DB | https://opentdb.com/api_config.php | Acquire stage: imports sample computer science questions (category 18) into the "Computer Science Trivia" topic; they go to the review queue | No |
| Gemini API (free tier) | https://ai.google.dev/gemini-api/docs | Writes exam items from an uploaded lesson file (PDF and images are sent as files; .docx, .pptx and text are sent as extracted text) and quick drafts by topic name. Every item waits for the chair's review. Status: Inactive until `GEMINI_API_KEY` is set (free key from https://aistudio.google.com/apikey) | Yes (server side only) |

How failures are handled (`services/trivia.py`): every call runs on the server with `timeout=6`, `raise_for_status()`, a check of Open Trivia DB's own `response_code` (1 no results, 5 rate limit), and HTTP 429. Any failure raises `TriviaServiceError`, which the page shows as a friendly message and the API returns as `502 {"error": "..."}`; the system never crashes. Responses are cached on disk for 24 hours (`data/cache/`) to stay inside the free rate limit (about one request every 5 seconds). HTML entities in questions are unescaped. Tests replace the network with `unittest.mock.patch` (`tests/test_external.py`).

**Payments:** CS-10 collects no money, so no payment provider is used (as allowed by the course guide).

## 10. Installation and run

```bash
git clone https://github.com/kainomer/examforge.git
cd examforge
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
pip list                                   # confirm the installed modules (section 4)
copy .env.example .env                     # macOS/Linux: cp .env.example .env
python -m scripts.seed                     # load the sample data (asks before deleting; add --yes to skip)
python -m unittest discover -s tests -v    # all 159 tests must pass
python -m pipeline.run                     # run the processing pipeline once
flask --app app run --debug --port 8000    # or: python app.py
```

Open http://127.0.0.1:8000 and sign in with `chair` / `ExamForge2026`. (Port 8000 is used because Windows often reserves port 5000; any free port works.)

`python -m http.server` (from a folder with `index.html`) only serves static files. ExamForge needs Flask because every page runs Python logic, reads the database and serves the REST API. You can still open `docs/architecture.html` on its own with `cd docs && python -m http.server` and http://localhost:8000/architecture.html.

## 11. Environment variables

| Variable | Example | Purpose |
|----------|---------|---------|
| `SECRET_KEY` | long random string | Signs session cookies. Generate with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DATABASE_PATH` | `data/examforge.db` | SQLite file location |
| `AUTO_SEED` | `1` | Load sample data automatically when the database is empty (the first start on a new volume) |
| `DEFAULT_EXCLUDE_DAYS` | `30` | Default number of days to hold back recently used items |
| `OPENTDB_BASE_URL` | `https://opentdb.com/api.php` | Open Trivia DB endpoint |
| `OPENTDB_CACHE_HOURS` | `24` | How long Open Trivia DB results stay cached |
| `HTTP_TIMEOUT` | `6` | Seconds before an external call gives up |
| `GEMINI_API_KEY` | blank | Optional; blank keeps AI generation Inactive. Get a free key at https://aistudio.google.com/apikey, paste it here and restart the app |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model name |
| `SESSION_COOKIE_SECURE` | `0` locally, `1` on Railway | HTTPS-only cookies |

## 12. Database setup and sample data

```mermaid
erDiagram
  users ||--o{ items : writes
  users ||--o{ tos : owns
  users ||--o{ tests : generates
  topics ||--o{ topics : "parent of"
  topics ||--o{ items : groups
  tos ||--o{ tests : "used by"
  tests ||--|{ test_sets : has
  items ||--o{ item_usage : "logged in"
  tests ||--o{ item_usage : records
  pipeline_runs ||--o{ pipeline_errors : rejects
```

Seed command: `python -m scripts.seed` (rebuilds `data/examforge.db`). On Railway the app seeds itself on the first start, when the database on the volume is empty. All names and emails are made up (`@examforge.test`) and every password is stored as a scrypt hash. Code-output questions in the sample bank get their answers by actually running the code, so the answer keys are correct.

| User role | Sample accounts |
|-----------|-----------------|
| Program Chair | 21 (20 sample + demo `chair`) |
| Instructor | 21 (20 sample + demo `instructor`) |

| Main table | Records after seeding |
|------------|----------------------|
| users | 42 |
| topics | 30 (7 units, 22 lessons, 1 trivia topic) |
| items | 412 (373 approved, 34 pending, 5 rejected) |
| tos | 22 (6 department templates) |
| tests | 22 |
| test_sets | 60 |
| item_usage | 450 |
| pipeline_runs | 23 (22 seed imports + 1 run with bad rows) |

CSV samples in `data/raw/`: `items_sample.csv` (30 valid new items) and `items_bad_rows.csv` (24 rows; 12 rejected on purpose for missing stems, bad points, unknown topic, duplicates and more).

**Test login accounts (test data only):**

| Username | Password | Role |
|----------|----------|------|
| `chair` | `ExamForge2026` | Program Chair |
| `instructor` | `ExamForge2026` | Instructor |
| `leonardo.reyes` (or any sample user on the Users page) | `ExamForge2026` | as listed |

## 13. Testing

```bash
python -m unittest discover -s tests -v
python -m unittest discover -s tests -v 2> docs/test-results.txt   # save the output
```

159 tests, all passing (output in [`docs/test-results.txt`](docs/test-results.txt)).

![Test results: Ran 159 tests, OK](docs/screenshots/test-results.png)

What each test file covers:

| File | What it covers |
|------|----------------|
| `tests/test_models.py` | User hierarchy (hashing, private attribute, polymorphic permissions), each Item subclass (positive, negative, boundary), inherited and overridden methods, TOS rounding and limits, TestSet, exception hierarchy |
| `tests/test_pipeline.py` | Every stage with positive, negative and boundary cases; base class `run()` must be overridden; full run with logs; failed stage skips the rest |
| `tests/test_services.py` | Topic recursion (leaf base case, nested, cycle guard), item rules and permissions, generator (shuffle and unique modes, seed, hold-back, shortages, reuse), TOS availability, users, PDF and CSV export |
| `tests/test_external.py` | Open Trivia DB and Gemini with `unittest.mock.patch`: success, cache, timeout, HTTP errors, rate limit, inactive key |
| `tests/test_lesson_ai.py` | Lesson files: Word and PowerPoint text extraction (built in memory), PDF and image attachment, bad files (wrong type, empty, too short, broken, over 10 MB); option validation before any API call; prompt contents; forcing the requested type, difficulty and Bloom level; rate limit; a busy Gemini (503) retried and then sent to a backup model; clear messages for busy and slow replies; upload through the Import page into pending items (Gemini mocked); a new subject, unit and lesson created from the upload form only after generation succeeds (instructors too, with their items left pending); after generating, the chair is sent to the review queue and an instructor to their pending items |
| `tests/test_api.py` | Every endpoint group with the Flask test client: status codes, JSON, validation, roles, CSRF, error format, mocked external API; refusing to start on Railway or Render without a real SECRET_KEY |
| `tests/test_pages.py` | Sign-in, registration of a new user, validation messages, role checks, print and PDF |
| `tests/test_seed_and_slop.py` | 20+ users per role and 20+ rows per main table; hashed passwords; AI slop vs engineered checks |

## 14. Deployment

**Platform:** Railway (connected to this GitHub repository). New accounts start with a 30-day trial (one-time $5 credit, higher limits), then move to the permanent Free plan ($0, $5 of usage each month, no credit card). `render.yaml` is kept as a backup option for Render.

1. Push the repository to GitHub.
2. Sign in to [railway.com](https://railway.com) with the GitHub account that can see the repository, then **New Project > Deploy from GitHub repo** and pick it. Railway reads `requirements.txt` and `.python-version` (Python 3.12) and uses `railway.json`: start command `gunicorn app:app --workers 1 --threads 4 --timeout 180` (gunicorn listens on Railway's `$PORT` by itself), health check `/api/health`, restart on failure.
3. Add a **Volume** (right-click the project canvas, or press Ctrl+K and type Volume), attach it to the service and set the mount path to `/data`. This keeps the SQLite database between restarts and redeploys.
4. In the service's **Variables**, add:
   | Variable | Value |
   |---|---|
   | `SECRET_KEY` | a long random string; make one with `python -c "import secrets; print(secrets.token_hex(32))"` |
   | `DATABASE_PATH` | `/data/examforge.db` |
   | `SESSION_COOKIE_SECURE` | `1` |
   | `AUTO_SEED` | `1` |
   | `GEMINI_API_KEY` | your key (optional; switches AI generation on) |
   | `GEMINI_MODEL` | `gemini-2.5-flash` |

   The other variables in `.env.example` have working defaults. The app refuses to start on Railway or Render without a real `SECRET_KEY`.
5. **Settings > Networking > Generate Domain** gives a `https://...up.railway.app` address. On the first start the empty database seeds itself in a few seconds.
6. Test on the live URL: sign in, upload a lesson, generate a test, import from Open Trivia DB, register a new user.
7. Put the live URL at the top of this README, in the repository's About box and in the group sign-up sheet. Every merge to `main` redeploys automatically.

**Free-plan limits:** each service gets 1 vCPU and 0.5 GB RAM, one 0.5 GB volume and no custom domain. The service sleeps after 5 to 10 minutes without traffic and wakes on the next visit, so open the URL a minute before presenting. If the monthly $5 of usage runs out, the service stops until the next billing cycle (the volume and its data are kept). One worker is used so SQLite is not written by several processes at once.

## 15. AI slop vs engineered comparison

The "before" versions were generated with one short prompt each and accepted without review. They live in [`ai-slop/`](ai-slop/) and are never deployed: `slop_dashboard.html` (main screen), `slop_app.py` (one-file Flask app) and `slop_generator.py` (the test generation feature). The Compare page in the system (`/compare`) shows the screenshots side by side.

| Before (desktop) | After (desktop) |
|---|---|
| ![Slop](docs/screenshots/slop-desktop.png) | ![Engineered](docs/screenshots/engineered-desktop.png) |

| Before (phone, 390 px) | After (phone, 390 px) |
|---|---|
| ![Slop mobile](docs/screenshots/slop-mobile.png) | ![Engineered mobile](docs/screenshots/engineered-mobile.png) |

**Proof with tests.** `python ai-slop/compare.py` runs the same 10 checks on both generators (also inside the unit tests, `tests/test_seed_and_slop.py`):

| Check | AI slop | Engineered |
|-------|---------|------------|
| Builds the requested number of items | Pass | Pass |
| Follows the TOS counts per topic and difficulty | **Fail** | Pass |
| Answer key letter matches the shuffled choices | **Fail** | Pass |
| Rejects topic weights that do not add up to 100% | **Fail** | Pass |
| Gives a clear error (not a crash) when the bank is too small | **Fail** | Pass |
| Same seed rebuilds the same test | Pass | Pass |
| No repeated item inside a set | Pass | Pass |
| Skips recently used items | **Fail** | Pass |
| Uses approved items only | **Fail** | Pass |
| Sets A and B are in a different order | Pass | Pass |
| **Total** | **4 / 10** | **10 / 10** |

The comparison also caught a bug in our own first version: rounding each TOS cell separately could give one topic 7 items and the other 5 even with 50/50 weights. `compute_cells()` now uses controlled rounding that keeps both topic and difficulty totals exact.

| Area | AI slop (before) | Engineered (after) |
|------|------------------|--------------------|
| Code structure | One file mixing routes, SQL and HTML strings | Packages for models, services, pipeline, routes; one class per stage |
| Readability | Single-letter names, no docstrings | Descriptive names, docstrings, small functions |
| Validation | None; a TOS of 70% + 50% is accepted | Weights and split must total 100%; each item class validates itself; server checks on every POST and PUT |
| Error handling | `ValueError` crash when the bank is short | Custom exceptions turned into clear messages and JSON errors |
| Security | f-string SQL (injection), hard-coded secret key, plain-text passwords | `?` placeholders, secrets in `.env`, scrypt hashes, CSRF tokens, role checks |
| Accessibility | Low contrast, no labels, clickable divs | Labelled fields, focus outlines, `aria-live` updates, AA contrast in light and dark mode |
| Responsiveness | Fixed 1200 px width | Mobile-first layout, collapsible menu, scrolling tables |
| Performance | Loads every item on every request | Paged API, indexed queries, cached external API |
| Tests | None | 159 unit tests |
| Documentation | None | This README, architecture page, pipeline diagram |

## 16. AI usage disclosure

| Tool | Used for |
|------|----------|
| Claude (Anthropic) | Helped draft the code structure, sample item bank, tests and documentation. Also helped with the redesign (forest theme, animated logo, dashboard guide, page help notes, AA contrast check) and the lesson-to-questions feature (`services/lesson_reader.py`, `GeminiDrafter.generate_from_lesson`, its tests). Every part was reviewed, run and tested by the group; members can explain each file (see `docs/DEFENSE.md`). |
| Google Gemini (inside the system) | Writes draft exam items from uploaded lessons when `GEMINI_API_KEY` is set. Drafts are never used directly: the program chair reviews each one. |
| One-prompt AI output | Produced the unreviewed `ai-slop/` versions on purpose for section 15. |
| Claude Code (Anthropic) | Set up the GitHub repository, feature branches and pull requests, and the Render deployment. Pull requests were reviewed and merged by group members. |

## 17. Contributors

| Name | GitHub username | Role in `docs/TEAM_PLAN.md` | Owns and presents |
|------|-----------------|-----------------------------|-------------------|
| Egie Boy Paragas Dela Cruz | [`@egie264394-dev`](https://github.com/egie264394-dev) | Member 1: Backend and data | Models and custom exceptions, SQLite schema, topic tree recursion, item, TOS and user services, REST API, security (CSRF, roles), seed data |
| Lorren De Guzman Rabe | [`@lorrenrabe`](https://github.com/lorrenrabe) | Member 2: Pipeline, generator, external APIs, tests | Six-stage import pipeline, randomized test generator and PDF export, Open Trivia DB client, Gemini lesson generation (`services/gemini.py`, `services/lesson_reader.py`), the unit tests |
| Patricia Capinpin | [`@kainomer`](https://github.com/kainomer) | Member 3: Frontend, docs, deployment | Pages and forest-themed UI, animated logo, architecture page, AI slop comparison, screenshots, README, GitHub repository and Render deployment |

Every member reviews and merges pull requests from their own account, and everyone can explain every part of the system (`docs/DEFENSE.md`).

Suggested split of work and commits per member: [`docs/TEAM_PLAN.md`](docs/TEAM_PLAN.md). Q&A preparation: [`docs/DEFENSE.md`](docs/DEFENSE.md).
