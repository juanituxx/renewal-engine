"""Step 5. Renew: create each approved contract once. The only step that sends a POST.

It doesn't look at the customer first, because that would double the calls. If there is any doubt
about a contract, its case is not APPROVED, so it isn't here.

    renewal night   every contract due tonight, up to 4,000
    renewal batch   the next 100. After each batch we stop, so that Resolve can look
    renewal tasks   one for each contract of the batch. The rate limit spaces them out

A POST with no clear answer is left UNCERTAIN, and Resolve finds out what happened to it.
"""

import asyncio

from renewals import clock
from renewals.business_time import business_date
from renewals.models import RenewalCase
from renewals.platform.api import NoClearAnswer, Rejected, Throttled
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository
from renewals.settings import WAIT_BEFORE_CHECKING


async def renew(
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
    renewal_batch_size: int,
) -> bool:
    """Renew the next batch of tonight. Returns False if there was none.

    It only returns when all the tasks have finished: Recover depends on it.
    """
    renewal_night = business_date(clock.now())
    renewal_batch = [
        renewal_case
        for renewal_case in renewal_case_repository.get_next_renewal_batch(
            renewal_night, renewal_batch_size
        )
        if renewal_case.can_be_sent(clock.now())  # from 01:55 on, none
    ]
    async with asyncio.TaskGroup() as group:
        for number, renewal_case in enumerate(renewal_batch, start=1):
            group.create_task(
                _renewal_task(renewal_case, renewal_case_repository, platform_client),
                name=f"task {number}",
            )
    return bool(renewal_batch)


async def _renewal_task(
    renewal_case: RenewalCase,
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
) -> None:
    """Wait for its turn, and send the contract if there is still time."""
    await platform_client.wait_turn()
    if renewal_case.can_be_sent(clock.now()):  # it may be 01:55 by now
        await _send(renewal_case, renewal_case_repository, platform_client)


async def _send(
    renewal_case: RenewalCase,
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
) -> None:
    """Save the case as SENDING, send its POST and save how it ended.

    If we crash in between, it is still SENDING, and Recover knows that the contract may exist.
    """
    renewal_case.start_sending(clock.now())
    renewal_case_repository.save(renewal_case)
    try:
        renewal_contract_id = await platform_client.create_contract(
            renewal_case.customer_id,
            renewal_case.approved_tariff,
            renewal_case.deadlines.renewal_contract_start_date,
        )
    except NoClearAnswer:
        renewal_case.mark_uncertain(check_at=clock.now() + WAIT_BEFORE_CHECKING)
    except Rejected:
        renewal_case.mark_rejected()
    except Throttled:
        renewal_case.mark_throttled()
    else:
        renewal_case.mark_renewed(renewal_contract_id)
    renewal_case_repository.save(renewal_case)
