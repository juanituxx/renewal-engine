"""Simulates the Renew and Resolve steps from 23:00 to 02:00, in a few seconds.

    python simulate.py --one-batch     one batch, and what happens to its timeouts and its 429
    python simulate.py                 a peak renewal night, pass by pass
    python simulate.py --compare       many nights in a table: what goes wrong, and what happens
    python simulate.py --volumes       an average night, the peak, and two and three times the peak

To try other numbers: --contracts, --response-time, --calls-per-second and --seed. The batch
follows the calls per second, unless --batch-size says otherwise.

To make things go wrong, alone or together:

    --throttled 1000    1,000 renewals get a 429 the first time
    --timeouts 400      400 renewals time out the first time, instead of 2% of them
    --errors 200        200 renewals get a 500 the first time
    --rejected 40       40 renewals get a 422
    --down 60           no call gets an answer for 60 minutes, from 23:00
"""

import argparse
import random
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, fields, replace
from datetime import date, datetime, timedelta

from sqlalchemy import Engine

from renewals.business_time import MADRID, Deadlines
from renewals.enums import RenewalStatus, SendOutcome
from renewals.models import RenewalCase, SendAttempt
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository, connect_to_database
from renewals.settings import REQUESTS_PER_SECOND, renewal_batch_size_for
from renewals.worker import Worker
from simulation import fake_clock
from simulation.fake_platform import Call, FakePlatform, Fault
from simulation.renewal_night import Pass, approved_case, run_until

SOURCE_CONTRACT_END = date(2027, 3, 31)  # so its renewal night is 28 February
NIGHT = Deadlines(SOURCE_CONTRACT_END)
PEAK = 4000  # contracts in a peak night
USUAL_TIMEOUTS = 2  # % of the POSTs, as the brief says
FIRST_CONTRACTS = 12  # the ones that --one-batch draws


@dataclass(frozen=True)
class Scenario:
    """One night to simulate: the numbers, and what goes wrong. Each field is an option."""

    contracts: int = PEAK
    batch_size: int | None = None  # None: it follows the calls per second
    response_time: float = 2
    calls_per_second: float = REQUESTS_PER_SECOND
    timeouts: int = PEAK * USUAL_TIMEOUTS // 100  # how many renewals time out the first time
    errors: int = 0  # how many get a 500 the first time
    rejected: int = 0  # how many get a 422
    throttled: int = 0  # how many 429s: one for each renewal, or several if there are more
    down: float = 0  # minutes without any answer, from 23:00
    seed: int = 1

    @property
    def batch(self) -> int:
        """The size of a batch."""
        return self.batch_size or renewal_batch_size_for(self.calls_per_second)


@dataclass
class Saved:
    """One status written to the database."""

    at: datetime
    customer_id: str
    status: RenewalStatus


class RecordingRepository(RenewalCaseRepository):
    """The real repository. It also writes down every status it saves."""

    def __init__(self, database_engine: Engine, now: Callable[[], datetime]) -> None:
        super().__init__(database_engine)
        self._now = now
        self.saved: list[Saved] = []

    def save(self, renewal_case: RenewalCase) -> None:
        """Save it, and write down when."""
        super().save(renewal_case)
        self.saved.append(Saved(self._now(), renewal_case.customer_id, renewal_case.status))


@dataclass
class Result:
    """Everything that a simulated night leaves behind."""

    passes: list[Pass]
    cases: list[RenewalCase]
    saved: list[Saved]
    platform: FakePlatform

    @property
    def last_post_at(self) -> datetime:
        """When the last POST left."""
        return self.platform.post_requests[-1].started_at

    @property
    def not_renewed(self) -> int:
        """How many contracts weren't sent in time. They get the default."""
        return self._how_many(RenewalStatus.APPROVED)

    @property
    def not_known(self) -> int:
        """How many are still in doubt at 02:00."""
        return self._how_many(RenewalStatus.UNCERTAIN)

    @property
    def rejected(self) -> int:
        """How many wait for a person, because the Platform rejected them."""
        return self._how_many(RenewalStatus.MANUAL_REVIEW)

    @property
    def resolved(self) -> list[RenewalCase]:
        """The ones that were in doubt and no longer are."""
        return [
            renewal_case
            for renewal_case in self.cases
            if was_in_doubt(renewal_case.send_attempts)
            and renewal_case.status is not RenewalStatus.UNCERTAIN
        ]

    @property
    def duplicates(self) -> int:
        """How many customers have more than one. It has to be 0."""
        return sum(self._contracts_of(renewal_case) > 1 for renewal_case in self.cases)

    @property
    def to_platform(self) -> int:
        """How many requests, POST or GET, got past the gateway. A 429 doesn't."""
        return sum(call.answer != "429" for call in self.platform.calls)

    @property
    def longest_wait(self) -> float:
        """Seconds from a POST with no clear answer to the moment Resolve looked."""
        checks: dict[str, list[datetime]] = {}
        for call in self.platform.calls:
            if made_by_resolve(call):
                checks.setdefault(call.customer_id, []).append(call.started_at)
        waits = []
        for post in self.platform.post_requests:
            later = [at for at in checks.get(post.customer_id, []) if at >= post.ended_at]
            if no_clear_answer(post) and later:
                waits.append((later[0] - post.ended_at).total_seconds())
        return max(waits, default=0)

    def _how_many(self, status: RenewalStatus) -> int:
        """How many contracts have this status at 02:00."""
        return sum(renewal_case.status is status for renewal_case in self.cases)

    def _contracts_of(self, renewal_case: RenewalCase) -> int:
        """How many renewal contracts the customer really has on the Platform."""
        return len(self.platform.follow_ons(renewal_case.customer_id, SOURCE_CONTRACT_END))


