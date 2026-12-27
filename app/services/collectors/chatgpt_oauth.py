import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from app.core.utils import http_request_with_retry
from app.services.collectors.base import BaseCollector
from app.services.credential_provider import CredentialMap, credential_provider
from app.services.token_cache import borrowable_entries, token_cache

logger = logging.getLogger(__name__)


# Type checking only: the mixin is always composed into a collector, so mypy
# reads the shared attributes from BaseCollector. At runtime it stays a plain class.
if TYPE_CHECKING:
    _MixinBase = BaseCollector
else:
    _MixinBase = object


class ChatGPTWebOAuthMixin(_MixinBase):
    """Mixin for ChatGPT authentication and token management."""

    # In-memory session state, initialised by ChatGPTCollector.
    _refreshed_token: str | None
    _refreshed_for: tuple[str, str] | None
    _refreshed_token_expiry: datetime | None
    _refreshed_input_source: str
    _device_id: str

    async def _get_auth_data(self, client: httpx.AsyncClient | None) -> dict[str, Any]:
        """
        Retrieve ChatGPT auth with priority: Instance Cache -> OAUTH -> Global Cache -> Browser Cookies.
        """
        # Priority 0: Instance-level Refreshed Token (short-lived in-memory cache)
        # This is populated after a successful cookie-based refresh.
        now = datetime.now(UTC)
        pinned = token_cache.selected_source("chatgpt")
        if (
            getattr(self, "_refreshed_token", None)
            and (expiry := getattr(self, "_refreshed_token_expiry", None))
            and now < expiry
            # A bearer minted from one source's cookie must never serve another source.
            and getattr(self, "_refreshed_for", None) == pinned
        ):
            self.current_input_source = getattr(self, "_refreshed_input_source", "unknown")
            return {
                "token": self._refreshed_token,
                "source": self.DATA_SOURCE_WEB,
                "input_source": self.current_input_source,
            }

        # Priority 1 & 2: Env var or Settings (Centralized in CredentialProvider)
        # A collector pinned to a source bundle reads only that bundle, never the env /
        # Settings credential of another account.
        auth_data = (
            await asyncio.to_thread(credential_provider.get_chatgpt_data)
            if pinned is None
            else CredentialMap({}, sources={})
        )
        token = auth_data.get("access_token")
        account_id = auth_data.get("account_id")
        refresh_token = auth_data.get("refresh_token")

        if token:
            # No refresh here: ChatGPT rotates refresh tokens, a machine's login is renewed
            # by that machine's CLI (see refresh_policy), and other server-owned logins are
            # the auto-refresher's.
            input_source = getattr(auth_data, "sources", {}).get("access_token", "server")
            self.current_input_source = input_source
            return {
                "token": token,
                "account_id": account_id,
                "refresh_token": refresh_token,
                "source": self.DATA_SOURCE_API,
                "input_source": input_source,
            }

        # Priority 3: Direct OAuth token (Manual Config / Sidecar from global cache)
        cache_data = await token_cache.get_with_metadata("chatgpt", account_id=self.account_id)
        if cache_data and not cache_data[0].get("oauth_token"):
            cache_data = None
        if not cache_data:
            cache_data = await self._find_cross_account_oauth_token()
        if cache_data:
            tokens, metadata = cache_data
            if tokens.get("oauth_token"):
                source = metadata.get("source") or "sidecar"
                input_source = "config" if source in ("config", "manual_config") else "sidecar"

                logger.debug(f"Using OAuth token from cache (input_source: {input_source})")
                return {
                    "token": tokens["oauth_token"],
                    "account_id": tokens.get("account_id"),
                    "source": self.DATA_SOURCE_API,
                    "input_source": input_source,
                }

        # Priority 4: Browser Cookies (local or forwarded)
        # 4a: monolithic session token (backward compat — older browsers / manual paste)
        for c_key in (
            "session_cookie",
            "cookie_session",
            "cookie_sessionKey",
            "cookie___Secure-next-auth.session-token",
        ):
            token_metadata = await token_cache.get_with_metadata(
                "chatgpt", account_id=self.account_id
            )
            session_token = None
            input_source = "unknown"

            if token_metadata:
                tokens, metadata = token_metadata
                session_token = tokens.get(c_key)
                if session_token:
                    source_meta = metadata.get("source") or "sidecar"
                    input_source = (
                        "config" if source_meta in ("config", "manual_config") else "sidecar"
                    )

            if session_token:
                self.current_input_source = input_source
                if client:
                    # Refresh Bearer token using session cookie
                    oai_sc = tokens.get("cookie_oai-sc") if token_metadata else None
                    refreshed = await self._refresh_access_token(
                        client, session_token, oai_sc=oai_sc
                    )
                    if refreshed:
                        self._refreshed_token = refreshed
                        self._refreshed_token_expiry = now + timedelta(hours=1)
                        self._refreshed_input_source = input_source
                        self._refreshed_for = pinned
                        await self._store_refreshed_bearer(refreshed, input_source)
                        return {
                            "token": refreshed,
                            "source": self.DATA_SOURCE_WEB,
                            "input_source": input_source,
                        }
                else:
                    # When client is None (e.g. is_configured), just report that we have a session token
                    return {
                        "token": "present_via_session_cookie",
                        "source": self.DATA_SOURCE_WEB,
                        "input_source": input_source,
                    }

        # Priority 4b: Chunked NextAuth.js session token (.0 / .1 suffix).
        # Modern browsers split the token when it exceeds ~4 KB. The sidecar
        # collects each chunk under its own key; we reassemble by concatenation
        # before the /api/auth/session exchange.
        token_metadata = await token_cache.get_with_metadata("chatgpt", account_id=self.account_id)
        if token_metadata:
            tokens, metadata = token_metadata
            chunk0 = tokens.get("cookie___Secure-next-auth.session-token.0", "")
            chunk1 = tokens.get("cookie___Secure-next-auth.session-token.1", "")
            if chunk0:
                session_token = chunk0 + chunk1
                oai_sc = tokens.get("cookie_oai-sc")
                source_meta = metadata.get("source") or "sidecar"
                input_source = "config" if source_meta in ("config", "manual_config") else "sidecar"
                self.current_input_source = input_source
                if client:
                    refreshed = await self._refresh_access_token(
                        client, session_token, oai_sc=oai_sc
                    )
                    if refreshed:
                        self._refreshed_token = refreshed
                        self._refreshed_token_expiry = now + timedelta(hours=1)
                        self._refreshed_input_source = input_source
                        self._refreshed_for = pinned
                        await self._store_refreshed_bearer(refreshed, input_source)
                        return {
                            "token": refreshed,
                            "source": self.DATA_SOURCE_WEB,
                            "input_source": input_source,
                        }
                else:
                    return {
                        "token": "present_via_session_cookie",
                        "source": self.DATA_SOURCE_WEB,
                        "input_source": input_source,
                    }

        return {}

    async def _store_refreshed_bearer(self, bearer: str, input_source: str) -> None:
        """Cache the exchanged bearer for token-health visibility.

        Never when pinned to a sidecar's bundle: for a source still awaiting its identity
        ``store`` would put the bearer into the shared ``default`` slot (publishing an
        unidentified credential as a real account), and for an identified one the hour-long
        bearer would outlive its use and shadow the cookie the bundle really holds. Token
        health reads a sidecar's cookie bundle directly, so nothing is lost. Unpinned
        collectors (the server's own credential) still cache it.
        """
        meta = token_cache.current_source_metadata("chatgpt", self.account_id or "default")
        if meta and (meta.get("identity_pending") is True or meta.get("sidecar_id")):
            # Not into a sidecar's bundle either: it would outlive the hour-long bearer and
            # shadow the cookie the bundle really holds.
            return
        await token_cache.store(
            "chatgpt",
            {"oauth_token": bearer},
            account_id=self.account_id,
            source=input_source if input_source == "config" else "server",
        )

    def _adopt_pending_identity(self, email: str | None) -> None:
        """Learn the account of a credential a sidecar couldn't identify.

        Only for the identity-verification run: pinned to a source bundle the sidecar marked
        ``identity_pending``. The email becomes this collector's ``account_id``;
        ``CollectorManager`` then binds it to that exact source.
        """
        if not email or "@" not in email:
            return
        if self.account_id and self.account_id.lower() != "default":
            return
        meta = token_cache.current_source_metadata("chatgpt", self.account_id or "default")
        if not meta or meta.get("identity_pending") is not True:
            return
        from app.services.collectors.base import normalize_account_id

        self.account_id = normalize_account_id(email)

    async def _find_cross_account_oauth_token(
        self,
    ) -> tuple[dict[str, str], dict[str, Any]] | None:
        """Search every cached chatgpt account for one with a usable oauth_token.

        Identity-mismatch fallback, mirroring antigravity_oauth.py's
        _get_current_token: the sidecar may key its push under a different
        account_id than self.account_id (e.g. Codex CLI's internal account
        UUID vs. the email LatestUsage durably seeded us with). Left alone,
        get_with_metadata's own "exact key missing -> fall back to 'default'"
        convenience path would silently substitute whatever's cached under
        "default" — typically a stale dashboard-configured cookie with no
        oauth_token — so this searches for one that actually has a token
        instead of trusting that fallback.
        """
        candidates = await token_cache.get_accounts("chatgpt")
        # Never another identified account's token (multi-account).
        usable = borrowable_entries(
            [a for a in candidates if a["tokens"].get("oauth_token")],
            self.account_id,
            provider="chatgpt",
        )
        if not usable:
            return None
        newest = min(usable, key=lambda a: a["age"])
        return newest["tokens"], {
            "account_label": newest["account_label"],
            "source": newest["source"],
        }

    async def _get_device_id(self) -> str:
        """Get a device ID for ChatGPT API calls.

        Browser-cookie extraction moved to the sidecar; the server now generates
        a stable UUID per collector instance.
        """
        if not hasattr(self, "_device_id") or not self._device_id:
            self._device_id = str(uuid.uuid4())
        return self._device_id

    async def _refresh_access_token(
        self,
        client: httpx.AsyncClient,
        session_token: str,
        oai_sc: str | None = None,
    ) -> str | None:
        """Exchange session cookie for a Bearer accessToken.

        ``session_token`` may be either the monolithic
        ``__Secure-next-auth.session-token`` value or the concatenation of the
        ``.0`` / ``.1`` NextAuth.js chunks.  ``oai_sc`` is the OpenAI
        service-credential cookie that newer ChatGPT deployments require
        alongside the session token; it is sent as a second cookie when present.
        """
        try:
            url = "https://chatgpt.com/api/auth/session"
            cookie_parts = [f"__Secure-next-auth.session-token={session_token}"]
            if oai_sc:
                cookie_parts.append(f"oai-sc={oai_sc}")
            headers = {
                "Cookie": "; ".join(cookie_parts),
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36",
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://chatgpt.com/",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
                "oai-device-id": await self._get_device_id(),
                "oai-language": "en-US",
                "Priority": "u=1, i",
            }
            resp = await http_request_with_retry(client, "GET", url, headers=headers, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                return data.get("accessToken")
            logger.warning(
                "Failed to refresh ChatGPT token: HTTP %d — %s",
                resp.status_code,
                resp.text[:300],
            )
        except Exception as e:
            # Class only: the message of a malformed-header error can echo the cookie value.
            logger.warning("Error refreshing ChatGPT token: %s", type(e).__name__)
        return None
