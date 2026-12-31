"""Unit tests for FleetRegistryService (Phase 4B)."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.models.db import SidecarRegistry
from app.services.fleet_registry import FleetRegistryService


@pytest.fixture
def service():
    return FleetRegistryService()


@pytest.fixture
def mock_session():
    return MagicMock()


class TestUpsertSidecar:
    def test_creates_new_sidecar_on_first_call(self, service, mock_session):
        mock_session.get.return_value = None  # Not found

        result = service.upsert_sidecar("host-1", "10.0.0.1", mock_session)

        mock_session.add.assert_called_once()
        # One early commit ends any open snapshot; one persists the new row.
        assert mock_session.commit.call_count == 2
        added = mock_session.add.call_args[0][0]
        assert added.sidecar_id == "host-1"
        assert added.hostname == "host-1"
        assert added.last_ip == "10.0.0.1"

    def test_updates_existing_sidecar(self, service, mock_session):
        existing = SidecarRegistry(
            sidecar_id="host-1",
            ingest_count=5,
            last_ip="10.0.0.1",
            last_seen=datetime(2026, 1, 1, tzinfo=UTC),
            first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        )
        mock_session.get.return_value = existing

        service.upsert_sidecar("host-1", "10.0.0.2", mock_session)

        # The count is bumped in SQL (see test_ingest_count_is_incremented_in_sql); a mocked
        # session never evaluates that expression, so only the plain fields are asserted here.
        assert existing.last_ip == "10.0.0.2"
        assert existing.last_seen > datetime(2026, 1, 1, tzinfo=UTC)
        mock_session.add.assert_not_called()
        assert mock_session.commit.call_count == 2

    def test_persists_self_update_capable_on_create(self, service, mock_session):
        mock_session.get.return_value = None
        service.upsert_sidecar("host-1", "10.0.0.1", mock_session, self_update_capable=False)
        assert mock_session.add.call_args[0][0].self_update_capable is False

    def test_persists_self_update_capable_on_update(self, service, mock_session):
        existing = SidecarRegistry(
            sidecar_id="host-1",
            last_seen=datetime(2026, 1, 1, tzinfo=UTC),
            first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        )
        mock_session.get.return_value = existing
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, self_update_capable=True)
        assert existing.self_update_capable is True

    def test_persists_sidecar_target_on_create_and_update(self, service, mock_session):
        mock_session.get.return_value = None
        service.upsert_sidecar("host-1", "10.0.0.1", mock_session, sidecar_target="cli")
        added = mock_session.add.call_args[0][0]
        assert added.sidecar_target == "cli"

        mock_session.get.return_value = added
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, sidecar_target="tray")
        assert added.sidecar_target == "tray"

    def test_ignores_unknown_sidecar_target(self, service, mock_session):
        mock_session.get.return_value = None
        service.upsert_sidecar("host-1", "10.0.0.1", mock_session, sidecar_target="bogus")
        assert mock_session.add.call_args[0][0].sidecar_target is None


class TestPendingUpdate:
    """set_pending_update / consume_pending_update persist on the registry
    row (not an in-memory set) so a queued "Update now" survives a server
    restart between the admin click and the sidecar's next check-in.
    """

    def _row(self) -> SidecarRegistry:
        now = datetime.now(UTC)
        return SidecarRegistry(sidecar_id="host-1", first_seen=now, last_seen=now)

    def test_set_pending_update_persists_on_row(self, service, mock_session):
        row = self._row()
        mock_session.get.return_value = row

        result = service.set_pending_update("host-1", mock_session)

        assert result is row
        assert row.pending_update is True
        # One early commit ends any open snapshot; one persists the flag.
        assert mock_session.commit.call_count == 2

    def test_set_pending_update_returns_none_for_unknown_sidecar(self, service, mock_session):
        mock_session.get.return_value = None

        result = service.set_pending_update("unknown", mock_session)

        assert result is None
        # The early commit only ends any open snapshot; nothing is written for a missing row.
        mock_session.commit.assert_called_once()

    def test_consume_pending_update_delivers_once(self, service, mock_session):
        row = self._row()
        row.pending_update = True
        mock_session.get.return_value = row

        assert service.consume_pending_update("host-1", mock_session) is True
        assert row.pending_update is False
        assert service.consume_pending_update("host-1", mock_session) is False

    def test_consume_pending_update_false_when_nothing_queued(self, service, mock_session):
        row = self._row()  # pending_update defaults to False
        mock_session.get.return_value = row

        assert service.consume_pending_update("host-1", mock_session) is False

    def test_consume_pending_update_false_for_unregistered_sidecar(self, service, mock_session):
        # Must not raise — this runs on every ingest for any sidecar_id the
        # payload claims, registered or not.
        mock_session.get.return_value = None

        assert service.consume_pending_update("never-seen", mock_session) is False


class TestUpdateSidecar:
    def test_updates_custom_name_and_tags(self, service, mock_session):
        existing = SidecarRegistry(
            sidecar_id="host-1",
            first_seen=datetime.now(UTC),
            last_seen=datetime.now(UTC),
        )
        mock_session.get.return_value = existing

        result = service.update_sidecar("host-1", "My Laptop", ["Work", "Primary"], mock_session)

        assert existing.custom_name == "My Laptop"
        assert existing.tags == ["Work", "Primary"]
        # One early commit ends any open snapshot; one persists the update.
        assert mock_session.commit.call_count == 2

    def test_returns_none_for_unknown_sidecar(self, service, mock_session):
        mock_session.get.return_value = None

        result = service.update_sidecar("unknown", "Name", [], mock_session)

        assert result is None
        # The early commit only ends any open snapshot; nothing is written for a missing row.
        mock_session.commit.assert_called_once()

    def test_partial_update_only_name(self, service, mock_session):
        existing = SidecarRegistry(
            sidecar_id="host-1",
            first_seen=datetime.now(UTC),
            last_seen=datetime.now(UTC),
        )
        existing.tags = ["Existing"]
        mock_session.get.return_value = existing

        service.update_sidecar("host-1", "New Name", None, mock_session)

        assert existing.custom_name == "New Name"
        assert existing.tags == ["Existing"]  # Unchanged


class TestDeleteSidecar:
    def test_deletes_existing_sidecar(self, service, mock_session):
        existing = SidecarRegistry(
            sidecar_id="host-1",
            first_seen=datetime.now(UTC),
            last_seen=datetime.now(UTC),
        )
        mock_session.get.return_value = existing

        result = service.delete_sidecar("host-1", mock_session)

        assert result is True
        mock_session.delete.assert_called_once_with(existing)
        mock_session.commit.assert_called_once()

    def test_returns_false_for_unknown_sidecar(self, service, mock_session):
        mock_session.get.return_value = None

        result = service.delete_sidecar("unknown", mock_session)

        assert result is False
        mock_session.delete.assert_not_called()


class TestToDict:
    def test_serializes_all_fields(self, service):
        now = datetime(2026, 4, 13, 12, 0, 0, tzinfo=UTC)
        row = SidecarRegistry(
            sidecar_id="host-1",
            hostname="host-1.local",
            custom_name="My Laptop",
            last_seen=now,
            first_seen=now,
            last_ip="192.168.1.1",
            error_count=2,
            ingest_count=42,
        )
        row.tags = ["Work", "Primary"]

        d = service.to_dict(row)

        assert d["sidecar_id"] == "host-1"
        assert d["hostname"] == "host-1.local"
        assert d["custom_name"] == "My Laptop"
        assert d["tags"] == ["Work", "Primary"]
        assert d["ingest_count"] == 42
        assert d["error_count"] == 2
        assert d["last_ip"] == "192.168.1.1"
        assert "last_seen" in d
        assert "first_seen" in d
        assert d["channel"] == "stable"  # no version → stable


class TestToDictUpdateAvailable:
    """to_dict surfaces update_available + latest_version from the version checker."""

    def _row(self, version: str | None) -> SidecarRegistry:
        # last_seen must be "now" (not a fixed historic date) so these tests
        # exercise version comparison, not the (separately tested) staleness
        # gate on update_available.
        now = datetime.now(UTC)
        return SidecarRegistry(
            sidecar_id="host-1",
            hostname="host-1",
            sidecar_version=version,
            first_seen=now,
            last_seen=now,
        )

    def test_flags_update_when_sidecar_is_behind(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        d = service.to_dict(self._row("1.4.0"))
        assert d["update_available"] is True
        assert d["latest_version"] == "1.5.0"

    def test_no_update_when_sidecar_matches_latest(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        d = service.to_dict(self._row("1.5.0"))
        assert d["update_available"] is False
        assert d["latest_version"] == "1.5.0"

    def test_stable_setting_offers_promotion_to_beta_sidecar(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "3.0.0")
        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest_beta", "3.0.0-beta.1")
        d = service.to_dict(self._row("3.0.0-beta.1"), update_channel="stable")
        assert d["channel"] == "beta"
        assert d["update_available"] is True

    def test_beta_setting_judges_against_the_beta_head_not_latest_stable(
        self, service, monkeypatch
    ):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "3.0.0")
        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest_beta", "3.1.0-beta.1")
        d = service.to_dict(self._row("3.1.0-beta.1"), update_channel="beta")
        assert d["channel"] == "beta"
        assert d["update_available"] is False

    def test_beta_setting_offers_the_superseding_stable_release(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        # The beta channel head is the stable release once it is the newest.
        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "3.0.0")
        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest_beta", "3.0.0")
        d = service.to_dict(self._row("3.0.0-beta.20"), update_channel="beta")
        assert d["update_available"] is True

    def test_no_update_when_latest_unknown(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", None)
        d = service.to_dict(self._row("1.0.0"))
        assert d["update_available"] is False
        assert d["latest_version"] is None

    def test_no_update_when_sidecar_version_missing(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        d = service.to_dict(self._row(None))
        assert d["update_available"] is False
        assert d["latest_version"] == "1.5.0"
        assert d["sidecar_version"] is None

    def test_edge_sidecar_flagged_when_tag_moved(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        monkeypatch.setattr(
            svc_mod.sidecar_version_checker,
            "_latest_edge_shas",
            {"macOS": "bbb2222ffffffff"},
        )
        row = self._row("1.5.0+edge.aaa1111")
        row.os_platform = "Darwin/24.1.0"
        d = service.to_dict(row)
        assert d["channel"] == "edge"
        assert d["update_available"] is True

    def test_edge_sidecar_not_flagged_when_same_build(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(
            svc_mod.sidecar_version_checker,
            "_latest_edge_shas",
            {"macOS": "aaa1111ffffffff"},
        )
        row = self._row("1.5.0+edge.aaa1111")
        row.os_platform = "Darwin/24.1.0"
        d = service.to_dict(row)
        assert d["channel"] == "edge"
        assert d["update_available"] is False

    def test_edge_sidecar_uses_platform_asset_build_not_other_platforms(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(
            svc_mod.sidecar_version_checker,
            "_latest_edge_shas",
            {
                "macOS": "aaa1111ffffffff",
                "Linux": "bbb2222ffffffff",
                "Linux-CLI": "aaa1111ffffffff",
            },
        )
        mac_row = self._row("1.5.0+edge.aaa1111")
        mac_row.os_platform = "Darwin/24.1.0"
        assert service.to_dict(mac_row)["update_available"] is False

        linux_tray_row = self._row("1.5.0+edge.aaa1111")
        linux_tray_row.os_platform = "Linux/6.8.0"
        assert service.to_dict(linux_tray_row)["update_available"] is True

        linux_cli_row = self._row("1.5.0+edge.aaa1111")
        linux_cli_row.os_platform = "Linux/6.8.0"
        linux_cli_row.sidecar_target = "cli"
        assert service.to_dict(linux_cli_row)["update_available"] is False

        win_row = self._row("1.5.0+edge.aaa1111")
        win_row.os_platform = "Windows/11"
        assert service.to_dict(win_row)["update_available"] is False

    def test_suppressed_when_not_self_update_capable(self, service, monkeypatch):
        # A from-source / Docker build (self_update_capable=False) must not be
        # told to update, even when the version check would otherwise fire.
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        row = self._row("1.4.0")
        row.self_update_capable = False
        d = service.to_dict(row)
        assert d["update_available"] is False
        assert d["self_update_capable"] is False

    def test_permissive_when_capability_unknown(self, service, monkeypatch):
        # Legacy sidecars that don't report capability (None) stay permissive.
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        row = self._row("1.4.0")  # self_update_capable defaults to None
        d = service.to_dict(row)
        assert d["update_available"] is True
        assert d["self_update_capable"] is None

    def test_suppressed_when_sidecar_is_stale(self, service, monkeypatch):
        # A dead sidecar can't receive the update push either way — delivery
        # rides its next successful ingest response. Without this gate a
        # sidecar that's been offline for days keeps showing "update
        # available" forever, which is what the fleet page reported during
        # the dead-ingest incident.
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        row = self._row("1.4.0")
        row.last_seen = datetime.now(UTC) - timedelta(hours=6)
        d = service.to_dict(row)
        assert d["stale"] is True
        assert d["update_available"] is False

    def test_offered_when_sidecar_is_fresh(self, service, monkeypatch):
        from app.services import sidecar_version_checker as svc_mod

        monkeypatch.setattr(svc_mod.sidecar_version_checker, "_latest", "1.5.0")
        row = self._row("1.4.0")
        row.last_seen = datetime.now(UTC)
        d = service.to_dict(row)
        assert d["stale"] is False
        assert d["update_available"] is True


class TestKeepAliveReporting:
    """Sidecars report whether --keep-alive is on; older ones report nothing (unknown, not off)."""

    def test_persists_on_create_and_update(self, service, mock_session):
        mock_session.get.return_value = None
        service.upsert_sidecar("host-1", "10.0.0.1", mock_session, keep_alive=True)
        assert mock_session.add.call_args[0][0].keep_alive is True

        existing = SidecarRegistry(
            sidecar_id="host-1",
            last_seen=datetime(2026, 1, 1, tzinfo=UTC),
            first_seen=datetime(2026, 1, 1, tzinfo=UTC),
            keep_alive=True,
        )
        mock_session.get.return_value = existing
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, keep_alive=False)
        assert existing.keep_alive is False

    def test_a_push_that_omits_it_keeps_the_last_report(self, service, mock_session):
        # Event-only batches and legacy sidecars send None; that must not erase "on".
        existing = SidecarRegistry(
            sidecar_id="host-1",
            last_seen=datetime(2026, 1, 1, tzinfo=UTC),
            first_seen=datetime(2026, 1, 1, tzinfo=UTC),
            keep_alive=True,
        )
        mock_session.get.return_value = existing
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, keep_alive=None)
        assert existing.keep_alive is True

    def test_exposed_by_to_dict(self, service):
        now = datetime.now(UTC)
        for value in (True, False, None):
            row = SidecarRegistry(sidecar_id="h", first_seen=now, last_seen=now, keep_alive=value)
            assert service.to_dict(row)["keep_alive"] is value

    def test_ingest_payload_accepts_it_and_defaults_to_unknown(self):
        from app.models.schemas import IngestRequest

        base = {"provider": "sidecar-x", "metrics": []}
        assert IngestRequest(**base).keep_alive is None
        assert IngestRequest(**base, keep_alive=True).keep_alive is True


class TestPerLoginKeepAliveReporting:
    """A sidecar also reports which logins its keep-alive covers; older ones report nothing."""

    def _existing(self, **kw):
        return SidecarRegistry(
            sidecar_id="host-1",
            last_seen=datetime(2026, 1, 1, tzinfo=UTC),
            first_seen=datetime(2026, 1, 1, tzinfo=UTC),
            **kw,
        )

    def test_persists_on_create_and_update_dropping_junk(self, service, mock_session):
        mock_session.get.return_value = None
        service.upsert_sidecar(
            "host-1",
            "10.0.0.1",
            mock_session,
            keep_alive_providers={"xai": True, "gemini": True, "chatgpt": "yes"},
        )
        created = mock_session.add.call_args[0][0]
        assert json.loads(created.keep_alive_providers) == {"xai": True}

        existing = self._existing(keep_alive_providers='{"xai": true}')
        mock_session.get.return_value = existing
        service.upsert_sidecar(
            "host-1", "10.0.0.2", mock_session, keep_alive_providers={"xai": False}
        )
        assert json.loads(existing.keep_alive_providers) == {"xai": False}

    def test_a_push_that_omits_it_keeps_the_last_report(self, service, mock_session):
        existing = self._existing(keep_alive_providers='{"xai": true}')
        mock_session.get.return_value = existing
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, keep_alive_providers=None)
        assert json.loads(existing.keep_alive_providers) == {"xai": True}

    def test_an_empty_report_is_kept_as_empty_not_unknown(self, service, mock_session):
        existing = self._existing(keep_alive_providers='{"xai": true}')
        mock_session.get.return_value = existing
        service.upsert_sidecar("host-1", "10.0.0.2", mock_session, keep_alive_providers={})
        assert existing.keep_alive_providers == "{}"

    def test_exposed_by_to_dict_with_unknown_distinct_from_empty(self, service):
        now = datetime.now(UTC)
        unknown = SidecarRegistry(sidecar_id="h", first_seen=now, last_seen=now)
        d = service.to_dict(unknown)
        assert d["keep_alive_providers"] is None
        assert d["keep_alive_desired_providers"] == {}

        row = SidecarRegistry(
            sidecar_id="h",
            first_seen=now,
            last_seen=now,
            keep_alive_providers='{"xai": true}',
            keep_alive_desired_providers='{"chatgpt": false, "bogus": true}',
        )
        d = service.to_dict(row)
        assert d["keep_alive_providers"] == {"xai": True}
        assert d["keep_alive_desired_providers"] == {"chatgpt": False}

    def test_ingest_payload_accepts_it_and_defaults_to_unknown(self):
        from app.models.schemas import IngestRequest

        base = {"provider": "sidecar-x", "metrics": []}
        assert IngestRequest(**base).keep_alive_providers is None
        assert IngestRequest(**base, keep_alive_providers={"xai": True}).keep_alive_providers == {
            "xai": True
        }


class TestIngestCountIsAtomic:
    """The merge of a re-paired machine adds its push count to the device's row while the device
    keeps ingesting, so the per-ingest increment must be a SQL expression, not read-modify-write."""

    @staticmethod
    def _session():
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        SQLModel.metadata.create_all(engine)
        return Session(engine)

    def test_ingest_count_is_incremented_in_sql(self, service):
        session = self._session()
        service.upsert_sidecar("host-1", "10.0.0.1", session)  # registers the row at 0

        row = service.upsert_sidecar("host-1", "10.0.0.1", session)

        assert row.ingest_count == 1

    def test_a_stale_read_does_not_erase_a_concurrent_addition(self, service):
        session = self._session()
        service.upsert_sidecar("host-1", "10.0.0.1", session)
        stale = session.get(SidecarRegistry, "host-1")
        assert stale.ingest_count == 0  # what a handler that read the row early holds
        # Meanwhile another transaction adds a carried count of 100 straight to the column.
        session.execute(text("UPDATE sidecar_registry SET ingest_count = ingest_count + 100"))

        row = service.upsert_sidecar("host-1", "10.0.0.1", session)

        # 0 + 100 + this ingest. A read-modify-write would have written the stale 0 + 1 = 1.
        assert row.ingest_count == 101

    def test_error_count_is_incremented_in_sql_too(self, service):
        session = self._session()
        service.upsert_sidecar("host-1", "10.0.0.1", session, collection_errors=2)

        row = service.upsert_sidecar("host-1", "10.0.0.1", session, collection_errors=3)

        assert row.error_count == 5


def test_pending_trigger_log_stays_on_one_line(service, caplog):
    with caplog.at_level("INFO", logger="app.services.fleet_registry"):
        service.set_pending_trigger("host-1\r\nERROR forged line")

    (record,) = caplog.records
    assert record.getMessage().splitlines() == [
        "Remote trigger queued for sidecar 'host-1  ERROR forged line'"
    ]
