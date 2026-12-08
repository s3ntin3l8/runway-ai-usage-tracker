# app/services/webhooks.py
import asyncio
import logging
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from sqlmodel import Session, col, select, update

from app.models.db import ProviderConfig, WebhookConfig
from app.models.schemas import LimitCard
from app.services.account_identity import resolve_account_id

logger = logging.getLogger(__name__)

_HYSTERESIS = 0.85  # reset alert when usage drops below threshold * 0.85

# The server is guaranteed single-process (see app/main.py's `uvicorn.run`
# comment), so every overlapping `poll_now()` call — a scheduled tick racing
# a `POST /force-collect` — runs on the same event loop. This lock fully
# serializes `check_and_fire` cycles, closing the post-then-record race on
# `WebhookConfig.last_fired_at` (two overlapping cycles could otherwise both
# observe `last_fired_at is None` and both deliver).
_fire_lock = asyncio.Lock()


class WebhookURLError(ValueError):
    """Webhook URL fails SSRF allowlist checks."""


_WEBHOOK_PATHS = {
    "hooks.slack.com": "/services/",
    "discord.com": "/api/webhooks/",
    "discordapp.com": "/api/webhooks/",
}


def validate_webhook_url(url: str) -> None:
    """Restrict delivery to the supported providers' HTTPS webhook endpoints.

    Arbitrary destinations (including DNS / numeric aliases for private hosts)
    are deliberately unsupported. Redirects must never expand this allowlist.
    """
    try:
        parsed = urlparse(url)
        prefix = _WEBHOOK_PATHS.get(parsed.hostname or "")
        safe = (
            parsed.scheme == "https"
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
            and prefix is not None
            and parsed.path.startswith(prefix)
            and not parsed.fragment
            and not any(c.isspace() or ord(c) < 32 for c in url)
        )
    except ValueError:
        safe = False
    if not safe:
        raise WebhookURLError("Use an HTTPS Slack or Discord webhook URL")


