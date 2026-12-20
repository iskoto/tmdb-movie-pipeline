"""Tests for src/enrich.py. A fake classifier replaces the real model, so the
tests are fast and do not download anything."""

import pytest

from enrich import enrich
from factories import GENRES, make_movie
from load import connect, load_tables
from transform import build_tables


class FakeClassifier:
    """Labels every text 'joy' and records which texts it was asked to score."""

    def __init__(self):
        self.seen: list[str] = []

    def __call__(self, texts: list[str]) -> list[dict]:
        self.seen.extend(texts)
        return [{"label": "joy", "score": 0.9} for _ in texts]


@pytest.fixture
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def load(conn, movies, day="2026-12-21"):
    load_tables(conn, build_tables(movies, GENRES, day))


def test_scores_new_movies_and_stores_results(conn):
    load(conn, [make_movie(1, overview="A happy story.")])

    assert enrich(conn, FakeClassifier) == 1
    row = conn.execute("SELECT movie_id, emotion, score FROM movie_emotions").fetchone()
    assert row == (1, "joy", 0.9)


def test_second_run_does_not_load_the_model(conn):
    load(conn, [make_movie(1)])
    enrich(conn, FakeClassifier)

    def must_not_be_called():
        raise AssertionError("model was loaded although nothing needed scoring")

    assert enrich(conn, must_not_be_called) == 0


def test_only_changed_overviews_are_rescored(conn):
    load(conn, [make_movie(1, overview="Old text."), make_movie(2, overview="Same text.")])
    enrich(conn, FakeClassifier)

    load(conn, [make_movie(1, overview="New text."), make_movie(2, overview="Same text.")],
         day="2026-12-22")
    fake = FakeClassifier()
    enrich(conn, lambda: fake)

    assert fake.seen == ["New text."]


def test_changing_the_model_rescores_everything(conn):
    load(conn, [make_movie(1), make_movie(2)])
    enrich(conn, FakeClassifier, model_name="model-v1")

    assert enrich(conn, FakeClassifier, model_name="model-v2") == 2


def test_movies_without_overview_are_skipped(conn):
    load(conn, [make_movie(1, overview=""), make_movie(2)])

    fake = FakeClassifier()
    assert enrich(conn, lambda: fake) == 1
    assert fake.seen == ["A story."]
