"""The caller's own settings: GET, PUT and DELETE /me/tiingo-key (their own market-data key), and
PUT /me/demo-prices (use generated demo prices instead of real ones).

The key is checked with Tiingo before it is saved, stored encrypted, and never sent back: responses
only show its last 4 characters. Saving is rate limited per user, because each attempt makes a call
to Tiingo on the user's behalf.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from hindsight.api.auth import check_rate_limit
from hindsight.api.deps import CurrentUser, get_auth_limiter, get_market_data
from hindsight.api.rate_limit import RateLimiter
from hindsight.api.schemas import DemoPricesRequest, TiingoKeyOut, TiingoKeyRequest
from hindsight.service.market_data import MarketData, TiingoKeyStatus

router = APIRouter(prefix="/me", tags=["settings"])
Market = Annotated[MarketData, Depends(get_market_data)]


def _key_out(key: TiingoKeyStatus) -> TiingoKeyOut:
    """Service status -> response body."""
    return TiingoKeyOut(
        saved=key.saved,
        last4=key.last4,
        prices_from=key.prices_from.value,
        free_stocks_used=key.free_stocks_used,
        free_stocks_limit=key.free_stocks_limit,
        use_demo_prices=key.use_demo_prices,
    )


@router.get("/tiingo-key", response_model=TiingoKeyOut)
def get_tiingo_key(user_id: CurrentUser, market: Market) -> TiingoKeyOut:
    """Whether the caller saved a Tiingo key, and where their prices come from."""
    return _key_out(market.status(user_id))


@router.put("/tiingo-key", response_model=TiingoKeyOut)
def save_tiingo_key(
    body: TiingoKeyRequest,
    user_id: CurrentUser,
    market: Market,
    limiter: Annotated[RateLimiter, Depends(get_auth_limiter)],
) -> TiingoKeyOut:
    """Check the key with Tiingo, then save it encrypted (422 tiingo_key_rejected if Tiingo refuses it)."""
    check_rate_limit(limiter, f"tiingo-key:{user_id}")
    return _key_out(market.save_key(user_id, body.api_key))


@router.delete("/tiingo-key", status_code=status.HTTP_204_NO_CONTENT)
def remove_tiingo_key(user_id: CurrentUser, market: Market) -> Response:
    """Forget the caller's key; their prices go back to the server's. Idempotent."""
    market.remove_key(user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/demo-prices", response_model=TiingoKeyOut)
def set_demo_prices(body: DemoPricesRequest, user_id: CurrentUser, market: Market) -> TiingoKeyOut:
    """Use labelled demo prices instead of real ones (or go back). A saved own key still wins."""
    return _key_out(market.set_demo_prices(user_id, body.enabled))
