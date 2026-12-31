"""The worker: one pass of the eight steps.

The steps never call each other: they share the status of each case. The start-up of the
application and the loop that repeats the pass are not built. simulate.py has its own.
"""

from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository
from renewals.settings import RENEWAL_BATCH_SIZE, RENEWAL_TASKS
from renewals.steps.close import close
from renewals.steps.discovery import discover
from renewals.steps.notify import notify
from renewals.steps.recover import recover
from renewals.steps.renew import renew
from renewals.steps.resolve import resolve
from renewals.steps.sync import sync
from renewals.steps.update_recommendations import update_recommendations


class Worker:
    """Runs the steps, always in the same order."""

    def __init__(
        self,
        renewal_case_repository: RenewalCaseRepository,
        platform: PlatformClient,
        renewal_tasks: int = RENEWAL_TASKS,
        renewal_batch_size: int = RENEWAL_BATCH_SIZE,
    ) -> None:
        self._renewal_case_repository = renewal_case_repository
        self._platform = platform
        self._renewal_tasks = renewal_tasks
        self._renewal_batch_size = renewal_batch_size

    async def run_pass(self) -> bool:
        """One pass. Returns True if Renew had a batch, so the next one can start at once."""
        recover(self._renewal_case_repository)  # 1
        close()  # 2, not built
        update_recommendations()  # 3, not built
        await resolve(self._renewal_case_repository, self._platform)  # 4
        renewed = await renew(  # 5
            self._renewal_case_repository,
            self._platform,
            self._renewal_tasks,
            self._renewal_batch_size,
        )
        await sync()  # 6, not built
        await notify()  # 7, not built
        await discover()  # 8, not built
        return renewed
