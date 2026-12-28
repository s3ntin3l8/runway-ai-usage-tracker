import asyncio
import json
import logging
import os
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlmodel import Session

from app.core.cache import cache_clear
from app.core.config import settings
from app.core.db import get_session
from app.core.encryption import EncryptionError, encryption_service
from app.core.rate_limit import limiter
from app.core.security import require_admin_key
from app.core.utils import IdentityExtractor, safe_write_json
from app.services import audit_log
from app.services.poller import poller

logger = logging.getLogger(__name__)
router = APIRouter()

_FERNET_PREFIX = "gAAAAA"


class DeviceFlowInitResponse(BaseModel):
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


class DeviceFlowPollRequest(BaseModel):
    device_code: str


class DeviceFlowStatusResponse(BaseModel):
    authenticated: bool
    account: str | None = None
    name: str | None = None
    email: str | None = None


@router.get("/init", response_model=DeviceFlowInitResponse)
@limiter.limit("5/minute")
async def init_device_flow(
    request: Request, _auth: None = Depends(require_admin_key)
) -> DeviceFlowInitResponse:
    """Step 1: Get the device code and user code from GitHub.

    Admin-gated: starts a device-flow login that ends with this server
    storing a GitHub credential.
    """
    async with httpx.AsyncClient() as client:
        try:
            # GitHub Device Flow STEP 1: Request codes
            # Using data= (form-encoded) as it's often more reliable for this endpoint
            logger.debug(
                f"Initiating GitHub Device Flow for client_id: {settings.GITHUB_CLIENT_ID}"
            )
            resp = await client.post(
                "https://github.com/login/device/code",
                data={
                    "client_id": settings.GITHUB_CLIENT_ID,
                    "scope": "read:user user:email",
                },
                headers={
                    "Accept": "application/json",
                    "User-Agent": "GitHubCopilotChat/0.26.7",
                },
                timeout=15.0,
            )

            if resp.status_code != 200:
                logger.error(f"GitHub Device Flow init failed: {resp.status_code} {resp.text}")
                # Provide a more descriptive error if we can
                try:
                    error_data = resp.json()
                    detail = error_data.get(
                        "error_description",
                        f"GitHub error: {error_data.get('error', resp.status_code)}",
                    )
                    raise HTTPException(status_code=resp.status_code, detail=detail)
                except (json.JSONDecodeError, KeyError):
                    raise HTTPException(
                        status_code=resp.status_code, detail=f"GitHub API error: {resp.status_code}"
                    )

            data = resp.json()
            return DeviceFlowInitResponse(**data)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to initiate GitHub Device Flow: {e}")
            raise HTTPException(
                status_code=500, detail=f"Failed to initiate login with GitHub: {str(e)}"
            )


