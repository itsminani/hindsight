"""Whose prices each user gets, and the use case for saving their own Tiingo API key.

Which provider answers a user's price lookups, in order:
  1. their own Tiingo key, saved in Settings (encrypted at rest, see secret_box.py)
  2. the server's key (HINDSIGHT_TIINGO_API_KEY), if the deployment has one
  3. demo prices, always labelled as such

The API (valuations, previews, price charts) and the worker (reports, for the user who asked) all go
through prices_for(user_id), so a user's key is used for everything done on their behalf.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from hindsight.domain.models import PriceSource
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable
from hindsight.repositories.interfaces import UnitOfWork
from hindsight.service.errors import PriceProviderUnavailable, TiingoKeyRejected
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
    """What Settings shows: is a key saved, its last 4 characters (never the key), and the source in use."""

    saved: bool
    last4: str | None
    prices_from: PricesFrom


class MarketData:
    """Use cases: pick a user's price provider; save, show or remove their own Tiingo key."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        box: SecretBox,
        provider_for_key: Callable[[str | None], PriceProvider],
        key_works: Callable[[str], bool],
    ) -> None:
        """provider_for_key: builds a (cached) provider for a key; None means the server's default.
        key_works: asks Tiingo if a key is valid (True/False, or raises ProviderUnavailable).
        """
        self._uow_factory = uow_factory
        self._box = box
        self._provider_for_key = provider_for_key
        self._key_works = key_works
        self.default = provider_for_key(None)

    def prices_for(self, user_id: str) -> PriceProvider:
        """The provider for this user's lookups: their own key if they saved one, else the default."""
        key = self._own_key(user_id)
        return self._provider_for_key(key) if key else self.default

    def status(self, user_id: str) -> TiingoKeyStatus:
        """Whether the user saved a key, its last 4 characters, and where their prices come from."""
        key = self._own_key(user_id)
        if key:
            return TiingoKeyStatus(True, key[-4:], PricesFrom.OWN_KEY)
        server = PricesFrom.SERVER_KEY if self.default.source is PriceSource.TIINGO else PricesFrom.DEMO
        return TiingoKeyStatus(False, None, server)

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
