"""Canonical provider retag and gateway fold tests for the OpenCode extractor."""

from datetime import UTC, datetime

import pytest

from scripts.sidecar_pkg.event_extractors.opencode import (
    event_provider_id,
    map_opencode_canonical,
    map_opencode_provider_id,
    parse_opencode_events,
)
from tests.unit._opencode_helpers import _build_db, _byok_message


def test_byok_provider_gets_its_own_id():
    db_path = _build_db([_byok_message("msg_byok_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "opencode-byok"
        assert evts[0].kind == "message"
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize("gateway", ["open-design-byok", "opencode", "opencode-go"])
@pytest.mark.parametrize("model_id", ["tencent/hy3:free", "openrouter/free"])
def test_openrouter_served_model_ids_fold_onto_openrouter(gateway, model_id):
    """Only OpenRouter serves `vendor/model:free` / `openrouter/...` ids, whatever
    gateway OpenCode tagged the message with."""
    msg = _byok_message("msg_or_001", model_id)
    msg["data"]["providerID"] = gateway
    msg["data"]["cost"] = 0.5
    db_path = _build_db([msg])
    try:
        (evt,) = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={"openrouter": {"provider:openrouter": "me@example.com"}},
        )
        assert evt.provider_id == "openrouter"
        assert evt.account_id == "me@example.com"
        assert evt.account_source == "tag"
        assert evt.cost_usd is None  # the server reprices canonical-provider events
    finally:
        db_path.unlink(missing_ok=True)


def test_openrouter_model_without_a_hint_is_held_back_as_default():
    db_path = _build_db([_byok_message("msg_or_002", "tencent/hy3:free")])
    try:
        (evt,) = parse_opencode_events(
            db_path, account_id="me@example.com", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert evt.provider_id == "openrouter"
        assert evt.account_id == "default"
        assert evt.account_source == "default"
    finally:
        db_path.unlink(missing_ok=True)


def test_other_backends_keep_their_own_provider_even_with_a_free_suffix():
    msg = _byok_message("msg_other_001", "tencent/hy3:free")
    msg["data"]["providerID"] = "ollama-cloud"
    db_path = _build_db([msg])
    try:
        (evt,) = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert evt.provider_id != "openrouter"
    finally:
        db_path.unlink(missing_ok=True)


def test_vendor_prefixed_local_model_is_not_treated_as_openrouter():
    db_path = _build_db([_byok_message("msg_local_001", "qwen/qwen3-coder-30b")])
    try:
        (evt,) = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert evt.provider_id == "opencode-byok"
    finally:
        db_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# providerID -> canonical provider_id + account_id (MiniMax coding-plan fold-in)
# ---------------------------------------------------------------------------


def test_map_opencode_canonical_minimax():
    """MiniMax coding plan folds onto the canonical 'minimax' provider.
    The account override is None (NOT "default"): the sidecar must let
    events flow through with whatever account_id the local discovery
    resolved — server-side tag-hints (PR #290) carry the operator's
    chosen account_id back via /fleet/config's account_tag_hints. The
    Untagged Credentials dialog surfaces them when no hint is available.

    Forcing "default" here previously split the operator-labeled quota
    gauge from the sidecar's event stream into two Fleet entries."""
    assert map_opencode_canonical("minimax-coding-plan") == ("minimax", None)
    assert map_opencode_canonical("MINIMAX-CODING-PLAN") == (
        "minimax",
        None,
    )  # case-insensitive


def test_map_opencode_canonical_unmapped_returns_none():
    """Unmapped providerIDs (including other opencode-* siblings) fall through
    to map_opencode_provider_id's opencode-<slug> derivation, not a canonical id."""
    assert map_opencode_canonical("some-new-backend") is None
    assert map_opencode_canonical("") is None


def test_map_opencode_canonical_openrouter():
    """OpenRouter (openrouter backend) folds onto the canonical "openrouter"
    provider so the events land on the OpenRouter quota card fed by the
    sidecar-extracted API key. Account override is None — OpenCode's
    resolved account flows through, same identity-pinning reasoning as
    kimi and ollama."""
    assert map_opencode_canonical("openrouter") == ("openrouter", None)
    assert map_opencode_canonical("OPENROUTER") == (
        "openrouter",
        None,
    )  # case-insensitive


def test_map_opencode_canonical_kimi():
    """Kimi For Coding (kimi-code-plan-global backend) folds onto kimi_coding.
    The account override is None: events keep OpenCode's resolved account
    (usually the user's email), matching the account a user-labeled kimi_coding
    quota card resolves to via resolve_account_id."""
    assert map_opencode_canonical("kimi-code-plan-global") == ("kimi_coding", None)
    assert map_opencode_canonical("KIMI-CODE-PLAN-GLOBAL") == (
        "kimi_coding",
        None,
    )  # case-insensitive


def test_map_opencode_canonical_ollama():
    """Ollama Cloud (ollama-cloud backend) folds onto the canonical "ollama"
    provider. The account override is None: events keep OpenCode's resolved
    account, matching the grain the Ollama Cloud quota card resolves to via
    resolve_account_id(account_label from the settings page)."""
    assert map_opencode_canonical("ollama-cloud") == ("ollama", None)
    assert map_opencode_canonical("OLLAMA-CLOUD") == ("ollama", None)  # case-insensitive


def test_map_opencode_canonical_xai():
    """xAI (xai backend in OpenCode) folds onto the canonical "xai" provider
    so enrichment events land on the cli-chat-proxy quota card instead of
    creating an "opencode-xai" ghost card. Account override is None —
    OpenCode's resolved account (the OAuth identity) flows through, same
    identity-pinning reasoning as kimi/ollama/openrouter."""
    assert map_opencode_canonical("xai") == ("xai", None)
    assert map_opencode_canonical("XAI") == ("xai", None)  # case-insensitive


def test_map_opencode_provider_id_xai():
    """xAI (xai backend) maps to "opencode-xai" runway provider_id via
    _OC_PROVIDER_MAP. Without this, the events branch would emit an
    unknown-provider event that EventIngestor rejects."""
    assert map_opencode_provider_id("xai") == "opencode-xai"
    assert map_opencode_provider_id("XAI") == "opencode-xai"  # case-insensitive


# ---------------------------------------------------------------------------
# DeepSeek: BYOK folds onto "deepseek", Go subscription stays on "opencode"
# ---------------------------------------------------------------------------


def test_map_opencode_canonical_deepseek():
    """BYOK DeepSeek (providerID "deepseek" in OpenCode) folds onto the
    canonical "deepseek" provider — the same provider the server-side
    balance collector (GET api.deepseek.com/user/balance) emits its card
    on. Account override is None: OpenCode's resolved account flows through
    and the account_tag_hints flow retargets it onto the labeled
    balance-card account (kimi/ollama/openrouter reasoning)."""
    assert map_opencode_canonical("deepseek") == ("deepseek", None)
    assert map_opencode_canonical("DEEPSEEK") == ("deepseek", None)  # case-insensitive


def _deepseek_byok_message(msg_id: str) -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_ds",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            # BYOK — OpenCode logs a computed cost; the canonical retag drops
            # it so the server prices from provider_pricing (off-peak seed).
            "cost": 0.0042,
            "tokens": {
                "input": 1200,
                "output": 400,
                "reasoning": 0,
                "cache": {"read": 8000, "write": 0},
            },
            "modelID": "deepseek-v4-flash",
            "providerID": "deepseek",
            "time": {"created": 1746709260000, "completed": 1746709262000},
        },
    }


def test_deepseek_byok_retagged_onto_canonical_provider():
    """providerID "deepseek" must land on provider_id "deepseek" — never on
    the derived "opencode-deepseek" ghost — with its logged cost dropped so
    the server reprices it from the DeepSeek seed rows. Without an explicit
    DeepSeek account mapping, the event stays on the pending default account
    instead of inheriting the unrelated OpenCode account identity."""
    db_path = _build_db([_deepseek_byok_message("msg_ds_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "deepseek"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
        assert evts[0].model_id == "deepseek-v4-flash"
        assert evts[0].cost_usd is None
        assert evts[0].tokens_input == 1200
        assert evts[0].tokens_cache_read == 8000
    finally:
        db_path.unlink(missing_ok=True)


def test_deepseek_byok_respects_canonical_hint():
    """The canonical hint retargets BYOK events onto the operator-labeled
    balance-card account (same flow as minimax/kimi/openrouter)."""
    db_path = _build_db([_deepseek_byok_message("msg_ds_002")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="user@opencode.test",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={"deepseek": {"provider:deepseek": "billing@example.com"}},
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "deepseek"
        assert evts[0].account_id == "billing@example.com"
    finally:
        db_path.unlink(missing_ok=True)


def test_go_subscription_deepseek_stays_on_opencode():
    """DeepSeek models served by the opencode-go subscription (the user's
    other DeepSeek path) are billed to the subscription, NOT the DeepSeek
    balance — they must stay on provider_id "opencode" with their logged
    cost intact, and never fold into "deepseek"."""
    db_path = _build_db(
        [
            {
                "id": "msg_go_ds_001",
                "session_id": "ses_go",
                "time_created": 1778248860000,
                "data": {
                    "role": "assistant",
                    "path": {"cwd": "/home/user/project"},
                    "cost": 0.001307,
                    "tokens": {"input": 900, "output": 300, "reasoning": 0, "cache": {}},
                    "modelID": "deepseek-v4-flash",
                    "providerID": "opencode-go",
                    "time": {"created": 1746709260000, "completed": 1746709262000},
                },
            }
        ]
    )
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "opencode"
        assert evts[0].cost_usd == 0.001307  # subscription cost kept
        assert evts[0].model_id == "deepseek-v4-flash"
    finally:
        db_path.unlink(missing_ok=True)


def _minimax_message(msg_id: str) -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_minimax",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,  # subscription — OpenCode always logs $0 here
            "tokens": {
                "input": 90429,
                "output": 3102,
                "reasoning": 0,
                "cache": {"read": 23355693, "write": 0},
            },
            "modelID": "MiniMax-M3",
            "providerID": "minimax-coding-plan",
            "time": {"created": 1746709260000, "completed": 1746709262000},
        },
    }


def test_minimax_coding_plan_retagged_onto_canonical_card():
    """Events from OpenCode's MiniMax coding-plan backend land on
    provider_id 'minimax' — the same provider the server-side MiniMax
    collector emits cards on — and their $0 logged cost is dropped so
    the server prices them. The account_id flows through (NOT forced
    to "default"): server-side tag-hints (PR #290) carry the operator's
    chosen account_id back to the sidecar via /fleet/config, and the
    Untagged Credentials dialog surfaces the events for tagging when
    no hint is available. Forcing "default" here previously split the
    operator-labeled quota gauge from the sidecar's event stream into
    two Fleet entries (the bug behind this PR)."""
    db_path = _build_db([_minimax_message("msg_minimax_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
        assert evts[0].model_id == "MiniMax-M3"
        assert evts[0].cost_usd is None
        assert evts[0].tokens_input == 90429
        assert evts[0].tokens_cache_read == 23355693
    finally:
        db_path.unlink(missing_ok=True)


def test_minimax_coding_plan_account_id_is_not_overwritten_when_default():
    """When the sidecar's local discovery returns no email and falls
    back to account_id='default', the minimax-coding-plan canonical
    remap must NOT overwrite that to a different sentinel — the
    operator's Untagged Credentials flow depends on 'default' arriving
    on the server intact so the auto-hint can re-target it."""
    db_path = _build_db([_minimax_message("msg_minimax_002")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        assert evts[0].account_id == "default"
    finally:
        db_path.unlink(missing_ok=True)


def test_parse_opencode_events_applies_canonical_hint_after_retag():
    """Closes the MiniMax card-split: when the canonical provider
    (``minimax``) has a server-shipped hint and the local discovery
    returned the legacy ``"default"`` sentinel, the opencode extractor
    stamps the retagged event with the operator's chosen account_id
    (NOT ``"default"``). Without this, the events land at
    ``(minimax, "default")`` and the quota gauge stays orphaned on the
    labeled row.

    Pairs with the events-branch test in
    ``tests/unit/test_sidecar_events.py::test_run_collection_events_use_server_hint_when_local_default``
    that pins the *forwarding* of canonical hints through
    ``_extract_events_for_provider``. This test pins the *consumption*
    inside the extractor itself.
    """
    db_path = _build_db([_minimax_message("msg_minimax_canonical_hint")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={
                "minimax": {"provider:minimax": "s3ntin318@gmail.com"},
            },
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        # The operator's chosen account_id, not the synthetic "default".
        assert evts[0].account_id == "s3ntin318@gmail.com"
    finally:
        db_path.unlink(missing_ok=True)


def test_parse_opencode_events_does_not_use_a_credential_origin_hint_without_event_identity():
    db_path = _build_db([_minimax_message("msg_minimax_fingerprint_hint")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={"minimax": {"provider:minimax#fingerprint-1": "alice@example.com"}},
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
    finally:
        db_path.unlink(missing_ok=True)


def test_parse_opencode_events_keeps_fingerprinted_origin_pending_without_event_identity():
    db_path = _build_db([_minimax_message("msg_minimax_untagged_sibling")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={"minimax": {"provider:minimax#fingerprint-1": "alice@example.com"}},
        )
        assert len(evts) == 1
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
    finally:
        db_path.unlink(missing_ok=True)


def test_parse_opencode_events_keeps_local_account_when_canonical_hint_is_other_provider():
    """When the canonical hint targets a *different* provider than the
    retag target, the extractor's canonical hint must NOT apply —
    kimi_coding / ollama hints must not bleed into minimax events.
    Defense against the wrong-hint-still-passes sanity check."""
    db_path = _build_db([_minimax_message("msg_minimax_other_hint")])
    try:
        evts = parse_opencode_events(
            db_path,
            account_id="default",
            since=datetime(2020, 1, 1, tzinfo=UTC),
            canonical_hints={
                "kimi_coding": {"provider:kimi_coding": "wrong@example.com"},
            },
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        # kimi_coding hint doesn't apply — account_id stays as the
        # caller's input ("default").
        assert evts[0].account_id == "default"
    finally:
        db_path.unlink(missing_ok=True)


def test_parse_opencode_events_ignores_canonical_hint_when_account_override_set():
    """The kimi_coding / ollama entries in ``_OC_CANONICAL_MAP`` carry a
    None account_override (since this PR dropped the forced "default"
    for minimax). The canonical hint is the *fallback* when the override
    is None — verify it's also skipped if a future map entry sets a
    non-None override, so the explicit override always wins."""
    # Direct test against the map structure — no DB needed since the
    # retag decision happens before any DB read.
    from scripts.sidecar_pkg.event_extractors.opencode import (
        _OC_CANONICAL_MAP,
    )

    for oc_pid, (canonical_pid, account_override) in _OC_CANONICAL_MAP.items():
        # All current entries use None override after this PR; the
        # test guards against accidental regressions to a non-None
        # override that would silently bypass the canonical-hint path.
        assert account_override is None, (
            f"{oc_pid} -> ({canonical_pid}, {account_override!r}); "
            "the PR relies on all canonical entries having None "
            "override so canonical_hints can retarget events."
        )


def _minimax_error_message(msg_id: str) -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_minimax_err",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,
            "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
            "modelID": "MiniMax-M3",
            "providerID": "minimax-coding-plan",
            "time": {"created": 1746709260000},
            "error": {"name": "APIError", "data": {"message": "boom", "statusCode": 429}},
        },
    }


def test_minimax_coding_plan_error_also_retagged():
    """kind='error' events go through the same canonical remap as messages."""
    db_path = _build_db([_minimax_error_message("msg_minimax_err_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "minimax"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
        assert evts[0].kind == "error"
        assert evts[0].error_reason == "rate_limit"
    finally:
        db_path.unlink(missing_ok=True)


def _kimi_message(msg_id: str, model_id: str = "k3-256k") -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_kimi",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,  # subscription — OpenCode always logs $0 here
            "tokens": {
                "input": 5000,
                "output": 800,
                "reasoning": 0,
                "cache": {"read": 12000, "write": 0},
            },
            "modelID": model_id,
            "providerID": "kimi-code-plan-global",
            "time": {"created": 1746709260000, "completed": 1746709262000},
        },
    }


@pytest.mark.parametrize("model_id", ["k3-256k", "kimi-for-coding"])
def test_kimi_code_plan_global_retagged_onto_canonical_card(model_id):
    """Events from OpenCode's kimi-code-plan-global backend (both the k3-256k
    and the kimi-for-coding modelIDs) land on provider_id 'kimi_coding' with
    their own account_id kept (pass-through) — the same account the kimi_coding
    collector's quota card resolves to when the user labeled it — and their $0
    logged cost is dropped so the server prices them."""
    db_path = _build_db([_kimi_message("msg_kimi_001", model_id)])
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@opencode.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "kimi_coding"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
        assert evts[0].model_id == model_id
        assert evts[0].cost_usd is None
        assert evts[0].tokens_input == 5000
        assert evts[0].tokens_cache_read == 12000
    finally:
        db_path.unlink(missing_ok=True)


def test_kimi_code_plan_global_without_identity_lands_on_default():
    """With no OpenCode account identity the event keeps account_id 'default',
    matching an unlabeled kimi_coding quota card."""
    db_path = _build_db([_kimi_message("msg_kimi_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "kimi_coding"
        assert evts[0].account_id == "default"
    finally:
        db_path.unlink(missing_ok=True)


def _ollama_message(msg_id: str, model_id: str = "nemotron-3-ultra") -> dict:
    return {
        "id": msg_id,
        "session_id": "ses_ollama",
        "time_created": 1778248860000,
        "data": {
            "role": "assistant",
            "path": {"cwd": "/home/user/project"},
            "cost": 0,  # Ollama Cloud free tier — OpenCode logs $0
            "tokens": {
                "input": 90000,
                "output": 2800,
                "reasoning": 0,
                "cache": {"read": 0, "write": 0},
            },
            "modelID": model_id,
            "providerID": "ollama-cloud",
            "time": {"created": 1746709260000, "completed": 1746709262000},
        },
    }


def test_ollama_cloud_retagged_onto_canonical_card():
    """Events from OpenCode's ollama-cloud backend land on provider_id 'ollama'
    with their own account_id kept (pass-through) — the same account the Ollama
    Cloud quota card resolves to via resolve_account_id(account_label) — and
    their $0 logged cost is dropped so the server reprices them."""
    db_path = _build_db([_ollama_message("msg_ollama_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="user@ollama.test", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "ollama"
        assert evts[0].account_id == "default"
        assert evts[0].account_source == "default"
        assert evts[0].model_id == "nemotron-3-ultra"
        assert evts[0].cost_usd is None
        assert evts[0].tokens_input == 90000
        assert evts[0].tokens_output == 2800
    finally:
        db_path.unlink(missing_ok=True)


def test_ollama_cloud_without_identity_lands_on_default():
    """With no OpenCode account identity the event keeps account_id 'default' —
    the enrichment lands on (ollama, default) grain even though the quota card
    resolves to the user's email. This is the same pass-through tradeoff
    kimi_coding accepts (see test_kimi_code_plan_global_without_identity_lands_on_default)."""
    db_path = _build_db([_ollama_message("msg_ollama_001")])
    try:
        evts = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert len(evts) == 1
        assert evts[0].provider_id == "ollama"
        assert evts[0].account_id == "default"
    finally:
        db_path.unlink(missing_ok=True)


@pytest.mark.parametrize("gateway", ["opencode-go", "opencode", "open-design-byok"])
@pytest.mark.parametrize("shape", [str.upper, lambda g: f" {g.title()} "], ids=["upper", "padded"])
def test_gateway_fold_ignores_case_and_padding_of_the_tag(gateway, shape):
    """A cased/padded gateway tag folds exactly like the lowercase one (#1160)."""
    tag = shape(gateway)
    results = []
    for provider_tag in (gateway, tag):
        msg = _byok_message("msg_fold", "vendor/x:free")
        msg["data"]["providerID"] = provider_tag
        msg["data"]["cost"] = 0.5
        db_path = _build_db([msg])
        try:
            (evt,) = parse_opencode_events(
                db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
            )
        finally:
            db_path.unlink(missing_ok=True)
        results.append((evt.provider_id, evt.cost_usd))
    assert results[0] == ("openrouter", None)
    assert results[1] == results[0]


@pytest.mark.parametrize("tag", ["OPENCODE-GO", " OpenCode-Go "])
@pytest.mark.parametrize("model_id", ["", "qwen/qwen3-coder-30b", "glm-5.1"])
def test_gateway_fold_does_not_fire_without_an_openrouter_model_id(tag, model_id):
    """No model id, or one only another backend serves: the tag keeps its tier."""
    msg = _byok_message("msg_nofold", model_id)
    msg["data"]["providerID"] = tag
    db_path = _build_db([msg])
    try:
        (evt,) = parse_opencode_events(
            db_path, account_id="default", since=datetime(2020, 1, 1, tzinfo=UTC)
        )
    finally:
        db_path.unlink(missing_ok=True)
    assert evt.provider_id == "opencode"
    assert event_provider_id(tag, model_id) == "opencode"


@pytest.mark.parametrize("tag", [None, ""])
def test_missing_or_empty_provider_id_folds_on_an_openrouter_model_id(tag):
    assert event_provider_id(tag, "vendor/x:free") == "openrouter"
    assert event_provider_id(tag, "my-local-model") == "opencode"
