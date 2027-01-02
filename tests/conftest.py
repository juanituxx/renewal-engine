"""A renewal night to test on. The clock is fake, but the renewal tasks really do overlap.

Every test uses approved contracts ending on 31 March 2027, so their renewal night is
28 February.
"""

from datetime import date, datetime, time, timedelta

import pytest

from renewals.business_time import madrid
from renewals.enums import RenewalStatus
from renewals.models import RenewalCase
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository, connect_to_database
from renewals.worker import Worker
from simulation import fake_clock
from simulation.fake_platform import Call, FakePlatform
from simulation.renewal_night import Pass, approved_case, run_until

SOURCE_CONTRACT_END = date(2027, 3, 31)


class RenewalNight:
    """Starts at 22:55 with nothing to renew."""

    def __init__(self, database: str) -> None:
        self.database_url = f"sqlite:///{database}"
        self.clock = fake_clock.FakeClock(self.at(22, 55))
        self.platform = FakePlatform(self.clock)
        self.database_engine = connect_to_database(self.database_url)
        self.renewal_case_repository = RenewalCaseRepository(self.database_engine)

    @staticmethod
    def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
        day = date(2027, 2, 28) if hour > 12 else date(2027, 3, 1)
        return madrid(day, time(hour, minute, second))

    # --- Setting up ---

    def add_case(self, customer: str = "C-1") -> int:
        self.platform.add_source_contract(customer, f"K-{customer}", SOURCE_CONTRACT_END)
        renewal_case = approved_case(customer, f"K-{customer}", SOURCE_CONTRACT_END, "T-88")
        self.renewal_case_repository.save(renewal_case)
        return renewal_case.id

    def add_cases(self, how_many: int) -> list[int]:
        return [self.add_case(f"C-{number}") for number in range(1, how_many + 1)]

    def respond_in(self, seconds: float) -> None:
        """Make every call to the Platform take this long."""
        self.platform = FakePlatform(self.clock, timedelta(seconds=seconds))

    def start_at(self, hour: int, minute: int, second: int = 0) -> None:
        self.clock.advance(self.at(hour, minute, second) - self.clock())

    # --- Running ---

    def run_until(self, hour: int, minute: int = 0) -> list[Pass]:
        worker = Worker(self.renewal_case_repository, PlatformClient(self.platform))
        night = run_until(self.at(hour, minute), self.clock, self.platform, worker)
        return fake_clock.run(self.clock, night)

    def restart(self) -> None:
        """The application starts again. Only the database survives."""
        self.database_engine.dispose()
        self.database_engine = connect_to_database(self.database_url)
        self.renewal_case_repository = RenewalCaseRepository(self.database_engine)

    # --- Looking at the result ---

    def renewal_case(self, renewal_case_id: int) -> RenewalCase:
        return self.renewal_case_repository.get_by_id(renewal_case_id)

    def status_of(self, renewal_case_id: int) -> RenewalStatus:
        return self.renewal_case(renewal_case_id).status

    def post_requests(self) -> list[str]:
        """The customer of each POST request, in order."""
        return [call.customer_id for call in self.platform.post_requests]

    def post_requests_for(self, customer: str) -> list[Call]:
        """Every POST request for this customer, with its times and its answer."""
        return [call for call in self.platform.post_requests if call.customer_id == customer]

    def tariffs(self, customer: str = "C-1") -> list[str]:
        """The renewals that really exist on the Platform, even if GET doesn't show them yet."""
        return [
            contract.tariff_id
            for contract in self.platform.follow_ons(customer, SOURCE_CONTRACT_END)
        ]


@pytest.fixture
def night(tmp_path):
    night = RenewalNight(str(tmp_path / "renewals.db"))
    yield night
    night.database_engine.dispose()
