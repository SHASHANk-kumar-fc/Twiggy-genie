import json
from pathlib import Path

from sqlalchemy import insert, select

from app.core.db import Base, engine, transaction
from app.models import Dish, Restaurant, User
from app.schemas.user import SignupIn
from app.services import auth_service

DATA = Path(__file__).resolve().parents[1] / "data"

# Public test logins, also listed in the README. They are not secrets.
DEMO_PASSWORD = "twiggy-demo"
DEMO_USERS = [
    {"email": "meera@example.com", "name": "Meera", "address": "8 Church Street", "city": "Bengaluru",
     "diet": "veg", "allergens": ["peanut"], "budget": 600},
    {"email": "ravi@example.com", "name": "Ravi", "address": "5 Anna Salai", "city": "Chennai",
     "diet": "nonveg", "allergens": ["shellfish"]},
]


def seed() -> None:
    """Creates missing tables and rows. Safe to run on every start:
    it never deletes, and it skips rows that already exist."""
    Base.metadata.create_all(engine)
    with transaction() as db:
        for model, filename in [(Restaurant, "restaurants.json"), (Dish, "dishes.json")]:
            rows = json.loads((DATA / filename).read_text(encoding="utf-8"))
            existing = set(db.scalars(select(model.id)))
            missing = [row for row in rows if row["id"] not in existing]
            if missing:
                db.execute(insert(model), missing)
        for person in DEMO_USERS:
            if db.scalar(select(User.id).where(User.email == person["email"])) is None:
                auth_service.signup(db, SignupIn(password=DEMO_PASSWORD, **person))
