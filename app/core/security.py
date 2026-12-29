"""Admin auth for mutation endpoints.

`resolve_auth` is the single source of truth for "is this caller allowed?"
— shared by the `require_admin_key` dependency and the `/system/settings`
auth probe so the two can never drift. It returns a structured `AuthResult`
(issue #103) carrying both a coarse `actor_type` and, when a reverse proxy
supplies it, the asserted user identity for the audit log.

The companion ``validate_ingest_auth`` is the single source of truth for
the sidecar-facing HMAC scheme used by ``/fleet/ingest`` and (post #288)
``/fleet/credentials/manifest``. Extracted so any future endpoint that
needs the same shape inherits one canonical scheme — a change in the
skew window, header layout, or signature construction can't accidentally
diverge between the two endpoints.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import logging
import math
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import cast

from fastapi import Cookie, Depends, Header, HTTPException, Request
from sqlmodel import Session

from app.core.body_limit import MAX_REQUEST_BODY_BYTES
from app.core.config import settings
from app.core.db import get_session
from app.core.forward_auth_jwt import ProxyIdentity, verify_identity_token
from app.core.net import LOOPBACK_HOSTS
from app.core.rate_limit import attempt_admin_key, check_admin_key_rate_limit
from app.core.replay import claim_signature
from app.core.sessions import verify_session
from app.core.utils import scrub_log

logger = logging.getLogger(__name__)

# Name of the HttpOnly cookie minted by POST /auth/session.
SESSION_COOKIE = "runway_session"

# Static fallback checked when the configured FORWARD_AUTH_USER_HEADER isn't
# present, kept for back-compat with the CGI-style Remote-User convention.
# The primary header name is configurable so Authentik's outpost headers
# (X-authentik-username / -email / -groups) work with no proxy-side renaming.
_REMOTE_USER_FALLBACK_HEADER = "Remote-User"

# Some proxies (Authentik) delimit multi-valued group headers with "|"
# rather than ",", since group names may themselves contain commas.
_GROUP_SPLIT_RE = re.compile(r"[,|\s]+")

# Legacy `actor` strings kept stable for audit-log readers; actor_types that
# aren't listed here label themselves ("localhost", "session", "api-key").
# A scoped key ("scoped-key") always carries its name as actor_id.
_ACTOR_LABELS = {"none": "no-admin-key-configured"}


@dataclass(frozen=True)
class AuthResult:
    """Outcome of an auth check.

    actor_type ∈ {"localhost","proxy","session","api-key","scoped-key","none"}.
    actor_id is the proxy-asserted user, or ``api-key:<name>`` for a scoped
    key (issue #997). actor_meta carries proxy extras
    (email, groups) destined for the audit log.
    """

    authenticated: bool
    actor_type: str
    actor_id: str | None = None
    actor_meta: dict[str, str] | None = None

    @property
    def actor(self) -> str:
        """Human-readable label for audit_log's legacy `actor` column."""
        if self.actor_id:
            return self.actor_id
        return _ACTOR_LABELS.get(self.actor_type, self.actor_type)


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two strings in constant time using their UTF-8 byte encodings.

    ``hmac.compare_digest(str, str)`` raises ``TypeError`` if either string
    contains non-ASCII characters. Encoding both sides to UTF-8 bytes keeps
    the comparison constant-time while returning ``False`` cleanly on any
    mismatch (or ``True`` when both sides carry the same non-ASCII secret).
    ``surrogatepass`` covers a lone surrogate, which a JSON string can carry
    but a strict UTF-8 encode rejects.
    """
    return hmac.compare_digest(
        a.encode("utf-8", errors="surrogatepass"), b.encode("utf-8", errors="surrogatepass")
    )


def _header_key_matches(header: str, secret: str) -> bool:
    """Compare an HTTP header value with *secret*, whichever charset the client used.

    Header bytes are decoded as Latin-1, so a non-ASCII key sent as UTF-8 (what
    curl does in a UTF-8 terminal) arrives garbled. Re-encoding as Latin-1
    recovers the bytes that were sent, and those are compared as UTF-8.
    """
    if constant_time_equals(header, secret):
        return True
    try:
        sent = header.encode("latin-1")
    except UnicodeEncodeError:  # not a decoded header value
        return False
    return hmac.compare_digest(sent, secret.encode("utf-8", errors="surrogatepass"))


def _identity_from_headers(request: Request) -> ProxyIdentity | None:
    """The identity a proxy asserts in plain headers.

    The Remote-User fallback only applies when FORWARD_AUTH_USER_HEADER is
    left at its default. Once an operator points it at a proxy-specific
    header (e.g. X-authentik-username), Remote-User is no longer a header
    that proxy is known to strip on its own bypass/unauthenticated routes
    (docs/forward-auth.md §5) — honoring it there would let a request that
    reaches the app without going through the configured header still
    forge an identity via the CGI-convention fallback name.
    """
    user = request.headers.get(settings.FORWARD_AUTH_USER_HEADER)
    if not user and settings.uses_default_forward_auth_user_header:
        user = request.headers.get(_REMOTE_USER_FALLBACK_HEADER)
    if not user:
        return None
    groups = request.headers.get(settings.FORWARD_AUTH_GROUPS_HEADER, "")
    meta: dict[str, str] = {}
    email = request.headers.get(settings.FORWARD_AUTH_EMAIL_HEADER)
    if email:
        meta["email"] = email
    if groups:
        meta["groups"] = groups
    return ProxyIdentity(
        user=user,
        groups=frozenset(g for g in _GROUP_SPLIT_RE.split(groups) if g),
        meta=meta or None,
    )


def _proxy_identity(request: Request) -> ProxyIdentity | None:
    """Who a trusted proxy says the caller is.

    With the token check on, only the verified token counts: no plain identity
    header is read, so there is nothing to fall back to.
    """
    secret = settings.FORWARD_AUTH_JWT_SECRET.get_secret_value()
    if not secret:
        return _identity_from_headers(request)
    return verify_identity_token(
        request.headers.get(settings.FORWARD_AUTH_JWT_HEADER),
        secret=secret,
        issuer=settings.FORWARD_AUTH_JWT_ISSUER,
        audience=settings.FORWARD_AUTH_JWT_AUDIENCE,
    )


def _proxy_authorized(identity: ProxyIdentity) -> bool:
    """Optional defense-in-depth allowlist on top of the IP trust gate.

    Empty allow-lists (the default) trust any user the proxy asserts — the
    IP allowlist plus the identity provider's own app binding is the only
    gate, matching pre-existing behavior. When either list is configured,
    the asserted user must appear in ALLOWED_USERS or share a group with
    ALLOWED_GROUPS.
    """
    allowed_users = settings.forward_auth_allowed_users
    allowed_groups = settings.forward_auth_allowed_groups
    if not allowed_users and not allowed_groups:
        return True
    return identity.user in allowed_users or bool(identity.groups & allowed_groups)


def resolve_auth(
    request: Request,
    *,
    x_admin_key: str | None,
    session_cookie: str | None,
) -> AuthResult:
    """Evaluate the bypass ladder for a request. Pure aside from `verify_session`.

    Order: no-key-configured (loopback bind only) → localhost trust →
    reverse-proxy trust → session cookie → X-Admin-Key header.
    """
    # Falsy (None, or a blank string that slipped past config normalization)
    # means no admin key is configured. Only a bare bypass when the server
    # itself is loopback-only — `_validate_security_invariants` refuses to
    # start a non-loopback bind with no key and no forward-auth, so
    # reaching this branch on a network bind would mean that gate was
    # skipped (e.g. a monkeypatched Settings in a test); still worth an
    # explicit check rather than trusting the invariant blindly here too.
    #
    # Deliberately NOT `is_loopback_bind()` here: that helper does a late
    # `from app.core.config import settings as _settings` specifically so
    # `/fleet/config` always reads the live module after a test's
    # `importlib.reload(app.core.config)` (PR #297 / issue #291). This
    # function already reads the *bound* `settings` name captured at this
    # module's own import time — mixing the two inside one function would
    # split-brain: after a reload elsewhere in the same test session, this
    # bound `settings` and `is_loopback_bind()`'s freshly-imported one could
    # disagree, since a test patching this module's `settings` (the
    # convention every other check below and every existing auth test uses)
    # wouldn't reach the other. Match `settings.APP_HOST` on the same bound
    # object step 1 below already reads.
    # Vite overwrites this downgrade marker; caller input never grants trust.
    remote_dev = request.headers.get("X-Runway-Dev-Remote") == "1"
    if not remote_dev and not settings.ADMIN_API_KEY and settings.APP_HOST in LOOPBACK_HOSTS:
        return AuthResult(True, "none")

    client_host = request.client.host if request.client else None

    # 1. Local trust (zero-touch local usage). Only when client IS localhost
    # AND the server is bound to localhost-only.
    if (
        not remote_dev
        and client_host in ("127.0.0.1", "::1")
        and settings.APP_HOST in LOOPBACK_HOSTS
    ):
        return AuthResult(True, "localhost")

    # 2. Reverse-proxy trust — only when forward-auth is in effect
    # (`Settings.forward_auth_enabled`), then gated by an IP allowlist so the
    # identity can't be forged by an arbitrary client, with an optional
    # group/user allowlist layered on top. Header names are configurable (defaults
    # match the previous X-Forwarded-User/Remote-User hardcoding) so an
    # Authentik outpost's native X-authentik-* headers work directly. With
    # FORWARD_AUTH_JWT_SECRET set, identity comes from the signed token instead.
    if (
        not remote_dev
        and settings.forward_auth_enabled
        and client_host in settings.trusted_proxy_ips
    ):
        identity = _proxy_identity(request)
        if identity and _proxy_authorized(identity):
            return AuthResult(True, "proxy", actor_id=identity.user, actor_meta=identity.meta)

    # 3. Browser session cookie (admin key already exchanged at /auth/session).
    if verify_session(session_cookie):
        return AuthResult(True, "session")

    # 4. Standard API key — constant-time compare to prevent a timing oracle.
    # Guard on a configured key too: an unset ADMIN_API_KEY here means we're
    # on a non-loopback bind with no key configured (reachable only if the
    # startup gate above was bypassed, e.g. a test monkeypatching Settings
    # after import) — compare_digest against "" must never accept an empty
    # X-Admin-Key header as a match.
    if (
        settings.ADMIN_API_KEY
        and x_admin_key is not None
        and _header_key_matches(x_admin_key, settings.ADMIN_API_KEY)
    ):
        return AuthResult(True, "api-key")

    return AuthResult(False, "none")


def _too_many_failed_keys(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many failed admin key attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


def _resolve_without_key(
    request: Request, x_admin_key: str | None, session_cookie: str | None
) -> AuthResult:
    """Run every rung of `resolve_auth` except the admin key.

    429 when the caller still needs the key it sent and is locked out. A caller
    who is authenticated some other way, or who sends no key, is never limited.
    """
    result = resolve_auth(request, x_admin_key=None, session_cookie=session_cookie)
    if not result.authenticated and x_admin_key:
        retry_after = check_admin_key_rate_limit(request)
        if retry_after is not None:
            raise _too_many_failed_keys(retry_after)
    return result


def _resolve_key(request: Request, x_admin_key: str | None) -> AuthResult:
    """Check the admin key, counting a wrong one towards the caller's limit.

    Callers rule out a valid scoped key first: it is not a guess, and looking it
    up needs the database, which must stay outside the limiter's lock.
    """
    result = AuthResult(False, "none")
    if not x_admin_key:
        return result

    def verify() -> bool:
        nonlocal result
        result = resolve_auth(request, x_admin_key=x_admin_key, session_cookie=None)
        return result.authenticated

    _, retry_after = attempt_admin_key(request, verify)
    if retry_after is not None:
        raise _too_many_failed_keys(retry_after)
    return result


def _resolve_request_session(request: Request) -> tuple[Session, Callable[[], None]]:
    """Open a DB session honoring FastAPI dependency overrides when present."""
    app_obj = getattr(request, "app", None)
    overrides = getattr(app_obj, "dependency_overrides", None)
    provider = (
        overrides.get(get_session, get_session) if isinstance(overrides, dict) else get_session
    )
    supplied = provider()
    if inspect.isgenerator(supplied):
        gen = cast(Iterator[Session], supplied)
        return next(gen), supplied.close
    return cast(Session, supplied), lambda: None


def _is_valid_scoped_key(request: Request, x_admin_key: str | None) -> bool:
    """True when *x_admin_key* is a valid, active ``usage:read`` scoped key."""
    from app.services import api_keys

    if not x_admin_key or not x_admin_key.startswith(api_keys.KEY_PREFIX):
        return False
    session, close_session = _resolve_request_session(request)
    try:
        return (
            api_keys.authenticate(session, x_admin_key, api_keys.USAGE_READ, touch=False)
            is not None
        )
    finally:
        close_session()


def resolve_auth_limited(
    request: Request, *, x_admin_key: str | None, session_cookie: str | None
) -> AuthResult:
    """`resolve_auth` behind the failed-key limit, for a route that answers
    unauthenticated callers too. Blocking (may query the database); raises 429
    for a locked-out caller that sends a key."""
    result = _resolve_without_key(request, x_admin_key, session_cookie)
    if result.authenticated or _is_valid_scoped_key(request, x_admin_key):
        return result
    return _resolve_key(request, x_admin_key)


async def require_admin_key(
    request: Request,
    x_admin_key: str = Header(default=None),
    session_cookie: str = Cookie(default=None, alias=SESSION_COOKIE),
) -> None:
    """Gate a mutation on `resolve_auth`. 403 when the caller isn't authenticated,
    429 once a client has sent too many wrong keys.

    Proxy identity headers are read directly off `request.headers` inside
    `resolve_auth` (their names are configurable), not as FastAPI `Header`
    params here — that keeps this signature stable regardless of which
    header names an operator points at.

    Side effect: stashes the full `AuthResult` on `request.state.auth` (and a
    legacy `request.state.admin_actor` string) so the audit log can attribute
    the mutation. See `app.services.audit_log`.
    """
    # In a thread: verifying a cookie may read or write the session secret.
    result = await asyncio.to_thread(_resolve_without_key, request, x_admin_key, session_cookie)
    if not result.authenticated and not await asyncio.to_thread(
        _is_valid_scoped_key, request, x_admin_key
    ):
        result = _resolve_key(request, x_admin_key)
    request.state.auth = result
    request.state.admin_actor = result.actor
    if not result.authenticated:
        raise HTTPException(status_code=403, detail="Invalid or missing admin key")


# Methods a usage:read key may use. Enforced here, not by route choice, so a
# future write route added to a usage router can't inherit read-key access.
_READ_METHODS = frozenset({"GET", "HEAD"})


def require_usage_read(
    request: Request,
    x_admin_key: str = Header(default=None),
    session_cookie: str = Cookie(default=None, alias=SESSION_COOKIE),
    session: Session = Depends(get_session),
) -> None:
    """Gate ``/api/v1/usage/*``: full admin auth, or a ``usage:read`` scoped key.

    Every rung of the admin ladder (`resolve_auth`) still applies — a scoped
    key never satisfies `require_admin_key`, so it cannot mint a session
    cookie (`POST /auth/session`) or reach ``/system/*``. A scoped key is
    only consulted for GET/HEAD, and arrives in the same ``X-Admin-Key``
    header so an existing client just swaps the value.
    """
    result = _resolve_without_key(request, x_admin_key, session_cookie)
    if not result.authenticated:
        from app.services import api_keys

        can_read = request.method in _READ_METHODS
        key = api_keys.authenticate(session, x_admin_key, api_keys.USAGE_READ, touch=can_read)
        if key is None:
            result = _resolve_key(request, x_admin_key)
        elif can_read:
            result = AuthResult(True, "scoped-key", actor_id=f"api-key:{key.name}")
    request.state.auth = result
    request.state.admin_actor = result.actor
    if not result.authenticated:
        raise HTTPException(status_code=403, detail="Invalid or missing admin key")


def may_trigger_collection(request: Request) -> bool:
    """False for a ``usage:read`` scoped key: it only reads, so it must not start
    a collection cycle (network calls, token refreshes, auth-failure flags) as a
    side effect, e.g. the empty-``LatestUsage`` bootstrap fallback (#997)."""
    auth = getattr(request.state, "auth", None)
    return getattr(auth, "actor_type", None) != "scoped-key"


async def validate_ingest_auth(
    request: Request,
    x_signature: str | None = Header(default=None, alias="X-Signature"),
    x_timestamp: str | None = Header(default=None, alias="X-Timestamp"),
    *,
    session: Session | None = None,
    purpose: str = "ingest",
) -> bytes:
    """Shared HMAC pre-flight for ingest-side endpoints (``/fleet/ingest``,
    ``/fleet/credentials/manifest``).

    Returns the raw request body on success so the caller can parse it as
    the next step. Raises ``HTTPException`` with the documented status
    code on any failure — no caller ever needs to know the skew window,
    the body cap, or the signature construction. This is the
    canonical scheme — any change to the HMAC pre-flight MUST land
    here, never in a duplicate copy at the endpoint.

    Errors:
    - 503 ``INGEST_API_KEY`` empty / insecure default (endpoint disabled)
    - 401 missing headers, malformed timestamp, signature mismatch
    - 400 timestamp skew outside ``[now - 300, now + 60]``
    - 413 body larger than 8 MB
    """
    # Read settings via the canonical module path so test fixtures that
    # ``patch("app.core.config.settings")`` observe the same value the
    # helper sees. Importing at call time also avoids a module-load race
    # with conftest fixtures that swap settings before the app is
    # constructed. The fleet endpoints read settings the same way — a
    # call-time import, never a module-level ``settings`` — so there is no
    # second patch target to keep in sync.
    from app.core.config import settings as _settings

    if not _settings.INGEST_API_KEY:
        logger.error("INGEST_API_KEY is empty — sidecar endpoint is disabled")
        raise HTTPException(
            status_code=503,
            detail="Sidecar endpoint not configured: INGEST_API_KEY is empty",
        )
    if _settings.INGEST_API_KEY_IS_INSECURE_DEFAULT:
        logger.error("INGEST_API_KEY is the default insecure value — sidecar endpoint is disabled")
        raise HTTPException(
            status_code=503,
            detail=("Sidecar endpoint not configured: INGEST_API_KEY must be changed from default"),
        )

    if not x_signature or not x_timestamp:
        logger.warning("Sidecar attempt with missing HMAC headers")
        raise HTTPException(
            status_code=401,
            detail="Missing HMAC signature or timestamp",
        )

    try:
        ts = float(x_timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid X-Timestamp format") from None

    if not math.isfinite(ts):
        raise HTTPException(status_code=401, detail="Invalid X-Timestamp format")

    now = time.time()
    skew = now - ts
    # 5-minute window for past timestamps, 60s for future drift.
    # ``skew`` is a float we computed — safe to interpolate; the
    # response body in ``detail`` echoes the same value but is
    # serialized via FastAPI's JSON encoder (CR/LF escaping is handled
    # there). The HMAC-mismatch log line below DOES wrap user input,
    # because ``x_signature`` is fully attacker-controlled and is
    # reached before signature validation passes (PR #290 round-2
    # review, Hermes warning #4 + CodeQL log-injection).
    if skew < -60 or skew > 300:
        logger.warning(f"Sidecar attempt with rejected timestamp: {skew:.0f}s difference")
        raise HTTPException(
            status_code=400,
            detail={
                "error": "timestamp_expired" if skew > 0 else "timestamp_future",
                "skew_seconds": round(skew, 1),
                "message": "Clock skew detected. Please check NTP sync on the sidecar machine.",
            },
        )

    # Enforce the cap while receiving, including chunked / dishonest lengths.
    limit = MAX_REQUEST_BODY_BYTES
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            length = int(content_length)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length") from None
        if length < 0:
            raise HTTPException(status_code=400, detail="Invalid Content-Length")
        if length > limit:
            raise HTTPException(status_code=413, detail="Request body too large")
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > limit:
            raise HTTPException(status_code=413, detail="Request body too large")
        chunks.extend(chunk)
    body_bytes = bytes(chunks)

    key = _settings.INGEST_API_KEY
    message = f"{x_timestamp}".encode() + body_bytes
    device_id = request.headers.get("X-Runway-Device-Id")
    if device_id is not None:
        from app.services import sidecar_devices

        device_key = await asyncio.to_thread(
            sidecar_devices.request_authentication_key, session, device_id
        )
        if device_key is None:
            raise HTTPException(status_code=401, detail="Invalid sidecar device credentials")
        key = device_key
        message = sidecar_devices.message(device_id, x_timestamp, purpose, body_bytes)
    expected_sig = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    if not constant_time_equals(x_signature, expected_sig):
        logger.warning("Sidecar HMAC mismatch")
        raise HTTPException(status_code=401, detail="Invalid HMAC signature")

    await asyncio.to_thread(claim_signature, key, x_signature)
    if device_id is not None:
        request.state.sidecar_device_id = device_id
    return body_bytes


def verify_config_signature(request: Request, *, session: Session | None = None) -> bool:
    """Optional HMAC check for ``GET /api/v1/fleet/config``.

    Returns ``False`` when the request is unsigned (or no ingest key is
    configured, so nothing can be verified) — the caller then serves the
    redacted view. Raises 401 / 400 for a signature that is *present* but
    wrong or stale, so a misconfigured sidecar fails loudly instead of
    silently losing its hints.

    Signed message: ``timestamp + "GET:" + raw query string`` — mirrors
    ``scripts/sidecar_pkg/credentials.py:config_request_signature``. Binding
    the query (``sidecar_id=…``) stops a captured signature from being
    replayed to read another machine's scoped hints.
    """
    from app.core.config import settings as _settings

    x_signature = request.headers.get("X-Signature")
    x_timestamp = request.headers.get("X-Timestamp")
    if not x_signature or not x_timestamp:
        return False
    if not _settings.INGEST_API_KEY or _settings.INGEST_API_KEY_IS_INSECURE_DEFAULT:
        return False
    try:
        skew = time.time() - float(x_timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid X-Timestamp format") from None
    if not math.isfinite(skew):
        raise HTTPException(status_code=401, detail="Invalid X-Timestamp format")
    if skew < -60 or skew > 300:
        raise HTTPException(status_code=400, detail="X-Timestamp outside the allowed window")
    key = _settings.INGEST_API_KEY
    message = f"{x_timestamp}GET:{request.url.query}".encode()
    device_id = request.headers.get("X-Runway-Device-Id")
    if device_id is not None:
        from app.services import sidecar_devices

        device_key = sidecar_devices.request_authentication_key(session, device_id)
        if device_key is None:
            raise HTTPException(status_code=401, detail="Invalid sidecar device credentials")
        key = device_key
        message = sidecar_devices.message(
            device_id, x_timestamp, "config", request.url.query.encode()
        )
    expected = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    if not constant_time_equals(x_signature, expected):
        source = request.client.host if request.client else "unknown"
        logger.warning("fleet/config: HMAC mismatch from %s", scrub_log(source))
        raise HTTPException(status_code=401, detail="Invalid HMAC signature")
    claim_signature(key, x_signature)
    if device_id is not None:
        request.state.sidecar_device_id = device_id
    return True


def is_loopback_bind() -> bool:
    """True when the server only listens on loopback (local topology)."""
    from app.core.config import settings as _settings

    return _settings.APP_HOST in LOOPBACK_HOSTS