def main() -> None:
    """Read the options and run what they ask for."""
    args = read_arguments()
    scenario = Scenario(**{field.name: getattr(args, field.name) for field in fields(Scenario)})
    if args.one_batch:
        show_one_batch(scenario)
    elif args.compare:
        show_comparison(scenario)
    elif args.volumes:
        show_volumes(scenario)
    else:
        show_night(scenario)


def read_arguments() -> argparse.Namespace:
    """The options. All but the first three are the fields of a Scenario."""
    parser = argparse.ArgumentParser(description="Simulate the renewal night, 23:00 to 02:00.")
    parser.add_argument("--one-batch", action="store_true", help="one batch, contract by contract")
    parser.add_argument(
        "--compare", action="store_true", help="many nights, with more and more things going wrong"
    )
    parser.add_argument("--volumes", action="store_true", help="from 550 contracts to 12,000")
    parser.add_argument(
        "--contracts", type=int, default=PEAK, help="the peak, if not given. Not for --volumes"
    )
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--response-time", type=float, default=2)
    parser.add_argument("--calls-per-second", type=float, default=REQUESTS_PER_SECOND)
    parser.add_argument("--seed", type=int, default=1)
    wrong = parser.add_argument_group("what goes wrong, in a night")
    wrong.add_argument("--timeouts", type=int, help="how many renewals time out: 2%% if not given")
    wrong.add_argument("--errors", type=int, default=0, help="how many renewals get a 500")
    wrong.add_argument("--rejected", type=int, default=0, help="how many renewals get a 422")
    wrong.add_argument("--throttled", type=int, default=0, help="how many renewals get a 429")
    wrong.add_argument("--down", type=float, default=0, help="minutes without answers, from 23:00")
    args = parser.parse_args()
    if args.timeouts is None:
        args.timeouts = round(args.contracts * USUAL_TIMEOUTS / 100)
    if args.timeouts + args.errors + args.rejected > args.contracts:
        parser.error("--timeouts, --errors and --rejected add up to more than the contracts")
    return args


def simulate(scenario: Scenario, faults: dict[int, list[Fault]]) -> Result:
    """`faults` says what goes wrong with the POSTs of each contract number, in order."""
    clock = fake_clock.FakeClock(NIGHT.renewal_starts_at)  # 23:00
    platform = FakePlatform(clock, timedelta(seconds=scenario.response_time))
    platform.go_down_until(NIGHT.renewal_starts_at + timedelta(minutes=scenario.down))
    database_engine = connect_to_database("sqlite://")  # SQLite, in memory
    repository = RecordingRepository(database_engine, clock)
    platform_client = PlatformClient(platform, scenario.calls_per_second)
    worker = Worker(repository, platform_client, scenario.batch)
    for number in range(1, scenario.contracts + 1):
        platform.add_source_contract(f"C-{number}", f"K-{number}", SOURCE_CONTRACT_END)
        repository.save(approved_case(f"C-{number}", f"K-{number}", SOURCE_CONTRACT_END, "T-88"))
    for number, its_faults in faults.items():
        platform.fail_next_post_requests(f"C-{number}", *its_faults)

    two_o_clock = NIGHT.platform_default_at
    passes = fake_clock.run(clock, run_until(two_o_clock, clock, platform, worker))
    result = Result(passes, repository.get_all(), repository.saved, platform)
    database_engine.dispose()
    return result


