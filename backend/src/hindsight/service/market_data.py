"""Whose prices each user gets, and the use case for saving their own Tiingo API key.

Which provider answers a user's price lookups, in order:
  1. their own Tiingo key, saved in Settings (encrypted at rest, see secret_box.py)
  2. demo prices, if they ticked "use demo prices" in Settings
  3. the server's key (HINDSIGHT_TIINGO_API_KEY), for up to `free_stocks` different stocks per user;
     a new stock after that raises TiingoKeyNeeded ("add your own key")
  4. demo prices when the server has no key, always labelled as such

The API (valuations, previews, price charts) and the worker (reports, for the user who asked) all go
through prices_for(user_id), so a user's key is used for everything done on their behalf.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable, UnknownTicker
from hindsight.repositories.interfaces import UnitOfWork
from hindsight.service.errors import PriceProviderUnavailable, TiingoKeyNeeded, TiingoKeyRejected
from hindsight.service.secret_box import SecretBox

log = logging.getLogger(__name__)

# user id -> the price provider for that user's requests (tests pass `lambda _: fake_provider`)
PricesFor = Callable[[str], PriceProvider]


class PricesFrom(StrEnum):
    """Where a user's prices come from right now."""

    OWN_KEY = "own_key"
    SERVER_KEY = "server_key"
    DEMO = "demo"


@dataclass(frozen=True)
class TiingoKeyStatus:
    """What Settings shows: is a key saved, its last 4 characters (never the key), the source in use,
    and how many of the free stocks on the server's key are used."""

    saved: bool
    last4: str | None
    prices_from: PricesFrom
    free_stocks_used: int = 0
    free_stocks_limit: int = 0
    use_demo_prices: bool = False


class FreeStocksProvider(PriceProvider):
    """The server's provider, limited to `limit` different stocks per user (Ch7: a contended allowance).

    Claiming a new stock locks the user's row (SELECT ... FOR UPDATE), counts, and records it in one
    transaction, so two simultaneous requests can never claim stock number 11. A stock that turns out
    not to exist is given back (compensation), so a typo never uses up a free stock.
    """

    def __init__(self, inner: PriceProvider, uow_factory: Callable[[], UnitOfWork], user_id: str, limit: int):
        """inner: the server's (cached) provider. limit: free stocks per user."""
        self._inner = inner
        self._uow_factory = uow_factory
        self._user_id = user_id
        self._limit = limit
        self.source = inner.source

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """Claim the stock (if new), then fetch; give it back if the provider doesn't know it."""
        claimed = self._claim(ticker)
        try:
            return self._inner.daily_bars(ticker, start, end)
        except UnknownTicker:
            if claimed:
                with self._uow_factory() as uow:
                    uow.users.remove_free_stock(self._user_id, ticker)
                    uow.commit()
            raise

    def _claim(self, ticker: str) -> bool:
        """Record a new stock for the user; True if it was new. Raises TiingoKeyNeeded past the limit."""
        with self._uow_factory() as uow:
            uow.users.lock(self._user_id)
            used = uow.users.free_stocks(self._user_id)
            if ticker in used:
                return False
            if len(used) >= self._limit:
                raise TiingoKeyNeeded(
                    f"You've priced your {self._limit} free stocks with Hindsight's market data. "
                    "Add your own free Tiingo key in Settings, or switch to demo prices."
                )
            uow.users.add_free_stock(self._user_id, ticker)
            uow.commit()
        return True


class MarketData:
    """Use cases: pick a user's price provider; save, show or remove their own Tiingo key."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        box: SecretBox,
        provider_for_key: Callable[[str | None], PriceProvider],
        key_works: Callable[[str], bool],
        demo: PriceProvider,
        free_stocks: int = 10,
    ) -> None:
        """provider_for_key: builds a (cached) provider for a key; None means the server's default.
        key_works: asks Tiingo if a key is valid (True/False, or raises ProviderUnavailable).
        demo: the (cached) demo provider. free_stocks: stocks per user on the server's key.
        """
        self._uow_factory = uow_factory
        self._box = box
        self._provider_for_key = provider_for_key
        self._key_works = key_works
        self._demo = demo
        self._free_stocks = free_stocks
        self.default = provider_for_key(None)

    def prices_for(self, user_id: str) -> PriceProvider:
        """The provider for this user's lookups (see the order at the top of this module)."""
        key = self._own_key(user_id)
        if key:
            return self._provider_for_key(key)
        with self._uow_factory() as uow:
            demo = uow.users.uses_demo_prices(user_id)
        if demo:
            return self._demo
        if self.default.source is PriceSource.TIINGO:
            return FreeStocksProvider(self.default, self._uow_factory, user_id, self._free_stocks)
        return self.default

    def status(self, user_id: str) -> TiingoKeyStatus:
        """Whether the user saved a key, where their prices come from, and their free stocks."""
        key = self._own_key(user_id)
        with self._uow_factory() as uow:
            demo = uow.users.uses_demo_prices(user_id)
            used = len(uow.users.free_stocks(user_id))
        if key:
            prices_from = PricesFrom.OWN_KEY
        elif demo or self.default.source is not PriceSource.TIINGO:
            prices_from = PricesFrom.DEMO
        else:
            prices_from = PricesFrom.SERVER_KEY
        return TiingoKeyStatus(
            key is not None, key[-4:] if key else None, prices_from, used, self._free_stocks, demo
        )

    def set_demo_prices(self, user_id: str, enabled: bool) -> TiingoKeyStatus:
        """Switch the user to labelled demo prices (or back). Their own key, if saved, still wins."""
        with self._uow_factory() as uow:
            uow.users.set_demo_prices(user_id, enabled)
            uow.commit()
        return self.status(user_id)

    def save_key(self, user_id: str, api_key: str) -> TiingoKeyStatus:
        """Check the key with Tiingo, then store it encrypted (replacing any earlier one).

        A key Tiingo refuses is never stored (422 tiingo_key_rejected). If Tiingo can't be reached we
        can't tell, so nothing is stored and the caller may retry (503 price_provider_unavailable).
        """
        try:
            works = self._key_works(api_key)
        except ProviderUnavailable as error:
            raise PriceProviderUnavailable("We couldn't reach Tiingo to check the key. Try again.") from error
        if not works:
            raise TiingoKeyRejected("Tiingo said this key is not valid. Copy it again from tiingo.com.")
        with self._uow_factory() as uow:
            uow.users.set_tiingo_key(user_id, self._box.seal(api_key))
            uow.commit()
        log.info("tiingo key saved", extra={"user": user_id})  # never the key itself
        return self.status(user_id)

    def remove_key(self, user_id: str) -> None:
        """Forget the user's key; their prices go back to the server's default. Removing twice is fine."""
        with self._uow_factory() as uow:
            uow.users.set_tiingo_key(user_id, None)
            uow.commit()
        log.info("tiingo key removed", extra={"user": user_id})

    def _own_key(self, user_id: str) -> str | None:
        """The user's decrypted key, or None if they have none (or it can't be decrypted any more)."""
        with self._uow_factory() as uow:
            sealed = uow.users.get_tiingo_key(user_id)
        if sealed is None:
            return None
        key = self._box.open(sealed)
        if key is None:
            # Sealed with another HINDSIGHT_ENCRYPTION_KEY: act as if there is none; saving again fixes it.
            log.warning("saved tiingo key can't be decrypted", extra={"user": user_id})
        return key
