"""Data quality checks on the transformed tables, run before anything is loaded.

ERROR checks protect the database: if one fails, the run stops and nothing is loaded.
WARNING checks only report: the data is usable but something looks unusual.
Every result is stored in `quality_checks`, so data quality can be tracked over time."""

import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta

import pandas as pd

from extract import PAGES_TO_FETCH

ERROR = "ERROR"
WARNING = "WARNING"

MIN_MOVIES = PAGES_TO_FETCH * 20 // 2   # fewer than half the expected movies -> broken extract
MAX_MISSING_OVERVIEW_PCT = 10.0
MAX_MISSING_RELEASE_DATE_PCT = 10.0
MAX_UNRATED_PCT = 20.0
MAX_WITHOUT_GENRES_PCT = 10.0
FAR_FUTURE_DAYS = 365

logger = logging.getLogger(__name__)


class DataQualityError(Exception):
    """Raised when at least one ERROR-level check fails."""


@dataclass(frozen=True)
class CheckResult:
    name: str
    severity: str
    passed: bool
    observed: float
    threshold: float
    details: str


def at_most(name: str, severity: str, observed: float, threshold: float,
            details: str) -> CheckResult:
    """A check that passes when the observed value does not exceed the threshold."""
    return CheckResult(name, severity, bool(observed <= threshold),
                       float(observed), float(threshold), details)


def at_least(name: str, severity: str, observed: float, threshold: float,
             details: str) -> CheckResult:
    """A check that passes when the observed value reaches the threshold."""
    return CheckResult(name, severity, bool(observed >= threshold),
                       float(observed), float(threshold), details)


def pct(mask: pd.Series) -> float:
    """Share of True values in percent; 0 for an empty series."""
    return round(100.0 * mask.mean(), 1) if len(mask) else 0.0


def run_checks(tables: dict[str, pd.DataFrame], today: date,
               min_movies: int = MIN_MOVIES) -> list[CheckResult]:
    """Run all checks against the transformed tables and return their results."""
    movies = tables["movies"]
    snapshots = tables["movie_snapshots"]
    genres = tables["genres"]
    links = tables["movie_genres"]

    release_dates = pd.to_datetime(movies["release_date"], errors="coerce")
    far_future = pd.Timestamp(today + timedelta(days=FAR_FUTURE_DAYS))
    languages = movies["original_language"].dropna()
    vote_average = snapshots["vote_average"].dropna()

    return [
        # --- ERROR: the run must stop -------------------------------------------
        at_least("movie_count", ERROR, len(movies), min_movies,
                 "Movies in this run; a low count suggests a broken or partial extract"),
        at_least("genre_count", ERROR, len(genres), 1,
                 "Genres in the genre list"),
        at_most("duplicate_movie_ids", ERROR, movies["movie_id"].duplicated().sum(), 0,
                "Movie ids appearing more than once"),
        at_most("duplicate_snapshots", ERROR,
                snapshots.duplicated(["snapshot_date", "movie_id"]).sum(), 0,
                "Snapshot rows with the same date and movie"),
        at_most("missing_required_fields", ERROR,
                movies[["movie_id", "title"]].isna().any(axis=1).sum()
                + snapshots[["popularity", "vote_count"]].isna().any(axis=1).sum(), 0,
                "Rows missing movie_id, title, popularity or vote_count"),
        at_most("vote_average_out_of_range", ERROR, (~vote_average.between(0, 10)).sum(), 0,
                "vote_average outside 0-10"),
        at_most("negative_popularity_or_votes", ERROR,
                ((snapshots["popularity"] < 0) | (snapshots["vote_count"] < 0)).sum(), 0,
                "Negative popularity or vote_count"),

        # --- WARNING: report, but keep going ------------------------------------
        at_most("missing_overview_pct", WARNING, pct(movies["overview"].isna()),
                MAX_MISSING_OVERVIEW_PCT, "% of movies without an overview (no NLP input)"),
        at_most("missing_release_date_pct", WARNING, pct(release_dates.isna()),
                MAX_MISSING_RELEASE_DATE_PCT, "% of movies without a valid release date"),
        at_most("unrated_pct", WARNING, pct(snapshots["vote_average"].isna()),
                MAX_UNRATED_PCT, "% of movies with no votes yet"),
        at_most("movies_without_genres_pct", WARNING,
                pct(~movies["movie_id"].isin(links["movie_id"])),
                MAX_WITHOUT_GENRES_PCT, "% of movies with no genre"),
        at_most("release_date_far_future", WARNING, (release_dates > far_future).sum(), 0,
                f"Movies releasing more than {FAR_FUTURE_DAYS} days from now"),
        at_most("invalid_language_code", WARNING,
                (~languages.str.fullmatch(r"[a-z]{2}")).sum(), 0,
                "original_language values that are not 2-letter ISO 639-1 codes"),
    ]


def save_results(conn: sqlite3.Connection, results: list[CheckResult], run_at: str) -> None:
    """Store the results of one run in the quality_checks table."""
    rows = [{**asdict(r), "run_at": run_at, "passed": int(r.passed)} for r in results]
    with conn:
        conn.executemany(
            """INSERT INTO quality_checks
               (run_at, check_name, severity, passed, observed, threshold, details)
               VALUES (:run_at, :name, :severity, :passed, :observed, :threshold, :details)""",
            rows)


def report(results: list[CheckResult]) -> None:
    """Log every failed check and raise if any of them is an ERROR."""
    for r in results:
        if not r.passed:
            log = logger.error if r.severity == ERROR else logger.warning
            log("Quality check '%s' failed: observed %g, threshold %g (%s)",
                r.name, r.observed, r.threshold, r.details)

    failed_errors = [r.name for r in results if not r.passed and r.severity == ERROR]
    logger.info("Quality checks: %d run, %d failed (%d errors)",
                len(results), sum(not r.passed for r in results), len(failed_errors))
    if failed_errors:
        raise DataQualityError(f"Blocking checks failed: {', '.join(failed_errors)}")
