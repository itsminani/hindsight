"""PostgreSQL implementations of the repository interfaces, using SQLAlchemy.

Each repository converts between table rows (orm.py) and domain objects (domain/models.py),
so nothing above this layer ever sees a SQLAlchemy object.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Self

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hindsight.domain.ids import new_id
from hindsight.domain.models import (
    CachedBars,
    Job,
    Membership,
    Plan,
    PlanKind,
    Portfolio,
    Position,
    PriceBar,
    PriceSource,
    Report,
    ReportItem,
    ReportStatus,
    Role,
    StoredResponse,
    User,
)
from hindsight.repositories import orm
from hindsight.repositories.db import Database
from hindsight.repositories.interfaces import (
    EmailAlreadyUsed,
    IdempotencyStore,
    JobQueue,
    KeyAlreadyUsed,
    PlanRepository,
    PortfolioRepository,
    PriceCacheRepository,
    ReportRepository,
    UnitOfWork,
    UserRepository,
)


def _to_user(row: orm.User) -> User:
    """Table row -> domain User."""
    return User(id=row.id, email=row.email, password_hash=row.password_hash)


def _to_plan(row: orm.Plan) -> Plan:
    """Table row -> domain Plan."""
    return Plan(
        id=row.id,
        owner_id=row.owner_id,
        kind=PlanKind(row.kind),
        credits_available=row.credits_available,
        credits_held=row.credits_held,
    )


def _to_position(row: orm.Position) -> Position:
    """Table row -> domain Position."""
    return Position(
        id=row.id, ticker=row.ticker, shares=row.shares, buy_date=row.buy_date, sell_date=row.sell_date
    )


class PostgresUserRepository(UserRepository):
    """Users stored in the users table."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def get(self, user_id: str) -> User | None:
        """Return the user with this ID, or None."""
        row = self._s.get(orm.User, user_id)
        return _to_user(row) if row else None

    def get_by_email(self, email: str) -> User | None:
        """Return the user with this email (emails are stored lower-case), or None."""
        row = self._s.scalar(select(orm.User).where(orm.User.email == email.lower()))
        return _to_user(row) if row else None

    def add(self, user: User) -> None:
        """Insert a new user, with the email lower-cased.

        The unique constraint on email is the final judge: if a concurrent sign-up inserted the same
        email first, it refuses this row and we raise EmailAlreadyUsed.
        """
        self._s.add(orm.User(id=user.id, email=user.email.lower(), password_hash=user.password_hash))
        try:
            self._s.flush()
        except IntegrityError as error:
            if getattr(error.orig.diag, "constraint_name", None) == "uq_users_email":
                raise EmailAlreadyUsed(user.email) from error
            raise

    def get_tiingo_key(self, user_id: str) -> str | None:
        """Return the sealed (encrypted) key from users.tiingo_key_sealed, or None."""
        return self._s.scalar(select(orm.User.tiingo_key_sealed).where(orm.User.id == user_id))

    def set_tiingo_key(self, user_id: str, sealed: str | None) -> None:
        """Write users.tiingo_key_sealed (None clears it). Only the encrypted form ever reaches the table."""
        self._s.execute(update(orm.User).where(orm.User.id == user_id).values(tiingo_key_sealed=sealed))

    def lock(self, user_id: str) -> None:
        """SELECT ... FOR UPDATE on the user's row; held until the unit of work ends."""
        self._s.execute(select(orm.User.id).where(orm.User.id == user_id).with_for_update())

    def free_stocks(self, user_id: str) -> set[str]:
        """Tickers in free_stocks for this user."""
        return set(self._s.scalars(select(orm.FreeStock.ticker).where(orm.FreeStock.user_id == user_id)))

    def add_free_stock(self, user_id: str, ticker: str) -> None:
        """Insert one free_stocks row (the caller holds the user's lock)."""
        self._s.add(orm.FreeStock(user_id=user_id, ticker=ticker))
        self._s.flush()

    def remove_free_stock(self, user_id: str, ticker: str) -> None:
        """Delete one free_stocks row, if it is there."""
        self._s.execute(
            delete(orm.FreeStock).where(orm.FreeStock.user_id == user_id, orm.FreeStock.ticker == ticker)
        )

    def uses_demo_prices(self, user_id: str) -> bool:
        """users.use_demo_prices (False for an unknown user)."""
        return bool(self._s.scalar(select(orm.User.use_demo_prices).where(orm.User.id == user_id)))

    def set_demo_prices(self, user_id: str, enabled: bool) -> None:
        """Write users.use_demo_prices."""
        self._s.execute(update(orm.User).where(orm.User.id == user_id).values(use_demo_prices=enabled))


