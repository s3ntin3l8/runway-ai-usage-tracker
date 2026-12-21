"""Explicit foreground setup; background reporting never invokes this controller."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import source_consent as consent
from scripts.sidecar_pkg.keychain_protocol import KeychainError, keychain_reason
from scripts.sidecar_pkg.source_catalog import catalog

logger = logging.getLogger(__name__)


class _LocalRefusedError(Exception):
    """The local configuration does not authorize this source.

    The reason is a fixed phrase rather than the underlying error, so nothing
    about the local configuration can reach the output.
    """


def _attach_parent_console() -> int | None:
    """Attach to the console the user launched from, if there is one.

    A windowed (console=False) build has no stdout and no stderr, so a
    printed diagnostic is invisible exactly where it is needed. Attaching to
    the parent console is the standard fix; it fails harmlessly when there is
    no console to attach to.

    Returns the console's previous output code page so the caller can put it
    back: the code page is process-wide, and leaving the user's console on
    UTF-8 changes what every later command prints.
    """
    if sys.platform != "win32" or sys.stderr is not None:
        return None
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        if not kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return None
        previous_code_page = int(kernel32.GetConsoleOutputCP())
        kernel32.SetConsoleOutputCP(65001)
        try:
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
        except Exception:
            _restore_console_code_page(previous_code_page)
            raise
        return previous_code_page
    except Exception:
        # A console that cannot be attached to is not a reason to fail the
        # refusal: the caller falls back to writing it to a file.
        return None


def _restore_console_code_page(previous: int | None) -> None:
    """Put the console's output code page back the way the user had it."""
    if previous is None:
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(previous)
    except Exception:
        # Nothing to restore to; the console keeps whatever it had.
        pass


def _write_refusal_file(source: str, reason: str) -> Path | None:
    """Write the refusal next to the sidecar's config, for a build with no console.

    Returns the path it wrote, or None when the write failed - a caller must
    not point at a report that does not exist.
    """
    try:
        from scripts.sidecar_pkg.local_paths import get_config_path

        path = get_config_path().parent / "source_authorization.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{source}: {reason}\n", encoding="utf-8")
    except (OSError, Exception):
        return None
    return path


