# TMDB Movie Pipeline

[![Daily pipeline](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/pipeline.yml/badge.svg)](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/pipeline.yml)
[![Tests](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/iskoto/tmdb-movie-pipeline/actions/workflows/tests.yml)

A scheduled ETL pipeline with an NLP layer. Every day it extracts the most popular movies
from the TMDB API, cleans them, runs data quality checks, loads them into SQLite while
keeping their history, classifies the emotion of each plot overview with a pre-trained
HuggingFace model, and publishes a SQL-based report. It runs unattended on GitHub Actions.

- 📊 **[Latest daily report](reports/latest.md)**, regenerated and committed by the pipeline every day
- 🗄️ **[Download the database](https://github.com/iskoto/tmdb-movie-pipeline/releases/download/data/movies.db)** (SQLite) and query it yourself
- 📝 **[Technical write-up](docs/technical-writeup.md)**: what I built, why, and what went wrong along the way
- 📒 **[Development log](docs/devlog.md)**: every decision, alternative and problem, step by step

## Highlights

- **Idempotent, atomic loads.** Re-running a day changes nothing. A failure mid-load rolls back everything.
- **Quality gate before loading.** 13 checks; blocking errors stop the run before bad data reaches the database.
- **History by design.** Daily snapshots make trend queries such as "biggest climbers this week" possible.
- **Model chosen by experiment, not by name.** A well-known sentiment model labelled 11 of 12 plot summaries POSITIVE; a 7-class emotion model was chosen instead and validated against genres.
- **Each overview is scored once.** Results are keyed by a hash of the text and the model name, so the model isn't even loaded on days with nothing new.
- **Safe failure on CI.** A failed run never overwrites stored data, and logs are kept for every run.
- **39 unit tests** covering cleaning rules, loading guarantees, quality checks, NLP enrichment and reports. They run on every push.

## Architecture

```mermaid
flowchart LR
    API[(TMDB API)] -->|requests + retries| E[Extract]
    E -->|raw JSON| T[Transform<br/>pandas]
    T --> Q{Quality gate<br/>13 checks}
    Q -->|ERROR| X[Stop, exit 1<br/>nothing loaded]
    Q -->|pass| L[Load<br/>UPSERT, 1 transaction]
    L --> DB[(SQLite)]
    DB --> N[NLP enrichment<br/>emotion model]
    N --> DB
    DB --> R[SQL reports]
    R --> MD[reports/latest.md]
```

On GitHub Actions, every day at 06:00 UTC:

```mermaid
flowchart LR
    A[Download movies.db<br/>from 'data' release] --> B[Run pipeline] --> C[Upload movies.db<br/>only on success] --> D[Build and commit<br/>report] --> F[Keep log<br/>always]
```

| Step | File | What it does |
|---|---|---|
| Extract | [`src/extract.py`](src/extract.py) | Fetches 5 pages (100 movies) and the genre list. Session with retries and exponential backoff on 429/5xx, request timeouts, raw responses saved with metadata. |
| Transform | [`src/transform.py`](src/transform.py) | Applies the cleaning rules and splits the data into one DataFrame per table. |
| Quality | [`src/quality.py`](src/quality.py) | 7 blocking (ERROR) and 6 reporting (WARNING) checks; every result stored in `quality_checks`. |
| Load | [`src/load.py`](src/load.py) | UPSERTs all tables in one transaction, in foreign-key order. |
| Enrich | [`src/enrich.py`](src/enrich.py) | Classifies overview emotion with [`j-hartmann/emotion-english-distilroberta-base`](https://huggingface.co/j-hartmann/emotion-english-distilroberta-base). |
| Orchestrate | [`src/pipeline.py`](src/pipeline.py) | Runs the steps in order, logs to console and file, exits 1 on failure. |
| Report | [`src/report.py`](src/report.py) + [`sql/reports/`](sql/reports) | Runs 7 SQL queries and renders a Markdown report. |

## Data model

```mermaid
erDiagram
    movies ||--o{ movie_genres : has
    genres ||--o{ movie_genres : has
    movies ||--o{ movie_snapshots : "one per day"
    movies ||--o| movie_emotions : "scored once"
    movies {
        int movie_id PK
        text title
        text overview
        text release_date
        text first_seen_date
        text last_seen_date
    }
    movie_snapshots {
        text snapshot_date PK
        int movie_id PK
        int popularity_rank
        real popularity
        real vote_average
        int vote_count
    }
    movie_emotions {
        int movie_id PK
        text emotion
        real score
        text model_name
        text overview_hash
    }
    genres {
        int genre_id PK
        text name
    }
```

Stable attributes live in `movies`; values that change daily live in `movie_snapshots`.
`quality_checks` stores every check result of every run. Full definition with constraints:
[`sql/schema.sql`](sql/schema.sql).

## Key decisions

| Decision | Why |
|---|---|
| Snapshot table instead of overwriting | Overwriting loses history; snapshots enable trend queries. |
| Composite key `(snapshot_date, movie_id)` + UPSERT | Same-day re-runs cannot create duplicates (idempotency). |
| `CHECK` / `FOREIGN KEY` constraints in SQLite | Last line of defence if the Python cleaning has a bug. |
| `vote_average` is NULL when `vote_count = 0` | "Not rated" is not "rated zero"; zeros would drag averages down. |
| Emotion model over SST-2 sentiment | SST-2 is trained on reviews; on plot summaries it was confidently uninformative (domain shift). |
| Classifier injected into `enrich()` | Tests use a fake model: fast, and no 330 MB download. |
| Database stored as a GitHub Release asset | No repo bloat (vs committing a binary), no 90-day expiry (vs artifacts), no eviction (vs cache). |
| Report built after the database upload | A reporting bug can fail the job but can never lose the day's data. |
| Third-party text escaped in the report | Movie titles must not be able to inject links or HTML into the published report. |

The full reasoning and the rejected alternatives are in the [development log](docs/devlog.md).

## Findings so far

- **Horror** overviews are classified as *fear* 75% of the time, versus 19% for Comedy and 14% for Drama. Romance leans towards *sadness*, Crime towards *anger* and *disgust*.
- **Joy is rare** (3 of 100), even for comedies: plot summaries describe conflict. This is a known limitation of applying an emotion model to synopses.
- **Science Fiction and Adventure** dominate the popular list, driven by franchise releases.

## Running locally

Requires Python 3.11+ and a free [TMDB API Read Access Token](https://www.themoviedb.org/settings/api).

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt        # CPU-only PyTorch, no GPU needed
cp .env.example .env                   # then set TMDB_API_TOKEN in .env

python src/pipeline.py                 # extract -> transform -> checks -> load -> enrich
python src/report.py                   # writes reports/latest.md
```

The data goes to `data/movies.db` and the logs to `data/logs/pipeline.log`. Each step can also be run
on its own (`python src/extract.py`, `transform.py`, `load.py`, `enrich.py`).

**Tests:**

```bash
pip install -r requirements-dev.txt
pytest
```

> The workflow commits the report to `main` every day, so run `git pull` before pushing local changes.

## Project structure

```
src/              pipeline code (one module per step + pipeline.py entry point)
sql/schema.sql    database schema with constraints
sql/reports/      one .sql file per report query
reports/          daily Markdown report (generated)
tests/            unit tests (pytest)
scripts/          one-off analysis: data exploration, model comparison
docs/             development log and technical write-up
.github/workflows daily pipeline and test CI
```

## Limitations and next steps

- **Small sample:** 100 movies per day from a single list. More pages or other lists (top rated, upcoming) would broaden the analysis.
- **Emotion labels are unvalidated** beyond the genre sanity check. A small hand-labelled sample would allow a real accuracy figure.
- **Stale-source detection:** a warning when a snapshot is identical to the previous day would catch a frozen data source.
- **SQLite fits this scale.** For concurrent writers or much larger data, the same schema would move to PostgreSQL with little change.

## Tech stack

Python 3.11 · requests · pandas · SQLite · HuggingFace transformers · PyTorch (CPU) · pytest · GitHub Actions

## How this was built

Built as a learning project with an AI pair programmer (Claude), in a "teacher mode" workflow:
each step was explained, discussed and documented before moving on. The commits carry a
`Co-Authored-By` trailer, and the reasoning behind every decision is in the [development log](docs/devlog.md).

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
