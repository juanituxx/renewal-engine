"""Step 5. Renew: create each approved contract once. The only step that sends a POST.

It doesn't look at the customer first, because that would double the calls. If there is any doubt
about a contract, its case is not APPROVED, so it isn't here.

    renewal night   every contract due tonight, up to 4,000
    renewal batch   the next 100, one batch per pass
    renewal tasks   4, sharing the batch: each takes the next contract as soon as it is free

A POST with no clear answer is left UNCERTAIN, and Resolve finds out what happened to it.
"""

import asyncio
from collections import deque

from renewals import clock
from renewals.business_time import business_date
from renewals.models import RenewalCase
from renewals.platform.api import NoClearAnswer, Rejected, Throttled
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository
from renewals.settings import WAIT_AFTER_429, WAIT_BEFORE_CHECKING


async def renew(
    renewal_case_repository: RenewalCaseRepository,
    platform: PlatformClient,
    renewal_tasks: int,
    renewal_batch_size: int,
) -> bool:
    """Renew the next batch of tonight. Returns False if there was none.

    It only returns when all the tasks have finished: Recover depends on it.
    """
    renewal_night = business_date(clock.now())
    renewal_batch = deque(
        renewal_case_repository.get_next_renewal_batch(
            renewal_night, clock.now(), renewal_batch_size
        )
    )
    size = len(renewal_batch)
    async with asyncio.TaskGroup() as group:
        for number in range(1, renewal_tasks + 1):
            group.create_task(
                _renewal_task(renewal_batch, renewal_case_repository, platform),
                name=f"task {number}",
            )
    return len(renewal_batch) < size


async def _renewal_task(
    renewal_batch: deque[RenewalCase],
    renewal_case_repository: RenewalCaseRepository,
    platform: PlatformClient,
) -> None:
    """Take the next case of the batch as soon as the last one is done."""
    while renewal_batch and renewal_batch[0].can_be_sent(clock.now()):
        renewal_case = renewal_batch.popleft()
        await platform.wait_turn()
        if not renewal_case.can_be_sent(clock.now()):
            return  # it was 01:55 while we waited for our turn
        try:
            await _send(renewal_case, renewal_case_repository, platform)
        except Throttled:
            renewal_batch.clear()  # nobody starts another; the rest wait for a later pass


async def _send(
    renewal_case: RenewalCase,
    renewal_case_repository: RenewalCaseRepository,
    platform: PlatformClient,
) -> None:
    """Save the case as SENDING, send its POST and save how it ended.

    If we crash in between, it is still SENDING, and Recover knows that the contract may exist.
    """
    renewal_case.start_sending(clock.now())
    renewal_case_repository.save(renewal_case)
    try:
        renewal_contract_id = await platform.create_contract(
            renewal_case.customer_id,
            renewal_case.approved_tariff,
            renewal_case.deadlines.renewal_contract_start_date,
        )
    except NoClearAnswer:
        renewal_case.mark_uncertain(check_at=clock.now() + WAIT_BEFORE_CHECKING)
    except Rejected:
        renewal_case.mark_rejected()
    except Throttled:
        renewal_case.mark_throttled(retry_at=clock.now() + WAIT_AFTER_429)
        renewal_case_repository.save(renewal_case)
        raise
    else:
        renewal_case.mark_renewed(renewal_contract_id)
    renewal_case_repository.save(renewal_case)
