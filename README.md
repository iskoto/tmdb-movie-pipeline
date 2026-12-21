# TMDB Movie Pipeline

[![Daily pipeline](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/pipeline.yml/badge.svg)](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/pipeline.yml)
[![Tests](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/tests.yml)

A daily ETL pipeline that extracts popular movie data from the TMDB API, cleans and stores it in SQLite, and enriches movie overviews with a pre-trained NLP model.

> **Status:** 🚧 Work in progress. Currently implemented: **Extract** (multi-page, retries, raw JSON), **Transform** (cleaning rules), **data quality gate**, **Load** (idempotent UPSERT into SQLite), **NLP enrichment** (emotion classification) and **daily scheduling** on GitHub Actions, with unit tests and CI.

📊 **[Latest daily report](reports/latest.md)**: today's top movies, rank changes, genres, overview emotions and data quality, updated automatically every day.

## Planned architecture

1. **Extract** – fetch popular movies (titles, overviews, ratings, genres) from the TMDB API
2. **Transform** – clean the data, design a consistent schema
3. **Load** – write clean data into a SQLite database
4. **NLP enrichment** – run a pre-trained HuggingFace model on movie overviews (e.g. sentiment) and store the results
5. **Data quality checks** – detect missing fields, duplicates and unexpected values, with logging
6. **Scheduling** – run automatically every day with GitHub Actions
7. **Reporting** – SQL queries and a short summary report

## Scheduling (GitHub Actions)

[`pipeline.yml`](.github/workflows/pipeline.yml) runs the pipeline **every day at 06:00 UTC** (and on demand):

1. Download `movies.db` from the [`data` release](https://github.com/iskoto/tmdb-movie-pipeline/releases/tag/data)
2. Run `python src/pipeline.py` with `TMDB_API_TOKEN` from repository secrets
3. Upload the updated `movies.db` back to the release (only if the run succeeded)
4. Build `reports/latest.md` and commit it if it changed
5. Keep the run's log as an artifact for 30 days

> The workflow commits the report to `main` every day, so run `git pull` before pushing local changes.

The latest database can be downloaded from the `data` release and opened with any SQLite client.

[`tests.yml`](.github/workflows/tests.yml) runs the test suite on every push and pull request.

## Data model

```
movies (movie_id PK) ──< movie_genres >── genres (genre_id PK)
   │
   ├──< movie_snapshots (snapshot_date, movie_id) PK
   └─── movie_emotions  (movie_id) PK
```

- **movies** – stable attributes: title, overview, release date, language
- **genres** / **movie_genres** – many-to-many relation between movies and genres
- **movie_snapshots** – one row per movie per day: popularity rank, popularity, votes. Keeps history for trend analysis.
- **movie_emotions** – dominant emotion of each overview from the NLP model, with confidence score, model name and overview hash.
- **quality_checks** – result of every data quality check in every run (standalone, no relations).

Full definition: [`sql/schema.sql`](sql/schema.sql)

## Tech stack

Python · requests · pandas · SQLite · HuggingFace transformers · GitHub Actions

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set `TMDB_API_TOKEN` to your TMDB **API Read Access Token**
(from https://www.themoviedb.org/settings/api).

## Usage

Run the whole pipeline (extract → transform → quality checks → load → NLP enrichment):

```bash
python src/pipeline.py
```

Logs go to the console and to `data/logs/pipeline.log`. The command exits with code 1 if any
step fails or a blocking quality check fails; in that case nothing is loaded.

Each step can also be run on its own:

```bash
python src/extract.py
```

This fetches 5 pages (100) of popular movies and the genre list, and writes them to
`data/raw/popular_movies_<timestamp>.json` and `data/raw/genres_<timestamp>.json`.

```bash
python src/transform.py
```

This cleans the latest raw files and splits them into the four tables of the data model.

### Cleaning rules

- Empty or whitespace-only strings → missing (NULL)
- Invalid release dates → missing
- `vote_count = 0` → `vote_average` is missing ("not rated" rather than "rated 0")
- Duplicate movie ids → keep the best-ranked one
- Movies without an id or title → dropped
- Unknown genre ids → dropped with a warning
- Unused fields (`adult`, `video`, image paths) → dropped

```bash
python src/load.py
```

This transforms the latest raw files and writes them to `data/movies.db`.

### Loading guarantees

- **Idempotent:** re-running on the same data changes nothing; a same-day re-run overwrites that day's snapshot.
- **Atomic:** the whole load runs in one transaction. On any error, nothing is written.
- **History-preserving:** each day adds new rows to `movie_snapshots`; `first_seen_date` / `last_seen_date` track when a movie was in the popular list.
- **Constraint-checked:** foreign keys and CHECK constraints reject invalid data even if the Python cleaning misses it.

### Data quality checks

Before loading, 13 checks run on the transformed data ([`src/quality.py`](src/quality.py)):

- **ERROR (blocks the load):** too few movies (a broken or partial extract), empty genre list, duplicate ids or snapshots, missing required fields, ratings outside 0–10, negative popularity or votes.
- **WARNING (logged, run continues):** too many missing overviews, release dates or ratings, movies without genres, release dates more than a year ahead, invalid language codes.

Every result, with the measured value and its threshold, is stored in the `quality_checks` table, so data quality can be tracked over time.

### Daily report

```bash
python src/report.py
```

Runs the SQL queries in [`sql/reports/`](sql/reports) and writes [`reports/latest.md`](reports/latest.md):
dataset overview, top 10 movies, biggest rank changes and new entries over the last 7 days,
genre breakdown, overview emotion by genre, and data quality failures over the last 30 days.
Each query lives in its own `.sql` file, so it can also be run directly in any SQLite client.

### NLP enrichment

```bash
python src/enrich.py
```

Classifies the dominant emotion of each movie overview with the pre-trained
[`j-hartmann/emotion-english-distilroberta-base`](https://huggingface.co/j-hartmann/emotion-english-distilroberta-base)
model (anger, disgust, fear, joy, neutral, sadness, surprise) and stores it in `movie_emotions`.
The model (~330 MB) is downloaded on first use.

- Each overview is scored **once per model**: results are keyed by a SHA-256 hash of the overview text and the model name, so unchanged movies are skipped and the model is not even loaded when there is nothing to score.
- **Why emotion instead of positive/negative sentiment:** a positive/negative model trained on movie *reviews* (SST-2) labelled 11 of 12 test overviews POSITIVE at ~99% confidence, including *The Dark Knight* and *The Godfather*. Plot summaries are a different kind of text from reviews. The emotion model gave far more informative labels (see [devlog](docs/devlog.md), Step 5).
- **Sanity check:** 75% of Horror overviews are classified as *fear*, versus 19% for Comedy and 14% for Drama.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Project structure

```
src/        pipeline code
sql/        database schema and report queries (sql/reports/)
reports/    daily Markdown report (generated)
scripts/    one-off helper scripts (e.g. data exploration)
tests/      unit tests (pytest)
docs/       development log and technical notes
data/raw/   raw API responses (git-ignored, created at runtime)
```

## Documentation

- [Development log](docs/devlog.md) – decisions, problems and solutions, step by step

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