async def check_and_fire(cards: list[LimitCard], session: Session) -> None:
    """
    Check all active webhook configs against current card values.

    For each config:
    - Fire when ANY matched card has used_pct >= threshold and last_fired_at is None.
    - Reset last_fired_at only when at least one matched card yielded a usable
      pct AND all of them are below threshold * _HYSTERESIS. An empty `matched`
      (no cards for the scoped account, or only error cards with used_value=None)
      holds state — clearing would re-arm the alert and double-fire on the
      next breach.
    - Cards in the dead zone (hysteresis ≤ used_pct < threshold) neither fire nor reset.

    Matching: provider-specific configs are evaluated before global '*' configs.
    A config with account_id set only matches cards for that account (both sides
    canonicalised through resolve_account_id). The scope side also uses the
    matching provider_configs.account_label so a sentinel `default` row whose
    label is a resolved email canonicalises to that email — same as cards
    stamped default + email label. account_id NULL matches any account
    (per-provider alert, current behavior).

    Holds `_fire_lock` for the entire body — the `last_fired_at` read and the
    webhook POST + write that gates on it must be atomic with respect to any
    other overlapping cycle, or two concurrent cycles can both observe
    `last_fired_at is None` and both deliver.

    Unlike `credential_alerts.check_credential_alerts` (which narrows its
    lock to just the dedup-row critical section), this lock stays scoped to
    the whole function: `config.last_fired_at` is read once, into each
    config's in-memory ORM attribute, via the `configs = session.exec(...)`
    query below — not re-queried per loop iteration — so narrowing the lock
    to start after that query would let two overlapping cycles both load a
    stale `last_fired_at` before either reaches the (now-narrower) critical
    section, reopening the exact race this lock exists to close. Doing this
    safely would need an explicit `session.refresh(config)` per iteration
    plus a per-config commit (rather than the one final `session.commit()`
    below) — a bigger structural change than this fix's scope covers.
    """
    async with _fire_lock:
        configs, scope_labels = await asyncio.to_thread(_load_alert_targets, session)
        if not configs:
            return
        fired: dict[int, datetime | None] = {}

        # Build provider → cards lookup
        card_by_provider: dict[str, list[LimitCard]] = {}
        for card in cards:
            if card.provider_id:
                card_by_provider.setdefault(card.provider_id, []).append(card)

        # Evaluate specific providers first, wildcards last
        sorted_configs = sorted(configs, key=lambda c: (c.provider_id == "*", c.id))

        async with httpx.AsyncClient(timeout=5.0) as client:
            for config in sorted_configs:
                if config.provider_id == "*":
                    matched = [c for cards_list in card_by_provider.values() for c in cards_list]
                else:
                    matched = card_by_provider.get(config.provider_id, [])
                if config.account_id is not None:
                    # Compare canonical ids: collectors stamp raw identity
                    # (`account_id or "default"`), cards also carry account_label
                    # which often holds the resolved email — same resolver the
                    # accumulator/fleet write paths use. Scope side pulls the
                    # provider_configs label so `default` + email label resolves
                    # to the email (pins case-folding and the default→email path).
                    scope_label = scope_labels.get((config.provider_id, config.account_id))
                    matched = [
                        c
                        for c in matched
                        if scope_matches(
                            config,
                            config.provider_id,
                            resolve_account_id(config.provider_id, c.account_id, c.account_label),
                            scope_label,
                        )
                    ]

                # Two-pass: categorise all cards before mutating state
                breaching: list[tuple[LimitCard, float]] = []
                all_recovered = True  # true until we find a card above hysteresis
                saw_usable = False  # true once any matched card yielded a usable pct

                for card in matched:
                    if card.used_value is None or card.limit_value is None or card.limit_value == 0:
                        continue

                    saw_usable = True
                    used_pct = (card.used_value / card.limit_value) * 100.0

                    if used_pct >= config.threshold_pct:
                        breaching.append((card, used_pct))
                        all_recovered = False
                    elif used_pct >= config.threshold_pct * _HYSTERESIS:
                        # Dead zone: above hysteresis but below threshold — hold state
                        all_recovered = False

                # Reset: every usable card has recovered below hysteresis.
                # Without saw_usable, an empty/error-only matched list would vacuously
                # clear last_fired_at and re-arm a scoped alert that never recovered.
                if saw_usable and all_recovered and config.last_fired_at is not None:
                    config.last_fired_at = None
                    if config.id is not None:
                        fired[config.id] = None
                # Fire: at least one card is breaching and no active breach recorded
                elif breaching and config.last_fired_at is None:
                    card, used_pct = max(breaching, key=lambda x: x[1])
                    try:
                        await fire_webhook(client, config, card, used_pct)
                        config.last_fired_at = datetime.now(UTC)
                        if config.id is not None:
                            fired[config.id] = config.last_fired_at
                    except Exception as e:
                        logger.error(f"Webhook delivery failed for config {config.id}: {e}")

        await asyncio.to_thread(_save_last_fired, session, fired)


def _load_alert_targets(
    session: Session,
) -> tuple[list[WebhookConfig], dict[tuple[str, str], str | None]]:
    """Active webhooks (as detached copies) and account labels; runs in a thread.

    Ends the read transaction, so none is open across the deliveries.
    """
    configs = [
        WebhookConfig(**row.model_dump())
        for row in session.exec(
            select(WebhookConfig).where(WebhookConfig.active == True)  # noqa: E712
        ).all()
    ]
    # (provider_id, account_id) → account_label for scope canonicalisation.
    scope_labels = {
        (r.provider_id, r.account_id): r.account_label
        for r in session.exec(select(ProviderConfig)).all()
    }
    session.rollback()
    return configs, scope_labels


def _save_last_fired(session: Session, fired: dict[int, datetime | None]) -> None:
    for config_id, value in fired.items():
        session.exec(
            update(WebhookConfig)
            .where(col(WebhookConfig.id) == config_id)
            .values(last_fired_at=value)
        )
    session.commit()


def scope_matches(
    config: WebhookConfig,
    provider_id: str,
    resolved_account_id: str,
    scope_label: str | None,
) -> bool:
    """True when *config*'s provider/account scope covers this identity.

    *provider_id*/*resolved_account_id* describe the identity being checked —
    *resolved_account_id* must already be the output of
    ``resolve_account_id(provider_id, raw_account_id, account_label)``, same
    as the card-side computation in `check_and_fire`. *scope_label* is the
    matching `provider_configs.account_label` for `config`'s own
    (provider_id, account_id) pair, needed to resolve a scoped config's
    account_id the same way (a `default` row with an email label resolves to
    that email).
    """
    if config.provider_id not in ("*", provider_id):
        return False
    if config.account_id is None:
        return True
    scope = resolve_account_id(config.provider_id, config.account_id, scope_label)
    return scope == resolved_account_id


