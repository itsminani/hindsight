from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/hindsight/config.py -> repository root is 4 levels up
_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """App settings, read from HINDSIGHT_* environment variables (or a local .env file).

    env: where the app runs ("local", "ci", "prod").
    log_level: minimum log level (DEBUG, INFO, WARNING...).
    contract_path: the OpenAPI file shown at /docs.
    database_url: PostgreSQL connection string. No default on purpose (it holds a password);
        anything that touches the database fails loudly if it is missing.
    seed_password: password given to the demo users by the seed script (local/demo only).
    jwt_secret: key that signs access tokens (32+ characters). No default, like database_url.
    token_lifetime_seconds: how long an access token stays valid (15 minutes).
    tiingo_api_key: the server's market-data API key (a secret). Users can also save their own in
        Settings; with neither, demo prices are used.
    free_stocks: how many different stocks each user may price with the server's Tiingo key
        before they need their own key (protects the server key's free-plan limits).
    encryption_key: Fernet key that encrypts the Tiingo keys users save (a secret, no default,
        like jwt_secret). Generate one with:
        python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    worker_poll_seconds: how long the worker sleeps when the queue is empty.
    auth_attempts_per_minute: sign-in attempts per email, and sign-ups per client, allowed each minute.
    simulate_price_outage: demos only. Every price lookup fails, to show retries and compensation.
    """

    model_config = SettingsConfigDict(env_prefix="HINDSIGHT_", env_file=_REPO_ROOT / ".env", extra="ignore")

    env: str = "local"
    log_level: str = "INFO"
    contract_path: Path = _REPO_ROOT / "contract" / "openapi.yaml"
    database_url: str | None = None
    seed_password: str | None = None
    jwt_secret: str | None = None
    token_lifetime_seconds: int = 900
    tiingo_api_key: str | None = None
    encryption_key: str | None = None
    free_stocks: int = 10
    worker_poll_seconds: float = 1.0
    auth_attempts_per_minute: int = 10
    simulate_price_outage: bool = False

    def summary(self) -> dict[str, object]:
        """The loaded settings for the startup log, with every secret hidden (Ch 11: log config at startup).

        The database shows as host:port/name (never the password); secrets only as "set" or "missing".
        """
        db = urlsplit(self.database_url) if self.database_url else None

        def state(value: str | None) -> str:
            """'set' or 'missing', never the value."""
            return "set" if value else "missing"

        return {
            "env": self.env,
            "logLevel": self.log_level,
            "database": f"{db.hostname}:{db.port or 5432}{db.path}" if db else "missing",
            "jwtSecret": state(self.jwt_secret),
            "encryptionKey": state(self.encryption_key),
            "tiingoApiKey": state(self.tiingo_api_key),
            "freeStocks": self.free_stocks,
            "simulatePriceOutage": self.simulate_price_outage,
        }

    def require_database_url(self) -> str:
        """Return the database URL, or stop with a clear message if it was never set."""
        if not self.database_url:
            raise RuntimeError("HINDSIGHT_DATABASE_URL is not set (see .env.example)")
        return self.database_url

    def require_jwt_secret(self) -> str:
        """Return the token signing key, or stop with a clear message if it was never set."""
        if not self.jwt_secret:
            raise RuntimeError("HINDSIGHT_JWT_SECRET is not set (see .env.example)")
        return self.jwt_secret

    def require_encryption_key(self) -> str:
        """Return the key that encrypts saved API keys, or stop with a clear message if it was never set."""
        if not self.encryption_key:
            raise RuntimeError("HINDSIGHT_ENCRYPTION_KEY is not set (see .env.example)")
        return self.encryption_key


@lru_cache
def get_settings() -> Settings:
    """Return the settings, loaded once and then reused (cached)."""
    return Settings()
