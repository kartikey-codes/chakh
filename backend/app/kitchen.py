"""How the food graph grows: the taster agent proposes facts, and a person decides.

    a search finds nothing ─> unknown word ─> taster agent reads the web ─> proposed fact with its source ─> a person

A proposal that calls for care (an allergen) counts at once. Any other waits for approval; see knowledge.py. The agent's
token can only propose. Approving needs the browser session of the head taster, so no assistant can approve a fact.
"""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import accounts, knowledge
from .api import Db, Me
from .catalog import words
from .config import settings
from .models import Fact, UnknownWord, User
from .rules import Refused

router = APIRouter(prefix="/api/kitchen")
PLAIN = re.compile(r"[^\W\d][\w' -]{1,39}")  # a food word or two, with no room for anything else

ABOUT_WORDS = {"means_allergen", "refers_to", "usually_contains"}  # the others are about a dish on the menu


class Proposal(BaseModel):
    subject: str = Field(max_length=80)
    predicate: Literal["means_allergen", "refers_to", "usually_contains", "often_has", "is_a", "made_with", "eaten_at"]
    object: str = Field(max_length=40)
    source: str = Field(max_length=300, pattern=r'^https://[^\s<>"]+$')


class Proposals(BaseModel):
    facts: list[Proposal] = Field([], max_length=50)
    not_food: list[str] = Field([], max_length=50, description="Unknown words that turned out not to be about food")


class Outcome(BaseModel):
    added: list[Proposal]
    refused: list[str]


class FactOut(BaseModel):
    id: int
    subject: str
    predicate: str
    object: str
    source: str
    in_use: bool


class Kitchen(BaseModel):
    can_review: bool
    facts_in_use: int
    waiting: list[FactOut]
    sourced: list[FactOut] = Field(description="Approved facts that were read somewhere, not taken from the dataset")


class Work(BaseModel):
    """What the taster agent needs to know before it starts."""

    unknown_words: list[str]
    dishes: dict[str, list[str]] = Field(description="Each kind of dish on the menu, and the allergens on its label")
    allergens: list[str]
    ideas: list[str] = Field(description="What a word can refer to")


class Decision(BaseModel):
    approve: bool


def is_head_taster(user: User) -> bool:
    wanted = settings.head_taster.strip().lower()
    return bool(wanted) and (user.email or "").lower() == wanted  # users made for evals have no email


def head_taster(user: Me) -> User:
    if not is_head_taster(user):
        raise Refused("not_allowed", "Only the head taster can do this.", 403)
    return user


def head_taster_in_person(
    user: Annotated[User, Depends(head_taster)], db: Db, twiggy_session: Annotated[str | None, Cookie()] = None
) -> User:
    """A token could belong to an agent. The session cookie is given only to a browser that signed in."""
    session = accounts.find_token(db, twiggy_session, "session") if twiggy_session else None
    if session is None or session.user_id != user.id:
        raise Refused("not_allowed", "Facts can only be approved in the app, by a person.", 403)
    return user


def allergens(facts: knowledge.Knowledge) -> set[str]:
    return facts.labelled_allergens.union(*facts.allergen_words.values())


def dishes(facts: knowledge.Knowledge) -> dict[str, list[str]]:
    return {t.subject: facts.objects(t.subject, "contains_allergen") for t in facts.triples if t.predicate == "diet"}


def problem_with(p: Proposal, facts: knowledge.Knowledge) -> str | None:
    if not PLAIN.fullmatch(p.object) or (p.predicate in ABOUT_WORDS and not PLAIN.fullmatch(p.subject)):
        return "use one or two plain words"
    if p.predicate not in ABOUT_WORDS and p.subject not in dishes(facts):
        return "no dish on the menu has that name"
    if p.predicate in ("means_allergen", "usually_contains") and p.object not in allergens(facts):
        return "not an allergen we know"
    if p.predicate == "refers_to" and not p.subject.isalnum():
        return "search looks up one word at a time"
    if p.predicate == "refers_to" and p.object not in facts.ideas:
        return "no dish is linked to that idea"
    return None


def out(fact: Fact) -> FactOut:
    in_use = fact.status == "approved" or fact.predicate in knowledge.CAREFUL
    return FactOut(
        id=fact.id, subject=fact.subject, predicate=fact.predicate, object=fact.object, source=fact.source,
        in_use=in_use,
    )  # fmt: skip


@router.get("")
def see_kitchen(user: Me, db: Db) -> Kitchen:
    """Anyone signed in can see what is known, what is only proposed, and where it came from."""
    waiting = db.scalars(select(Fact).where(Fact.status == "proposed").order_by(Fact.id.desc()).limit(100))
    sourced = db.scalars(
        select(Fact).where(Fact.status == "approved", Fact.source.startswith("https://")).order_by(Fact.id.desc())
    )
    return Kitchen(
        can_review=is_head_taster(user), facts_in_use=len(knowledge.current().triples),
        waiting=[out(f) for f in waiting], sourced=[out(f) for f in sourced],
    )  # fmt: skip


@router.get("/work")
def get_work(_: Annotated[User, Depends(head_taster)], db: Db) -> Work:
    facts = knowledge.current()
    explained = {w for subject in db.scalars(select(Fact.subject)) for w in words(subject)}
    asked = db.scalars(select(UnknownWord.word).order_by(UnknownWord.times.desc()))
    return Work(
        unknown_words=[w for w in asked if w not in explained][:20], dishes=dishes(facts),
        allergens=sorted(allergens(facts)), ideas=sorted(facts.ideas),
    )  # fmt: skip


@router.post("/proposals")
def propose(data: Proposals, _: Annotated[User, Depends(head_taster)], db: Db) -> Outcome:
    return add_proposals(db, data)


def add_proposals(db: Session, data: Proposals) -> Outcome:
    """Every fact is checked here again, because an agent wrote it."""
    facts, result = knowledge.current(), Outcome(added=[], refused=[])
    for p in data.facts:
        p.object = p.object.strip().lower()
        p.subject = p.subject.strip().lower() if p.predicate in ABOUT_WORDS else p.subject.strip()
        if p.predicate == "refers_to" and p.subject.isalpha():
            p.subject = "".join(words(p.subject))  # search compares words in this form, without a plural s
        same = select(Fact.status).where(
            Fact.subject == p.subject, Fact.predicate == p.predicate, Fact.object == p.object
        )
        if problem := problem_with(p, facts) or ((status := db.scalar(same)) and f"already {status}"):
            result.refused.append(f"{p.subject} {p.predicate} {p.object}: {problem}")
            continue
        db.add(Fact(**p.model_dump(), status="proposed", added_by="taster"))
        db.flush()  # so a repeat in the same list is noticed
        result.added.append(p)
    for word in data.not_food:
        if row := db.get(UnknownWord, word.strip().lower()):
            db.delete(row)
    db.commit()
    knowledge.reload(db)
    return result


@router.post("/facts/{fact_id}")
def decide(fact_id: int, data: Decision, user: Annotated[User, Depends(head_taster_in_person)], db: Db) -> Kitchen:
    fact = db.get(Fact, fact_id)
    if fact is None or fact.status != "proposed":
        raise Refused("not_found", "That fact isn't waiting for a decision.", 404)
    fact.status = "approved" if data.approve else "rejected"  # a rejected fact is kept, so it can't be proposed again
    db.commit()
    knowledge.reload(db)
    return see_kitchen(user, db)
