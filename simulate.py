"""Simulates the Renew and Resolve steps from 23:00 to 02:00, in a few seconds.

    python simulate.py --one-batch     one batch, task by task, and what happens to its timeouts
    python simulate.py                 a peak renewal night, pass by pass
    python simulate.py --compare       the same night with other batch sizes and tasks

To try other values: --contracts, --response-time, --calls-per-second and --seed. The tasks and
the batch follow the calls per second, unless --renewal-tasks or --batch-size say otherwise.
"""

import argparse
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import Engine

from renewals.business_time import MADRID, Deadlines
from renewals.enums import RenewalStatus
from renewals.models import RenewalCase
from renewals.platform.client import PlatformClient
from renewals.repositories import RenewalCaseRepository, connect_to_database
from renewals.settings import (
    REQUESTS_PER_SECOND,
    SECONDS_PER_CALL,
    renewal_batch_size_for,
    renewal_tasks_for,
)
from renewals.worker import Worker
from simulation import fake_clock
from simulation.fake_platform import Call, FakePlatform, Fault
from simulation.renewal_night import Pass, approved_case, run_until

SOURCE_CONTRACT_END = date(2027, 3, 31)  # so its renewal night is 28 February
NIGHT = Deadlines(SOURCE_CONTRACT_END)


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
        return self.platform.posts[-1].started_at

    @property
    def not_sent(self) -> int:
        """How many contracts were still waiting to be sent at the end."""
        return sum(renewal_case.status is RenewalStatus.APPROVED for renewal_case in self.cases)

    @property
    def longest_wait(self) -> float:
        """Seconds from the end of a POST with no answer to the moment Resolve looked."""
        checks: dict[str, list[datetime]] = {}
        for call in self.platform.calls:
            if made_by_resolve(call):
                checks.setdefault(call.customer_id, []).append(call.started_at)
        waits = []
        for post in self.platform.posts:
            later = [at for at in checks.get(post.customer_id, []) if at >= post.ended_at]
            if post.answer == "no answer" and later:
                waits.append((later[0] - post.ended_at).total_seconds())
        return max(waits, default=0)


def main() -> None:
    """Read the options and run what they ask for."""
    args = read_arguments()
    if args.one_batch:
        show_one_batch(args)
    elif args.compare:
        show_comparison(args)
    else:
        show_night(args)


def read_arguments() -> argparse.Namespace:
    """The options. The tasks and the batch follow the calls per second."""
    parser = argparse.ArgumentParser(description="Simulate the renewal night, 23:00 to 02:00.")
    parser.add_argument("--one-batch", action="store_true", help="one batch, task by task")
    parser.add_argument("--compare", action="store_true", help="other batch sizes and tasks")
    parser.add_argument("--contracts", type=int, default=4000, help="not used by --one-batch")
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--renewal-tasks", type=int)
    parser.add_argument("--response-time", type=float, default=SECONDS_PER_CALL)
    parser.add_argument("--calls-per-second", type=float, default=REQUESTS_PER_SECOND)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    args.batch_size = args.batch_size or renewal_batch_size_for(args.calls_per_second)
    args.renewal_tasks = args.renewal_tasks or renewal_tasks_for(args.calls_per_second)
    return args


def simulate(
    contracts: int,
    batch_size: int,
    renewal_tasks: int,
    response_time: float,
    trouble: dict,
    calls_per_second: float = REQUESTS_PER_SECOND,
) -> Result:
    """`trouble` says which POSTs go wrong: a contract number, and its Fault."""
    clock = fake_clock.FakeClock(NIGHT.renewal_starts_at)  # 23:00
    platform = FakePlatform(clock, timedelta(seconds=response_time))
    database_engine = connect_to_database("sqlite://")  # SQLite, in memory
    repository = RecordingRepository(database_engine, clock)
    client = PlatformClient(platform, calls_per_second)
    worker = Worker(repository, client, renewal_tasks, batch_size)
    for number in range(1, contracts + 1):
        platform.add_source_contract(f"C-{number}", f"K-{number}", SOURCE_CONTRACT_END)
        repository.save(approved_case(f"C-{number}", f"K-{number}", SOURCE_CONTRACT_END, "T-88"))
    for number, fault in trouble.items():
        platform.fail_next_posts(f"C-{number}", fault)

    two_o_clock = NIGHT.platform_default_at
    passes = fake_clock.run(clock, run_until(two_o_clock, clock, platform, worker))
    result = Result(passes, repository.get_all(), repository.saved, platform)
    database_engine.dispose()
    return result


def usual_trouble(contracts: int, seed: int) -> dict:
    """About 2% of the POSTs time out, as in the brief. We assume that half of them create the
    contract anyway."""
    rng = random.Random(seed)
    trouble = {}
    for number in range(1, contracts + 1):
        if rng.random() < 0.02:
            trouble[number] = rng.choice([Fault.TIMEOUT_CREATED, Fault.TIMEOUT_NOT_CREATED])
    return trouble


# --- One batch, from the inside ---


def show_one_batch(args: argparse.Namespace) -> None:
    """--one-batch: the tasks side by side, and the life of three contracts."""
    trouble = {2: Fault.TIMEOUT_CREATED, 21: Fault.TIMEOUT_NOT_CREATED}
    size = args.batch_size
    result = simulate(
        size, size, args.renewal_tasks, args.response_time, trouble, args.calls_per_second
    )
    batch = result.passes[0]

    print(
        f"One renewal batch of {size} contracts, shared by {args.renewal_tasks} renewal tasks, "
        f"{args.response_time:g} s per call\n"
    )
    print_tasks(batch)
    print("\nOne character is half a second, and each number is a contract: its POST.")
    print("The dots are a POST that gets no answer. Only that task waits.")
    print(f"The batch ends at {at(batch.ended_at)}, when all its tasks have finished.\n")
    for number, title in {
        1: "no trouble",
        2: "timeout, but it was created",
        21: "timeout, and it was not created",
    }.items():
        if number <= size:
            print_life(result, f"C-{number}", title)