class PostgresPlanRepository(PlanRepository):
    """Plans and memberships stored in the plans and plan_members tables."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def get(self, plan_id: str) -> Plan | None:
        """Return the plan without locking it, or None."""
        row = self._s.get(orm.Plan, plan_id)
        return _to_plan(row) if row else None

    def get_for_update(self, plan_id: str) -> Plan | None:
        """Return the plan and lock its row (SELECT ... FOR UPDATE) until commit or rollback.

        populate_existing makes SQLAlchemy use the freshly locked values even if this session
        had already loaded the row earlier.
        """
        row = self._s.scalar(
            select(orm.Plan)
            .where(orm.Plan.id == plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return _to_plan(row) if row else None

    def add(self, plan: Plan) -> None:
        """Insert a new plan."""
        self._s.add(
            orm.Plan(
                id=plan.id,
                owner_id=plan.owner_id,
                kind=plan.kind.value,
                credits_available=plan.credits_available,
                credits_held=plan.credits_held,
            )
        )
        self._s.flush()

    def save(self, plan: Plan) -> None:
        """Write back the plan's credit balances. The CHECK constraints refuse negative values."""
        row = self._s.get(orm.Plan, plan.id)
        if row is None:
            raise LookupError(f"plan {plan.id} does not exist")
        row.credits_available = plan.credits_available
        row.credits_held = plan.credits_held
        self._s.flush()

    def membership_of(self, user_id: str) -> Membership | None:
        """Return the user's plan and role, or None if they belong to no plan."""
        row = self._s.get(orm.PlanMember, user_id)
        return Membership(user_id=row.user_id, plan_id=row.plan_id, role=Role(row.role)) if row else None

    def set_membership(self, membership: Membership) -> None:
        """Insert or replace the user's membership (user_id is the primary key: one plan at a time)."""
        row = self._s.get(orm.PlanMember, membership.user_id)
        if row is None:
            self._s.add(
                orm.PlanMember(
                    user_id=membership.user_id, plan_id=membership.plan_id, role=membership.role.value
                )
            )
        else:
            row.plan_id = membership.plan_id
            row.role = membership.role.value
            row.joined_at = func.now()
        self._s.flush()

    def count_members(self, plan_id: str) -> int:
        """Return how many users belong to the plan."""
        return (
            self._s.scalar(
                select(func.count()).select_from(orm.PlanMember).where(orm.PlanMember.plan_id == plan_id)
            )
            or 0
        )

    def personal_plan_of(self, user_id: str) -> Plan | None:
        """Return the user's personal plan, or None."""
        row = self._s.scalar(
            select(orm.Plan).where(orm.Plan.owner_id == user_id, orm.Plan.kind == PlanKind.PERSONAL.value)
        )
        return _to_plan(row) if row else None


class PostgresPortfolioRepository(PortfolioRepository):
    """Portfolios and positions stored in the portfolios and positions tables."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def _positions_by_portfolio(self, portfolio_ids: list[str]) -> dict[str, list[Position]]:
        """Load the positions of many portfolios in ONE query (avoids the N+1 problem, Ch6 p.87)."""
        result: dict[str, list[Position]] = {pid: [] for pid in portfolio_ids}
        if not portfolio_ids:
            return result
        rows = self._s.scalars(
            select(orm.Position)
            .where(orm.Position.portfolio_id.in_(portfolio_ids))
            .order_by(orm.Position.buy_date, orm.Position.id)
        )
        for row in rows:
            result[row.portfolio_id].append(_to_position(row))
        return result

    def _to_portfolio(self, row: orm.Portfolio, positions: list[Position]) -> Portfolio:
        """Table row + its positions -> domain Portfolio."""
        return Portfolio(
            id=row.id, owner_id=row.owner_id, name=row.name, created_at=row.created_at, positions=positions
        )

    def get(self, portfolio_id: str) -> Portfolio | None:
        """Return the portfolio with its positions, or None."""
        row = self._s.get(orm.Portfolio, portfolio_id)
        if row is None:
            return None
        return self._to_portfolio(row, self._positions_by_portfolio([row.id])[row.id])

    def list_for_owner(self, owner_id: str) -> list[Portfolio]:
        """Return the owner's portfolios (oldest first), each with its positions: 2 queries in total."""
        rows = list(
            self._s.scalars(
                select(orm.Portfolio)
                .where(orm.Portfolio.owner_id == owner_id)
                .order_by(orm.Portfolio.created_at, orm.Portfolio.id)
            )
        )
        positions = self._positions_by_portfolio([r.id for r in rows])
        return [self._to_portfolio(r, positions[r.id]) for r in rows]

    def add(self, portfolio: Portfolio) -> Portfolio:
        """Insert a new portfolio (and any positions it already has); returns it with created_at."""
        row = orm.Portfolio(id=portfolio.id, owner_id=portfolio.owner_id, name=portfolio.name)
        self._s.add(row)
        self._s.flush()
        self._s.refresh(row)  # read back created_at, which PostgreSQL filled in
        for position in portfolio.positions:
            self.add_position(portfolio.id, position)
        return self._to_portfolio(row, list(portfolio.positions))

    def add_position(self, portfolio_id: str, position: Position) -> None:
        """Insert a new position into the portfolio."""
        self._s.add(
            orm.Position(
                id=position.id,
                portfolio_id=portfolio_id,
                ticker=position.ticker,
                shares=position.shares,
                buy_date=position.buy_date,
                sell_date=position.sell_date,
            )
        )
        self._s.flush()


