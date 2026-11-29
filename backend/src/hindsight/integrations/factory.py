"""Choose the price provider: Tiingo with an API key (a user's own or the server's), demo prices without one.

With HINDSIGHT_SIMULATE_PRICE_OUTAGE=true (demos only), the chosen provider is replaced by one that
always fails, to show retries, backoff, the stale cache and compensation.
"""

from functools import cache

import httpx

from hindsight.config import Settings
from hindsight.integrations.demo_prices import DemoPriceProvider
from hindsight.integrations.interfaces import PriceProvider
from hindsight.integrations.outage import OutagePriceProvider
from hindsight.integrations.tiingo import TiingoPriceProvider, new_client


@cache
def _tiingo_pool() -> httpx.Client:
    """One connection pool for every Tiingo call of this process, whoever's key it carries."""
    return new_client()


def price_provider_from(settings: Settings, api_key: str | None = None, demo: bool = False) -> PriceProvider:
    """The provider for one key: `api_key` (a user's own), else the server's key, else demo prices.
    demo=True: demo prices whatever the keys (a user who chose them).

    The API and the worker both build providers here, so they always agree.
    """
    key = None if demo else api_key or settings.tiingo_api_key
    real: PriceProvider = TiingoPriceProvider(key, _tiingo_pool()) if key else DemoPriceProvider()
    if settings.simulate_price_outage:
        if settings.env.lower() in {"prod", "production"}:
            raise RuntimeError("HINDSIGHT_SIMULATE_PRICE_OUTAGE is for demos; refusing it in production")
        return OutagePriceProvider(real)
    return real


def tiingo_key_works(api_key: str) -> bool:
    """Whether Tiingo accepts this key (one real call). Raises ProviderUnavailable if Tiingo can't say."""
    return TiingoPriceProvider(api_key, _tiingo_pool()).key_works()
