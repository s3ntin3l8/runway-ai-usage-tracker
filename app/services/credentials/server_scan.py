"""One scan of the credentials the server host finds for itself.

Credential Inventory and Token Health both read the server's own env vars and
Runway-owned files, but need different projections of the same scan: the
inventory reports each origin plus the set of providers whose rules were read,
while Token Health needs the token values to build health rows. Scanning in one
place keeps the two read models from disagreeing about what the server has.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.core.registry import registry
from app.core.utils import scrub_log
from app.services.credentials.provider import CredentialProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServerCredentialScan:
    """Both projections of one server-host scan."""

    #: provider -> origin metadata (with ``shadowed``), for Credential Inventory.
    origins: dict[str, list[dict[str, Any]]]
    #: provider -> token values from env vars / Runway-owned files, for Token Health.
    tokens: dict[str, dict[str, Any]]
    #: providers whose rules were read without error ("absent" means "gone").
    scanned: set[str]


def scan_server_credentials() -> ServerCredentialScan:
    """Scan the env vars and Runway-owned files the server host can read right now.

    Returns both the inventory's origin projection and Token Health's token
    projection from the same pass. Blocking (file + DB reads); call through
    ``asyncio.to_thread``.
    """
    origins_found: dict[str, list[dict[str, Any]]] = {}
    tokens_found: dict[str, dict[str, Any]] = {}
    scanned: set[str] = set()
    for provider_id in registry.get_all_providers():
        try:
            creds = CredentialProvider.get_credentials(provider_id)
        except Exception as e:  # a broken rule must not take either read model down
            logger.debug(f"Server credential scan failed for {scrub_log(provider_id)}: {e}")
            creds = None
        try:
            origins = CredentialProvider.server_credential_origins(provider_id)
        except Exception as e:
            logger.debug(f"Server credential origins failed for {scrub_log(provider_id)}: {e}")
            origins = None

        if creds is not None:
            # "config" also covers files inside Runway's own config dir (e.g.
            # github_oauth.json); values that are really a dashboard-saved
            # ProviderConfig key are dropped by the caller's dedup.
            server_tokens = {
                k: v for k, v in creds.items() if v and creds.sources.get(k) in ("server", "config")
            }
            if server_tokens:
                tokens_found[provider_id] = server_tokens

        if origins is None:
            # The provider's rules couldn't be read: the inventory keeps any row
            # it already has, so neither projection claims it was scanned.
            continue
        if origins and creds is None:
            # Origins were found, but the effective-source lookup failed; without
            # it shadowing cannot be determined, so leave the provider unscanned.
            continue
        scanned.add(provider_id)
        if origins and creds is not None:
            # Includes Runway's own files (the GitHub device-login token): they are real
            # credentials the server uses, and hiding them left the account with no
            # visible credential and no evidence for data-health checks.
            origins_found[provider_id] = [
                {
                    **o,
                    "shadowed": not o["managed"]
                    and not any(creds.sources.get(k) == "server" for k in o["keys"]),
                }
                for o in origins
            ]
    return ServerCredentialScan(origins_found, tokens_found, scanned)
