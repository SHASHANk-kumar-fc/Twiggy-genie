"""Picks real dishes from the dataset for the tests."""

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text("utf-8"))}
DISHES = json.loads((DATA / "dishes.json").read_text("utf-8"))


def find(city="Bengaluru", is_open=True, skip=(), **wanted):
    """The first dish whose fields equal `wanted`. `has` / `lacks` look at allergens."""
    has, lacks = wanted.pop("has", None), wanted.pop("lacks", None)
    name = wanted.pop("name", "")
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if (
            r["city"] == city and r["is_open"] is is_open
            and d["restaurant_id"] not in skip
            and name in d["name"]
            and (has is None or has in d["allergens"])
            and (lacks is None or lacks not in d["allergens"])
            and all(d[k] == v for k, v in wanted.items())
        ):
            return d
    raise LookupError(wanted)


def blocked_by(text: str) -> list[str]:
    """What a message blocks: an allergy, or something to avoid in this chat."""
    from app.agent.arguments import allergies, avoided

    return sorted(allergies(text) | avoided(text))
