# Development Log

A running record of what was built, why each decision was made, and what went wrong along the way.

---

## Step 1 – Project setup and first extract (2026-12-21)

### What I did
- Created the project with a Python 3.11 virtual environment and `requirements.txt`.
- Initialised a Git repository and wrote `.gitignore` before adding any secrets.
- Obtained a TMDB API Read Access Token and stored it in a git-ignored `.env` file, with a committed `.env.example` template.
- Wrote `src/extract.py`, which fetches one page (20 movies) from `/movie/popular`.

### Decisions
- **`venv` + `requirements.txt` over conda/poetry/uv:** built into Python, transparent, and easy for GitHub Actions to reproduce. A move to `uv` may come later.
- **`.gitignore` before the token:** once a secret is committed it stays in Git history even if the file is deleted later. Secure by default.
- **Bearer token in a header instead of the v3 `api_key` query parameter:** query strings end up in server, proxy and error logs; headers usually do not.
- **Config from environment variables:** the code always reads `os.environ`. Locally `python-dotenv` fills it from `.env`; in CI GitHub Secrets will fill it. The same code runs in both places.
- **`timeout` on every request:** without it, a hanging API call would block the scheduled job forever without failing.
- **`raise_for_status()`:** HTTP errors fail loudly instead of an error body being processed as data.

### Problems and solutions
- **`.gitignore` was created as a folder** (via `mkdir`) instead of a file, so Git ignored nothing and `.venv/` showed up in `git status`. Fixed by removing the empty folder and creating a file. Verified with `git check-ignore -v .env`.

### Observations for later steps
- `genre_ids` holds numeric IDs, not names. These need a lookup from the genres endpoint, which points to a separate `genres` table with a many-to-many relation.
- The API reports `total_pages: 1001`, but TMDB only serves up to page 500. Pagination must respect this.
- `overview` (the NLP input) may be empty for some movies. This is a first data quality check candidate.

---

## Step 2 – Robust extract: pagination, retries, raw storage (2026-12-21)

### What I did
- Fetch several pages of popular movies (5 pages = 100 movies per run) instead of one.
- Added automatic retries with exponential backoff for transient failures.
- Fetch the official genre list (`/genre/movie/list`) to map `genre_ids` to names later.
- Save every raw API response to `data/raw/<name>_<UTC timestamp>.json` with metadata.
- Replaced `print` with the `logging` module.

### Decisions
- **`requests.Session`:** reuses one TCP/TLS connection for all calls and sets the auth headers once.
- **urllib3 `Retry` instead of a hand-written loop or the `tenacity` library:** it already ships with `requests`, is battle-tested, and handles backoff and `Retry-After` for us. It only retries on 429 (rate limit) and 5xx (server errors). A 401 or 404 will not fix itself, so retrying those would only hide the problem.
- **Exponential backoff (1s, 2s, 4s, ...):** gives an overloaded server time to recover instead of hammering it.
- **Page limit = `min(requested, total_pages, 500)`:** TMDB reports more than 500 pages but refuses to serve them.
- **Keep the raw data (a "raw/bronze layer"):** if the transform logic has a bug, I can fix it and reprocess without calling the API again. It is also a record of exactly what the API returned on a given day.
- **UTC timestamps in file names:** the pipeline will run on GitHub's servers, which use UTC. A single time zone avoids confusion and keeps file names sorted chronologically.
- **`logging` instead of `print`:** timestamps and log levels for free, and the output can later go to a file or CI logs without code changes.

