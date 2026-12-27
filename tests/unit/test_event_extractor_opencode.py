"""Unit tests for the OpenCode event extractor."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.models.schemas import UsageEventPush
from scripts.sidecar_pkg.event_extractors.opencode import (
    _OC_CANONICAL_MAP,
    _OC_PROVIDER_MAP,
    _classify_opencode_error,
    map_opencode_provider_id,
    parse_opencode_events,
)
from tests.unit._opencode_helpers import _build_db, _byok_message, _make_db

# ---------------------------------------------------------------------------
# Basic extraction
# ---------------------------------------------------------------------------


def test_extracts_messages():
    """Assistant messages are extracted; user messages are ignored."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        assert len(evts) == 2  # 2 assistant messages, 1 user message (ignored)
        assert all(e.provider_id == "opencode" for e in evts)
        assert all(e.source_app == "opencode" for e in evts)
    finally:
        db_path.unlink(missing_ok=True)


def test_uses_log_cost_when_present():
    """cost_usd on the event is taken from the logged value, not computed."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        # Fixture msg_opencode_001 has cost=0.0042
        msg1 = next(e for e in evts if e.event_id == "msg_opencode_001")
        assert msg1.cost_usd == pytest.approx(0.0042, rel=1e-4)

        # Fixture msg_opencode_002 has cost=0.0088
        msg2 = next(e for e in evts if e.event_id == "msg_opencode_002")
        assert msg2.cost_usd == pytest.approx(0.0088, rel=1e-4)
    finally:
        db_path.unlink(missing_ok=True)


def test_session_id_from_db():
    """session_id comes from the message.session_id column in the DB."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        session_ids = {e.session_id for e in evts}
        assert "ses_session_abc" in session_ids
    finally:
        db_path.unlink(missing_ok=True)


def test_filters_by_since():
    """Events at or before since are excluded."""
    db_path, _ = _make_db()
    try:
        # msg_opencode_001 ts=2026-05-08T14:01:00Z (epoch_ms=1778248860000)
        # msg_opencode_002 ts=2026-05-08T14:03:00Z (epoch_ms=1778248980000)
        cutoff = datetime(2026, 5, 8, 14, 2, 0, tzinfo=UTC)
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=cutoff,
        )
        # Only msg_opencode_002 is after the cutoff
        assert len(evts) == 1
        assert evts[0].event_id == "msg_opencode_002"
    finally:
        db_path.unlink(missing_ok=True)


def test_captures_token_dimensions():
    """Token fields are correctly populated from the nested tokens dict."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        msg1 = next(e for e in evts if e.event_id == "msg_opencode_001")
        assert msg1.tokens_input == 1200
        assert msg1.tokens_output == 300
        assert msg1.tokens_reasoning == 0
        assert msg1.tokens_cache_read == 500
        assert msg1.tokens_cache_create == 0

        msg2 = next(e for e in evts if e.event_id == "msg_opencode_002")
        assert msg2.tokens_input == 2500
        assert msg2.tokens_output == 700
        assert msg2.tokens_reasoning == 150
        assert msg2.tokens_cache_read == 1200
    finally:
        db_path.unlink(missing_ok=True)


def test_captures_cwd_and_latency():
    """cwd comes from data.path; latency_ms = time.completed − time.created (ms)."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        m1 = next(e for e in evts if e.event_id == "msg_opencode_001")
        assert m1.cwd == "/home/user/project"
        assert m1.latency_ms == 2000  # 1746709262000 − 1746709260000
        m2 = next(e for e in evts if e.event_id == "msg_opencode_002")
        assert m2.latency_ms == 3500  # 1746709383500 − 1746709380000
    finally:
        db_path.unlink(missing_ok=True)


def test_nonexistent_db_returns_empty():
    """Missing DB file returns empty list without raising."""
    evts = parse_opencode_events(
        Path("/does/not/exist.db"),
        account_id="default",
        since=datetime(2020, 1, 1, tzinfo=UTC),
    )
    assert evts == []


# ---------------------------------------------------------------------------
# variant -> effort (issue #301)
# ---------------------------------------------------------------------------


