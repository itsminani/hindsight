"""Request and response bodies, mirroring the schemas in contract/openapi.yaml.

Python uses snake_case; the JSON uses camelCase like the contract. Requests refuse unknown
fields (the contract says additionalProperties: false).
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """Base for every body: camelCase in JSON, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RequestModel(ApiModel):
    """Base for request bodies: unknown fields are a 422, not silently ignored."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class TokenRequest(RequestModel):
    """POST /auth/token body."""

    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=1)


class SignupRequest(RequestModel):
    """POST /auth/signup body. Passwords are 12 to 128 characters (long enough to resist guessing,
    short enough that hashing one can't be used to slow the server down)."""

    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=12, max_length=128)


class TokenResponse(ApiModel):
    """POST /auth/token 200 response."""

    access_token: str
    token_type: str = "Bearer"  # noqa: S105 - the auth scheme's name, not a password
    expires_in: int


TICKER_PATTERN = r"^[A-Z][A-Z0-9.\-]{0,9}$"


class PortfolioCreate(RequestModel):
    """POST /portfolios body."""

    name: str = Field(min_length=1, max_length=100)


class PositionCreate(RequestModel):
    """POST /portfolios/{id}/positions body."""

    ticker: str = Field(pattern=TICKER_PATTERN)
    shares: int = Field(ge=1)
    buy_date: date
    sell_date: date | None = None

    @field_validator("sell_date")
    @classmethod
    def _sell_not_before_buy(cls, sell_date: date | None, info: ValidationInfo) -> date | None:
        """A sale cannot happen before the purchase (422 pointing at the sellDate field)."""
        buy_date = info.data.get("buy_date")
        if sell_date is not None and buy_date is not None and sell_date < buy_date:
            raise ValueError("sellDate must not be before buyDate")
        return sell_date


class PositionOut(ApiModel):
    """A position as returned by the API."""

    id: str
    ticker: str
    shares: int
    buy_date: date
    sell_date: date | None


class PortfolioOut(ApiModel):
    """A portfolio as returned by the API, with its positions."""

    id: str
    name: str
    created_at: datetime
    positions: list[PositionOut]


class PortfolioList(ApiModel):
    """GET /portfolios response."""

    items: list[PortfolioOut]


class ReportRequest(RequestModel):
    """POST /portfolios/{id}/hindsight-reports body."""

    position_ids: list[str] = Field(min_length=1, max_length=50)

    @field_validator("position_ids")
    @classmethod
    def _unique(cls, position_ids: list[str]) -> list[str]:
        """The same position cannot be listed twice."""
        if len(set(position_ids)) != len(position_ids):
            raise ValueError("positionIds must be unique")
        return position_ids


class ReportAcceptedOut(ApiModel):
    """202 response: the report is queued and its credits are held."""

    id: str
    status: str
    credits_held: int
    credits_available: int


class ReportResultOut(ApiModel):
    """One position's outcome in a finished report. Money is a string with 2 decimals."""

    position_id: str
    ticker: str
    shares: int
    sold_for: str
    worth_today: str
    difference: str


class ReportOut(ApiModel):
    """GET /hindsight-reports/{id} response."""

    id: str
    portfolio_id: str
    status: str
    created_at: datetime
    completed_at: datetime | None
    credits_charged: int
    failure_reason: str | None
    price_source: str | None
    results: list[ReportResultOut] | None = None


class PlanOut(ApiModel):
    """GET /plans/me response."""

    id: str
    kind: str
    role: str
    credits_available: int
    credits_held: int
    member_count: int


class MemberCreate(RequestModel):
    """POST /plans/me/members body."""

    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")


class MemberOut(ApiModel):
    """A plan member."""

    user_id: str
    email: str
    role: str


class PricePointOut(ApiModel):
    """One weekly close."""

    date: date
    close: str


class PriceHistoryOut(ApiModel):
    """GET /tickers/{ticker}/prices response."""

    ticker: str
    source: str
    prices: list[PricePointOut]


class LotValuationOut(ApiModel):
    """One lot in GET /portfolios/{id}/valuation. Money fields are absent when it isn't priced."""

    position_id: str
    ticker: str
    shares: int
    buy_date: date
    sell_date: date | None
    priced: bool
    bought_at: str | None = None
    cost: str | None = None
    value: str | None = None
    value_on: date | None = None
    gain: str | None = None
    value_if_kept: str | None = None  # sold lots only


class ValuePointOut(ApiModel):
    """One week of the value history."""

    day: date = Field(alias="date")  # a field named "date" would hide the date type
    value: str
    cash: str
    value_if_kept: str


class PortfolioValuationOut(ApiModel):
    """GET /portfolios/{id}/valuation response."""

    portfolio_id: str
    price_source: str
    cost: str
    value: str
    gain: str
    value_if_kept: str
    needs_own_key: bool
    lots: list[LotValuationOut]
    history: list[ValuePointOut]


class LotPreviewOut(ApiModel):
    """GET /tickers/{ticker}/lot-value response."""

    ticker: str
    shares: int
    buy_date: date
    sell_date: date | None
    price_source: str
    bought_at: str
    cost: str
    value: str
    value_on: date
    gain: str


class ReportSummaryOut(ApiModel):
    """One row of GET /hindsight-reports."""

    id: str
    portfolio_id: str
    portfolio_name: str
    status: str
    created_at: datetime
    tickers: list[str]
    credits: int
    total_difference: str | None = None


class ReportListOut(ApiModel):
    """GET /hindsight-reports response."""

    items: list[ReportSummaryOut]


class TiingoKeyRequest(RequestModel):
    """PUT /me/tiingo-key body. Tiingo keys are 40 letters and digits; anything else is a typo."""

    api_key: str = Field(pattern=r"^[A-Za-z0-9]{20,64}$")


class TiingoKeyOut(ApiModel):
    """GET and PUT /me/tiingo-key response. Never the key itself: only its last 4 characters."""

    saved: bool
    last4: str | None
    prices_from: str
    free_stocks_used: int
    free_stocks_limit: int
    use_demo_prices: bool


class DemoPricesRequest(RequestModel):
    """PUT /me/demo-prices body."""

    enabled: bool
