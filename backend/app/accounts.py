"""Sign up, log in and tokens."""

import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Cart, Token, User, now
from .rules import Refused
from .schemas import EvalProfile, Profile, Signup, TokenOut

hasher = PasswordHasher()
DUMMY_HASH = hasher.hash("nobody has this password")


def sha256(secret: str) -> str:
    """Fast hashing is fine here because the secrets are long and random, unlike passwords."""
    return hashlib.sha256(secret.encode()).hexdigest()


def create_user(db: Session, profile: Profile, email: str | None = None, password: str | None = None) -> User:
    user = User(
        email=email.lower() if email else None,
        password_hash=hasher.hash(password) if password else None,
        **profile.model_dump(),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Refused("email_taken", "An account with this email already exists.") from None
    db.add(Cart(user_id=user.id, avoid_allergens=[]))
    return user


def sign_up(db: Session, data: Signup) -> User:
    return create_user(db, data.profile, data.email, data.password)


def log_in(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    try:
        # Always check some hash, so response time does not reveal which emails exist.
        hasher.verify(user.password_hash if user else DUMMY_HASH, password)
    except VerifyMismatchError:
        user = None
    if user is None:
        raise Refused("bad_login", "Wrong email or password.", 401)
    return user


def create_eval_user(db: Session, data: EvalProfile) -> User:
    return create_user(db, Profile(**data.model_dump(), name="Eval user", address=f"12 Test Street, {data.city}"))


def issue_token(db: Session, user: User, kind: str, days: int) -> TokenOut:
    prefix = "twg_" if kind == "mcp" else "ses_"
    token = prefix + secrets.token_urlsafe(32)
    expires_at = now() + timedelta(days=days)
    db.add(Token(token_hash=sha256(token), user_id=user.id, kind=kind, expires_at=expires_at))
    db.commit()
    return TokenOut(token=token, expires_at=expires_at)


def find_token(db: Session, token: str, kind: str) -> Token | None:
    row = db.get(Token, sha256(token))
    return row if row and row.kind == kind and row.expires_at > now() else None


def revoke_token(db: Session, token: str) -> None:
    db.execute(delete(Token).where(Token.token_hash == sha256(token)))
    db.commit()


def revoke_mcp_tokens(db: Session, user: User) -> None:
    db.execute(delete(Token).where(Token.user_id == user.id, Token.kind == "mcp"))
    db.commit()


# One server process, so counting in memory is enough.
_hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(key: str, per_minute: int) -> None:
    hits, t = _hits[key], time.monotonic()
    while hits and hits[0] < t - 60:
        hits.popleft()
    if len(hits) >= per_minute:
        raise Refused("too_many_requests", "Too many attempts. Wait a minute and try again.", 429)
    hits.append(t)
