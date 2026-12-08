# Team plan: who owns what, and how to commit it

The course checks **Insights > Contributors**, the commit history and pull requests. Each member must push their own work from their own GitHub account, on feature branches, merged through pull requests reviewed by a teammate. One big upload, or all commits from one account, loses points.

Do not fake history (no backdated commits). Instead, bring the code in piece by piece: each member adds and commits the files they own, explains them to the group, and opens a pull request. Spread the pull requests over several days before the presentation.

## 1. One-time setup

**Repository owner (one member):**
1. Create an empty GitHub repository named `examforge` (no README, so the first push is clean).
2. Settings > Collaborators > Add people: invite the other two members (and the instructor if the repository is private).
3. Push only the skeleton first (see "Day 1" below).

**Every member, on their own computer:**
```bash
git config --global user.name "Your Full Name"
git config --global user.email "the-email-on-your-github-account@example.com"
git clone https://github.com/OWNER/examforge.git
cd examforge
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt   # once requirements.txt is in main
```
GitHub only counts commits whose email matches the member's GitHub account.

## 2. Ownership

| Member | Owns (builds, commits, presents, and answers questions on first) |
|--------|-----------------------------------------------------------------|
| **Member 1: Backend and data** | `config.py`, `db.py`, `factory.py`, `app.py`, `security.py`, `models/`, `services/item_service.py`, `services/topic_service.py`, `services/tos_service.py`, `services/user_service.py`, `services/stats_service.py`, `routes/api.py`, `scripts/` |
| **Member 2: Pipeline, generator, external API, tests** | `pipeline/`, `services/generator.py`, `services/test_service.py`, `services/trivia.py`, `services/gemini.py`, `services/export_service.py`, `data/raw/`, `tests/` |
| **Member 3: Frontend, docs, deployment** | `routes/pages.py`, `templates/`, `static/`, `docs/architecture.html`, `docs/pipeline.md`, `ai-slop/`, `docs/screenshots/`, `railway.json`, `README.md` |

Everyone still learns every part (section 15 of the guide): use `docs/DEFENSE.md` for mock Q&A.

## 3. Suggested pull requests (one branch each)

| Day | Branch | Member | Files | Commit message example |
|-----|--------|--------|-------|------------------------|
| 1 | `chore/skeleton` | 1 | `.gitignore`, `.env.example`, `requirements.txt`, `.python-version`, `config.py` | `chore: project skeleton, config and requirements` |
| 1 | `feat/models` | 1 | `models/` | `feat: user, item and TOS classes with custom exceptions` |
| 1 | `feat/database` | 1 | `db.py` | `feat: SQLite schema with parameterized queries` |
| 2 | `feat/pipeline` | 2 | `pipeline/`, `data/raw/` | `feat: six-stage import pipeline with run log` |
| 2 | `feat/item-services` | 1 | `services/item_service.py`, `topic_service.py`, `tos_service.py`, `user_service.py`, `stats_service.py` | `feat: item, topic and TOS services with recursion over the topic tree` |
| 2 | `feat/generator` | 2 | `services/generator.py`, `services/test_service.py`, `services/export_service.py` | `feat: randomized test generator with answer keys and PDF export` |
| 3 | `feat/external-api` | 2 | `services/trivia.py`, `services/gemini.py` | `feat: Open Trivia DB client with timeout and cache` |
| 3 | `feat/api` | 1 | `security.py`, `routes/api.py`, `factory.py`, `app.py`, `routes/__init__.py` | `feat: REST API with CSRF and role checks` |
| 3 | `feat/seed` | 1 | `scripts/` | `feat: seed script with 20+ users per role` |
| 3 | `feat/ui` | 3 | `routes/pages.py`, `templates/`, `static/` | `feat: pages for item bank, review, TOS and tests` |
| 4 | `test/unit-tests` | 2 | `tests/` | `test: unit tests for stages, classes, API and mocked APIs` |
| 4 | `docs/architecture` | 3 | `docs/architecture.html`, `docs/pipeline.md` | `docs: architecture page and pipeline diagram` |
| 4 | `feat/ai-slop-compare` | 3 | `ai-slop/`, `templates/compare.html`, `docs/slop-comparison.json` | `feat: AI slop comparison with tests` |
| 4 | `chore/deploy` | 3 | `railway.json`, `docs/screenshots/`, `README.md`, `docs/test-results.txt` | `docs: README, screenshots and Railway deployment` |

For each row:
```bash
git checkout main && git pull
git checkout -b feat/pipeline
# copy in your files, run: python -m unittest discover -s tests -v
git add pipeline/ data/raw/
git commit -m "feat: six-stage import pipeline with run log"
git push -u origin feat/pipeline
```
Then open a pull request on GitHub, ask a teammate to review it (Reviewers), and merge after approval. Make small follow-up commits too (fixes, comments, a new test) so each member's history is spread out.

**Note:** some later files depend on earlier ones (for example `routes/api.py` needs `services/`). Merge in the order above; the app and the full test suite only run once all pull requests up to Day 4 are merged.

## 4. Presentation split (10 to 15 minutes)

| Minutes | Part | Presenter |
|---------|------|-----------|
| 1 to 2 | Problem, users, objectives | Member 3 |
| 2 | Architecture page and pipeline visualization | Member 3 |
| 4 to 5 | Live demo: sign in as chair, review an item, build a TOS, generate Sets A to C, print, Open Trivia DB import; register a new user on the spot and generate a test as that user; invalid data (TOS 90%, short question); edit and delete an item | Member 1 (chair flows) and Member 2 (generator and import) |
| 1 to 2 | Run tests, `pip list`, `python -m pipeline.run`, start locally | Member 2 |
| 1 to 2 | AI slop vs engineered (Compare page, `python ai-slop/compare.py`) | Member 3 |
| 1 to 2 | GitHub contributors and README | Member 1 |

Rehearse twice with a timer, on the live URL and the PC you will use. Open the live URL a few minutes early (Railway sleeps after 5 to 10 idle minutes and wakes on the first visit).
