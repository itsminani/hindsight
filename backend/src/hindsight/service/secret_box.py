"""Encrypts the secrets users give us (their Tiingo API key) before they are stored.

Fernet, from the `cryptography` package: AES-128-CBC plus an HMAC-SHA256 tag, so a stored value can
be neither read nor changed without HINDSIGHT_ENCRYPTION_KEY. A leaked database dump alone leaks no keys.
.NET equivalent: ASP.NET Core Data Protection (IDataProtector.Protect / Unprotect).
"""

from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    """Seal (encrypt) and open (decrypt) short secrets with one key from the environment."""

    def __init__(self, key: str) -> None:
        """key: a Fernet key (32 random bytes, url-safe base64). A malformed key fails here, at startup."""
        self._fernet = Fernet(key.encode())

    def seal(self, secret: str) -> str:
        """Encrypt `secret`; the result is text, safe to store. Sealing twice gives different texts."""
        return self._fernet.encrypt(secret.encode()).decode()

    def open(self, sealed: str) -> str | None:
        """Decrypt what seal() made, or None if it can't be (tampered with, or sealed with another key)."""
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken:
            return None
