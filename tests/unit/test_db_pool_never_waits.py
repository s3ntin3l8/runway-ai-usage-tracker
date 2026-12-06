"""The app's SQLite engine never makes a checkout wait for a pooled connection.

Much of the server still queries on the event loop thread. With a capped pool, a burst
of requests whose sessions hold every connection while they wait for the loop leaves the
loop thread waiting in checkout for a connection only the loop can release, and the whole
server stalls until the pool times out (see `create_sqlite_engine`).
"""

import threading
from pathlib import Path
from typing import cast

from sqlalchemy import Connection, text
from sqlalchemy.pool import QueuePool

from app.core.db import POOL_MAX_OVERFLOW, POOL_SIZE, create_sqlite_engine

# More than SQLAlchemy's default pool holds (5 + 10 overflow).
HELD = 20


def test_a_checkout_beyond_the_default_pool_does_not_wait(tmp_path: Path) -> None:
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    held: list[Connection] = []
    errors: list[Exception] = []

    def hold_and_check_out_one_more() -> None:
        try:
            for _ in range(HELD + 1):
                conn = engine.connect()
                conn.execute(text("SELECT 1"))
                held.append(conn)
        except Exception as exc:  # surfaced by the assertion below
            errors.append(exc)

    # In a thread with a deadline: a capped pool waits (30 s by default) instead of failing.
    worker = threading.Thread(target=hold_and_check_out_one_more, daemon=True)
    worker.start()
    worker.join(timeout=10)
    try:
        assert not worker.is_alive(), f"a checkout waited with {len(held)} connections out"
        assert not errors, errors
        assert len(held) == HELD + 1
    finally:
        for conn in held:
            conn.close()
        engine.dispose()


def test_the_pool_has_a_finite_ceiling(tmp_path: Path) -> None:
    # Unbounded would let memory grow with concurrent requests (a page cache per connection).
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    try:
        pool = cast(QueuePool, engine.pool)
        assert pool.size() == POOL_SIZE
        # No public accessor; `overflow()` counts opened connections and is 1 for -1 too.
        assert pool._max_overflow == POOL_MAX_OVERFLOW
        assert 0 < POOL_MAX_OVERFLOW < 1000
        assert POOL_SIZE + POOL_MAX_OVERFLOW > 40 + 1  # the sync threadpool plus the loop
    finally:
        engine.dispose()


def test_overflow_connections_close_when_returned(tmp_path: Path) -> None:
    # Only `pool_size` connections stay open (each keeps its page cache) once a burst is over.
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    try:
        conns = [engine.connect() for _ in range(HELD)]
        for conn in conns:
            conn.close()
        pool = cast(QueuePool, engine.pool)
        assert pool.checkedin() == pool.size()
    finally:
        engine.dispose()
