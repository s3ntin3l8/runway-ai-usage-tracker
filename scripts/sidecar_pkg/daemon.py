"""Daemon runner, pairing CLI and main entry body for the sidecar.

Split out of ``scripts/sidecar.py``. Helpers and mutable state still owned by
``sidecar`` are resolved through the ``offline_queue`` facade so tests that
patch ``sidecar.<name>`` still intercept.
"""

from __future__ import annotations

import argparse
import atexit
import json
import logging
import socket
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import exit_diagnostics
from scripts.sidecar_pkg.offline_queue import _facade
from scripts.sidecar_pkg.offline_queue import _FacadeAttr as _BaseFacadeAttr

_thread_facade = threading.local()


def _facade_module() -> Any:
    """The sidecar copy this thread is operating on.

    Background threads outlive the call stack that created them, so daemon
    threads bind the module captured at construction time instead of relying
    on the stack scan in ``offline_queue._facade``.
    """
    module = getattr(_thread_facade, "sidecar", None)
    if module is not None:
        return module
    return _facade()


def _sidecar_attr(name: str) -> Any:
    """Read a moved name back from ``sidecar`` so a test's patch of its re-export applies."""
    return getattr(_facade_module(), name)


class _FacadeAttr(_BaseFacadeAttr):
    """Stand-in for a module-level name that resolves on ``sidecar`` per access."""

    def __getattr__(self, attr: str) -> Any:
        return getattr(getattr(_facade_module(), self._name), attr)


datetime = _FacadeAttr("datetime")
os = _FacadeAttr("os")
platform = _FacadeAttr("platform")
sys = _FacadeAttr("sys")
time = _FacadeAttr("time")


def _set_sidecar_attr(name: str, value: Any) -> None:
    setattr(_facade_module(), name, value)


