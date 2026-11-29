"""Portfolio valuation: the money math, the price cache, and GET /portfolios/{id}/valuation."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from hindsight.domain.models import Position as Lot
from hindsight.domain.models import PriceBar, PriceSource
from hindsight.domain.valuation import WeekValue, bar_on, value_lot, value_portfolio
from hindsight.integrations.interfaces import PriceProvider, ProviderUnavailable
from hindsight.repositories.db import Database
from hindsight.repositories.postgres import PostgresUnitOfWork
from hindsight.service.price_cache import FRESH_FOR, CachedPriceProvider
from tests.conftest import sign_in


def _bar(day: str, close: str, adj: str | None = None) -> PriceBar:
    """A price bar; adjusted close defaults to the close."""
    return PriceBar(date.fromisoformat(day), Decimal(close), Decimal(adj or close))


# Fri Jan 5 and Mon Jan 8 2024; a 2-for-1 split later halves the adjusted price of old days.
BARS = [
    _bar("2024-01-05", "100.00", "50.00"),
    _bar("2024-01-08", "110.00", "55.00"),
    _bar("2024-06-03", "70.00"),
]


# ---------- money math (domain, no database) ----------


def test_bar_on_uses_the_previous_trading_day_or_the_first_one():
    assert bar_on(BARS, date(2024, 1, 6)).day == date(2024, 1, 5)  # Saturday -> Friday
    assert bar_on(BARS, date(2024, 1, 8)).day == date(2024, 1, 8)
    assert bar_on(BARS, date(2023, 12, 1)).day == date(2024, 1, 5)  # before any data -> first day
    assert bar_on([], date(2024, 1, 8)) is None


def test_a_held_lot_grows_with_the_adjusted_price():
    lot = value_lot(Lot("ps_1", "ACME", 10, date(2024, 1, 5), None), BARS)
    assert lot.bought_at == Decimal("100.00")
    assert lot.cost == Decimal("1000.00")
    # 10 shares became 20 after the split; 20 x 70 = 1400 (= 1000 x 70 / 50).
    assert lot.value == Decimal("1400.00")
    assert lot.gain == Decimal("400.00")
    assert lot.value_on == date(2024, 6, 3)


def test_a_sold_lot_is_worth_what_the_sale_brought_in():
    lot = value_lot(Lot("ps_1", "ACME", 10, date(2024, 1, 5), date(2024, 1, 8)), BARS)
    assert (lot.cost, lot.value, lot.gain) == (Decimal("1000.00"), Decimal("1100.00"), Decimal("100.00"))
    assert lot.value_on == date(2024, 1, 8)
    # Had it been kept: the 1100 grows with the adjusted price, 1100 x 70 / 55 = 1400 (the report's rule).
    assert lot.if_kept == Decimal("1400.00")


def test_a_held_lot_has_no_if_kept_value():
    assert value_lot(Lot("ps_1", "ACME", 10, date(2024, 1, 5), None), BARS).if_kept is None


def test_a_lot_without_prices_is_unpriced_and_left_out_of_totals():
    lots = [Lot("ps_1", "ACME", 10, date(2024, 1, 5), None), Lot("ps_2", "ZZZZ", 5, date(2024, 1, 5), None)]
    result = value_portfolio(lots, {"ACME": BARS}, today=date(2024, 6, 3))
    assert [lot.priced for lot in result.lots] == [True, False]
    assert (result.cost, result.value, result.gain) == (
        Decimal("1000.00"),
        Decimal("1400.00"),
        Decimal("400.00"),
    )


def test_history_splits_held_shares_from_sale_cash_and_tracks_the_shares_as_if_kept():
    lots = [Lot("ps_1", "ACME", 10, date(2024, 1, 5), date(2024, 1, 8))]
    result = value_portfolio(lots, {"ACME": BARS}, today=date(2024, 1, 19))
    money = Decimal
    assert result.history == [
        # held on Friday of the first week: nothing sold yet, so "if kept" is the same
        WeekValue(date(2024, 1, 5), money("1000.00"), money("0.00"), money("1000.00")),
        # sold on Monday the 8th for 1100: the shares become cash
        WeekValue(date(2024, 1, 12), money("0.00"), money("1100.00"), money("1100.00")),
        WeekValue(date(2024, 1, 19), money("0.00"), money("1100.00"), money("1100.00")),
    ]


def test_after_a_sale_the_if_kept_line_follows_the_stock():
    lots = [Lot("ps_1", "ACME", 10, date(2024, 1, 5), date(2024, 1, 8))]
    result = value_portfolio(lots, {"ACME": BARS}, today=date(2024, 6, 3))
    last = result.history[-1]
    assert (last.day, last.held, last.cash, last.if_kept) == (
        date(2024, 6, 3),
        Decimal("0.00"),
        Decimal("1100.00"),  # what the sale brought in, unchanged
        Decimal("1400.00"),  # what those shares would be worth today
    )
    assert (result.value, result.if_kept) == (Decimal("1100.00"), Decimal("1400.00"))


def test_if_kept_total_counts_held_lots_at_their_value():
    lots = [
        Lot("ps_1", "ACME", 10, date(2024, 1, 5), None),
        Lot("ps_2", "ACME", 10, date(2024, 1, 5), date(2024, 1, 8)),
    ]
    result = value_portfolio(lots, {"ACME": BARS}, today=date(2024, 6, 3))
    assert result.if_kept == Decimal("2800.00")  # 1400 held + 1400 the sold lot would be worth


def test_an_empty_portfolio_is_worth_nothing():
    result = value_portfolio([], {}, today=date(2024, 1, 19))
    assert (result.cost, result.value, result.if_kept, result.history) == (
        Decimal(0),
        Decimal(0),
        Decimal(0),
        [],
    )


# ---------- price cache (service + real PostgreSQL) ----------


class CountingProvider(PriceProvider):
    """A fake provider that counts calls and can be switched off."""

    source = PriceSource.DEMO

    def __init__(self) -> None:
        """Start with no calls and the provider up."""
        self.calls = 0
        self.down = False

    def daily_bars(self, ticker: str, start: date, end: date) -> list[PriceBar]:
        """The fixed BARS between start and end, unless the provider is down."""
        self.calls += 1
        if self.down:
            raise ProviderUnavailable("down")
        return [b for b in BARS if start <= b.day <= end]


@pytest.fixture
def cache_setup(clean_database: Database):
    """A cached provider over a counting fake, with a clock the test can move."""
    provider = CountingProvider()
    clock = {"now": datetime(2024, 6, 3, 12, tzinfo=UTC)}
    cached = CachedPriceProvider(provider, lambda: PostgresUnitOfWork(clean_database), lambda: clock["now"])
    return provider, cached, clock


def test_cache_answers_repeat_requests_without_calling_the_provider(cache_setup):
    provider, cached, _ = cache_setup
    first = cached.daily_bars("ACME", date(2024, 1, 1), date(2024, 6, 3))
    again = cached.daily_bars("ACME", date(2024, 1, 6), date(2024, 6, 3))  # a narrower range
    assert provider.calls == 1
    assert first == BARS
    assert again == BARS[1:]


def test_cache_asks_again_when_old_or_too_short(cache_setup):
    provider, cached, clock = cache_setup
    cached.daily_bars("ACME", date(2024, 1, 6), date(2024, 6, 3))
    cached.daily_bars("ACME", date(2024, 1, 1), date(2024, 6, 3))  # starts earlier than the cache
    assert provider.calls == 2
    clock["now"] += FRESH_FOR + timedelta(minutes=1)
    cached.daily_bars("ACME", date(2024, 1, 1), date(2024, 6, 3))  # too old
    assert provider.calls == 3


def test_cache_serves_stale_prices_when_the_provider_is_down(cache_setup):
    provider, cached, clock = cache_setup
    cached.daily_bars("ACME", date(2024, 1, 1), date(2024, 6, 3))
    provider.down = True
    clock["now"] += FRESH_FOR * 2
    assert cached.daily_bars("ACME", date(2024, 1, 1), date(2024, 6, 3)) == BARS  # stale beats nothing
    with pytest.raises(ProviderUnavailable):
        cached.daily_bars("OTHER", date(2024, 1, 1), date(2024, 6, 3))  # nothing cached: the error stands


# ---------- the endpoint ----------


def test_valuation_of_a_seeded_portfolio(api):
    alice = sign_in(api, "alice@example.com")
    portfolio = next(
        p for p in api.get("/portfolios", headers=alice).json()["items"] if p["name"] == "Dividend picks"
    )
    response = api.get(f"/portfolios/{portfolio['id']}/valuation", headers=alice)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["priceSource"] == "demo"
    lots = {lot["ticker"]: lot for lot in body["lots"]}
    assert set(lots) == {"KO", "JNJ"}
    assert all(lot["priced"] for lot in body["lots"])
    total = sum(Decimal(lot["value"]) for lot in body["lots"])
    assert Decimal(body["value"]) == total
    assert Decimal(body["gain"]) == Decimal(body["value"]) - Decimal(body["cost"])
    assert body["history"][0]["date"] <= "2016-08-05"  # starts the week JNJ was bought
    assert lots["KO"]["valueOn"] == "2021-09-01"  # KO was sold that day (a Wednesday)
    # Sold lots also say what they would be worth had they been kept; held lots don't need to.
    assert "valueIfKept" in lots["KO"] and "valueIfKept" not in lots["JNJ"]
    kept = Decimal(lots["KO"]["valueIfKept"]) + Decimal(lots["JNJ"]["value"])
    assert Decimal(body["valueIfKept"]) == kept
    last = body["history"][-1]
    assert Decimal(last["cash"]) == Decimal(lots["KO"]["value"])  # the KO sale, kept as cash
    assert Decimal(last["valueIfKept"]) == kept


def test_valuation_marks_unknown_tickers_unpriced(api):
    alice = sign_in(api, "alice@example.com")
    pid = api.post("/portfolios", json={"name": "Mixed"}, headers=alice).json()["id"]
    for ticker in ("AAPL", "ZZZZ"):  # demo prices know no ZZ tickers
        lot = {"ticker": ticker, "shares": 3, "buyDate": "2020-01-02", "sellDate": None}
        api.post(f"/portfolios/{pid}/positions", json=lot, headers=alice)
    body = api.get(f"/portfolios/{pid}/valuation", headers=alice).json()
    lots = {lot["ticker"]: lot for lot in body["lots"]}
    assert lots["AAPL"]["priced"] is True
    assert lots["ZZZZ"]["priced"] is False
    assert "value" not in lots["ZZZZ"]
    assert body["value"] == lots["AAPL"]["value"]  # the unpriced lot is left out of the total


def test_valuation_of_someone_elses_portfolio_is_404(api):
    alice, bob = sign_in(api, "alice@example.com"), sign_in(api, "bob@example.com")
    pid = api.get("/portfolios", headers=alice).json()["items"][0]["id"]
    assert api.get(f"/portfolios/{pid}/valuation", headers=bob).status_code == 404
    assert api.get(f"/portfolios/{pid}/valuation").status_code == 401


# ---------- lot preview (the add-lot form) ----------


def test_preview_shows_what_a_lot_would_be_worth(api):
    alice = sign_in(api, "alice@example.com")
    query = {"shares": 10, "buyDate": "2020-01-04"}  # a Saturday: priced at Friday's close
    response = api.get("/tickers/AAPL/lot-value", params=query, headers=alice)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["priceSource"] == "demo"
    assert body["sellDate"] is None
    assert Decimal(body["cost"]) == 10 * Decimal(body["boughtAt"])
    assert Decimal(body["gain"]) == Decimal(body["value"]) - Decimal(body["cost"])

    sold = api.get(
        "/tickers/AAPL/lot-value", params={**query, "sellDate": "2021-01-04"}, headers=alice
    ).json()
    assert sold["valueOn"] == "2021-01-04"


@pytest.mark.parametrize(
    ("ticker", "params", "status"),
    [
        ("ZZZZ", {"shares": 1, "buyDate": "2020-01-02"}, 404),  # unknown ticker
        ("AAPL", {"shares": 1, "buyDate": "2999-01-02"}, 422),  # in the future
        ("AAPL", {"shares": 1, "buyDate": "2020-01-02", "sellDate": "2019-01-02"}, 422),  # sold before bought
        ("AAPL", {"shares": 0, "buyDate": "2020-01-02"}, 422),
        ("AAPL", {"buyDate": "2020-01-02"}, 422),
    ],
)
def test_preview_errors(api, ticker, params, status):
    alice = sign_in(api, "alice@example.com")
    assert api.get(f"/tickers/{ticker}/lot-value", params=params, headers=alice).status_code == status


def test_preview_needs_a_signed_in_user(api):
    assert (
        api.get("/tickers/AAPL/lot-value", params={"shares": 1, "buyDate": "2020-01-02"}).status_code == 401
    )


def test_lots_cannot_be_bought_in_the_future(api):
    alice = sign_in(api, "alice@example.com")
    pid = api.get("/portfolios", headers=alice).json()["items"][0]["id"]
    lot = {"ticker": "AAPL", "shares": 1, "buyDate": "2999-01-02", "sellDate": None}
    response = api.post(f"/portfolios/{pid}/positions", json=lot, headers=alice)
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
