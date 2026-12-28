"""Serialise the two writers of a credential source's identity: ingest and verification.

Both move a source between accounts: ingest files and reconciles its row, the verifier promotes
the proved identity. They used to alternate on the event loop for free; now their database work
runs in threads, so without this lock ingest can recreate a row the verifier just moved. It is
taken before the token cache lock and before any database transaction, never inside either, so
the three cannot wait on each other in a cycle. One lock per loop: a loop-bound `asyncio.Lock`
cannot be shared by the several loops a test run creates.
"""

import asyncio
import weakref

_Locks = weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]

_identity: _Locks = weakref.WeakKeyDictionary()
_manual_config: _Locks = weakref.WeakKeyDictionary()
_collection: _Locks = weakref.WeakKeyDictionary()


def _for_loop(locks: _Locks) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = locks.get(loop)
    if lock is None:
        lock = locks[loop] = asyncio.Lock()
    return lock


def identity_lock() -> asyncio.Lock:
    return _for_loop(_identity)


def manual_config_lock() -> asyncio.Lock:
    """Serialise writers of a dashboard-saved credential's cache copy.

    The sync publishes what it read from ``provider_configs``; a delete or update that ran
    between the read and the publication would be undone. Taken before the token cache lock
    and before any database transaction.
    """
    return _for_loop(_manual_config)


def collection_lock() -> asyncio.Lock:
    """Serialise whole collect-and-store cycles: a poll and a manual "collect now".

    Without it a poll that fetched before the manual collection could store its older
    cards after it. Taken before ``identity_lock``.
    """
    return _for_loop(_collection)
