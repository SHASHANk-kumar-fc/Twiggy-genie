import json
from pathlib import Path

from app.schemas.restaurant import RestaurantOut, SearchResult

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "restaurants.json"
RESTAURANTS = json.loads(DATA_FILE.read_text(encoding="utf-8"))


def search(city: str, cuisine: str | None, limit: int) -> SearchResult:
    matches = [
        r
        for r in RESTAURANTS
        if r["is_open"]
        and r["city"].lower() == city.strip().lower()
        and (cuisine is None or r["cuisine"].lower() == cuisine.strip().lower())
    ]
    matches.sort(key=lambda r: r["rating"], reverse=True)
    return SearchResult(
        total_matches=len(matches),
        restaurants=[RestaurantOut(**r) for r in matches[:limit]],
    )
