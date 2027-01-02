"""An in-memory Platform with the behaviour the brief describes.

- The same POST sent twice creates two contracts.
- A new contract takes a minute to appear in GET.
- A POST can time out whether or not the contract was created.
  Giving up after 30 seconds is our assumption.

The simulation ends at 02:00, so the nightly job that applies the default is not here.
It writes down every call, so that we can see what each renewal task was doing.
"""

import asyncio
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import Enum, auto

from renewals.platform.api import Contract, NoClearAnswer, Rejected, Throttled
from simulation.fake_clock import FakeClock

VISIBLE_AFTER = timedelta(minutes=1)
PLATFORM_TIMEOUT = timedelta(seconds=30)
GATEWAY_ANSWER = timedelta(seconds=0.1)  # a 429 comes almost at once
LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


class Fault(Enum):
    """What can go wrong with a POST."""

    TIMEOUT_CREATED = auto()
    TIMEOUT_NOT_CREATED = auto()
    NEVER_ANSWERS = auto()  # creates the contract, then nothing: we have to hang up
    ERROR_500 = auto()  # creates the contract, and then breaks
    ERROR_500_NOT_CREATED = auto()  # breaks before creating it
    CRASH_AFTER_CREATE = auto()
    REJECTED = auto()
    THROTTLED = auto()


class Crash(BaseException):
    """Our process dies. Not an Exception, so no handler can swallow it."""


@dataclass
class Call:
    """One GET or POST, as the Platform saw it."""

    method: str
    customer_id: str
    made_by: str  # the name of the asyncio task: "task 1", "task 2"… are the renewal tasks
    started_at: datetime
    ended_at: datetime | None = None
    answer: str = "timeout"


