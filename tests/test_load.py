"""Tests for src/load.py, using a fresh in-memory SQLite database per test."""

import sqlite3

import pytest

from factories import GENRES, make_movie
from load import connect, load_tables, table_counts
from transform import build_tables


@pytest.fixture
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def tables_for(day: str, movies: list[dict]) -> dict:
    return build_tables(movies, GENRES, day)


def test_loading_same_data_twice_changes_nothing(conn):
    tables = tables_for("2026-12-21", [make_movie(1), make_movie(2)])
    load_tables(conn, tables)
    first = table_counts(conn)

    load_tables(conn, tables)   # e.g. the daily job is re-run after a failure

    assert table_counts(conn) == first == {
        "movies": 2, "genres": 2, "movie_genres": 2, "movie_snapshots": 2}


def test_next_day_adds_snapshots_and_keeps_first_seen(conn):
    load_tables(conn, tables_for("2026-12-21", [make_movie(1, popularity=50.0)]))
    load_tables(conn, tables_for("2026-12-22", [make_movie(1, popularity=80.0)]))

    first_seen, last_seen = conn.execute(
        "SELECT first_seen_date, last_seen_date FROM movies WHERE movie_id = 1").fetchone()
    assert (first_seen, last_seen) == ("2026-12-21", "2026-12-22")

    history = conn.execute(
        "SELECT snapshot_date, popularity FROM movie_snapshots ORDER BY snapshot_date").fetchall()
    assert history == [("2026-12-21", 50.0), ("2026-12-22", 80.0)]


def test_reprocessing_an_older_file_does_not_move_last_seen_back(conn):
    load_tables(conn, tables_for("2026-12-22", [make_movie(1)]))
    load_tables(conn, tables_for("2026-12-20", [make_movie(1)]))

    dates = conn.execute(
        "SELECT first_seen_date, last_seen_date FROM movies WHERE movie_id = 1").fetchone()
    assert dates == ("2026-12-20", "2026-12-22")


def test_missing_values_are_stored_as_null(conn):
    load_tables(conn, tables_for("2026-12-21",
                                 [make_movie(1, overview="", vote_average=0.0, vote_count=0)]))

    overview = conn.execute("SELECT overview FROM movies").fetchone()[0]
    vote_average = conn.execute("SELECT vote_average FROM movie_snapshots").fetchone()[0]
    assert overview is None
    assert vote_average is None


def test_changed_genres_replace_old_links(conn):
    load_tables(conn, tables_for("2026-12-21", [make_movie(1, genre_ids=[28])]))
    load_tables(conn, tables_for("2026-12-22", [make_movie(1, genre_ids=[35])]))

    genres = conn.execute("SELECT genre_id FROM movie_genres WHERE movie_id = 1").fetchall()
    assert genres == [(35,)]


def test_failure_mid_load_rolls_everything_back(conn):
    tables = tables_for("2026-12-21", [make_movie(1)])
    tables["movie_snapshots"].loc[0, "vote_average"] = 11.0   # violates the CHECK constraint

    with pytest.raises(sqlite3.IntegrityError):
        load_tables(conn, tables)

    # Genres and movies were written before the failing snapshot, but must be rolled back.
    assert table_counts(conn) == {
        "movies": 0, "genres": 0, "movie_genres": 0, "movie_snapshots": 0}


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO movie_genres (movie_id, genre_id) VALUES (999, 28)")
