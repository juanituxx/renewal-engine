"""The connection to the database, and what every repository shares: its transactions."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from renewals.models import Base


def connect(database_url: str) -> Engine:
    """Connect to the database, and create the tables that are missing.

    Call it once, when the application starts: all the repositories share the engine, and with it
    its connections.

    The address has no default on purpose. The saved statuses are what prevents duplicates, so
    the application must not start with a database that disappears in a crash.
    """
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    return engine


class BaseRepository:
    """Opens the transactions. Each repository only adds its queries."""

    def __init__(self, engine: Engine) -> None:
        # Each `with self._transaction()` saves everything, or nothing if it fails.
        # expire_on_commit=False: a case can still be read once its transaction is closed.
        self._transaction = sessionmaker(engine, expire_on_commit=False).begin
