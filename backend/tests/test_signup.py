"""Sign-up (POST /auth/signup) and the rate limit on sign-in and sign-up."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from hindsight.api.rate_limit import RateLimiter
from hindsight.service.auth import STARTER_CREDITS
from tests.conftest import DEMO_PASSWORD

NEW_PASSWORD = "a-long-enough-passphrase"


def _sign_up(api, email: str, password: str = NEW_PASSWORD):
    """POST /auth/signup and return the response."""
    return api.post("/auth/signup", json={"email": email, "password": password})


def test_sign_up_creates_a_signed_in_account_with_starter_credits(api):
    response = _sign_up(api, "Dana@Example.com")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["tokenType"] == "Bearer"

    headers = {"Authorization": f"Bearer {body['accessToken']}"}
    plan = api.get("/plans/me", headers=headers).json()
    assert plan["kind"] == "personal"
    assert plan["creditsAvailable"] == STARTER_CREDITS
    assert api.get("/portfolios", headers=headers).json()["items"] == []

    # The new password works for signing in, and the email is stored lower-case.
    again = api.post("/auth/token", json={"email": "dana@example.com", "password": NEW_PASSWORD})
    assert again.status_code == 200


@pytest.mark.parametrize("email", ["alice@example.com", "ALICE@example.com", " alice@example.com "])
def test_an_email_that_already_has_an_account_is_409(api, email):
    response = _sign_up(api, email)
    if email.strip() != email:
        assert response.status_code == 422  # spaces fail the email pattern before reaching the service
        return
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "eve@example.com", "password": "short"},  # under 12 characters
        {"email": "eve@example.com", "password": "x" * 129},  # over 128 characters
        {"email": "not-an-email", "password": NEW_PASSWORD},
        {"email": "eve@example.com"},
        {"email": "eve@example.com", "password": NEW_PASSWORD, "role": "admin"},  # unknown field
    ],
)
def test_invalid_sign_up_bodies_are_422(api, body):
    response = api.post("/auth/signup", json=body)
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_two_sign_ups_racing_for_one_email_create_one_account(api):
    """Both requests can pass the "is this email free?" check; the unique constraint lets one win."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda _: _sign_up(api, "race@example.com").status_code, range(8)))
    assert statuses.count(201) == 1
    assert statuses.count(409) == 7


def test_sign_in_is_rate_limited_per_email(api):
    for _ in range(10):  # the default limit is 10 attempts per minute
        api.post("/auth/token", json={"email": "bob@example.com", "password": "wrong-password"})
    blocked = api.post("/auth/token", json={"email": "bob@example.com", "password": DEMO_PASSWORD})
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) >= 1
    # Another account is not affected.
    other = api.post("/auth/token", json={"email": "carol@example.com", "password": DEMO_PASSWORD})
    assert other.status_code == 200


def test_sign_up_is_rate_limited_per_client(api):
    statuses = [_sign_up(api, f"bulk{n}@example.com").status_code for n in range(11)]
    assert statuses[:10] == [201] * 10
    assert statuses[10] == 429


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        """Start at time 0."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current fake time."""
        return self.now


def test_rate_limiter_counts_per_key_and_resets_after_the_window():
    clock = FakeClock()
    limiter = RateLimiter(limit=2, window_seconds=60, clock=clock)
    assert limiter.hit("a") is None
    assert limiter.hit("a") is None
    assert limiter.hit("b") is None  # keys are independent
    clock.now = 45
    assert limiter.hit("a") == 15  # blocked: 15 seconds left in the window
    clock.now = 60
    assert limiter.hit("a") is None  # new window


def test_rate_limiter_rejects_nonsense_settings():
    with pytest.raises(ValueError):
        RateLimiter(limit=0, window_seconds=60)