def random_faults(scenario: Scenario) -> dict[int, list[Fault]]:
    """Which contracts have trouble, chosen at random: as many as the scenario says.

    The brief says that a POST that times out has sometimes created the contract. We assume half
    of them, and the same for a 500.
    """
    faults = (
        half_and_half(scenario.timeouts, Fault.TIMEOUT_CREATED, Fault.TIMEOUT_NOT_CREATED)
        + half_and_half(scenario.errors, Fault.ERROR_500, Fault.ERROR_500_NOT_CREATED)
        + [Fault.REJECTED] * scenario.rejected
    )
    rng = random.Random(scenario.seed)
    contracts = range(1, scenario.contracts + 1)
    unlucky = dict(zip(rng.sample(contracts, len(faults)), faults, strict=True))

    each, rest = divmod(scenario.throttled, scenario.contracts)
    one_more = set(rng.sample(contracts, rest))
    return {
        number: [Fault.THROTTLED] * (each + (number in one_more))
        + ([unlucky[number]] if number in unlucky else [])
        for number in contracts
    }


def half_and_half(how_many: int, one: Fault, other: Fault) -> list[Fault]:
    """So many faults, half of each kind."""
    return [one, other] * (how_many // 2) + [one] * (how_many % 2)


# --- One batch, from the inside ---


def show_one_batch(scenario: Scenario) -> None:
    """--one-batch: its first contracts, one under another, and the life of four of them."""
    faults = {2: [Fault.TIMEOUT_CREATED], 5: [Fault.THROTTLED], 21: [Fault.TIMEOUT_NOT_CREATED]}
    size = scenario.batch
    result = simulate(replace(scenario, contracts=size, down=0), faults)
    batch = result.passes[0]

    print(
        f"One renewal batch of {size} contracts, each with its own task, "
        f"{scenario.response_time:g} s per call. The first {FIRST_CONTRACTS}:\n"
    )
    print_contracts(batch)
    print("\nOne character is half a second: a new POST leaves in each one.")
    print("The dots are a POST that times out. The others don't wait for it.")
    print("The x is a 429. The contract goes back to the queue, for the next batch.")
    print(f"The batch ends at {at(batch.ended_at)}, when all its tasks have finished.\n")
    for number, title in {
        1: "no trouble",
        2: "timeout, but it was created",
        5: "429, so nothing was created",
        21: "timeout, and it was not created",
    }.items():
        if number <= size:
            print_life(result, f"C-{number}", title)


def print_contracts(batch: Pass) -> None:
    """One line per contract. Each character is half a second."""

    def position(moment: datetime) -> int:
        """Which character of the line that moment is."""
        return int((moment - batch.started_at).total_seconds() * 2)

    calls = batch.calls[:FIRST_CONTRACTS]
    length = max(position(call.ended_at) for call in calls) + 1
    print(
        ("        " + "".join(f"{f'{mark // 2} s':<10}" for mark in range(0, length, 10))).rstrip()
    )
    for call in calls:
        start, end = position(call.started_at), position(call.ended_at)
        width = end - start
        line = {"timeout": "." * width, "429": "x"}.get(call.answer, "=" * width)
        print(f"{call.customer_id:<6}  {' ' * start}{line}")


def print_life(result: Result, customer_id: str, title: str) -> None:
    """Every call about one contract and every status saved for it, in order."""
    lines = [
        (saved.at, 0, f"           saved as {saved.status}")
        for saved in result.saved
        if saved.customer_id == customer_id
    ]
    for call in result.platform.calls:
        if call.customer_id == customer_id:
            who = "Resolve" if made_by_resolve(call) else "Renew"
            seconds = (call.ended_at - call.started_at).total_seconds()
            text = f"{who:<8}   {call.method}, {seconds:.0f} s: {call.answer}"
            lines.append((call.started_at, 1, text))
    print(f"{customer_id}: {title}")
    for moment, _, text in sorted(lines):
        print(f"  {at(moment)}  {text}")
    print()


# --- A renewal night, pass by pass ---


def show_night(scenario: Scenario) -> None:
    """No option: a peak night, pass by pass, and how it ends."""
    result = simulate(scenario, random_faults(scenario))
    print(
        f"{scenario.contracts} approved contracts, batches of {scenario.batch}, "
        f"{scenario.response_time:g} s per call, "
        f"{scenario.calls_per_second:g} calls per second\n"
    )
    print("                          Resolve                     Renew")
    print("  Pass  Starts    Lasts   checks  found  to retry     batch  renewed  in doubt  429")
    many = len(result.passes) > 16
    for number, one_pass in enumerate(result.passes, start=1):
        if many and 10 < number <= len(result.passes) - 5:
            if number == 11:
                print("     …")
            continue
        print_pass(number, one_pass, result)

    resolved = len(result.resolved)
    again = sum(was_in_doubt(case.send_attempts[:-1]) for case in result.resolved)
    notes = {
        RenewalStatus.APPROVED: "  not renewed: not sent in time",
        RenewalStatus.UNCERTAIN: "  not known",
        RenewalStatus.MANUAL_REVIEW: "  rejected",
    }
    print(f"\nLast POST at {at(result.last_post_at)}. At 02:00:")
    for status, count in sorted(
        Counter(renewal_case.status for renewal_case in result.cases).items()
    ):
        print(f"  {status:<13} {count:>5}{notes.get(status, '')}")
    print(f"\nContracts that were resolved (uncertain): {resolved}")
    print(f"  {resolved - again:>3} not sent again")
    print(f"  {again:>3} sent again, after Resolve had looked and not found them")
    print(f"  {result.duplicates:>3} duplicates")
    print(f"Longest wait until Resolve looked at one: {result.longest_wait:.0f} s")


def print_pass(number: int, one_pass: Pass, result: Result) -> None:
    """One line of the night: what Resolve found, and what Renew sent."""
    checked = [call.customer_id for call in one_pass.calls if made_by_resolve(call)]
    renewing = [call for call in one_pass.calls if not made_by_resolve(call)]
    # What Resolve decided is the first status saved for each of its cases in this pass.
    decided: dict[str, RenewalStatus] = {}
    for saved in result.saved:
        if saved.customer_id in checked and one_pass.started_at < saved.at <= one_pass.ended_at:
            decided.setdefault(saved.customer_id, saved.status)
    found = sum(status is RenewalStatus.RENEWED for status in decided.values())
    to_retry = sum(status is RenewalStatus.APPROVED for status in decided.values())
    batch = len({call.customer_id for call in renewing})
    renewed = sum(call.answer.startswith("201") for call in renewing)
    in_doubt = sum(no_clear_answer(call) for call in renewing)
    throttled = sum(call.answer == "429" for call in renewing)
    lasts = (one_pass.ended_at - one_pass.started_at).total_seconds()
    print(
        f"  {number:>4}  {at(one_pass.started_at)}  {lasts:>3.0f} s   {len(checked):>6}  {found:>5}"
        f"  {to_retry:>8}     {batch:>5}  {renewed:>7}  {in_doubt:>8}  {throttled:>3}"
    )


def was_in_doubt(send_attempts: list[SendAttempt]) -> bool:
    """Did any of these POSTs get no clear answer?"""
    return any(attempt.outcome is SendOutcome.UNCERTAIN for attempt in send_attempts)


# --- Many nights, to compare them ---

# In % of the contracts of the night, and the minutes down
ONE_THING = [
    {},
    {"throttled": 10},
    {"throttled": 25},
    {"throttled": 100},
    {"throttled": 300},  # three for each contract
    {"throttled": 400},
    {"timeouts": 10},
    {"timeouts": 20},
    {"timeouts": 50},
    {"errors": 10},
    {"rejected": 1},
    {"down": 60},
    {"down": 120},
    {"down": 150},
]
SEVERAL_THINGS = [
    {"throttled": 10, "timeouts": 10},
    {"throttled": 25, "timeouts": 10, "errors": 5},
    {"throttled": 100, "timeouts": 20, "errors": 10},
    {"throttled": 25, "timeouts": 10, "down": 60},
    {"throttled": 25, "timeouts": 10, "errors": 5, "rejected": 1, "down": 60},
]

VOLUMES = (550, PEAK, 2 * PEAK, 3 * PEAK)  # the first one is an average night
WITH_EACH_VOLUME = {
    "Only the usual 2% of timeouts": {},
    "25% get a 429": {"throttled": 25},
    "All of them get a 429": {"throttled": 100},
    "10% time out": {"timeouts": 10},
    "Down for one hour": {"down": 60},
    "Down for two hours": {"down": 120},
    "25% a 429, 10% time out, 5% a 500": {"throttled": 25, "timeouts": 10, "errors": 5},
    "The same, and down for one hour": {
        "throttled": 25,
        "timeouts": 10,
        "errors": 5,
        "down": 60,
    },
}


@dataclass
class Summary:
    """What the tables need to know about a night."""

    last_post_at: datetime
    not_renewed: int
    not_known: int
    resolved: int
    rejected: int
    duplicates: int
    post_requests: int
    requests: int  # POST and GET, also the ones that got a 429
    to_platform: int


def summarize(scenario: Scenario) -> Summary:
    """Simulate a night and keep only its figures."""
    result = simulate(scenario, random_faults(scenario))
    return Summary(
        result.last_post_at,
        result.not_renewed,
        result.not_known,
        len(result.resolved),
        result.rejected,
        result.duplicates,
        len(result.platform.post_requests),
        len(result.platform.calls),
        result.to_platform,
    )


def simulate_all(scenarios: list[Scenario]) -> dict[Scenario, Summary]:
    """Several nights at once, one in each core."""
    with ProcessPoolExecutor() as pool:
        return dict(zip(scenarios, pool.map(summarize, scenarios), strict=True))


def show_comparison(usual: Scenario) -> None:
    """--compare: how each night ends, with more and more things going wrong."""
    one_thing = [night_with(usual, usual.contracts, **changes) for changes in ONE_THING]
    several_things = [night_with(usual, usual.contracts, **changes) for changes in SEVERAL_THINGS]
    nights = simulate_all(one_thing + several_things)

    print(f"{usual.contracts} contracts, {usual.response_time:g} s per call\n")
    print("What goes wrong                      What happens")
    print(f"{'Not':>55}{'Not':>7}{'To':>47}")
    print(
        "  429  timeout   500   422     down"
        "  Last POST  renewed  known  Resolved  Rejected  POSTs  Requests  Platform"
    )
    for scenario in one_thing:
        print_night(scenario, nights[scenario])
    print()
    for scenario in several_things:
        print_night(scenario, nights[scenario])
    print_duplicates(nights)


def show_volumes(usual: Scenario) -> None:
    """--volumes: when each night ends, from an average one to three times the peak."""
    rows = {
        what: [night_with(usual, volume, **changes) for volume in VOLUMES]
        for what, changes in WITH_EACH_VOLUME.items()
    }
    nights = simulate_all([scenario for row in rows.values() for scenario in row])

    print("The last POST of each night and, in brackets, how many contracts are not renewed or")
    print("not known at 02:00\n")
    print(
        f"{'What goes wrong':<33}" + "".join(f"{volume:>11}       " for volume in VOLUMES).rstrip()
    )
    for what, row in rows.items():
        line = f"{what:<33}   "
        for scenario in row:
            night = nights[scenario]
            missing = night.not_renewed + night.not_known
            line += f"{at(night.last_post_at)} {f'({missing})' if missing else '':<9}"
        print(line.rstrip())
    print_duplicates(nights)


def night_with(
    usual: Scenario,
    contracts: int,
    throttled: int = 0,
    timeouts: int = USUAL_TIMEOUTS,
    errors: int = 0,
    rejected: int = 0,
    down: int = 0,
) -> Scenario:
    """A night with this volume. What goes wrong is a % of its contracts."""
    return replace(
        usual,
        contracts=contracts,
        throttled=round(contracts * throttled / 100),
        timeouts=round(contracts * timeouts / 100),
        errors=round(contracts * errors / 100),
        rejected=round(contracts * rejected / 100),
        down=down,
    )


def print_duplicates(nights: dict[Scenario, Summary]) -> None:
    """The last line of the tables. It has to be 0."""
    duplicates = sum(night.duplicates for night in nights.values())
    print(f"\nDuplicates, in the {len(nights)} nights together: {duplicates}")


def print_night(scenario: Scenario, night: Summary) -> None:
    """One line: what goes wrong, and what happens."""
    down = f"{scenario.down:g} min" if scenario.down else "-"
    print(
        f"{scenario.throttled or '-':>5}  {scenario.timeouts or '-':>7}"
        f"  {scenario.errors or '-':>4}  {scenario.rejected or '-':>4}  {down:>7}"
        f"   {at(night.last_post_at)}  {night.not_renewed:>7}  {night.not_known:>5}"
        f"  {night.resolved:>8}  {night.rejected:>8}"
        f"  {night.post_requests:>5}  {night.requests:>8}  {night.to_platform:>8}"
    )


def no_clear_answer(post: Call) -> bool:
    """Was the contract left in doubt?"""
    return post.answer in ("timeout", "500")


def made_by_resolve(call: Call) -> bool:
    """Resolve doesn't use the renewal tasks, so its calls have another name."""
    return not call.made_by.startswith("task ")


def at(moment: datetime) -> str:
    """The hour in Madrid, to print it."""
    return f"{moment.astimezone(MADRID):%H:%M:%S}"


if __name__ == "__main__":
    main()
