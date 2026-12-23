# Release image security policy

Runway blocks image promotion on every Critical/High Grype match unless an exact,
reviewed applicability exception exists. One base-image case does not block: a
`debian:distro:*` finding whose fix state is exactly `not-fixed`. No upgrade can
remove it, so the audit records it and the job warns instead of failing.
`fixed`, `unknown`, and `wont-fix` still block, as does any finding outside that
namespace, including a Python package. Medium, Low, Negligible and Unknown
findings remain visible; Python findings are separately enumerated for review.
Scanner failures, missing architectures, invalid reports and stale databases
fail closed.

An expired exception fails closed too, but only for a finding that still blocks.
A lapsed entry applies to nothing, so the Critical/High match it excepted
becomes unexcepted. Anything other than a `not-fixed` `debian:distro:*` package
then blocks promotion, with the advisory and the expiry date named in the audit
evidence. An unfixed Debian package is recorded whether or not its exception
lapsed. The rest of the exception document keeps working: one lapsed
entry no longer invalidates the others. A malformed document — a missing field,
an unsupported architecture, non-HTTPS evidence, a duplicate entry, a review
dated in the future or a window longer than 30 days — still fails the whole
audit, because a broken document is a different failure class from a lapsed one.

## Build, scan, sign, promote

The repository-owned Docker workflow builds amd64 and arm64 natively and pushes
content-addressed candidates. A run-specific `audit-*` tag assembles the candidate
index; it is not a release channel. Both architecture manifests are catalogued and
scanned. Only after the gate passes is the candidate digest signed and promoted to
the existing edge/SHA, beta/version, or stable/version/latest tags. Promotion uses
the scanned index rather than rebuilding. Public release tags stay unchanged on
scan or signing failure. Pull requests build and scan local archives without registry
write permissions or secrets. All external CI references remain immutable.

The scanner receives read-only image archives/SBOMs, not Docker credentials. A
single vulnerability database is used for the complete multi-architecture audit.
Its validated status, checksummed source URL and build time are retained. The
audit uses the release upstream currently advertises, verified by checksum
against that release's source archive, and that release must be no older than 48
hours. Upstream publishes about once a day and a release reaches its download
location roughly an hour after its build stamp, so the newest release anybody
can obtain is up to about 25 hours old by that stamp. The 48-hour ceiling is the
tripwire for an upstream feed that stopped publishing (two days of silence
fails; a one-and-a-half-day gap does not), not a licence to scan with a
database upstream has already superseded.

The checksum check is what refuses a database upstream has already superseded,
and it applies whenever the advertised listing is available — the automated
audit path, where the scanner reads upstream's listing while it prepares the
database. An operator `--database` cache without a `listing.json` has no
advertised release to compare against, so only the age ceiling applies to it.
A supplied `--database`
cache permits before/after scans against the identical database. Audit artifacts
retain raw CycloneDX SBOMs, package inventories, vulnerability reports, policy
decisions and evidence for 90 days. The daily Image Security workflow resolves
edge and the latest versioned release to immutable digests before scanning;
failures remain failed workflow runs.

```bash
python -m scripts.audit_release_image \
  ghcr.io/s3ntin3l8/runway@sha256:<index-digest> --output image-audit
python -m scripts.audit_release_image --archive /tmp/candidate.tar \
  --architecture amd64 --output candidate-audit
```

## Applicability exceptions

`image-exceptions.json` retains raw findings and records only specific reviewed
exceptions. Each entry needs advisory ID, scanner namespace, package name and exact
version, architecture, owner, HTTPS advisory evidence, a Runway issue, review time,
expiry and an exposure rationale. Maximum lifetime is 30 days. Version upgrades,
new advisories, other architectures or expired entries do not inherit an exception.
An exception is a time-limited deployment decision, not a claim that the installed
library is patched. Changes to runtime behavior require re-review even when the
package version is unchanged. Review the exception document in the same PR as the
image change. Never add a wildcard, a blanket severity suppression, or a filter
that ignores every unfixed finding. A `not-fixed` Debian distro package is
already recorded rather than blocked; that is the namespace and the fix state
together, not a licence to ignore a fixable advisory or a Python package.

Every entry names the same Runway issue, #1647, which summarises all exceptions
and their expiry dates; a change to the document updates it in the same pass.

