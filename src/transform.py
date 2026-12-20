"""Transform step: clean raw TMDB records and split them into DataFrames
that match the SQLite schema (movies, genres, movie_genres, movie_snapshots)."""

import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd

from extract import RAW_DATA_DIR

logger = logging.getLogger(__name__)

TEXT_COLUMNS = ["title", "original_title", "original_language", "overview", "release_date"]


def latest_raw_file(name: str) -> Path:
    """Return the most recent raw file for a name, e.g. 'popular_movies'."""
    files = sorted(RAW_DATA_DIR.glob(f"{name}_*.json"))
    if not files:
        raise FileNotFoundError(f"No raw files for '{name}' in {RAW_DATA_DIR}. Run extract first.")
    return files[-1]


def load_raw(path: Path) -> tuple[list[dict], str]:
    """Read a raw file and return its records and the snapshot date (UTC, 'YYYY-MM-DD')."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    snapshot_date = datetime.fromisoformat(payload["extracted_at"]).date().isoformat()
    return payload["records"], snapshot_date


def clean_movies(records: list[dict]) -> pd.DataFrame:
    """Apply the cleaning rules to raw movie records.

    Rules (see docs/devlog.md, Step 3a):
    - popularity_rank follows the order of the API response
    - duplicate ids are dropped, keeping the best-ranked one
    - empty or whitespace-only strings become missing values
    - invalid release dates become missing values
    - vote_average is missing when vote_count is 0 ("not rated", not "rated 0")
    - rows without an id or title are dropped
    """
    df = pd.DataFrame(records)
    df["popularity_rank"] = range(1, len(df) + 1)

    before = len(df)
    df = df.drop_duplicates(subset="id", keep="first")
    if len(df) < before:
        logger.warning("Dropped %d duplicate movie ids", before - len(df))

    for col in TEXT_COLUMNS:
        df[col] = df[col].str.strip().mask(lambda s: s == "")

    dates = pd.to_datetime(df["release_date"], format="%Y-%m-%d", errors="coerce")
    df["release_date"] = dates.dt.strftime("%Y-%m-%d")

    df["vote_average"] = df["vote_average"].mask(df["vote_count"] == 0)

    invalid = df["id"].isna() | df["title"].isna()
    if invalid.any():
        logger.warning("Dropped %d movies without id or title", invalid.sum())
        df = df[~invalid]

    return df.rename(columns={"id": "movie_id"}).reset_index(drop=True)


def build_tables(movie_records: list[dict], genre_records: list[dict],
                 snapshot_date: str) -> dict[str, pd.DataFrame]:
    """Split cleaned data into one DataFrame per database table."""
    movies = clean_movies(movie_records)

    genres = (pd.DataFrame(genre_records)
              .rename(columns={"id": "genre_id"})[["genre_id", "name"]])

    # One row per (movie, genre) pair; movies with an empty genre list disappear here.
    movie_genres = (movies[["movie_id", "genre_ids"]]
                    .explode("genre_ids")
                    .dropna()
                    .rename(columns={"genre_ids": "genre_id"})
                    .astype({"genre_id": "int64"}))
    unknown = ~movie_genres["genre_id"].isin(genres["genre_id"])
    if unknown.any():
        logger.warning("Dropped %d links to unknown genre ids: %s",
                       unknown.sum(), sorted(movie_genres.loc[unknown, "genre_id"].unique()))
        movie_genres = movie_genres[~unknown]

    movies_table = movies[["movie_id", *TEXT_COLUMNS]].assign(
        first_seen_date=snapshot_date, last_seen_date=snapshot_date)

    snapshots = movies[["movie_id", "popularity_rank", "popularity",
                        "vote_average", "vote_count"]].assign(snapshot_date=snapshot_date)

    return {
        "movies": movies_table,
        "genres": genres,
        "movie_genres": movie_genres.reset_index(drop=True),
        "movie_snapshots": snapshots,
    }


def transform_files(movies_path: Path, genres_path: Path) -> dict[str, pd.DataFrame]:
    """Read two raw files and turn them into one DataFrame per table."""
    movie_records, snapshot_date = load_raw(movies_path)
    genre_records, _ = load_raw(genres_path)
    return build_tables(movie_records, genre_records, snapshot_date)


def transform_latest() -> dict[str, pd.DataFrame]:
    """Transform the most recent raw files."""
    return transform_files(latest_raw_file("popular_movies"), latest_raw_file("genres"))


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    tables = transform_latest()

    for name, df in tables.items():
        logger.info("%s: %d rows", name, len(df))
    print(tables["movie_snapshots"].head(5).to_string(index=False))


if __name__ == "__main__":
    main()
