"""Shared helpers for the OpenCode event extractor tests."""

import json
import sqlite3
import tempfile
from pathlib import Path

from tests.fixtures.opencode_fixture import make_opencode_db


def _make_db() -> tuple[Path, sqlite3.Connection]:
    """Create a temp SQLite file with the OpenCode schema and sample data."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = Path(tmp.name)
    conn = make_opencode_db(str(db_path))
    conn.close()
    return db_path, conn


def _build_db(messages: list[dict]) -> Path:
    """Build a minimal OpenCode-shaped SQLite DB from raw message dicts."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = Path(tmp.name)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, "
        "time_created INTEGER, time_updated INTEGER, data TEXT)"
    )
    for msg in messages:
        conn.execute(
            "INSERT INTO message (id, session_id, time_created, time_updated, data) "
            "VALUES (?,?,?,?,?)",
            (
                msg["id"],
                msg.get("session_id"),
                msg["time_created"],
                msg["time_created"],
                json.dumps(msg["data"]),
            ),
        )
    conn.commit()
    conn.close()
    return db_path


def _base_data(**overrides) -> dict:
    data = {
        "role": "assistant",
        "path": {"cwd": "/home/user/project"},
        "cost": 0.001,
        "tokens": {"input": 10, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}},
        "modelID": "claude-3-5-sonnet",
        "providerID": "opencode-go",
        "time": {"created": 1746709260000, "completed": 1746709262000},
        "finish": "end_turn",
    }
    data.update(overrides)
    return data


def _byok_message(msg_id: str, model_id: str = "my-local-model") -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_byok",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,
            "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
            "modelID": model_id,
            "providerID": "open-design-byok",
            "time": {"created": 1746709260000, "completed": 1746709262000},
        },
    }
