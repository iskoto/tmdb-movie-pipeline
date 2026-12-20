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
