"""The status of a renewal case.

DETECTED, PROPOSED, NOTIFIED, EXPIRED and CANCELLED are set by steps that are not built yet.
"""

from enum import StrEnum


class RenewalStatus(StrEnum):
    """How far a case has got. It says which step has to look at it next."""

    DETECTED = "DETECTED"  # it has no tariff yet
    PROPOSED = "PROPOSED"  # it has a recommended one: Pricing has to approve
    APPROVED = "APPROVED"  # it can be sent
    SENDING = "SENDING"  # its POST is about to leave, or in flight
    UNCERTAIN = "UNCERTAIN"  # a POST left, and we don't know if it created the contract
    RENEWED = "RENEWED"  # the renewal contract exists
    NOTIFIED = "NOTIFIED"  # and the customer has been told
    EXPIRED = "EXPIRED"  # our tariff was not applied
    MANUAL_REVIEW = "MANUAL_REVIEW"  # a person has to look: no step moves it on
    CANCELLED = "CANCELLED"  # only if customers can cancel, and we assume that they can't
