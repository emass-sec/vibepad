import hashlib
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import settings

_hasher = PasswordHasher()
# Verified against when a username doesn't exist, so login timing doesn't reveal which do.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing")

# Bounds concurrent argon2 work (64 MiB each) across all requests in this process. Acquiring
# blocks, so callers must run in a worker thread (sync routes, run_in_threadpool, the CLI), never
# on the event loop.
_hash_slots = threading.BoundedSemaphore(settings.password_hash_concurrency)


class PasswordHashBusy(Exception):
    """No hashing slot became free within PASSWORD_HASH_TIMEOUT_SECONDS; nothing was hashed."""


@contextmanager
def _hash_slot() -> Iterator[None]:
    if not _hash_slots.acquire(timeout=settings.password_hash_timeout_seconds):
        raise PasswordHashBusy
    try:
        yield
    finally:
        _hash_slots.release()


def hash_password(password: str) -> str:
    with _hash_slot():
        return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    with _hash_slot():
        try:
            return (
                _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
            )
        except (VerificationError, InvalidHashError):
            return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
