"""Real market data from Tiingo (https://www.tiingo.com), with a user's own key or the server's.

Endpoint: GET /tiingo/daily/{ticker}/prices?startDate=...&endDate=...
Each row has `close` (the real price that day) and `adjClose` (adjusted for later splits and
dividends), which is exactly what the hindsight calculation needs.

The key travels in the Authorization header of each request (never in the URL, so it can't end up
in access logs), which lets every user's provider share one connection pool.
"""

import logging
from datetime import date
from decimal import Decimal

import httpx

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable, UnknownTicker

log = logging.getLogger(__name__)
BASE_URL = "https://api.tiingo.com"


def new_client() -> httpx.Client:
    """An HTTP connection pool for Tiingo. Short timeouts: a slow provider must not block for long."""
    return httpx.Client(base_url=BASE_URL, timeout=httpx.Timeout(5.0, connect=3.0))


class TiingoPriceProvider(PriceProvider):
    """Daily prices from Tiingo, with one API key (a user's own, or the server's)."""

    source = PriceSource.TIINGO

    def __init__(self, api_key: str, client: httpx.Client | None = None) -> None:
        """api_key: the Tiingo token (a secret). client: a shared pool (new_client) or a test fake."""
        self._client = client or new_client()
        self._headers = {"Authorization": f"Token {api_key}", "Accept": "application/json"}

    def key_works(self) -> bool:
        """Ask Tiingo whether the key is valid, with one cheap call (a stock's description).

        200 -> True; 401/403 (Tiingo says "Invalid token.") -> False; anything else -> ProviderUnavailable,
        because then we simply don't know yet.
        """
        try:
            response = self._client.get("/tiingo/daily/spy", headers=self._headers)
        except httpx.HTTPError as error:
            raise ProviderUnavailable(f"Tiingo request failed: {error.__class__.__name__}") from error
        if response.status_code in (401, 403):
            return False
        if response.status_code != 200:
            raise ProviderUnavailable(f"Tiingo answered {response.status_code}")
        return True

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """Every trading day between start and end.

        404 -> UnknownTicker; timeouts, errors and unreadable data -> ProviderUnavailable.
        """
        try:
            response = self._client.get(
                f"/tiingo/daily/{ticker.lower()}/prices",
                params={"startDate": start.isoformat(), "endDate": end.isoformat()},
                headers=self._headers,
            )
        except httpx.HTTPError as error:
            raise ProviderUnavailable(f"Tiingo request failed: {error.__class__.__name__}") from error

        if response.status_code == 404:
            raise UnknownTicker(ticker)
        if response.status_code != 200:
            log.warning("tiingo error", extra={"status": response.status_code, "ticker": ticker})
            raise ProviderUnavailable(f"Tiingo answered {response.status_code}")

        try:
            return [
                PriceBar(
                    date.fromisoformat(row["date"][:10]),
                    Decimal(str(row["close"])),
                    Decimal(str(row["adjClose"])),
                )
                for row in response.json()
            ]
        except (ValueError, KeyError, TypeError) as error:
            raise ProviderUnavailable("Tiingo sent data we could not read") from error
