"""A clock we can move, and an event loop that moves it instead of waiting.

When no task can go on, asyncio sleeps until its next timer. This loop moves the clock to that
timer instead. `sleep`, `timeout` and overlapping calls work as usual, but a renewal night takes
seconds and always runs in the same order.
"""

import asyncio
import math
import selectors
from collections.abc import Coroutine
from datetime import datetime, timedelta
from typing import Any, TypeVar
from unittest.mock import patch

from renewals import clock as real_clock

T = TypeVar("T")


class FakeClock:
    """Call it to know the time. It only moves when somebody moves it."""

    def __init__(self, start: datetime) -> None:
        self.start = start
        self.time = start

    def __call__(self) -> datetime:
        return self.time

    def advance(self, by: timedelta) -> None:
        """Move the clock forward."""
        self.time += by


def run(clock: FakeClock, work: Coroutine[Any, Any, T]) -> T:
    """Like `asyncio.run`, but on the fake clock.

    It replaces `renewals.clock.now` meanwhile. That only works for the code that imports the
    module and calls `clock.now()`.
    """
    with (
        patch.object(real_clock, "now", clock),
        asyncio.Runner(loop_factory=lambda: _SkipAheadLoop(clock)) as runner,
    ):
        return runner.run(work)


class _SkipAheadLoop(asyncio.SelectorEventLoop):
    """The usual event loop, with two parts changed: its clock, and how it sleeps."""

    def __init__(self, clock: FakeClock) -> None:
        self._fake_clock = clock
        super().__init__(_SkipAheadSelector(clock))

    def time(self) -> float:
        """Seconds since the simulation started, on the fake clock. Every timer uses it."""
        return (self._fake_clock() - self._fake_clock.start).total_seconds()


class _SkipAheadSelector(selectors.DefaultSelector):
    """The part of the loop that sleeps. The loop calls `select()` with the seconds left until
    its next timer, and we jump there."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__()
        self._fake_clock = clock

    def select(self, timeout: float | None = None) -> list:
        """Move the clock to the next timer, instead of sleeping until it."""
        if timeout is None:
            raise RuntimeError("everything is waiting and no timer will wake it")
        if timeout > 0:
            # Round up, or a wait shorter than a microsecond would never end.
            self._fake_clock.advance(timedelta(microseconds=math.ceil(timeout * 1e6 - 1e-3)))
        return super().select(0)  # the usual one, without waiting