def test_extracts_variant_as_effort():
    """Fixture messages carry variant; effort mirrors it on the push."""
    db_path, _ = _make_db()
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        msg1 = next(e for e in evts if e.event_id == "msg_opencode_001")
        assert msg1.effort == "high"
        msg2 = next(e for e in evts if e.event_id == "msg_opencode_002")
        assert msg2.effort == "medium"
    finally:
        db_path.unlink(missing_ok=True)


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


def test_absent_variant_yields_null_effort():
    db_path = _build_db(
        [
            {
                "id": "msg_no_variant",
                "session_id": "s",
                "time_created": 1778248860000,
                "data": _base_data(),
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].effort is None
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "raw_variant,expected",
    [
        ("High", "high"),
        (" high ", "high"),
        ("MEDIUM", "medium"),
        ("", None),
        ("   ", None),
        (None, None),
        (42, None),
        (True, None),
    ],
)
def test_variant_is_normalized_to_lowercase_effort(raw_variant, expected):
    """variant is strip().lower()'d; non-strings / blanks become None (not ValidationError)."""
    db_path = _build_db(
        [
            {
                "id": "msg_norm",
                "session_id": "s",
                "time_created": 1778248860000,
                "data": _base_data(variant=raw_variant),
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].effort == expected
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "oc_provider_id,expected_provider",
    [
        ("opencode-go", "opencode"),
        ("open-design-byok", "opencode-byok"),
        ("minimax-coding-plan", "minimax"),
        ("kimi-code-plan-global", "kimi_coding"),
    ],
)
def test_effort_set_on_retag_paths(oc_provider_id, expected_provider):
    """variant maps to effort regardless of the providerID retag path."""
    db_path = _build_db(
        [
            {
                "id": f"msg_retag_{oc_provider_id}",
                "session_id": "s",
                "time_created": 1778248860000,
                "data": _base_data(providerID=oc_provider_id, variant="high", cost=0),
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == expected_provider
        assert evts[0].effort == "high"
        assert evts[0].kind == "message"
    finally:
        db_path.unlink(missing_ok=True)


def test_error_push_has_no_effort():
    """kind='error' pushes leave effort at its default (None) even with variant set."""
    db_path = _build_db(
        [
            {
                "id": "msg_err",
                "session_id": "s",
                "time_created": 1778248860000,
                "data": _base_data(
                    variant="high",
                    error={"name": "APIError", "data": {"message": "boom", "statusCode": 429}},
                ),
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].kind == "error"
        assert evts[0].effort is None
    finally:
        db_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# providerID -> runway provider_id mapping (issue #182)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "oc_provider_id,expected",
    [
        ("opencode", "opencode-free"),
        ("opencode-go", "opencode"),
        ("opencode-zen", "opencode-zen"),
        ("open-design-byok", "opencode-byok"),
        ("openrouter", "opencode-openrouter"),
        ("ollama-cloud", "opencode-ollama"),
        ("deepseek", "opencode-deepseek"),  # folded onto "deepseek" by canonical map
        ("OPENCODE-GO", "opencode"),  # case-insensitive
        ("some-future-backend", "opencode-some-future-backend"),  # unknown -> derived, not Go
        ("", "opencode"),  # missing/empty -> historical default
    ],
)
def test_map_opencode_provider_id(oc_provider_id, expected):
    assert map_opencode_provider_id(oc_provider_id) == expected


def test_unrecognized_provider_never_collapses_into_go():
    """An unrecognized providerID must never resolve to the Go tier's 'opencode'."""
    assert map_opencode_provider_id("some-new-backend") != "opencode"


# ---------------------------------------------------------------------------
# raw providerID forwarding (issue #1157)
#
# The server's `openrouter_model_events` check prefers the stored raw
# providerID over guessing from the model id, so the extractor has to
# forward OpenCode's own tag on every event it pushes. These tests pin the
# producer half of that contract; the consumer half is pinned in
# tests/unit/data_health/test_openrouter_model_events.py.
# ---------------------------------------------------------------------------


def _raw_provider_message(
    msg_id: str, provider_id: str | None, model_id: str = "some-model"
) -> dict:
    """A v1 assistant message carrying `providerID` (omitted when None)."""
    data = _base_data(modelID=model_id)
    if provider_id is None:
        data.pop("providerID")
    else:
        data["providerID"] = provider_id
    return {
        "id": msg_id,
        "session_id": "ses_raw",
        "time_created": 1778248860000,
        "data": data,
    }


class _OlderServerPush(BaseModel):
    """A push schema as it looked before `raw_provider_id` existed."""

    provider_id: str
    account_id: str
    event_id: str
    ts: str
    kind: str = "message"


def _expected_provider_id(provider_id: str) -> str:
    """The `provider_id` an event with this tag is filed under.

    A canonical provider wins over the plain map entry — `openrouter` files
    under `openrouter`, not under the map's `opencode-openrouter` — because
    `_canonical_for` consults the canonical map first.

    This mirrors the *map* half of that precedence only. `_canonical_for`
    also folds a gateway tag onto `openrouter` when the model id is one only
    OpenRouter serves, so the expectation here holds only for a model id that
    is not OpenRouter-shaped — which is what `_raw_provider_message` uses by
    default. Change that default and this expectation flips (`opencode` ->
    `openrouter`) without any map change.
    """
    canonical = _OC_CANONICAL_MAP.get(provider_id)
    return canonical[0] if canonical else _OC_PROVIDER_MAP[provider_id]


#: Every entry of the extractor's provider map, so a backend added to the map
#: later is covered here without touching this list.
@pytest.mark.parametrize(
    ("provider_id", "expected_raw", "expected_provider"),
    [
        *(
            # Every entry of the map is forwarded as OpenCode wrote it, while
            # the event itself is filed under the mapped id. The two are
            # independent facts: the raw tag is what the check reads, the
            # mapped id is what the event is filed under.
            (provider_id, provider_id, _expected_provider_id(provider_id))
            for provider_id in _OC_PROVIDER_MAP
        ),
        # An unknown tag is still forwarded, so the server can tell it apart
        # from a model-id guess.
        ("some-future-backend", "some-future-backend", "opencode-some-future-backend"),
    ],
)
def test_raw_provider_id_is_forwarded_verbatim(provider_id, expected_raw, expected_provider):
    """The raw providerID reaches the event exactly as OpenCode wrote it."""
    db_path = _build_db([_raw_provider_message("msg_raw", provider_id)])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].raw_provider_id == expected_raw
        assert evts[0].provider_id == expected_provider
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "provider_id",
    ["OpenRouter", " OpenRouter ", "OPENROUTER"],
)
def test_raw_provider_id_is_not_normalized_by_the_extractor(provider_id):
    """The extractor forwards the tag verbatim; the server normalizes it.

    The server's check compares `lower(trim(raw_provider_id))`, so a
    differently cased or padded tag still matches there. Normalizing here as
    well would be a second normalization layer with its own idea of what
    "the same" tag means — so the raw value stays exactly as OpenCode wrote
    it, and the tests pin that.

    Note this holds for the raw value only. The extractor's *own* gateway
    fold normalizes the tag before comparing it, so a cased gateway tag folds
    onto `openrouter` like the lowercase one (pinned further down, #1160).
    """
    db_path = _build_db([_raw_provider_message("msg_raw", provider_id)])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].raw_provider_id == provider_id
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    ("provider_id", "expected_raw"),
    [
        # An empty tag means OpenCode said nothing, so there is no report to
        # forward — `None`, not "".
        ("", None),
        # A whitespace-only tag is still a tag: it is forwarded as-is. The
        # server trims it to blank and falls back to the model-id test, so
        # the two are equivalent there but not here.
        ("   ", "   "),
        # No providerID key at all: also no report.
        (None, None),
    ],
)
def test_raw_provider_id_distinguishes_an_absent_tag_from_a_blank_one(provider_id, expected_raw):
    """An absent tag and an empty one both yield None; a blank one does not.

    The `or None` on the push is what turns an empty tag into "no report".
    Pinning the difference documents that the extractor is not the layer
    that decides what counts as blank.

    With no report to read, the check falls back to the model-id shape test
    for the event, so "no report" has to stay distinguishable from a report
    of $0.
    """
    db_path = _build_db([_raw_provider_message("msg_raw", provider_id)])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].raw_provider_id == expected_raw
        assert evts[0].provider_id == "opencode"
    finally:
        db_path.unlink(missing_ok=True)


def test_raw_provider_id_survives_the_canonical_retag():
    """A canonical retag changes where the event is filed, not what it reports.

    `xai` fronts a provider Runway collects directly, so the event is retagged
    onto it and priced by the server; the raw tag still names the gateway
    OpenCode used.
    """
    db = _build_db([_raw_provider_message("msg_raw", "xai", model_id="grok-4.3")])
    try:
        (e,) = parse_opencode_events(
            db, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert e.provider_id == "xai"
        assert e.raw_provider_id == "xai"
        assert e.cost_usd is None  # priced by the server, not from the log
    finally:
        db.unlink(missing_ok=True)


def test_raw_provider_id_records_the_gateway_even_when_the_event_folds_onto_openrouter():
    """The raw tag records which gateway OpenCode named.

    A gateway tag on an OpenRouter-served model id folds the event onto
    `openrouter`, but the raw tag keeps naming the gateway — the one fact the
    model-id test cannot recover.
    """
    db_path = _build_db([_raw_provider_message("msg_raw", "opencode", model_id="vendor/x:free")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "openrouter"
        assert evts[0].raw_provider_id == "opencode"
    finally:
        db_path.unlink(missing_ok=True)


def test_error_rows_also_forward_the_raw_provider_id():
    """A failed request is pushed on its own branch, so it needs its own pin.

    An error row never incurred usage, but it still names the gateway that
    refused it, and the check must not mistake it for OpenRouter traffic.
    """
    data = _base_data(providerID="openrouter")
    data["error"] = {"name": "AuthError", "data": {"message": "bad key"}}
    db_path = _build_db(
        [
            {
                "id": "msg_err",
                "session_id": "ses_raw",
                "time_created": 1778248860000,
                "data": data,
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].kind == "error"
        assert evts[0].raw_provider_id == "openrouter"
    finally:
        db_path.unlink(missing_ok=True)


def test_a_new_sidecar_stays_compatible_with_an_older_server():
    """An older server that does not know the field ignores it.

    `UsageEventPush` is a plain BaseModel, so pydantic's default
    `extra="ignore"` drops an unknown field instead of rejecting the push.
    An older server then falls back to the model-id shape test — the same
    behaviour it had before the field existed.

    The `extra` setting is the actual guard: a server that switched to
    `extra="forbid"` would reject every push from a newer sidecar.
    """
    assert UsageEventPush.model_config.get("extra", "ignore") == "ignore"

    push = UsageEventPush(
        provider_id="opencode",
        account_id="default",
        event_id="msg_raw",
        ts="2026-01-01T00:00:00Z",
        kind="message",
        raw_provider_id="openrouter",
    )
    assert push.raw_provider_id == "openrouter"

    # A server whose schema predates the field drops it rather than failing.
    parsed = _OlderServerPush.model_validate(push.model_dump())
    assert not hasattr(parsed, "raw_provider_id")


# ---------------------------------------------------------------------------
# Failed-request handling (issue #182): errors don't count as usage
# ---------------------------------------------------------------------------


def _error_message(msg_id: str, provider_id: str, status_code: int) -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_err",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,
            "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
            "modelID": "glm-5.1",
            "providerID": provider_id,
            "time": {"created": 1746709260000},
            "error": {
                "name": "APIError",
                "data": {"message": "boom", "statusCode": status_code},
            },
        },
    }


def test_classify_opencode_error():
    assert _classify_opencode_error({"data": {"statusCode": 401}}) == "auth_failed"
    assert _classify_opencode_error({"data": {"statusCode": 403}}) == "quota_exceeded"
    assert _classify_opencode_error({"data": {"statusCode": 429}}) == "rate_limit"
    assert _classify_opencode_error({"data": {"statusCode": 504}}) == "timeout"
    assert _classify_opencode_error({"data": {"statusCode": 500}}) == "http_500"
    assert _classify_opencode_error({"name": "NetworkError"}) == "networkerror"
    assert _classify_opencode_error({}) == "unknown_error"


def test_failed_request_pushed_as_error_kind_not_usage():
    """A failed openrouter/ollama request must not count as a message with usage."""
    db_path = _build_db(
        [
            _error_message("msg_openrouter_401", "openrouter", 401),
            _error_message("msg_ollama_403", "ollama-cloud", 403),
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 2
        by_id = {e.event_id: e for e in evts}

        or_evt = by_id["msg_openrouter_401"]
        # openrouter is now in the canonical map — retags onto the canonical
        # `openrouter` provider so events land on the OpenRouter quota card.
        assert or_evt.provider_id == "openrouter"
        assert or_evt.kind == "error"
        assert or_evt.error_reason == "auth_failed"
        assert or_evt.tokens_input == 0
        assert or_evt.cost_usd is None

        ol_evt = by_id["msg_ollama_403"]
        assert ol_evt.provider_id == "ollama"
        assert ol_evt.kind == "error"
        assert ol_evt.error_reason == "quota_exceeded"
    finally:
        db_path.unlink(missing_ok=True)


def test_successful_request_not_marked_as_error():
    """Sanity check: a message without an `error` field stays kind='message'."""
    db_path = _build_db([_byok_message("msg_ok_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert evts[0].kind == "message"
        assert evts[0].error_reason is None
    finally:
        db_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# In-flight v1 rows are held back (ingest is insert-or-ignore)
# ---------------------------------------------------------------------------


def _v1_row(msg_id: str, time_created_ms: int, output: int = 0, **data) -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_1",
        "time_created": time_created_ms,
        "data": {
            "role": "assistant",
            "providerID": "opencode-go",
            "modelID": "m",
            "cost": 0,
            "tokens": {"input": 0, "output": output, "cache": {"read": 0, "write": 0}},
            "time": {"created": time_created_ms},
            **data,
        },
    }


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _extract(rows: list[dict]) -> list[UsageEventPush]:
    db_path = _build_db(rows)
    try:
        return parse_opencode_events(db_path, "u", datetime(2020, 1, 1, tzinfo=UTC))
    finally:
        db_path.unlink(missing_ok=True)


def test_v1_holds_back_in_flight_row_until_it_completes():
    """Nothing at or after an unfinished row is sent, so the watermark stays behind it."""
    t0 = _now_ms() - 60_000
    rows = [
        _v1_row("msg_done", t0, output=5, finish="stop"),
        _v1_row("msg_live", t0 + 1),
        _v1_row("msg_after", t0 + 2, output=7, finish="stop"),
    ]
    assert [e.event_id for e in _extract(rows)] == ["msg_done"]

    rows[1] = _v1_row("msg_live", t0 + 1, output=9, time={"created": t0, "completed": t0 + 5})
    evts = _extract(rows)
    assert [(e.event_id, e.tokens_output) for e in evts] == [
        ("msg_done", 5),
        ("msg_live", 9),
        ("msg_after", 7),
    ]


@pytest.mark.parametrize(
    ("output", "data"),
    [
        (0, {"time": {"created": 1, "completed": 2}}),
        (0, {"error": {"name": "APIError"}}),
        (0, {"finish": "stop"}),
        (3, {}),
        (0, {"cost": 0.01}),
    ],
    ids=["completed", "error", "finish", "tokens", "cost"],
)
def test_v1_recent_row_with_a_settled_signal_is_sent(output, data):
    assert len(_extract([_v1_row("msg_a", _now_ms(), output, **data)])) == 1


def test_v1_unsettled_row_older_than_the_grace_is_sent():
    """History without time.completed is still collected and blocks nothing."""
    t0 = _now_ms() - 2 * 60 * 60 * 1000
    rows = [_v1_row("msg_old", t0), _v1_row("msg_later", t0 + 1, output=2)]
    assert [e.event_id for e in _extract(rows)] == ["msg_old", "msg_later"]
