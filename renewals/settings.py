"""The numbers that decide how renewal behaves. docs/DESIGN_DETAILS.md explains each one."""

from datetime import timedelta
from math import ceil

# Our own limit: the Platform's 5 calls per second are shared with the rest of the company.
# The batch is worked out from it.
REQUESTS_PER_SECOND = 2

CALLS_PER_CONTRACT = 1  # the POST
BATCH_SECONDS = 50  # our choice: how long Renew sends before we stop to look at what is in doubt


def renewal_batch_size_for(requests_per_second: float) -> int:
    """As many contracts as we can renew in BATCH_SECONDS."""
    return ceil(requests_per_second * BATCH_SECONDS / CALLS_PER_CONTRACT)


RENEWAL_BATCH_SIZE = renewal_batch_size_for(REQUESTS_PER_SECOND)  # 100

# We assume that the Platform gives up after 30 seconds. We wait a bit longer to hear its answer.
ANSWER_TIMEOUT = timedelta(seconds=35)
# A new contract can take a minute to appear in a GET. The other minute is margin.
WAIT_BEFORE_CHECKING = timedelta(minutes=2)
