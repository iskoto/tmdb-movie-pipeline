# Building a Daily Movie Data Pipeline with an NLP Layer

*A technical write-up of [tmdb-movie-pipeline](../README.md): what I built, the decisions behind it, and the problems I ran into. The step-by-step record is in the [development log](devlog.md).*

## Why this project

My background is backend development and databases (C#, MSSQL, MySQL), but I had never built a data pipeline that runs on its own in production. In interviews, the feedback was the same twice: other candidates had more hands-on data/AI experience, and they documented and explained their work better. This project targets both gaps. It is a small but complete pipeline that runs every day without me, uses a real NLP model, and documents every decision.

The goal was not a big dataset. It was to do the unglamorous parts properly: idempotent loads, data quality gates, safe failure, tests, and reasoning that someone else can follow.

## What it does

Every day at 06:00 UTC a GitHub Actions job:

1. **Extracts** the 100 most popular movies and the genre list from the TMDB API, and saves the raw JSON.
2. **Transforms** it with pandas: cleaning rules, then one DataFrame per database table.
3. Runs **13 data quality checks**. A failing blocking check stops the run before anything is written.
4. **Loads** the data into SQLite with UPSERTs inside a single transaction.
5. **Enriches** new or changed plot overviews with a pre-trained emotion classifier.
6. Publishes the database as a release asset and commits a **Markdown report** built from SQL queries.

## Design decisions that mattered

### Model the data around time

The same movies come back every day; only their popularity, rank and votes change. Overwriting yesterday's row would have been simpler, but it throws away the most interesting part: change over time. I split stable attributes (`movies`) from daily measurements (`movie_snapshots`, keyed by `(snapshot_date, movie_id)`).

That composite key does a second job: it makes the load **idempotent**. Running the pipeline twice on the same day updates the day's row instead of duplicating it. A scheduled job will eventually be re-run by hand after a failure, so this matters. `first_seen_date` and `last_seen_date` use `MIN` and `MAX` in the UPSERT, so reprocessing an older file (a backfill) can never move a date backwards. A test proves it.

### Let the database defend itself

The Python cleaning code is the first line of defence; the schema is the last. `CHECK` constraints (rating between 0 and 10, non-negative counts), `NOT NULL` and foreign keys reject invalid rows even if the cleaning has a bug. One surprise from my MSSQL background: **SQLite does not enforce foreign keys unless `PRAGMA foreign_keys = ON` is set on every connection**. Without it, the `REFERENCES` clauses are decoration. There is a test that inserts an orphan row and expects it to fail.

The whole load runs in one transaction, in foreign-key order. Another test forces a constraint violation in the last table and checks that the first three tables were rolled back too. A half-loaded day cannot exist.

### "Missing" is not "zero"

Exploring the raw data showed that TMDB never sends `null`: missing values arrive as empty strings, which pandas' `isna()` does not see. More subtly, unrated movies arrive with `vote_average = 0.0`. Storing that as zero would drag every average down and rank brand-new films as the worst ever made. The cleaning rule stores `NULL` when `vote_count = 0`. The test also checks the boundary: a movie that people did vote for, with a real average of 0, keeps its 0.

### A quality gate with two severities

Checks run **before** loading. ERROR checks (too few movies, duplicates, missing required fields, out-of-range values) stop the run with exit code 1, so GitHub marks it as failed and notifies me. WARNING checks (too many missing overviews, far-future release dates, odd language codes) are recorded and the run continues. If everything were an error, the job would fail for harmless reasons; if nothing were, bad data would get in.

The most valuable check is the simplest: **fewer than 50 movies is an error.** An API problem can return an empty or partial list with HTTP 200. Without this check, a "successful" run would quietly load almost nothing. Every result is stored with its measured value and threshold, so a drift (missing overviews rising from 2% to 9%) is visible before any warning fires.

## Choosing the NLP model by experiment

The obvious choice was `distilbert-base-uncased-finetuned-sst-2-english`, the best-known sentiment model. I expected it to label dark plots (wars, murders) NEGATIVE. Before committing, I ran it next to a 7-class emotion model on 12 real overviews.

My hypothesis was wrong in an instructive way. SST-2 labelled **11 of 12 overviews POSITIVE at around 99% confidence**, including *The Dark Knight*, *The Godfather* and *Fight Club*. A model that is confidently uninformative is worse than one that admits doubt. The cause is **domain shift**: SST-2 learned from movie *reviews*, where the wording carries the reviewer's opinion. Plot summaries describe *events*, which is a different kind of text.

The emotion model (`j-hartmann/emotion-english-distilroberta-base`) gave varied, mostly sensible labels (*Dark Knight*: fear, *Godfather*: anger, *Titanic*: sadness) and lower confidence on ambiguous texts. With no labelled data, I validated it against something independent of the model, the genres: **75% of Horror overviews come out as *fear*, against 19% for Comedy and 14% for Drama.** It has clear limits. *Joy* is rare even for comedies, because synopses describe conflict. These limits are documented, not hidden.

Two engineering details keep the model cheap. Each result stores a SHA-256 hash of the overview and the model name, so a movie is only rescored when its text or the model changes, and the model is not even loaded on days with nothing new. Locally the first run took 23 seconds and the second took 1 second. The classifier is also passed into `enrich()` as a parameter, the same idea as dependency injection in C#. Tests pass a fake classifier and run in seconds without downloading 330 MB. One test passes a function that *raises* if called, which proves the model is not loaded when it isn't needed.

## Running it unattended

GitHub Actions starts every run on an empty machine, so the database must live somewhere between runs. I compared four options:

| Option | Problem |
|---|---|
| Commit the `.db` file | Git stores a full copy of a binary on every change; the repo would grow by hundreds of MB per year. |
| Workflow artifacts | Expire after at most 90 days. |
| Actions cache | Evicted after 7 days unused, with no guarantee. |
| **Release asset** ✔ | No growth, no expiry, a public download link. Only the latest file is kept, but the history is inside it. |

The cache is still used, but only for things that can be rebuilt: pip packages and the model.

The design question I spent most time on was **what happens when something fails.** The dangerous case is subtle. If "the database download failed" were treated like "there is no database yet", a network error would start an empty database, the run would succeed, and the upload would overwrite the entire history with it. The workflow therefore checks whether the file exists first; if it does, any download error fails the job. The upload runs only after a successful pipeline, logs are kept with `if: always()`, and the report is built *after* the upload, so a bug in a report query can fail the job but can never lose the day's data.

## Problems I ran into

**The first CI run failed with 401 Unauthorized.** The code worked locally, and the "token is not set" check did not fire, so the secret existed but held a wrong value. Secrets cannot be read back, so the code had to explain the problem itself. It now strips whitespace from the token, warns when the token doesn't start with `eyJ` (every JWT does; only the length is logged, never the value), and turns a 401 into a message that says exactly what to check. During that failed run the safety design worked: no upload, log kept, data untouched.

**A test that could not fail.** To prove that a blocked run loads nothing, I first compared row counts before and after: 100 and 100. But both runs fell on the same UTC day, and a successful load would also have left 100 rows because of the UPSERT. The evidence was meaningless. The real proof came from the log, where nothing ran after the quality gate. Later, I verified the "continue from yesterday's database" path the same way: by inspecting the downloaded database (two quality runs recorded, no overview rescored) rather than trusting a green tick.

**An empty trend section that was correct.** The first automated report said "no rank changes". Before calling it a bug, I compared the two snapshots in the database: identical in all 100 rows, because the runs were 12 minutes apart and TMDB had not refreshed its scores. That suggested a future check for a stale data source.

**Untrusted text in a published report.** An automated security review pointed out that movie titles went into the Markdown report with only `|` escaped. A title like `[Free prize](https://evil.example)` would have become a real link. The fix escapes Markdown control characters, HTML and newlines, with a test full of payloads. It is the same principle as the parameterised SQL in the load step: data must never be interpreted as code or markup.

**Smaller ones:** `.gitignore` created as a folder (so Git ignored nothing), `pip freeze` producing a Windows-specific requirements file that could not express the CPU-only PyTorch source, and PowerShell's quoting rules breaking inline Python tests.

## What I learned

- **Idempotency and atomicity are what make a scheduled job trustworthy.** Both are cheap to design in and expensive to add later.
- **Decide where bad data stops.** A quality gate in front of the database beats cleaning up afterwards, and two severities beat one.
- **Evaluate models on your own data.** The famous model was the wrong one, and twelve examples were enough to show it.
- **Design the failure paths, then test them.** And check that a test *could* fail before trusting that it passed.
- **Write decisions down as you make them.** The devlog made this write-up easy, and it records the alternatives I rejected, which is usually what an interviewer asks about.

## What I would do next

Extend the extract to more lists (top rated, upcoming) and pages; hand-label a small sample of overviews to measure the emotion model's accuracy instead of only sanity-checking it; add the stale-source check; and move the same schema to PostgreSQL if the data or the number of writers grows.
