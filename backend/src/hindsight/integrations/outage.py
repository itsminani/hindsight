"""A price provider that is always down: for demonstrating failure handling, never for production.

Turn it on with HINDSIGHT_SIMULATE_PRICE_OUTAGE=true (see the README), and every price lookup fails
the way a real outage would (ProviderUnavailable). What you can then show:
  - the worker retries a report with backoff (10, 20, 40, 80 s) and, after 5 tries, fails it and
    releases the held credits (compensation); turn the switch off before that and the next retry succeeds
  - valuations keep working from the price cache (stale prices beat no prices)
  - the add-lot preview answers 503 price_provider_unavailable for tickers that aren't cached
"""

from datetime import date

from hindsight.domain.models import PriceBar
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable


class OutagePriceProvider(PriceProvider):
    """Wraps the real provider (to keep its source label) and fails every call."""

    def __init__(self, real: PriceProvider) -> None:
        """real: the provider this one stands in for."""
        self.source = real.source

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """Always raise ProviderUnavailable, like a provider that times out."""
        raise ProviderUnavailable("simulated outage (HINDSIGHT_SIMULATE_PRICE_OUTAGE is on)")
