"""Price history for charts: daily prices from the provider, thinned to one close per week."""

from datetime import date

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.integrations.interfaces import ProviderUnavailable, UnknownTicker
from hindsight.service.errors import NotFound, PriceProviderUnavailable
from hindsight.service.market_data import PricesFor


class PriceService:
    """Use case: weekly adjusted closes for one ticker, for the report charts."""

    def __init__(self, prices_for: PricesFor, today: date | None = None) -> None:
        """prices_for: each user's market-data provider (see market_data.py). today: for tests."""
        self._prices_for = prices_for
        self._today = today

    def weekly(self, user_id: str, ticker: str, start: date) -> tuple[PriceSource, list[PriceBar]]:
        """The last trading day of each week from `start` to today (oldest first), and their source.

        The source is shown to users, so demo prices are never mistaken for real ones.
        """
        prices = self._prices_for(user_id)
        try:
            bars = prices.daily_bars(ticker, start, self._today or date.today())
        except UnknownTicker as error:
            raise NotFound(f"No prices for {ticker}") from error
        except ProviderUnavailable as error:
            raise PriceProviderUnavailable() from error
        weekly: dict[tuple[int, int], PriceBar] = {}
        for bar in bars:
            weekly[bar.day.isocalendar()[:2]] = bar  # later days of the same week overwrite earlier ones
        return prices.source, list(weekly.values())
