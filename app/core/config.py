# app/core/config.py
import logging
import os
import platform
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, ValidationInfo, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.net import LOOPBACK_HOSTS

logger = logging.getLogger(__name__)


def get_platform_data_dir(app_name: str) -> str:
    """Get the platform-specific directory for user data."""
    system = platform.system()
    home = os.path.expanduser("~")
    if system == "Windows":
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            return os.path.join(local_app_data, app_name)
        return os.path.join(home, "AppData", "Local", app_name)
    if system == "Darwin":
        return os.path.join(home, "Library", "Application Support", app_name)
    xdg_data_home = os.getenv("XDG_DATA_HOME")
    if xdg_data_home:
        return os.path.join(xdg_data_home, app_name)
    return os.path.join(home, ".local", "share", app_name)


def get_platform_config_dir(app_name: str) -> str:
    """Get the platform-specific directory for user configuration."""
    if app_name == "runway":
        override = os.getenv("RUNWAY_CONFIG_DIR")
        if override:
            return override

    system = platform.system()
    home = os.path.expanduser("~")
    if system == "Windows":
        app_data = os.getenv("APPDATA")
        if app_data:
            return os.path.join(app_data, app_name)
        return os.path.join(home, "AppData", "Roaming", app_name)
    if system == "Darwin":
        return os.path.join(home, "Library", "Application Support", app_name)
    xdg_config_home = os.getenv("XDG_CONFIG_HOME")
    if xdg_config_home:
        return os.path.join(xdg_config_home, app_name)
    return os.path.join(home, ".config", app_name)


DEFAULT_INGEST_API_KEY = "sidecar-default-secret"

