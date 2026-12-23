# Code health and security audit: server, sidecar and web app

**Scope.** The whole repository at commit 917b5249 (3.3.0): the server, the sidecar and tray app, the web app, and the CI and release workflows. The focus was stability, bugs, security and maintainability. Out of scope: visual design and accessibility (audited in [2026-10-webapp-ui-ux.md](2026-10-webapp-ui-ux.md)), known-vulnerable dependencies beyond the existing scanners, and the provider APIs themselves.

**Status.** Nothing is fixed in this change. Every finding is a sub-issue of epic #1653, listed in the [Deferred backlog](#deferred-backlog). One more security finding is handled in a private advisory until it is fixed.

---

## How the audit was run

| Layer | Method |
|---|---|
| Eight areas | One review pass each over security, ingest, collectors, sidecar runtime, sidecar extraction, queries, web app, and CI and tests, with the repository's own contracts (`AGENTS.md`, the `runway` skill, `docs/`) as the checklist |
| Evidence | Most findings were reproduced with a throwaway script against the real code, temporary databases and mocked upstreams. Each issue says what was reproduced and what was only traced |
| Second check | The quoted code of each finding was read again in the source before it was filed. Overlapping findings were merged, and existing issues were searched for duplicates |
| Baseline | `make lint` passed. The Python suite passed apart from 21 failures in five modules while the host was heavily overloaded; those modules passed when run alone |

The second check changed two findings. Reasoning tokens in Codex logs were confirmed to be a part of the output tokens on real logs. A suspected double count of forked Codex sessions was dropped, because no fork on that host contained its parent's usage records.

### Not covered

- No run on macOS or Windows. Findings there were read in the code only.
- No live provider responses, no real browser, and no upgrade of a real old database.
- Read only in part or not at all: the credential inventory and tag services, `claude_verification.py`, the Keychain store and its helper, the MiniMax Code probe, the Safari and macOS cookie readers, most one-off repair scripts, and the shared `s3ntin3l8/.github` workflows.
- The web app's types were compared with the server's schemas only where a finding led there.

### What the code already does well

Checked and left alone. A fix here would be a regression.

