"""Who an OpenCode console credential logs in as."""

import httpx


async def fetch_member_id(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    workspace_id: str | None,
    *,
    timeout: float = 15.0,
) -> str:
    """The logged-in member's ``userId`` from ``/console/api/orgs/current``.

    Raises on an HTTP or network error, and ``LookupError("member_unknown")`` when the
    answer names no member. The id is never logged.
    """
    response = await client.get(
        "https://opencode.ai/console/api/orgs/current",
        headers={**headers, **({"x-org-id": workspace_id} if workspace_id else {})},
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    user_id = body.get("userId") if isinstance(body, dict) else None
    if not isinstance(user_id, str) or not user_id:
        raise LookupError("member_unknown")
    return user_id
