"""What source failover remembers between polls.

``SmartCollector`` is reset before every source attempt, so that one credential
is never answered with another's cached cards. The poll interval and a ``429``
backoff have to outlive that reset, and are kept here: one ``SourceMemory`` per
smart-collector key (provider and account), with its rate limits per source.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from app.services.token_cache import TokenCache

Cards = list[dict[str, Any]]


def credential_fingerprint(candidate: dict[str, Any]) -> tuple[str, str, str]:
    """Nonsecret identity of one source's credential; changes when the credential does."""
    return (
        candidate["source_id"],
        TokenCache.credential_generation(candidate.get("tokens") or {}),
        str(candidate.get("account_slot") or ""),
    )


@dataclass
class _Source:
    fingerprint: tuple[str, str, str]
    limited_until: float = 0.0
    cards: Cards | None = None  # this source's last successful answer
    succeeded_at: float = 0.0


class SourceMemory:
    def __init__(self) -> None:
        self._cycle: tuple[tuple, Cards, float] | None = None
        self._sources: dict[str, _Source] = {}

    def _source(self, candidate: dict[str, Any]) -> _Source:
        """This source's state; a changed credential starts from nothing."""
        fingerprint = credential_fingerprint(candidate)
        state = self._sources.get(candidate["source_id"])
        if state is None or state.fingerprint != fingerprint:
            state = self._sources[candidate["source_id"]] = _Source(fingerprint)
        return state

    def fresh_cycle(self, fingerprint: tuple, ttl: float, now: float) -> tuple[Cards, float] | None:
        """``(cards, fetched_at)`` while the last publication is inside the poll interval."""
        if self._cycle is None or ttl <= 0:
            return None
        stored, cards, fetched_at = self._cycle
        if stored != fingerprint or now - fetched_at > ttl:
            return None
        return cards, fetched_at

    def forget_cycle(self) -> None:
        self._cycle = None

    def remember_success(
        self, fingerprint: tuple, candidate: dict[str, Any], cards: Cards, now: float
    ) -> None:
        # Deep copies: callers mutate published cards.
        self._cycle = (fingerprint, copy.deepcopy(cards), now)
        state = self._source(candidate)
        state.cards, state.succeeded_at, state.limited_until = copy.deepcopy(cards), now, 0.0

    def limit(self, candidate: dict[str, Any], until: float) -> None:
        self._source(candidate).limited_until = until

    def is_limited(self, candidate: dict[str, Any], now: float) -> bool:
        return self._source(candidate).limited_until > now

    def limited(self, candidates: list[dict[str, Any]], now: float) -> tuple[bool, float]:
        """``(any source is backing off, seconds until the first one is due)``."""
        waits = [self._source(c).limited_until - now for c in candidates if self.is_limited(c, now)]
        return bool(waits), min(waits, default=0.0)

    def last_good(self, candidates: list[dict[str, Any]], now: float) -> tuple[Cards, float] | None:
        """The newest successful answer of a source that is backing off right now."""
        states = [self._source(c) for c in candidates if self.is_limited(c, now)]
        answered = [s for s in states if s.cards is not None]
        if not answered:
            return None
        newest = max(answered, key=lambda s: s.succeeded_at)
        return newest.cards or [], newest.succeeded_at
