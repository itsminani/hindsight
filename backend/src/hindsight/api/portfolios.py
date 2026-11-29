"""Portfolio routes. Thin: parse the request, call the service, shape the response (Ch5)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from hindsight.api.deps import CurrentUser, get_portfolio_service, get_valuation_service
from hindsight.api.schemas import (
    LotValuationOut,
    PortfolioCreate,
    PortfolioList,
    PortfolioOut,
    PortfolioValuationOut,
    PositionCreate,
    PositionOut,
    ValuePointOut,
)
from hindsight.domain.models import Portfolio, Position
from hindsight.domain.valuation import LotValue
from hindsight.service.portfolios import PortfolioService
from hindsight.service.valuation import ValuationService

router = APIRouter(prefix="/portfolios", tags=["portfolios"])
Portfolios = Annotated[PortfolioService, Depends(get_portfolio_service)]


def _position_out(position: Position) -> PositionOut:
    """Domain Position -> response body."""
    return PositionOut(
        id=position.id,
        ticker=position.ticker,
        shares=position.shares,
        buy_date=position.buy_date,
        sell_date=position.sell_date,
    )


def _portfolio_out(portfolio: Portfolio) -> PortfolioOut:
    """Domain Portfolio -> response body."""
    return PortfolioOut(
        id=portfolio.id,
        name=portfolio.name,
        created_at=portfolio.created_at,
        positions=[_position_out(p) for p in portfolio.positions],
    )


@router.get("", response_model=PortfolioList)
def list_portfolios(user_id: CurrentUser, portfolios: Portfolios) -> PortfolioList:
    """The caller's portfolios (never anyone else's)."""
    return PortfolioList(items=[_portfolio_out(p) for p in portfolios.list(user_id)])


@router.post("", response_model=PortfolioOut, status_code=status.HTTP_201_CREATED)
def create_portfolio(
    body: PortfolioCreate, user_id: CurrentUser, portfolios: Portfolios, request: Request, response: Response
) -> PortfolioOut:
    """Create a portfolio owned by the caller; Location points at the new portfolio."""
    portfolio = portfolios.create(user_id, body.name)
    response.headers["Location"] = str(request.url_for("get_portfolio", portfolio_id=portfolio.id).path)
    return _portfolio_out(portfolio)


@router.get("/{portfolio_id}", response_model=PortfolioOut)
def get_portfolio(portfolio_id: str, user_id: CurrentUser, portfolios: Portfolios) -> PortfolioOut:
    """One of the caller's portfolios with its positions; 404 if missing or not theirs."""
    return _portfolio_out(portfolios.get(user_id, portfolio_id))


@router.post("/{portfolio_id}/positions", response_model=PositionOut, status_code=status.HTTP_201_CREATED)
def add_position(
    portfolio_id: str, body: PositionCreate, user_id: CurrentUser, portfolios: Portfolios
) -> PositionOut:
    """Add a position to one of the caller's portfolios; 404 if the portfolio is not theirs."""
    position = portfolios.add_position(
        user_id, portfolio_id, body.ticker, body.shares, body.buy_date, body.sell_date
    )
    return _position_out(position)


def _money(amount) -> str | None:
    """Decimal -> "1234.50" (or None when there is no amount)."""
    return None if amount is None else f"{amount:.2f}"


def _lot_out(lot: LotValue) -> LotValuationOut:
    """Domain LotValue -> response body (money as strings, absent when unpriced)."""
    p = lot.position
    out = LotValuationOut(
        position_id=p.id,
        ticker=p.ticker,
        shares=p.shares,
        buy_date=p.buy_date,
        sell_date=p.sell_date,
        priced=lot.priced,
    )
    if lot.priced:
        out.bought_at, out.cost, out.value = _money(lot.bought_at), _money(lot.cost), _money(lot.value)
        out.value_on, out.gain = lot.value_on, _money(lot.gain)
        if lot.if_kept is not None:
            out.value_if_kept = _money(lot.if_kept)
    return out


@router.get(
    "/{portfolio_id}/valuation",
    response_model=PortfolioValuationOut,
    response_model_exclude_unset=True,  # unpriced lots have no money fields at all
    response_model_by_alias=True,
)
def get_valuation(
    portfolio_id: str,
    user_id: CurrentUser,
    valuations: Annotated[ValuationService, Depends(get_valuation_service)],
) -> PortfolioValuationOut:
    """Cost, current value and weekly history of the caller's portfolio (404 if not theirs)."""
    valuation = valuations.value(user_id, portfolio_id)
    result = valuation.result
    return PortfolioValuationOut(
        portfolio_id=valuation.portfolio_id,
        price_source=valuation.source.value,
        cost=_money(result.cost),
        value=_money(result.value),
        gain=_money(result.gain),
        value_if_kept=_money(result.if_kept),
        needs_own_key=valuation.needs_own_key,
        lots=[_lot_out(lot) for lot in result.lots],
        history=[
            ValuePointOut(
                date=week.day,
                value=_money(week.held),
                cash=_money(week.cash),
                value_if_kept=_money(week.if_kept),
            )
            for week in result.history
        ],
    )
