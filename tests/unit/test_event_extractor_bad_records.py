"""A malformed record must not hide the records after it in the same file."""

import json
import logging
import sqlite3
from datetime import UTC, datetime

import pytest

from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_events
from scripts.sidecar_pkg.event_extractors.gemini import parse_gemini_events
from scripts.sidecar_pkg.event_extractors.opencode import parse_opencode_events
from scripts.sidecar_pkg.event_extractors.xai import parse_xai_events
from tests.unit._opencode_helpers import _build_db

SINCE = datetime(2026, 1, 1, tzinfo=UTC)
TS = "2026-05-08T14:00:00Z"
TS_MS = 1778248800000


def _codex(n, **usage):
    info = {"last_token_usage": {"input_tokens": n, "output_tokens": 1, **usage}}
    return {"type": "event_msg", "timestamp": TS, "payload": {"type": "token_count", "info": info}}


def _gemini(n, **tokens):
    return {"type": "gemini", "id": f"g{n}", "timestamp": TS, "tokens": {"input": n, **tokens}}


def _xai(n, **usage):
    update = {
        "sessionUpdate": "turn_completed",
        "prompt_id": f"p{n}",
        "usage": {"inputTokens": n, **usage},
    }
    return {"timestamp": TS, "params": {"sessionId": "s", "update": update}}


def _write(path, lines, tail=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = [line if isinstance(line, bytes) else json.dumps(line).encode() for line in lines]
    path.write_bytes(b"".join(line + b"\n" for line in raw) + tail)
    return path


# Each bad line carries "sessionUpdate" so that the xAI prefilter keeps it.
BAD_LINES = [
    b'["sessionUpdate"]',
    b'"sessionUpdate"',
    b'{"sessionUpdate": ',
    b'{"sessionUpdate": "\xe2\x82',
]

PARSERS = {
    "codex": (lambda p: parse_chatgpt_events([p], "a", SINCE), _codex, {"input_tokens": "x"}),
    "gemini": (lambda p: parse_gemini_events([p], "a", SINCE), _gemini, {"input": "x"}),
    "xai": (lambda p: parse_xai_events([p], account_id="a", since=SINCE), _xai, {}),
}


@pytest.mark.parametrize("name", PARSERS)
def test_jsonl_bad_record_between_two_good_ones(name, tmp_path, caplog):
    parse, record, bad_counter = PARSERS[name]
    bad = [*BAD_LINES]
    if bad_counter:
        bad.append(record(5, **bad_counter))
    path = _write(tmp_path / "s" / "updates.jsonl", [record(1), *bad, record(2)])

    with caplog.at_level(logging.WARNING):
        events = parse(path)

    assert [e.tokens_input for e in events] == [1, 2]
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 1
    assert messages[0].startswith(f"Skipped {len(bad)} unreadable record(s)")
    assert "sessionUpdate" not in messages[0]


@pytest.mark.parametrize("name", PARSERS)
def test_jsonl_unterminated_last_line_is_read_once_complete(name, tmp_path, caplog):
    parse, record, _ = PARSERS[name]
    second = json.dumps(record(2)).encode()
    path = _write(tmp_path / "s" / "updates.jsonl", [record(1)], tail=second[:-5])

    with caplog.at_level(logging.WARNING):
        assert [e.tokens_input for e in parse(path)] == [1]
    assert not caplog.records

    _write(path, [record(1), second])
    assert [e.tokens_input for e in parse(path)] == [1, 2]


@pytest.mark.parametrize(
    ("name", "nulls"),
    [
        (
            "codex",
            {
                "cached_input_tokens": None,
                "cache_write_input_tokens": None,
                "reasoning_output_tokens": None,
                "output_tokens": None,
            },
        ),
        ("gemini", {"cached": None, "output": None, "thoughts": None}),
    ],
)
def test_jsonl_null_counter_counts_as_zero(name, nulls, tmp_path):
    parse, record, _ = PARSERS[name]
    (event,) = parse(_write(tmp_path / "s" / "f.jsonl", [record(3, **nulls)]))

    assert (event.tokens_input, event.tokens_output, event.tokens_reasoning) == (3, 0, 0)


def test_codex_wrong_typed_context_does_not_spoil_later_events(tmp_path):
    context = {"type": "turn_context", "payload": {"model": 5, "effort": ["x"]}}
    meta = {"type": "session_meta", "payload": {"cwd": 5, "git": {"branch": 5}}}
    path = _write(tmp_path / "f.jsonl", [meta, context, _codex(1)])

    (event,) = parse_chatgpt_events([path], "a", SINCE)

    assert (event.model_id, event.effort, event.cwd, event.git_branch) == (
        "unknown",
        None,
        None,
        None,
    )


def _message(msg_id, offset, tokens):
    data = {"role": "assistant", "tokens": tokens, "finish": "stop"}
    return {"id": msg_id, "time_created": TS_MS + offset, "data": data}


def test_opencode_bad_rows_between_two_good_ones(tmp_path, caplog):
    nulls = {"input": None, "output": None, "reasoning": None, "cache": {"read": None}}
    db = _build_db(
        [
            _message("first", 0, {"input": 1}),
            _message("wrong-type", 1, {"input": "x"}),
            _message("broken-json", 2, {}),
            _message("nulls", 3, nulls),
            _message("broken-utf8", 4, {"input": 4}),
            _message("last", 5, {"input": 2}),
        ]
    )
    conn = sqlite3.connect(db)
    conn.execute("UPDATE message SET data = '{\"role\": ' WHERE id = 'broken-json'")
    conn.execute(
        "UPDATE message SET data = CAST(? AS TEXT) WHERE id = 'broken-utf8'",
        (b'{"role": "assistant", "finish": "\xff", "tokens": {"input": 4}}',),
    )
    conn.commit()
    conn.close()

    try:
        with caplog.at_level(logging.WARNING):
            events = parse_opencode_events(db, "a", SINCE)
    finally:
        db.unlink()

    assert [(e.event_id, e.tokens_input) for e in events] == [
        ("first", 1),
        ("nulls", 0),
        ("broken-utf8", 4),
        ("last", 2),
    ]
    assert [r.getMessage() for r in caplog.records] == [
        f"Skipped 2 unreadable record(s) in {db.name}"
    ]
