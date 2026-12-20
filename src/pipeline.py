"""Entry point: run the whole pipeline once.

    extract -> transform -> quality checks -> load -> NLP enrichment

Exits with a non-zero code on any failure, so a scheduler (GitHub Actions)
marks the run as failed and notifies the owner."""

import logging
import sys
from datetime import datetime, timezone

from enrich import enrich, load_classifier
from extract import run_extract
from load import PROJECT_ROOT, connect, load_tables, table_counts
from quality import DataQualityError, report, run_checks, save_results
from transform import transform_files

LOG_FILE = PROJECT_ROOT / "data" / "logs" / "pipeline.log"

logger = logging.getLogger("pipeline")


def setup_logging() -> None:
    """Log to the console (visible in CI) and to a file (kept locally)."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_FILE, encoding="utf-8")],
    )


def run() -> None:
    run_at = datetime.now(timezone.utc)
    logger.info("Pipeline run started")

    raw_files = run_extract()
    tables = transform_files(raw_files["movies"], raw_files["genres"])

    conn = connect()
    try:
        results = run_checks(tables, today=run_at.date())
        save_results(conn, results, run_at.isoformat(timespec="seconds"))
        report(results)                      # raises DataQualityError -> nothing is loaded

        load_tables(conn, tables)
        enrich(conn, load_classifier)
        logger.info("Pipeline run finished. Database contains %s", table_counts(conn))
    finally:
        conn.close()


def main() -> None:
    setup_logging()
    try:
        run()
    except DataQualityError as error:
        logger.error("Run stopped by data quality checks, nothing was loaded: %s", error)
        sys.exit(1)
    except Exception:
        logger.exception("Pipeline run failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
