"""Unit tests for the cleaning rules in src/transform.py."""

import pandas as pd

from transform import build_tables, clean_movies


def make_movie(movie_id: int, **overrides) -> dict:
    """A valid raw TMDB movie record; tests override only the fields they care about."""
    record = {
        "id": movie_id,
        "title": f"Movie {movie_id}",
        "original_title": f"Movie {movie_id}",
        "original_language": "en",
        "overview": "A story.",
        "release_date": "2026-01-01",
        "popularity": 50.0,
        "vote_average": 7.5,
        "vote_count": 100,
        "genre_ids": [28],
        "adult": False,
        "video": False,
        "poster_path": "/x.jpg",
    }
    record.update(overrides)
    return record


GENRES = [{"id": 28, "name": "Action"}, {"id": 35, "name": "Comedy"}]


def test_rank_follows_api_order():
    df = clean_movies([make_movie(10), make_movie(20), make_movie(30)])
    assert df["movie_id"].tolist() == [10, 20, 30]
    assert df["popularity_rank"].tolist() == [1, 2, 3]


def test_duplicate_ids_keep_the_best_rank():
    df = clean_movies([make_movie(1), make_movie(2), make_movie(1, title="Later copy")])
    assert df["movie_id"].tolist() == [1, 2]
    assert df.loc[0, "title"] == "Movie 1"


def test_empty_and_blank_strings_become_missing():
    df = clean_movies([make_movie(1, overview="", release_date="", original_title="   ")])
    assert pd.isna(df.loc[0, "overview"])
    assert pd.isna(df.loc[0, "release_date"])
    assert pd.isna(df.loc[0, "original_title"])


def test_text_is_trimmed():
    df = clean_movies([make_movie(1, title="  Dune  ")])
    assert df.loc[0, "title"] == "Dune"


def test_invalid_release_date_becomes_missing():
    df = clean_movies([make_movie(1, release_date="2026-13-45")])
    assert pd.isna(df.loc[0, "release_date"])


def test_zero_votes_means_no_rating():
    df = clean_movies([make_movie(1, vote_average=0.0, vote_count=0),
                       make_movie(2, vote_average=0.0, vote_count=5)])
    assert pd.isna(df.loc[0, "vote_average"])   # nobody voted -> unknown
    assert df.loc[1, "vote_average"] == 0.0     # people voted -> a real (bad) score


def test_movie_without_title_is_dropped():
    df = clean_movies([make_movie(1, title=""), make_movie(2)])
    assert df["movie_id"].tolist() == [2]


def test_build_tables_matches_schema_columns():
    tables = build_tables([make_movie(1)], GENRES, "2026-12-21")
    assert list(tables["movies"].columns) == [
        "movie_id", "title", "original_title", "original_language", "overview",
        "release_date", "first_seen_date", "last_seen_date"]
    assert set(tables["movie_snapshots"].columns) == {
        "snapshot_date", "movie_id", "popularity_rank", "popularity",
        "vote_average", "vote_count"}
    assert "adult" not in tables["movies"].columns


def test_genre_links_handle_empty_and_unknown_genres():
    movies = [make_movie(1, genre_ids=[28, 35]),
              make_movie(2, genre_ids=[]),          # no genres at all
              make_movie(3, genre_ids=[28, 999])]   # 999 is not a known genre
    links = build_tables(movies, GENRES, "2026-12-21")["movie_genres"]
    pairs = set(zip(links["movie_id"], links["genre_id"]))
    assert pairs == {(1, 28), (1, 35), (3, 28)}
