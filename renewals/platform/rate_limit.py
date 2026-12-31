"""Spaces out our calls, so that all the renewal tasks together stay under one limit."""

import asyncio


class RateLimiter:
    """Gives out turns at a fixed pace: with 2 per second, one every half second.

    Unused turns are not saved up, so there is never a burst of calls. It needs no lock, because
    there is no `await` between reading the next turn and booking it.
    """

    def __init__(self, per_second: float) -> None:
        self._interval = 1 / per_second
        self._next_turn = 0.0

    async def wait_turn(self) -> None:
        """Book the next free turn, and wait for it."""
        now = asyncio.get_running_loop().time()
        turn = max(now, self._next_turn)
        self._next_turn = turn + self._interval  # booked before waiting for it
        await asyncio.sleep(turn - now)
