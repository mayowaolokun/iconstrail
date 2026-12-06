import hashlib
import secrets
from datetime import datetime, timedelta, timezone

INVITE_DAYS = 7


def new_token() -> str:
    """A long random value for the invite link (about 256 bits)."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """The fingerprint we store. The real token only ever lives in the link."""
    return hashlib.sha256(token.encode()).hexdigest()


def invite_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)


def is_expired(expires_at: datetime) -> bool:
    return expires_at <= datetime.now(timezone.utc)