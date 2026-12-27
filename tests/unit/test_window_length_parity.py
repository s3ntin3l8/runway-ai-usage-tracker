"""The provider page counts a quota window back from its reset with its own copy
of WINDOW_DURATION. A length that differs would silently show another period."""

import re
from datetime import timedelta
from math import prod
from pathlib import Path

from app.services.window_closer import WINDOW_DURATION

_TS = Path(__file__).parents[2] / "webapp/src/features/provider/quotaWindowRange.ts"


def test_frontend_window_lengths_match_window_duration() -> None:
    source = _TS.read_text(encoding="utf-8")
    block = re.search(r"const WINDOW_LENGTH[^=]*= \{(.*?)\};", source, re.DOTALL)
    assert block, "WINDOW_LENGTH not found"
    rows = re.findall(r"(\w+): ([\d *]+) \* HOUR,", block.group(1))
    lengths = {
        name: timedelta(hours=prod(int(factor) for factor in hours.split("*")))
        for name, hours in rows
    }
    assert lengths == WINDOW_DURATION
