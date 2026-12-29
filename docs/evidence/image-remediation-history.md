# Image remediation history

A point-in-time record, moved out of [`../security/image-remediation.md`](../security/image-remediation.md):
the Debian 12 (Bookworm) baseline and its decisions, the util-linux reviews, the
move to Debian 13 and the dated re-recordings of the exception fixture. The
Bookworm tables below describe a superseded image; for the current state read
the live document and [`../security/image-exceptions.json`](../security/image-exceptions.json).
Issue and run references are kept as they were recorded.

Baseline: image index `sha256:fd1e442ff3cb8e505ee0a35bf409c4b4d2aac1092ef5cc0efaed5f47b0e46f40`.

The original scan reported 477 matches per architecture (28 Critical, 147 High); 144 reported fixes. Python 3.12.13 and both copies of pip 25.0.1 are replaced/removed. The candidate uses Python 3.12.15, a refreshed Debian Bookworm runtime, no curl, no pip/setuptools/wheel, and no inherited setuid/setgid permissions.

> **The baseline image above was the Debian 12 (Bookworm) build.** The server
> image moved to **Debian 13 (trixie)** on 2026-10-23 (#855), which re-reviewed
> the exception set against the new base. `Dockerfile` now pins
> `python:3.12-slim-trixie` and `node:24-trixie-slim` by digest. The
> applicability decisions below were re-reviewed in that change; read them
> against the **current** image, not against the historical Bookworm one.

Critical/High applicability decisions below must be reviewed with the exact-version, per-architecture exception entries. This is not a zero-vulnerability claim. Authoritative Debian tracker data was fetched on 2026-10-10; scanner database identity and all raw reports are retained in audit artifacts.

| Advisory | Runtime applicability decision |
| --- | --- |
| [CVE-2025-13151](https://security-tracker.debian.org/tracker/CVE-2025-13151) | The affected GnuTLS/libtasn1 certificate/ASN.1 parsing path is not used by the Runway server. HTTPS uses Python ssl/OpenSSL and cryptography; GnuTLS/libtasn1 are inherited apt dependencies, not runtime network handlers. Runtime package installation is outside this exception. |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | Affected component is the infocmp CLI parser, not terminal rendering generally. Runway is a Python HTTP server and does not invoke infocmp on local or remote inputs. |
| [CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458) | Requires arbitrary attacker-controlled SQL with a very large ORDER BY expression list. Runway executes application-defined queries with bound values and exposes no arbitrary SQL executor; its own database is the only accepted SQLite file. |
| [CVE-2026-102010](https://security-tracker.debian.org/tracker/CVE-2026-102010) | Affected component is libstdc++ binary-heap priority_queue erase_if. Runway has no C++ priority-queue input path and the inherited C++ runtime is not loaded by the server import smoke test. |
| [CVE-2026-107778](https://security-tracker.debian.org/tracker/CVE-2026-107778) | Requires a Kerberos GSS-API acceptor processing forwarded KRB-CRED arrays. Runway consumes forward-auth HTTP headers; it implements no Kerberos/GSS acceptor and does not load these libraries for server authentication. |
| [CVE-2026-11822](https://security-tracker.debian.org/tracker/CVE-2026-11822) | Requires attacker-supplied malformed SQLite FTS5 pages and execution of an FTS5 MATCH query. Runway creates its own database, has no SQLite upload/import endpoint, and defines no FTS5 tables or MATCH queries. |
| [CVE-2026-11824](https://security-tracker.debian.org/tracker/CVE-2026-11824) | Requires attacker-supplied malformed SQLite FTS5 pages and execution of an FTS5 MATCH query. Runway creates its own database, has no SQLite upload/import endpoint, and defines no FTS5 tables or MATCH queries. |
| [CVE-2026-19499](https://security-tracker.debian.org/tracker/CVE-2026-19499) | Advisory affects glibc 2.38 through 2.44 strfmon width-padding paths; this image carries glibc 2.36 and Runway does not call strfmon or accept native monetary formats. |
| [CVE-2026-41992](https://security-tracker.debian.org/tracker/CVE-2026-41992) | Requires invoking GNU gzip -d on crafted LZW then LZH files in one process. Runway does not invoke the gzip executable; HTTP compression uses Python zlib. |
| [CVE-2026-5435](https://security-tracker.debian.org/tracker/CVE-2026-5435) | Requires deprecated DNS record printing APIs ns_printrrf/ns_printrr/fp_nquery. Runway resolves hosts through socket APIs and does not print attacker-controlled DNS records through these functions. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | Requires a privileged caller using libacl pathname functions on attacker-controlled paths. Runway runs as UID 1000 and invokes no libacl/setfacl/getfacl/chacl operations; inherited setuid/setgid permissions are removed. |
| [CVE-2026-54370](https://security-tracker.debian.org/tracker/CVE-2026-54370) | Requires privileged setfacl/chacl/libacl operations racing attacker-controlled paths. Runway runs as UID 1000, invokes none of these tools/APIs, and inherited setuid/setgid permissions are removed. |
| [CVE-2026-5450](https://security-tracker.debian.org/tracker/CVE-2026-5450) | Requires scanf %mc with an explicit width above 1024. Runway processes network inputs in Python/Pydantic and does not pass attacker-controlled native scanf formats to libc. |
| [CVE-2026-5928](https://security-tracker.debian.org/tracker/CVE-2026-5928) | Requires native wide FILE streams and ungetwc with overlapping multibyte encodings. Runway uses Python byte/Unicode I/O, not native wide-character pushback. |
| [CVE-2026-67693](https://security-tracker.debian.org/tracker/CVE-2026-67693) | The affected GnuTLS/libtasn1 certificate/ASN.1 parsing path is not used by the Runway server. HTTPS uses Python ssl/OpenSSL and cryptography; GnuTLS/libtasn1 are inherited apt dependencies, not runtime network handlers. Runtime package installation is outside this exception. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. |
| [CVE-2026-82560](https://security-tracker.debian.org/tracker/CVE-2026-82560) | Requires Perl Pod::Text formatting untrusted POD. The Runway server does not execute Perl or render POD documents; this inherited distro tooling is outside the server input path. |
| [CVE-2026-84782](https://security-tracker.debian.org/tracker/CVE-2026-84782) | Affected path is OpenSSL DTLS retransmission. Runway serves and collects HTTP(S) using TLS-over-TCP; Python ssl does not provide a DTLS endpoint, and Runway has no DTLS code. |
| [CVE-2026-85091](https://security-tracker.debian.org/tracker/CVE-2026-85091) | Requires native gzwrite/gzprintf after nonblocking write stalls. Runway uses Python zlib compression/decompression and does not call native gz-file formatted output APIs. |
| [CVE-2026-88647](https://security-tracker.debian.org/tracker/CVE-2026-88647) | GnuTLS hostname verification/Common Name fallback is not used by Runway HTTP clients, which use Python ssl/OpenSSL. Runtime package installation or adding GnuTLS-based clients invalidates this assessment; the installed library is not claimed patched. |
| [CVE-2026-95184](https://security-tracker.debian.org/tracker/CVE-2026-95184) | The affected GnuTLS/libtasn1 certificate/ASN.1 parsing path is not used by the Runway server. HTTPS uses Python ssl/OpenSSL and cryptography; GnuTLS/libtasn1 are inherited apt dependencies, not runtime network handlers. Runtime package installation is outside this exception. |
| [CVE-2026-95209](https://security-tracker.debian.org/tracker/CVE-2026-95209) | The affected GnuTLS/libtasn1 certificate/ASN.1 parsing path is not used by the Runway server. HTTPS uses Python ssl/OpenSSL and cryptography; GnuTLS/libtasn1 are inherited apt dependencies, not runtime network handlers. Runtime package installation is outside this exception. |
| [CVE-2026-95210](https://security-tracker.debian.org/tracker/CVE-2026-95210) | The affected GnuTLS/libtasn1 certificate/ASN.1 parsing path is not used by the Runway server. HTTPS uses Python ssl/OpenSSL and cryptography; GnuTLS/libtasn1 are inherited apt dependencies, not runtime network handlers. Runtime package installation is outside this exception. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Requires Perl Archive::Tar parsing untrusted tar headers. Runway does not execute Perl or use Perl archive modules; its sidecar update extraction is outside the server image. |
| [CVE-2026-95619](https://security-tracker.debian.org/tracker/CVE-2026-95619) | Affected path is libstdc++ aligned operator new with large inputs. Runway is Python/Rust/C and has no C++ aligned-allocation interface processing user input; the inherited C++ runtime is not loaded by the server import smoke test. |

## Validation and closure

Before closure, attach the original and replacement audit artifacts, record both replacement architecture digests and image index digest, and confirm public promotion passed the gate. Keep #602 open until the replacement image has actually been published; a source PR alone does not replace released bytes.

> **The table above is a snapshot of one scan, not the live exception set.**
> The live list is [`image-exceptions.json`](../security/image-exceptions.json) —
> and it is what the release gate actually enforces. The advisories recorded
> here that are *not* in that file were either fixed by a base-image refresh or
> re-classified as not applicable. Read the two together: this document is the
> **narrative**, the JSON is the **policy**.

Evidence collected during implementation includes source searches for FTS/MATCH/arbitrary SQL, native scanf/wide I/O, GSSAPI, GnuTLS, DTLS and subprocess usage, and a non-root candidate import/runtime-library inventory. The standard server smoke check must start with isolated data and exercise `/api/v1/system/health`. Full tests remain required to verify application behavior after the base refresh.

The dependency builder stage installs its compiler unpinned, as insurance for a
dependency that ships an sdist rather than a wheel: every requirement resolves
to a wheel on both shipped platforms today, so the stage compiles nothing. The
sqlite3 headers it used to install alongside the compiler were dead weight, since
nothing in `requirements.txt` compiles against libsqlite3. The builder resolves
the live Debian archive rather than a frozen snapshot, so an exact pin stops
resolving the next time Debian removes a superseded point release from the
archive, and the image build fails until the pin is re-pinned. The compiler
stays in the dependency builder stage; pip, setuptools and wheel are
removed there before copying the venv. The final stage separately
removes the base interpreter's packaging tools. Runtime distro packages remain
eligible for security upgrades; every resulting candidate is scanned by immutable
digest before promotion. If signing fails, publishing remains failed and operators
must re-run the complete build/audit/sign path; audit tags remain as diagnostic
references and are not public release tags.

## Published beta.8 replacement

Release source: `4c784e73d59b753be209aef8b6765c91787603cd`.
[Release Please run 38128962870](https://github.com/s3ntin3l8/runway-ai-usage-tracker/actions/runs/38128962870)
passed native builds, the two-architecture audit, candidate signing and promotion
of exactly the audited index to `3.0.0-beta.8` and `beta`.

| Reference | Digest |
| --- | --- |
| Published index | `sha256:e0699f280795b0b39ff617be3d4bbc2dc7852e24e783072d1b8c7ed6bd8724b6` |
| linux/amd64 | `sha256:8c556a77ae050c106e731d908eb2e2f9856dcdbe07885c43d2c101226a264332` |
| linux/arm64 | `sha256:552474695c26a06e841aab151ced9936aa75fcf0947e37f3538df778f86033c4` |

The retained `release-image-audit` artifact reports 279 matches per architecture:
5 Critical, 66 High, 93 Medium, 17 Low, 81 Negligible, 17 Unknown. All 71
Critical/High matches have exact reviewed exceptions; neither architecture has a
blocked match or Python finding. The database was built at
`2026-10-11T06:30:42Z`, source compressed archive checksum
`a1e7eb21958172e46e2bb6db02e72d68eb4efd4b17d0c43fba5e56ae73d0a196`.

The original baseline retained 477 matches per architecture, including 175
Critical/High and 12 Python findings. The earlier controlled before/after scans
used the same database; the published replacement above uses a fresh database and
includes the newly reported CVE-2026-88647. These counts are scanner matches, not
a claim of zero vulnerabilities. See [release acceptance](../security/physical-validation.md#release-acceptance)
for captured sidecar validation and the evidence required for issue closure.

Independent verification of the public index passed with Cosign 3.1.3, container
`ghcr.io/sigstore/cosign/cosign@sha256:9e5c2f2edc34351160407ca3416c61855bdf9403c3c5936e0f0be7fc261611b8`,
requiring certificate identity
`https://github.com/s3ntin3l8/runway-ai-usage-tracker/.github/workflows/docker-publish.yml@refs/heads/main`
and issuer `https://token.actions.githubusercontent.com`. Certificate chain,
transparency evidence and index digest claims were checked. A separate registry
inspection confirmed the public versioned tag matches the index above.

**Signing identity after the shared-workflow migration.** Images published from
the move to the shared `docker-publish.yml` onward are signed by that workflow, so
their certificate identity is
`https://github.com/s3ntin3l8/.github/.github/workflows/docker-publish.yml@refs/heads/main`
(the same issuer, `https://token.actions.githubusercontent.com`). Images signed
before it carry the identity above, so verifying an older tag needs the old one.
The audit evidence of those later releases is the `release-image-audit-<image-slug>`
artifact (`release-image-audit-s3ntin3l8-runway`), not `release-image-audit`;
the passages above describe earlier runs and keep the name they had.

## Util-linux applicability review, 2026-10-15

[Issue #640](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/640)
tracks two new High advisories blocking both candidate architectures in
[run 38774514983](https://github.com/s3ntin3l8/runway-ai-usage-tracker/actions/runs/38774514983).
The original unfiltered reports and policy decisions remain in the
`image-security-amd64` and `image-security-arm64` artifacts. Each has 16 blocked
matches across eight util-linux binary packages, with no Python findings.

Debian Bookworm's installed `2.38.1-5+deb12u3` remains vulnerable; `bsdutils`
includes epoch `1:`. The Debian tracker lists fixes in newer distribution
versions, not a Bookworm update at review time. These exact package/version and
architecture assessments expire after seven days, on 2026-10-22; #640 remains
open to reassess the upstream fix and applicability before expiry.

| Advisory | Runtime applicability decision |
| --- | --- |
| [CVE-2026-53613](https://security-tracker.debian.org/tracker/CVE-2026-53613), [upstream](https://github.com/util-linux/util-linux/security/advisories/GHSA-8gj5-72r3-428g) | Exploitation needs a privileged mount path and a user/users fstab entry whose target has an attacker-writable ancestor. The Dockerfile runs as UID 1000 and removes inherited setuid/setgid permissions; the server invokes no mount/libmount operations. Privileged containers, additional capabilities, a host Docker socket, or custom user-mount fstab entries invalidate this assessment. |
| [CVE-2026-53615](https://security-tracker.debian.org/tracker/CVE-2026-53615), [upstream](https://github.com/util-linux/util-linux/security/advisories/GHSA-h4rw-gv36-wmp5) | The affected path probes crafted DOS extended partitions through libblkid. The server accepts usage/configuration data and has no blkid/libblkid calls, disk-image upload/probing, block-device input, or downstream partition consumer. Adding those operations invalidates this assessment. |

Source inspection covered `app/`, its direct requirements, the Dockerfile and
the supplied Compose configuration. Static SPA mounting is an HTTP route, not a
filesystem mount. The exceptions do not assert these packages are patched or
cover deployments with different privileges or input paths. The existing
High/Critical gate, 48-hour database limit, unfiltered report retention and
per-version/per-architecture matching remain in force.

An isolated local amd64 candidate built from source `66bd9a52` passed the server
import check with no network, a read-only root and temporary configuration under
`/tmp`. Its inventory showed UID 1000, no active fstab entries, no inherited
setuid/setgid files, and no loaded libmount/libblkid libraries. Installed util-linux
and library versions matched the scanned versions above. This is an amd64
runtime observation; fresh CI scans independently check both architectures.
Re-evaluating both retained unfiltered reports with the proposed exceptions
accepted exactly the 16 new matches per architecture; changing one affected
package to an unreviewed version remained blocked.

## Util-linux applicability review, 2026-10-22

[Issue #799](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/799)
records that the 32 `util-linux` exceptions above lapsed at
`2026-10-22T17:14:08Z` and took every image build with them: the loader
rejected the whole document on the first expired entry, so the 142 entries that
were still valid never got to apply.

The Debian tracker was re-read on 2026-10-22 for both advisories. Bookworm ships
`2.38.1-5+deb12u3` and remains vulnerable; so does bookworm-security at
`2.38.1-5+deb12u1`. The upstream fix ships in trixie at `2.41.5-0+deb13u1` and in
sid/forky at `2.42.4-1`. There is no fixed Bookworm point release, so the
runtime version in the image cannot be moved forward by an upgrade, and the
exception is still required: the affected packages are still present and the
advisories are still reported as High and not-fixed.

The exposure rationale was re-checked against the current tree. The server
still invokes no `mount`, `libmount`, `losetup`, `blkid` or `fstab` path — the
only `mount` call in `app/` is FastAPI's HTTP route for static assets — and
still has no file-upload, disk-image or block-device input path. The Dockerfile
still runs as UID 1000 and strips inherited setuid/setgid permissions from
`/usr`, and neither compose file gives the `runway` service a privileged
container, an added capability or a host Docker socket.

The 32 entries were therefore renewed with a fresh review time and the same
`2026-11-08T12:00:00Z` expiry the rest of the document already carries, so the
whole exception document now has one horizon and one renewal cycle. The loader
was changed at the same time: an expired entry now applies to nothing and only
blocks the finding it covered, naming the advisory and the expiry date, instead
of invalidating every other entry with it. A malformed document still fails the
whole audit. The repository test suite now fails when an entry is within seven
days of expiry, and the daily `Image Security` run carries the same check, so
the next renewal is a scheduled task rather than a build outage even when no
pull request is open. The exception document is in both image-security path
filters, so a renewal is scanned like any other change to the policy.

## Debian 13 (trixie) base, 2026-10-23

[Issue #805](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/805) moves the server image off Debian Bookworm. Bookworm ships `util-linux 2.38.1-5+deb12u3` and has no fixed point release for the advisories that affect it, so `apt-get upgrade -y` cannot move the runtime off the vulnerable version and the exception would have been renewed indefinitely on a 30-day cycle. Debian 13 (trixie) ships the fixed `2.41.5-0+deb13u1`.

| Reference | Digest |
| --- | --- |
| `python:3.12-slim-trixie` (builder and runtime) | `sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159` |
| `node:24-trixie-slim` (frontend builder) | `sha256:43b9ba1142b8dcf33fa8f922ca1be85714adc444e0586c7cf7726daaeabc1bea` |

Both digests were re-resolved against the registry when this change was authored, and both carry the same toolchain as the Bookworm bases they replace: Python 3.12.16 (3.12.15 when first authored; see the 2026-10-30 note) and Node 24.22.1 (npm 11.19, which `webapp/package.json`'s `devEngines` requires and which preserves the lockfile's `libc` metadata). The Python version stays 3.12: the repository's floor is `>=3.12`, CI runs 3.12 and ruff targets `py312`.

**2026-10-30:** the `python:3.12-slim-trixie` digest moved from the 3.12.15 build to 3.12.16, which fixes CVE-2026-115557 (Critical, CPython; fixed in 3.12.16) — the only finding blocking the image-security policy. The row above carries the current digest; the 3.12.15 figure in the paragraph above is the original 2026-10-23 state.

### What Debian 13 renamed, and why one exception key changed name

Debian 13's 64-bit `time_t` transition renamed the packages that carry a `time_t`
in their ABI, and moved the compiler that provides libc's runtime support:

| Bookworm | Trixie | In the trixie image? |
| --- | --- | --- |
| `libgnutls30` | `libgnutls30t64` | no |
| `libssl3` | `libssl3t64` | yes — `3.5.7-1~deb13u3` |
| `gcc-12-base` | `gcc-14-base` | yes — `14.2.0-19` |

The exception key is the scanner's package name, so a renamed package needs a
renamed entry. `gcc-14-base` is the one that changes an existing entry:
Bookworm's `libgcc-s1` came from gcc-12 and depended on
`gcc-12-base (= 12.2.0-14+deb12u1)`, and trixie's comes from gcc-14 and depends
on `gcc-14-base (= 14.2.0-19)`. The CVE-2026-102010 and CVE-2026-95619 entries
therefore carry `gcc-14-base` where the Bookworm document carried
`gcc-12-base`.

`libssl3t64` is in the image too, but it needs no entry: trixie ships it at
`3.5.7-1~deb13u3`, and that is the version that fixes CVE-2026-84782, so the
advisory no longer applies (see the fixed-advisory table below). Among the
renamed packages only GnuTLS left the image entirely — Debian 13's slim runtime
does not carry `libgnutls30t64` — so the five GnuTLS advisories went with it.

### The candidate scan

The per-architecture candidate scans are the record. The amd64 and arm64 candidates were built from this change and scanned with the same digest-pinned Syft and Grype the release path uses:

| Field | Value |
| --- | --- |
| Syft | `anchore/syft@sha256:3eb5379ba7b409c3f4069b686110527af0c47df993fa5c10d13e7cf34f49b1aa` |
| Grype | `anchore/grype@sha256:e4a44ef45d285b829ce6efe2642980329661bd2d18eab5fc539138d4adaebbbe` |
| Database | built `2026-10-23T06:30:15Z`, status `active` |
| Database checksum | `sha256:6e78c0f757fe96976b37b138e54e83fd75f2ad1f6c5feae2ecb008cefa8fcc0f` |
| Matches per architecture | 166 |
| Severity per architecture | 55 High, 10 Low, 54 Medium, 47 Negligible |
| Critical/High | none Critical; 55 High, each covered by an exact reviewed exception |

Each figure in this document belongs to a specific build against a specific
scanner database, and they are not comparable across builds. The *Published
beta.8 replacement* section above records 279 matches per architecture from the
beta.8 audit, whose database was built `2026-10-11T06:30:42Z`. The published
leg dispatched on `main` after #852 merged — run 39989382509 — audited the
published `edge` image and the newest versioned release, `3.0.0-beta.12`,
against the database built `2026-10-23T06:30:15Z` and reported 283 matches per
architecture with 3 Critical and 79 High, every one of them covered by a
reviewed exception. The trixie candidate in this section was audited against
that same `2026-10-23T06:30:15Z` database and reports 166, with no Critical
finding at all.

### The published baseline this replaces

`3.0.0-beta.12` is the published image the trixie base replaces. Release Please
run 39973988700 built, audited, signed and promoted it; the retained
`release-image-audit` artifact reports the same figures as the published leg
above, against the same database, for the same index:

| Reference | Digest |
| --- | --- |
| Published index | `sha256:8c80658517230894fa688884635cea163cb93003fc2bfd2bb2fd5b860332ffbc` |
| linux/amd64 manifest, as published and audited | `sha256:d7dca295e16ae42dd50d23b80c82b5cb9bc3cb6f46c1ad6055624f3819efb43d` |
| linux/arm64 manifest, as published and audited | `sha256:a0708e1998c4bc4017f4533081b2d0bfbcbe2043cbbc0a51eed3c21fc36e370a` |

The index is what the published tag resolves to; the platform rows are the
manifests that index points at, and the ones the audit scanned. They are not the
digests the `digests-*` artifacts record.

The `digests-*` artifacts carry `steps.build.outputs.digest` from the
per-architecture build, and buildx pushes each platform as its own index — the
image manifest plus its provenance attestation — so that digest is the
per-platform index's. `docker buildx imagetools create` then assembles the
multi-architecture index from those per-platform indexes, and the published
index references the inner image manifests, which are the digests in the rows
above. A manifest's digest is the hash of its own bytes; being referenced by an
index does not change it.

Those per-platform build outputs are not quoted here and not recorded in the
scan fixture: they change with every build, so they are not a record of what
was published. The index and the two platform manifests are.

### The published Debian 13 image (as first recorded)

`v3.0.0-beta.13` is the published Debian 13 image. It was built from the
release tag, audited for both architectures, signed and promoted by the
release path; the retained `release-image-audit` artifact is the record.

| Reference | Digest |
| --- | --- |
| Published index | `sha256:64fe0f2d562ba8d7a5d672f48b9c2d1fdbe0354b7417601bbc12c57df867a518` |
| linux/amd64 manifest, as published and audited | `sha256:dc93d4d4c8930e586b28f0509d59fb5d440c3adbe11dcce9cd75303fc20cc5c5` |
| linux/arm64 manifest, as published and audited | `sha256:06fa29acf76312cf32672ddbc6873279bf6289222110fd7b7218ab1362aa7fe2` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| accepted exceptions | 55 | 55 |
| expired exceptions | 0 | 0 |
| Critical | 0 | 0 |
| High | 55 | 55 |
| Medium | 54 | 54 |
| Low | 10 | 10 |
| Negligible | 47 | 47 |

Scanned at `2026-10-23T21:01:55Z` against the database built
`2026-10-23T06:30:15Z`, with the same scanners the candidate scan used:
`anchore/syft@sha256:3eb5379ba7b409c3f4069b686110527af0c47df993fa5c10d13e7cf34f49b1aa`
and `anchore/grype@sha256:e4a44ef45d285b829ce6efe2642980329661bd2d18eab5fc539138d4adaebbbe`.

The `digests-*` artifacts record the per-platform build output rather than the
published manifests. The two digest families, and why they differ, are
explained under *The published baseline this replaces* above.

The fixture was first anchored to the versioned release rather than the rolling
`edge` tag, on purpose: `edge` is rebuilt from `main` on every push, so the tag
moves with every unrelated change and cannot be the record the exception
document is anchored to, while a versioned tag is immutable. Against the
2026-10-23 database the `edge` build of the same base reported the same 166
matches, the same 55 High and no Critical, so the document described both. That
equivalence no longer holds, which is why the fixture moved (next subsection).

#### Re-recorded 2026-10-31 for CVE-2026-84243

The scan fixture is now anchored to an immutable `edge` index digest, not to
`v3.0.0-beta.13`. A digest is as immutable as a versioned tag, so the rule above
about the moving tag still holds. The reason for the move is not the tag: a new
advisory, CVE-2026-84243 (glibc `gettext`, High, unfixed in Debian trixie),
needed four new entries, and the fixture has to describe an image that carries
exactly the findings the document waives. Re-scanning `v3.0.0-beta.13` against
today's database also reports a Critical, CVE-2026-115557 in the bundled
Python `3.12.15`. The Python in the current base image (`3.12.16`) is not
affected, so the Critical is fixed in this image and an exception for it would be a false
record.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:567f8c081adeaa83bafa63d20780e6dcd123b2b5e1ef7a75c7a6bff0cd325eff` |
| linux/amd64 manifest | `sha256:4cd69b47bb4d9f25cf43de5a3533a7bed814f9780144923e4518c58214a6d947` |
| linux/arm64 manifest | `sha256:36ebf0d134fbde265be8047a79df4c62e624038a20c2a9373bc91c1e40a305e8` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| accepted exceptions | 57 | 57 |
| expired exceptions | 0 | 0 |
| Critical | 0 | 0 |
| High | 57 | 57 |
| Medium | 53 | 53 |
| Low | 11 | 11 |
| Negligible | 47 | 47 |

Scanned at `2026-10-31T12:13:15Z` against the database built
`2026-10-31T06:18:17Z`, with the same scanners as above. The four new entries
(`libc6` and `libc-bin`, both architectures) carry the document's single
expiry horizon, `2026-11-21T12:00:00Z`, and track
[issue #1130](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1130).
The published `v3.0.0-beta.15` release keeps failing the daily release scan on
the Python Critical until the next release is cut from this base
([issue #1131](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1131)).

#### Re-recorded 2026-11-02 for CVE-2026-119373, CVE-2026-119374 and CVE-2026-119379

Three new advisories against `libsqlite3-0` `3.46.1-7+deb13u2` (SQLite before
`3.54.0`, High, unfixed in Debian trixie and sid) needed six new entries, so the
fixture moved to a newer immutable `edge` index digest. The same applicability
argument covers all three, and none of them is reachable from the server:

- CVE-2026-119373 and CVE-2026-119374 need an FTS5 table. The server defines no
  FTS5 tables, runs no `MATCH` query and opens no SQLite file but its own.
- CVE-2026-119379 needs `sqlite3changeset_apply()` from the session extension,
  which Python's `sqlite3` module does not expose and the server never calls.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:8f228ae4f4286316f916b34fef663e95adb1c42e96420da0a9e9c5c73fb58c4f` |
| linux/amd64 manifest | `sha256:70e27a1a60cedf0de8b145a1105a989ad6057865ec5c692022d8af72bd45eaaa` |
| linux/arm64 manifest | `sha256:7a090729a7c07f3add1dfc0bed859cb8f8ee721caf8f10b7b3cb2ab569e7da0f` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| accepted exceptions | 60 | 60 |
| expired exceptions | 0 | 0 |
| Critical | 0 | 0 |
| High | 60 | 60 |
| Medium | 68 | 68 |
| Low | 12 | 12 |
| Negligible | 47 | 47 |

Scanned at `2026-11-02T16:12:36Z` against the database built
`2026-11-02T06:26:52Z`, with the same scanners as above. The six new entries
carry the document's single expiry horizon, `2026-11-21T12:00:00Z`, and track
[issue #1164](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1164).
This re-record also changes the recorded fix state of CVE-2026-84243 (`libc6`,
`libc-bin`, both architectures) from `not-fixed` to `wont-fix`: Debian now marks
it as one it will not fix, where the 2026-10-31 subsection above still calls it
unfixed. Exception matching ignores fix state, so nothing changes for the
document, but a `wont-fix` finding never clears on its own. Its four entries
(tracked in [issue #1130](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1130))
therefore need a re-review at every horizon renewal until the base image
carries a glibc without the flaw.

Building SQLite `3.54.x` from source in the image would remove the findings
outright; it was not done here because the image would then own SQLite patching.

#### Renewed 2026-11-06 for the 2026-12-06 horizon, and CVE-2026-76844

The whole document was re-reviewed and moved to one new horizon,
`2026-12-06T12:00:00Z`, with `reviewed_at` `2026-11-06T12:00:00Z`. The fixture
moved to the `edge` index built from `main` after the unfixed-Debian gate
(#1220) landed.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:3a6ff61a7bdcaa67d267692ec1d0af2d370fd6b19e57edae0b78afde4f187b77` |
| linux/amd64 manifest | `sha256:d0468026d177a4b1db0ec0f3eb7e4c6b344b46530aa7b480582e157325f85bff` |
| linux/arm64 manifest | `sha256:4e375b64126b62673355ed78e0328c632690e456a283c1f40ce6453cf584d7e5` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| expired exceptions | 0 | 0 |
| High | 61 | 61 |
| Medium | 69 | 69 |
| Low | 12 | 12 |
| Negligible | 47 | 47 |

Scanned at `2026-11-06T22:05:14Z` against the database built
`2026-11-06T06:21:59Z`. Against the previous fixture the scan adds one
advisory and drops none, and changes one fix state: CVE-2026-119373,
CVE-2026-119374 and CVE-2026-119379 (`libsqlite3-0`) moved from `not-fixed` to
`wont-fix`, as CVE-2026-84243 did on 2026-11-02. Exception matching ignores fix
state, so the document is unchanged, but the gate records only `not-fixed`
Debian findings without failing. These six entries (three advisories, two
architectures) now block if they ever lapse, so they need a real review at every
renewal, the same as the glibc ones below.

- CVE-2026-76844 (`zlib1g` `1:1.3.dfsg+really1.3.1-1+b1`, High, `not-fixed` in
  trixie, fixed in sid) is a heap overflow in native `gz_write()`. It is the same
  `gz*` write path as CVE-2026-85091, with the same argument: the server uses
  Python's `zlib` compression and decompression and calls no native gz-file
  write API (`app/` imports neither `gzip` nor `ctypes`; its `GZipMiddleware`
  compresses through Python's `zlib`, not the native `gz*` file API). Two entries, one per
  architecture. The gate would have recorded it as an unfixed Debian finding
  without an entry; it has one anyway, because the document and the scan are
  checked for equality and every other `zlib1g` advisory carries one.
- CVE-2026-84243 (`libc6`, `libc-bin`) is still `wont-fix`: Debian's tracker
  lists trixie as `no-dsa (Minor issue)` and no glibc fix exists in any release.
  A `wont-fix` finding blocks by design, because it is a vendor decision that
  needs an applicability review, and this renewal is that review. The four
  entries (issue #1130) stay; they clear only if a point release ships a fixed
  glibc.

Exposure was re-checked rather than carried over: the Dockerfile still runs as
`runway`, still strips setuid/setgid from `/usr` and still sets
`LANG=C.UTF-8`; the `runway` service in both compose files has no privileged
mode, added capability or Docker socket (the socket mount in
`docker-compose.traefik.yml` belongs to the `traefik` service).

#### Renewed 2026-11-29 for the 2026-12-29 horizon

The whole document (232 entries) was re-reviewed and moved to one new horizon,
`2026-12-29T12:00:00Z`, with `reviewed_at` `2026-11-29T12:00:00Z`; the
seven-day tripwire for the 2026-12-06 horizon had started failing the suite.
The fixture moved from the `edge` index recorded with the OpenSSL exceptions
(#1422, `sha256:fd221c23be7779bb4fc78bad85c2db26be373774f2c33a60fe5e501cee1c9dda`)
to the `edge` index built from `main` on 2026-11-29.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:3b25d522d8a94504c443f6f58cb6ad4072d35360b6317d5cb9e6bda1c2b4799d` |
| linux/amd64 manifest | `sha256:540fd64a582d230d31c4062437515b0604f0687a2045351b9652aff94ea212d0` |
| linux/arm64 manifest | `sha256:497e67e9f1bc98ac369e59a337a3f57faf8afdc2cb8b1571cfe9de117c367535` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| expired exceptions | 0 | 0 |
| High | 87 | 87 |
| Medium | 93 | 93 |
| Low | 18 | 18 |
| Negligible | 55 | 55 |
| Unknown | 7 | 7 |

Scanned at `2026-11-29T10:22:54Z` against the database built
`2026-11-29T06:20:13Z`. Against the previous fixture the blocking findings are
the same 87 per architecture, with no advisory added or dropped and no fix state
changed; only four Negligible findings per architecture are new, and Negligible
needs no exception. The `wont-fix` entries still need this review at every
renewal: CVE-2026-84243 (`libc6`, `libc-bin`; #1130) and CVE-2026-119373,
CVE-2026-119374 and CVE-2026-119379 (`libsqlite3-0`) are unchanged in Debian, and
the nine OpenSSL advisories excepted on 2026-11-28 (#1421) are still postponed.
Their rationales hold: `app/` still imports neither `gzip` nor `ctypes`, defines
no FTS5 table and calls no `strfmon`, and the server reaches the system OpenSSL
only through Python `ssl` over TCP.

Exposure was re-checked rather than carried over: the Dockerfile still runs as
`runway`, still strips setuid/setgid from `/usr` and still sets
`LANG=C.UTF-8`; the `runway` service in both compose files has no privileged
mode, added capability or Docker socket (the socket mount in
`docker-compose.traefik.yml` belongs to the `traefik` service).

### Advisories Debian lists as fixed in trixie

These nine advisories no longer apply to the runtime. Their exceptions are removed rather than renewed: an exception for a fixed advisory is not a decision, it is a false record.

| Advisory | Bookworm version it replaced | The trixie image carries |
| --- | --- | --- |
| [CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458) | `libsqlite3-0` `3.40.1-2+deb12u2` | `3.46.1-7+deb13u2` |
| [CVE-2026-11822](https://security-tracker.debian.org/tracker/CVE-2026-11822) | `libsqlite3-0` `3.40.1-2+deb12u2` | `3.46.1-7+deb13u2` |
| [CVE-2026-11824](https://security-tracker.debian.org/tracker/CVE-2026-11824) | `libsqlite3-0` `3.40.1-2+deb12u2` | `3.46.1-7+deb13u2` |
| [CVE-2026-41992](https://security-tracker.debian.org/tracker/CVE-2026-41992) | `gzip` `1.12-1` | `1.13-1+deb13u1` |
| [CVE-2026-53613](https://security-tracker.debian.org/tracker/CVE-2026-53613) | `util-linux` `2.38.1-5+deb12u3` | `2.41.5-0+deb13u1` |
| [CVE-2026-53615](https://security-tracker.debian.org/tracker/CVE-2026-53615) | `util-linux` `2.38.1-5+deb12u3` | `2.41.5-0+deb13u1` |
| [CVE-2026-5450](https://security-tracker.debian.org/tracker/CVE-2026-5450) | `libc6` `2.36-9+deb12u14` | `2.41-12+deb13u4` |
| [CVE-2026-5928](https://security-tracker.debian.org/tracker/CVE-2026-5928) | `libc6` `2.36-9+deb12u14` | `2.41-12+deb13u4` |
| [CVE-2026-84782](https://security-tracker.debian.org/tracker/CVE-2026-84782) | `openssl` `3.0.22-1~deb12u1` | `3.5.7-1~deb13u3` |

The last column is the version the trixie image installs, taken from the
candidate's package inventory, so every row can be checked against the scan.
It is not always Debian's first fixing version: Debian's tracker lists
`3.42.0-1` as the release that fixed CVE-2025-7458, and the image carries the
later `3.46.1-7+deb13u2`, which contains that fix.

CVE-2025-13151 is fixed in trixie as well, but it is listed with the packages
that left the image below rather than here: `libtasn1-6` is not installed in
this image at all, so the absence is the operative fact.

### Advisories whose packages left the image

Debian 13's slim runtime does not carry these packages at all, so the advisories cannot fire against it. Their exceptions are removed for the same reason as the fixed ones: an exception for something the image does not contain is not a decision.

| Advisory | Package that left the image | Source package |
| --- | --- | --- |
| [CVE-2025-13151](https://security-tracker.debian.org/tracker/CVE-2025-13151) | `libtasn1-6` | `libtasn1-6` |
| [CVE-2026-107778](https://security-tracker.debian.org/tracker/CVE-2026-107778) | `libgssapi-krb5-2, libk5crypto3, libkrb5-3, libkrb5support0` | `krb5` |
| [CVE-2026-67693](https://security-tracker.debian.org/tracker/CVE-2026-67693) | `libgnutls30t64` | `gnutls28` |
| [CVE-2026-88647](https://security-tracker.debian.org/tracker/CVE-2026-88647) | `libgnutls30t64` | `gnutls28` |
| [CVE-2026-95184](https://security-tracker.debian.org/tracker/CVE-2026-95184) | `libgnutls30t64` | `gnutls28` |
| [CVE-2026-95209](https://security-tracker.debian.org/tracker/CVE-2026-95209) | `libgnutls30t64` | `gnutls28` |
| [CVE-2026-95210](https://security-tracker.debian.org/tracker/CVE-2026-95210) | `libgnutls30t64` | `gnutls28` |

### Advisories that remain, with the trixie runtime versions

| Advisory | Trixie runtime package and version | Runtime applicability decision |
| --- | --- | --- |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | `libncursesw6` `6.5+20250216-2`, `libtinfo6` `6.5+20250216-2`, `ncurses-base` `6.5+20250216-2`, `ncurses-bin` `6.5+20250216-2` | Affected component is the infocmp CLI parser, not terminal rendering generally. Runway is a Python HTTP server and does not invoke infocmp on local or remote inputs. |
| [CVE-2026-102010](https://security-tracker.debian.org/tracker/CVE-2026-102010) | `gcc-14-base` `14.2.0-19`, `libgcc-s1` `14.2.0-19`, `libstdc++6` `14.2.0-19` | Affected component is libstdc++ binary-heap priority_queue erase_if. Runway has no C++ priority-queue input path and the inherited C++ runtime is not loaded by the server import smoke test. |
| [CVE-2026-19499](https://security-tracker.debian.org/tracker/CVE-2026-19499) | `libc-bin` `2.41-12+deb13u4`, `libc6` `2.41-12+deb13u4` | Advisory affects glibc 2.38 through 2.44 strfmon width-padding paths; this image carries glibc 2.41, inside the affected range, and Runway does not call strfmon or accept native monetary formats. |
| [CVE-2026-5435](https://security-tracker.debian.org/tracker/CVE-2026-5435) | `libc-bin` `2.41-12+deb13u4`, `libc6` `2.41-12+deb13u4` | Requires deprecated DNS record printing APIs ns_printrrf/ns_printrr/fp_nquery. Runway resolves hosts through socket APIs and does not print attacker-controlled DNS records through these functions. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | `libacl1` `2.3.2-2+b1` | Requires a privileged caller using libacl pathname functions on attacker-controlled paths. Runway runs as UID 1000 and invokes no libacl/setfacl/getfacl/chacl operations; inherited setuid/setgid permissions are removed. |
| [CVE-2026-54370](https://security-tracker.debian.org/tracker/CVE-2026-54370) | `libacl1` `2.3.2-2+b1` | Requires privileged setfacl/chacl/libacl operations racing attacker-controlled paths. Runway runs as UID 1000, invokes none of these tools/APIs, and inherited setuid/setgid permissions are removed. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | `bsdutils` `1:2.41.5-0+deb13u1`, `libblkid1` `2.41.5-0+deb13u1`, `liblastlog2-2` `2.41.5-0+deb13u1`, `libmount1` `2.41.5-0+deb13u1`, `libsmartcols1` `2.41.5-0+deb13u1`, `libuuid1` `2.41.5-0+deb13u1`, `login` `1:4.16.0-2+really2.41.5-0+deb13u1`, `mount` `2.41.5-0+deb13u1`, `util-linux` `2.41.5-0+deb13u1` | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, the server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, and Debian 13 folded the separate login source package and the lastlog library into util-linux, so the family in this image is bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount and util-linux. The server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | `bsdutils` `1:2.41.5-0+deb13u1`, `libblkid1` `2.41.5-0+deb13u1`, `liblastlog2-2` `2.41.5-0+deb13u1`, `libmount1` `2.41.5-0+deb13u1`, `libsmartcols1` `2.41.5-0+deb13u1`, `libuuid1` `2.41.5-0+deb13u1`, `login` `1:4.16.0-2+really2.41.5-0+deb13u1`, `mount` `2.41.5-0+deb13u1`, `util-linux` `2.41.5-0+deb13u1` | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, the server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, and Debian 13 folded the separate login source package and the lastlog library into util-linux, so the family in this image is bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount and util-linux. The server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | `bsdutils` `1:2.41.5-0+deb13u1`, `libblkid1` `2.41.5-0+deb13u1`, `liblastlog2-2` `2.41.5-0+deb13u1`, `libmount1` `2.41.5-0+deb13u1`, `libsmartcols1` `2.41.5-0+deb13u1`, `libuuid1` `2.41.5-0+deb13u1`, `login` `1:4.16.0-2+really2.41.5-0+deb13u1`, `mount` `2.41.5-0+deb13u1`, `util-linux` `2.41.5-0+deb13u1` | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, the server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, and Debian 13 folded the separate login source package and the lastlog library into util-linux, so the family in this image is bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount and util-linux. The server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | `bsdutils` `1:2.41.5-0+deb13u1`, `libblkid1` `2.41.5-0+deb13u1`, `liblastlog2-2` `2.41.5-0+deb13u1`, `libmount1` `2.41.5-0+deb13u1`, `libsmartcols1` `2.41.5-0+deb13u1`, `libuuid1` `2.41.5-0+deb13u1`, `login` `1:4.16.0-2+really2.41.5-0+deb13u1`, `mount` `2.41.5-0+deb13u1`, `util-linux` `2.41.5-0+deb13u1` | Requires privileged mount/nsenter operations on attacker-controlled filesystem or namespace state. Runway runs as UID 1000, has no mount/nsenter input path or CAP_SYS_ADMIN requirement, and removes inherited setuid/setgid permissions. Privileged containers and host Docker socket mounts are outside this exception. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, the server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. Re-reviewed 2026-10-23 for the Debian 13 (trixie) base: util-linux ships 2.41.5-0+deb13u1, and Debian 13 folded the separate login source package and the lastlog library into util-linux, so the family in this image is bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount and util-linux. The server still invokes no mount or libmount operation and still runs as UID 1000 with setuid/setgid permissions stripped, and the runtime still has no privileged container, added capability, host Docker socket or custom user-mount fstab entry. |
| [CVE-2026-82560](https://security-tracker.debian.org/tracker/CVE-2026-82560) | `perl-base` `5.40.1-6+deb13u1` | Requires Perl Pod::Text formatting untrusted POD. The Runway server does not execute Perl or render POD documents; this inherited distro tooling is outside the server input path. |
| [CVE-2026-85091](https://security-tracker.debian.org/tracker/CVE-2026-85091) | `zlib1g` `1:1.3.dfsg+really1.3.1-1+b1` | Requires native gzwrite/gzprintf after nonblocking write stalls. Runway uses Python zlib compression/decompression and does not call native gz-file formatted output APIs. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | `perl-base` `5.40.1-6+deb13u1` | Requires Perl Archive::Tar parsing untrusted tar headers. Runway does not execute Perl or use Perl archive modules; its sidecar update extraction is outside the server image. |
| [CVE-2026-95619](https://security-tracker.debian.org/tracker/CVE-2026-95619) | `gcc-14-base` `14.2.0-19`, `libgcc-s1` `14.2.0-19`, `libstdc++6` `14.2.0-19` | Affected path is libstdc++ aligned operator new with large inputs. Runway is Python/Rust/C and has no C++ aligned-allocation interface processing user input; the inherited C++ runtime is not loaded by the server import smoke test. |

The Debian tracker data behind this table was read on 2026-10-23, the day the change was authored. Every entry in the shipped exception document was then re-checked against the candidate scan: the document holds exactly the Critical/High findings the scanner reports for each architecture - no finding without an entry, and no entry without a finding. The candidate scan that confirms the corrected document green is the one this change's own pull request runs.

Two things about the util-linux family changed shape in Debian 13, and the candidate scan is what showed them: Debian 13 folded the separate `login` source package and the `lastlog` library into util-linux, so `login` and `liblastlog2-2` are now part of the family and carry the same advisories; and `util-linux-extra` is no longer a package, its utilities having moved into `util-linux`. A family carried over from the Bookworm document would have been wrong in both directions.

The runtime invariants the rationales rest on are unchanged by this change - the same Dockerfile lines create UID 1000, strip inherited setuid/setgid permissions from `/usr` and switch to the non-root `runway` user. The isolated local candidate check the earlier sections describe was not repeated in the environment that authored this change, which has no container runtime; the per-architecture `image-audit` artifacts are the record, and they retain the raw SBOM, the package inventory and the unfiltered Grype report for both architectures.

The published replacement digests are recorded in *The published Debian 13 image*, in the same shape as the *Published beta.8 replacement* section. The versioned release is the only part still outstanding.

#### Renewed 2026-12-16 for the 2027-01-15 horizon

The whole document was re-reviewed and moved to one new horizon,
`2027-01-15T12:00:00Z`; the seven-day tripwire for the 2026-12-29 horizon was
due on 2026-12-22. #1526 first moved the distro refresh to pick up the `shadow`
fix (CVE-2026-150246) and excepted CVE-2026-119586. The fixture then moved to
the `edge` index published from that merge.

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:175207e7bd3b2c0a9dbda95951c39a1a6a248c15494785b5b0b28966799b777b` |
| linux/amd64 manifest | `sha256:ff4fd01fea075e8780b44d67d18d8cfcc696178e310017122ff289f69c95d31f` |
| linux/arm64 manifest | `sha256:6bad9008a16b5ee95af54bd1a5c331ff15fba47b8796989c641edfe764e92e15` |

| | amd64 | arm64 |
| --- | --- | --- |
| passed | true | true |
| blocked | 0 | 0 |
| expired exceptions | 0 | 0 |
| Critical | 0 | 0 |
| High | 59 | 59 |
| Medium | 63 | 63 |
| Low | 13 | 13 |
| Negligible | 55 | 55 |
| Unknown | 6 | 6 |

Scanned at `2026-12-16T21:30:14Z` against the database built `2026-12-16T06:19:50Z`.

The document went from 300 entries to 118. Entries that matched no finding were
removed: CVE-2026-19499, CVE-2026-5435, CVE-2026-84243, CVE-2026-85091 and the nine OpenSSL advisories of #1421 are no longer reported for this image, and the entries for
superseded candidate package versions went with them. CVE-2026-148636
(`perl-base`, no fix) gained entries because the scan records it. Before renewing, the
remaining advisories were checked in the Debian tracker: none has a trixie fix.

Exposure was re-checked rather than carried over: the Dockerfile still runs as
`runway`, still strips setuid/setgid from `/usr` and still sets
`LANG=C.UTF-8`; `app/` imports neither `gzip` nor `ctypes`, defines no FTS5
table and calls no `strfmon`; the `runway` compose service has no privileged
mode, added capability or Docker socket.

#### Renewed 2026-12-29 for the 2027-01-27 horizon

All 130 entries were re-reviewed and moved to one new horizon,
`2027-01-27T12:00:00Z`, with `reviewed_at` `2026-12-29T04:40:48Z`; the seven-day
tripwire for the 2027-01-15 horizon was due on 2027-01-08. No entry was added or
dropped.

The review used the release audit of the `edge` index published from `030279b1`
(CI run 52448025073):

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:42d7d3bd8ca1632942b86ecc2bcbb5f47dd6c830c171fadec54e0cb05a688612` |
| linux/amd64 manifest | `sha256:39c099bd3d964ad188338d01da277356ec445a4dd76e3a2399a60bebd6ac5c0f` |
| linux/arm64 manifest | `sha256:11afbb81186f5f040a0b40eaba0e7347a14984519f7f67cbc612813c77c3b558` |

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

Scanned at `2026-12-29T04:29:29Z` against the database built
`2026-12-28T06:27:11Z`. Each architecture's 65 entries match exactly its 65 High
findings, the candidate-only ones included. The two Critical findings are
CVE-2026-151128 and CVE-2026-151129 (`perl-base`, `not-fixed`), which have no
entry; the policy records them without blocking.

The fixture still holds the 2026-12-16 scan, and
`CANDIDATE_POINT_RELEASE_EXCEPTIONS` is unchanged. Recording any later audit that
holds the candidate tuples would also record the two perl findings, and the
document check requires an entry for each recorded finding. Adding exceptions or
relaxing that check was outside this renewal.

Fix status: the Debian tracker, read on 2026-12-29, lists no fixed trixie version
for any advisory, and `apt list --upgradable` in the `edge` image was empty.

Exposure was re-checked rather than carried over, in `app/` and by running the
`edge` image (amd64). `app/` creates no virtual table, runs no `MATCH` query and
opens only its own database, and Python's `sqlite3` exposes no changeset call.
`app/` starts no Perl, `infocmp`, ACL, `mount` or `nsenter` process, and uses no
C message-catalog or locale API. Python's `ssl` has no verify callback and
`app/` changes no verification mode. The image has no `sqlite3` shell, no locale
beyond `C`, `C.utf8` and `POSIX`, no setuid or setgid file and none of the
excepted Perl modules; it runs as UID 1000, and importing the server loads no
`libstdc++`. The `runway` compose service has no privileged mode, added
capability or Docker socket.

#### Re-recorded 2026-12-29 with the perl `Module::Load` entries

The renewal above left the fixture on the 2026-12-16 scan because recording a
newer one needed a decision about CVE-2026-151128 and CVE-2026-151129 (#1900).
The maintainer chose exact entries, as for CVE-2026-148636. Four were added, for
`perl-base` `5.40.1-6+deb13u1` on amd64 and arm64, with the shared
`2027-01-27T12:00:00Z` expiry. The document went from 130 entries to 134; no
other entry changed.

The fixture moved to the release audit of the `edge` index published from
`d5eacaaa` (CI run 52453561383):

| Reference | Digest |
| --- | --- |
| Published index (`edge`) | `sha256:6b73e31e28f12628c5b3fe602b787625f94c1ba2f56defe9786eb6603afe16ec` |
| linux/amd64 manifest | `sha256:c4c9c0b1d330c8ed7fda1d4c577d8db28fd01b92c597542d5823769a2ab5969f` |
| linux/arm64 manifest | `sha256:49a30ea8064ac3928757dc7a88df91f42a338293489e3a41769d1735b48cd117` |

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
`2026-12-28T06:27:11Z`. That audit ran before the four entries existed, so it
lists the two perl advisories as unfixed base-image findings rather than as
exceptions. With the new document, each architecture's 67 entries match exactly
its 67 Critical/High findings. The scan holds all 12 tuples of
`CANDIDATE_POINT_RELEASE_EXCEPTIONS`, which is now empty.

The `Unknown` row of the 2026-12-16 table is gone because all six of those
`perl-base` findings now have a severity: CVE-2026-151128 and CVE-2026-151129
are Critical, and CVE-2026-139841, CVE-2026-139842, CVE-2026-139843 and
CVE-2026-139845 are Medium.

Exposure of the two advisories was checked on that index by reading every layer
of both platform images from the registry; the images were not run. `perl-base`
is the only Perl package installed. No layer holds a `Module/Load*` path, and no
file defines or mentions `Module::Load`. The image does ship the `perl` binary
and Debian maintenance scripts that use it, but its command and health check
start Python, `app/` names no Perl command (its one subprocess call runs `git`),
and no installed Python package starts Perl. The Debian tracker, read on
2026-12-29, lists trixie as vulnerable to both and unstable as fixed in
`5.44.0-4`.
