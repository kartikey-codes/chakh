"""Create the tables and load the dataset. Safe to run again: it does nothing once data exists."""

import json
from pathlib import Path

from sqlalchemy import select

from .db import Base, SessionLocal, engine
from .models import Dish, Restaurant

DATA = Path(__file__).parent.parent / "data"


def seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.scalar(select(Restaurant.id).limit(1)):
            return
        for row in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8")):
            row["raw_description"] = row.pop("description")
            db.add(Restaurant(**row))
        db.flush()
        db.add_all(Dish(**row) for row in json.loads((DATA / "dishes.json").read_text(encoding="utf-8")))
        db.commit()


if __name__ == "__main__":
    seed()
