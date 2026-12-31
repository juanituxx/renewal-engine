"""A case that is ready to renew, and the loop that repeats the worker's pass."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from renewals.business_time import Deadlines
from renewals.enums import RenewalStatus
from renewals.models import RenewalCase
from renewals.worker import Worker
from simulation.fake_clock import FakeClock
from simulation.fake_platform import Call, FakePlatform

ONE_MINUTE = timedelta(minutes=1)


def approved_case(
    customer_id: str, source_contract_id: str, source_contract_end_date: date, tariff: str
) -> RenewalCase:
    """A case as Pricing would leave it: the steps before Renew are not built."""
    return RenewalCase(
        customer_id=customer_id,
        source_contract_id=source_contract_id,
        source_contract_end_date=source_contract_end_date,
        renewal_business_date=Deadlines(source_contract_end_date).renewal_business_date,
        approved_tariff=tariff,
        status=RenewalStatus.APPROVED,
    )


@dataclass
class Pass:
    """One pass of the worker that had something to do, and the calls it made."""

    started_at: datetime
    ended_at: datetime
    calls: list[Call]


async def run_until(
    end: datetime, clock: FakeClock, platform: FakePlatform, worker: Worker
) -> list[Pass]:
    """Repeat the pass until `end`, with a pause of a minute if Renew had no batch."""
    passes = []
    while clock() < end:
        started_at, calls_before = clock(), len(platform.calls)
        busy = await worker.run_pass()
        if len(platform.calls) > calls_before:
            passes.append(Pass(started_at, clock(), platform.calls[calls_before:]))
        if not busy and clock() < end:
            await asyncio.sleep(min(ONE_MINUTE, end - clock()).total_seconds())
    return passes
