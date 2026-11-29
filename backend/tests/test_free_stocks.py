"""Free stocks on the server's Tiingo key: each user may price a few different stocks, then needs a key.

Real PostgreSQL (the claim is a locked, counted insert); the providers are fakes, no network.
"""

import threading
from datetime import date

import pytest

from hindsight.domain.models import PriceBar, PriceSource
from hindsight.domain.models import User as UserModel
from hindsight.integrations.interfaces import PriceProvider, UnknownTicker
from hindsight.repositories.db import Database
from hindsight.repositories.postgres import PostgresUnitOfWork
from hindsight.service.errors import TiingoKeyNeeded
from hindsight.service.market_data import FreeStocksProvider, MarketData, PricesFrom
from hindsight.service.secret_box import SecretBox
from tests.conftest import TEST_ENCRYPTION_KEY, sign_in

BAR = [PriceBar(date(2024, 1, 2), 100, 100)]


class FakeTiingo(PriceProvider):
    """Knows every ticker except those starting with ZZ; labelled as Tiingo (the server's key)."""

    source = PriceSource.TIINGO

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """One bar, or UnknownTicker for ZZ tickers."""
        if ticker.startswith("ZZ"):
            raise UnknownTicker(ticker)
        return BAR


class FakeDemo(FakeTiingo):
    """Demo prices."""

    source = PriceSource.DEMO


@pytest.fixture
def setup(clean_database: Database):
    """One user, a unit-of-work factory, and a 3-stock allowance."""

    def uow_factory() -> PostgresUnitOfWork:
        """A unit of work on the test database."""
        return PostgresUnitOfWork(clean_database)

    with uow_factory() as uow:
        uow.users.add(UserModel("us_1", "dana@example.com", "hash"))
        uow.commit()
    return uow_factory, FreeStocksProvider(FakeTiingo(), uow_factory, "us_1", limit=3)


def test_each_user_gets_a_few_different_stocks_then_needs_a_key(setup):
    _, provider = setup
    for ticker in ("AAPL", "MSFT", "KO"):
        assert provider.daily_bars(ticker, date(2024, 1, 1), date(2024, 1, 5)) == BAR
    assert provider.daily_bars("AAPL", date(2024, 1, 1), date(2024, 1, 5)) == BAR  # a repeat is free
    with pytest.raises(TiingoKeyNeeded):
        provider.daily_bars("NVDA", date(2024, 1, 1), date(2024, 1, 5))


def test_a_typo_does_not_use_up_a_free_stock(setup):
    uow_factory, provider = setup
    with pytest.raises(UnknownTicker):
        provider.daily_bars("ZZZZ", date(2024, 1, 1), date(2024, 1, 5))
    with uow_factory() as uow:
        assert uow.users.free_stocks("us_1") == set()  # given back (compensation)


def test_simultaneous_claims_never_go_past_the_limit(setup):
    """Ten threads claim ten different stocks at once: exactly 3 succeed (the user's row is locked)."""
    uow_factory, provider = setup
    results: list[str] = []
    start = threading.Barrier(10)

    def claim(ticker: str) -> None:
        """Wait for the others, then try to price one stock."""
        start.wait()
        try:
            provider.daily_bars(ticker, date(2024, 1, 1), date(2024, 1, 5))
            results.append("ok")
        except TiingoKeyNeeded:
            results.append("needs key")

    threads = [threading.Thread(target=claim, args=(f"T{i}",)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 3
    with uow_factory() as uow:
        assert len(uow.users.free_stocks("us_1")) == 3


def test_market_data_picks_the_free_stocks_then_demo_when_ticked(setup):
    uow_factory, _ = setup
    market = MarketData(
        uow_factory,
        SecretBox(TEST_ENCRYPTION_KEY),
        lambda key: FakeTiingo(),
        lambda key: True,
        FakeDemo(),
        free_stocks=3,
    )
    assert isinstance(market.prices_for("us_1"), FreeStocksProvider)
    market.prices_for("us_1").daily_bars("AAPL", date(2024, 1, 1), date(2024, 1, 5))
    status = market.status("us_1")
    assert (status.prices_from, status.free_stocks_used, status.free_stocks_limit) == (
        PricesFrom.SERVER_KEY,
        1,
        3,
    )

    status = market.set_demo_prices("us_1", True)
    assert (status.prices_from, status.use_demo_prices) == (PricesFrom.DEMO, True)
    assert market.prices_for("us_1").source is PriceSource.DEMO


def test_demo_prices_switch_endpoint(api):
    alice = sign_in(api, "alice@example.com")
    on = api.put("/me/demo-prices", json={"enabled": True}, headers=alice)
    assert on.status_code == 200, on.text
    assert (on.json()["useDemoPrices"], on.json()["pricesFrom"]) == (True, "demo")
    assert api.put("/me/demo-prices", json={"enabled": "yes please"}, headers=alice).status_code == 422
    assert api.put("/me/demo-prices", json={"enabled": False}).status_code == 401
    off = api.put("/me/demo-prices", json={"enabled": False}, headers=alice).json()
    assert off["useDemoPrices"] is False


def test_valuation_says_when_a_key_is_needed(api):
    alice = sign_in(api, "alice@example.com")
    pid = api.get("/portfolios", headers=alice).json()["items"][0]["id"]
    assert api.get(f"/portfolios/{pid}/valuation", headers=alice).json()["needsOwnKey"] is False
