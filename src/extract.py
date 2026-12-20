"""Extract step: fetch popular movies and the genre list from the TMDB API
and save the raw responses as JSON files."""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://api.themoviedb.org/3"
REQUEST_TIMEOUT_SECONDS = 10
PAGES_TO_FETCH = 5          # 20 movies per page -> 100 movies per run
TMDB_MAX_PAGE = 500         # TMDB does not serve pages beyond 500
RAW_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

logger = logging.getLogger(__name__)


def get_api_token() -> str:
    """Read the TMDB token from the environment (.env locally, secrets in CI)."""
    load_dotenv()
    token = (os.environ.get("TMDB_API_TOKEN") or "").strip()   # tolerate stray whitespace/newlines
    if not token or token == "paste_your_token_here":
        sys.exit("TMDB_API_TOKEN is not set. Copy .env.example to .env and add your token.")
    if not token.startswith("eyJ"):
        # The Read Access Token is a JWT, and every JWT starts with "eyJ". This reveals
        # nothing about the secret but catches the most common copy-paste mistakes.
        logger.warning("TMDB_API_TOKEN does not look like an API Read Access Token "
                       "(expected a long value starting with 'eyJ'; got %d characters)", len(token))
    return token


def create_session(token: str) -> requests.Session:
    """Create an HTTP session with auth headers and automatic retries."""
    retry = Retry(
        total=5,
        backoff_factor=1,                      # waits 1s, 2s, 4s, 8s ... between attempts
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True,       # honour TMDB's rate-limit hint on 429
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "accept": "application/json",
    })
    return session


def get_json(session: requests.Session, endpoint: str, params: dict | None = None) -> dict:
    """GET an endpoint and return the parsed JSON, raising on HTTP errors."""
    response = session.get(f"{BASE_URL}{endpoint}", params=params,
                           timeout=REQUEST_TIMEOUT_SECONDS)
    if response.status_code == 401:
        raise PermissionError(
            "TMDB rejected the token (401 Unauthorized). Check that TMDB_API_TOKEN holds only "
            "the 'API Read Access Token' value: no variable name, quotes or spaces.")
    response.raise_for_status()
    return response.json()


def fetch_popular_movies(session: requests.Session, pages: int) -> list[dict]:
    """Fetch several pages of popular movies and return all movie records."""
    movies: list[dict] = []
    page = 1
    last_page = pages

    while page <= last_page:
        data = get_json(session, "/movie/popular", {"language": "en-US", "page": page})
        movies.extend(data["results"])
        logger.info("Fetched page %d/%d (%d movies)", page, last_page, len(data["results"]))

        # Never ask for more pages than actually exist or than TMDB allows.
        last_page = min(pages, data["total_pages"], TMDB_MAX_PAGE)
        page += 1

    return movies


def fetch_genres(session: requests.Session) -> list[dict]:
    """Fetch the official movie genre list (id -> name)."""
    data = get_json(session, "/genre/movie/list", {"language": "en-US"})
    logger.info("Fetched %d genres", len(data["genres"]))
    return data["genres"]


def save_raw(name: str, records: list[dict], extracted_at: datetime) -> Path:
    """Save raw records with metadata to data/raw/<name>_<timestamp>.json."""
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DATA_DIR / f"{name}_{extracted_at:%Y%m%dT%H%M%SZ}.json"
    payload = {
        "extracted_at": extracted_at.isoformat(),
        "record_count": len(records),
        "records": records,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved %d records to %s", len(records), path)
    return path


def run_extract() -> dict[str, Path]:
    """Fetch movies and genres, save them as raw files and return the file paths."""
    extracted_at = datetime.now(timezone.utc)
    session = create_session(get_api_token())

    movies = fetch_popular_movies(session, PAGES_TO_FETCH)
    genres = fetch_genres(session)

    return {
        "movies": save_raw("popular_movies", movies, extracted_at),
        "genres": save_raw("genres", genres, extracted_at),
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_extract()


if __name__ == "__main__":
    main()
