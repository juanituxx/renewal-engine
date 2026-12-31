"""The numbers that decide how renewal behaves. docs/DESIGN_DETAILS.md explains each one."""

from datetime import timedelta
from math import ceil

# We assume that 2 of the company's 5 calls per second are reserved for us.
# The tasks and the batch are worked out from it.
REQUESTS_PER_SECOND = 2

SECONDS_PER_CALL = 2  # an assumption, to be measured
CALLS_PER_CONTRACT = 1  # the POST
BATCH_SECONDS = 50  # our choice: meanwhile the other steps and the timeouts wait


def renewal_tasks_for(requests_per_second: float) -> int:
    """As many as calls we can have in progress. With fewer, part of the limit is not used."""
    return ceil(requests_per_second * SECONDS_PER_CALL)


def renewal_batch_size_for(requests_per_second: float) -> int:
    """As many contracts as we can renew in BATCH_SECONDS."""
    return ceil(requests_per_second * BATCH_SECONDS / CALLS_PER_CONTRACT)


RENEWAL_BATCH_SIZE = renewal_batch_size_for(REQUESTS_PER_SECOND)  # 100
RENEWAL_TASKS = renewal_tasks_for(REQUESTS_PER_SECOND)  # 4

# We assume that the Platform gives up after 30 seconds. We wait a bit longer to hear its answer.
ANSWER_TIMEOUT = timedelta(seconds=35)
# A new contract can take a minute to appear in a GET. The other minute is margin.
WAIT_BEFORE_CHECKING = timedelta(minutes=2)
# After a 429, only that contract waits. Sending it again at once would probably get another one.
WAIT_AFTER_429 = timedelta(minutes=1)
