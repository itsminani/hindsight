"""Portfolio valuation use case: load the caller's portfolio, fetch prices, do the money math.

Unlike reports, this is free and synchronous: it only reads prices (cached, see price_cache.py),
it never charges credits, so there is nothing to keep safe across retries.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.domain.valuation import LotValue, PortfolioValue, value_lot, value_portfolio
from hindsight.integrations.interfaces import ProviderUnavailable, UnknownTicker
from hindsight.repositories.interfaces import UnitOfWork
from hindsight.service.errors import NotFound, PriceProviderUnavailable, TiingoKeyNeeded
from hindsight.service.market_data import PricesFor
from hindsight.service.portfolios import new_position, owned_portfolio


@dataclass(frozen=True)
class Valuation:
    """A portfolio's value, and which provider the prices came from."""

    portfolio_id: str
    source: PriceSource
    result: PortfolioValue
    needs_own_key: bool = False  # some stocks went unpriced: the free stocks are used up


class ValuationService:
    """Use case: what the caller's portfolio cost and is worth (404 if it isn't theirs)."""

    def __init__(
        self, uow_factory: Callable[[], UnitOfWork], prices_for: PricesFor, today: date | None = None
    ) -> None:
        """uow_factory: transactions. prices_for: each user's (cached) price provider. today: for tests."""
        self._uow_factory = uow_factory
        self._prices_for = prices_for
        self._today = today

    def value(self, user_id: str, portfolio_id: str) -> Valuation:
        """Value every lot. A ticker without prices is left unpriced instead of failing the whole page."""
        with self._uow_factory() as uow:
            portfolio = owned_portfolio(uow, user_id, portfolio_id)
        prices = self._prices_for(user_id)
        today = self._today or date.today()
        bars_by_ticker: dict[str, list[PriceBar]] = {}
        needs_own_key = False
        for ticker in sorted({p.ticker for p in portfolio.positions}):
            first_buy = min(p.buy_date for p in portfolio.positions if p.ticker == ticker)
            try:
                # A few days early, so a buy on a weekend or holiday still finds the previous close.
                bars_by_ticker[ticker] = prices.daily_bars(ticker, first_buy - timedelta(days=10), today)
            except UnknownTicker, ProviderUnavailable:
                continue  # this lot shows as "price unavailable"; the others still count
            except TiingoKeyNeeded:
                needs_own_key = True  # unpriced, and the page asks for the user's own key
        return Valuation(
            portfolio.id,
            prices.source,
            value_portfolio(portfolio.positions, bars_by_ticker, today),
            needs_own_key,
        )

    def preview_lot(
        self, user_id: str, ticker: str, shares: int, buy_date: date, sell_date: date | None
    ) -> tuple[LotValue, PriceSource]:
        """What a lot would cost and be worth without saving it (the add-lot form), and the price source.

        Same rules as adding a lot (422 for impossible dates), 404 for an unknown ticker,
        503 when the provider is down and nothing is cached.
        """
        today = self._today or date.today()
        position = new_position(ticker, shares, buy_date, sell_date, today)
        prices = self._prices_for(user_id)
        try:
            bars = prices.daily_bars(ticker, buy_date - timedelta(days=10), today)
        except UnknownTicker as error:
            raise NotFound(f"No prices for {ticker}") from error
        except ProviderUnavailable as error:
            raise PriceProviderUnavailable() from error
        lot = value_lot(position, bars)
        if not lot.priced:
            raise NotFound(f"No prices for {ticker} on those dates")
        return lot, prices.source
