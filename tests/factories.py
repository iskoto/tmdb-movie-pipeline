"""Shared test data builders."""

GENRES = [{"id": 28, "name": "Action"}, {"id": 35, "name": "Comedy"}]


def make_movie(movie_id: int, **overrides) -> dict:
    """A valid raw TMDB movie record; tests override only the fields they care about."""
    record = {
        "id": movie_id,
        "title": f"Movie {movie_id}",
        "original_title": f"Movie {movie_id}",
        "original_language": "en",
        "overview": "A story.",
        "release_date": "2026-01-01",
        "popularity": 50.0,
        "vote_average": 7.5,
        "vote_count": 100,
        "genre_ids": [28],
        "adult": False,
        "video": False,
        "poster_path": "/x.jpg",
    }
    record.update(overrides)
    return record
