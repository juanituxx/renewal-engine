"""Why a case is EXPIRED or in MANUAL_REVIEW.

Only POST_REJECTED is set today. The rest are for Close and Sync, which are not built yet.
"""

from enum import StrEnum


class RenewalStatusReason(StrEnum):
    """The reason next to the status. docs/DESIGN_DETAILS.md says who sets each one."""

    # EXPIRED: the customer gets the default tariff
    NO_TARIFF = "NO_TARIFF"  # there was nothing to approve
    NOT_APPROVED = "NOT_APPROVED"  # Pricing didn't approve it by 01:55
    NOT_SENT = "NOT_SENT"  # approved, but there was no time to send it, or to send it again
    DEFAULT_APPLIED = "DEFAULT_APPLIED"  # our last POST got no clear answer, and created nothing

    # MANUAL_REVIEW
    POST_REJECTED = "POST_REJECTED"  # the Platform refused it. The case stays here
    NO_FOLLOW_ON = "NO_FOLLOW_ON"  # no new contract by 08:00: the Platform's job failed

    # MANUAL_REVIEW, but only if one of our assumptions is wrong
    DUPLICATE = "DUPLICATE"  # two new contracts, or more
    UNKNOWN_FOLLOW_ON = "UNKNOWN_FOLLOW_ON"  # its tariff is neither ours nor the default
    CANCELLED_AFTER_RENEWAL = "CANCELLED_AFTER_RENEWAL"  # the renewal is still there