class FakePlatform:
    """The contracts of every customer, in memory, and the calls that were made.

    It has the two methods of `renewals.platform.api.Platform`, without HTTP. The rest is to
    prepare the contracts, to decide which POSTs go wrong and to look at the result.

    It doesn't enforce the rate limit: it only answers 429 with `Fault.THROTTLED`.
    """

    def __init__(self, clock: FakeClock, response_time: timedelta = timedelta(0)) -> None:
        self._clock = clock
        self._response_time = response_time
        # Each customer's contracts, with the moment they were created.
        self._contracts: dict[str, list[tuple[Contract, datetime]]] = defaultdict(list)
        self._faults: dict[str, list[Fault]] = defaultdict(list)
        self._next_id = 9001
        self._failing_get_requests: set[str] = set()  # the customers whose GET fails
        self._down_until = LONG_AGO
        self.calls: list[Call] = []

    # --- The API ---

    async def get_customer_contracts(self, customer_id: str) -> list[Contract]:
        """The contracts that are visible by now."""
        with self._recorded("GET", customer_id) as call:
            await self._arrive()
            await _wait(self._response_time)
            if customer_id in self._failing_get_requests:
                raise NoClearAnswer("GET timed out")
            visible = [
                contract
                for contract, created_at in self._contracts[customer_id]
                if created_at + VISIBLE_AFTER <= self._clock()
            ]
            call.answer = "contracts: " + (", ".join(c.contract_id for c in visible) or "none")
            return visible

    async def create_contract(self, customer_id: str, tariff_id: str, starts_on: date) -> str:
        """Create a contract, unless the customer's next fault says otherwise."""
        with self._recorded("POST", customer_id) as call:
            await self._arrive()
            contract_id = await self._create(customer_id, tariff_id, starts_on, call)
            call.answer = f"201, {contract_id} created"
            return contract_id

    async def _arrive(self) -> None:
        """While the Platform is down, no call gets an answer."""
        if self._clock() < self._down_until:
            await _time_out()

    async def _create(self, customer_id: str, tariff_id: str, starts_on: date, call: Call) -> str:
        """Follow the customer's next fault, if any. Whether the contract exists afterwards
        depends on which side of `_add` the fault is."""
        faults = self._faults[customer_id]
        fault = faults.pop(0) if faults else None

        if fault is Fault.THROTTLED:
            await _refuse(call)
        if fault is Fault.REJECTED:
            call.answer = "422"
            raise Rejected("422")
        if fault is Fault.TIMEOUT_NOT_CREATED:
            await _time_out()
        if fault is Fault.ERROR_500_NOT_CREATED:
            await self._break(call)

        contract_id = self._add(customer_id, tariff_id, starts_on)

        if fault is Fault.TIMEOUT_CREATED:
            await _time_out()
        if fault is Fault.NEVER_ANSWERS:
            await _wait(timedelta(days=1))
        if fault is Fault.ERROR_500:
            await self._break(call)
        await _wait(self._response_time)
        if fault is Fault.CRASH_AFTER_CREATE:
            raise Crash
        return contract_id

    async def _break(self, call: Call) -> None:
        """Answer with a 500, which doesn't say if the contract was created."""
        await _wait(self._response_time)
        call.answer = "500"
        raise NoClearAnswer("500")

    @contextmanager
    def _recorded(self, method: str, customer_id: str) -> Iterator[Call]:
        """Write down a call: who makes it, when it starts and when it ends, even if it fails."""
        call = Call(method, customer_id, asyncio.current_task().get_name(), self._clock())
        self.calls.append(call)
        try:
            yield call
        finally:
            call.ended_at = self._clock()

    # --- What the tests and the simulation look at ---

    @property
    def post_requests(self) -> list[Call]:
        """Only the POST requests, in order."""
        return [call for call in self.calls if call.method == "POST"]

    # --- Controls for tests and the simulation ---

    def add_source_contract(self, customer_id: str, contract_id: str, ends_on: date) -> None:
        """Give the customer the contract that has to be renewed."""
        contract = Contract(
            contract_id,
            customer_id,
            "T-OLD",
            ends_on - timedelta(days=364),
            ends_on,
        )
        self._contracts[customer_id].append((contract, LONG_AGO))

    def fail_next_post_requests(self, customer_id: str, *faults: Fault) -> None:
        """The customer's next POST requests go wrong, one fault for each."""
        self._faults[customer_id].extend(faults)

    def fail_get_requests_for(self, customer_id: str) -> None:
        """Every GET request for this customer fails, until `answer_get_requests_again`."""
        self._failing_get_requests.add(customer_id)

    def answer_get_requests_again(self) -> None:
        """No GET request fails any more."""
        self._failing_get_requests.clear()

    def go_down_until(self, moment: datetime) -> None:
        """Until then, no call gets an answer, and no contract is created."""
        self._down_until = moment

    def follow_ons(self, customer_id: str, after: date) -> list[Contract]:
        """What really exists right now, without the delay that GET has."""
        return [
            contract for contract, _ in self._contracts[customer_id] if contract.starts_on > after
        ]

    def _add(self, customer_id: str, tariff_id: str, starts_on: date) -> str:
        """Add a contract, even if the customer already has one: that is how duplicates appear."""
        contract_id = f"K-{self._next_id}"
        self._next_id += 1
        contract = Contract(
            contract_id,
            customer_id,
            tariff_id,
            starts_on,
            starts_on + timedelta(days=364),
        )
        self._contracts[customer_id].append((contract, self._clock()))
        return contract_id


async def _wait(how_long: timedelta) -> None:
    """Take this long, on the fake clock."""
    await asyncio.sleep(how_long.total_seconds())


async def _refuse(call: Call) -> None:
    """The gateway answers 429, so the call never reaches the Platform."""
    await _wait(GATEWAY_ANSWER)
    call.answer = "429"
    raise Throttled("429")


async def _time_out() -> None:
    """The Platform gives up after 30 seconds. It would be a 408 or a 504."""
    await _wait(PLATFORM_TIMEOUT)
    raise NoClearAnswer("the Platform gave up")
