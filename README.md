# TMDB Movie Pipeline

A daily ETL pipeline that extracts popular movie data from the TMDB API, cleans and stores it in SQLite, and enriches movie overviews with a pre-trained NLP model.

> **Status:** 🚧 Work in progress. Currently implemented: **Extract** (multi-page popular movies + genre list, with retries, saved as raw JSON).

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
   └──< movie_snapshots (snapshot_date, movie_id) PK
```

- **movies** – stable attributes: title, overview, release date, language
- **genres** / **movie_genres** – many-to-many relation between movies and genres
- **movie_snapshots** – one row per movie per day: popularity rank, popularity, votes. Keeps history for trend analysis.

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

## Project structure

```
src/        pipeline code
sql/        database schema
scripts/    one-off helper scripts (e.g. data exploration)
docs/       development log and technical notes
data/raw/   raw API responses (git-ignored, created at runtime)
```

## Documentation

- [Development log](docs/devlog.md) – decisions, problems and solutions, step by step

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.
