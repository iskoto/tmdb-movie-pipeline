"""Tests for src/quality.py."""

from datetime import date

import pytest

from factories import GENRES, make_movie
from load import connect
from quality import DataQualityError, report, run_checks, save_results
from transform import build_tables

TODAY = date(2026, 12, 21)


def check(results, name):
    return next(r for r in results if r.name == name)


def tables_for(movies):
    return build_tables(movies, GENRES, TODAY.isoformat())


def test_clean_data_passes_every_check():
    results = run_checks(tables_for([make_movie(i) for i in range(1, 11)]), TODAY, min_movies=10)
    assert [r.name for r in results if not r.passed] == []
    report(results)   # must not raise


def test_too_few_movies_is_a_blocking_error():
    results = run_checks(tables_for([make_movie(1)]), TODAY, min_movies=10)
    assert not check(results, "movie_count").passed
    with pytest.raises(DataQualityError, match="movie_count"):
        report(results)


def test_duplicate_snapshot_is_a_blocking_error():
    tables = tables_for([make_movie(1), make_movie(2)])
    snapshots = tables["movie_snapshots"]
    tables["movie_snapshots"] = snapshots.loc[[0, 0, 1]]   # simulate a bug upstream
    results = run_checks(tables, TODAY, min_movies=1)
    assert not check(results, "duplicate_snapshots").passed


def test_vote_average_out_of_range_is_a_blocking_error():
    tables = tables_for([make_movie(1)])
    tables["movie_snapshots"].loc[0, "vote_average"] = 11.0
    assert not check(run_checks(tables, TODAY, min_movies=1), "vote_average_out_of_range").passed


def test_many_missing_overviews_only_warn():
    movies = [make_movie(i, overview="" if i <= 3 else "Text.") for i in range(1, 11)]
    results = run_checks(tables_for(movies), TODAY, min_movies=10)

    missing = check(results, "missing_overview_pct")
    assert (missing.passed, missing.observed, missing.severity) == (False, 30.0, "WARNING")
    report(results)   # warnings alone must not stop the run


def test_far_future_release_date_warns():
    movies = [make_movie(1, release_date="2026-12-25"),   # next week: normal
              make_movie(2, release_date="2029-01-01")]   # years away: suspicious
    result = check(run_checks(tables_for(movies), TODAY, min_movies=1), "release_date_far_future")
    assert (result.passed, result.observed) == (False, 1.0)


def test_invalid_language_code_warns():
    movies = [make_movie(1, original_language="en"), make_movie(2, original_language="xx-YY")]
    result = check(run_checks(tables_for(movies), TODAY, min_movies=1), "invalid_language_code")
    assert (result.passed, result.observed) == (False, 1.0)


def test_results_are_saved_with_history():
    conn = connect(":memory:")
    results = run_checks(tables_for([make_movie(1)]), TODAY, min_movies=1)

    save_results(conn, results, "2026-12-21T06:00:00+00:00")
    save_results(conn, results, "2026-12-22T06:00:00+00:00")

    runs = conn.execute("SELECT COUNT(DISTINCT run_at), COUNT(*) FROM quality_checks").fetchone()
    assert runs == (2, 2 * len(results))
    conn.close()