# HS256 needs a key at least as long as its digest (RFC 7518 §3.2).
MIN_FORWARD_AUTH_JWT_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    PROJECT_NAME: str = "Runway — AI Limits Dashboard"

    @field_validator("ADMIN_API_KEY", "DB_ENCRYPTION_KEY", "INGEST_API_KEY", mode="before")
    @classmethod
    def _normalize_secret(cls, v: object, info: ValidationInfo) -> object:
        """Strip whitespace and treat a blank value as unset.

        `ADMIN_API_KEY=` in a `.env` parses to `""`, not `None`. Without this,
        `""` reads as "configured" to `is not None`/`is None` checks but as
        "unset" to truthiness gates — and the empty admin key would even pass a
        `compare_digest("", "")`, authenticating any caller sending an empty
        header. Collapsing blank → `None` makes every downstream check agree.
        `INGEST_API_KEY` keeps `""` (its "disabled" sentinel), just de-padded.
        """
        if not isinstance(v, str):
            return v
        v = v.strip()
        if v == "" and info.field_name in ("ADMIN_API_KEY", "DB_ENCRYPTION_KEY"):
            return None
        return v

    # GitHub OAuth
    GITHUB_CLIENT_ID: str = "Iv1.b507a08c87ecfe98"

    # Provider tokens
    CHATGPT_OAUTH_TOKEN: str = ""
    CLAUDE_CODE_OAUTH_TOKEN: str = ""
    OLLAMA_SESSION_TOKEN: str = ""
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_HTTP_REFERER: str = ""
    OPENROUTER_X_TITLE: str = "Runway"
    DEEPSEEK_API_KEY: str = ""
    MINIMAX_API_KEY: str = ""
    MINIMAX_HOST: str = ""  # Bare domain override for China: "minimaxi.com"
    OPENCODE_GO_API_KEY: str = ""
    OPENCODE_API_KEY: str = ""
    OLLAMA_API_KEY: str = ""
    ZAI_API_KEY: str = ""
    ZAI_API_HOST: str = ""  # Override: "open.bigmodel.cn" for China
    ZAI_QUOTA_URL: str = ""  # Override: full URL to quota endpoint
    KIMI_API_KEY: str = ""
    KIMI_AUTH_TOKEN: str = ""
    KIMI_K2_API_KEY: str = ""
    KIMI_CODE_API_KEY: str = ""  # Kimi For Coding API key (kimi.com/code/console)
    KIMI_CODE_BASE_URL: str = ""  # Override for compatible proxies (default: https://api.kimi.com)

    INGEST_API_KEY: str = ""  # Default empty = disabled; set to non-empty to enable ingestion
    ADMIN_API_KEY: str | None = None

    # TTL for short-lived credential tokens issued in /fleet/config. See
    # app/services/credential_token.py for the wire format. The companion
    # redeem endpoint (POST /api/v1/fleet/credentials/redeem) lands in the
    # follow-up PR alongside its first production caller — see PR #283.
    # The sidecar is expected to refetch tokens on its normal heartbeat
    # cadence; the TTL intentionally caps blast radius if a token leaks.
    CREDENTIAL_TOKEN_TTL_SECONDS: int = 3600

    # Safe quota previews shown for unresolved sidecar credentials are cleared
    # after this age. They are only diagnostic context, not account history.
    PENDING_CREDENTIAL_PREVIEW_MAX_AGE_SECONDS: int = Field(default=86400, gt=0)

    # Sidecar pairing (runway-sidecar://pair deep links, POST /fleet/pair).
    # PUBLIC_URL pins the server URL handed to paired sidecars; empty = use the
    # URL the admin's browser is on (sent by the dashboard), else the request's
    # base URL. Codes are one-time and expire after PAIRING_CODE_TTL_SECONDS.
    PUBLIC_URL: str = ""
    PAIRING_CODE_TTL_SECONDS: int = 600

    # Comma-separated list of reverse-proxy IPs allowed to assert auth via
    # X-Forwarded-User / Remote-User headers, when forward-auth is in use (see
    # FORWARD_AUTH_ENABLED). Without this, anyone could forge the header.
    TRUSTED_PROXY_IPS: str = ""

    # Whether a proxy in TRUSTED_PROXY_IPS authenticates users. An explicit
    # value wins. Unset (or blank) infers it: true only when
    # FORWARD_AUTH_USER_HEADER is changed or an allow-list is configured.
    FORWARD_AUTH_ENABLED: bool | None = None

    @field_validator("FORWARD_AUTH_ENABLED", mode="before")
    @classmethod
    def _blank_is_unset(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip() or None
        return v

    # Comma-separated list of reverse-proxy IPs whose X-Forwarded-For is used
    # to key rate limits. Grants no identity trust and does not satisfy the
    # ADMIN_API_KEY / forward-auth startup gate. TRUSTED_PROXY_IPS entries
    # are honoured for rate limiting too.
    RATE_LIMIT_PROXY_IPS: str = ""

    # Header names the trusted proxy asserts identity in. Defaults match the
    # oauth2-proxy/Authelia convention; point these at Authentik's outpost
    # headers (X-authentik-username / X-authentik-email / X-authentik-groups)
    # to use Authentik without any header renaming at the proxy.
    FORWARD_AUTH_USER_HEADER: str = "X-Forwarded-User"
    FORWARD_AUTH_EMAIL_HEADER: str = "X-Forwarded-Email"
    FORWARD_AUTH_GROUPS_HEADER: str = "X-Forwarded-Groups"

    # Optional defense-in-depth authorization on top of the IP allowlist.
    # Comma-separated. Empty (default) = trust any user the proxy asserts,
    # matching today's behavior. When set, an asserted user must appear in
    # ALLOWED_USERS or have a group (from FORWARD_AUTH_GROUPS_HEADER) in
    # ALLOWED_GROUPS, or the proxy branch is not granted (falls through to
    # session cookie / admin key instead of a hard 403).
    FORWARD_AUTH_ALLOWED_GROUPS: str = ""
    FORWARD_AUTH_ALLOWED_USERS: str = ""

    # Verification of the signed identity token from an Authentik forward-auth
    # proxy (HS256 with the provider's client secret). Setting the secret turns
    # it on: identity then comes only from the token's claims, never from the
    # FORWARD_AUTH_*_HEADER values. See docs/forward-auth.md.
    FORWARD_AUTH_JWT_SECRET: SecretStr = SecretStr("")
    FORWARD_AUTH_JWT_ISSUER: str = ""
    FORWARD_AUTH_JWT_AUDIENCE: str = ""
    FORWARD_AUTH_JWT_HEADER: str = "X-authentik-jwt"

    @field_validator(
        "FORWARD_AUTH_JWT_SECRET",
        "FORWARD_AUTH_JWT_ISSUER",
        "FORWARD_AUTH_JWT_AUDIENCE",
        "FORWARD_AUTH_JWT_HEADER",
        mode="before",
    )
    @classmethod
    def _strip_jwt_setting(cls, v: object, info: ValidationInfo) -> object:
        if not isinstance(v, str):
            return v
        v = v.strip()
        if not v and info.field_name == "FORWARD_AUTH_JWT_HEADER":
            return cls.model_fields[info.field_name].default
        return v

    # Operator's assertion that something in front of the server (nginx,
    # caddy, cloudflare, kube ingress, etc.) terminates TLS. Required to
    # start when bound to a non-localhost interface — sidecar payloads
    # carry OAuth tokens and cookies, and HMAC protects integrity but
    # not confidentiality. Localhost binds don't need it.
    TLS_TERMINATED: bool = False

    # Lifetime of a browser session cookie minted by exchanging the admin
    # key at POST /auth/session. The "remember me" path uses the longer
    # window; the default path the shorter one. Revoking every session at
    # once is a SESSION_SECRET rotation (POST /auth/revoke-all), independent
    # of these expiries. See app/core/sessions.py.
    SESSION_LIFETIME_HOURS: int = 12
    SESSION_REMEMBER_DAYS: int = 30

    # OAuth credentials
    GEMINI_OAUTH_CLIENT_ID: str = ""
    GEMINI_OAUTH_CLIENT_SECRET: str = ""
    CLAUDE_OAUTH_CLIENT_ID: str = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"

    # Background OAuth auto-refresh — scans the in-memory token cache and
    # refreshes any JWT-bearing token whose `exp` falls inside the threshold.
    # Independent from the collector's opportunistic refresh, so tokens stay
    # fresh even when the poller is dormant.
    TOKEN_AUTO_REFRESH_ENABLED: bool = True
    TOKEN_AUTO_REFRESH_INTERVAL_SECONDS: int = 300
    TOKEN_AUTO_REFRESH_THRESHOLD_SECONDS: int = 600

    # Background sidecar version checker — polls GitHub Releases on startup and
    # every 24h so the fleet view can flag outdated sidecars. Disabled in the
    # demo so captures never depend on live GitHub releases.
    SIDECAR_VERSION_CHECK_ENABLED: bool = True

    # Server-side collector for Claude Code cloud-runner sessions (message and per-turn events
    # from each session's history). On by default; it does nothing without an eligible Code
    # OAuth login. Set CLAUDE_CLOUD_COLLECTOR_ENABLED=false to turn it off. See
    # docs/collection_logic.md and docs/claude-cloud-event-contract.md.
    CLAUDE_CLOUD_COLLECTOR_ENABLED: bool = True
    CLAUDE_CLOUD_COLLECTOR_INTERVAL_SECONDS: int = 1800
    # Usage events read from each OpenCode account's console request log. A no-op for an account
    # without console cookies. See app/services/opencode_console_events.py.
    OPENCODE_CONSOLE_EVENTS_ENABLED: bool = True
    OPENCODE_CONSOLE_EVENTS_INTERVAL_SECONDS: int = 300
    # Usage events read from the Cursor dashboard for unified Grok (Cursor-issued) logins. A
    # no-op for an account without one. See app/services/xai_cloud_events.py.
    XAI_CLOUD_EVENTS_ENABLED: bool = True
    XAI_CLOUD_EVENTS_INTERVAL_SECONDS: int = 300

    KEYCHAIN_PROMPT_MODE: str = "always"

    # Quota limits
    CLAUDE_MAX_LIMIT: int = 10000000
    CLAUDE_PRO_LIMIT: int = 2000000
    CLAUDE_FREE_LIMIT: int = 500000

    # Path settings — the server reads no credential files except Runway's own. Sidecars
    # own every CLI login / session dir; the former CLAUDE_*/GEMINI_*/CHATGPT_*/
    # ANTIGRAVITY_* path settings were removed (a leftover env var is ignored).
    GITHUB_OAUTH_PATH: str = Field(
        default_factory=lambda: os.path.join(get_platform_config_dir("runway"), "github_oauth.json")
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def data_dir(self) -> str:
        return get_platform_data_dir("runway")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def config_dir(self) -> str:
        return get_platform_config_dir("runway")

    OPENCODE_DB_PATH: str = Field(
        default_factory=lambda: os.path.join(get_platform_data_dir("opencode"), "opencode.db")
    )
    DATABASE_PATH: str = Field(
        default_factory=lambda: os.path.join(get_platform_config_dir("runway"), "runway.db")
    )
    # Connection-scoped; changing this setting takes effect on restart.
    SQLITE_TEMP_STORE: Literal["MEMORY", "FILE"] = "MEMORY"

    BROWSER_PREFERENCE: str = "safari,chrome,chromium,edge,firefox"

    # Network
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8765

    # Encryption
    DB_ENCRYPTION_KEY: str | None = None

    # Logging format: "plain" (default) or "json"
    LOG_FORMAT: str = "plain"

    # Display timezone — IANA name (e.g. "Europe/Berlin"). Standard Linux/Docker
    # env var. Used as a fallback display tz when no SystemConfig override is
    # set; the dashboard further falls back to the browser's auto-detected zone.
    TZ: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def env_timezone(self) -> str | None:
        """Validated `TZ` env var, or None if unset/invalid."""
        if not self.TZ:
            return None
        try:
            ZoneInfo(self.TZ)
        except (ZoneInfoNotFoundError, ValueError):
            logger.warning(
                "Invalid TZ env var %r — ignoring for dashboard display. "
                "Use an IANA name like 'Europe/Berlin'.",
                self.TZ,
            )
            return None
        return self.TZ

    @property
    def INGEST_API_KEY_IS_INSECURE_DEFAULT(self) -> bool:
        return self.INGEST_API_KEY == DEFAULT_INGEST_API_KEY

    @property
    def trusted_proxy_ips(self) -> set[str]:
        return {ip.strip() for ip in self.TRUSTED_PROXY_IPS.split(",") if ip.strip()}

    @property
    def rate_limit_proxy_ips(self) -> set[str]:
        """Source IPs whose X-Forwarded-For keys rate limits (never identity trust)."""
        extra = {ip.strip() for ip in self.RATE_LIMIT_PROXY_IPS.split(",") if ip.strip()}
        return self.trusted_proxy_ips | extra

    @property
    def uses_default_forward_auth_user_header(self) -> bool:
        """Whether the user header is left at its default (names are case-insensitive)."""
        default = type(self).model_fields["FORWARD_AUTH_USER_HEADER"].default
        return self.FORWARD_AUTH_USER_HEADER.strip().lower() == default.lower()

    @property
    def forward_auth_enabled(self) -> bool:
        """Whether identity headers from a trusted proxy are honoured."""
        if not self.trusted_proxy_ips:
            return False
        if self.FORWARD_AUTH_ENABLED is not None:
            return self.FORWARD_AUTH_ENABLED
        # Inferred from settings only an SSO deployment has a reason to change.
        custom_header = (
            bool(self.FORWARD_AUTH_USER_HEADER.strip())
            and not self.uses_default_forward_auth_user_header
        )
        return bool(
            custom_header or self.forward_auth_allowed_users or self.forward_auth_allowed_groups
        )

    @property
    def forward_auth_allowed_groups(self) -> set[str]:
        return {g.strip() for g in self.FORWARD_AUTH_ALLOWED_GROUPS.split(",") if g.strip()}

    @property
    def forward_auth_allowed_users(self) -> set[str]:
        return {u.strip() for u in self.FORWARD_AUTH_ALLOWED_USERS.split(",") if u.strip()}

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL(self) -> str:
        return f"sqlite:///{self.DATABASE_PATH}"

    @property
    def CORS_ORIGINS(self) -> list[str]:
        origins = os.getenv("CORS_ORIGINS")
        if origins:
            return [o.strip() for o in origins.split(",")]
        # Non-localhost without explicit CORS_ORIGINS is rejected by
        # _validate_security_invariants at startup, so reaching this
        # default means APP_HOST is local.
        return [
            f"http://localhost:{self.APP_PORT}",
            f"http://127.0.0.1:{self.APP_PORT}",
        ]


def _validate_security_invariants(s: Settings) -> None:
    """Refuse to start when production-mode preconditions aren't met.

    "Production mode" = bound to a non-localhost interface. In that mode the
    server is reachable from the network and ships secrets across the wire:

    1. DB_ENCRYPTION_KEY must be set (otherwise OAuth tokens, cookies, and
       ingest API keys sit in plaintext on disk).
    2. TLS_TERMINATED must be asserted (otherwise sidecar payloads — tokens,
       cookies — travel as cleartext on the wire).
    3. CORS_ORIGINS must be explicitly set (the legacy fallback to ["*"]
       combined with allow_credentials=True is rejected by browsers and
       leaves the dashboard non-functional cross-origin).

    Also: DB_ENCRYPTION_KEY is required whenever ADMIN_API_KEY is set, since
    the admin endpoints mutate state secured by that key.

    4. ADMIN_API_KEY must be set, or forward-auth must be in effect. `resolve_auth`
       treats an unset ADMIN_API_KEY as "every caller is admin" — fine on a
       developer's laptop, but on a network-reachable bind it means anyone
       who can reach the server can mint a sidecar pairing code, read
       `/system/debug/raw`, or make any other admin mutation. A forward-auth
       deployment (`forward_auth_enabled`) is exempt from needing its
       own ADMIN_API_KEY too — the proxy is the gate there.

    Raises RuntimeError when any precondition fails. Localhost binds are
    exempt by design — Runway's primary topology is "developer's laptop"
    and the gates would block that flow.
    """
    if s.ADMIN_API_KEY and not s.DB_ENCRYPTION_KEY:
        logger.error(
            "SECURITY ERROR: ADMIN_API_KEY is set while DB_ENCRYPTION_KEY is not configured."
        )
        raise RuntimeError("DB_ENCRYPTION_KEY must be set when ADMIN_API_KEY is configured")

    _validate_forward_auth_jwt(s)

    if s.APP_HOST in LOOPBACK_HOSTS:
        return  # localhost binds are exempt from the multi-host gates

    if not s.DB_ENCRYPTION_KEY:
        logger.error("SECURITY ERROR: Server bound to non-localhost without DB_ENCRYPTION_KEY.")
        raise RuntimeError("DB_ENCRYPTION_KEY must be set when binding to non-localhost interfaces")
    if not s.TLS_TERMINATED:
        logger.error(
            "SECURITY ERROR: Server bound to non-localhost without TLS_TERMINATED=1. "
            "Sidecar payloads include tokens — they must not travel as cleartext."
        )
        raise RuntimeError(
            "TLS termination must be asserted (set TLS_TERMINATED=1) when binding "
            "to non-localhost interfaces. Front the server with nginx / caddy / "
            "cloudflare / kube ingress and set the flag once TLS is in place."
        )
    if not os.getenv("CORS_ORIGINS"):
        logger.error("SECURITY ERROR: Server bound to non-localhost without explicit CORS_ORIGINS.")
        raise RuntimeError(
            "CORS_ORIGINS must be set to an explicit comma-separated origin list when "
            "binding to non-localhost interfaces. The default ['*'] is rejected by "
            "browsers in combination with credentialed requests."
        )
    if not s.ADMIN_API_KEY and not s.forward_auth_enabled:
        logger.error(
            "SECURITY ERROR: Server bound to non-localhost with no ADMIN_API_KEY and "
            "forward-auth not in effect."
        )
        raise RuntimeError(
            "Binding to non-localhost interfaces needs a sign-in method: set ADMIN_API_KEY, "
            "or set FORWARD_AUTH_ENABLED=true (with TRUSTED_PROXY_IPS) if a proxy "
            "authenticates users and strips client-sent identity headers. See docs/SECURITY.md."
        )


def _validate_forward_auth_jwt(s: Settings) -> None:
    """Refuse to start on an incomplete token check, on any bind.

    No message may include the secret.
    """
    secret = s.FORWARD_AUTH_JWT_SECRET.get_secret_value()
    if not secret:
        return
    problem = None
    if len(secret) < MIN_FORWARD_AUTH_JWT_KEY_LENGTH:
        problem = (
            f"FORWARD_AUTH_JWT_SECRET must be at least {MIN_FORWARD_AUTH_JWT_KEY_LENGTH} characters"
        )
    elif not s.FORWARD_AUTH_JWT_ISSUER:
        problem = "FORWARD_AUTH_JWT_ISSUER must be set with FORWARD_AUTH_JWT_SECRET"
    elif not s.FORWARD_AUTH_JWT_AUDIENCE:
        problem = "FORWARD_AUTH_JWT_AUDIENCE must be set with FORWARD_AUTH_JWT_SECRET"
    elif not s.forward_auth_enabled:
        problem = (
            "FORWARD_AUTH_JWT_SECRET needs forward-auth in effect: set TRUSTED_PROXY_IPS "
            "and FORWARD_AUTH_ENABLED=true. See docs/forward-auth.md"
        )
    if problem:
        logger.error("SECURITY ERROR: %s.", problem)
        raise RuntimeError(problem)


def _warn_about_proxy_trust(s: Settings) -> None:
    if s.trusted_proxy_ips and not s.forward_auth_enabled:
        logger.warning(
            "TRUSTED_PROXY_IPS is set but forward-auth is not in effect: these IPs count only "
            "for rate limiting and their identity headers are ignored. To enable SSO, set "
            "FORWARD_AUTH_ENABLED=true if the proxy authenticates users and strips client-sent "
            "identity headers. For rate limiting alone, use RATE_LIMIT_PROXY_IPS instead."
        )


def _warn_about_ingest_key(s: Settings) -> None:
    if not s.INGEST_API_KEY:
        logger.warning("=" * 60)
        logger.warning(
            "INGEST_API_KEY is not configured. The ingest endpoint is DISABLED until a non-empty key is provided."
        )
        logger.warning(
            "Set INGEST_API_KEY environment variable to a strong secret to enable sidecar ingestion."
        )
        logger.warning("=" * 60)
    elif s.INGEST_API_KEY_IS_INSECURE_DEFAULT:
        logger.warning("=" * 60)
        logger.warning("SECURITY WARNING: Using default INGEST_API_KEY ('sidecar-default-secret')")
        logger.warning("The ingest endpoint is DISABLED until a custom key is set.")
        logger.warning("Set INGEST_API_KEY environment variable to a strong secret.")
        logger.warning("=" * 60)


settings = Settings()
_validate_security_invariants(settings)
_warn_about_proxy_trust(settings)
_warn_about_ingest_key(settings)
