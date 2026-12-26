"""Create the tables and load the dataset. Safe to run again: it does nothing once data exists."""

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import knowledge
from .db import Base, SessionLocal, engine
from .models import Dish, Fact, Restaurant

DATA = Path(__file__).parent.parent / "data"


def seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        add_menu(db)
        add_missing_facts(db)
        knowledge.reload(db)


def add_missing_facts(db: Session) -> None:
    """New lines in knowledge.csv reach a running system. Facts already there, or rejected by a person, are kept."""
    have = {tuple(row) for row in db.execute(select(Fact.subject, Fact.predicate, Fact.object))}
    db.add_all(Fact(**t._asdict()) for t in knowledge.starting_facts() if t[:3] not in have)
    db.commit()


def add_menu(db: Session) -> None:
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
