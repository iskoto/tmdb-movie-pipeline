"""Load step: write the transformed tables into SQLite in a single transaction.

Loading is idempotent: running it twice with the same data leaves the
database unchanged, so a re-run after a failure is always safe."""

import logging
import sqlite3
from pathlib import Path

import pandas as pd

from transform import build_tables, latest_raw_file, load_raw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "movies.db"
SCHEMA_PATH = PROJECT_ROOT / "sql" / "schema.sql"

logger = logging.getLogger(__name__)

UPSERT_GENRE = """
INSERT INTO genres (genre_id, name) VALUES (:genre_id, :name)
ON CONFLICT (genre_id) DO UPDATE SET name = excluded.name
"""

# Attributes are refreshed with the latest values; the seen-dates only ever widen,
# so reprocessing an older raw file cannot move last_seen_date backwards.
UPSERT_MOVIE = """
INSERT INTO movies (movie_id, title, original_title, original_language, overview,
                    release_date, first_seen_date, last_seen_date)
VALUES (:movie_id, :title, :original_title, :original_language, :overview,
        :release_date, :first_seen_date, :last_seen_date)
ON CONFLICT (movie_id) DO UPDATE SET
    title             = excluded.title,
    original_title    = excluded.original_title,
    original_language = excluded.original_language,
    overview          = excluded.overview,
    release_date      = excluded.release_date,
    first_seen_date   = MIN(movies.first_seen_date, excluded.first_seen_date),
    last_seen_date    = MAX(movies.last_seen_date,  excluded.last_seen_date)
"""

DELETE_MOVIE_GENRES = "DELETE FROM movie_genres WHERE movie_id = :movie_id"

INSERT_MOVIE_GENRE = """
INSERT INTO movie_genres (movie_id, genre_id) VALUES (:movie_id, :genre_id)
"""

UPSERT_SNAPSHOT = """
INSERT INTO movie_snapshots (snapshot_date, movie_id, popularity_rank, popularity,
                             vote_average, vote_count)
VALUES (:snapshot_date, :movie_id, :popularity_rank, :popularity,
        :vote_average, :vote_count)
ON CONFLICT (snapshot_date, movie_id) DO UPDATE SET
    popularity_rank = excluded.popularity_rank,
    popularity      = excluded.popularity,
    vote_average    = excluded.vote_average,
    vote_count      = excluded.vote_count
"""


def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Open the database, enable foreign keys and make sure the schema exists."""
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")   # SQLite does not enforce FKs by default
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return conn


def to_records(df: pd.DataFrame) -> list[dict]:
    """Convert a DataFrame to plain Python dicts, with missing values as None (SQL NULL)."""
    return df.astype(object).where(df.notna(), None).to_dict("records")


def load_tables(conn: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> None:
    """Write all tables in one transaction: either everything is saved or nothing is."""
    movies = to_records(tables["movies"])

    with conn:   # commits on success, rolls back on any exception
        # Parents before children, so foreign keys are always satisfied.
        conn.executemany(UPSERT_GENRE, to_records(tables["genres"]))
        conn.executemany(UPSERT_MOVIE, movies)
        # A movie's genres can change: replace its links instead of merging.
        conn.executemany(DELETE_MOVIE_GENRES, movies)
        conn.executemany(INSERT_MOVIE_GENRE, to_records(tables["movie_genres"]))
        conn.executemany(UPSERT_SNAPSHOT, to_records(tables["movie_snapshots"]))

    logger.info("Loaded %s", {name: len(df) for name, df in tables.items()})


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Row count of every table, useful for logging and tests."""
    names = ["movies", "genres", "movie_genres", "movie_snapshots"]
    return {n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    movie_records, snapshot_date = load_raw(latest_raw_file("popular_movies"))
    genre_records, _ = load_raw(latest_raw_file("genres"))
    tables = build_tables(movie_records, genre_records, snapshot_date)

    conn = connect()
    try:
        load_tables(conn, tables)
        logger.info("Database now contains %s", table_counts(conn))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
