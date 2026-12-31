# Image remediation

The state of the server image's vulnerability review: what the last recorded
scan of the published image found, and why each Critical/High advisory that
remains does not apply to the Runway runtime. The live exception list is
[`image-exceptions.json`](image-exceptions.json) and is what the release gate
enforces; this document is the narrative behind it, and
[`image-policy.md`](image-policy.md) is the policy. Earlier scans, the Bookworm
baseline and the dated re-reviews are in
[`../evidence/image-remediation-history.md`](../evidence/image-remediation-history.md).

This is not a zero-vulnerability claim. Scanner matches are not proven
exploitability, and each figure belongs to one build scanned against one
scanner database; counts from different scans are not comparable.

## The image

The server image is built from `python:3.12-slim-trixie` (Debian 13) with a
`node:24-trixie-slim` frontend builder, both pinned by digest in the
`Dockerfile`. It runs as the non-root `runway` user (UID 1000), strips
setuid/setgid permissions from `/usr`, sets `LANG=C.UTF-8`, and carries no curl,
pip, setuptools or wheel. The dependency builder stage installs its compiler
unpinned as insurance for an sdist-only dependency; every requirement resolves
to a wheel today. Runtime distro packages remain eligible for security upgrades,
and every candidate is scanned by immutable digest before promotion.

The exception rationales rest on these runtime invariants: no privileged
container, added capability, Docker socket mount or custom user-mount entry; no
arbitrary SQL executor, FTS5 table or uploaded SQLite file; no Kerberos, DTLS
or GnuTLS network service; no runtime package installation. Changing any of them
invalidates the corresponding assessment.

## Recorded scan

### The published Debian 13 image

