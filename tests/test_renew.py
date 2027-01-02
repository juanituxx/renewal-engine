"""Renew: send once and save the result, with one task for each contract of the batch.

The batch size comes from settings.py, so these tests still hold if the rate limit changes.
"""

from collections import Counter
from datetime import timedelta

from renewals.enums import RenewalStatus, RenewalStatusReason, SendOutcome
from renewals.settings import RENEWAL_BATCH_SIZE, REQUESTS_PER_SECOND
from simulation.fake_platform import Fault

# --- What each answer to the POST means ---


def test_201_the_contract_is_renewed_and_its_id_saved(night):
    renewal_case_id = night.add_case()

    night.run_until(2)

    assert [call.method for call in night.platform.calls] == ["POST"]  # one call, no GET
    assert night.tariffs() == ["T-88"]
    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED
    assert night.renewal_case(renewal_case_id).renewal_contract_id == "K-9001"
    assert night.renewal_case(renewal_case_id).applied_tariff == "T-88"


def test_timeout_the_case_is_left_for_resolve_in_two_minutes(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_CREATED)

    night.run_until(23, 1)

    lost = night.platform.post_requests[0]
    assert night.status_of(renewal_case_id) is RenewalStatus.UNCERTAIN
    assert night.renewal_case(renewal_case_id).next_check_at == lost.ended_at + timedelta(minutes=2)


def test_no_answer_at_all_we_hang_up_after_35_seconds(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.NEVER_ANSWERS)

    night.run_until(23, 1)

    lost = night.platform.post_requests[0]
    assert lost.ended_at - lost.started_at == timedelta(seconds=35)
    assert night.status_of(renewal_case_id) is RenewalStatus.UNCERTAIN


def test_5xx_the_contract_may_exist_so_resolve_looks_before_sending_again(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.ERROR_500)

    night.run_until(2)

    assert [call.method for call in night.platform.calls] == ["POST", "GET"]  # it was there
    assert night.status_of(renewal_case_id) is RenewalStatus.RENEWED


def test_4xx_goes_to_a_person_and_is_not_repeated(night):
    renewal_case_id = night.add_case()
    night.platform.fail_next_post_requests("C-1", Fault.REJECTED)

    night.run_until(2)

    assert night.post_requests() == ["C-1"]
    assert night.status_of(renewal_case_id) is RenewalStatus.MANUAL_REVIEW
    assert night.renewal_case(renewal_case_id).status_reason is RenewalStatusReason.POST_REJECTED


def test_429_created_nothing_so_it_goes_straight_back_to_the_queue(night):
    renewal_case_id, *_ = night.add_cases(20)
    night.platform.fail_next_post_requests("C-1", Fault.THROTTLED)

    first_pass, *_ = night.run_until(2)

    assert len(first_pass.calls) == 20  # the rest of the batch goes on
    outcomes = [attempt.outcome for attempt in night.renewal_case(renewal_case_id).send_attempts]
    assert outcomes == [SendOutcome.THROTTLED, SendOutcome.CREATED]
    first, second = night.post_requests_for("C-1")
    assert second.started_at - first.ended_at < timedelta(seconds=15)  # in the next batch


# --- The renewal batch ---


def test_each_pass_renews_the_next_batch_until_none_is_left(night):
    night.add_cases(2 * RENEWAL_BATCH_SIZE + 20)

    passes = night.run_until(2)

    sizes = [sum(call.method == "POST" for call in one.calls) for one in passes]
    assert sizes == [RENEWAL_BATCH_SIZE, RENEWAL_BATCH_SIZE, 20]


def test_a_batch_only_ends_when_all_its_posts_have(night):
    """So between two batches nothing is in flight, and SENDING can only mean a crash."""
    night.add_cases(RENEWAL_BATCH_SIZE + 1)
    last_of_the_batch = f"C-{RENEWAL_BATCH_SIZE}"
    night.platform.fail_next_post_requests(last_of_the_batch, Fault.TIMEOUT_CREATED)

    first, second, *_ = night.run_until(2)

    lost = night.post_requests_for(last_of_the_batch)[0]
    assert first.ended_at >= lost.ended_at
    assert second.started_at >= first.ended_at


# --- The renewal tasks ---


def test_each_contract_goes_to_only_one_task(night):
    night.respond_in(seconds=3)
    renewal_case_ids = night.add_cases(70)

    night.run_until(2)

    assert Counter(night.post_requests()) == Counter(f"C-{n}" for n in range(1, 71))
    assert {night.status_of(renewal_case_id) for renewal_case_id in renewal_case_ids} == {
        RenewalStatus.RENEWED
    }


def test_a_timeout_only_holds_up_its_own_task(night):
    night.add_cases(RENEWAL_BATCH_SIZE)
    night.platform.fail_next_post_requests("C-1", Fault.TIMEOUT_CREATED)

    first_pass = night.run_until(2)[0]

    lost, *others = (call for call in first_pass.calls if call.method == "POST")
    assert len(others) == RENEWAL_BATCH_SIZE - 1  # the rest of the batch was still sent
    halfway = others[len(others) // 2]
    assert halfway.started_at < lost.ended_at  # most of it while C-1 was waiting


def test_all_tasks_together_stay_within_the_rate_limit(night):
    night.add_cases(40)

    night.run_until(2)

    starts = [call.started_at for call in night.platform.calls]
    assert len(starts) == 40
    gaps = [later - earlier for earlier, later in zip(starts, starts[1:], strict=False)]
    assert min(gaps) >= timedelta(seconds=1 / REQUESTS_PER_SECOND - 0.02)  # timer precision


# --- Only between 23:00 and 01:55 ---


def test_nothing_is_sent_before_23_00(night):
    night.add_case()

    night.run_until(23)

    assert night.platform.calls == []


def test_the_deadline_is_checked_before_every_post_not_once_per_batch(night):
    renewal_case_ids = night.add_cases(RENEWAL_BATCH_SIZE)
    night.start_at(1, 54, 59)

    night.run_until(2)

    # The batch starts in time, but only the POSTs of that last second can leave.
    assert len(night.post_requests()) == REQUESTS_PER_SECOND
    assert night.status_of(renewal_case_ids[-1]) is RenewalStatus.APPROVED
