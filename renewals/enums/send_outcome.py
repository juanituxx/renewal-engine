"""How one POST ended."""

from enum import StrEnum


class SendOutcome(StrEnum):
    """What we know about the POST. With no outcome, it is in flight or was interrupted."""

    CREATED = "CREATED"  # 201
    UNCERTAIN = "UNCERTAIN"  # no clear answer: the contract may exist
    REJECTED = "REJECTED"  # a 4xx, except 408 and 429
    THROTTLED = "THROTTLED"  # 429: nothing was created
