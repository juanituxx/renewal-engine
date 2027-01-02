"""The only way to the Platform: keeps to the rate limit and never waits for ever."""

import asyncio
from collections.abc import Awaitable
from datetime import date
from typing import TypeVar

from renewals.platform.api import Contract, NoClearAnswer, Platform
from renewals.platform.rate_limit import RateLimiter
from renewals.settings import ANSWER_TIMEOUT, REQUESTS_PER_SECOND

T = TypeVar("T")


class PlatformClient:
    """Adds the rate limit and the timeout to the calls.

    Create only one: every call has to share the same limit.
    """

    def __init__(
        self, platform: Platform, requests_per_second: float = REQUESTS_PER_SECOND
    ) -> None:
        self._platform = platform
        self._rate_limiter = RateLimiter(requests_per_second)

    async def wait_turn(self) -> None:
        """Wait until the rate limit allows one more request."""
        await self._rate_limiter.wait_turn()

    async def get_customer_contracts(self, customer_id: str) -> list[Contract]:
        """Wait for our turn, and ask for every contract of the customer."""
        await self.wait_turn()
        return await _answer(self._platform.get_customer_contracts(customer_id))

    async def create_contract(self, customer_id: str, tariff_id: str, starts_on: date) -> str:
        """Call wait_turn() first: the deadline has to be checked between the two."""
        return await _answer(self._platform.create_contract(customer_id, tariff_id, starts_on))


async def _answer(call: Awaitable[T]) -> T:
    """Wait for the answer, but not for more than ANSWER_TIMEOUT.

    After that we hang up and raise `NoClearAnswer`, as after a 408 or a 5xx: the call may have
    worked.
    """
    try:
        async with asyncio.timeout(ANSWER_TIMEOUT.total_seconds()):
            return await call
    except TimeoutError as error:
        raise NoClearAnswer("nothing in time") from error
