"""The app's SQLite engine never makes a checkout wait for a pooled connection.

Much of the server still queries on the event loop thread. With a capped pool, a burst
of requests whose sessions hold every connection while they wait for the loop leaves the
loop thread waiting in checkout for a connection only the loop can release, and the whole
server stalls until the pool times out (see `create_sqlite_engine`).
"""

import threading
from pathlib import Path

from sqlalchemy import Connection, text

from app.core.db import create_sqlite_engine

# More than SQLAlchemy's default pool holds (5 + 10 overflow).
HELD = 20


def test_a_checkout_beyond_the_default_pool_does_not_wait(tmp_path: Path) -> None:
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    held: list[Connection] = []
    errors: list[BaseException] = []

    def hold_and_check_out_one_more() -> None:
        try:
            for _ in range(HELD + 1):
                conn = engine.connect()
                conn.execute(text("SELECT 1"))
                held.append(conn)
        except BaseException as exc:  # surfaced by the assertion below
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


def test_overflow_connections_close_when_returned(tmp_path: Path) -> None:
    # Only `pool_size` connections stay open (each keeps its page cache) once a burst is over.
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    try:
        conns = [engine.connect() for _ in range(HELD)]
        for conn in conns:
            conn.close()
        assert engine.pool.checkedin() == engine.pool.size()
    finally:
        engine.dispose()