- **Route protection.** Of 119 routes, each one without an admin or usage check is public or authenticates itself by design.
- **Sidecar requests.** Signatures, the time window, single-use receipts, the streaming size limit and device keys hold. Pairing codes are single-use under races.
- **Self-update trust.** Checksum and Sigstore checks fail closed.
- **Ingest.** The writer lock is taken first, each event has its own savepoint, and incremental and rebuilt rollups agree.
- **Claude transcripts and MiniMax Code.** Their cursors move only after the server has confirmed the events.
- **Rotating refresh tokens.** The server never renews a login that belongs to a machine.
- **The sidecar module split (#1637, #1638 and #1640 to #1645).** A static search found no lost behaviour and no dead patch targets.
- **Layering.** No service, core or model module imports the API layer, and there are no eager import cycles.
- **Workflows.** Actions are pinned by commit, there is no `pull_request_target`, and releases are serialised and signed before they are published.

---

## Severity model

- **P0**: data loss or admin access that an unauthenticated party can cause.
- **P1**: wrong data, lost usage, an outage or a security weakness on a path that normal use reaches.
- **P2**: a real defect on a narrower path, or debt with a cost that was shown.
- **P3**: minor.

---

## Findings

85 issues were filed. No fix is part of this change, so the backlog below takes the place of the "what changed" column.

| Area | P1 | P2 | P3 |
|---|---|---|---|
| Server security and API | 1 | 4 | 2 |
| Ingest, accounting and repairs | 1 | 3 | 2 |
| Collectors and credentials | 5 | 3 | 4 |
| Sidecar runtime | 1 | 7 | 4 |
| Sidecar event extraction | 5 | 5 | 4 |
| Queries, forecast and alerts | 3 | 5 | 2 |
| Web app | 2 | 6 | 8 |
| CI, tests and tooling | 2 | 2 | 4 |

Four patterns explain most of the P1 findings:

1. **Progress is recorded before delivery is certain.** Hermes marks, the shared event watermark and OpenCode v1 rows can move past usage that the server never stored.
2. **A failure looks like a healthy, empty answer.** Timeouts, provider outages and failed web requests end up as complete snapshots, healthy cards or empty lists.
3. **Account identity leaks across a switch or merge.** A new login, a merged account or a second GitHub token can take over another account's usage.
4. **Different quota pools or windows share one key.** History and its charts then hide some of them.

---

## Guardrails

Most issues name a regression test through the real entry point; a few CI and cleanup issues rely on a gate or configuration check instead. These checks protect more than one finding:

- a test that every admin route that changes something writes an audit entry (#1702)
- a test that every route taking `since` rejects a malformed value (#1723)
- one shared loading, error and empty state for web app queries, with a test for all its users (#1705)
- type checks for the collectors and the sidecar package (#1686)
- a coverage floor that includes the sidecar (#1719)
- a test that rejects empty and permanently skipped tests (#1720)

---

## Evidence

This audit has no captures. The evidence is quoted in each issue, and the tests named there reproduce it. The baseline is:

```bash
make lint && make test
```

---

## Deferred backlog

### P1

| Finding | Issue |
|---|---|
| A timed-out credential source deletes the account's live cards | #1654 |
| Stored credential sources ignore the poll interval and 429 backoff | #1655 |
| The collector files a second token's quota under the first login | #1656 |
| A zAI or Kimi Coding outage is published as a healthy card | #1657 |
| A second console outage deletes held usage from the first one | #1658 |
| Codex reasoning tokens are counted and priced twice | #1659 |
| Repair stored Codex events that count reasoning tokens twice | #1660 |
| Switching a CLI login moves the old account's usage to the new one | #1661 |
| Usage is marked as sent before the server accepts it | #1662 |
| V1 messages read while streaming are stored as zero for good | #1663 |
| Events of a merged-away account bring it back | #1664 |
| Rebuild :edge when an earlier image change was cancelled or failed | #1665 |
| Publish the sidecar edge build when only the macOS leg is missing | #1666 |
| History shows only one 5-hour window per day and one quota pool | #1667 |
| Window detail shows whole-day model totals instead of the window's | #1668 |
| Quota alerts never fire for cards that only report a percentage | #1669 |
| Keep the event watermark in the config dir and tie it to its server | #1670 |
| Cap request bodies before authentication on every route | #1671 |
| The provider page shows and changes another account when one is archived | #1672 |
| Clearing the timezone, browser or poll interval is reported as saved but ignored | #1673 |

### P2

| Finding | Issue |
|---|---|
| A failed optional request removes that request's cards | #1674 |
| The old bearer is used for up to an hour after a new session cookie | #1675 |
| Collect now fetches from the provider and discards the result | #1676 |
| A custom login directory turns off session names and Claude telemetry | #1677 |
| Parallel Codex and Gemini sessions can lose events behind the shared watermark | #1678 |
| One event with a future timestamp stops collection until that time | #1679 |
| Slices that differ only by billing route share an event id | #1680 |
| One malformed record hides the rest of its log file | #1681 |
| Merging large accounts blocks the server or fails with database is locked | #1682 |
| A merge leaves closed windows below the merged usage | #1683 |
| An interrupted window rebuild permanently loses closed windows | #1684 |
| Rebuild the sidecar edge for dependency bumps and after a lost guard race | #1685 |
| Type-check the collectors and the sidecar package | #1686 |
| The percent-used chart ignores the end of the selected range | #1687 |
| The percent chart and snapshot list merge different quota pools | #1688 |
| Editing an alert that already fired can silence it | #1689 |
| The 7-day cost average adds up eight days | #1690 |
| The forecast is empty for account ids with capital letters | #1691 |
| One idle connection freezes the tray settings server and blocks Quit | #1692 |
| An exception before the cycle's try block silently ends collection | #1693 |
| An interrupted Linux/macOS self-update leaves a truncated install | #1694 |
| XAI keep-alive discards a rotated token when saving it fails | #1695 |
| Signed requests fail after the host clock steps back | #1696 |
| Other local users can re-point the tray sidecar through its settings port | #1697 |
| Turning off Launch at Login on macOS can kill the tray and keep the login item | #1698 |
| Recover browser login after DB_ENCRYPTION_KEY changes | #1699 |
| A bracketed URL host in a log line drops the sidecar's fleet update | #1700 |
| Removing inactive sidecars leaves device keys and credentials active | #1701 |
| Audit every admin mutation that SECURITY.md promises | #1702 |
| Home and Settings overwrite each other's provider order | #1703 |
| The provider page refetches its heavy queries every 30 seconds | #1704 |
| Failed requests are shown as empty results | #1705 |
| Saving System settings after a failed load resets sidecar defaults | #1706 |
| Insights totals ignore the selected source | #1707 |
| Cost rankings show no usage when all cost is provider-reported | #1708 |

### P3

| Finding | Issue |
|---|---|
| Turning off every collection strategy still runs the primary one | #1709 |
| Clearing a session cookie with an empty string leaves it in use | #1710 |
| Cards are dropped when the response has no reset date | #1711 |
| Collect and reset can fail when accounts change at the same time | #1712 |
| Part of an unusual git remote URL can be sent as the project name | #1713 |
| Chrome and Chromium cookies on Linux can never be decrypted | #1714 |
| A failed repository lookup leaves a directory unlabelled until restart | #1715 |
| Skip Codex token_count records that repeat the previous one | #1716 |
| Reassign and legacy retag can leave rollups and windows stale | #1717 |
| A recost turns OpenCode estimates into reported costs | #1718 |
| Include the sidecar in the Python coverage floor | #1719 |
| Replace tests that cannot fail and remove permanently skipped ones | #1720 |
| Make a branch dispatch of the sidecar build succeed without signed assets | #1721 |
| Remove helpers that nothing uses | #1722 |
| A malformed since parameter returns 500 on most read endpoints | #1723 |
| The Prune snapshots control in Database cleanup does nothing | #1724 |
| Stop re-posting queued payloads the server permanently rejects | #1725 |
| A credential change during a long cycle leaves two collection loops running | #1726 |
| Two sidecars starting together can both take the PID lock | #1727 |
| Tray pairing ignores ca_bundle and tls_insecure | #1728 |
| A non-ASCII admin key or signature returns 500 instead of 401/403 | #1729 |
| Rate-limit failed admin keys sent in the X-Admin-Key header | #1730 |
| Archived cards link to the wrong account when the id has a plus sign | #1731 |
| The History chart tooltip shows raw UTC time | #1732 |
| Session and project names are inserted into chart tooltips as HTML | #1733 |
| One failed settings refetch closes the app and discards input | #1734 |
| Settings actions report success or drop input without doing the work | #1735 |
| Use one definition of cost without cache | #1736 |
| Remove exports that only tests use | #1737 |
| Switching account keeps the old page number | #1738 |
