"""Business errors raised by the service layer. They know nothing about HTTP.

The interface layer (api/errors.py) maps each `code` to an HTTP status and a Problem response,
so the same use case could be called from a CLI or a worker and still make sense.
"""


class ServiceError(Exception):
    """Base class: every business error has a stable machine-readable code and a short title."""

    code = "internal_error"
    title = "Something went wrong"

    def __init__(self, detail: str | None = None) -> None:
        """detail: optional human-readable explanation for this occurrence."""
        super().__init__(detail or self.title)
        self.detail = detail


class InvalidCredentials(ServiceError):
    """Wrong email or password (we never say which one)."""

    code = "invalid_credentials"
    title = "Wrong email or password"


class Unauthorized(ServiceError):
    """Missing, expired or invalid access token."""

    code = "unauthorized"
    title = "Sign in required"


class NotFound(ServiceError):
    """The thing does not exist, or is not yours: same error, so IDs cannot be probed (Ch2)."""

    code = "not_found"
    title = "Not found"


class InvalidInput(ServiceError):
    """The request breaks a business rule that plain field validation could not catch."""

    code = "validation_error"
    title = "The request is invalid"


class NotEnoughCredits(ServiceError):
    """The caller's plan does not have enough available credits."""

    code = "insufficient_credits"
    title = "Not enough credits"


class PositionNotSold(ServiceError):
    """A report can only include positions that were sold."""

    code = "position_not_sold"
    title = "Position not sold"


class IdempotencyKeyReuse(ServiceError):
    """The same Idempotency-Key was sent with a different request."""

    code = "idempotency_key_reuse"
    title = "Idempotency-Key already used"


class NotPlanOwner(ServiceError):
    """Only the plan owner can manage its members."""

    code = "not_plan_owner"
    title = "Only the plan owner can do this"


class EmailTaken(ServiceError):
    """Someone already signed up with this email."""

    code = "email_taken"
    title = "An account with this email already exists"


class AlreadyMember(ServiceError):
    """The user already belongs to a shared plan."""

    code = "already_member"
    title = "Already in a shared plan"


class PriceProviderUnavailable(ServiceError):
    """The market-data provider can't be reached right now. Temporary."""

    code = "price_provider_unavailable"
    title = "Market data is unavailable right now"


class TiingoKeyNeeded(ServiceError):
    """The user has priced all their free stocks with the server's key; they need their own key."""

    code = "tiingo_key_needed"
    title = "Add your own Tiingo key to price more stocks"


class TiingoKeyRejected(ServiceError):
    """Tiingo says the API key a user tried to save is not valid."""

    code = "tiingo_key_rejected"
    title = "Tiingo did not accept this API key"
