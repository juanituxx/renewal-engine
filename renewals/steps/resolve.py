"""Step 4. Resolve: find out what happened to the POSTs that timed out.

It never sends. If the contract isn't there, the case goes back to APPROVED and Renew sends it
again, as many times as needed until 01:55. What is still uncertain then is left for Sync.
"""

from renewals import clock
from renewals.business_time import business_date
from renewals.decisions import decide_uncertain
from renewals.platform.api import PlatformError
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository
from renewals.settings import WAIT_BEFORE_CHECKING


async def resolve(
    renewal_case_repository: RenewalCaseRepository,
    platform_client: PlatformClient,
) -> None:
    """Look at every uncertain case that is due, one at a time, and move it on."""
    renewal_night = business_date(clock.now())
    for renewal_case in renewal_case_repository.get_uncertain_cases_due(renewal_night, clock.now()):
        if not renewal_case.can_be_sent(clock.now()):
            return  # it is 01:55: no retry can go out any more
        try:
            customer_contracts = await platform_client.get_customer_contracts(
                renewal_case.customer_id
            )
        except PlatformError:
            renewal_case.next_check_at = clock.now() + WAIT_BEFORE_CHECKING
            renewal_case_repository.save(renewal_case)
            continue

        renewal_case.remember_renewal_contract(customer_contracts)
        renewal_case.move_to(decide_uncertain(renewal_case, customer_contracts))
        renewal_case_repository.save(renewal_case)