class DaemonRunner:
    """Owns the daemon lifecycle: collection loop, status tracking, threading."""

    _STOP_JOIN_TIMEOUT: float = 30

    def __init__(
        self,
        config: dict[str, Any],
        on_status_change: Callable[[str], None] | None = None,
    ) -> None:
        self._sidecar_facade = _facade()
        self._config = config
        from scripts.sidecar_pkg.source_consent import POLICY

        POLICY.configure(config)
        POLICY.configure_state(_sidecar_attr("get_sidecar_dir")() / "source-reads.json")
        from scripts.sidecar_pkg import source_protocol

        source_protocol.prepare(config, _sidecar_attr("get_sidecar_dir")() / "source-control.json")
        _set_sidecar_attr("_CLAUDE_KEYCHAIN_PERMISSION", self._keychain_renewal_allowed)
        # Heartbeat: how often the sidecar pings the server for instructions.
        # The server (via /fleet/ingest's poll_providers field) is the cadence
        # authority — it tells the sidecar which providers are due. A short
        # heartbeat keeps refresh-button latency low; per-provider poll
        # intervals (set in the dashboard) decide how often each provider is
        # actually scraped.
        self._heartbeat: int = config.get("heartbeat_seconds", 60)
        # Staleness threshold for the "warn if no cycle in 2× this" check below.
        # Not a polling cadence — the server controls that via /fleet/ingest's
        # poll_providers response field.
        self._staleness_threshold: int = 900
        self.on_status_change = on_status_change

        # Readable state attributes
        self.last_cycle_at: float | None = None
        self.last_sync_at: float | None = None
        self.last_upload_at: float | None = None
        self.last_metrics_count: int = 0
        self.last_events_count: int = 0
        self.last_http_code: int | None = None
        self.last_error: str | None = None

        # Internal state flags
        self._status_reason: str = "starting"  # "starting"|"success"|"queued"|"error"|"paused"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._trigger_event = threading.Event()  # set to skip the inter-cycle sleep
        self._paused = False
        self._cycle_running = False  # guard against concurrent run_once() calls
        self._next_poll_providers: list[str] | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Status property (computed)
    # ------------------------------------------------------------------

    def _keychain_renewal_allowed(self) -> bool:
        from scripts.sidecar_pkg.source_consent import POLICY

        return self._config.get("claude_keychain_renewal") is True and POLICY.renewal_allowed()

    @property
    def status(self) -> str:
        """Return one of: 'starting' | 'ok' | 'warn' | 'err' | 'paused'."""
        with self._lock:
            reason = self._status_reason

        if reason == "starting":
            return "starting"
        if reason == "paused":
            return "paused"
        if reason == "error":
            return "err"
        if reason == "queued":
            return "warn"
        # reason == "success"
        # Check staleness: warn if last cycle was more than 2× threshold ago
        if self.last_cycle_at is not None:
            age = time.time() - self.last_cycle_at
            if age > 2 * self._staleness_threshold:
                return "warn"
        return "ok"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def stats_snapshot(self) -> dict[str, Any]:
        """Return delivery counters and errors from one consistent read."""
        with self._lock:
            return {
                "last_cycle_at": self.last_cycle_at,
                "last_sync_at": self.last_sync_at,
                "last_upload_at": self.last_upload_at,
                "last_metrics_count": self.last_metrics_count,
                "last_events_count": self.last_events_count,
                "last_error": self.last_error,
            }

    def _record_upload(self, metrics: int, events: int) -> None:
        """Record a fully acknowledged queued payload, even if its file cleanup fails."""
        with self._lock:
            self.last_sync_at = time.time()
            if metrics or events:
                self.last_upload_at = self.last_sync_at
                self.last_metrics_count = metrics
                self.last_events_count = events

    def run_once(self, providers: list[str] | None = None) -> bool:
        """Run one collection+ingest cycle synchronously. Returns True on success."""
        with self._lock:
            if self._cycle_running:
                logging.debug("run_once: cycle already in progress, skipping")
                return False
            self._cycle_running = True
        try:
            return self._run_once_impl(providers=providers)
        finally:
            # Aliases are needed only until this cycle's watermark advancement.
            # Clear before releasing the guard so another cycle cannot race us.
            _sidecar_attr("_EVENT_WATERMARK_ALIASES").clear()
            with self._lock:
                self._cycle_running = False

    def _run_once_impl(self, providers: list[str] | None = None) -> bool:
        """Inner implementation of run_once (called only when no cycle is running)."""
        cycle_config = dict(self._config)
        # Held for the whole cycle: a later start() replaces self._stop_event.
        stop_event = self._stop_event
        from scripts.sidecar_pkg import source_protocol
        from scripts.sidecar_pkg.hermes_attempts import confirm_hermes_events
        from scripts.sidecar_pkg.source_settings import report

        try:
            source_protocol.sync(
                cycle_config, _sidecar_attr("get_sidecar_dir")() / "source-control.json", report
            )
            api_url = cycle_config["api_url"]
            api_key = cycle_config["api_key"]

            if providers is None:
                logging.info("Starting full collection cycle...")
            elif not providers:
                logging.debug("Heartbeat — pinging server for instructions")
            else:
                logging.info(f"Starting targeted collection for: {providers}...")

            _sidecar_attr("scope_login_dirs")(cycle_config)
            collection_result = _sidecar_attr("run_collection")(cycle_config, providers=providers)
            metrics = collection_result.metrics
            events = collection_result.events
            session_name_records = collection_result.session_names
            remote_session_records = collection_result.remote_sessions
            collection_errors = collection_result.error_count
            completed_providers = collection_result.completed_providers

            system = platform.system()
            os_platform = f"{system}/{platform.release()}"
            sidecar_version = self._config.get("sidecar_version") or _sidecar_attr(
                "_SIDECAR_VERSION"
            )
            # Whether this build can replace its own binary (frozen, non-Docker).
            # From-source / Docker report False so the server won't offer a
            # self-update push. None on any failure → server stays permissive.
            try:
                from scripts.sidecar_pkg.self_update import self_update_supported

                self_update_capable: bool | None = self_update_supported()
            except Exception:
                self_update_capable = None
            try:
                from scripts.sidecar_pkg.asset_names import detect_target

                sidecar_target: str | None = detect_target()
            except Exception:
                sidecar_target = None
            # None (unknown) for a sidecar that never armed keep-alive (the tray app).
            keep_alive = _sidecar_attr("_KEEP_ALIVE").reported()
            keep_alive_providers = _sidecar_attr("_KEEP_ALIVE").reported_providers()
            update_channel, auto_update = _sidecar_attr("_reported_update_settings")()

            # Try to flush queue first
            _sidecar_attr("queue_flush")(
                api_url,
                api_key,
                stop_event=stop_event,
                config=self._config,
                on_upload=self._record_upload,
            )

            # Spec §7.3: cap each POST at 1000 events. Bootstrap (90-day backfill)
            # commonly produces 5k–50k events; a single payload would exceed the
            # server's 8 MB body limit. Send the first batch with metrics +
            # heartbeat fields; subsequent batches are events-only.
            EVENT_BATCH_SIZE = 1000
            batch_count = max(1, (len(events) + EVENT_BATCH_SIZE - 1) // EVENT_BATCH_SIZE)
            event_batches = (
                events[i : i + EVENT_BATCH_SIZE]
                for i in range(0, max(1, len(events)), EVENT_BATCH_SIZE)
            )

            success = True
            events_failed = False
            result: Any = None
            latest_successful_result: Any = None
            requested_poll_providers: list[str] = []
            has_poll_instruction = False
            trigger_requested = False
            update_requested = False
            code: int = 0
            ingest_url = f"{api_url.rstrip('/')}/api/v1/fleet/ingest"
            for batch_idx, event_batch in enumerate(event_batches):
                first_batch = batch_idx == 0
                safari_access = None
                if first_batch and system == "Darwin":
                    from scripts.sidecar_pkg.safari_cookies import probe_access

                    safari_access = {
                        "state": probe_access(persist=False),
                        "checked_at": datetime.datetime.now(datetime.UTC).isoformat(),
                    }
                payload = {
                    "provider": f"sidecar-{_sidecar_attr('get_hostname')()}",
                    "metrics": metrics if first_batch else [],
                    "events": event_batch,
                    # First batch only; at most the server's per-request cap.
                    "session_names": session_name_records if first_batch else None,
                    "claude_remote_sessions": remote_session_records if first_batch else None,
                    "sidecar_id": _sidecar_attr("get_hostname")(),
                    "sidecar_version": sidecar_version,
                    "os_platform": os_platform,
                    "self_update_capable": self_update_capable if first_batch else None,
                    "sidecar_target": sidecar_target if first_batch else None,
                    "keep_alive": keep_alive if first_batch else None,
                    "keep_alive_providers": keep_alive_providers if first_batch else None,
                    "log_level": _sidecar_attr("_effective_log_level")() if first_batch else None,
                    "claude_telemetry_status": _sidecar_attr("_CLAUDE_TELEMETRY_STATUS")
                    if first_batch
                    else None,
                    "auto_update": auto_update if first_batch else None,
                    "update_channel": update_channel if first_batch else None,
                    "collection_errors": collection_errors if first_batch else 0,
                    "completed_providers": completed_providers if first_batch else None,
                    "identity_sources": dict(_sidecar_attr("_IDENTITY_REPORT"))
                    if first_batch
                    else None,
                    "login_dirs_report": _sidecar_attr("login_directory_report")()
                    if first_batch
                    else None,
                    "safari_access": safari_access,
                    "last_log_lines": (_sidecar_attr("_tail_log")(20) if not providers else [])
                    if first_batch
                    else [],
                }
                success, result, code = _sidecar_attr("http_post_signed_with_retry")(
                    ingest_url,
                    payload,
                    api_key,
                    max_attempts=self._config.get("retry_attempts", 3),
                    backoff_seconds=self._config.get("retry_backoff_seconds", 5),
                    stop_event=stop_event,
                    config=self._config,
                )
                if not success:
                    break  # don't keep firing batches if the server is rejecting them
                if not (isinstance(result, dict) and result.get("events_error")):
                    confirm_hermes_events(ev.get("event_id") for ev in event_batch)
                if (
                    first_batch
                    and isinstance(result, dict)
                    # An older server ignores the field and never answers it.
                    and "names_upserted" in result
                    # A failed upsert answers 200 with ``names_error``: keep
                    # the names unsent so the next cycle retries them
                    # (``names_upserted`` 0 alone is legitimate: unchanged).
                    and not result.get("names_error")
                ):
                    _sidecar_attr("_commit_session_names")(session_name_records)
                if collection_result.cowork_batch is not None and not (
                    isinstance(result, dict) and result.get("events_error")
                ):
                    collection_result.cowork_batch.mark_owned(event_batch)
                latest_successful_result = result
                if isinstance(result, dict):
                    trigger_requested = trigger_requested or bool(result.get("trigger"))
                    update_requested = update_requested or bool(result.get("update_now"))
                    poll_providers = result.get("poll_providers")
                    if poll_providers is not None:
                        has_poll_instruction = True
                        for provider in poll_providers:
                            if provider not in requested_poll_providers:
                                requested_poll_providers.append(provider)
                if isinstance(result, dict) and result.get("events_reattributed"):
                    # A retag / hint change moved already-stored events onto
                    # the account this cycle stamped — surfaced for diagnosis.
                    logging.info(
                        f"  server re-attributed {result['events_reattributed']} "
                        "previously stored event(s) to their new account"
                    )
                if isinstance(result, dict) and result.get("events_error"):
                    # HTTP 200 but the server failed to store this batch's
                    # events — keep the watermark so they are re-extracted
                    # next cycle instead of being lost.
                    events_failed = True
                if batch_count > 1:
                    logging.info(
                        f"  sent batch {batch_idx + 1}/{batch_count} ({len(event_batch)} events)"
                    )

            if not success:
                _sidecar_attr("_discard_session_names")()
            if not success or events_failed:
                # Unlike transcript events, telemetry events cannot be
                # re-extracted next cycle.
                try:
                    from scripts.sidecar_pkg.otel_receiver import get_receiver

                    get_receiver().requeue(events)
                except Exception:
                    logging.debug("Telemetry events not requeued", exc_info=True)

            with self._lock:
                self.last_cycle_at = time.time()
                self.last_http_code = code
                if success:
                    self.last_sync_at = self.last_cycle_at
                    if not events_failed and (metrics or events):
                        self.last_upload_at = self.last_cycle_at
                        self.last_metrics_count = len(metrics)
                        self.last_events_count = len(events)

            # The MiniMax Code extractor keeps an id-based cursor of its own:
            # the runtime's ``ts`` is not globally monotonic, so the shared
            # timestamp watermark cannot bound its scan without dropping
            # rows. The cursor moves only once the server has confirmed the
            # ingest, so a failed push re-sends the same rows instead of
            # skipping them — the parked advance is dropped whenever the push
            # did not land, so the next cycle re-extracts them.
            try:
                from scripts.sidecar_pkg.event_extractors.minimax_code import (
                    commit_pending_state,
                    discard_pending_state,
                )

                minimax_pushed = any(ev.get("provider_id") == "minimax" for ev in events)
                if minimax_pushed and success and not events_failed:
                    commit_pending_state()
                else:
                    discard_pending_state()
            except Exception as e:
                logging.warning(f"Failed to advance the MiniMax Code cursor: {e}")

            if success:
                if (metrics or events) and not events_failed:
                    logging.info(f"Successfully sent {len(metrics)} metrics, {len(events)} events")
                else:
                    logging.debug("Heartbeat successful")

                # Advance watermark for successfully pushed events.
                if events and events_failed:
                    logging.warning(
                        "Server reported an event-ingest failure; keeping the event "
                        "watermark so the events are re-sent next cycle"
                    )
                if not events_failed:
                    try:
                        from scripts.sidecar_pkg.event_watermark import (
                            is_foreign_event,
                            open_event_watermark,
                        )
                        from scripts.sidecar_pkg.otel_receiver import (
                            EVENT_ID_PREFIX as OTEL_EVENT_ID_PREFIX,
                        )

                        wm = collection_result.watermark or open_event_watermark(api_url)
                        for ev in events:
                            # Telemetry events arrive out of band: moving the
                            # transcript watermark past them would skip
                            # transcript events not yet written.
                            if str(ev.get("event_id", "")).startswith(OTEL_EVENT_ID_PREFIX):
                                continue
                            ts_str = ev.get("ts")
                            if ts_str:
                                try:
                                    ts = datetime.datetime.fromisoformat(
                                        ts_str.replace("Z", "+00:00")
                                    )
                                    if not is_foreign_event(
                                        ev["provider_id"], ev.get("source_app")
                                    ):
                                        wm.advance(
                                            ev["provider_id"], ev["account_id"], ts, persist=False
                                        )
                                    alias = _sidecar_attr("_EVENT_WATERMARK_ALIASES").get(
                                        (ev["provider_id"], ev.get("event_id", ""))
                                    )
                                    if alias is not None:
                                        wm.advance(alias[0], alias[1], ts, persist=False)
                                except Exception:
                                    logging.debug(
                                        "Failed to advance event watermark", exc_info=True
                                    )
                        wm.commit()
                    except Exception as e:
                        logging.warning(f"Failed to advance event watermark: {e}")

                with self._lock:
                    self.last_error = (
                        "Server failed to store usage events; retry pending."
                        if events_failed
                        else None
                    )
                    self._status_reason = "error" if events_failed else "success"
                self._fire_status_change()

                self._apply_ingest_instructions(
                    latest_successful_result,
                    requested_poll_providers,
                    has_poll_instruction,
                    trigger_requested,
                    update_requested,
                    request_target=(api_url, api_key),
                )

                return True

            # Check for clock skew error (400 timestamp_expired/_future). Note that
            # `result["detail"]` is a dict only for the structured clock-skew
            # response — validation errors return a plain string there.
            detail = result.get("detail") if isinstance(result, dict) else None
            if (
                code == 400
                and isinstance(detail, dict)
                and detail.get("error") in ("timestamp_expired", "timestamp_future")
            ):
                skew = detail.get("skew_seconds", "?")
                logging.error("=" * 60)
                logging.error("⚠️  CLOCK SKEW DETECTED — REQUEST REJECTED")
                logging.error(f"Server reported skew of {skew} seconds.")
                logging.error("Please check NTP sync on this machine.")
                logging.error("=" * 60)
            else:
                logging.error(f"Failed to send metrics (HTTP {code}): {result}")

            # A code-0 failure (no HTTP response at all) combined with a missing
            # extraction dir means the *local* frozen runtime is corrupted, not
            # that the server is unreachable — retrying forever can never fix
            # that. Exit hard so systemd's Restart=always re-extracts a clean
            # runtime. Runs on a background daemon thread, so sys.exit() alone
            # would only unwind this thread; os._exit() terminates the process.
            if code == 0 and _sidecar_attr("_frozen_runtime_missing")():
                exit_diagnostics.log_exit(
                    f"fatal error, frozen runtime extraction dir is gone "
                    f"({getattr(sys, '_MEIPASS', '?')}); the service supervisor can "
                    "restart with a clean unpack",
                    level=logging.CRITICAL,
                )
                os._exit(70)  # EX_SOFTWARE

            # Only queue metrics payloads; heartbeats don't need to be queued
            queue_saved = True
            queueable = _sidecar_attr("strip_credentials")(payload)
            # Replayed usage must not replace a live Safari access report.
            queueable.pop("safari_access", None)
            if queueable.get("metrics") or events:
                queue_saved = _sidecar_attr("queue_push")(
                    queueable, self._config.get("queue_max_size_mb")
                )
                if queue_saved:
                    # Only this batch is queued; the later ones stay unconfirmed.
                    confirm_hermes_events(ev.get("event_id") for ev in queueable.get("events", []))
                    if collection_result.cowork_batch is not None:
                        collection_result.cowork_batch.mark_owned(queueable.get("events", []))

            with self._lock:
                self.last_error = str(result)
                # "error" if we got a real HTTP response (non-2xx), "queued" for
                # network-level failures (no connectivity, code 0) with a durable
                # queue entry.
                self._status_reason = "error" if code > 0 or not queue_saved else "queued"
                if not queue_saved:
                    self.last_error = "Offline queue is full; payload was not saved for retry."
            self._fire_status_change()
            # Earlier successful batches may have consumed one-shot server instructions.
            self._apply_ingest_instructions(
                latest_successful_result,
                requested_poll_providers,
                has_poll_instruction,
                trigger_requested,
                update_requested,
                request_target=(api_url, api_key),
            )
            return False

        except Exception as e:
            logging.error(f"Unexpected error in collection loop: {e}")
            with self._lock:
                self.last_cycle_at = time.time()
                self.last_error = str(e)
                self._status_reason = "error"
            self._fire_status_change()
            return False

    def start(self) -> None:
        """Spawn a background daemon thread running the collection loop."""
        from scripts.sidecar_pkg.keychain_client import reopen_keychain_client

        reopen_keychain_client()
        from scripts.sidecar_pkg.otel_receiver import start_receiver

        start_receiver()  # a taken port costs one warning, never the sidecar
        # A new event per loop: a loop that outlived stop()'s join keeps its
        # own, already set, and ends after its cycle.
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, args=(self._stop_event,), name="DaemonRunner", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the loop to exit and join the background thread."""
        self._stop_event.set()
        from scripts.sidecar_pkg.otel_receiver import stop_receiver

        stop_receiver()
        from scripts.sidecar_pkg.keychain_client import close_keychain_client

        close_keychain_client()
        if self._thread is not None:
            self._thread.join(timeout=self._STOP_JOIN_TIMEOUT)
            if self._thread.is_alive():
                logging.warning(
                    f"DaemonRunner thread did not exit within {self._STOP_JOIN_TIMEOUT}s"
                )
            self._thread = None

    def pause(self) -> None:
        """Temporarily skip collection cycles."""
        with self._lock:
            self._paused = True
            self._status_reason = "paused"
        self._fire_status_change()

    def resume(self) -> None:
        """Unpause collection cycles."""
        with self._lock:
            self._paused = False
            # Restore status based on last cycle result; treat as starting if no cycle yet
            if self.last_cycle_at is None:
                self._status_reason = "starting"
            else:
                # Restore to "success" so the status property can recompute ok/warn from
                # last_cycle_at staleness rather than remaining stuck on "paused"
                self._status_reason = "success"
        self._fire_status_change()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fire_status_change(self) -> None:
        """Invoke on_status_change callback if provided; never raises."""
        if self.on_status_change is not None:
            try:
                self.on_status_change(self.status)
            except Exception:
                logging.warning("Status change callback failed", exc_info=True)

    def _apply_ingest_instructions(
        self,
        result: Any,
        poll_providers: list[str],
        has_poll_instruction: bool,
        trigger_requested: bool,
        update_requested: bool,
        *,
        request_target: tuple[str, str] | None = None,
    ) -> None:
        """Apply settings from the latest successful response and merged instructions."""
        if request_target is not None and request_target != (
            self._config.get("api_url", ""),
            self._config.get("api_key", ""),
        ):
            return  # an in-flight response from the previous pairing is no longer authoritative
        if isinstance(result, dict):
            recheck_updates = False
            if "login_dirs" in result:
                _sidecar_attr("apply_remote_login_dirs")(result["login_dirs"], request_target)
            if "log_level" in result:
                _sidecar_attr("_apply_server_log_level")(result.get("log_level"))
            if "claude_telemetry" in result:
                _set_sidecar_attr(
                    "_CLAUDE_TELEMETRY_SERVER", bool(result.get("claude_telemetry", False))
                )
                _sidecar_attr("_sync_claude_telemetry")()
            # Replace identities because the server withdraws hints by omission.
            if "identities" in result:
                _set_sidecar_attr("_ACCOUNT_IDENTITIES", dict(result.get("identities") or {}))
                logging.debug(f"Server provided identities: {_sidecar_attr('_ACCOUNT_IDENTITIES')}")

            reset_anchors = result.get("reset_anchors")
            if reset_anchors:
                _sidecar_attr("_GLOBAL_RESET_ANCHORS").update(reset_anchors)
                logging.debug(f"Server reset_anchors: {reset_anchors}")

            update_channel = result.get("sidecar_update_channel")
            if update_channel:
                if update_channel != _sidecar_attr("_UPDATE_CHANNEL"):
                    logging.debug(f"Server update channel: {update_channel}")
                    recheck_updates = True
                _set_sidecar_attr("_UPDATE_CHANNEL", update_channel)

            if "keep_alive_desired" in result:
                _sidecar_attr("_KEEP_ALIVE").set_remote(result.get("keep_alive_desired"))
            if "keep_alive_desired_providers" in result:
                _sidecar_attr("_KEEP_ALIVE").set_remote_providers(
                    result.get("keep_alive_desired_providers")
                )
            if "keep_alive_fleet_default" in result:
                _sidecar_attr("_KEEP_ALIVE").set_fleet_default(
                    result.get("keep_alive_fleet_default")
                )

            server_auto = bool(result.get("sidecar_auto_update", False))
            if server_auto != _sidecar_attr("_AUTO_UPDATE_SERVER"):
                logging.debug(f"Server auto-update flag: {server_auto}")
                recheck_updates = True
            _set_sidecar_attr("_AUTO_UPDATE_SERVER", server_auto)
            # Absent from older servers, which don't say whether it is an override.
            _set_sidecar_attr(
                "_AUTO_UPDATE_SERVER_SOURCE",
                "sidecar override"
                if result.get("sidecar_auto_update_source") == "sidecar override"
                else "fleet",
            )
            if recheck_updates and _sidecar_attr("_UPDATE_RECHECK") is not None:
                try:
                    _sidecar_attr("_UPDATE_RECHECK")()
                except Exception:
                    logging.debug("Update re-check trigger failed", exc_info=True)

        if update_requested:
            logging.info("Server pushed an update; installing now")
            try:
                from scripts.sidecar_pkg.self_update import self_update

                self_update(
                    _sidecar_attr("_SIDECAR_VERSION"),
                    os.environ.get("RUNWAY_UPDATE_CHANNEL") or _sidecar_attr("_UPDATE_CHANNEL"),
                )
            except Exception:
                logging.warning("Pushed self-update failed", exc_info=True)

        if trigger_requested:
            logging.info("Remote trigger received — collecting everything on next heartbeat")
            self._next_poll_providers = None
            self._trigger_event.set()
        elif has_poll_instruction:
            self._next_poll_providers = poll_providers
            if poll_providers:
                logging.info(f"Server requested targeted poll: {poll_providers}")

    def _interruptible_sleep(self, seconds: float, stop_event: threading.Event) -> None:
        """Sleep for up to *seconds*, but wake immediately on stop or trigger."""
        deadline = time.monotonic() + seconds
        while not stop_event.is_set() and not self._trigger_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            stop_event.wait(timeout=min(remaining, 1.0))
        if not stop_event.is_set():  # a trigger belongs to the loop that is still running
            self._trigger_event.clear()

    def _record_cycle_crash(self, exc: Exception) -> None:
        """Surface an exception that escaped a cycle; never raises."""
        logging.error("Collection cycle failed", exc_info=exc)
        with self._lock:
            self.last_cycle_at = time.time()
            self.last_error = str(exc) or type(exc).__name__
            self._status_reason = "error"
        self._fire_status_change()

    def _loop(self, stop_event: threading.Event) -> None:
        """Background thread: heartbeat the server until stopped.

        Each iteration is short (default 60s). What runs on each heartbeat
        is decided by the server's previous /fleet/ingest response:
          * None  → cold-start full collection
          * []    → heartbeat only (push empty payload, get instructions back)
          * [p1…] → collect just those providers (per-provider cadence due)
          * trigger=true also resets to None and wakes the sleep early.
        """
        _thread_facade.sidecar = self._sidecar_facade
        while not stop_event.is_set():
            if self._paused:
                # While paused, sleep in short bursts so stop() is responsive
                stop_event.wait(timeout=1)
                continue

            with self._lock:
                providers = self._next_poll_providers

            try:
                self.run_once(providers=providers)
            except Exception as e:
                # An escaping exception would end this thread while the process
                # stays up, so no supervisor would restart it.
                self._record_cycle_crash(e)

            if stop_event.is_set():
                break

            # Short heartbeat sleep — wakes early on stop or remote trigger.
            self._interruptible_sleep(self._heartbeat, stop_event)

        logging.info("DaemonRunner loop exited.")


def _cli_pair(values: list[str], config_path: str | None) -> int:
    """``--pair``: redeem a one-time code and write api_url/api_key. Exit code."""
    from scripts.sidecar_pkg import pairing
    from scripts.sidecar_pkg.identity import normalize_sidecar_id

    path = Path(config_path) if config_path else _sidecar_attr("get_sidecar_dir")() / "config.json"
    # Best-effort read of just the two TLS keys from any existing config —
    # NOT load_config(), which creates a template and exits(1) when the file
    # doesn't exist yet, the common case for a first-time --pair. A sidecar
    # re-pairing against a self-signed or otherwise custom-CA server needs
    # these honoured on the redeem call itself, same as every other request
    # this sidecar makes.
    tls_config: dict[str, Any] | None = None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            tls_config = {k: raw[k] for k in ("ca_bundle", "tls_insecure") if k in raw}
    except (OSError, ValueError) as exc:
        logging.debug("Pairing TLS config unavailable from %s: %s", path, exc)

    try:
        if len(values) == 1 and pairing.is_pair_url(values[0]):
            target = pairing.parse_pair_url(values[0])
        elif len(values) == 2:
            target = pairing.PairTarget(
                server=pairing.normalize_server(values[0]),
                code=pairing.normalize_code(values[1]),
            )
        else:
            print("usage: --pair 'runway-sidecar://pair?…'  |  --pair SERVER_URL CODE")
            return 2
        # The CLI invocation itself is the explicit confirmation, but still say
        # out loud where this machine's data will go.
        print(f"Pairing with {target.server} …")
        creds = pairing.redeem(
            target, hostname=normalize_sidecar_id(socket.gethostname()), config=tls_config
        )
    except pairing.PairingError as exc:
        print(f"Pairing failed: {exc}")
        return 1
    _sidecar_attr("ensure_dirs")()
    pairing.write_config(
        path,
        creds["api_url"],
        creds["api_key"],
        device={key: value for key, value in creds.items() if key.startswith("device_")},
    )
    print(f"Paired. Wrote api_url={creds['api_url']} and the ingest key to {path}")
    print("Restart the sidecar (or its service) to start reporting.")
    return 0


def main():
    from app.core.console import force_utf8_console
    from scripts.sidecar_pkg.minimax_code_probe import probe_command
    from scripts.sidecar_pkg.signatures import verification_command

    # Before anything writes to the console: a redirected stdout/stderr uses
    # the locale code page on Windows, which cannot encode the glyphs and emoji
    # some log lines carry.
    force_utf8_console()

    verification_command(sys.argv[1:])
    # A read-only report of what the sidecar can read from the MiniMax Code
    # runtime store on this host.
    probe_command(sys.argv[1:])
    # Before anything can spawn a subprocess: the self-update hand-off variable must not leak
    # into children, and the abandoned runtime dir is dead weight.
    from scripts.sidecar_pkg.runtime_cleanup import release_retired_runtime

    release_retired_runtime()

    parser = argparse.ArgumentParser(description="Runway Sidecar")
    parser.add_argument("--config", help="Path to config.json")
    parser.add_argument("--run-once", action="store_true", help="Run once and exit")
    parser.add_argument("--daemon", action="store_true", help="Run as daemon (default)")
    parser.add_argument(
        "--self-update",
        "--update",
        dest="self_update",
        action="store_true",
        help="Download, verify and install the latest build, then exit",
    )
    parser.add_argument(
        "--pair",
        nargs="+",
        metavar="LINK_OR_SERVER",
        help=(
            "Pair with a Runway server using a one-time code from the dashboard "
            "(Fleet → Add sidecar → Pair): either the runway-sidecar://pair?… link, "
            "or SERVER_URL CODE. Writes api_url/api_key to the config, then exits."
        ),
    )
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Swap the build kept by the last self-update back in, then exit",
    )
    parser.add_argument(
        "--keep-alive",
        action="store_true",
        help=(
            "Daemon mode: renew the Antigravity (agy) access token with "
            "`agy models` whenever it lapses, and refresh the xAI (Grok), Claude Code, "
            "Codex (ChatGPT) and MiniMax Code logins in their CLIs' own credential files "
            "before they expire (opt-in; config "
            '"keep_alive": true is the same on/off switch for all renewers; it can also be '
            "toggled per sidecar from the Fleet page)"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_sidecar_attr('_SIDECAR_VERSION')}",
    )
    args = parser.parse_args()

    if args.pair:
        # Before load_config(): a fresh machine has no usable config yet, and
        # pairing is exactly what creates one.
        sys.exit(_sidecar_attr("_cli_pair")(args.pair, args.config))

    try:
        config = _sidecar_attr("load_config")(args.config)
    except SystemExit:
        # load_config only prints; put the reason in the log file as well.
        _sidecar_attr("setup_logging")("INFO", True)
        exit_diagnostics.log_exit("fatal error, unusable config file", level=logging.ERROR)
        raise
    _sidecar_attr("setup_logging")(
        config.get("log_level", "INFO"), config.get("log_file_enabled", True)
    )
    _sidecar_attr("ensure_dirs")()
    exit_diagnostics.install(_sidecar_attr("get_log_path")())

    # Manual self-update runs one synchronous download→verify→install and exits.
    # Handled before write_pid_file() so a running daemon's PID lock can't block
    # an explicit `--self-update` invocation.
    if args.self_update:
        from scripts.sidecar_pkg.self_update import self_update

        channel = os.environ.get("RUNWAY_UPDATE_CHANNEL") or _sidecar_attr("_UPDATE_CHANNEL")
        ok = self_update(_sidecar_attr("_SIDECAR_VERSION"), channel, restart=False)
        exit_diagnostics.log_exit("self-update (manual CLI run)")
        sys.exit(0 if ok else 1)
    if args.rollback:
        from scripts.sidecar_pkg.self_update import rollback

        ok = rollback(_sidecar_attr("_SIDECAR_VERSION"), restart=False)
        exit_diagnostics.log_exit("rollback (manual CLI run)")
        sys.exit(0 if ok else 1)

    # Tri-state local override: explicit true/false wins over the server flag;
    # absent (None) defers to the server's fleet-wide setting.
    _sidecar_attr("configure_login_dirs")(config)
    local_auto = config.get("auto_update")
    _set_sidecar_attr("_AUTO_UPDATE_LOCAL", None if local_auto is None else bool(local_auto))
    local_telemetry = config.get("claude_telemetry")
    _set_sidecar_attr(
        "_CLAUDE_TELEMETRY_LOCAL", None if local_telemetry is None else bool(local_telemetry)
    )
    _sidecar_attr("_sync_claude_telemetry")()

    if not _sidecar_attr("write_pid_file")():
        exit_diagnostics.log_exit("could not take the single-instance lock")
        sys.exit(1)
    from scripts.sidecar_pkg.self_update import reclaim_stale_state

    reclaim_stale_state()
    # A self-update re-execs without running atexit; free the PID file first so the new
    # image does not mistake it for a second running sidecar.
    from scripts.sidecar_pkg.self_update import register_pre_exec_hook

    register_pre_exec_hook(
        _sidecar_attr("remove_pid_file"), on_failure=_sidecar_attr("write_pid_file")
    )

    _sidecar_attr("setup_signal_handlers")()
    atexit.register(_sidecar_attr("cleanup"))

    api_url = config["api_url"]

    logging.info(f"Sidecar started for {api_url}")

    _set_sidecar_attr("_daemon_running", True)

    runner = _sidecar_attr("DaemonRunner")(config)

    if args.run_once:
        runner.run_once()
    else:
        runner.start()

        # Background update check. Logs a warning when a newer build is
        # available on the active channel; when `auto_update` is on (frozen
        # builds only), it also self-installs. Channel priority:
        # RUNWAY_UPDATE_CHANNEL env override > server-synced > inferred.
        update_thread = None
        try:
            from scripts.sidecar_pkg.update_check import UpdateCheckThread

            update_facade = _facade()

            def _channel_getter() -> str | None:
                _thread_facade.sidecar = update_facade
                return os.environ.get("RUNWAY_UPDATE_CHANNEL") or _sidecar_attr("_UPDATE_CHANNEL")

            def _maybe_self_update(_desc: str) -> None:
                _thread_facade.sidecar = update_facade
                skipped = _sidecar_attr("_auto_update_skip_reason")()
                if skipped:
                    logging.info(f"{skipped}; not installing {_desc}")
                    return
                from scripts.sidecar_pkg.self_update import self_update

                self_update(_sidecar_attr("_SIDECAR_VERSION"), _channel_getter())

            update_thread = UpdateCheckThread(
                _sidecar_attr("_SIDECAR_VERSION"),
                channel_getter=_channel_getter,
                on_update_available=_maybe_self_update,
                auto_update_getter=_sidecar_attr("logged_auto_update_decision"),
            )
            # Bind the re-check hook before the thread starts, so a check-in that lands
            # right away can never find it unset and leave the next check a day out.
            _set_sidecar_attr("_UPDATE_RECHECK", update_thread.poke)
            update_thread.start()
        except Exception:
            logging.debug("Update-check thread not started", exc_info=True)

        # Optional keep-alive (login renewal; see KEEP_ALIVE_LABELS in refresh_policy). Off by default — opt in with
        # --keep-alive (or config "keep_alive": true), or per sidecar from the dashboard
        # (the server's `keep_alive_desired` on each ingest response overrides the local flag).
        _sidecar_attr("_KEEP_ALIVE").arm(bool(args.keep_alive or config.get("keep_alive") is True))

        try:
            # Block until signal handler sets _daemon_running = False
            while _sidecar_attr("_daemon_running"):
                time.sleep(1)
        finally:
            if update_thread is not None:
                update_thread.stop()
            _sidecar_attr("_KEEP_ALIVE").stop()
            runner.stop()

    exit_diagnostics.log_exit("run-once complete" if args.run_once else "collection loop ended")