class PostgresReportRepository(ReportRepository):
    """Reports stored in the reports and report_items tables."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def add(self, report: Report) -> Report:
        """Insert the report and one report_items row per position; returns it with created_at."""
        row = orm.Report(
            id=report.id,
            portfolio_id=report.portfolio_id,
            requested_by=report.requested_by,
            plan_id=report.plan_id,
            status=report.status.value,
            credits_held=report.credits_held,
            credits_charged=report.credits_charged,
        )
        self._s.add(row)
        self._s.flush()
        self._s.add_all(orm.ReportItem(report_id=report.id, position_id=i.position_id) for i in report.items)
        self._s.flush()
        self._s.refresh(row)
        report.created_at = row.created_at
        return report

    def get(self, report_id: str) -> Report | None:
        """Return the report with its items (ticker and shares come from the positions table)."""
        row = self._s.get(orm.Report, report_id)
        if row is None:
            return None
        items = self._s.execute(
            select(orm.ReportItem, orm.Position.ticker, orm.Position.shares)
            .join(orm.Position, orm.Position.id == orm.ReportItem.position_id)
            .where(orm.ReportItem.report_id == report_id)
            .order_by(orm.Position.ticker, orm.Position.id)
        )
        return Report(
            id=row.id,
            portfolio_id=row.portfolio_id,
            requested_by=row.requested_by,
            plan_id=row.plan_id,
            credits_held=row.credits_held,
            status=ReportStatus(row.status),
            credits_charged=row.credits_charged,
            failure_reason=row.failure_reason,
            created_at=row.created_at,
            completed_at=row.completed_at,
            price_source=row.price_source,
            items=[
                ReportItem(item.position_id, ticker, shares, item.sold_for, item.worth_today, item.difference)
                for item, ticker, shares in items
            ],
        )

    def list_for_requester(self, user_id: str, limit: int) -> list[Report]:
        """The user's reports, newest first (one query for the IDs, then each report with its items)."""
        ids = self._s.scalars(
            select(orm.Report.id)
            .where(orm.Report.requested_by == user_id)
            .order_by(orm.Report.created_at.desc(), orm.Report.id)
            .limit(limit)
        ).all()
        return [self.get(report_id) for report_id in ids]

    def save_outcome(self, report: Report) -> None:
        """Update the report row and fill in each item's money values."""
        self._s.execute(
            update(orm.Report)
            .where(orm.Report.id == report.id)
            .values(
                status=report.status.value,
                credits_charged=report.credits_charged,
                failure_reason=report.failure_reason,
                price_source=report.price_source,
                completed_at=func.now(),
            )
        )
        for item in report.items:
            self._s.execute(
                update(orm.ReportItem)
                .where(orm.ReportItem.report_id == report.id, orm.ReportItem.position_id == item.position_id)
                .values(sold_for=item.sold_for, worth_today=item.worth_today, difference=item.difference)
            )
        self._s.flush()


class PostgresJobQueue(JobQueue):
    """Jobs stored in the jobs table, picked up later by the worker."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session, so the job commits with the business change or not at all."""
        self._s = session

    def enqueue_report(self, report_id: str) -> str:
        """Insert a queued job for the report; returns its ID."""
        job_id = new_id("job")
        self._s.add(orm.Job(id=job_id, report_id=report_id))
        self._s.flush()
        return job_id

    def claim_next(self, stale_after_seconds: int) -> Job | None:
        """Lock the oldest due job with SKIP LOCKED (other workers skip it instead of waiting)."""
        row = self._s.execute(
            text(
                """
                UPDATE jobs SET status = 'running', locked_at = now(), attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM jobs
                    WHERE (status = 'queued' AND run_after <= now())
                       OR (status = 'running' AND locked_at < now() - make_interval(secs => :stale))
                    ORDER BY run_after
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                RETURNING id, report_id, attempts
                """
            ),
            {"stale": stale_after_seconds},
        ).one_or_none()
        return Job(row.id, row.report_id, row.attempts) if row else None

    def finish(self, job_id: str) -> None:
        """Mark the job done."""
        self._s.execute(update(orm.Job).where(orm.Job.id == job_id).values(status="done", last_error=None))

    def retry_later(self, job_id: str, delay_seconds: int, error: str) -> None:
        """Back to the queue, due again after the delay."""
        self._s.execute(
            update(orm.Job)
            .where(orm.Job.id == job_id)
            .values(
                status="queued",
                run_after=func.now() + timedelta(seconds=delay_seconds),
                locked_at=None,
                last_error=error[:500],
            )
        )

    def fail(self, job_id: str, error: str) -> None:
        """Give up on the job."""
        self._s.execute(
            update(orm.Job).where(orm.Job.id == job_id).values(status="failed", last_error=error[:500])
        )


