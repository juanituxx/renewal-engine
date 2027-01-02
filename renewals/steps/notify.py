"""Step 7. Notify: tell customers their new price at least 30 days before it applies.

Not built. It will send the notices that are waiting, for our tariff or for the default. A
RENEWED case moves to NOTIFIED. An EXPIRED or MANUAL_REVIEW one stays as it is, to keep its reason.
"""


async def notify() -> None:
    """Nothing yet: a renewed case stays RENEWED."""
