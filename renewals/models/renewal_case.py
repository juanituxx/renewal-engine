"""One contract that is due for renewal, and how far we have got with it.

The case knows its own rules: when it can be sent, and which status each change needs. Its
methods only change the object; the repository saves it.
"""

from datetime import date, datetime

from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from renewals.business_time import Deadlines
from renewals.enums import RenewalStatus, RenewalStatusReason, SendOutcome
from renewals.models.base import Base
from renewals.models.send_attempt import SendAttempt
from renewals.platform.api import Contract


class UnexpectedStatus(Exception):
    """The case is not in the status that this change needs."""


class RenewalCase(Base):
    """Our work of renewing one source contract. A row of `renewal_cases`.

    The status only changes through the methods below. `start_sending` needs APPROVED, and the
    ones that save the result of a POST need SENDING, so a case can't be sent twice by mistake.

    SQLAlchemy adds one to `version` on every save. If somebody else has saved the case since we
    read it, ours fails with `StaleDataError` instead of overwriting their change.
    """

    __tablename__ = "renewal_cases"
    # The same renewal can't be opened twice.
    __table_args__ = (UniqueConstraint("source_contract_id", "source_contract_end_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # ours: the Platform never sees it
    customer_id: Mapped[str]
    source_contract_id: Mapped[str]  # the Platform's ID of the contract that ends
    source_contract_end_date: Mapped[date]  # its last day
    renewal_business_date: Mapped[date]  # its renewal night
    recommended_tariff: Mapped[str | None]  # from the daily CSV: nothing fills it yet
    approved_tariff: Mapped[str | None]  # what Pricing decided: the only one we send
    applied_tariff: Mapped[str | None]  # what the customer got: ours, or the default
    renewal_contract_id: Mapped[str | None]  # the Platform's ID of the one that renews it
    status: Mapped[RenewalStatus]
    status_reason: Mapped[RenewalStatusReason | None]
    next_check_at: Mapped[datetime | None]  # leave the case alone until then

    # "selectin" reads them with the case, because later its database session is closed.
    send_attempts: Mapped[list[SendAttempt]] = relationship(
        lazy="selectin", order_by=SendAttempt.id
    )

    version: Mapped[int] = mapped_column()
    __mapper_args__ = {"version_id_col": version}

    # --- What we can ask a case ---

    @property
    def deadlines(self) -> Deadlines:
        """The dates and hours of this renewal."""
        return Deadlines(self.source_contract_end_date)

    def can_be_sent(self, now: datetime) -> bool:
        """Only during its renewal night, from 23:00 to 01:55."""
        return self.deadlines.renewal_starts_at <= now < self.deadlines.submission_deadline

    def find_renewal_contract(self, customer_contracts: list[Contract]) -> Contract | None:
        """The contract that starts after the source contract ends, if the customer has it."""
        for contract in customer_contracts:
            if contract.starts_on > self.source_contract_end_date:
                return contract
        return None

    def renewal_contract_exists(self, customer_contracts: list[Contract]) -> bool:
        """Is the contract that renews it already among the customer's contracts?"""
        return self.find_renewal_contract(customer_contracts) is not None

    # --- What can happen to a case ---

    def remember_renewal_contract(self, customer_contracts: list[Contract]) -> None:
        """Keep the ID and the tariff of the renewal contract, if the Platform shows it."""
        if renewal_contract := self.find_renewal_contract(customer_contracts):
            self.renewal_contract_id = renewal_contract.contract_id
            self.applied_tariff = renewal_contract.tariff_id

    def start_sending(self, now: datetime) -> None:
        """We are about to POST."""
        self._expect(RenewalStatus.APPROVED)
        self.send_attempts.append(SendAttempt(started_at=now))
        self.move_to(RenewalStatus.SENDING)

    def mark_renewed(self, renewal_contract_id: str) -> None:
        """The Platform answered 201, with the ID of the renewal contract."""
        self._finish_attempt(SendOutcome.CREATED)
        self.renewal_contract_id = renewal_contract_id
        self.applied_tariff = self.approved_tariff
        self.move_to(RenewalStatus.RENEWED)

    def mark_uncertain(self, check_at: datetime) -> None:
        """There was no clear answer: the contract may exist or not."""
        self._finish_attempt(SendOutcome.UNCERTAIN)
        self.move_to(RenewalStatus.UNCERTAIN)
        self.next_check_at = check_at

    def mark_rejected(self) -> None:
        """The Platform refused the POST, so nothing was created: a person has to look."""
        self._finish_attempt(SendOutcome.REJECTED)
        self.move_to(RenewalStatus.MANUAL_REVIEW, RenewalStatusReason.POST_REJECTED)

    def mark_throttled(self, retry_at: datetime) -> None:
        """The Platform did not process the POST, so it can be sent again."""
        self._finish_attempt(SendOutcome.THROTTLED)
        self.move_to(RenewalStatus.APPROVED)
        self.next_check_at = retry_at

    def move_to(
        self, status: RenewalStatus, status_reason: RenewalStatusReason | None = None
    ) -> None:
        """Change the status, and clear the reason and the wait of the old one.

        It doesn't check the old status: that is up to whoever calls it.
        """
        self.status = status
        self.status_reason = status_reason
        self.next_check_at = None

    def _finish_attempt(self, outcome: SendOutcome) -> None:
        """Write down how the POST in flight ended. Only a case being sent has one."""
        self._expect(RenewalStatus.SENDING)
        self.send_attempts[-1].outcome = outcome

    def _expect(self, *statuses: RenewalStatus) -> None:
        """Raise an error unless the case is in one of these statuses."""
        if self.status not in statuses:
            raise UnexpectedStatus(f"case {self.id} is {self.status}")
