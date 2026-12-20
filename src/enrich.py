"""NLP enrichment: classify the dominant emotion of each movie overview with a
pre-trained HuggingFace model and store the result in `movie_emotions`.

Each overview is scored only once per model: a stored result is reused until
the overview text or the model changes."""

import hashlib
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from load import connect

MODEL_NAME = "j-hartmann/emotion-english-distilroberta-base"
BATCH_SIZE = 16

# A classifier takes a list of texts and returns one {"label", "score"} dict per text.
# The real one is a HuggingFace pipeline; tests pass a simple fake.
Classifier = Callable[[list[str]], list[dict]]

logger = logging.getLogger(__name__)

SELECT_CANDIDATES = """
SELECT m.movie_id, m.overview, e.overview_hash, e.model_name
FROM movies m
LEFT JOIN movie_emotions e ON e.movie_id = m.movie_id
WHERE m.overview IS NOT NULL
"""

UPSERT_EMOTION = """
INSERT INTO movie_emotions (movie_id, emotion, score, model_name, overview_hash, scored_at)
VALUES (:movie_id, :emotion, :score, :model_name, :overview_hash, :scored_at)
ON CONFLICT (movie_id) DO UPDATE SET
    emotion       = excluded.emotion,
    score         = excluded.score,
    model_name    = excluded.model_name,
    overview_hash = excluded.overview_hash,
    scored_at     = excluded.scored_at
"""


def overview_hash(text: str) -> str:
    """Fingerprint of an overview, used to detect when it has changed."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def find_movies_to_score(conn: sqlite3.Connection, model_name: str) -> list[tuple[int, str]]:
    """Movies that have never been scored, or whose overview or model has changed."""
    to_score = []
    for movie_id, overview, stored_hash, stored_model in conn.execute(SELECT_CANDIDATES):
        if stored_hash != overview_hash(overview) or stored_model != model_name:
            to_score.append((movie_id, overview))
    return to_score


def load_classifier(model_name: str = MODEL_NAME) -> Classifier:
    """Load the HuggingFace pipeline. Imported here because it is slow and heavy."""
    from transformers import pipeline

    hf_pipeline = pipeline("text-classification", model=model_name, truncation=True)
    return lambda texts: hf_pipeline(texts, batch_size=BATCH_SIZE)


def enrich(conn: sqlite3.Connection, get_classifier: Callable[[], Classifier],
           model_name: str = MODEL_NAME) -> int:
    """Score every movie that needs it and save the results. Returns the number scored."""
    to_score = find_movies_to_score(conn, model_name)
    if not to_score:
        logger.info("All overviews are already scored with %s, nothing to do", model_name)
        return 0

    logger.info("Scoring %d overviews with %s", len(to_score), model_name)
    classifier = get_classifier()   # only load the model when there is work to do
    predictions = classifier([overview for _, overview in to_score])

    scored_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [
        {
            "movie_id": movie_id,
            "emotion": prediction["label"].lower(),
            "score": float(prediction["score"]),
            "model_name": model_name,
            "overview_hash": overview_hash(overview),
            "scored_at": scored_at,
        }
        for (movie_id, overview), prediction in zip(to_score, predictions, strict=True)
    ]
    with conn:
        conn.executemany(UPSERT_EMOTION, rows)

    logger.info("Saved %d emotion results", len(rows))
    return len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    conn = connect()
    try:
        enrich(conn, load_classifier)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
