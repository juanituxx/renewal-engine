"""Step 1. Recover: pick up the POSTs that a crash interrupted."""

from renewals import clock
from renewals.repositories import RenewalCaseRepository
from renewals.settings import WAIT_BEFORE_CHECKING


def recover(renewal_case_repository: RenewalCaseRepository) -> None:
    """Mark as uncertain every case that is still SENDING when a pass starts.

    Renew waits for all its tasks before it returns, so only a crash can leave one like that.
    """
    for renewal_case in renewal_case_repository.get_sending_cases():
        renewal_case.mark_uncertain(check_at=clock.now() + WAIT_BEFORE_CHECKING)
        renewal_case_repository.save(renewal_case)
