"""One POST for a renewal case. Saved before it is sent."""

from datetime import datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from renewals.enums import SendOutcome
from renewals.models.base import Base


class SendAttempt(Base):
    """One POST: when it left, and how it ended. The priority queue counts them."""

    __tablename__ = "send_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    renewal_case_id: Mapped[int] = mapped_column(ForeignKey("renewal_cases.id"), index=True)
    started_at: Mapped[datetime]
    outcome: Mapped[SendOutcome | None]  # empty while in flight, or if a crash interrupted it
