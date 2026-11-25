"""Price routes: weekly closes for the charts, and a lot's value before it is added."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from hindsight.api.deps import CurrentUser, get_price_service, get_valuation_service
from hindsight.api.schemas import TICKER_PATTERN, LotPreviewOut, PriceHistoryOut, PricePointOut
from hindsight.service.prices import PriceService
from hindsight.service.valuation import ValuationService

router = APIRouter(prefix="/tickers", tags=["prices"])


@router.get("/{ticker}/prices", response_model=PriceHistoryOut)
def get_price_history(
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN)],
    start: Annotated[date, Query(alias="from")],
    _: CurrentUser,
    prices: Annotated[PriceService, Depends(get_price_service)],
) -> PriceHistoryOut:
    """Weekly adjusted closes since `from`. Signed-in users only (the provider costs money)."""
    bars = prices.weekly(ticker, start)
    return PriceHistoryOut(
        ticker=ticker,
        source=prices.source.value,
        prices=[PricePointOut(date=b.day, close=f"{b.adj_close:.2f}") for b in bars],
    )


@router.get("/{ticker}/lot-value", response_model=LotPreviewOut)
def preview_lot_value(
    ticker: Annotated[str, Path(pattern=TICKER_PATTERN)],
    shares: Annotated[int, Query(ge=1)],
    buy_date: Annotated[date, Query(alias="buyDate")],
    _: CurrentUser,
    valuations: Annotated[ValuationService, Depends(get_valuation_service)],
    sell_date: Annotated[date | None, Query(alias="sellDate")] = None,
) -> LotPreviewOut:
    """Cost, value and gain of a lot that is not saved yet (the add-lot form shows it as you type)."""
    lot = valuations.preview_lot(ticker, shares, buy_date, sell_date)
    return LotPreviewOut(
        ticker=ticker,
        shares=shares,
        buy_date=buy_date,
        sell_date=sell_date,
        price_source=valuations.source.value,
        bought_at=f"{lot.bought_at:.2f}",
        cost=f"{lot.cost:.2f}",
        value=f"{lot.value:.2f}",
        value_on=lot.value_on,
        gain=f"{lot.gain:.2f}",
    )
