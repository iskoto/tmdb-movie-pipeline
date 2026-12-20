"""Exploratory look at the latest raw extract, used to inform the schema and
the cleaning rules. Not part of the pipeline itself."""

import json
from pathlib import Path

import pandas as pd

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"


def load_latest(name: str) -> pd.DataFrame:
    """Load the most recent raw file for the given name into a DataFrame."""
    latest = sorted(RAW_DIR.glob(f"{name}_*.json"))[-1]
    print(f"Loading {latest.name}")
    records = json.loads(latest.read_text(encoding="utf-8"))["records"]
    return pd.DataFrame(records)


def main() -> None:
    movies = load_latest("popular_movies")
    genres = load_latest("genres")

    print("\n=== Shape (rows, columns) ===")
    print(movies.shape)

    print("\n=== Column types ===")
    print(movies.dtypes)

    print("\n=== Missing values (null) per column ===")
    print(movies.isna().sum())

    print("\n=== Empty strings per text column ===")
    for col in ["title", "overview", "release_date", "poster_path"]:
        print(f"{col}: {(movies[col] == '').sum()}")

    print("\n=== Duplicates ===")
    print("duplicate ids:", movies["id"].duplicated().sum())

    print("\n=== Numeric ranges ===")
    print(movies[["vote_average", "vote_count", "popularity"]].describe().round(2))

    print("\n=== Movies with 0 votes ===")
    print((movies["vote_count"] == 0).sum())

    print("\n=== Overview length (characters) ===")
    print(movies["overview"].str.len().describe().round(0))

    print("\n=== Languages ===")
    print(movies["original_language"].value_counts().head(10))

    print("\n=== Release date range ===")
    dates = pd.to_datetime(movies["release_date"], errors="coerce")
    print("min:", dates.min(), "| max:", dates.max(), "| unparseable:", dates.isna().sum())

    print("\n=== Boolean-like columns ===")
    for col in ["adult", "video", "softcore"]:
        if col in movies:
            print(col, movies[col].value_counts(dropna=False).to_dict())

    print("\n=== Genres per movie ===")
    print(movies["genre_ids"].str.len().value_counts().sort_index().to_dict())

    known = set(genres["id"])
    unknown = {g for ids in movies["genre_ids"] for g in ids} - known
    print("genre ids not in the genre list:", unknown or "none")

    print("\n=== Genre list ===")
    print(genres.to_string(index=False))


if __name__ == "__main__":
    main()
