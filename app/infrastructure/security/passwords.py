"""Password hashing with scrypt (Python standard library - no extra dependency).

Stored format: ``scrypt$<n>$<r>$<p>$<salt>$<hash>`` (URL-safe base64, no padding), so the cost can be
raised later without breaking existing passwords.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_PREFIX = "scrypt"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class ScryptPasswordHasher:
    """Implements IPasswordHasher. n=2^14, r=8 uses 16 MB and ~50 ms per hash."""

    def __init__(self, n: int = 2**14, r: int = 8, p: int = 1) -> None:
        self._n, self._r, self._p = n, r, p

    def _derive(self, password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32,
                              maxmem=256 * 1024 * 1024)

    def hash(self, password: str) -> str:
        salt = secrets.token_bytes(16)
        digest = self._derive(password, salt, self._n, self._r, self._p)
        return f"{_PREFIX}${self._n}${self._r}${self._p}${_b64(salt)}${_b64(digest)}"

    def verify(self, stored: str, password: str) -> bool:
        try:
            prefix, n, r, p, salt, digest = stored.split("$")
            if prefix != _PREFIX:
                return False
            actual = self._derive(password, _unb64(salt), int(n), int(r), int(p))
            return hmac.compare_digest(actual, _unb64(digest))
        except (ValueError, TypeError):
            return False

    def is_hash(self, value: str) -> bool:
        parts = value.split("$")
        return len(parts) == 6 and parts[0] == _PREFIX and all(parts[1:4]) and parts[1].isdigit()
