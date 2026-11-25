"""A read-through cache in front of the price provider (the spec's "stability measure": a cache).

Why: valuing a portfolio needs every ticker's daily prices. Asking Tiingo each time would be slow
and would hit its rate limit (about 50 requests an hour on the free plan), so answers are kept in
the price_cache table for FRESH_FOR.

Rules:
  fresh copy covers the request   -> answer from the cache, no provider call
  missing, too old, or too short  -> ask the provider, store the answer, return it
  provider down, old copy exists  -> serve the old copy (stale beats nothing); otherwise re-raise

It is itself a PriceProvider, so the services and the worker use it without knowing it is there.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from hindsight.domain.models import CachedBars, PriceBar
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable
from hindsight.repositories.interfaces import UnitOfWork

# Daily closes change once a day; a few hours keeps prices current enough and the provider calm.
FRESH_FOR = timedelta(hours=6)


def _between(bars: list[PriceBar], start: date, end: date) -> list[PriceBar]:
    """The bars from start to end, inclusive."""
    return [bar for bar in bars if start <= bar.day <= end]


class CachedPriceProvider(PriceProvider):
    """Wraps a real provider and remembers its answers in the database."""

    def __init__(
        self,
        provider: PriceProvider,
        uow_factory: Callable[[], UnitOfWork],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """provider: Tiingo or demo. uow_factory: transactions for the cache table. clock: for tests."""
        self._provider = provider
        self._uow_factory = uow_factory
        self._clock = clock
        self.source = provider.source

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """Every trading day from start to end, from the cache when it is fresh enough."""
        with self._uow_factory() as uow:
            cached = uow.price_cache.get(ticker, self.source.value)
        now = self._clock()
        covers = cached is not None and cached.start <= start and cached.end >= end
        if covers and now - cached.fetched_at < FRESH_FOR:
            return _between(cached.bars, start, end)

        # Fetch the wider range, so one call also serves the older dates we already had.
        fetch_from = min(start, cached.start) if cached else start
        try:
            bars = self._provider.daily_bars(ticker, fetch_from, end)
        except ProviderUnavailable:
            if cached is not None and cached.start <= start:
                return _between(cached.bars, start, end)  # stale, but better than an error
            raise
        with self._uow_factory() as uow:
            uow.price_cache.put(CachedBars(ticker, self.source, fetch_from, end, now, bars))
            uow.commit()
        return _between(bars, start, end)
