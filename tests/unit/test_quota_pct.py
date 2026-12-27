import pytest

from app.services.quota_pct import percent_used


@pytest.mark.parametrize(
    ("card", "expected"),
    [
        ({"pct_used": 42.0, "used_value": 1.0, "limit_value": 100.0}, 42.0),
        ({"used_value": 7.0, "unit_type": "percent", "limit_value": None}, 7.0),
        ({"used_value": 25.0, "limit_value": 50.0}, 50.0),
        ({"used_value": 25.0, "limit_value": 0}, None),
        ({"used_value": 25.0}, None),
        ({}, None),
    ],
)
def test_percent_used(card, expected):
    assert percent_used(card) == expected
