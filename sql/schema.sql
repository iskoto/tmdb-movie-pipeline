-- SQLite schema for the TMDB movie pipeline.
-- Stable movie attributes live in `movies`; values that change every day
-- (popularity, votes, rank) are stored per day in `movie_snapshots`.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS movies (
    movie_id          INTEGER PRIMARY KEY,          -- TMDB id
    title             TEXT    NOT NULL,
    original_title    TEXT,
    original_language TEXT,                         -- ISO 639-1 code, e.g. 'en'
    overview          TEXT,                         -- NULL when TMDB has none
    release_date      TEXT,                         -- ISO date 'YYYY-MM-DD' or NULL
    first_seen_date   TEXT    NOT NULL,             -- first run that saw this movie
    last_seen_date    TEXT    NOT NULL              -- most recent run that saw it
);

CREATE TABLE IF NOT EXISTS genres (
    genre_id INTEGER PRIMARY KEY,                   -- TMDB genre id
    name     TEXT    NOT NULL UNIQUE
);

-- Many-to-many: a movie has several genres, a genre has many movies.
CREATE TABLE IF NOT EXISTS movie_genres (
    movie_id INTEGER NOT NULL REFERENCES movies (movie_id),
    genre_id INTEGER NOT NULL REFERENCES genres (genre_id),
    PRIMARY KEY (movie_id, genre_id)
);

-- One row per movie per day: lets us query trends over time.
CREATE TABLE IF NOT EXISTS movie_snapshots (
    snapshot_date   TEXT    NOT NULL,               -- 'YYYY-MM-DD' (UTC)
    movie_id        INTEGER NOT NULL REFERENCES movies (movie_id),
    popularity_rank INTEGER NOT NULL CHECK (popularity_rank >= 1),
    popularity      REAL    NOT NULL CHECK (popularity >= 0),
    vote_average    REAL             CHECK (vote_average BETWEEN 0 AND 10),  -- NULL when no votes
    vote_count      INTEGER NOT NULL CHECK (vote_count >= 0),
    PRIMARY KEY (snapshot_date, movie_id)
);

-- NLP enrichment: dominant emotion of each movie overview.
-- overview_hash + model_name tell us whether a stored result is still valid,
-- so each overview is scored only once per model.
CREATE TABLE IF NOT EXISTS movie_emotions (
    movie_id      INTEGER PRIMARY KEY REFERENCES movies (movie_id),
    emotion       TEXT    NOT NULL CHECK (emotion IN
                      ('anger', 'disgust', 'fear', 'joy', 'neutral', 'sadness', 'surprise')),
    score         REAL    NOT NULL CHECK (score BETWEEN 0 AND 1),
    model_name    TEXT    NOT NULL,
    overview_hash TEXT    NOT NULL,                 -- SHA-256 of the scored overview
    scored_at     TEXT    NOT NULL                  -- ISO timestamp (UTC)
);

-- Result of every data quality check in every pipeline run, kept as history.
CREATE TABLE IF NOT EXISTS quality_checks (
    run_at     TEXT    NOT NULL,                    -- ISO timestamp (UTC) of the run
    check_name TEXT    NOT NULL,
    severity   TEXT    NOT NULL CHECK (severity IN ('ERROR', 'WARNING')),
    passed     INTEGER NOT NULL CHECK (passed IN (0, 1)),
    observed   REAL    NOT NULL,                    -- measured value
    threshold  REAL    NOT NULL,                    -- limit it was compared against
    details    TEXT,
    PRIMARY KEY (run_at, check_name)
);

CREATE INDEX IF NOT EXISTS idx_movie_genres_genre ON movie_genres (genre_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_movie    ON movie_snapshots (movie_id);