### Observations for later steps
- A run currently takes about one second, so 5 pages stays well within TMDB's rate limits.
- Each daily run creates new raw files. A retention policy (or relying on CI's temporary disk) will be needed.

---

## Step 3a – Data exploration and schema design (2026-12-21)

### What I did
- Added pandas and wrote `scripts/explore_raw.py` to profile the latest raw extract.
- Designed the SQLite schema in `sql/schema.sql` and tested its constraints against an in-memory database.

### Findings from the exploration (100 movies)
| Finding | Consequence |
|---|---|
| No `null` values, but `release_date` is `""` for 1 movie | Missing data comes as empty strings; `isna()` alone misses it. Convert `""` to NULL. |
| 2 movies have `vote_count = 0` and `vote_average = 0.0` | 0.0 here means "not rated", not "rated zero". Store NULL so averages are not dragged down. |
| Release dates range up to 2027 | Upcoming movies are popular too. Not an error, but worth a data quality warning. |
| 1 movie has no genres; all genre ids exist in the genre list | Handle empty genre lists without failing. |
| `adult`, `video`, `softcore` are `False` for every movie | No information. Dropped. |
| Overviews are 58–523 characters | Within typical NLP model input limits (~512 tokens). |
| No duplicate ids within one run, but the same movies return every day | Drove the main schema decision below. |

### Decisions
- **Snapshot design instead of "current state only":** stable attributes (title, overview, release date) live in `movies`; daily-changing values (popularity, rank, votes) go into `movie_snapshots` with one row per movie per day. Overwriting would lose history; snapshots enable trend queries such as "which movie climbed fastest this week".
- **Composite primary key `(snapshot_date, movie_id)`:** running the pipeline twice on the same day cannot create duplicate rows. This makes the load step idempotent.
- **Many-to-many `movie_genres` table** instead of storing `genre_ids` as a list in one column (first normal form).
- **Constraints in the database (`CHECK`, `FOREIGN KEY`, `NOT NULL`)** as a last line of defence: even if the Python cleaning has a bug, invalid data cannot get in. Verified: `vote_average = 11`, an unknown `movie_id` and a same-day duplicate were all rejected.
- **`PRAGMA foreign_keys = ON`:** SQLite does not enforce foreign keys by default. This must be set on every connection.
- **Dates as ISO-8601 `TEXT`:** SQLite has no native date type; ISO strings sort correctly and work with SQLite's date functions.
- **`popularity_rank`** is derived from the order of the API response, so the extract must preserve that order.
- **Indexes** on `movie_genres(genre_id)` and `movie_snapshots(movie_id)` for the "by genre" and "history of one movie" queries. The primary keys already cover the other directions.

---

## Step 3b – Transform and first unit tests (2026-12-21)

### What I did
- Wrote `src/transform.py`: reads the latest raw files, applies the cleaning rules, and returns one DataFrame per table.
- Added 9 unit tests in `tests/test_transform.py` (all passing).
- Split dependencies: `requirements.txt` (runtime) and `requirements-dev.txt` (adds pytest).
- Result on real data: 100 movies, 19 genres, 269 movie–genre links, 100 snapshots.

### Decisions
- **Pure functions (`clean_movies`, `build_tables`) separated from file I/O:** they take data in and return data out, so tests can feed them small hand-made records without touching the API or disk.
- **Rank assigned before deduplication:** if the API ever returns a movie twice, the copy with the better rank is kept.
- **Strip whitespace before checking for empty strings:** `"   "` is as missing as `""`.
- **Invalid dates become missing (`errors="coerce"`) instead of crashing:** one bad date should not stop the whole daily run. Data quality checks will report these later.
- **Unknown genre ids are filtered with a warning:** the foreign key in `movie_genres` would reject them anyway; filtering first gives a clear log message instead of a database error.
- **Snapshot date comes from the extract time (UTC), not from "today":** reprocessing an old raw file gives the correct historical date. This is why the first snapshot is dated 2026-12-20: the extract ran at 22:51 UTC, which was already 01:51 on the 21st in Turkey.
- **Test helper `make_movie(id, **overrides)`:** each test builds a valid record and changes only the field it is about, which keeps the tests short and readable.
- **Separate dev requirements:** the GitHub Actions job that runs the pipeline does not need pytest.

### Problems and solutions (Step 3b)
- **PowerShell quoting broke an inline `python -c` test:** SQL with quotes and `NULL` inside a PowerShell string was parsed by PowerShell itself. Moved the test code into a file instead of fighting the quoting.

---

## Step 4 – Load into SQLite (2026-12-21)

### What I did
- Wrote `src/load.py`: creates the schema if needed and writes the four tables to `data/movies.db`.
- Added 7 load tests in `tests/test_load.py` (16 tests in total, all passing).
- Moved the shared `make_movie` test helper into `tests/factories.py`.
- Verified on real data: loading the same extract twice leaves the row counts unchanged
  (100 movies, 19 genres, 269 links, 100 snapshots).

### Decisions
- **UPSERT (`INSERT ... ON CONFLICT DO UPDATE`) instead of delete-and-reload:** existing rows are updated in place, so history in other tables is never touched and re-runs are safe.
- **`first_seen_date = MIN(old, new)`, `last_seen_date = MAX(old, new)`:** the seen-dates only ever widen. Reprocessing an older raw file (backfill) cannot move `last_seen_date` backwards.
- **Movie genres are replaced, not merged:** if TMDB re-tags a movie, the old link would otherwise stay forever. The delete and insert happen in the same transaction, so readers never see a movie without genres.
- **Snapshot UPSERT on `(snapshot_date, movie_id)`:** a second run on the same day overwrites that day's values instead of failing or duplicating.
- **One transaction for the whole load (`with conn:`):** if anything fails, everything is rolled back. A half-loaded day (movies without snapshots) is impossible. A test forces a CHECK violation in the last table and proves the first tables are rolled back too.
- **Load order genres → movies → movie_genres → snapshots:** parents before children so foreign keys are always satisfied.
- **`executemany` with named parameters (`:movie_id`):** one prepared statement for all rows, and parameter binding instead of string formatting, which rules out SQL injection.
- **`to_records()` converts pandas missing values to `None`:** `sqlite3` stores `None` as NULL, but it does not understand pandas' `NaN`/`NA` or NumPy number types. Casting to `object` first turns them into plain Python values.
- **In-memory database (`:memory:`) for tests:** every test gets a fresh, isolated database, and the suite runs in about a second.

---

## Step 5 – NLP enrichment: emotion of movie overviews (2026-12-21)

### What I did
- Installed CPU-only PyTorch and HuggingFace `transformers`.
- Compared two pre-trained models on 12 real overviews (`scripts/compare_models.py`) before choosing one.
- Added the `movie_emotions` table and `src/enrich.py`, which scores each overview once per model.
- Added 5 tests with a fake classifier (21 tests in total, all passing).
- Real run: 100 overviews scored in about 21 seconds on a laptop CPU; a second run skipped the model and took 1 second.

### Model comparison
| Movie | Genres | SST-2 (pos/neg) | Emotion (7 classes) |
|---|---|---|---|
| The Dark Knight | Action, Thriller, Crime | POSITIVE 0.99 | fear 0.98 |
| The Godfather | Drama, Crime | POSITIVE 0.99 | anger 0.92 |
| Fight Club | Drama, Thriller | POSITIVE 0.90 | fear 0.61 |
| Titanic | Drama, Romance | POSITIVE 1.00 | sadness 0.45 |
| LOTR: The Return of the King | Adventure, Fantasy, Action | POSITIVE 1.00 | disgust 0.85 |

- **My hypothesis was wrong.** I expected the review-trained SST-2 model to call dark plots NEGATIVE. Instead it labelled 11 of 12 overviews POSITIVE at ~99% confidence. A model that is confidently uninformative is worse than one that admits doubt.
- **Cause: domain shift.** SST-2 was trained on movie *reviews*, where wording expresses the reviewer's opinion. Overviews describe *events*, which is a different kind of text.
- **Chosen model: `j-hartmann/emotion-english-distilroberta-base`.** Its labels vary and mostly match intuition, and its confidence drops on ambiguous texts. It is not perfect (e.g. "disgust" for The Return of the King).

### Validation against genres
Genres are independent of the model, so they make a rough sanity check:

| Genre | Movies | Classified *fear* | Classified *joy* |
|---|---|---|---|
| Horror | 8 | 75% | 0% |
| Adventure | 40 | 48% | 8% |
| Comedy | 27 | 19% | 4% |
| Drama | 22 | 14% | 0% |

Horror is clearly the most "fearful" genre, as expected. Only 3 of 100 overviews are *joy*, including only 4% of comedies: plot summaries focus on conflict, so the model sees threat and struggle even in comedies. This is a known limitation, documented rather than hidden.

### Decisions
- **Pre-trained model, no fine-tuning:** the goal is the data-engineering around a model, not training one. There are no labelled overview emotions to train on anyway.
- **Store only the top emotion and its score:** enough for distribution and genre reports, and keeps the table simple. The full 7-score distribution can be added later if needed.
- **Score once per (overview, model):** the result row stores a SHA-256 hash of the overview and the model name. A movie is rescored only if its overview changed or the model changed. Inference is the slowest part of the pipeline, so this matters for a daily job.
- **Lazy model loading:** the model is loaded only if there is something to score, and `transformers` is imported inside the loader function. Most daily runs will only see a few new movies.
- **Classifier injected as a parameter:** `enrich()` receives a function that returns a classifier. Tests pass a fake one, so they run in seconds without downloading 330 MB. The same idea as dependency injection in C#.
- **CPU-only PyTorch:** about 10x smaller than the default CUDA build; GitHub Actions runners have no GPU.
- **`truncation=True`:** inputs longer than the model's 512-token limit are cut instead of crashing. Current overviews are far below that limit.

### Problems and solutions
- **`pip freeze` produced the wrong `requirements.txt`:** it lists every transitive package, Windows-only extras, and dev tools like pytest. It also cannot express where the CPU build of torch comes from. Rewrote it by hand with only the direct dependencies, pinned, plus `--extra-index-url` for the CPU torch wheels. Verified with `pip install --dry-run`.

---

## Step 6 – Data quality checks and a single pipeline entry point (2026-12-21)

### What I did
- Added `src/quality.py` with 13 checks: 7 blocking (ERROR) and 6 reporting (WARNING).
- Added the `quality_checks` table. Every check result of every run is stored.
- Added `src/pipeline.py`: one command runs extract → transform → quality checks → load → enrichment, with logs to the console and to `data/logs/pipeline.log`.
- Refactored each step to expose a callable function (`run_extract`, `transform_files`) next to its own `main()`.
- Added 8 quality tests (29 tests in total, all passing).
- Verified both paths on real data: a normal run (13 checks passed, exit code 0) and a forced failure (threshold of 1000 movies) that stopped before loading and exited with code 1.

### Checks
| Severity | Check | Rule |
|---|---|---|
| ERROR | movie_count | at least half the expected movies (50) |
| ERROR | genre_count | genre list not empty |
| ERROR | duplicate_movie_ids, duplicate_snapshots | none |
| ERROR | missing_required_fields | movie_id, title, popularity, vote_count present |
| ERROR | vote_average_out_of_range | within 0–10 |
| ERROR | negative_popularity_or_votes | none |
| WARNING | missing_overview_pct | ≤ 10% |
| WARNING | missing_release_date_pct | ≤ 10% |
| WARNING | unrated_pct | ≤ 20% |
| WARNING | movies_without_genres_pct | ≤ 10% |
| WARNING | release_date_far_future | none more than 365 days ahead |
| WARNING | invalid_language_code | all 2-letter ISO 639-1 |

### Decisions
- **Check before loading ("quality gate"):** bad data is stopped before it reaches the database, instead of being cleaned up afterwards.
- **Two severities:** ERROR means the data would corrupt the database or the reports, so the run stops. WARNING means the data is usable but unusual, so it is recorded and the run continues. Treating everything as an error would make the daily job fail for harmless reasons.
- **`movie_count` is the most important check:** an API outage or a changed response can return 0 or 20 movies without any HTTP error. Without this check, a "successful" run would quietly load almost nothing.
- **Some checks overlap with database constraints on purpose:** a constraint only says "CHECK constraint failed"; a quality check names the problem, counts the rows, and is stored for history.
- **Results stored with the measured value and threshold:** it is possible to see trends ("missing overviews rising from 2% to 9%") before a warning even fires.
- **Results are saved before the gate decides:** a failed run still leaves a record of why it failed.
- **Thresholds as named constants derived from the config:** `MIN_MOVIES` follows `PAGES_TO_FETCH`, so fetching more pages updates the check automatically.
- **Non-zero exit code on failure:** the scheduler (GitHub Actions) sees the run as failed and notifies the owner. A pipeline that logs an error but exits 0 fails silently.
- **Two log handlers:** the console for CI logs, and a file for local history.

### Problems and solutions
- **My first failure test proved less than it seemed.** I compared the snapshot row count before and after a blocked run: 100 and 100. But that run fell on the same UTC day as the previous successful run, and a successful load would also have left 100 rows because of the UPSERT. The real evidence came from the log: the blocked run has no `load` or `enrich` lines after the quality check. Lesson: check that a test could actually fail before trusting that it passed.

---

## Step 7 – Scheduling with GitHub Actions (2026-12-21)

### What I did
- Added `.github/workflows/pipeline.yml`: runs the pipeline every day at 06:00 UTC, and on demand.
- Added `.github/workflows/tests.yml`: runs the test suite on every push and pull request. The first run passed on Linux, which shows the code is not tied to Windows.
- Stored the TMDB token as the repository secret `TMDB_API_TOKEN`. The code reads it from the environment, exactly as it reads `.env` locally, so no code changed.

### Decisions
- **Where the database lives between runs.** Every Actions run starts on a fresh, empty machine, so the SQLite file has to be stored somewhere. Options considered:
  | Option | Why not / why |
  |---|---|
  | Commit `movies.db` to the repo | Git keeps a full copy of a binary on every change. A daily commit would grow the repo by hundreds of MB per year. |
  | Workflow artifacts | Expire after at most 90 days, and finding the previous run's artifact needs extra scripting. |
  | Actions cache | Evicted after 7 days without use, with no guarantee. Not acceptable as the only copy of the data. |
  | **Release asset (chosen)** | `movies.db` is attached to a fixed `data` release and replaced after each successful run. No repo growth, no expiry, and a public download link. Only the latest file is kept, but the history lives inside it (`movie_snapshots`). |
- **The cache is still used, for things that can be rebuilt:** pip downloads and the 330 MB HuggingFace model. Losing them only costs time.
- **Never overwrite good data with an empty database.** If the download step treated every failure as "no database yet", a network error would start an empty database, the run would succeed, and the upload would replace the full history. The workflow therefore checks whether `movies.db` exists in the release first. If it exists, any download error fails the job. An empty start happens only when there is genuinely no database.
- **Upload only after success:** a failed run leaves the previous database untouched. Combined with the transactional load and the quality gate, a bad day cannot damage stored data.
- **Logs uploaded with `if: always()`:** the log matters most when the run failed. Kept for 30 days.
- **`concurrency` group:** a manual run and a scheduled run can never write the same database at the same time.
- **`timeout-minutes: 30`:** a hanging job is killed instead of consuming runner minutes for hours. The same idea as the HTTP timeout, at the job level.
- **Least privilege:** the workflow token gets only `contents: write`, which uploading a release asset needs.
- **06:00 UTC:** TMDB's popularity scores are recalculated daily, and an early run means the data is fresh at the start of the working day in Turkey.

### Known limitations
- GitHub may start scheduled runs some minutes late when its runners are busy. Exact timing does not matter for daily snapshots.
- GitHub disables scheduled workflows in public repositories after 60 days without activity. The report step (next) will commit a small text report regularly, which also keeps the schedule alive.

### Problems and solutions
- **The first scheduled run failed with `401 Unauthorized`.** The same code worked locally, and the "token is not set" check did not fire, so the secret existed but held a value TMDB rejected, most likely a copy-paste mistake (variable name included, the short v3 API key instead of the Read Access Token, or stray whitespace). Secrets cannot be read back, so the code had to explain the problem itself:
  - the token is stripped of surrounding whitespace and newlines;
  - a warning is logged if it does not start with `eyJ` (every JWT does). Only the length is logged, never the value;
  - a 401 response raises an error that says exactly what to check, instead of a generic HTTP error.
  The safety design worked as intended during the failure: the upload step was skipped, the log was still kept as an artifact, and no data was touched.

### Verification on GitHub Actions
- **Run #1** failed with 401 (see above). Upload skipped, log kept: the failure path worked.
- **Run #2** succeeded from an empty database: 100 movies, 269 genre links, 100 emotions, 13/13 quality checks passed. The emotion distribution was identical to the local Windows run (fear 35, neutral 23, anger 15, ...), so results are reproducible across operating systems.
- **Run #3** proved the "existing database" path, which run #2 could not test. Evidence from the downloaded `movies.db`, not just a green tick:
  - `quality_checks` holds two runs (23:52 and 23:55 UTC), so run #3 continued the database from run #2 instead of starting empty;
  - all 100 emotion rows still carry run #2's `scored_at`, so nothing was rescored and the model was never loaded (the pipeline step took 1 second);
  - `movie_snapshots` stayed at 100 rows because both runs fell on the same UTC day (idempotent UPSERT).
- Updated the actions to their current major versions (`checkout@v7`, `setup-python@v7`, `cache@v6`, `upload-artifact@v7`) after the runner warned that Node.js 20 actions are deprecated. Tests and pipeline both passed on the new versions.

---

## Step 8 – SQL report layer (2026-12-21)

### What I did
- Wrote 7 report queries in `sql/reports/`: dataset overview, top 10, rank movers, new entries, genres, emotion by genre, and data quality over 30 days.
- Added `src/report.py`, which runs the queries and writes `reports/latest.md`.
- Added two workflow steps: build the report after the database upload, and commit it when it changed.
- Added 6 report tests (38 tests in total, all passing).
- Rendered the report from the database produced on GitHub Actions to check the output.

### Decisions
- **Reporting is a separate step, not part of `pipeline.py`.** If reporting ran inside the pipeline, a bug in a report query would make the pipeline exit with code 1, the upload step would be skipped, and that day's snapshot would be lost even though the data was fine. The report only reads the database, so it runs after the upload.
- **One `.sql` file per query instead of SQL strings in Python:** queries can be read, reviewed and run in any SQLite client (DB Browser, DBeaver) without touching Python. Python only binds the parameters and formats the output.
- **Dates computed once and passed as parameters (`:report_date`, `:compare_date`):** every query in a report describes the same day, and tests can pass fixed dates.
- **Comparison date = earliest snapshot within the last 7 days.** While history is short, the trend section compares with whatever is available. Older days are ignored, so a long gap in the data does not produce a misleading "weekly" change.
- **A clear message instead of an empty table** when there is only one day of data. A blank "rank changes" table could look like a bug.
- **Report as Markdown committed to the repo:** GitHub renders it, so the results are visible without downloading anything. A daily commit also keeps the repository active, which keeps GitHub from disabling the schedule after 60 days without activity.
- **The bot commits only if the report changed** (`git diff --cached --quiet`), and pulls with `--rebase` before pushing in case code was pushed during the run.
- **Own Markdown table renderer instead of `DataFrame.to_markdown()`:** pandas needs the extra `tabulate` package for that. Ten lines of code avoid a dependency, and the renderer escapes `|` in titles, which would otherwise break the table.

### First findings
- Horror is the most "fearful" genre (75%), Romance leans to sadness (40%), Crime to anger and disgust (29% each), and Mystery to disgust (50%). The model separates genres in ways that make sense, which supports the choice made in Step 5.
- Science Fiction has the best average rank (40) among large genres: the popular list is driven by franchise releases.

### Problems and solutions
- **Movie titles were written into the report almost unescaped.** An automated security review flagged that only `|` was escaped. Titles come from a third-party API and end up in a published Markdown file, so a title such as `[Free prize](https://evil.example)` or `<img ...>` would have become a real link or HTML in the report, and a newline would have broken the table. GitHub strips scripts from Markdown, so the realistic risk was fake links and a defaced report rather than code execution, but untrusted input should never be trusted by the output layer. Fix: `escape_markdown()` replaces newlines, backslash-escapes Markdown control characters and HTML-escapes `<`, `>` and `&`. A test feeds it link, HTML, newline and formatting payloads. This is the same principle as the parameterised SQL in the load step: data must never be interpreted as markup or code.

### First report on GitHub Actions
- Pipeline run #4 ran just after midnight UTC, so the database now has two snapshot days (2026-12-20 and 2026-12-21) and the bot committed the first `reports/latest.md`.
- The trend sections said "No rank changes" and "No new movies". Instead of assuming that was right, I compared the two days in the database: all 100 movies appear on both days with **identical** rank, popularity and vote count. The two extracts were only 12 minutes apart and TMDB had not refreshed its popularity scores in between, so the empty sections are correct. The query logic itself is covered by a test with deliberately reordered ranks.
- **Possible follow-up:** a WARNING check that flags a snapshot identical to the previous one. It would detect a stale data source, for example if TMDB stopped updating its popularity scores.

---

## Step 9 – Final documentation (2026-12-21)

- Rewrote the README for a first-time reader: a short pitch, links to the live report, the database and the write-up, highlights, Mermaid architecture and data-model diagrams, a table of key decisions, findings, limitations and next steps.
- Wrote [`docs/technical-writeup.md`](technical-writeup.md), a narrative summary of this log: goals, design decisions, the model experiment, running unattended, problems and lessons.
- Added a transparent "How this was built" note to the README, consistent with the `Co-Authored-By` trailers in the commit history.
