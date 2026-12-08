import hashlib

from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def session_fingerprint(hashed_password: str) -> str:
    """Changes whenever the password changes, which signs out every other session."""
    return hashlib.sha256(hashed_password.encode()).hexdigest()[:16]