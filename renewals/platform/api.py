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
    """A 408, any 5xx, or nothing before we hang up. A POST may have created the contract."""


class Rejected(PlatformError):
    """Any other 4xx. The Platform refused the request, so nothing was created."""


class Throttled(PlatformError):
    """429. The gateway refused the request, so it never reached the Platform."""