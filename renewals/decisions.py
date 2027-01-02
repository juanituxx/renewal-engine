"""What to do with a case, given the contracts the Platform shows for its customer.

It assumes that only we create renewals before 02:00, and that a contract that isn't visible a
minute after a timeout or a 5xx was never created. docs/ALTERNATIVES.md says what changes otherwise.
"""

from renewals.enums import RenewalStatus
from renewals.models import RenewalCase
from renewals.platform.api import Contract


def decide_uncertain(
    renewal_case: RenewalCase, customer_contracts: list[Contract]
) -> RenewalStatus:
    """The status Resolve gives to an uncertain case, once its contract would be visible.

    APPROVED means that the contract isn't there, so Renew can send it again.
    """
    if renewal_case.renewal_contract_exists(customer_contracts):
        return RenewalStatus.RENEWED
    return RenewalStatus.APPROVED
