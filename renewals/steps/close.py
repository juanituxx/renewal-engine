"""Step 2. Close: give up, at 02:00, the cases that were not approved or not sent.

Not built. It will move them to EXPIRED with their reason: NO_TARIFF, NOT_APPROVED or NOT_SENT.
It must not touch SENDING, UNCERTAIN or MANUAL_REVIEW: only Sync can tell what those customers got.
"""


def close() -> None:
    """Nothing yet: a contract that was not sent stays APPROVED."""
