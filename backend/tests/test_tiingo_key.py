"""A user's own Tiingo key: encryption at rest, the MarketData use cases, and /me/tiingo-key.

No real network calls: Tiingo's answer to "is this key valid?" is faked.
"""

from datetime import date

import pytest
from cryptography.fernet import Fernet

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.domain.models import User as UserModel
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable
from hindsight.integrations.tiingo import TiingoPriceProvider
from hindsight.repositories.db import Database
from hindsight.repositories.postgres import PostgresUnitOfWork
from hindsight.service.errors import PriceProviderUnavailable, TiingoKeyRejected
from hindsight.service.market_data import MarketData, PricesFrom
from hindsight.service.secret_box import SecretBox
from tests.conftest import TEST_ENCRYPTION_KEY, sign_in

GOOD_KEY = "a1b2c3d4e5f6a7b8c9d0a1b2c3d4e5f6a7b8c9d0"  # the shape of a real key: 40 letters and digits
BAD_KEY = "0" * 40


# ---------- encryption (no database) ----------


def test_secret_box_round_trip_never_stores_the_plain_key():
    box = SecretBox(TEST_ENCRYPTION_KEY)
    sealed = box.seal(GOOD_KEY)
    assert GOOD_KEY not in sealed
    assert box.seal(GOOD_KEY) != sealed  # random IV: the same key never looks the same twice
    assert box.open(sealed) == GOOD_KEY


def test_secret_box_refuses_tampered_text_or_another_key():
    sealed = SecretBox(TEST_ENCRYPTION_KEY).seal(GOOD_KEY)
    assert SecretBox(Fernet.generate_key().decode()).open(sealed) is None  # another key
    assert SecretBox(TEST_ENCRYPTION_KEY).open(sealed[:-4] + "AAAA") is None  # changed bytes fail the HMAC


def test_a_malformed_encryption_key_fails_at_startup():
    with pytest.raises(ValueError):
        SecretBox("not-a-fernet-key")


# ---------- MarketData use cases (real PostgreSQL, fake provider) ----------


class KeyedProvider(PriceProvider):
    """A fake provider that remembers which key it was built with (None = the server's default)."""

    source = PriceSource.DEMO

    def __init__(self, key: str | None) -> None:
        """key: the API key this provider would use."""
        self.key = key
        if key:
            self.source = PriceSource.TIINGO

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """Not needed here."""
        raise NotImplementedError


@pytest.fixture
def market(clean_database: Database):
    """MarketData over the test database, with a fake Tiingo that accepts only GOOD_KEY."""
    answers = {"down": False}

    def key_works(key: str) -> bool:
        """Like Tiingo: True for the good key, False otherwise, or an outage."""
        if answers["down"]:
            raise ProviderUnavailable("down")
        return key == GOOD_KEY

    def uow_factory() -> PostgresUnitOfWork:
        """A unit of work on the test database."""
        return PostgresUnitOfWork(clean_database)

    with uow_factory() as uow:
        uow.users.add(UserModel("us_1", "dana@example.com", "hash"))
        uow.commit()
    service = MarketData(
        uow_factory, SecretBox(TEST_ENCRYPTION_KEY), KeyedProvider, key_works, KeyedProvider(None)
    )
    return service, uow_factory, answers


def test_without_a_key_users_get_the_server_default(market):
    service, _, _ = market
    assert service.prices_for("us_1").key is None
    status = service.status("us_1")
    assert (status.saved, status.last4, status.prices_from) == (False, None, PricesFrom.DEMO)


def test_a_saved_key_is_checked_encrypted_and_used_for_that_user(market):
    service, uow_factory, _ = market
    status = service.save_key("us_1", GOOD_KEY)
    assert (status.saved, status.last4, status.prices_from) == (True, "c9d0", PricesFrom.OWN_KEY)
    assert service.prices_for("us_1").key == GOOD_KEY
    with uow_factory() as uow:
        stored = uow.users.get_tiingo_key("us_1")
    assert stored is not None and GOOD_KEY not in stored  # only the encrypted form is in the table


