# Q&A preparation

In the real Q&A, the member who is asked answers alone, in their own words, and opens the code to show it. Use this sheet for mock Q&A: one member asks, another answers without notes, then check against the answer here.

## The panel's practice questions (section 15 of the guide)

**1. Walk us through the pipeline stages. What happens to a row with a bad date or a negative number, and where can we see it?**
Acquire reads the rows, Validate checks them, Clean standardizes and removes duplicates, Process builds Item objects, Store inserts them, Serve writes the summary. A row with `points = -3` fails `check_row()` in `pipeline/validate.py`, which raises `InvalidItemError("Points -3 is outside 1 to 10.")`. `ValidateStage.run()` catches it, calls `ctx.reject()`, and keeps going. The row and reason are saved in `pipeline_errors` and shown on `/pipeline` and in `GET /api/pipeline/runs/<id>`. Demo: `python -m pipeline.run --file data/raw/items_bad_rows.csv`. (ExamForge has no date column in imports; the same flow applies to any bad value.)

**2. Where do you use inheritance and polymorphism?**
`models/item.py`: `Item` is the base class; `MultipleChoiceItem`, `TrueFalseItem` and `IdentificationItem` override `validate()`, `check_answer()` and `shuffled_choices()`. `build_set()` in `services/generator.py` calls `item.shuffled_choices(rng)` without knowing the type: MCQ shuffles and recomputes the letter, True/False keeps True first, Identification has no choices. Also `PipelineStage.run()` in `pipeline/base.py` (each stage overrides it) and `User.can_review()` (only `ProgramChair` returns True).

**3. Show one custom exception: where is it raised, where is it caught, and what does the user see?**
`InsufficientItemsError` in `models/exceptions.py` (status 409). Raised in `services/generator.py` `_raise_if_short()` when a TOS cell has too few approved items. Caught by the error handler in `factory.py` (`handle_domain_error`), which returns `409 {"error": "Not enough approved items for the TOS. Lists (difficult): need 4, have 2..."}`. The Generate page shows that message in a red box. Demo: build a TOS of 150 items on one lesson.

**4. Where do you use recursion, and what is the base case?**
`collect_topic_ids()` in `services/topic_service.py`. Topics are a tree (unit to lessons, any depth). Given a topic it returns itself plus every descendant. Base case: a topic with no children returns `[topic_id]`. A `seen` set stops it if bad data ever makes a cycle. It lets a TOS row say "Unit 3: Data Structures" and still pull items from Lists, Tuples, Dictionaries and Sets.

**5. Why use a virtual environment? What is the difference between pip list and pip freeze?**
A virtual environment keeps this project's packages and versions separate from other projects and from the system Python. `pip list` prints a readable table of installed packages; `pip freeze` prints `name==version` lines in requirements format, which we saved with `pip freeze > requirements.txt` so anyone can reinstall the same versions.

**6. What does Flask do that python -m http.server cannot?**
`http.server` only sends files from a folder. Flask runs Python code for each request: it checks the session, reads and writes the database, applies business rules and returns JSON from our REST API.

**7. Why do your SQL queries use ? placeholders instead of joining strings?**
The database driver sends the values separately from the SQL text, so user input can never change the query (SQL injection). The slop version (`ai-slop/slop_app.py`) builds SQL with f-strings; typing `' OR 1=1 --` as the username would log in without a password, because `--` comments out the password check.

**8. How does your system know that a payment really succeeded?**
CS-10 collects no money, so there is no payment. In general you trust only the provider's server-to-server webhook after verifying its signature, never the browser redirect, because anyone can open the success URL by hand.

**9. What happens when the external API is slow or down? Show the timeout and the fallback.**
`services/trivia.py` `TriviaClient.fetch()` calls `requests.get(..., timeout=6)`, checks `raise_for_status()`, 429 and Open Trivia DB's own `response_code`. Any failure raises `TriviaServiceError` with a friendly message. The pipeline marks the Acquire stage failed and skips the rest; the page shows "Import failed at the Acquire stage: Open Trivia DB took too long to answer". The API returns 502. Results are cached for 24 hours in `data/cache/`.

**10. Show a unit test that replaces the external API with a fake. Why fake it?**
`tests/test_external.py` `test_timeout_gives_friendly_error` uses `@mock.patch("services.trivia.requests.get", side_effect=requests.Timeout)`. Fakes make tests fast, repeatable and independent of the internet and of rate limits, and let us test failures we cannot cause on demand.

