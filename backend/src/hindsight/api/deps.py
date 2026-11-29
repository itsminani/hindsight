"""FastAPI dependencies: how a route gets its services and the signed-in user.

.NET equivalent: constructor injection from the DI container, and [Authorize] + User.Identity.
"""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from hindsight.api.rate_limit import RateLimiter
from hindsight.service.auth import AuthService, TokenService
from hindsight.service.errors import Unauthorized
from hindsight.service.market_data import MarketData
from hindsight.service.plans import PlanService
from hindsight.service.portfolios import PortfolioService
from hindsight.service.prices import PriceService
from hindsight.service.reports import ReportService
from hindsight.service.valuation import ValuationService

# auto_error=False: we send our own Problem response instead of FastAPI's default 403.
_bearer = HTTPBearer(auto_error=False)


def _service(request: Request, name: str):
    """Fetch a service built in main.py; a missing one is a configuration bug, so fail loudly (500)."""
    service = getattr(request.app.state, name, None)
    if service is None:
        raise RuntimeError(f"{name} is not configured (is HINDSIGHT_DATABASE_URL set?)")
    return service


def get_auth_service(request: Request) -> AuthService:
    """The AuthService built once in main.py."""
    return _service(request, "auth_service")


def get_auth_limiter(request: Request) -> RateLimiter:
    """The sign-in/sign-up rate limiter built once in main.py."""
    return _service(request, "auth_limiter")


def get_token_service(request: Request) -> TokenService:
    """The TokenService built once in main.py."""
    return _service(request, "token_service")


def get_portfolio_service(request: Request) -> PortfolioService:
    """The PortfolioService built once in main.py."""
    return _service(request, "portfolio_service")


def get_valuation_service(request: Request) -> ValuationService:
    """The ValuationService built once in main.py."""
    return _service(request, "valuation_service")


def get_report_service(request: Request) -> ReportService:
    """The ReportService built once in main.py."""
    return _service(request, "report_service")


def get_plan_service(request: Request) -> PlanService:
    """The PlanService built once in main.py."""
    return _service(request, "plan_service")


def get_price_service(request: Request) -> PriceService:
    """The PriceService built once in main.py."""
    return _service(request, "price_service")


def get_market_data(request: Request) -> MarketData:
    """The MarketData service (each user's price provider and Tiingo key) built once in main.py."""
    return _service(request, "market_data")


def current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    tokens: Annotated[TokenService, Depends(get_token_service)],
) -> str:
    """The ID of the user whose valid token came with the request; otherwise 401 unauthorized."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized("Send an access token: Authorization: Bearer <token>")
    return tokens.user_id_from(credentials.credentials)


CurrentUser = Annotated[str, Depends(current_user_id)]
