"""What a portfolio is worth: pure money math over daily prices (no database, no HTTP).

For each lot (a Position):
  cost       = shares x the real close on the day it was bought (what was paid)
  value      = if still held: what that money is worth now, grown by the adjusted-price ratio
               (counts splits and reinvested dividends); if sold: shares x the close on the sale day
  gain       = value - cost
  if kept    = sold lots only: the sale money grown as if the shares had been kept (the report's
               "worth today", same function), so the chart and the reports agree
"""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from hindsight.domain.models import CENT, Position, PriceBar, hindsight_values


@dataclass(frozen=True)
class LotValue:
    """One lot's cost, value and gain, in dollars. `priced` is False when we have no prices for it."""

    position: Position
    priced: bool
    bought_at: Decimal | None = None  # price per share on the buy day
    cost: Decimal | None = None
    value: Decimal | None = None
    value_on: date | None = None  # the sale day, or the latest trading day for lots still held
    gain: Decimal | None = None
    if_kept: Decimal | None = None  # sold lots: what the shares would be worth today had they been kept


@dataclass(frozen=True)
class WeekValue:
    """The portfolio at the end of one week, for the chart.

    held: the lots still owned that day, at that day's value.
    cash: what the lots sold by then brought in.
    if_kept: what everything would be worth had nothing been sold (the "hindsight" line).
    """

    day: date
    held: Decimal
    cash: Decimal
    if_kept: Decimal


@dataclass(frozen=True)
class PortfolioValue:
    """Totals over the priced lots, plus a weekly history (for the chart).

    if_kept: the total value had nothing been sold (lots held now + sold lots as if kept).
    """

    lots: list[LotValue]
    cost: Decimal
    value: Decimal
    gain: Decimal
    if_kept: Decimal
    history: list[WeekValue]


def bar_on(bars: list[PriceBar], day: date) -> PriceBar | None:
    """The trading day on or just before `day` (markets close on weekends), else the first one after.

    Binary search, since the history chart asks this for every week of every lot.
    """
    if not bars:
        return None
    index = bisect_right(bars, day, key=lambda bar: bar.day)
    return bars[index - 1] if index > 0 else bars[0]


def _money(amount: Decimal) -> Decimal:
    """Round to cents, half up."""
    return amount.quantize(CENT, ROUND_HALF_UP)


def value_lot(position: Position, bars: list[PriceBar] | None) -> LotValue:
    """Cost, value and gain of one lot from its ticker's daily bars (oldest first)."""
    if not bars:
        return LotValue(position, priced=False)
    at_buy = bar_on(bars, position.buy_date)
    if_kept = None
    if position.sell_date is not None:
        at_value = bar_on(bars, position.sell_date)
        value = position.shares * at_value.close
        if_kept = hindsight_values(position.shares, at_value, bars[-1])[1]
    else:
        at_value = bars[-1]
        value = position.shares * at_buy.close * at_value.adj_close / at_buy.adj_close
    cost = _money(position.shares * at_buy.close)
    value = _money(value)
    return LotValue(position, True, at_buy.close, cost, value, at_value.day, value - cost, if_kept)


def held_value_on(position: Position, bars: list[PriceBar], day: date) -> Decimal:
    """What the lot was worth on `day`: zero before it was bought and after it was sold."""
    if day < position.buy_date or (position.sell_date is not None and day >= position.sell_date):
        return Decimal(0)
    at_buy = bar_on(bars, position.buy_date)
    at_day = bar_on(bars, day)
    return position.shares * at_buy.close * at_day.adj_close / at_buy.adj_close


def week_value_on(position: Position, bars: list[PriceBar], day: date) -> tuple[Decimal, Decimal, Decimal]:
    """(held, cash, if kept) of one lot on `day`.

    Before the sale the lot is held, and "if kept" is the same amount. From the sale day on, the
    lot is cash (what the sale brought in) and "if kept" keeps following the stock's price.
    """
    zero = Decimal(0)
    if day < position.buy_date:
        return zero, zero, zero
    if position.sell_date is None or day < position.sell_date:
        held = held_value_on(position, bars, day)
        return held, zero, held
    sold_for, kept, _ = hindsight_values(position.shares, bar_on(bars, position.sell_date), bar_on(bars, day))
    return zero, sold_for, kept


def value_portfolio(
    positions: list[Position], bars_by_ticker: dict[str, list[PriceBar]], today: date
) -> PortfolioValue:
    """Value every lot, add up the priced ones, and build a weekly history for the chart."""
    lots = [value_lot(p, bars_by_ticker.get(p.ticker)) for p in positions]
    priced = [lot for lot in lots if lot.priced]
    cost = sum((lot.cost for lot in priced), Decimal(0))
    value = sum((lot.value for lot in priced), Decimal(0))
    if_kept = sum((lot.if_kept if lot.if_kept is not None else lot.value for lot in priced), Decimal(0))

    history: list[WeekValue] = []
    if priced:
        day = min(lot.position.buy_date for lot in priced)
        day -= timedelta(days=day.weekday())  # start on that week's Monday
        while day <= today:
            week_end = min(day + timedelta(days=4), today)  # Friday, or today in the current week
            held = cash = kept = Decimal(0)
            for lot in priced:
                lot_held, lot_cash, lot_kept = week_value_on(
                    lot.position, bars_by_ticker[lot.position.ticker], week_end
                )
                held, cash, kept = held + lot_held, cash + lot_cash, kept + lot_kept
            history.append(WeekValue(week_end, _money(held), _money(cash), _money(kept)))
            day += timedelta(days=7)
    return PortfolioValue(lots, cost, value, value - cost, if_kept, history)
