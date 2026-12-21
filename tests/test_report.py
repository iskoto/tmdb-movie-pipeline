"""Tests for src/report.py, on small hand-made databases."""

import pytest

from factories import GENRES, make_movie
from load import connect, load_tables
from report import build_report, format_cell, markdown_table, run_query
from transform import build_tables


@pytest.fixture
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def load_day(conn, day, movies):
    load_tables(conn, build_tables(movies, GENRES, day))


def test_empty_database_gives_a_short_message(conn):
    assert "No data has been loaded yet" in build_report(conn)


def test_single_day_explains_that_trends_need_history(conn):
    load_day(conn, "2026-12-21", [make_movie(1), make_movie(2)])
    report = build_report(conn)
    assert "Only one day of data so far" in report
    assert "Top 10 today" in report


def test_rank_movers_compare_with_the_earlier_day(conn):
    # Day 1 order: 1, 2, 3.  Day 2 order: 3, 1, 4  -> movie 3 climbed 2 places.
    load_day(conn, "2026-12-20", [make_movie(1), make_movie(2), make_movie(3)])
    load_day(conn, "2026-12-21", [make_movie(3), make_movie(1), make_movie(4)])
    params = {"report_date": "2026-12-21", "compare_date": "2026-12-20"}

    _, movers = run_query(conn, "rank_movers", params)
    assert movers[0] == ("Movie 3", 3, 1, 2)       # title, before, now, change
    assert ("Movie 1", 1, 2, -1) in movers

    _, new = run_query(conn, "new_entries", params)
    assert [row[1] for row in new] == ["Movie 4"]

    report = build_report(conn)
    assert "Biggest rank changes since 2026-12-20" in report


def test_comparison_ignores_days_older_than_a_week(conn):
    load_day(conn, "2026-12-01", [make_movie(1)])
    load_day(conn, "2026-12-21", [make_movie(1)])
    assert "Only one day of data so far" in build_report(conn)


def test_format_cell():
    assert format_cell(None) == "–"
    assert format_cell(75.0) == "75"
    assert format_cell(6.665) == "6.67"
    assert format_cell("A | B") == "A \\| B"
    assert format_cell("Spider-Man: Brand New Day") == "Spider-Man: Brand New Day"


def test_untrusted_titles_cannot_inject_markdown_or_html():
    # Titles come from a third-party API and end up in a published report.
    assert format_cell("[Free prize](https://evil.example)") == \
        "\\[Free prize\\]\\(https://evil.example\\)"
    assert format_cell("<img src=x onerror=alert(1)>") == \
        "&lt;img src=x onerror=alert\\(1\\)&gt;"
    assert format_cell("Line one\nLine two") == "Line one Line two"
    assert format_cell("**bold** _it_ `code`") == "\\*\\*bold\\*\\* \\_it\\_ \\`code\\`"


def test_markdown_table_shape():
    table = markdown_table(["a", "b"], [(1, None)])
    assert table.splitlines() == ["| a | b |", "|---|---|", "| 1 | – |"]
