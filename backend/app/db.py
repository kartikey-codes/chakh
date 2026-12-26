"""Database connection."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

# pool_pre_ping matters on Neon: the database sleeps and drops idle connections.
# Prepared statements are off on Postgres because poolers such as Neon's may switch connections between transactions.
is_postgres = settings.sqlalchemy_url.startswith("postgresql")
engine = create_engine(
    settings.sqlalchemy_url, pool_pre_ping=True, connect_args={"prepare_threshold": None} if is_postgres else {}
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db
