"""Report step: run the SQL queries in sql/reports/ and write a Markdown report
to reports/latest.md. Runs separately from the pipeline: it only reads the database,
so a reporting bug can never stop the day's data from being saved."""

import html
import logging
import re
import sqlite3
from pathlib import Path

from load import PROJECT_ROOT, connect

QUERIES_DIR = PROJECT_ROOT / "sql" / "reports"
REPORT_PATH = PROJECT_ROOT / "reports" / "latest.md"
COMPARE_WINDOW_DAYS = 7

logger = logging.getLogger(__name__)

# The earliest snapshot within the window before the report date:
# "change over the last week", or over fewer days while history is still short.
COMPARE_DATE_SQL = f"""
SELECT MIN(snapshot_date) FROM movie_snapshots
WHERE snapshot_date >= date(:report_date, '-{COMPARE_WINDOW_DAYS} days')
  AND snapshot_date < :report_date
"""


def run_query(conn: sqlite3.Connection, name: str,
              params: dict) -> tuple[list[str], list[tuple]]:
    """Run sql/reports/<name>.sql and return its column names and rows."""
    sql = (QUERIES_DIR / f"{name}.sql").read_text(encoding="utf-8")
    cursor = conn.execute(sql, params)
    columns = [description[0] for description in cursor.description]
    return columns, cursor.fetchall()


def escape_markdown(text: str) -> str:
    """Make third-party text (e.g. movie titles from TMDB) safe inside a Markdown table.

    Without this, a title containing '[text](url)', '<tag>', '|' or a newline could add
    links, HTML or extra table cells to the published report."""
    text = re.sub(r"[\r\n]+", " ", text)                    # a newline would end the row
    text = re.sub(r"([\\`*_\[\]()#!|~])", r"\\\1", text)    # Markdown control characters
    return html.escape(text, quote=False)                   # < > & -> HTML entities


def format_cell(value) -> str:
    """Render one value for a Markdown table."""
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")   # 75.0 -> 75, 6.665 -> 6.67
    return escape_markdown(str(value))


def markdown_table(columns: list[str], rows: list[tuple]) -> str:
    """Render query results as a Markdown table."""
    lines = ["| " + " | ".join(columns) + " |",
             "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(format_cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def section(conn: sqlite3.Connection, title: str, description: str, query: str,
            params: dict, empty_message: str = "No data.") -> str:
    """One report section: heading, a sentence of context and the result table."""
    columns, rows = run_query(conn, query, params)
    body = markdown_table(columns, rows) if rows else f"_{empty_message}_"
    return f"## {title}\n\n{description}\n\n{body}\n"


def build_report(conn: sqlite3.Connection) -> str:
    """Build the full Markdown report from the current database."""
    report_date = conn.execute("SELECT MAX(snapshot_date) FROM movie_snapshots").fetchone()[0]
    if report_date is None:
        return "# TMDB Movie Pipeline – Daily Report\n\n_No data has been loaded yet._\n"

    compare_date = conn.execute(COMPARE_DATE_SQL, {"report_date": report_date}).fetchone()[0]
    params = {"report_date": report_date, "compare_date": compare_date}

    parts = [
        "# TMDB Movie Pipeline – Daily Report\n",
        f"Popular movies on **{report_date}** (UTC). "
        "Generated automatically by the daily pipeline; do not edit by hand.\n",
        section(conn, "Dataset", "What the database holds so far.", "overview", params),
        section(conn, "Top 10 today",
                "Most popular movies on TMDB, with the dominant emotion of their overview.",
                "top_movies", params),
    ]

    if compare_date is None:
        parts.append("## Trends\n\n_Only one day of data so far. Rank changes and new "
                     "entries will appear once at least two daily snapshots exist._\n")
    else:
        parts += [
            section(conn, f"Biggest rank changes since {compare_date}",
                    "Positive change means the movie climbed.",
                    "rank_movers", params, "No rank changes."),
            section(conn, f"New in the list since {compare_date}",
                    "Movies that entered the popular list in this period.",
                    "new_entries", params, "No new movies."),
        ]

    parts += [
        section(conn, "Genres", "How each genre is represented in today's popular list.",
                "genres", params),
        section(conn, "Overview emotion by genre",
                "Share of each emotion predicted by the NLP model, per genre "
                "(genres with at least 5 movies). Plot summaries describe conflict, "
                "so *joy* is rare even for comedies.",
                "emotion_by_genre", params),
        section(conn, "Data quality (last 30 days)",
                "Checks that failed at least once. ERROR checks block a run; "
                "WARNING checks are recorded only.",
                "quality", params, "All quality checks passed in every run."),
        "---\n\nThis product uses the TMDB API but is not endorsed or certified by TMDB.\n",
    ]
    return "\n".join(parts)


def write_report(conn: sqlite3.Connection, path: Path = REPORT_PATH) -> Path:
    """Build the report and write it to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_report(conn), encoding="utf-8")
    logger.info("Report written to %s", path)
    return path


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    conn = connect()
    try:
        write_report(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