def _notify_windows(message: str) -> None:
    """Show a message box; the only way a windowed build can talk to its user."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Runway Sidecar", 0x40)
    except Exception:
        # No message box available: the report file is the fallback.
        pass


def _refuse(source: str, reason: str) -> None:
    """Say why the authorization was refused, wherever the user can look.

    A windowed build has no stdout and no stderr, so a printed message is
    invisible exactly where it is needed. The message goes to the console when
    there is one and to a report file otherwise, the way the MiniMax Code
    probe reports.
    """
    previous_code_page = _attach_parent_console()
    if sys.stderr is not None:
        try:
            print(f"{source}: {reason}", file=sys.stderr)
        finally:
            try:
                sys.stderr.flush()
            except Exception:
                # A stream that cannot be flushed has nothing left to decode.
                pass
            _restore_console_code_page(previous_code_page)
        return
    path = _write_refusal_file(source, reason)
    if path is None:
        _notify_windows(f"{source}: {reason}")
        return
    _notify_windows(f"{source}: {reason}\n\nThe reason was written to:\n{path}")


def resources(source_id: str) -> tuple[list[str], str | None]:
    if source_id == "anthropic.claude-code":
        from scripts.sidecar_pkg.claude_code_keychain import account_name, service_candidates
        from scripts.sidecar_pkg.local_paths import local_keychain_login_dirs

        return service_candidates(local_keychain_login_dirs()), account_name()
    descriptor = catalog()[source_id]
    return list(descriptor.services), descriptor.account


def _launch_failed(source_id: str, category: str) -> None:
    """Record why no authorization happened: a fixed category, never output or exception text."""
    logger.warning("Keychain authorization for %s failed: %s", source_id, category)


def launch_authorization(source_id: str) -> bool:
    if not getattr(sys, "frozen", False) or sys.platform != "darwin":
        _launch_failed(source_id, "not_frozen_or_not_darwin")
        return False
    ticket = consent.POLICY.ticket(source_id)
    if ticket is None:
        _launch_failed(source_id, "no_ticket")
        return False
    stopped: str | None = None
    try:
        logger.info("Starting the Keychain authorization child for %s", source_id)
        with subprocess.Popen(
            [sys.executable, "--authorize-keychain-source", source_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as child:
            deadline = time.monotonic() + 65
            while child.poll() is None:
                if not consent.POLICY.current(ticket):
                    stopped = "cancelled"
                elif time.monotonic() >= deadline:
                    stopped = "timed_out"
                if stopped is not None:
                    _launch_failed(source_id, stopped)
                    child.kill()
                    child.wait(timeout=2)
                    return False
                try:
                    child.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
            if child.returncode != 0:
                _launch_failed(source_id, f"exit_nonzero (return code {child.returncode})")
            return child.returncode == 0
    except (OSError, subprocess.SubprocessError):
        # A child that was stopped and then did not die has already been reported.
        if stopped is None:
            _launch_failed(source_id, "spawn_failed")
        return False


def _verify_failed(source_id: str, category: str) -> None:
    logger.warning("Keychain verification for %s failed: %s", source_id, category)


def verify_background(source_id: str, ticket: consent.ConsentTicket) -> bool:
    from scripts.sidecar_pkg.keychain_client import KeychainClient
    from scripts.sidecar_pkg.keychain_protocol import KeychainError, select_item

    services, account = resources(source_id)
    client = KeychainClient()
    deadline = time.monotonic() + 30

    def bounded_call(query: dict) -> object:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise KeychainError("timed_out")
        client._timeout = min(client._timeout, remaining)
        return client.call(
            "copy", query, {}, group=source_id, allowed=lambda: consent.POLICY.current(ticket)
        )

    try:
        selected = []
        for service in services:
            query = {"service": service, **({"account": account} if account is not None else {})}
            try:
                matches = bounded_call(query)
            except KeychainError as exc:
                if exc.reason == "missing":
                    continue
                raise
            if not isinstance(matches, list):
                _verify_failed(source_id, "invalid_result")
                return False
            selected.extend(
                item
                for item in matches
                if isinstance(item, dict)
                and item.get("service") == service
                and (account is None or item.get("account") == account)
            )
        # Raises missing/ambiguous, recorded below so the panel can say which.
        item = select_item(selected)
        value = bounded_call({"persistent": item["persistent"]})
        success = (
            isinstance(value, dict)
            and value.get("persistent") == item["persistent"]
            and value.get("service") == item["service"]
            and value.get("account") == item.get("account")
            and isinstance(value.get("data"), bytes)
            and bool(value["data"])
        )
        if success:
            consent.POLICY.record_read(ticket)
            logger.info("Keychain verification for %s succeeded", source_id)
        else:
            _verify_failed(source_id, "unreadable_item")
        return success
    except KeychainError as exc:
        _verify_failed(source_id, keychain_reason(exc))
        consent.POLICY.record_block(ticket, exc.reason)
        return False
    except (KeyError, TypeError) as exc:
        _verify_failed(source_id, type(exc).__name__)
        return False
    finally:
        client.close()


class SetupController:
    def __init__(
        self,
        *,
        launch: Callable[[str], bool] = launch_authorization,
        verify: Callable[[str, consent.ConsentTicket], bool] = verify_background,
        code_identity: Callable[[], str | None] | None = None,
    ) -> None:
        self._launch, self._verify = launch, verify
        self._code_identity = code_identity
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._states: dict[str, tuple[consent.ConsentTicket, str]] = {}
        # The running (or last) authorize-all: groups of sources behind one Keychain item.
        self._batch: dict[str, Any] | None = None

    def state(self, source_id: str) -> str:
        with self._lock:
            ticket = consent.POLICY.ticket(source_id)
            if ticket is None:
                return "Off"
            previous = self._states.get(source_id)
            return previous[1] if previous and previous[0] == ticket else "Setup required"

    def start(self, source_id: str) -> str:
        with self._lock:
            ticket = consent.POLICY.ticket(source_id)
            if ticket is None:
                return "Off"
            if self._thread is not None and self._thread.is_alive():
                return "Connecting"
            self._states[source_id] = (ticket, "Connecting")
            self._thread = threading.Thread(
                target=self._run, args=(source_id, ticket), name="KeychainSetup", daemon=True
            )
            self._thread.start()
            return "Connecting"

    def _run(self, source_id: str, ticket: consent.ConsentTicket) -> None:
        success = False
        started = time.time()
        try:
            success = (
                consent.POLICY.current(ticket)
                and self._launch(source_id)
                and consent.POLICY.current(ticket)
                and self._verify(source_id, ticket)
            )
        except Exception as exc:
            # The class name only: never expose native/subprocess diagnostic text.
            logger.warning("Keychain authorization for %s raised %s", source_id, type(exc).__name__)
        self._finish(source_id, ticket, success, started)

    def _finish(
        self,
        source_id: str,
        ticket: consent.ConsentTicket,
        success: bool,
        started: float | None = None,
    ) -> None:
        with self._lock:
            if success and consent.POLICY.current(ticket):
                from scripts.sidecar_pkg import macos_cookies
                from scripts.sidecar_pkg.keychain_client import get_keychain_client
                from scripts.sidecar_pkg.source_settings import _source_groups

                client = get_keychain_client()
                services = catalog()[source_id].services
                # Read-only Authorize only covers kc_helper; _source_groups intentionally
                # excludes CLAUDE_CODE_RENEWAL_GROUP so renewal worker suppression stays set.
                for group in _source_groups(source_id, services):
                    client.clear_access(group)
                for service in services:
                    with macos_cookies._KEY_LOCK:
                        macos_cookies._KEY_CACHE.pop(service, None)
                        macos_cookies._KEY_STATUS.pop(service, None)
            if consent.POLICY.current(ticket):
                if success:
                    identity = (
                        self._code_identity()
                        if self._code_identity is not None
                        else consent.current_helper_identity()
                    )
                    consent.POLICY.record_authorization(ticket, identity)
                elif started is None or not consent.POLICY.blocked_since(source_id, started):
                    # Only a failure nothing explained: a reason verification already
                    # recorded (missing, ambiguous, denied) stays what the panel shows.
                    consent.POLICY.record_block(ticket, "unavailable")
                self._states[source_id] = (ticket, "Limited" if success else "Action required")

    def start_all(self, source_ids: list[str]) -> dict[str, Any]:
        """Authorize every given source that is on and not authorized yet, one Keychain item at a time.

        Sources that read the same Keychain item are grouped, so the child that asks macOS for
        consent runs once per item and each source behind it is then verified on its own. It is
        single-flight with ``start``: while a run is active this changes nothing and reports it,
        with ``already_running`` set.
        """
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                logger.info("Keychain authorization is already running; nothing new was started")
                return {**self.run_report(), "already_running": True}
            descriptors = catalog()
            groups: dict[str, list[tuple[str, consent.ConsentTicket]]] = {}
            for source_id in source_ids:
                descriptor = descriptors.get(source_id)
                ticket = consent.POLICY.ticket(source_id)
                if (
                    descriptor is None
                    or ticket is None
                    or (
                        self.state(source_id) == "Limited"
                        and not consent.POLICY.needs_reauthorization(source_id)
                    )
                ):
                    continue
                groups.setdefault(descriptor.item_key, []).append((source_id, ticket))
            if not groups:
                self._batch = None
                return self.run_report()
            self._batch = {
                "groups": list(groups.values()),
                "index": 0,
                "done": 0,
                "cancelled": False,
            }
            self._thread = threading.Thread(
                target=self._run_batch, name="KeychainSetupBatch", daemon=True
            )
            self._thread.start()
            return self.run_report()

    def _run_batch(self) -> None:
        batch = self._batch
        if batch is None:
            return
        try:
            for index, members in enumerate(batch["groups"]):
                with self._lock:
                    if batch["cancelled"]:
                        break
                    batch["index"] = index
                try:
                    self._run_group(members)
                except Exception as exc:
                    # One group failing must neither strand its sources on "Connecting" nor stop
                    # the rest, and nothing about the failure is exposed: the log gets the class
                    # name only, never native/subprocess diagnostic text.
                    logger.warning(
                        "Keychain authorization for %s raised %s",
                        members[0][0],
                        type(exc).__name__,
                    )
                    with self._lock:
                        for source_id, ticket in members:
                            # Only sources still waiting: a sibling already finished (authorized)
                            # before the failing member keeps its result.
                            if (
                                consent.POLICY.current(ticket)
                                and self.state(source_id) == "Connecting"
                            ):
                                consent.POLICY.record_block(ticket, "unavailable")
                                self._states[source_id] = (ticket, "Action required")
                with self._lock:
                    batch["done"] += 1
        finally:
            # However the loop ends, the run is over: otherwise the page would report it as
            # active forever and nothing could cancel it.
            with self._lock:
                batch["finished"] = True

    def _run_group(self, members: list[tuple[str, consent.ConsentTicket]]) -> None:
        """Authorize one Keychain item, then verify every source that reads it."""
        with self._lock:
            # A source turned off since the run started is skipped, not authorized.
            live = [(i, t) for i, t in members if consent.POLICY.current(t)]
            for source_id, ticket in live:
                self._states[source_id] = (ticket, "Connecting")
        if not live:
            return
        launched = False
        started = time.time()
        try:
            launched = self._launch(live[0][0])
        except Exception as exc:
            # The class name only: never expose native/subprocess diagnostic text.
            logger.warning(
                "Keychain authorization for %s raised %s", live[0][0], type(exc).__name__
            )
        for source_id, ticket in live:
            success = False
            try:
                if launched and consent.POLICY.current(ticket):
                    success = self._verify(source_id, ticket)
                    if not success:
                        logger.warning(
                            "Keychain verification for %s failed after a successful launch",
                            source_id,
                        )
            except Exception as exc:
                # The class name only: never expose native/subprocess diagnostic text.
                logger.warning(
                    "Keychain verification for %s raised %s", source_id, type(exc).__name__
                )
            self._finish(source_id, ticket, success, started)

    def cancel(self) -> None:
        """Stop after the Keychain item being authorized now; sources still queued stay as they were."""
        with self._lock:
            if self._batch is not None:
                self._batch["cancelled"] = True

    def run_report(self) -> dict[str, Any]:
        """Secret-free progress of the authorize-all run, for the settings page."""
        with self._lock:
            batch = self._batch
            if batch is None:
                return {
                    "active": False,
                    "total": 0,
                    "done": 0,
                    "current": [],
                    "queued": [],
                    "cancelled": False,
                }
            groups, index = batch["groups"], batch["index"]
            active = not batch.get("finished", False)
            cancelled = batch["cancelled"]
            return {
                "active": active,
                "total": len(groups),
                "done": batch["done"],
                "current": [i for i, _ in groups[index]] if active else [],
                "queued": []
                if cancelled or not active
                else [i for g in groups[index + 1 :] for i, _ in g],
                "cancelled": cancelled,
            }

    def wait(self, timeout: float) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)


SETUP = SetupController()


def authorization_command(argv: list[str]) -> None:
    """Packaged child entrypoint, reachable only through explicit local setup."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorize-keychain-source", choices=tuple(catalog()), required=True)
    args = parser.parse_args(argv)
    source = args.authorize_keychain_source
    if sys.platform != "darwin":
        _refuse(source, "authorization requires macOS")
        raise SystemExit(1)
    if not getattr(sys, "frozen", False):
        _refuse(source, "authorization requires the packaged build")
        raise SystemExit(1)
    timer = threading.Timer(60, lambda: os._exit(1))
    timer.daemon = True
    timer.start()
    try:
        from scripts.sidecar_pkg.keychain_authorization import HelperReadAPI, authorize_once
        from scripts.sidecar_pkg.local_paths import get_config_path

        config_path = get_config_path()
        if (
            config_path.is_symlink()
            or config_path.stat().st_uid != os.getuid()
            or config_path.stat().st_mode & 0o077
        ):
            raise _LocalRefusedError("local permissions unavailable")
        config = json.loads(config_path.read_text())
        if (
            not isinstance(config, dict)
            or consent.SourcePolicy(config).ticket(args.authorize_keychain_source) is None
        ):
            raise _LocalRefusedError("local permission disabled")
        from scripts.sidecar_pkg.local_paths import configure_login_dirs

        configure_login_dirs(config)
        services, account = resources(args.authorize_keychain_source)
        api = HelperReadAPI()
        try:
            authorize_once(api, services, account)
        finally:
            api.close()
    except KeychainError as exc:
        # The reason is whitelisted, never the underlying error, so nothing
        # about the keychain can reach the output.
        _refuse(source, keychain_reason(exc))
        raise SystemExit(1) from None
    except _LocalRefusedError as exc:
        # The reason is a fixed phrase, never the underlying error, so nothing
        # about the local configuration can reach the output.
        _refuse(source, str(exc))
        raise SystemExit(1) from None
    except Exception:
        _refuse(source, "authorization unavailable")
        raise SystemExit(1) from None
    finally:
        timer.cancel()
    raise SystemExit(0)
