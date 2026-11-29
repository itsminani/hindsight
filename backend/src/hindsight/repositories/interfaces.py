"""Repository interfaces (Ch6, Listing 6.1 style): what the service layer may ask of storage.

The service layer depends only on these abstract classes. Which storage stands behind them
(PostgreSQL in the app, in-memory fakes in some tests) is decided once, in main.py.
"""

from abc import ABC, abstractmethod
from typing import Self

from hindsight.domain.models import (
    CachedBars,
    Job,
    Membership,
    Plan,
    Portfolio,
    Position,
    Report,
    StoredResponse,
    User,
)


class UserRepository(ABC):
    """Home of users (created by sign-up or by the demo seed)."""

    @abstractmethod
    def get(self, user_id: str) -> User | None:
        """Return the user with this ID, or None."""

    @abstractmethod
    def get_by_email(self, email: str) -> User | None:
        """Return the user with this email (case-insensitive), or None."""

    @abstractmethod
    def add(self, user: User) -> None:
        """Store a new user. Raises EmailAlreadyUsed if another user already has this email."""

    @abstractmethod
    def get_tiingo_key(self, user_id: str) -> str | None:
        """Return the user's saved Tiingo key, still encrypted (sealed), or None."""

    @abstractmethod
    def set_tiingo_key(self, user_id: str, sealed: str | None) -> None:
        """Save the user's encrypted Tiingo key, or remove it (None)."""

    @abstractmethod
    def lock(self, user_id: str) -> None:
        """Lock the user's row until commit (SELECT ... FOR UPDATE), to serialise their free-stock claims."""

    @abstractmethod
    def free_stocks(self, user_id: str) -> set[str]:
        """The stocks this user has priced with the server's key."""

    @abstractmethod
    def add_free_stock(self, user_id: str, ticker: str) -> None:
        """Record that the user priced this stock with the server's key."""

    @abstractmethod
    def remove_free_stock(self, user_id: str, ticker: str) -> None:
        """Give a free stock back (it turned out not to exist)."""

    @abstractmethod
    def uses_demo_prices(self, user_id: str) -> bool:
        """Whether the user chose demo prices in Settings."""

    @abstractmethod
    def set_demo_prices(self, user_id: str, enabled: bool) -> None:
        """Turn the user's demo prices on or off."""


class PlanRepository(ABC):
    """Home of plans, their credits, and who belongs to which plan."""

    @abstractmethod
    def get(self, plan_id: str) -> Plan | None:
        """Return the plan, or None. Plain read, no lock."""

    @abstractmethod
    def get_for_update(self, plan_id: str) -> Plan | None:
        """Return the plan and lock its row until the transaction ends (SELECT ... FOR UPDATE).

        Any other transaction asking for the same plan waits here, so two requests can never
        both spend the same credits (Ch7).
        """

    @abstractmethod
    def add(self, plan: Plan) -> None:
        """Store a new plan."""

    @abstractmethod
    def save(self, plan: Plan) -> None:
        """Write back a plan's credit balances."""

    @abstractmethod
    def membership_of(self, user_id: str) -> Membership | None:
        """Return which plan the user belongs to and their role, or None."""

    @abstractmethod
    def set_membership(self, membership: Membership) -> None:
        """Put a user on a plan, replacing their previous membership (one plan at a time)."""

    @abstractmethod
    def count_members(self, plan_id: str) -> int:
        """Return how many users belong to the plan."""

    @abstractmethod
    def personal_plan_of(self, user_id: str) -> Plan | None:
        """Return the user's personal plan (where they go back to when removed from a shared plan)."""


class PortfolioRepository(ABC):
    """Home of portfolios and their positions, loaded and saved together."""

    @abstractmethod
    def get(self, portfolio_id: str) -> Portfolio | None:
        """Return the portfolio with its positions, or None."""

    @abstractmethod
    def list_for_owner(self, owner_id: str) -> list[Portfolio]:
        """Return the owner's portfolios with their positions, oldest first."""

    @abstractmethod
    def add(self, portfolio: Portfolio) -> Portfolio:
        """Store a new portfolio; returns it with database-filled fields (created_at)."""

    @abstractmethod
    def add_position(self, portfolio_id: str, position: Position) -> None:
        """Store a new position in an existing portfolio."""


class ReportRepository(ABC):
    """Home of hindsight reports and their items."""

    @abstractmethod
    def add(self, report: Report) -> Report:
        """Store a new report with its items; returns it with database-filled fields (created_at)."""

    @abstractmethod
    def get(self, report_id: str) -> Report | None:
        """Return the report with its items, or None."""

    @abstractmethod
    def list_for_requester(self, user_id: str, limit: int) -> list[Report]:
        """The reports this user requested, newest first, with their items."""

    @abstractmethod
    def save_outcome(self, report: Report) -> None:
        """Write back a finished report: status, credits charged, failure reason, prices and results."""


class JobQueue(ABC):
    """The outbox: background work recorded in the same transaction as the business change (Ch9)."""

    @abstractmethod
    def enqueue_report(self, report_id: str) -> str:
        """Queue the job that will compute this report; returns the job ID."""

    @abstractmethod
    def claim_next(self, stale_after_seconds: int) -> Job | None:
        """Take the next due job (or one whose worker died) and mark it running; None if there is none.

        Uses FOR UPDATE SKIP LOCKED, so several workers never take the same job.
        """

    @abstractmethod
    def finish(self, job_id: str) -> None:
        """Mark the job done."""

    @abstractmethod
    def retry_later(self, job_id: str, delay_seconds: int, error: str) -> None:
        """Put the job back in the queue, due again after the delay."""

    @abstractmethod
    def fail(self, job_id: str, error: str) -> None:
        """Give up on the job for good."""


class IdempotencyStore(ABC):
    """Home of the Ch3 promise: one attempt, one outcome. Keys are private to each user."""

    @abstractmethod
    def get(self, user_id: str, key: str) -> StoredResponse | None:
        """Return the response saved for this user's key, or None."""

    @abstractmethod
    def put(self, user_id: str, key: str, response: StoredResponse) -> None:
        """Save the response for this user's key. Raises KeyAlreadyUsed if it is already taken."""


class EmailAlreadyUsed(Exception):
    """Another user already has this email (for example, two sign-ups raced for the same address)."""


class PriceCacheRepository(ABC):
    """Home of the cached daily prices (copies of the provider's answers)."""

    @abstractmethod
    def get(self, ticker: str, source: str) -> CachedBars | None:
        """Return the cached bars for this ticker from this provider, or None."""

    @abstractmethod
    def put(self, cached: CachedBars) -> None:
        """Store these bars, replacing any older copy for the same ticker and provider."""


class KeyAlreadyUsed(Exception):
    """Another request saved a response for the same Idempotency-Key first (a concurrent retry)."""


class UnitOfWork(ABC):
    """One business transaction: every repository inside it commits or rolls back together.

    Usage in the service layer:
        with uow:
            plan = uow.plans.get_for_update(plan_id)
            ...
            uow.commit()
    Leaving the block without commit() rolls everything back.
    """

    users: UserRepository
    plans: PlanRepository
    portfolios: PortfolioRepository
    reports: ReportRepository
    jobs: JobQueue
    idempotency: IdempotencyStore
    price_cache: PriceCacheRepository

    @abstractmethod
    def __enter__(self) -> Self:
        """Start the transaction."""

    @abstractmethod
    def __exit__(self, *exc_info: object) -> None:
        """End the transaction, rolling back anything not committed."""

    @abstractmethod
    def commit(self) -> None:
        """Make every change in this transaction permanent."""
