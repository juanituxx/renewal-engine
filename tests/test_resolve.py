"""Resolve: after a POST with no clear answer, wait, look, and send again only what isn't there."""

from datetime import timedelta
from itertools import pairwise

import pytest

from renewals.enums import RenewalStatus
from renewals.settings import RENEWAL_BATCH_SIZE
from simulation.fake_platform import Call, Crash, Fault


def _methods(calls: list[Call]) -> list[str]:
    return [call.method for call in calls]


# --- Without a clear answer ---


def test_the_contract_was_created_so_it_is_not_sent_again(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_CREATED)

    night.run_until(2)

    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED
    assert night.post_requests() == ["C-1"]
    assert night.tariffs() == ["T-88"]
    assert night.renewal_case(renewal_case_id).renewal_contract_id == "K-9001"
    assert night.renewal_case(renewal_case_id).applied_tariff == "T-88"


def test_nothing_was_created_so_it_is_sent_again(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_NOT_CREATED)

    night.run_until(2)

    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED
    assert night.tariffs() == ["T-88"]
    # Resolve looks and gives the case back. Renew sends it.
    assert [call.method for call in night.platform.calls] == ["POST", "GET", "POST"]
    first, second = night.platform.post_requests
    assert second.started_at - first.ended_at >= timedelta(minutes=2)


def test_timeouts_are_checked_between_batches_not_at_the_end_of_the_night(night):
    contracts = 5 * RENEWAL_BATCH_SIZE
    night.add_cases(contracts)
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_NOT_CREATED)

    night.run_until(2)

    post, look, *_ = [call for call in night.platform.calls if call.customer_id == "C-1"]
    assert look.started_at - post.ended_at < timedelta(minutes=4)
    assert (
        look.started_at < night.post_requests_for(f"C-{contracts}")[0].started_at
    )  # others were still waiting


def test_a_retry_waits_until_every_contract_has_been_sent_once(night):
    night.add_cases(250)
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_NOT_CREATED)

    night.run_until(2)

    assert night.post_requests()[-1] == "C-1"
    assert len(set(night.post_requests()[:-1])) == 250


def test_if_we_cannot_look_we_do_not_send_and_try_again_later(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_NOT_CREATED)
    night.run_until(23, 1)

    night.platform.fail_get_requests_for("C-1")
    night.run_until(23, 10)
    assert night.post_requests() == ["C-1"]
    assert night.status_of(renewal_case_id) is RenewalStatus.UNCERTAIN
    looks = [call.started_at for call in night.platform.calls[1:]]  # after the POST
    assert len(looks) > 1
    assert all(later - look >= timedelta(minutes=2) for look, later in pairwise(looks))

    night.platform.answer_get_requests_again()
    night.run_until(2)
    assert night.post_requests() == ["C-1", "C-1"]
    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED


def test_without_a_clear_answer_nothing_else_is_looked_at_or_sent(night):
    contracts = 3 * RENEWAL_BATCH_SIZE
    night.add_cases(contracts)
    for number in range(1, contracts + 1):
        night.platform.fail_next_post_requests(f"C-{number}", Fault.TIMEOUT_NOT_CREATED)
        night.platform.fail_get_requests_for(f"C-{number}")

    passes = night.run_until(23, 30)

    looked = [one_pass.calls for one_pass in passes if "GET" in _methods(one_pass.calls)]
    assert len(looked) > 1
    assert all(_methods(calls) == ["GET"] for calls in looked)


def test_after_a_clear_answer_the_rest_are_looked_at_together(night):
    night.respond_in(seconds=5)
    night.add_cases(20)
    for number in range(1, 21):
        night.platform.fail_next_post_requests(f"C-{number}", Fault.TIMEOUT_CREATED)

    night.run_until(2)

    first, second, third, *_ = [call for call in night.platform.calls if call.method == "GET"]
    assert second.started_at >= first.ended_at
    assert third.started_at < second.ended_at


def test_it_is_sent_again_until_the_platform_answers(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", *[Fault.TIMEOUT_NOT_CREATED] * 5)

    night.run_until(2)

    assert night.post_requests() == ["C-1"] * 6
    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED
    assert night.tariffs() == ["T-88"]


# --- The end of the night ---


def test_a_timeout_just_before_01_55_is_not_retried(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_NOT_CREATED)
    night.start_at(1, 53)

    night.run_until(2)

    assert night.post_requests() == ["C-1"]
    assert night.status_of(renewal_case_id) is RenewalStatus.UNCERTAIN


def test_01_55_does_not_cut_the_post_in_flight_and_nobody_resends_it(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_CREATED)
    night.start_at(1, 54, 45)

    night.run_until(2)

    [post] = night.platform.post_requests
    assert post.started_at < night.at(1, 55) < post.ended_at
    assert (
        night.status_of(renewal_case_id) is RenewalStatus.UNCERTAIN
    )  # the contract exists; Sync will see it
    assert night.tariffs() == ["T-88"]


# --- After a crash ---


def test_a_crash_with_posts_in_flight_does_not_create_a_duplicate(night):
    night.respond_in(seconds=5)
    renewal_case_ids = night.add_cases(4)
    night.platform.fail_next_post_requests("C-1", Fault.CRASH_AFTER_CREATE)
    with pytest.raises(BaseExceptionGroup) as death:
        night.run_until(2)
    assert death.group_contains(Crash)
    assert {night.status_of(renewal_case_id) for renewal_case_id in renewal_case_ids} == {
        RenewalStatus.SENDING
    }

    night.restart()
    night.run_until(2)

    assert {night.status_of(renewal_case_id) for renewal_case_id in renewal_case_ids} == {
        RenewalStatus.RENEWED
    }
    assert night.post_requests() == [f"C-{n + 1}" for n in range(4)]
