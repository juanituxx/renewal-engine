"""Step 6. Sync: find out which new contract each customer really has.

Not built. From 02:00 to 23:00 it will look at the customers not confirmed as renewed, each one
once an hour, until a contract appears. A batch is up to 100 customers. If the contract is ours,
RENEWED. If it is the default, EXPIRED. A rejected case stays in MANUAL_REVIEW: only the applied
tariff is saved. It only reads, so it never causes a retry.

If customers could cancel, it would also look for cancelled contracts whose renewal is still
there. That needs a ticket, because the API can't cancel, so the case goes to MANUAL_REVIEW. If
the renewal is cancelled too, or never existed, the case goes to CANCELLED.

If a contract could appear at any time, it would also look for duplicates. See
docs/ALTERNATIVES.md.
"""


async def sync() -> None:
    """Nothing yet: a case that is uncertain at 01:55 stays UNCERTAIN."""
