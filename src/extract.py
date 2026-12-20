"""Extract step: fetch popular movies from the TMDB API."""

import os
import sys

import requests
from dotenv import load_dotenv

BASE_URL = "https://api.themoviedb.org/3"
REQUEST_TIMEOUT_SECONDS = 10


def get_api_token() -> str:
    """Read the TMDB token from the environment (.env locally, secrets in CI)."""
    load_dotenv()
    token = os.environ.get("TMDB_API_TOKEN")
    if not token or token == "paste_your_token_here":
        sys.exit("TMDB_API_TOKEN is not set. Copy .env.example to .env and add your token.")
    return token


def fetch_popular_movies(token: str, page: int = 1) -> dict:
    """Fetch one page of popular movies and return the parsed JSON response."""
    response = requests.get(
        f"{BASE_URL}/movie/popular",
        headers={
            "Authorization": f"Bearer {token}",
            "accept": "application/json",
        },
        params={"language": "en-US", "page": page},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def main() -> None:
    token = get_api_token()
    data = fetch_popular_movies(token)

    movies = data["results"]
    print(f"Page {data['page']} of {data['total_pages']} "
          f"({data['total_results']} movies in total), {len(movies)} on this page.\n")

    for movie in movies[:3]:
        print(f"- {movie['title']} ({movie['release_date']}) "
              f"rating: {movie['vote_average']}")

    print("\nFields in one movie record:")
    print(sorted(movies[0].keys()))


if __name__ == "__main__":
    main()
