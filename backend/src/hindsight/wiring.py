"""Wiring shared by the two composition roots, main.py (the API) and worker.py (the report worker).

Like them, it is the only kind of module allowed to know every layer: it picks the concrete classes
(Tiingo or demo prices, the PostgreSQL-backed cache) behind the interfaces the services use.
"""

from collections.abc import Callable

from hindsight.config import Settings
from hindsight.integrations.factory import price_provider_from, tiingo_key_works
from hindsight.repositories.interfaces import UnitOfWork
from hindsight.service.market_data import MarketData
from hindsight.service.price_cache import CachedPriceProvider
from hindsight.service.secret_box import SecretBox


def market_data_from(settings: Settings, uow_factory: Callable[[], UnitOfWork]) -> MarketData:
    """Each user's price provider (their own Tiingo key, the server's, or demo), always behind the cache.

    The API and the worker both call this, so they pick prices the same way.
    """
    box = SecretBox(settings.require_encryption_key())

    def provider_for_key(api_key: str | None) -> CachedPriceProvider:
        """Tiingo with this key (None: the server's default), with the price cache in front."""
        return CachedPriceProvider(price_provider_from(settings, api_key), uow_factory)

    demo = CachedPriceProvider(price_provider_from(settings, demo=True), uow_factory)
    return MarketData(uow_factory, box, provider_for_key, tiingo_key_works, demo, settings.free_stocks)
