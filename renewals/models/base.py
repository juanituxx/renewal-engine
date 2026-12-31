"""The base class of the tables, and how instants are stored."""

from datetime import UTC, datetime

from sqlalchemy import DateTime, TypeDecorator
from sqlalchemy.orm import DeclarativeBase


class UtcDateTime(TypeDecorator):
    """An instant, stored in UTC.

    SQLite drops the time zone, so 23:00 in Madrid would come back as just 23:00. We convert to
    UTC on saving and put the zone back on reading.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        """On saving: to UTC, without the zone."""
        return value and value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        """On reading: put the zone back."""
        return value and value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    """Every table inherits from it. Any `datetime` column is stored as a `UtcDateTime`."""

    type_annotation_map = {datetime: UtcDateTime}
