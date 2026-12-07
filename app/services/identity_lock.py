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

_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
    weakref.WeakKeyDictionary()
)


def identity_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = _locks[loop] = asyncio.Lock()
    return lock
