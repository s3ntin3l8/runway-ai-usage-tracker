# Current-build guard check on the real Claude Code item (#750)

Date: 2026-12-29. Source commit `030279b1`; installed Runway Sidecar 3.3.2
(ad-hoc signed). The renewal and Keychain code of release tag `v3.3.2` is
identical to that commit.
macOS 26.6.2 (25G83), arm64, Claude Code 2.1.358.

**Result: the write guard refuses the existing login, so a renewal cannot pass
on this build.** This is a failed readiness check, not a renewal acceptance.
The user approved only this read-only part. No token was read, nothing was
written to the Keychain, no OAuth request was made and no access policy changed.

## What was run

1. **Sidecar log, no Keychain access.** The retained log starts on 2026-12-25 and
   holds no Claude Keychain keep-alive line and no Claude Keychain block line.
   This is inconclusive: outcomes are logged only when they change, the sidecar
   had started before the oldest retained line, and whether renewal is enabled
   in the local config was not read.
2. **Guard check, metadata only.** A separate process of the installed app ran
   as its own renewal worker (`--runway-keychain-worker`) with macOS interaction
   disabled. It received two requests and no retry: an attribute search for the
   default service and local account, then `check_update` on the item found.

| Observation | Result |
| --- | --- |
| Exactly one matching item | yes |
| Secret returned | no |
| Guard supports the write | **no** |
| New SecurityAgent process (50 ms monitor) | none observed |
| Worker exited afterwards | yes |

The SecurityAgent monitor is a proxy for a dialog, not a dialog counter. The
requests went straight to the worker from a one-off script, so the sidecar's
consent layer and the running sidecar were not exercised. `check_update` returns
only a boolean: the reason for the refusal and the item's partition entries were
not recorded. Raw metadata stayed in memory.

## Why the current design cannot pass

`_partition_write_supported` in `scripts/sidecar_pkg/macos_keychain_store.py`
accepts a protected item only if its partition list is exactly the writer's own
identity. `_renew_item` in `scripts/sidecar_pkg/claude_keychain_renewer.py`
calls the check before it saves an intent, and again before the exchange and the
write.

Since the byte-stable reader was added (`da3e7bdc`), reading and writing use two
ad-hoc identities: `kc_helper` reads the login and the main app writes it. A
silent read needs `kc_helper` in the partition list, while the guard needs the
main app to be the only entry. No protected item can meet both conditions. This
is derived from the code, from Apple's `validatePartition` in
[acls.cpp](https://github.com/apple-oss-distributions/Security/blob/db15acbe6a7f257a859ad9a3bb86097bfe0679d9/securityd/src/acls.cpp)
and from the [synthetic creator/helper controls](claude-keychain-helper-authorization-773.md);
it was not measured on the real item. The guard must stay: a write would
regenerate the partition list for Runway alone and could lock Claude Code out.

## State of the #750 requirements

| Requirement | State |
| --- | --- |
| Real refresh, write-back, expiry advancement | Passed in October on builds without the guard and `kc_helper`. Open and blocked on the current build. |
| Access policy preserved | Open. October comparisons were mixed; no supported write path is known (#773). |
| Packaged tray renewal | Passed in October only; never run with the separate reader. |
| Configured (suffixed) service | Synthetic native cases passed; no real item tested. |
| Interrupted-save recovery | Synthetic native cases passed with one worker identity for reads and writes. |
| Consent across updates | Reads are covered by `kc_helper`; the writer remains open (#767). |

The October successes in
[claude-keychain-tray-acceptance-548.md](claude-keychain-tray-acceptance-548.md)
do not carry over to this build. Another real renewal attempt needs a supported
write design or renewal by Claude Code itself, and separate approval. Keep
#526, #750, #767 and #773 open.

Machine-readable evidence:
[claude-keychain-guard-check-750.json](claude-keychain-guard-check-750.json).
