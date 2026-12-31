"""Business dates and deadlines. The only module that knows about local time.

Every instant returned here is in UTC, so the sums stay correct when the clocks change.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")

RENEWAL_STARTS = time(23, 0)
# The Platform's job might not see a contract until a minute and a half after its POST: 30 seconds
# of timeout and a minute to appear. The rest of the five minutes is margin.
SUBMISSION_DEADLINE = time(1, 55)
PLATFORM_DEFAULT_AT = time(2, 0)


def madrid(day: date, at: time) -> datetime:
    """That hour of that day in Madrid, as an instant in UTC."""
    return datetime.combine(day, at, MADRID).astimezone(UTC)


def business_date(now: datetime) -> date:
    """The date changes at 02:00, with the Platform's job, so a renewal night is one date."""
    local = now.astimezone(MADRID)
    if local.time() < PLATFORM_DEFAULT_AT:
        return local.date() - timedelta(days=1)
    return local.date()


@dataclass(frozen=True)
class Deadlines:
    """Every date that matters for one renewal, derived from the end of the source contract.

    D is the last day of the source contract. D-30 is 30 days before, and D+1 the day after.
    """

    source_contract_end_date: date

    @property
    def renewal_business_date(self) -> date:
        """D-31: the business date of its renewal night, our only chance to renew."""
        return self.source_contract_end_date - timedelta(days=31)

    @property
    def renewal_contract_start_date(self) -> date:
        """D+1: the day after the source contract ends."""
        return self.source_contract_end_date + timedelta(days=1)

    @property
    def renewal_starts_at(self) -> datetime:
        """23:00 on D-31: Renew starts."""
        return madrid(self.renewal_business_date, RENEWAL_STARTS)

    @property
    def submission_deadline(self) -> datetime:
        """01:55 on D-30: from here on no POST leaves, and Pricing can't approve."""
        return madrid(self._next_morning, SUBMISSION_DEADLINE)

    @property
    def platform_default_at(self) -> datetime:
        """02:00 on D-30: the Platform applies its default tariff."""
        return madrid(self._next_morning, PLATFORM_DEFAULT_AT)

    @property
    def _next_morning(self) -> date:
        """D-30: the same renewal night, but already past midnight."""
        return self.renewal_business_date + timedelta(days=1)
