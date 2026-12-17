import hashlib
import secrets

import bcrypt

# bcrypt reads at most 72 bytes of a password
PASSWORD_MAX_BYTES = 72
# Random bytes in a session token or an API key, before url-safe encoding
SESSION_TOKEN_BYTES = 32
# Key prefix by kind: sc_ sends scrapes, sf_ is a self-hosted Firecrawl worker
API_KEY_PREFIXES = {"client": "sc_", "worker": "sf_"}
# Characters of a key the dashboard shows, prefix included
API_KEY_DISPLAY_LENGTH = 10

# Checked when a username is unknown, so a login costs 1 bcrypt check either way
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"unused", bcrypt.gensalt())


def hash_password(password: str) -> str:
    """The bcrypt hash of a password up to PASSWORD_MAX_BYTES bytes."""
    password_bytes = password.encode()
    if len(password_bytes) > PASSWORD_MAX_BYTES:
        raise ValueError(f"Password is longer than {PASSWORD_MAX_BYTES} bytes")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    password_bytes = password.encode()
    if len(password_bytes) > PASSWORD_MAX_BYTES:
        return False
    return bcrypt.checkpw(password_bytes, password_hash.encode())


def verify_dummy_password(password: str):
    """Spend the time of 1 password check, for an unknown username."""
    bcrypt.checkpw(password.encode()[:PASSWORD_MAX_BYTES], _DUMMY_PASSWORD_HASH)


def new_session_token() -> str:
    return secrets.token_urlsafe(SESSION_TOKEN_BYTES)


def new_api_key(kind: str) -> tuple[str, str]:
    """A new API key of this kind and its display prefix."""
    key = API_KEY_PREFIXES[kind] + secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    return key, key[:API_KEY_DISPLAY_LENGTH]


def hash_token(token: str) -> str:
    """SHA-256 hex of a token; the database stores this, never the token."""
    return hashlib.sha256(token.encode()).hexdigest()
