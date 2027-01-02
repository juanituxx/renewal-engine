"""Step 4. Resolve: find out what happened to the POSTs that got no clear answer.

It never sends. If the contract isn't there, the case goes back to APPROVED and Renew sends it
again, as many times as needed until 01:55. What is still uncertain then is left for Sync.

It looks at one case first. If the answer is clear, it looks at the rest, with one task for each.
If it isn't, nothing else is looked at or sent in this pass.
"""

import asyncio

from renewals import clock
from renewals.business_time import business_date
from renewals.decisions import decide_uncertain
from renewals.models import RenewalCase
from renewals.platform.api import NoClearAnswer, PlatformError
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository
from renewals.settings import WAIT_BEFORE_CHECKING


async def resolve(
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
) -> bool:
    """Look at every uncertain case that is due, and move it on.

    Returns False if the first one got no clear answer, so that Renew doesn't send in this pass.
    """
    now = clock.now()
    uncertain_cases = [
        renewal_case
        for renewal_case in renewal_case_repository.get_uncertain_cases_due(business_date(now), now)
        if renewal_case.can_be_sent(now)  # from 01:55 on, none
    ]
    if not uncertain_cases:
        return True

    first, *rest = uncertain_cases
    if not await _look(first, renewal_case_repository, platform_client):
        return False
    async with asyncio.TaskGroup() as group:
        for renewal_case in rest:
            group.create_task(_look(renewal_case, renewal_case_repository, platform_client))
    return True


async def _look(
    renewal_case: RenewalCase,
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
) -> bool:
    """Look for the contract, and move the case on. Returns False if there was no clear answer."""
    try:
        customer_contracts = await platform_client.get_customer_contracts(renewal_case.customer_id)
    except PlatformError as error:
        renewal_case.next_check_at = clock.now() + WAIT_BEFORE_CHECKING
        renewal_case_repository.save(renewal_case)
        return not isinstance(error, NoClearAnswer)  # a 429 doesn't mean that the Platform is down

    renewal_case.remember_renewal_contract(customer_contracts)
    renewal_case.move_to(decide_uncertain(renewal_case, customer_contracts))
    renewal_case_repository.save(renewal_case)
    return True