class PostgresIdempotencyStore(IdempotencyStore):
    """Saved responses in the idempotency_keys table, keyed by (user, key)."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def get(self, user_id: str, key: str) -> StoredResponse | None:
        """Return the saved response for this user's key, or None."""
        row = self._s.get(orm.IdempotencyKey, (user_id, key))
        if row is None:
            return None
        return StoredResponse(row.request_hash, row.response_status, row.response_body)

    def put(self, user_id: str, key: str, response: StoredResponse) -> None:
        """Insert the response. If a concurrent request inserted the same key first, the primary key
        refuses this one and we raise KeyAlreadyUsed (the caller rolls back and replays theirs)."""
        self._s.add(
            orm.IdempotencyKey(
                user_id=user_id,
                key=key,
                request_hash=response.request_hash,
                response_status=response.status,
                response_body=response.body,
            )
        )
        try:
            self._s.flush()
        except IntegrityError as error:
            if getattr(error.orig.diag, "constraint_name", None) == "pk_idempotency_keys":
                raise KeyAlreadyUsed(key) from error
            raise


class PostgresPriceCache(PriceCacheRepository):
    """Cached daily prices in the price_cache table (bars stored as JSON strings to keep decimals exact)."""

    def __init__(self, session: Session) -> None:
        """session: the unit of work's session; this repository never commits by itself."""
        self._s = session

    def get(self, ticker: str, source: str) -> CachedBars | None:
        """Return the cached bars for this ticker and provider, or None."""
        row = self._s.get(orm.PriceCache, (ticker, source))
        if row is None:
            return None
        bars = [PriceBar(date.fromisoformat(d), Decimal(c), Decimal(a)) for d, c, a in row.bars]
        return CachedBars(
            row.ticker, PriceSource(row.source), row.start_day, row.end_day, row.fetched_at, bars
        )

    def put(self, cached: CachedBars) -> None:
        """Insert or replace the row in one statement (INSERT ... ON CONFLICT DO UPDATE), so two
        requests caching the same ticker at once can't fail on the primary key."""
        values = {
            "ticker": cached.ticker,
            "source": cached.source.value,
            "start_day": cached.start,
            "end_day": cached.end,
            "fetched_at": cached.fetched_at,
            "bars": [[b.day.isoformat(), str(b.close), str(b.adj_close)] for b in cached.bars],
        }
        statement = insert(orm.PriceCache).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["ticker", "source"],
            set_={k: statement.excluded[k] for k in ("start_day", "end_day", "fetched_at", "bars")},
        )
        self._s.execute(statement)


class PostgresUnitOfWork(UnitOfWork):
    """A unit of work over one SQLAlchemy session = one PostgreSQL transaction.

    .NET equivalent: a scoped DbContext, where SaveChanges() is commit().
    """

    def __init__(self, database: Database) -> None:
        """database: the shared connection pool."""
        self._database = database
        self._session: Session | None = None

    def __enter__(self) -> Self:
        """Open a session and attach the repositories to it."""
        self._session = self._database.new_session()
        self.users = PostgresUserRepository(self._session)
        self.plans = PostgresPlanRepository(self._session)
        self.portfolios = PostgresPortfolioRepository(self._session)
        self.reports = PostgresReportRepository(self._session)
        self.jobs = PostgresJobQueue(self._session)
        self.idempotency = PostgresIdempotencyStore(self._session)
        self.price_cache = PostgresPriceCache(self._session)
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Roll back whatever was not committed, then return the connection to the pool."""
        session = self._require_session()
        session.rollback()
        session.close()
        self._session = None

    def commit(self) -> None:
        """Commit the transaction."""
        self._require_session().commit()

    def _require_session(self) -> Session:
        """The open session; using the unit of work outside a `with` block is a programming error."""
        if self._session is None:
            raise RuntimeError("use the unit of work inside a `with` block")
        return self._session
