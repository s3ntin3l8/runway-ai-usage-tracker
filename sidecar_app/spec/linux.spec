# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec file for Runway Sidecar on Linux (tray app)
# Build with: pyinstaller sidecar_app/spec/linux.spec

import os
from PyInstaller.utils.hooks import collect_all

sigstore_datas, sigstore_binaries, sigstore_imports = collect_all("sigstore")

# PyInstaller 6+ resolves relative paths against the spec's directory.
# Anchor everything to the repo root regardless of the invoking CWD.
_ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))

a = Analysis(
    [os.path.join(_ROOT, "sidecar_app", "__main__.py")],
    pathex=[_ROOT],
    binaries=sigstore_binaries,
    datas=sigstore_datas
    + [
        (os.path.join(_ROOT, "scripts", "sidecar.py"), "scripts"),
        (os.path.join(_ROOT, "sidecar_app", "assets"), "assets"),
        (os.path.join(_ROOT, "package.json"), "."),
    ],
    hiddenimports=sigstore_imports
    + [
        "app.core.console",
        "app.core.kimi_device",
        "app.core.version",
        # pystray picks the available backend at runtime; bundle both so the
        # binary works on AppIndicator-capable desktops (GNOME/Unity/KDE with
        # the extension) and falls back to plain GTK elsewhere.
        "pystray._appindicator",
        "pystray._gtk",
        "PIL.Image",
        "PIL.PngImagePlugin",
        "pkg_resources",
        # scripts/sidecar.py is bundled as data, so PyInstaller never scans its
        # imports — declare them explicitly so stdlib modules get collected.
        "argparse",
        "atexit",
        "datetime",
        "hashlib",
        "hmac",
        "json",
        "logging",
        "logging.handlers",
        "platform",
        "signal",
        "socket",
        "sqlite3",
        "struct",
        "subprocess",
        "threading",
        "urllib",
        "urllib.error",
        "urllib.request",
        # Notify-only update check, shared by the CLI and the tray updater.
        "scripts.sidecar_pkg.update_check",
        # Optional --keep-alive (agy + xAI + Claude Code login renewal) — imported lazily, so
        # PyInstaller's scan must be told about it.
        "scripts.sidecar_pkg.keep_alive",
        "app.core.login_dirs",
        # One-time pairing (runway-sidecar://pair links, --pair).
        "scripts.sidecar_pkg.pairing",
        # Shared TLS trust-store helper + bundled CA store (certifi). The
        # certifi hiddenimport triggers PyInstaller's hook-certifi, which
        # ships cacert.pem so HTTPS verifies without a system CA store.
        "scripts.sidecar_pkg.tls",
        "scripts.sidecar_pkg.transport",
        "scripts.sidecar_pkg.signatures",
        "scripts.sidecar_pkg.update_limits",
        # Every sidecar_pkg module scripts/sidecar.py imports inside a function body.
        # Declared explicitly (guarded by tests/unit/test_sidecar_release_contract.py) so a
        # lazily imported module can never be left out of a frozen build.
        "scripts.sidecar_pkg.credentials",
        "scripts.sidecar_pkg.source_catalog",
        "scripts.sidecar_pkg.source_catalog_data",
        "scripts.sidecar_pkg.source_consent",
        "scripts.sidecar_pkg.source_settings",
        "scripts.sidecar_pkg.source_protocol",
        "scripts.sidecar_pkg.source_setup",
        "scripts.sidecar_pkg.local_paths",
        "scripts.sidecar_pkg.config_logging",
        "scripts.sidecar_pkg.account_discovery",
        "scripts.sidecar_pkg.credential_origin",
        "scripts.sidecar_pkg.generic_collector",
        "scripts.sidecar_pkg.credential_cards",
        "scripts.sidecar_pkg.credential_rules",
        "scripts.sidecar_pkg.provider_hooks",
        "scripts.sidecar_pkg.collection_run",
        "scripts.sidecar_pkg.daemon",
        "scripts.sidecar_pkg.exit_diagnostics",
        "scripts.sidecar_pkg.registry_baked",
        "scripts.sidecar_pkg.pid_http",
        "scripts.sidecar_pkg.provider_events",
        # Classified browser cookie stores (locked / app-bound). Imported at
        # module level in scripts/sidecar.py, which this spec bundles as data,
        # so PyInstaller never scans it.
        "scripts.sidecar_pkg.browser_store",
        "scripts.sidecar_pkg.claude_desktop",
        "scripts.sidecar_pkg.claude_code_keychain",
        "scripts.sidecar_pkg.macos_cookies",
        "scripts.sidecar_pkg.safari_cookies",
        "scripts.sidecar_pkg.cookie_scan",
        "scripts.sidecar_pkg.cowork_events",
        "scripts.sidecar_pkg.transcript_audit",
        "scripts.sidecar_pkg.cowork_remote",
        "cryptography.hazmat.primitives.padding",
        "scripts.sidecar_pkg.event_extractors.anthropic",
        "scripts.sidecar_pkg.event_extractors.antigravity",
        "scripts.sidecar_pkg.event_extractors.chatgpt",
        "scripts.sidecar_pkg.event_extractors.gemini",
        "scripts.sidecar_pkg.event_extractors.hermes",
        "scripts.sidecar_pkg.hermes_providers",
        "scripts.sidecar_pkg.hermes_attempts",
        "scripts.sidecar_pkg.hermes_watermark",
        "scripts.sidecar_pkg.event_extractors.minimax_code",
        "scripts.sidecar_pkg.minimax_code_schema",
        "scripts.sidecar_pkg.minimax_code_roots",
        "scripts.sidecar_pkg.minimax_code_ledger",
        "scripts.sidecar_pkg.minimax_code_probe",
        "scripts.sidecar_pkg.bootstrap",
        "scripts.sidecar_pkg.event_extractors.opencode",
        "scripts.sidecar_pkg.event_extractors.xai",
        "scripts.sidecar_pkg.event_watermark",
        "scripts.sidecar_pkg.unread_files",
        "scripts.sidecar_pkg.sqlite_cursor",
        "scripts.sidecar_pkg.entry_credentials",
        "scripts.sidecar_pkg.identity",
        "scripts.sidecar_pkg.runtime_cleanup",
        "scripts.sidecar_pkg.self_update",
        "scripts.sidecar_pkg.self_update_fetch",
        "scripts.sidecar_pkg.offline_queue",
        "scripts.sidecar_pkg.claude_telemetry",
        "scripts.sidecar_pkg.otel_receiver",
        "scripts.sidecar_pkg.cookie_extractor",
        "scripts.sidecar_pkg.self_update_staging",
        "scripts.sidecar_pkg.self_update_supervisor",
        "scripts.sidecar_pkg.self_update_windows",
        "scripts.sidecar_pkg.grok_login",
        "scripts.sidecar_pkg.xai_renewer",
        "scripts.sidecar_pkg.opencode_credentials",
        "scripts.sidecar_pkg.anthropic_renewer",
        "scripts.sidecar_pkg.claude_keychain_renewer",
        "scripts.sidecar_pkg.macos_keychain_store",
        "scripts.sidecar_pkg.keychain_client",
        "scripts.sidecar_pkg.keychain_protocol",
        "scripts.sidecar_pkg.keychain_worker",
        "scripts.sidecar_pkg.keychain_authorization",
        "scripts.sidecar_pkg.claude_renewal_lock",
        "scripts.sidecar_pkg.agy_version",
        "scripts.sidecar_pkg.codex_renewer",
        "scripts.sidecar_pkg.minimax_code_renewer",
        "scripts.sidecar_pkg.oauth_renewal",
        "scripts.sidecar_pkg.renewal_engine",
        "scripts.sidecar_pkg.grok_lock",
        "scripts.sidecar_pkg.renewal_recovery",
        "scripts.sidecar_pkg.win_acl",
        # The expiry reader, imported by the renewers and by sidecar.py.
        "scripts.sidecar_pkg.expiry",
        "scripts.sidecar_pkg.asset_names",
        "scripts.sidecar_pkg.canonical_providers",
        # The git repository a working directory belongs to (name only). Imported
        # lazily, so PyInstaller's static scan won't catch it.
        "scripts.sidecar_pkg.git_identity",
        "scripts.sidecar_pkg.session_names",
        # Native Windows Credential Manager reader (advapi32). Imported lazily,
        # so PyInstaller's static scan won't catch it.
        "scripts.sidecar_pkg.wincred",
        # go-keyring envelope decoder for the macOS Keychain entry the agy CLI
        # writes. Imported lazily, so PyInstaller's static scan won't catch it.
        "scripts.sidecar_pkg.keyring_value",
        # The macOS Keychain reader for the Antigravity CLI's login. Imported
        # lazily, so PyInstaller's static scan won't catch it.
        "scripts.sidecar_pkg.agy_keychain",
        "certifi",
        # Linux browser-cookie decryption path inside scripts/sidecar.py imports
        # these lazily; PyInstaller's static scan won't catch them.
        "secretstorage",
        "cryptography.hazmat.primitives.ciphers",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="RunwaySidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    runtime_tmpdir=None,
    # Keep stderr visible: a tray binary that can't find DBus/X11 should print
    # the error instead of silently exiting on first run.
    console=True,
    disable_windowed_traceback=False,
)
