"""What every repository shares: the connection to the database and its transactions."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from renewals.models import Base


class BaseRepository:
    """Connects to the database and creates the tables that are missing.

    The address has no default on purpose. The saved statuses are what prevents duplicates, so
    the application must not start with a database that disappears in a crash.
    """

    def __init__(self, database_url: str) -> None:
        self._engine = create_engine(database_url)
        Base.metadata.create_all(self._engine)
        # Each `with self._transaction()` saves everything, or nothing if it fails.
        # expire_on_commit=False: a case can still be read once its transaction is closed.
        self._transaction = sessionmaker(self._engine, expire_on_commit=False).begin

    def close(self) -> None:
        """Close the connections to the database."""
        self._engine.dispose()
