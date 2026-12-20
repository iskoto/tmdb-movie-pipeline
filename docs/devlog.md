# Development Log

A running record of what was built, why each decision was made, and what went wrong along the way.

---

## Step 1 – Project setup and first extract (2026-12-21)

### What I did
- Created the project with a Python 3.11 virtual environment and `requirements.txt`.
- Initialised a Git repository and wrote `.gitignore` before adding any secrets.
- Obtained a TMDB API Read Access Token and stored it in a git-ignored `.env` file, with a committed `.env.example` template.
- Wrote `src/extract.py`, which fetches one page (20 movies) from `/movie/popular`.

### Decisions
- **`venv` + `requirements.txt` over conda/poetry/uv:** built into Python, transparent, and easy for GitHub Actions to reproduce. A move to `uv` may come later.
- **`.gitignore` before the token:** once a secret is committed it stays in Git history even if the file is deleted later. Secure by default.
- **Bearer token in a header instead of the v3 `api_key` query parameter:** query strings end up in server, proxy and error logs; headers usually do not.
- **Config from environment variables:** the code always reads `os.environ`. Locally `python-dotenv` fills it from `.env`; in CI GitHub Secrets will fill it. The same code runs in both places.
- **`timeout` on every request:** without it, a hanging API call would block the scheduled job forever without failing.
- **`raise_for_status()`:** HTTP errors fail loudly instead of an error body being processed as data.

### Problems and solutions
- **`.gitignore` was created as a folder** (via `mkdir`) instead of a file, so Git ignored nothing and `.venv/` showed up in `git status`. Fixed by removing the empty folder and creating a file. Verified with `git check-ignore -v .env`.

### Observations for later steps
- `genre_ids` holds numeric IDs, not names. These need a lookup from the genres endpoint, which points to a separate `genres` table with a many-to-many relation.
- The API reports `total_pages: 1001`, but TMDB only serves up to page 500. Pagination must respect this.
- `overview` (the NLP input) may be empty for some movies. This is a first data quality check candidate.

---

## Step 2 – Robust extract: pagination, retries, raw storage (2026-12-21)

### What I did
- Fetch several pages of popular movies (5 pages = 100 movies per run) instead of one.
- Added automatic retries with exponential backoff for transient failures.
- Fetch the official genre list (`/genre/movie/list`) to map `genre_ids` to names later.
- Save every raw API response to `data/raw/<name>_<UTC timestamp>.json` with metadata.
- Replaced `print` with the `logging` module.

### Decisions
- **`requests.Session`:** reuses one TCP/TLS connection for all calls and sets the auth headers once.
- **urllib3 `Retry` instead of a hand-written loop or the `tenacity` library:** it already ships with `requests`, is battle-tested, and handles backoff and `Retry-After` for us. It only retries on 429 (rate limit) and 5xx (server errors). A 401 or 404 will not fix itself, so retrying those would only hide the problem.
- **Exponential backoff (1s, 2s, 4s, ...):** gives an overloaded server time to recover instead of hammering it.
- **Page limit = `min(requested, total_pages, 500)`:** TMDB reports more than 500 pages but refuses to serve them.
- **Keep the raw data (a "raw/bronze layer"):** if the transform logic has a bug, I can fix it and reprocess without calling the API again. It is also a record of exactly what the API returned on a given day.
- **UTC timestamps in file names:** the pipeline will run on GitHub's servers, which use UTC. A single time zone avoids confusion and keeps file names sorted chronologically.
- **`logging` instead of `print`:** timestamps and log levels for free, and the output can later go to a file or CI logs without code changes.

### Observations for later steps
- A run currently takes about one second, so 5 pages stays well within TMDB's rate limits.
- Each daily run creates new raw files. A retention policy (or relying on CI's temporary disk) will be needed.
