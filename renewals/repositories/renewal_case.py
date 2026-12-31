"""Finds the cases each step needs, and saves them. The rules are in the data models."""

from datetime import date, datetime

from sqlalchemy import Select, func, or_, select

from renewals.enums import RenewalStatus
from renewals.models import RenewalCase, SendAttempt
from renewals.repositories.base import BaseRepository


class RenewalCaseRepository(BaseRepository):
    """Every query about renewal cases.

    The cases it returns are plain objects in memory: a change is only stored by `save()`.
    """

    def save(self, renewal_case: RenewalCase) -> None:
        """Save the case with its send attempts: all of it, or nothing.

        Raises `StaleDataError` if somebody else has saved the case since we read it.
        """
        with self._transaction() as session:
            session.add(renewal_case)

    def get_by_id(self, renewal_case_id: int) -> RenewalCase:
        """One case, as it is in the database."""
        with self._transaction() as session:
            return session.get_one(RenewalCase, renewal_case_id)

    def get_all(self) -> list[RenewalCase]:
        """Every case, in the order they were created."""
        return self._find(select(RenewalCase))

    # --- The cases each step needs ---

    def get_sending_cases(self) -> list[RenewalCase]:
        """For Recover."""
        return self._find(select(RenewalCase).where(RenewalCase.status == RenewalStatus.SENDING))

    def get_uncertain_cases_due(self, renewal_night: date, now: datetime) -> list[RenewalCase]:
        """For Resolve: the uncertain cases of this renewal night that have waited enough."""
        return self._find(
            select(RenewalCase).where(
                RenewalCase.status == RenewalStatus.UNCERTAIN,
                RenewalCase.renewal_business_date == renewal_night,
                RenewalCase.next_check_at <= now,
            )
        )

    def get_next_renewal_batch(
        self, renewal_night: date, now: datetime, size: int
    ) -> list[RenewalCase]:
        """For Renew: the next approved cases of this renewal night. This is the priority queue.

        The ones sent fewer times go first, so a retry never takes the place of a first POST.
        """
        times_sent = (
            select(func.count())
            .where(SendAttempt.renewal_case_id == RenewalCase.id)
            .correlate(RenewalCase)
            .scalar_subquery()
        )
        return self._find(
            select(RenewalCase)
            .where(
                RenewalCase.status == RenewalStatus.APPROVED,
                RenewalCase.renewal_business_date == renewal_night,
                or_(RenewalCase.next_check_at.is_(None), RenewalCase.next_check_at <= now),
            )
            .order_by(times_sent)
            .limit(size)
        )

    def _find(self, query: Select[tuple[RenewalCase]]) -> list[RenewalCase]:
        """Run the query. Between cases with the same priority, the oldest goes first."""
        with self._transaction() as session:
            return list(session.scalars(query.order_by(RenewalCase.id)))