@router.post("/poll")
@limiter.limit("5/minute")
async def poll_device_flow(
    request: Request,
    body: DeviceFlowPollRequest,
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict[str, Any]:
    """Step 2: Poll for the access token.

    Admin-gated: on success this persists a GitHub access token to disk.
    """
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.post(
                "https://github.com/login/oauth/access_token",
                data={
                    "client_id": settings.GITHUB_CLIENT_ID,
                    "device_code": body.device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
                headers={
                    "Accept": "application/json",
                    "User-Agent": "GitHubCopilotChat/0.26.7",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            logger.debug("GitHub polling response keys: %s", sorted(data.keys()))

            if "error" in data:
                error = data["error"]
                if error == "authorization_pending":
                    return {"status": "pending"}
                if error == "slow_down":
                    return {"status": "slow_down", "interval": data.get("interval", 5)}
                raise HTTPException(status_code=400, detail=data.get("error_description", error))

            if "access_token" in data:
                # Get user info for name/email right away
                user_info = {}
                try:
                    # 1. Fetch basic user info (login, name)
                    user_resp = await client.get(
                        "https://api.github.com/user",
                        headers={"Authorization": f"Bearer {data['access_token']}"},
                        timeout=10.0,
                    )
                    if user_resp.status_code == 200:
                        user_data = user_resp.json()
                        user_info["login"] = user_data.get("login")
                        user_info["name"] = user_data.get("name")
                        user_info["email"] = user_data.get("email")

                    # 2. Fetch all emails to find the "real" one (not the noreply one)
                    email_resp = await client.get(
                        "https://api.github.com/user/emails",
                        headers={"Authorization": f"Bearer {data['access_token']}"},
                        timeout=10.0,
                    )
                    if email_resp.status_code == 200:
                        emails = email_resp.json()
                        user_info["email"] = IdentityExtractor.extract_best_email(emails)
                except Exception as e:
                    logger.warning(f"Failed to fetch user info during OAuth poll: {e}")

                # Save the token + user info
                await save_token({**data, **user_info})
                await asyncio.to_thread(
                    audit_log.record, session, request, action="github.login", target_id="github"
                )
                return {"status": "success"}

            raise HTTPException(status_code=500, detail="Unexpected response from GitHub")
        except HTTPException:
            raise
        except EncryptionError:
            raise
        except Exception as e:
            logger.error(f"Error polling GitHub Device Flow: {e}")
            raise HTTPException(status_code=500, detail="Error communicating with GitHub")


def load_token() -> dict[str, Any]:
    """Read the stored GitHub token file with ``access_token`` decrypted.

    Accepts the legacy plaintext form too, so an upgrade needs no migration step.
    Raises ``DecryptionError`` when the value is ciphertext this key can't open, and
    ``ValueError`` when it is ciphertext but no key is configured at all.
    """
    with open(settings.GITHUB_OAUTH_PATH) as f:
        creds: dict[str, Any] = json.load(f)
    token = creds.get("access_token")
    if isinstance(token, str) and token:
        if token.startswith(_FERNET_PREFIX) and not encryption_service.is_enabled:
            # Encrypted, but the key has been removed: never use ciphertext as a token.
            raise ValueError("GitHub token is encrypted but DB_ENCRYPTION_KEY is not set")
        creds["access_token"] = encryption_service.decrypt_string(token)
    return creds


def _token_stored_in_plaintext() -> bool:
    """True when encryption is on but the file still holds a plaintext token."""
    if not encryption_service.is_enabled:
        return False
    try:
        with open(settings.GITHUB_OAUTH_PATH) as f:
            token = json.load(f).get("access_token")
    except Exception:
        return False
    return isinstance(token, str) and bool(token) and not token.startswith(_FERNET_PREFIX)


@router.get(
    "/status", response_model=DeviceFlowStatusResponse, dependencies=[Depends(require_admin_key)]
)
async def get_status() -> DeviceFlowStatusResponse:
    """Check if GitHub is authenticated."""
    if os.path.exists(settings.GITHUB_OAUTH_PATH):
        try:
            legacy_plaintext = _token_stored_in_plaintext()
            creds = load_token()
            if legacy_plaintext:
                # Upgrade path: a token saved before encryption was configured is
                # rewritten encrypted the first time it is read.
                await save_token(creds)

            async with httpx.AsyncClient() as client:
                token = creds.get("access_token")
                if not token:
                    return DeviceFlowStatusResponse(authenticated=False)

                # Fetch fresh info to verify token and get current details
                resp = await client.get(
                    "https://api.github.com/user",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=5.0,
                )

                if resp.status_code == 200:
                    user_data = resp.json()

                    # Try to get the real email if possible
                    fresh_email = user_data.get("email")
                    try:
                        email_resp = await client.get(
                            "https://api.github.com/user/emails",
                            headers={"Authorization": f"Bearer {token}"},
                            timeout=5.0,
                        )
                        if email_resp.status_code == 200:
                            emails = email_resp.json()
                            fresh_email = IdentityExtractor.extract_best_email(emails)
                    except Exception:
                        logger.debug("Failed to fetch additional GitHub email", exc_info=True)

                    new_info = {
                        "login": user_data.get("login"),
                        "name": user_data.get("name"),
                        "email": fresh_email,
                    }
                    if any(creds.get(k) != v for k, v in new_info.items() if v is not None):
                        await save_token({**creds, **new_info})

                    return DeviceFlowStatusResponse(
                        authenticated=True,
                        account=user_data.get("login"),
                        name=user_data.get("name"),
                        email=fresh_email,
                    )
                logger.warning(f"GitHub identity check returned {resp.status_code}: {resp.text}")
                # API failed, but we have a token. Fallback to cached info.
                return DeviceFlowStatusResponse(
                    authenticated=True,
                    account=creds.get("login"),
                    name=creds.get("name"),
                    email=creds.get("email"),
                )
        except EncryptionError:
            raise
        except Exception as e:
            logger.error(f"Error checking GitHub status: {e}")
            # If we failed to read file or something else, but file exists,
            # we might still be authenticated if the token is valid elsewhere
    return DeviceFlowStatusResponse(authenticated=False)


@router.post("/logout")
async def logout(
    request: Request,
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict[str, str]:
    """Clear the stored GitHub token.

    Admin-gated: deletes the stored credential file.
    """
    if os.path.exists(settings.GITHUB_OAUTH_PATH):
        try:
            await asyncio.to_thread(os.remove, settings.GITHUB_OAUTH_PATH)
            await asyncio.to_thread(
                audit_log.record, session, request, action="github.logout", target_id="github"
            )
            # Store what the provider reports now. Nothing is purged: without a token the
            # collector is skipped, and its cards age to stale.
            await poller.collect_now("github")
            cache_clear()
            return {"status": "success"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to logout: {e}")
    return {"status": "success"}


async def save_token(data: dict) -> None:
    """Securely save the GitHub token to disk."""
    config_dir = os.path.dirname(settings.GITHUB_OAUTH_PATH)
    if not os.path.exists(config_dir):
        os.makedirs(config_dir, exist_ok=True)

    token_data = {
        "access_token": encryption_service.encrypt_string(data["access_token"]),
        "token_type": data.get("token_type", "bearer"),
        "scope": data.get("scope", ""),
        "login": data.get("login"),
        "name": data.get("name"),
        "email": data.get("email"),
    }

    def _write() -> None:
        safe_write_json(settings.GITHUB_OAUTH_PATH, token_data)

    await asyncio.to_thread(_write)
    logger.info(f"GitHub OAuth token saved to {settings.GITHUB_OAUTH_PATH}")