## More questions to expect

| Question | Short answer and where to show it |
|----------|-----------------------------------|
| How do Sets A, B and C differ? | Shuffle mode: same items, new order per part and new choice order; the answer letter is recomputed (`MultipleChoiceItem.shuffled_choices`). Unique mode: no item appears in two sets (`select_for_cells` with `exclude_ids`). |
| How do you stop a test from repeating questions from last week? | `recent_item_ids()` returns items with `last_used_at` within N days as a set; `select_for_cells()` skips them. Every use is written to `item_usage` in `save_test()`. |
| How are TOS counts rounded so they add up? | `largest_remainder()` splits the total by topic weights and by the difficulty split; `compute_cells()` gives each cell its floor, then adds items to the largest fractions without breaking either total (`models/tos.py`). |
| Why can the same seed rebuild the same test? | The generator uses `random.Random(seed)`, its own random generator, so the sequence of picks is the same for the same seed and data. |
| Where are passwords stored? | Only as scrypt hashes from `werkzeug.security.generate_password_hash`, in `User.__password_hash`. `check_password()` compares safely. |
| What is CSRF and how do you block it? | Another site tricking a signed-in browser into posting to us. Every form and fetch sends a per-session token (`security.py` `check_csrf`). |
| What is `_email` vs `__password_hash`? | One underscore: protected by convention, read through the `email` property whose setter validates. Two underscores: name-mangled to `_User__password_hash` so it is not touched by accident. |
| Why does an instructor's item need review? | Quality control: only `approved` items are picked by the generator. The chair's items skip review (`create_item`, `user.can_review()`). |
| Where are sets used besides duplicates? | `seen_topics` in `TableOfSpecifications.validate()`, `taken` in `select_for_cells()`, `accepted_answers()` in `IdentificationItem`. |
| Where is try/except/else/finally? | `PipelineStage.execute()` in `pipeline/base.py`: except marks failed, else marks done, finally records time and rejected count. |
| What happens to data on Render after a restart? | The free plan has no permanent disk; SQLite resets and `seed_if_empty()` reloads sample data (`AUTO_SEED=1`), so the demo always has data. To keep data, the same code runs on Railway with a volume (`railway.json`, `DATABASE_PATH=/data/examforge.db`). |
| Why one Gunicorn worker? | SQLite handles one writer at a time; several worker processes could collide. Threads are enough for a class demo. |
| Show the 20 users per role. | `/users` page or `GET /api/stats/summary` (`users_by_role`); `tests/test_seed_and_slop.py`. |
| How does the system write questions from a lesson? | Import page, "Generate questions from a lesson". `services/lesson_reader.py` reads the file: PDF and images are sent to Gemini as files; `.docx` and `.pptx` are ZIP archives of XML, so the text is pulled out with `zipfile` and `ElementTree` (no extra packages). `GeminiDrafter.generate_from_lesson()` checks the options first (1 to 30 items, at least one type), sends the prompt, and `parse_lesson()` forces the requested type, difficulty and Bloom level. The rows then go through the normal pipeline (`ListAcquire`, validate, clean, process, store) as `pending`. |
| Can the AI put a wrong question straight into a test? | No. AI items are saved as `pending` with source `lesson`; the generator only picks `approved` items, so the chair reviews each one first. The pipeline also rejects malformed items (stem length, MCQ answer not in the choices). |
| Is ExamForge only for Python? | No. Python is only the sample data. On the Import page, "+ New topic" lets any signed-in user type a new subject, unit and lesson. `topic_service.check_new_lesson_topic()` validates the names first, and `save_new_lesson_topic()` saves them only after Gemini succeeds, so a failed call leaves no empty topics. Instructors may add topics here because their items still wait as `pending` for the chair. |
| What if Gemini is down or the free limit is reached? | `AIDraftServiceError` with a friendly message (429 means "wait a minute"); nothing is saved. Tests mock the API (`tests/test_lesson_ai.py`). |

## Live checks the panel will do

- Create a new user: `/register` (instructor) or `/users` as chair (either role). Then sign in and generate a test from a template TOS.
- Sign in as sample users: `chair`, `instructor`, or any username on `/users`, password `ExamForge2026`.
- Invalid data: TOS weights 90% (red total, server error message), a question under 10 characters, an MCQ answer that is not a choice, registration with a short password.
- Edit and delete: edit an item, delete an item or a TOS (confirmation dialog).
