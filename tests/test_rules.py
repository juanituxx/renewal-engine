"""The rules that are easier to see on their own than on a whole renewal night."""

from datetime import date, time

import pytest
from sqlalchemy.orm.exc import StaleDataError

from renewals.business_time import Deadlines, business_date, madrid
from renewals.models import RenewalCase, SendAttempt, UnexpectedStatus
from renewals.repositories import RenewalCaseRepository, connect_to_database
from renewals.settings import renewal_batch_size_for, renewal_tasks_for
from simulation.renewal_night import approved_case

SOURCE_CONTRACT_END, RENEWAL_CONTRACT_START = date(2027, 3, 31), date(2027, 4, 1)
FEB_28, MAR_1 = date(2027, 2, 28), date(2027, 3, 1)
MIDNIGHT = madrid(MAR_1, time(0, 0))


@pytest.fixture
def renewal_case_repository():
    database_engine = connect_to_database("sqlite://")  # SQLite, in memory
    yield RenewalCaseRepository(database_engine)
    database_engine.dispose()


@pytest.fixture
def renewal_case(renewal_case_repository) -> RenewalCase:
    renewal_case = approved_case("C-1", "K-1", SOURCE_CONTRACT_END, "T-88")
    renewal_case_repository.save(renewal_case)
    return renewal_case_repository.get_by_id(renewal_case.id)


def test_a_case_cannot_be_sent_twice(renewal_case):
    renewal_case.start_sending(MIDNIGHT)

    with pytest.raises(UnexpectedStatus):
        renewal_case.start_sending(MIDNIGHT)


def test_the_contracts_sent_fewer_times_go_first(renewal_case_repository):
    for times_sent in (2, 0, 1):
        renewal_case = approved_case(
            f"C-{times_sent}", f"K-{times_sent}", SOURCE_CONTRACT_END, "T-88"
        )
        renewal_case.send_attempts = [SendAttempt(started_at=MIDNIGHT) for _ in range(times_sent)]
        renewal_case_repository.save(renewal_case)

    batch = renewal_case_repository.get_next_renewal_batch(FEB_28, MIDNIGHT, size=2)
    assert [renewal_case.customer_id for renewal_case in batch] == ["C-0", "C-1"]


def test_an_old_copy_cannot_overwrite_a_newer_one(renewal_case_repository, renewal_case):
    old_copy = renewal_case_repository.get_by_id(renewal_case.id)
    renewal_case.start_sending(MIDNIGHT)
    renewal_case_repository.save(renewal_case)

    old_copy.start_sending(MIDNIGHT)
    with pytest.raises(StaleDataError):
        renewal_case_repository.save(old_copy)


def test_the_tasks_and_the_batch_follow_the_rate_limit():
    sizes = [(renewal_tasks_for(limit), renewal_batch_size_for(limit)) for limit in (1, 2, 4)]

    assert sizes == [(2, 50), (4, 100), (8, 200)]


def test_the_renewal_night_of_a_contract_ending_on_31_march():
    deadlines = Deadlines(SOURCE_CONTRACT_END)

    assert deadlines.renewal_business_date == FEB_28
    assert deadlines.renewal_starts_at == madrid(FEB_28, time(23, 0))
    assert deadlines.submission_deadline == madrid(MAR_1, time(1, 55))
    assert deadlines.platform_default_at == madrid(MAR_1, time(2, 0))
    assert deadlines.renewal_contract_start_date == RENEWAL_CONTRACT_START
    assert business_date(MIDNIGHT) == FEB_28  # past midnight, still the same night
    assert business_date(deadlines.platform_default_at) == MAR_1  # at 02:00, the next one
