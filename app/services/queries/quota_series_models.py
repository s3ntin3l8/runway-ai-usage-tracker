"""Which event models a per-model quota series is spent by."""

import re

from app.services.model_normalization import normalize_anthropic_model, normalize_gemini_model

# `sonnet`, `sonnet-4.6`, `claude-fable`, `claude-opus-4-5-20250929`, ...
_CLAUDE_MODEL = re.compile(
    r"(?:claude-)?(opus|sonnet|haiku|fable)(?:-(\d{1,2}(?:[.-]\d{1,2})*))?(?:-\d{8})?"
)
# The Gemini quota classes, as versioned by `normalize_gemini_model`.
_GEMINI_CLASSES = ("flash-lite", "flash", "pro", "ultra")
_GEMINI_MODEL = re.compile(rf"({'|'.join(_GEMINI_CLASSES)})(?:-\d+(?:\.\d+)?)?(?:-preview)?")


def _claude_model(model_id: str) -> tuple[str, str | None] | None:
    """``(family, version)`` of a Claude model id, or None when it is not clearly one."""
    cleaned = model_id.strip().lower().split("[", 1)[0]
    match = _CLAUDE_MODEL.fullmatch(cleaned)
    if match is None and cleaned.startswith("claude-"):
        # The old ordering, `claude-3-5-sonnet-20241022`.
        match = _CLAUDE_MODEL.fullmatch(normalize_anthropic_model(cleaned))
    if match is None:
        return None
    family, version = match.groups()
    return family, version.replace("-", ".") if version else None


def series_covers_model(provider_id: str, series_model_id: str, model_id: str) -> bool:
    """True when events of ``model_id`` certainly spend the ``series_model_id`` quota.

    A series that names a family (``sonnet``) covers all its versions, one that
    names a version covers only that version. A series id or provider this
    cannot read (``oauth_apps``, say) covers nothing.
    """
    if provider_id == "anthropic":
        series = _claude_model(series_model_id)
        model = _claude_model(model_id)
        if series is None or model is None:
            return False
        return series[0] == model[0] and series[1] in (None, model[1])
    if provider_id == "gemini" and series_model_id in _GEMINI_CLASSES:
        if model_id.startswith("gemini-"):
            model_id = normalize_gemini_model(model_id)
        match = _GEMINI_MODEL.fullmatch(model_id)
        return match is not None and match.group(1) == series_model_id
    return False