The document has a single expiry horizon: every entry expires at the same instant,
so the whole document is re-reviewed on one cycle and there is one deadline to
track. This is a policy on the document, not a limit on a single entry — the
loader accepts any entry whose own review window is at most 30 days, but a new
entry must carry the same `expires_at` as the rest of the document rather than a
window of its own. A renewal PR re-reviews the applicability rationale and moves
that horizon. The repository test suite fails when an entry is within seven days
of expiry or already lapsed, naming the entries that need renewal — so the
renewal happens during working hours instead of when an image build turns red.
The daily `Image Security` run carries the same check
(`python -m scripts.check_image_exceptions`), so the deadline is enforced even
when no pull request is open. The exception document is in the path filters of
both image-security workflows, so a renewal is scanned like any other change
to the policy.

The exact package version is part of the match, and the runtime version moves with
the base image: the Dockerfile runs `apt-get upgrade -y`, so a new Debian point
release changes the installed version and invalidates the matching exception.
That `RUN` layer is cached in CI (`type=gha`) until its parent layer or
instruction changes, so a rebuild alone does not get a new Debian fix — bumping
the `distro refresh <date> <CVE>` string in `Dockerfile` is the lever for an
unchanged base image (a rebuild without changing it restores the cached layer
and keeps the older packages). After the pull request opens, confirm the refresh
in the `Image Security` candidate build log (for example, `Unpacking
libc6:amd64 (2.41-12+deb13uN) over (2.41-12+deb13uM)`) and in the
`image-security-<arch>` artifact's `<arch>.policy.json`, which should list the
new version under `exceptions[]` with `blocked: []`. Never widen a match to
cover a new version — re-review and pin the new version instead.

Exceptions apply to the documented non-root server runtime: no privileged container,
Docker socket, arbitrary SQL executor, uploaded SQLite databases, Kerberos acceptor,
DTLS service, GnuTLS networking, or runtime package installation. The final image
removes setuid/setgid permissions from `/usr`. Running a root/privileged container
or extending this runtime invalidates the corresponding exposure assessment.

The source/vendor advisory is authoritative for the affected component. Scanner
severity and fix status are retained even when Debian calls an issue minor or
postpones a security update. Neither label alone is enough to grant an exception.

### The document against the scan

The document's shape is checked by the unit suite, but shape says nothing about
whether the document still matches the image. Two things go wrong that shape
cannot see: an entry that matches no finding waives nothing while reading
exactly like a reviewed decision, and a finding with no entry blocks the
promotion. Both are invisible until an audit runs.

The document is therefore also checked against the scan it was written against,
replayed through this policy's own engine rather than compared by hand. That
scan is stored in `tests/fixtures/image-exceptions/`, and it is regenerated with
`python -m scripts.record_image_scan` in the same pull request that re-reviews
the document, never on its own: a fixture that drifts from the scan it records
would check the document against a fiction.

## Trusted database caches

`--database` is an operator-only path to a previously prepared, trusted local
cache, for controlled before/after comparisons. It is not a cache supplied by a
web request, sidecar, untrusted PR artifact, or release attachment. Cache status
is provenance metadata, not authentication of an arbitrary SQLite file. Only
reuse caches that you prepared with the pinned scanner and kept under your own
control. The downloaded compressed archive checksum cannot be compared directly
to the decompressed database file; an additional local file hash would be a
corruption diagnostic, not a replacement for this trust boundary. A prepared
cache also records the release upstream advertised when it was prepared; the
audit verifies the cached database against that record, and a cache prepared
before the record existed is checked for age only.

Production daily audits prepare one fresh database and use it for both edge and
the newest versioned release. Every architecture still validates its actual Grype
database descriptor against that source. Each target retains independent evidence;
a failure for edge does not skip the release, and either failure fails the job.
Database preparation or freshness failure records failed evidence for both targets.

## Candidate retention and manual cleanup

Keep `audit-RUN-ATTEMPT` candidate references for at least 90 days, matching audit
artifact retention. Canonical edge, SHA, version, beta, stable and latest tags,
retained image indexes, and signature/attestation material take precedence. Age
alone never authorizes deleting a registry version.

Cleanup is manual and reviewed. Inventory all tags and retained index references
first, and delete a package version only when it is proven unreferenced by
canonical tags, retained indexes and signature or attestation material; if the
inventory cannot prove it, retain it. Removing an audit tag does not remove the
per-architecture bytes pushed by digest. Publishing performs no registry cleanup.