def test_a_key_tiingo_refuses_is_not_saved(market):
    service, _, _ = market
    with pytest.raises(TiingoKeyRejected):
        service.save_key("us_1", BAD_KEY)
    assert service.status("us_1").saved is False


def test_when_tiingo_is_down_nothing_is_saved_and_the_caller_may_retry(market):
    service, _, answers = market
    answers["down"] = True
    with pytest.raises(PriceProviderUnavailable):
        service.save_key("us_1", GOOD_KEY)
    assert service.status("us_1").saved is False


def test_removing_the_key_goes_back_to_the_default(market):
    service, _, _ = market
    service.save_key("us_1", GOOD_KEY)
    service.remove_key("us_1")
    service.remove_key("us_1")  # idempotent
    assert service.prices_for("us_1").key is None


def test_a_key_sealed_with_an_old_encryption_key_counts_as_none(market):
    service, uow_factory, _ = market
    with uow_factory() as uow:
        uow.users.set_tiingo_key("us_1", SecretBox(Fernet.generate_key().decode()).seal(GOOD_KEY))
        uow.commit()
    assert service.prices_for("us_1").key is None
    assert service.status("us_1").saved is False


# ---------- the endpoints ----------


@pytest.fixture
def fake_tiingo(monkeypatch):
    """Tiingo's key check, faked: only GOOD_KEY is valid. Price lookups are not faked (not called here)."""
    monkeypatch.setattr(
        TiingoPriceProvider, "key_works", lambda self: self._headers["Authorization"] == f"Token {GOOD_KEY}"
    )


def test_save_show_and_remove_a_key(api, fake_tiingo):
    alice = sign_in(api, "alice@example.com")
    before = api.get("/me/tiingo-key", headers=alice)
    assert before.status_code == 200
    assert before.json() == {
        "saved": False,
        "last4": None,
        "pricesFrom": "demo",
        "freeStocksUsed": 0,
        "freeStocksLimit": 10,
        "useDemoPrices": False,
    }

    saved = api.put("/me/tiingo-key", json={"apiKey": GOOD_KEY}, headers=alice)
    assert saved.status_code == 200, saved.text
    assert {k: saved.json()[k] for k in ("saved", "last4", "pricesFrom")} == {
        "saved": True,
        "last4": "c9d0",
        "pricesFrom": "own_key",
    }
    assert GOOD_KEY not in saved.text  # the key is never sent back

    bob = sign_in(api, "bob@example.com")
    assert api.get("/me/tiingo-key", headers=bob).json()["saved"] is False  # keys are per user

    assert api.delete("/me/tiingo-key", headers=alice).status_code == 204
    assert api.get("/me/tiingo-key", headers=alice).json()["saved"] is False


def test_key_errors(api, fake_tiingo):
    alice = sign_in(api, "alice@example.com")
    rejected = api.put("/me/tiingo-key", json={"apiKey": BAD_KEY}, headers=alice)
    assert (rejected.status_code, rejected.json()["code"]) == (422, "tiingo_key_rejected")
    typo = api.put("/me/tiingo-key", json={"apiKey": "not a key!"}, headers=alice)
    assert (typo.status_code, typo.json()["code"]) == (422, "validation_error")
    assert api.get("/me/tiingo-key").status_code == 401
    assert api.put("/me/tiingo-key", json={"apiKey": GOOD_KEY}).status_code == 401


def test_saving_keys_is_rate_limited_per_user(api, fake_tiingo):
    alice = sign_in(api, "alice@example.com")
    codes = [
        api.put("/me/tiingo-key", json={"apiKey": BAD_KEY}, headers=alice).status_code for _ in range(11)
    ]
    assert codes[:10] == [422] * 10
    assert codes[10] == 429
