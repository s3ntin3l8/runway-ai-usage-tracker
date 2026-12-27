"""Every route that declares ``since`` / ``until`` answers 422 to a malformed value."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.main import app


def _range_params() -> list[tuple[str, str, str, dict[str, str]]]:
    """(method, path, param, other required query params), read from the OpenAPI
    schema so that a new route is covered without editing this file."""
    cases = []
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            query = [p for p in operation.get("parameters", []) if p["in"] == "query"]
            required = {p["name"]: "x" for p in query if p.get("required")}
            cases.extend(
                (method, path, p["name"], required)
                for p in query
                if p["name"] in {"since", "until"}
            )
    return cases


CASES = _range_params()


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        app.dependency_overrides[get_session] = lambda: session
        yield TestClient(app)
        app.dependency_overrides.pop(get_session, None)


def test_range_routes_are_discovered():
    """Guards against the parametrised test below passing on an empty list."""
    found = {(path, name) for _, path, name, _ in CASES}
    assert ("/api/v1/usage/events", "since") in found
    assert ("/api/v1/usage/cumulative", "until") in found


@pytest.mark.parametrize(
    ("method", "path", "name", "required"),
    CASES,
    ids=[f"{path}?{name}" for _, path, name, _ in CASES],
)
# "0001-..+01:00" parses but overflows on the conversion to UTC.
@pytest.mark.parametrize("value", ["x", "0001-01-01T00:00:00+01:00"])
def test_malformed_range_param_is_422(client, method, path, name, required, value):
    response = client.request(method, path, params={**required, name: value})
    assert response.status_code == 422
    assert response.json()["detail"] == f"{name} must be a valid ISO-8601 datetime"
