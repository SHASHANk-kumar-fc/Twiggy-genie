from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


# pool_pre_ping reconnects after Neon has put the database to sleep.
engine = create_engine(settings.database_url, pool_pre_ping=True)

if engine.dialect.name == "sqlite":
    # SQLite can't lock one row, so on a laptop each transaction waits its turn.
    @event.listens_for(engine, "connect")
    def _no_automatic_begin(connection, _):
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _lock_on_begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")


SessionLocal = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def transaction() -> Iterator[Session]:
    """Everything inside succeeds together or is undone together."""
    with SessionLocal() as db, db.begin():
        yield db


def get_db() -> Iterator[Session]:
    with transaction() as db:
        yield db