async def post_payload(client: httpx.AsyncClient, config: WebhookConfig, payload: dict) -> None:
    """Validate the URL (defense in depth) and POST *payload*; raises on failure."""
    # Defense in depth: rows created before validate_webhook_url was added
    # could still hold loopback/metadata URLs. Re-check before each call.
    validate_webhook_url(config.url)
    response = await client.post(config.url, json=payload, follow_redirects=False)
    response.raise_for_status()


async def fire_webhook(
    client: httpx.AsyncClient,
    config: WebhookConfig,
    card: LimitCard,
    used_pct: float,
) -> None:
    """Dispatch a single threshold-breach webhook notification."""
    if config.channel == "discord":
        payload = _discord_payload(card, used_pct, config.threshold_pct)
    else:
        payload = _slack_payload(card, used_pct, config.threshold_pct)
    await post_payload(client, config, payload)
    logger.info(f"Webhook fired: {config.provider_id} @ {used_pct:.1f}% (config {config.id})")


def _discord_payload(card: LimitCard, used_pct: float, threshold: float) -> dict:
    return {
        "embeds": [
            {
                "title": f"Quota Alert: {card.service_name}",
                "color": 0xED4245,
                "fields": [
                    {"name": "Provider", "value": card.provider_id or "unknown", "inline": True},
                    {
                        "name": "Account",
                        "value": card.account_label or card.account_id or "unknown",
                        "inline": True,
                    },
                    {"name": "Usage", "value": f"{used_pct:.1f}%", "inline": True},
                    {"name": "Threshold", "value": f"{threshold:.0f}%", "inline": True},
                ],
                "footer": {"text": "Runway · quota alert"},
            }
        ]
    }


def _slack_payload(card: LimitCard, used_pct: float, threshold: float) -> dict:
    return {
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"Quota Alert: {card.service_name}"},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"*Provider:* {card.provider_id}"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Account:* {card.account_label or card.account_id}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Usage:* {used_pct:.1f}% (threshold: {threshold:.0f}%)",
                    },
                ],
            },
        ]
    }


_CREDENTIAL_ALERT_HINT = (
    "Re-authenticate in Settings → Providers, or check Token Health for details."
)
_CREDENTIAL_FAILING_HINT = (
    "Collection with this credential keeps failing without being rejected — check the "
    "provider's status and the last error under Settings → Credentials."
)


def _credential_hint(status: str) -> str:
    return _CREDENTIAL_FAILING_HINT if status == "failing" else _CREDENTIAL_ALERT_HINT


def _credential_title(status: str) -> str:
    if status == "failing":
        return "Credential failing to collect"
    return (
        "Credential invalid (rejected by provider)" if status == "invalid" else "Credential expired"
    )


def credential_discord_payload(
    provider_id: str,
    account_label: str | None,
    account_id: str,
    status: str,
    source_name: str | None,
) -> dict:
    return {
        "embeds": [
            {
                "title": _credential_title(status),
                "color": 0xED4245,
                "fields": [
                    {"name": "Provider", "value": provider_id, "inline": True},
                    {"name": "Account", "value": account_label or account_id, "inline": True},
                    {"name": "Status", "value": status, "inline": True},
                    {"name": "Source", "value": source_name or "unknown", "inline": True},
                ],
                "description": _credential_hint(status),
                "footer": {"text": "Runway · credential alert"},
            }
        ]
    }


def credential_slack_payload(
    provider_id: str,
    account_label: str | None,
    account_id: str,
    status: str,
    source_name: str | None,
) -> dict:
    return {
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": _credential_title(status)},
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"*Provider:* {provider_id}"},
                    {"type": "mrkdwn", "text": f"*Account:* {account_label or account_id}"},
                    {"type": "mrkdwn", "text": f"*Status:* {status}"},
                    {"type": "mrkdwn", "text": f"*Source:* {source_name or 'unknown'}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _credential_hint(status)},
            },
        ]
    }
