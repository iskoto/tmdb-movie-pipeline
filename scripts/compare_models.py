"""Compare candidate NLP models on real movie overviews before choosing one.
Not part of the pipeline; the output is summarised in docs/devlog.md."""

import sqlite3
from pathlib import Path

from transformers import pipeline

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "movies.db"

CANDIDATES = {
    "sst2": "distilbert-base-uncased-finetuned-sst-2-english",
    "emotion": "j-hartmann/emotion-english-distilroberta-base",
}

QUERY = """
SELECT m.title, m.overview, GROUP_CONCAT(g.name, ', ')
FROM movies m
JOIN movie_genres mg ON mg.movie_id = m.movie_id
JOIN genres g        ON g.genre_id = mg.genre_id
WHERE m.overview IS NOT NULL
GROUP BY m.movie_id
ORDER BY m.movie_id
LIMIT 12
"""


def main() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(QUERY).fetchall()

    overviews = [overview for _, overview, _ in rows]
    results = {}
    for key, model in CANDIDATES.items():
        classifier = pipeline("text-classification", model=model, truncation=True)
        results[key] = classifier(overviews)

    for (title, _, genres), sst2, emotion in zip(rows, results["sst2"], results["emotion"]):
        print(f"{title[:38]:<38} | {genres[:32]:<32} | "
              f"{sst2['label']:<8} {sst2['score']:.2f} | "
              f"{emotion['label']:<8} {emotion['score']:.2f}")

    negatives = sum(r["label"] == "NEGATIVE" for r in results["sst2"])
    print(f"\nsst2: {negatives}/{len(rows)} overviews classified NEGATIVE")


if __name__ == "__main__":
    main()
