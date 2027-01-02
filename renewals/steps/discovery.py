"""Step 8. Discovery: open a case for each contract that ends in 31 to 45 days.

Not built. Once an hour, from 02:00 to 23:00, it will ask for each of the 15 dates page by page,
until a page has fewer than 100 contracts. A batch is up to 100 pages. If the dates are not
finished, the next pass goes on from the same pages.
"""


async def discover() -> None:
    """Nothing yet: the simulation and the tests create the cases."""