The scan fixture that the exception document is checked against
(`tests/fixtures/image-exceptions/published-release.json`) records this image.
It is an `edge` index, immutable by digest: the rolling tag moves with every
push, the digest does not.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:6b73e31e28f12628c5b3fe602b787625f94c1ba2f56defe9786eb6603afe16ec` |
| linux/amd64 manifest | `sha256:c4c9c0b1d330c8ed7fda1d4c577d8db28fd01b92c597542d5823769a2ab5969f` |
| linux/arm64 manifest | `sha256:49a30ea8064ac3928757dc7a88df91f42a338293489e3a41769d1735b48cd117` |

The platform rows are the manifests the index points at, which are the ones the
audit scans; they are not the per-platform build outputs recorded in the
`digests-*` artifacts.

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| expired exceptions | 0 | 0 |
| Critical | 2 | 2 |
| High | 65 | 65 |
| Medium | 98 | 98 |
| Low | 13 | 13 |
| Negligible | 55 | 55 |

Scanned at `2026-12-29T05:11:41Z` against the database built
`2026-12-28T06:27:11Z` (CI run 52453561383). Every Critical and High match is
covered by an exact, per-architecture exception, and every exception matches a
finding. A renewal regenerates the fixture with
`python -m scripts.record_image_scan` in the same change (see
[`image-policy.md`](image-policy.md)) and records the new index and architecture
digests here.

## Advisories that remain

All entries share one expiry horizon, `2027-01-27T12:00:00Z`, and are re-reviewed
together; the suite and the daily run start failing seven days earlier. The
scanner reports every row as `wont-fix` except the `perl-base` advisories
CVE-2026-148636, CVE-2026-151128 and CVE-2026-151129 (`not-fixed`), so every
other row blocks if its entry lapses. `wont-fix` means Debian issued no
security update, not that no fix will come: its tracker, read on 2026-12-29,
lists no fixed trixie version for any row, but plans the util-linux and `acl`
fixes for a point release and the OpenSSL one for the next security update.
Pick those up with a distro refresh and drop the entries when they land.
Nothing here is claimed patched; each decision is time-limited.

| Advisory | Packages | Why the runtime is not exposed |
| --- | --- | --- |
| CVE-2025-69720 | `libncursesw6`, `libtinfo6`, `ncurses-base`, `ncurses-bin` | The flaw is in the `infocmp` CLI parser, which Runway never invokes. |
| CVE-2026-102010, CVE-2026-95619 | `gcc-14-base`, `libgcc-s1`, `libstdc++6` | libstdc++ `priority_queue` erase_if and aligned `operator new`; the server has no C++ input path and does not load the C++ runtime. |
| CVE-2026-119373, CVE-2026-119374 | `libsqlite3-0` | Need an FTS5 table. Runway defines none, runs no `MATCH` query and opens no SQLite file but its own. |
| CVE-2026-119379 | `libsqlite3-0` | Needs `sqlite3changeset_apply()` from the session extension, which Python's `sqlite3` does not expose. |
| CVE-2026-154739, CVE-2026-154740 | `libsqlite3-0` | FTS5 heap overflows (a NEAR query on a `pgsz=65536` table; a prefix `MATCH` on a malformed index; Debian trixie: no-dsa, no fix). Runway defines no FTS5 table, runs no `MATCH` query and opens no SQLite file but its own. |
| CVE-2026-159452 | `libsqlite3-0` | FTS5 heap overflow (a column-filtered `MATCH` on a malformed index; Debian trixie: no-dsa, no fix). Runway defines no FTS5 table, runs no `MATCH` query and opens no SQLite file but its own. |
| CVE-2026-120664 | `libssl3t64`, `openssl`, `openssl-provider-legacy` | DoS in RFC 3779 path validation, only when a verify callback accepts errors (Debian trixie: postponed). Python's `ssl` exposes no verify callback. |
| CVE-2026-72896 | `libssl3t64`, `openssl`, `openssl-provider-legacy` | Provider CCM implementations truncate the nonce when an application changes IV length, tag length or L after key installation (Debian trixie: postponed). OpenSSL's TLS path sets those parameters before key installation and cannot reach it, and Runway's server encrypts only with Fernet over Python `ssl`. (Candidate entry: in the newest audit, not in the recorded scan; #1647.) |
| CVE-2026-119586 | `libsqlite3-0` | The flaw is in the `.recover` command of the `sqlite3` shell; the image ships the library but no shell binary. |
| CVE-2026-146837 | `libc6`, `libc-bin` | `catopen()` loading a message catalog from a `LANG` entry containing `/` or `..`; Runway calls no C message-catalog API, and the image fixes `LANG=C.UTF-8` in a deployment-controlled environment with no SSH or `AcceptEnv`. |
| CVE-2026-146838 | `libc6`, `libc-bin` | `MB_CUR_MAX` wrong for the CP1255 character set, used only by the `yi_US` locale; the image installs no locale beyond `C.UTF-8`. |
| CVE-2026-54369, CVE-2026-54370 | `libacl1` | Need a privileged caller using libacl on attacker-controlled paths; Runway runs as UID 1000 and invokes no ACL tools. |
| CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 | util-linux family: `bsdutils`, `libblkid1`, `liblastlog2-2`, `libmount1`, `libsmartcols1`, `libuuid1`, `login`, `mount`, `util-linux` | Need privileged `mount`/`nsenter` operations on attacker-controlled filesystem or namespace state; Runway has no such path, runs as UID 1000 without setuid binaries, and privileged containers or a Docker socket mount are outside the exception. |
| CVE-2026-82560, CVE-2026-9538 | `perl-base` | Perl `Pod::Text` and `Archive::Tar`, which `perl-base` does not contain; the server executes no Perl. |
| CVE-2026-148636 | `perl-base` | The flaw is in the `CPAN::Meta::YAML` module, which `perl-base` does not contain; the server executes no Perl. |
| CVE-2026-151128, CVE-2026-151129 | `perl-base` | Both flaws are in the `Module::Load` module, which `perl-base` does not contain; the server executes no Perl. |

Debian 13 folded the separate `login` source package and the `lastlog` library
into util-linux, so `login` and `liblastlog2-2` belong to that family.

Advisories whose packages are fixed in trixie or absent from the slim runtime
have no exception: an exception for a fixed or absent package is a false record,
and the document is checked for equality with the scan, so an entry without a
finding fails the unit suite. The applicability reasoning for those, and the
Bookworm decisions they replaced, are in the history record.

## Verification

Publishing signs the audited index with the shared Docker publishing workflow's
identity; the commands are in [`../SECURITY.md`](../SECURITY.md). The retained
`release-image-audit-<image-slug>` artifact holds the raw SBOMs, package
inventories and unfiltered scanner reports for both architectures.
