"""POST /auth/signup and POST /auth/token: create an account or sign in, and get a short-lived token.

Both are rate limited (429 rate_limited + Retry-After): sign-in per email, so nobody can keep guessing
one account's password; sign-up per client address, so nobody can mass-create accounts.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from hindsight.api.deps import get_auth_limiter, get_auth_service
from hindsight.api.errors import ApiError
from hindsight.api.rate_limit import RateLimiter
from hindsight.api.schemas import SignupRequest, TokenRequest, TokenResponse
from hindsight.service.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


def _check_rate_limit(limiter: RateLimiter, key: str) -> None:
    """Raise a 429 Problem (with Retry-After) if this key has used up its attempts for now."""
    wait = limiter.hit(key)
    if wait is not None:
        raise ApiError(
            429,
            "rate_limited",
            "Too many attempts",
            f"Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )


@router.post("/token", response_model=TokenResponse)
def create_token(
    body: TokenRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
    limiter: Annotated[RateLimiter, Depends(get_auth_limiter)],
) -> TokenResponse:
    """Check the credentials and return a Bearer token (401 invalid_credentials if wrong)."""
    _check_rate_limit(limiter, f"signin:{body.email.strip().lower()}")
    token = auth.sign_in(body.email, body.password)
    return TokenResponse(access_token=token.value, expires_in=token.expires_in)


@router.post("/signup", response_model=TokenResponse, status_code=201)
def create_account(
    body: SignupRequest,
    request: Request,
    auth: Annotated[AuthService, Depends(get_auth_service)],
    limiter: Annotated[RateLimiter, Depends(get_auth_limiter)],
) -> TokenResponse:
    """Create an account with starter credits and return a Bearer token (409 email_taken if it exists)."""
    client = request.client.host if request.client else "unknown"
    _check_rate_limit(limiter, f"signup:{client}")
    token = auth.sign_up(body.email, body.password)
    return TokenResponse(access_token=token.value, expires_in=token.expires_in)
