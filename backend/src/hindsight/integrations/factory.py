"""Choose the price provider from settings: Tiingo with an API key, demo prices without one.

With HINDSIGHT_SIMULATE_PRICE_OUTAGE=true (demos only), the chosen provider is replaced by one that
always fails, to show retries, backoff, the stale cache and compensation.
"""

from hindsight.config import Settings
from hindsight.integrations.demo_prices import DemoPriceProvider
from hindsight.integrations.interfaces import PriceProvider
from hindsight.integrations.outage import OutagePriceProvider
from hindsight.integrations.tiingo import TiingoPriceProvider


def price_provider_from(settings: Settings) -> PriceProvider:
    """The provider the API and the worker share. Logged at startup so it's never a surprise."""
    real: PriceProvider = (
        TiingoPriceProvider(settings.tiingo_api_key) if settings.tiingo_api_key else DemoPriceProvider()
    )
    if settings.simulate_price_outage:
        if settings.env.lower() in {"prod", "production"}:
            raise RuntimeError("HINDSIGHT_SIMULATE_PRICE_OUTAGE is for demos; refusing it in production")
        return OutagePriceProvider(real)
    return real
