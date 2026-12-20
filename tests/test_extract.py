"""Tests for token handling in src/extract.py (no network calls)."""

import logging

import pytest

import extract


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """Ignore the developer's real .env file so tests only see what they set."""
    monkeypatch.setattr(extract, "load_dotenv", lambda: None)


def test_token_whitespace_is_stripped(monkeypatch):
    monkeypatch.setenv("TMDB_API_TOKEN", "  eyJabc.def.ghi\n")
    assert extract.get_api_token() == "eyJabc.def.ghi"


def test_missing_token_stops_with_a_clear_message(monkeypatch):
    monkeypatch.delenv("TMDB_API_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="TMDB_API_TOKEN is not set"):
        extract.get_api_token()


def test_token_that_is_not_a_jwt_logs_a_warning(monkeypatch, caplog):
    monkeypatch.setenv("TMDB_API_TOKEN", "TMDB_API_TOKEN=eyJabc")
    with caplog.at_level(logging.WARNING):
        extract.get_api_token()
    assert "does not look like an API Read Access Token" in caplog.text
    assert "eyJabc" not in caplog.text   # the secret itself is never logged
