# TMDB Movie Pipeline

A daily ETL pipeline that extracts popular movie data from the TMDB API, cleans and stores it in SQLite, and enriches movie overviews with a pre-trained NLP model.

> **Status:** 🚧 Work in progress. Currently implemented: **Extract** (multi-page, retries, raw JSON), **Transform** (cleaning rules), **Load** (idempotent UPSERT into SQLite) and **NLP enrichment** (emotion classification), with unit tests.

## Planned architecture

1. **Extract** – fetch popular movies (titles, overviews, ratings, genres) from the TMDB API
2. **Transform** – clean the data, design a consistent schema
3. **Load** – write clean data into a SQLite database
4. **NLP enrichment** – run a pre-trained HuggingFace model on movie overviews (e.g. sentiment) and store the results
5. **Data quality checks** – detect missing fields, duplicates and unexpected values, with logging
6. **Scheduling** – run automatically every day with GitHub Actions
7. **Reporting** – SQL queries and a short summary report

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
sql/        database schema
scripts/    one-off helper scripts (e.g. data exploration)
tests/      unit tests (pytest)
docs/       development log and technical notes
data/raw/   raw API responses (git-ignored, created at runtime)
```

## Documentation

- [Development log](docs/devlog.md) – decisions, problems and solutions, step by step

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
