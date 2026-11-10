"""Identity passed from the dashboard to the API.

The browser never calls the API. The Next.js server signs a short-lived HS256 token (``ENGAGEIQ_
IDENTITY_SECRET``, shared by both) that names the user who signed in with e-mail + password; the API
verifies it on every request and decides the role itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import jwt

IDENTITY_HEADER = "X-EngageIQ-Identity"
ISSUER = "engageiq-web"
AUDIENCE = "engageiq-api"
MAX_LIFETIME_SECONDS = 300


class InvalidIdentity(ValueError):
    pass


@dataclass(frozen=True)
class IdentityClaims:
    email: str
    name: str | None
    local: bool  # dashboard running in local mode (no sign-in) - only accepted if allowed
    since: int | None = None  # when the session was opened (epoch ms) - refused if the password changed since


def verify_identity(token: str, secret: str) -> IdentityClaims:
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER, leeway=30,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidIdentity(f"Invalid identity token: {exc}") from exc
    if int(claims["exp"]) - int(claims["iat"]) > MAX_LIFETIME_SECONDS:
        raise InvalidIdentity("Identity token lifetime too long")
    subject = str(claims.get("sub") or "").strip()
    if not subject:
        raise InvalidIdentity("Identity token has no subject")
    name = claims.get("name")
    since = claims.get("since")
    return IdentityClaims(subject, str(name) if name else None, claims.get("auth") == "local",
                          int(since) if isinstance(since, (int, float)) else None)


def issue_identity(email: str, secret: str, *, name: str | None = None, local: bool = False,
                   lifetime: int = 120, since: int | None = None) -> str:
    """Used by tests and tooling; the dashboard issues the same token with the ``jose`` library."""
    import time

    now = int(time.time())
    payload = {"sub": email, "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + lifetime,
               "auth": "local" if local else "password", "since": now * 1000 if since is None else since}
    if name:
        payload["name"] = name
    return jwt.encode(payload, secret, algorithm="HS256")
