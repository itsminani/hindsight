"""Portfolio valuation use case: load the caller's portfolio, fetch prices, do the money math.

Unlike reports, this is free and synchronous: it only reads prices (cached, see price_cache.py),
it never charges credits, so there is nothing to keep safe across retries.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.domain.valuation import PortfolioValue, value_portfolio
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable, UnknownTicker
from hindsight.repositories.interfaces import UnitOfWork
from hindsight.service.portfolios import owned_portfolio


@dataclass(frozen=True)
class Valuation:
    """A portfolio's value, and which provider the prices came from."""

    portfolio_id: str
    source: PriceSource
    result: PortfolioValue


class ValuationService:
    """Use case: what the caller's portfolio cost and is worth (404 if it isn't theirs)."""

    def __init__(
        self, uow_factory: Callable[[], UnitOfWork], prices: PriceProvider, today: date | None = None
    ) -> None:
        """uow_factory: transactions. prices: the (cached) price provider. today: fixed date for tests."""
        self._uow_factory = uow_factory
        self._prices = prices
        self._today = today

    def value(self, user_id: str, portfolio_id: str) -> Valuation:
        """Value every lot. A ticker without prices is left unpriced instead of failing the whole page."""
        with self._uow_factory() as uow:
            portfolio = owned_portfolio(uow, user_id, portfolio_id)
        today = self._today or date.today()
        bars_by_ticker: dict[str, list[PriceBar]] = {}
        for ticker in sorted({p.ticker for p in portfolio.positions}):
            first_buy = min(p.buy_date for p in portfolio.positions if p.ticker == ticker)
            try:
                # A few days early, so a buy on a weekend or holiday still finds the previous close.
                bars_by_ticker[ticker] = self._prices.daily_bars(
                    ticker, first_buy - timedelta(days=10), today
                )
            except UnknownTicker, ProviderUnavailable:
                continue  # this lot shows as "price unavailable"; the others still count
        return Valuation(
            portfolio.id, self._prices.source, value_portfolio(portfolio.positions, bars_by_ticker, today)
        )
