"""What we need from the Platform, and the ways a call can fail."""

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class Contract:
    """One contract, as a GET shows it."""

    contract_id: str
    customer_id: str
    tariff_id: str
    starts_on: date
    ends_on: date


class PlatformError(Exception):
    """A call that did not succeed."""


class NoClearAnswer(PlatformError):
    """Timeout, dropped connection or 5xx. A POST may still have worked."""


class Rejected(PlatformError):
    """4xx, except 429. The Platform refused the request, so nothing was created."""


class Throttled(PlatformError):
    """429. The Platform did not process the request."""


class Platform(Protocol):
    """The two calls that we use. The HTTP client that would implement them is not built."""

    async def get_customer_contracts(self, customer_id: str) -> list[Contract]:
        """GET /contracts?customer_id=…: every contract of the customer."""
        ...

    async def create_contract(self, customer_id: str, tariff_id: str, starts_on: date) -> str:
        """POST /contracts: returns the ID of the new contract. Twice, it creates two."""
        ...