def print_tasks(batch: Pass) -> None:
    """One line per task. Each character is half a second."""

    def position(moment: datetime) -> int:
        """Which character of the line that moment is."""
        return int((moment - batch.started_at).total_seconds() * 2)

    length = position(batch.ended_at) + 1
    marks = "".join(f"{f'{mark // 2} s':<20}" for mark in range(0, length, 20))
    print(f"        {marks}".rstrip())
    for task in sorted({call.made_by for call in batch.calls}):
        calls = [call for call in batch.calls if call.made_by == task]
        line = [" "] * length
        for call in calls:
            label = "|" + call.customer_id.removeprefix("C-")
            start, end = position(call.started_at), position(call.ended_at)
            if call.answer == "no answer":
                label = label.ljust(end - start, ".")
            line[start : start + len(label)] = label
        contracts = len({call.customer_id for call in calls})
        print(f"{task}  {''.join(line[:length])}  {contracts} contracts")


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


def show_night(args: argparse.Namespace) -> None:
    """No option: a peak night, pass by pass, and how it ends."""
    trouble = usual_trouble(args.contracts, args.seed)
    result = simulate(
        args.contracts,
        args.batch_size,
        args.renewal_tasks,
        args.response_time,
        trouble,
        args.calls_per_second,
    )
    print(
        f"{args.contracts} approved contracts, batches of {args.batch_size}, "
        f"{args.renewal_tasks} renewal tasks, {args.response_time:g} s per call, "
        f"{args.calls_per_second:g} calls per second\n"
    )
    print("                          Resolve                     Renew")
    print("  Pass  Starts    Lasts   checks  found  to retry     batch  renewed  timeouts")
    many = len(result.passes) > 16
    for number, one_pass in enumerate(result.passes, start=1):
        if many and 10 < number <= len(result.passes) - 5:
            if number == 11:
                print("     …")
            continue
        print_pass(number, one_pass, result)

    lost = [
        renewal_case
        for renewal_case in result.cases
        if renewal_case.send_attempts and was_lost(renewal_case)
    ]
    again = sum(len(renewal_case.send_attempts) > 1 for renewal_case in lost)
    duplicates = sum(
        len(result.platform.follow_ons(renewal_case.customer_id, SOURCE_CONTRACT_END)) > 1
        for renewal_case in result.cases
    )
    print(f"\nLast POST at {at(result.last_post_at)}. At 02:00:")
    for status, count in sorted(
        Counter(renewal_case.status for renewal_case in result.cases).items()
    ):
        note = "  not sent in time" if status is RenewalStatus.APPROVED else ""
        print(f"  {status:<13} {count:>5}{note}")
    print(f"\nContracts whose first POST got no answer: {len(lost)}")
    print(f"  {len(lost) - again:>3} sent once")
    print(f"  {again:>3} sent again, after Resolve had looked and not found them")
    print(f"  {duplicates:>3} duplicates")
    print(f"Longest wait from a timeout to its check: {result.longest_wait:.0f} s")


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
    timeouts = sum(call.answer == "no answer" for call in renewing)
    lasts = (one_pass.ended_at - one_pass.started_at).total_seconds()
    print(
        f"  {number:>4}  {at(one_pass.started_at)}  {lasts:>3.0f} s   {len(checked):>6}  {found:>5}"
        f"  {to_retry:>8}     {batch:>5}  {renewed:>7}  {timeouts:>8}"
    )


def was_lost(renewal_case: RenewalCase) -> bool:
    """Did its first POST get no answer?"""
    return renewal_case.send_attempts[0].outcome == "UNCERTAIN"


# --- Why 100, and why 4 ---


def show_comparison(args: argparse.Namespace) -> None:
    """--compare: the same night with other batch sizes and other tasks."""
    trouble = usual_trouble(args.contracts, args.seed)
    speed = args.response_time, trouble, args.calls_per_second
    print(f"The same night, {args.contracts} contracts, {args.response_time:g} s per call")
    print(f"First with {args.renewal_tasks} tasks, then with batches of {args.batch_size}")

    print("\n  Batch size  Last POST  Not sent  Longest wait from a timeout to its check")
    for size in sorted({20, 100, 400, args.contracts}):
        result = simulate(args.contracts, size, args.renewal_tasks, *speed)
        print(
            f"  {size:>10}   {at(result.last_post_at)}  {result.not_sent:>8}"
            f"  {result.longest_wait:>8.0f} s"
        )

    print("\n       Tasks  Last POST  Not sent")
    for tasks in (1, 2, 4, 8):
        result = simulate(args.contracts, args.batch_size, tasks, *speed)
        print(f"  {tasks:>10}   {at(result.last_post_at)}  {result.not_sent:>8}")


def made_by_resolve(call: Call) -> bool:
    """Resolve doesn't use the renewal tasks, so its calls have another name."""
    return not call.made_by.startswith("task ")


def at(moment: datetime) -> str:
    """The hour in Madrid, to print it."""
    return f"{moment.astimezone(MADRID):%H:%M:%S}"


if __name__ == "__main__":
    main()
