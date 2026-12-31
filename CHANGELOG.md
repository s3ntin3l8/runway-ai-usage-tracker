# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.6.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.5.0...v3.6.0) (2026-12-31)


### Features

* **sidecar:** collect Grok Build 2.x usage from agent-host usage.json ([#1975](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1975)) ([e53a6bb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e53a6bb402f19d27ab0cdc443bc6b9289f94d329))


### Bug Fixes

* **ci:** sidecar edge publish leaves the release half replaced ([#1978](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1978)) ([6cfc0f6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6cfc0f62706fb87d7368da579adb417bca122c23))

## [3.5.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.4.0...v3.5.0) (2026-12-31)


### Features

* **collectors:** add Grok Bot quota card for unified xAI logins ([#1970](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1970)) ([a42379e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a42379e5e5daacd9ee7c1f201858035bef3e8fcd))
* **webapp:** add a remind-me-later action to the update banner ([2237edf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2237edf0496923160ec01c1a246f0525a18d74e8))
* **webapp:** mute attention per credential source ([2b0e2f3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2b0e2f38d6b58461e8fee8a4fe7a56212058ea95))
* **webapp:** show critical attention on the Home nav item ([50da040](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/50da0403eb6616010c51675bcdc89664827cc457))
* **web:** split chart Other bucket and rank series by size ([#1967](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1967)) ([aa020a0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/aa020a0c0504eec6713e0f94c9bbe3ff4c2622b2))
* **xai:** collect Grok cloud usage events and expand pricing ([#1958](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1958)) ([4456c52](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4456c52504d98b8dd40b47d114f3ae5204267e1e))


### Bug Fixes

* **credentials:** stop attention banners for deactivated providers and archived accounts ([055ab19](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/055ab199b13962d2fa14f9743081170c75bcb9c6))
* **data-health:** apply a newly reported repository name to older events ([#1973](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1973)) ([1491672](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1491672b8d5dcad1d97a9af473cffaa0dd166ecf))
* **data-health:** old rows in a repository's subfolders keep the folder's name ([#1977](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1977)) ([e30b4d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e30b4d4c0cf5011c59fd639ba55ea5596590e882))
* **fleet:** credentials, Cowork hints and audit rows fail with database is locked ([#1976](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1976)) ([e35cba4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e35cba43b69fb796d1257e60c825dc5f75093ccf))
* **fleet:** don't offer account setup for unresolved Hermes usage ([5072ff5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5072ff5aa81e0c87145687e05d2076cc92e953a6))
* **fleet:** sidecar updates and check-ins fail with database is locked ([5ea15ca](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5ea15caa6344b6190a5600387661d4173b716f18))
* **pricing:** backfill xai long tiers without requiring every column ([#1965](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1965)) ([b26386d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b26386def1669dc4686f01c71f2b54a756531fc7))
* **sidecar:** attribute Hermes DeepSeek-Flash usage to MiniMax ([bd105df](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bd105df23ceacfae340153888b562564253f3fba))
* **sidecar:** resolve Hermes side-task usage from the same session's routed rows ([39981fb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/39981fb112a7fcec1a64161c51e993db76b71557))
* **webapp:** hide the Untagged banner while its counts load ([dc317b5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dc317b5ac7a3ae2b67a4fe7f5a609d13ca878089))
* **webapp:** keep a dismissed credentials banner hidden across status churn ([bdae519](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bdae5194b2cb6df5948e5b8110fb38690133502d))
* **webapp:** re-show a dismissed data-health banner when findings grow ([d850ccd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d850ccdd4796ddfdf7bf3a323c2b70ca1bfb5436))

## [3.4.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.3.2...v3.4.0) (2026-12-29)


### Features

* **auth:** verify the signed identity token from an Authentik forward-auth proxy ([c4c6d2b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c4c6d2bbfc9d60fcdd4d792ee82853a34e5f409c))
* **collector:** read usage for unified Grok logins ([0b470c4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0b470c4693eb5391f153e8c3fb82e5b1f0c386ef))
* **github:** read the Copilot CLI login from the Windows Credential Manager ([bd1cb70](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bd1cb70759acd1e3b2f23eb2a145d538f8009004)), refs [#1600](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1600)
* **github:** support more than one account in a single credentials file ([c563f0a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c563f0a9b5bd615e868185ca7a57e4a8de723266))
* **insights:** show how many tokens one percent of a quota buys ([d5eacaa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d5eacaaab6943433309583dbac4f2dc66a44bf98))
* **sidecar:** discover the Claude Console cookie on Windows and Linux ([9042e7e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9042e7eb70d677bf087ebfe6408da3dc90606bcd))
* **sidecar:** record why the sidecar process stopped ([81a4925](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/81a49253459cb000c7a290bf8b9fa4fadd817de9))
* **webapp:** clearer order switch, bar legend and account names on the home page ([#1776](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1776)) ([0aedbf1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0aedbf1d329610dc89dce122598cda1da9b17710))
* **webapp:** compare this month with last month on the home page ([#1778](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1778)) ([f86b7e2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f86b7e204c2a9caeeed1e1faa42376d07ba95c01))
* **webapp:** make the month comparison on the home page easy to see ([#1779](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1779)) ([08e7a47](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/08e7a47afebc2cf0f8fffac58f657e38d26a3f60))
* **webapp:** one quota card with selectable windows on the provider page ([#1780](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1780)) ([fa6f00c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fa6f00cc28d33f34f10ab6ee4c6f9a3a1d5d0291))
* **webapp:** redesign the home page around forecast bars and used-up quotas ([#1774](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1774)) ([b404518](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b404518591dc5e36d3fb700d5209e1605e7d69b8))
* **webapp:** show what has room and what frees up next on the home page ([#1777](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1777)) ([695c77c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/695c77c30ec32635c9c776fdf38d7a06c9c86689))


### Bug Fixes

* **accounts:** a merge leaves closed windows below the merged usage ([c929509](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c929509952e92097b669071ebc7b3362d24e6c69)), refs [#1683](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1683)
* **accounts:** merging large accounts blocks the server or fails with database is locked ([b0aa074](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b0aa07419042891f25a3c0b39b94ec55a46e9288))
* **api:** a malformed since parameter returns 500 on most read endpoints ([08eceaf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/08eceaf0f6e089a8f05642e7f4a3872897897442)), refs [#1723](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1723)
* **api:** a per-model quota series rate counts every model's tokens ([53238a1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/53238a15d6968400f4b2f2a540e729cd1f345fed))
* **api:** Collect now fetches from the provider and discards the result ([79b36d9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/79b36d9afc3eb8b2901877a19b0cd6ab89b06b94))
* **api:** History shows only one 5-hour window per day and one quota pool ([4eb3ed2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4eb3ed2c87d17a3422e660cbaa78fa69b2abf430))
* **api:** the 7-day cost average adds up eight days ([f0e01e7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f0e01e74e915419fee3478fb4fb8d6e1687683e0)), refs [#1690](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1690)
* **api:** the forecast is empty for account ids with capital letters ([#1824](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1824)) ([72b3db4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/72b3db4ff8a4fb071bec1da21fe91720259bd547)), refs [#1691](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1691)
* **api:** the percent chart and snapshot list merge different quota pools ([438e96c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/438e96c6e1cb30f324a289df7ad81460abd8194e))
* **api:** the percent-used chart ignores the end of the selected range ([7c833b0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7c833b0b3b5c4dfbaafbf6b58ba70d05494b0405))
* **api:** window detail shows whole-day model totals instead of the window's ([83ebcbf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83ebcbf804c639056ae2521aff78978a24de5012)), refs [#1668](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1668)
* **auth:** recover browser login after DB_ENCRYPTION_KEY changes ([351d326](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/351d326379b515c117dadc7bd306952e5a2c0e84))
* **chatgpt:** the old bearer is used for up to an hour after a new session cookie ([ac1eb60](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ac1eb605f15f54420fe1b2d5402ab7cd6b086b7e)), refs [#1675](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1675)
* **collector:** a failed optional request removes that request's cards ([1cf12b7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1cf12b7c5c927946683afb221c0a421bbcd04329)), refs [#1674](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1674)
* **collector:** a timed-out credential source deletes the account's live cards ([e5c7c2f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e5c7c2f371a639137d3d09b8229c1dc0ca8a0da9))
* **collector:** a zAI or Kimi Coding outage is published as a healthy card ([bbe05d7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bbe05d7e24602502ab1c175453e1441cd19d9ca8))
* **collector:** collect and reset can fail when accounts change at the same time ([30ad417](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/30ad417da5e18bfaf7ecd4cfdca6fd0c157dbd59))
* **collector:** stored credential sources ignore the poll interval and 429 backoff ([4d506a9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4d506a9daaa8058e668079927f2430b556804004))
* **collector:** turning off every collection strategy still runs the primary one ([9ffe8b1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9ffe8b1a936df0ea824814f6c784458544263d9e))
* **credentials:** clearing a session cookie with an empty string leaves it in use ([c375590](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c375590eab69650e415bc1c4ca4f0a67a45eca41))
* **data-health:** an interrupted window rebuild permanently loses closed windows ([792097a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/792097ab665dc41e278a21d2ca0e43a175dc5dd6)), refs [#1684](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1684)
* **data-health:** continue a capped OpenCode console backfill until it reaches its target ([#1757](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1757)) ([9a463f6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9a463f601fa75c0ae17d35459e4f485cae012ff9))
* **data-health:** do not report cloud sessions that have no repository ([#1770](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1770)) ([c9bb0ff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c9bb0ff2697c6c5c2787ff2749b96198626857e0))
* **data-health:** reassign and legacy retag can leave rollups and windows stale ([1a969df](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1a969df562b226d91b56a0a037f146fbecccdd85))
* **data-health:** repair OpenCode console events that count reasoning tokens twice ([eb58293](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eb58293f1f65260117e206cd49803aafdfb3639e))
* **data-health:** repair stored Codex events that count reasoning tokens twice ([#1813](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1813)) ([ed9f9fc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ed9f9fc81c24881d4e79289fe356490e8ad5323c))
* **data-health:** rerunning reassign or legacy retag after a crash does not rebuild stale windows ([1391043](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/13910436b7bd29de65888d59f5d240dca3b93f53))
* **data-health:** stop project label findings from coming back ([#1766](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1766)) ([51e6add](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/51e6addd5ae09637f2f20fdaf3795285c230d792))
* **fleet:** a bracketed URL host in a log line drops the sidecar's fleet update ([2f76065](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2f760659acb062121f29ca365637a93789c59024)), refs [#1700](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1700)
* **fleet:** read the verification tag under the identity lock at ingest ([#1764](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1764)) ([0e2b025](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0e2b02579d79a8763192b4e976ee3041528ffb65))
* **fleet:** removing inactive sidecars leaves device keys and credentials active ([7cbe551](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7cbe551f4800c43ad55cc2f1187582d2a0dc5cf9))
* **github:** cards are dropped when the response has no reset date ([d0a7197](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d0a7197aa2ddd02bd8ed80465051f0dbbcf244c8))
* **github:** the collector files a second token's quota under the first login ([9e77318](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9e77318ba99427f95b8efbb76102a139fa950dc8))
* **grok:** interactive TUI sessions on Windows write no updates.jsonl, so no usage is scraped ([e11db52](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e11db5248112668cd766e9fd2bc4852105a41c7c))
* **hermes:** slices that differ only by billing route share an event id ([db7b334](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/db7b334580f4fa3e0e3153b14857a3a34020e77a))
* **hermes:** usage is marked as sent before the server accepts it ([64af2c6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/64af2c67cb2dec08ff569169069a8424464b3b75)), refs [#1662](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1662)
* **ingest:** events of a merged-away account bring it back ([46132f3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/46132f301c6537d4e1eba5faa44c01a7d2062dbd)), refs [#1664](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1664)
* **opencode:** a second console outage deletes held usage from the first one ([b538073](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b538073bcc742d922e93a7e486166fbd5ca72092)), refs [#1658](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1658)
* **opencode:** detect an account switch behind an opencode cookie ([e1a17f6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e1a17f6d5e0bbf678ccc3e73edf8939442b183c1))
* **opencode:** investigate whether console rows count reasoning tokens twice ([7691bde](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7691bdea7938776c06159e34e5a115754ba65a90))
* **opencode:** v1 messages read while streaming are stored as zero for good ([3973875](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/397387526e9efcf233e9f07c4bbedd8053444421))
* **pricing:** a recost turns OpenCode estimates into reported costs ([160bb91](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/160bb91b75d301eb9c19c967d884666d3f0a233e))
* **pricing:** price MiniMax-hosted DeepSeek-Flash ([#1758](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1758)) ([73ea427](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/73ea427c8523c5a04f86c7692549456904173595))
* **security:** audit every admin mutation that SECURITY.md promises ([4bd12ff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4bd12ff94e6e1d29d376ce636c15ea19ca2ae0a2))
* **security:** cap request bodies before authentication on every route ([f4d888d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f4d888d99302db81ccefbac2841d0ee05b18da6d)), refs [#1671](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1671)
* **security:** handle non-ASCII admin keys and signatures in constant-time comparisons ([#1740](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1740)) ([55f2d76](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/55f2d76c1467bbfe3810babfd8468eb30ced6cf6))
* **security:** rate-limit failed admin keys sent in X-Admin-Key header ([#1741](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1741)) ([5fe460e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5fe460e9961caf8b9ad1e72013f7c0ab1006a4d2))
* **sidecar:** a credential change during a long cycle leaves two collection loops running ([67edb98](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/67edb98aa47418416043c2fa4e64e6da79c492c6)), refs [#1726](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1726)
* **sidecar:** a custom login directory turns off session names and Claude telemetry ([2611022](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2611022a7e113a4bbb9682808479d6c0704f7b9c))
* **sidecar:** a failed repository lookup leaves a directory unlabelled until restart ([a0cd434](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a0cd434a92f3957ac2ff6bd233a35d1ed28761aa))
* **sidecar:** a failing source report leaves GET /sources without a response ([b520b37](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b520b37fcaec0fe7ed813374bf1f13332c7a181a)), refs [#1857](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1857)
* **sidecar:** an exception before the cycle's try block silently ends collection ([b21a40f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b21a40f3d77eb0ce9e41e40eace0f00da8c53b50))
* **sidecar:** an interrupted Linux/macOS self-update leaves a truncated install ([2006340](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/20063407a930ba6999f4e1284c6961a527d04242)), refs [#1694](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1694)
* **sidecar:** Chrome and Chromium cookies on Linux can never be decrypted ([0a7b619](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0a7b619dc12d781aef0f0a92ca7c770622cdf558))
* **sidecar:** Codex and Gemini turns are lost when a log file is unreadable for a moment ([cc1d4af](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cc1d4afc9339c6ab75a8a08105fc6b580373d176))
* **sidecar:** Codex reasoning tokens are counted and priced twice ([9dfb61c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9dfb61c7d068aac7b2475afa29c8afb2d3ea8b57))
* **sidecar:** keep the event watermark in the config dir and tie it to its server ([a8ee24e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a8ee24e0a225418c71a664c711fce6eca04afc89))
* **sidecar:** make the xAI keep-alive write-back safe next to a running Grok CLI ([bacf799](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bacf799caefd6440983de4e3eeaddb3784e4172b))
* **sidecar:** one event with a future timestamp stops collection until that time ([7b95c1c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7b95c1cd73cbbb053647e2a84014273cafe83d0f)), refs [#1679](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1679)
* **sidecar:** one idle connection freezes the tray settings server and blocks Quit ([a2e6580](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a2e658096710efc953210585413ead073c63673e))
* **sidecar:** one malformed record hides the rest of its log file ([382bc9a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/382bc9a7b73ac8a62dcd694d7acf77362019f805)), refs [#1681](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1681)
* **sidecar:** other local users can re-point the tray sidecar through its settings port ([3ba509b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3ba509bb3ecac53cddadcaa3f2f9c8408b74b624))
* **sidecar:** parallel Codex and Gemini sessions can lose events behind the shared watermark ([0ead666](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0ead6664d4e172dd7cc2bda2689d78c4ef8e8045))
* **sidecar:** part of an unusual git remote URL can be sent as the project name ([dfa1346](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dfa1346a8f4b4ffe57ebc5471605c1b1b673b70e))
* **sidecar:** restart the Windows tray sidecar after its process dies ([b10095e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b10095eb87d32534de7a79b533a69184d1e70779))
* **sidecar:** say on the settings page that Runway cannot renew a protected Claude Keychain login ([56b3936](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/56b3936368b7f911712de24bb2273fd0ad8928f3))
* **sidecar:** signed requests fail after the host clock steps back ([b91a5e2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b91a5e2a6671fc3c8d0a2a86d49d9ac3e5535e2a)), refs [#1696](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1696)
* **sidecar:** skip Codex token_count records that repeat the previous one ([22be20f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/22be20fef3ff4a4f588c9e5b3a2ce55eed3d58d0)), refs [#1716](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1716)
* **sidecar:** stop re-posting queued payloads the server permanently rejects ([c5d1e9c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c5d1e9c4ca371f6f1a87b3ed9b2fa892994cfb3e))
* **sidecar:** switching a CLI login moves the old account's usage to the new one ([9dc6473](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9dc6473382bd4eaf417d1db0b75d492f70351e35))
* **sidecar:** the Windows tray tooltip exceeds 128 characters and skips the menu refresh ([c7de513](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c7de51362545b10d6555065f4aba376463abdefb))
* **sidecar:** tray pairing ignores ca_bundle and tls_insecure ([3b3b6ff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3b3b6ffad9a245e6053ba0c4f72b8365a440f981)), refs [#1728](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1728)
* **sidecar:** turning off Launch at Login on macOS can kill the tray and keep the login item ([9adb79a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9adb79a2400e735436d0e364325fa00a14421ab9)), refs [#1698](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1698)
* **sidecar:** two sidecars starting together can both take the PID lock ([9225d93](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9225d9349f6d9286b4d13c1f4afe34a65b84d1c5))
* **sidecar:** xAI keep-alive discards a rotated token when saving it fails ([de5925a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/de5925a3afeb079322e76bd55455291a4f153e40))
* **webapp:** archived cards link to the wrong account when the id has a plus sign ([1cc52d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1cc52d46b51b8c1d452545f6276f573638f93a69)), refs [#1731](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1731)
* **webapp:** clear the project, model and branch filters when switching account ([#1763](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1763)) ([e8069d0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e8069d091683396627110cd3199120ff839e7c39))
* **webapp:** clearing the timezone, browser or poll interval is reported as saved but ignored ([90b6434](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/90b64340d0d211bab635a1cb01ee71122082087c)), refs [#1673](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1673)
* **webapp:** Console organization load button loses focus, making its test flaky ([01dda77](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/01dda77de6e7ca58b0a02149a09ca4a2bd67ceaa)), refs [#1799](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1799)
* **webapp:** cost rankings show no usage when all cost is provider-reported ([001f3d0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/001f3d0d0590c7b81876dcc4d0ffa043be69c9df))
* **webapp:** failed requests are shown as empty results ([0105b32](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0105b328866be7d0e38361b9f92dd7f0ab5179bc)), refs [#1705](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1705)
* **webapp:** History hides windows past the first 50 and does not name the quota pool ([8c23393](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8c233939dbe09865c67009f0545a33f6a94ef4a2)), refs [#1793](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1793)
* **webapp:** Home and Settings overwrite each other's provider order ([60fac18](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/60fac18d8178aff335092e12e4bac8709e806a00))
* **webapp:** Insights totals ignore the selected source ([8d242a1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8d242a18d180f0a7c75ec2664d107cc4dbf85c3e))
* **webapp:** make the window split follow the selected quota window ([#1781](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1781)) ([1c5e5f1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1c5e5f1f5e9429a2009a5e9e590860921e44699a))
* **webapp:** one failed settings refetch closes the app and discards input ([1eab9a3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1eab9a3b649660edaea3caec01697c1360688612))
* **webapp:** saving System settings after a failed load resets sidecar defaults ([432fe5a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/432fe5a0a7ebcd88830991935179b2c4b51a407a))
* **webapp:** settings actions report success or drop input without doing the work ([21cc292](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/21cc292f8d1a6a7fe1b10b5f135a3522bfe0137d))
* **webapp:** the History chart tooltip shows raw UTC time ([4e1e5c6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4e1e5c6caebccad98ac6ac1e31c1c8d931a4e50d))
* **webapp:** the provider page refetches its heavy queries every 30 seconds ([3b13989](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3b13989024d92ce2c8925bfde39c675df50d7d20)), refs [#1704](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1704)
* **webapp:** the provider page shows and changes another account when one is archived ([023db29](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/023db298a3135e6525916ff9b04a64b284c29c36)), refs [#1672](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1672)
* **webapp:** the Prune snapshots control in Database cleanup does nothing ([c79f6b5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c79f6b5ebc99426035ab2c74b996dacd06cca668))
* **webhooks:** editing an alert that already fired can silence it ([c9e3427](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c9e3427483e409212648e80a49077b66a7f23fd3))
* **webhooks:** quota alerts never fire for cards that only report a percentage ([1c9c624](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1c9c6249a7bab947cbd6ae79007697fce0738929)), refs [#1669](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1669)

## [3.3.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.3.1...v3.3.2) (2026-12-24)


### Bug Fixes

* **security:** require explicit opt-in for forward-auth identity ([#1756](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1756)) ([3c2eea0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3c2eea01a25452bc5313ac50c649781eb69ec1e8))
* **webapp:** escape chart tooltip labels with format.encodeHTML ([#1743](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1743)) ([347f2fa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/347f2fa7aae6e936ba2a0ceb305bc1fe2de67242))
* **webapp:** reset page number when switching provider or account ([#1742](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1742)) ([8b64f89](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8b64f893d7ef250b0fb6ef46220105212fa64fd8))

## [3.3.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.3.0...v3.3.1) (2026-12-23)


### Bug Fixes

* **security:** separate rate-limit proxy trust from identity trust ([#1745](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1745)) ([e8cf076](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e8cf07613d0844cb0052e279584115830e4efb0f))

## [3.3.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.2.0...v3.3.0) (2026-12-23)


### Features

* **github:** read the Copilot CLI keychain entry and honour COPILOT_HOME ([b9c6658](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b9c66581411750d66325ce44337eef5067880d29))
* **pricing:** add Sonnet 5.6 and Opus 5.6 rates ([#1639](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1639)) ([b02bf9e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b02bf9ebecd38408b15af7c1741490b419ba55ec))


### Bug Fixes

* **sidecar:** investigate intermittent Keychain transport shutdown deadline failure ([a657fec](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a657fecf915edbd4c2ec73756f5220cd7b5473ce))

## [3.2.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.1.0...v3.2.0) (2026-12-22)


### Features

* **data-health:** replace sidecar OpenCode events with the console log for accounts that had them before ([#1597](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1597)) ([312c02b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/312c02bea69e97883234ad38d374e98edebfe0d8))
* **pricing:** price Gemini 4 cache writes from 2027-01-12 ([#1595](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1595)) ([a2fe70c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a2fe70c86da5d10f91f9e9db79e14aeefd452fef))
* **sidecar:** name console OpenCode sessions with their Hermes title ([#1589](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1589)) ([c6ce980](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c6ce9809b8ee6921687682363e5b8596393b3f51))


### Bug Fixes

* **demo:** seed sidecars at app version and disable live version checks ([93090a6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/93090a680c975a3823ea8b69997de7aa7bb67489))
* **security:** except the unpatched Pillow ImageMath crash until 13.1.0 ([#1628](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1628)) ([661a438](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/661a4384d8d038d20d0d88b946e8fb79e1f51857)), closes [#1627](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1627)
* **sidecar:** read Antigravity cache-read tokens from root.1.4.5 instead of model enum root.1.4.1 ([4e08ae6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4e08ae60a5c1f0071d7611ac4033ec5f675503f8)), closes [#1590](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1590)
* **sidecar:** separate renewal worker denial state from read helper authorization ([83725b1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83725b1569a000f8da46037efa2e03e842383fea))

## [3.1.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0...v3.1.0) (2026-12-21)


### Features

* **hermes:** name Hermes sessions from their title ([#1565](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1565)) ([2f99951](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2f999513853cd1194c5a4e4a4eae63e2bae26b13))
* **opencode:** read each account's console request log as exact per-account usage events ([#1572](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1572)) ([0d7b934](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0d7b934b76aae370922e5971d53fd61bc0c91d17))
* **opencode:** read the console request log with the account's workspace API key ([#1573](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1573)) ([59995bd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/59995bd1a98ed29ffb7b11a4f8ebbec29fd7ffc9)), closes [#1568](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1568)
* **pricing:** add Gemini Helium rates ([#1582](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1582)) ([fc7fdf3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fc7fdf359db93c8d23cd0937f9717154632f05a5))


### Bug Fixes

* **fleet:** sidecar event batches no longer fail with 'database is locked' while the poller writes ([#1561](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1561)) ([3c5ba12](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3c5ba126480b45237f07bf2c059a7f300a4c96b2))
* **fleet:** take the SQLite writer first on the other read-then-write ingest paths ([861b0d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/861b0d45e10a22cee26a5661f199c94a834b460c))
* **ingest:** hold Hermes OpenCode events when a second account exists ([#1564](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1564)) ([2d6c620](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2d6c6209aa14c7f513be0a1fac61f4a297845de4))
* **sidecar:** test_shutdown_interrupts_active_io fails intermittently under full-suite load ([fda27bd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fda27bd7127041de0a254c01f9ca9f5185e1087f))
* **sidecar:** tray app reports the server's auto-update flag to the dashboard, ignoring config.json ([1e5162a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1e5162a9875293fca6a4c05d3220d3492b51a0b8))
* **webapp:** charts stay at their old width when the window narrows ([f241a3b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f241a3ba2c096bdfba14dfbb5dfc6f2535393032))

## [3.0.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.21...v3.0.0) (2026-12-18)


### Bug Fixes

* **fleet:** refresh the release check before Update all queues sidecars ([a2a9732](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a2a9732d88d69e42d5405d3004e3440cf53f22ee))

## [3.0.0-beta.21](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.20...v3.0.0-beta.21) (2026-12-17)


### Features

* **pricing:** list unpriced service tiers in Data Health ([abeec3a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/abeec3a51949f5c157152da44953104bed5431b4)), closes [#1516](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1516)


### Bug Fixes

* **security:** pick up the shadow fix and except CVE-2026-119586 ([#1526](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1526)) ([3c03c8a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3c03c8aef101093c3ca6284c4ebd4094c5124f39))
* **sidecar:** clear the Antigravity collector's Keychain block after a successful authorize ([c15d7ba](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c15d7ba2813f8d7be5cc9d4056bc448c03924833))
* **sidecar:** keep MiniMax Code's default session workspace out of project labels ([a101217](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a1012171a731bbcc65e8cf579196586ac31aaf74))
* **sidecar:** log the daily update-check result and why auto-update did not install ([c677b69](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c677b69faa075f98b0185097c53483cd377e232b))
* **sidecar:** log why Keychain authorization fails and say when a run is already in progress ([ff0d0ab](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ff0d0ab3d72b5f6914024004f53103e1f3b84fff))
* **sidecar:** offer newer stable releases on the beta update channel ([a408544](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a408544b6c733dd014f16285c8864f22a9ff5e73))
* **sidecar:** report a full disk during self-update instead of retrying and failing silently ([cb741bb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cb741bbf3e332f384ff1876010d675b0b7367cbd))
* **sidecar:** restore the install when the self-update swap fails on a full disk ([59164d5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/59164d5cc65a58a69c63724a62e3570456f5ed7e))

## [3.0.0-beta.20](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.19...v3.0.0-beta.20) (2026-12-15)


### Features

* **auth:** scoped read-only API keys for /usage ([#1464](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1464)) ([bdc3881](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bdc3881e07a635861d79c21e042cebb72998d8f0))
* **data-health:** merge Windows project labels that differ only in case ([b23fa73](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b23fa739dfc84b05a4e0a5c2def62112f3c5bd19))
* **gemini:** resolve a Hermes event from a related provider's credential ([2add349](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2add349c974961dcde436c14c5cb95e890da4ccf))
* **pricing:** add GPT-6.3 Astra rates ([#1511](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1511)) ([74d9a66](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/74d9a661a16d807b23853cc7d1b33831a6f201be))
* **pricing:** price fast-mode and batch usage at their own rates ([#1515](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1515)) ([9c26501](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9c265017906d33d95bc0d34c118cc83ababa8b55))
* **sidecar:** record the Codex service tier so fast-mode events are identifiable ([#1514](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1514)) ([8335cc7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8335cc72ee654203ce9dd3b10ff64d779eb47e17))


### Bug Fixes

* **ci:** rescan baselined docs/ files in the local detect-secrets hook ([b4ccfe8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b4ccfe8dedeb8ab5f33a791e639abfae0866d160))
* **credentials:** rank siblings by their live bundle when judging a superseded failure ([#1443](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1443)) ([293d563](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/293d563da1876ff9fccd3c9a52056caafae9cab4))
* **db:** never make a database checkout wait for a pooled connection ([#1481](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1481)) ([08477dc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/08477dc447929d884df9cdf4f760d362d0c773f1))
* **deps:** pin opentelemetry-api to 1.45.3 ([#1461](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1461)) ([cdfa164](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cdfa16431cbb52daa09397c57eb204e492259875))
* **security:** cached apt upgrade layer keeps the published image on an old glibc ([f5d9d03](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f5d9d031c5c85fde5328853a77da2e4fa773b730))
* **sidecar:** send Windows working directories in their on-disk casing ([7c68f9f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7c68f9f20369dbab74e69a29ce71851d6f3c9d1d))
* **sidecar:** the PID lock cannot tell a recycled PID from a live sidecar ([8893f55](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8893f550c93cb474342efaa1b02f985764de8d51))
* **uiux:** make the dashboard's alert-channel banner deterministic in visual checks ([#1463](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1463)) ([1289c19](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1289c19cc66541fa36f0594ffc1b6f3ab5fb06bd))
* **webapp:** portal the provider account menu and merge Archive into Remove ([#1452](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1452)) ([88884ea](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/88884ea1ab07173db04d7d2dec996acd912b0cdf))
* **webapp:** turn on no-floating-promises and no-misused-promises ([20dad07](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/20dad079f76725448a1f79e0bed5cb34b9e65637))


### Performance Improvements

* **fleet:** the pending-events page still scales linearly with the backlog ([2d4be53](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2d4be5305bab19beb6b18c612e8846e476232c41))

## [3.0.0-beta.19](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.18...v3.0.0-beta.19) (2026-11-29)


### Features

* **accounts:** set up a Claude account before its credential exists ([#1429](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1429)) ([4494f1c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4494f1cb7d75db89acbb7d46457c36998d0a4da4))
* **claude:** collect remote Cowork (ccs) sessions discovered by the macOS sidecar ([#1398](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1398)) ([2b2ac0c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2b2ac0c11d276fb66b771478421e29796da2206d))
* **claude:** find remote Cowork sessions started on the phone or web ([#1400](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1400)) ([540a22e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/540a22eca2c85170913914d15f8d21265278c946))
* **claude:** store the call type (query_source) on usage events ([fe5d54c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fe5d54c83ad0f48ba53831b790b603198b6cda76))
* **credentials:** derive why a stale card is stale (no credential, credential failing) ([6775ebc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6775ebcb35619688572e1f168d3f380f6da73921))
* **data-health:** snapshot database before maintenance scripts write ([16b31fc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/16b31fc27ae125116b256463a40be5bcf2577abd))
* **fleet:** show a sidecar's Safari Full Disk Access to-do in Fleet and in the remedy text ([f67b460](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f67b4600eec8f1f967d4445f6dece980629e8a8a))
* **pricing:** add Gemini 4 Hydrogen, Carbon, and Neon pricing ([#1380](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1380)) ([8af8aa7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8af8aa77cf51eec3fb724e0f19acc149d5373cf3))
* **pricing:** add GPT-6.2 Astra and Sol rates ([#1378](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1378)) ([a33fa63](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a33fa63b0332502136969785fc80694766769be5))
* **sidecar:** capture Claude Code side calls from OpenTelemetry api_request events ([83cc131](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83cc131eb3fd70381a5a8de0687f341049732bd9))
* **sidecar:** opt-in setting that enables Claude Code telemetry for the sidecar receiver ([35e0454](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/35e04544682152b45d66f66d6789c4ab71015916))
* **sidecar:** say when an update invalidated Keychain access and offer one-click re-authorization ([ba58de2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ba58de22e2c018db213a9f438f39b0349de77a18))
* **visual:** add an Insights scene to the screenshot set ([#1434](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1434)) ([44830a3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/44830a31ae089557ea40f6e2248fa6a28a8a30ff))
* **webapp:** show "No credential, reconnect" on a stale card instead of a bare "Stale" ([7a847df](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7a847df795fc829c20619e84ae3859651e4c023d))


### Bug Fixes

* **accounts:** choose the Claude organization of a server-held claude.ai session ([#1431](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1431)) ([d20e0f4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d20e0f48e68dc9ce7a8b668aa260e9c2fb04dbb9))
* **accounts:** prove a Claude credential the server holds and make it the account it belongs to ([#1428](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1428)) ([0f5eb51](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0f5eb51426253dbe7c9cb1b51ab348ea5bc95e36))
* **claude:** align origin classification and Fleet read-only handling ([#1411](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1411)) ([c01e20a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c01e20a1998ac0d0c29c9a712cedab8b706864d3))
* **claude:** bound checkpoint lock waits when timer sleeps overshoot ([#1410](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1410)) ([25352c6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/25352c62c715036f3529c4294bfc50be99522efe))
* **claude:** detect a Cowork transcript rewrite in the middle of consumed history ([#1408](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1408)) ([e986756](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e9867564d216bdfb9d65b9a65fb67a882b625bca))
* **claude:** detect a mid-history rewrite of a growing CLI transcript ([#1412](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1412)) ([3f20ed5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3f20ed5e4752ac7eb9a21318454c9df358e0b2bf))
* **claude:** extract advisor-tool usage from usage.iterations as separate events ([94d16c7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/94d16c7a49954f246d9822eb38bafa00dfb3c60c))
* **claude:** fetch remote Cowork hints however many requests the list took ([#1399](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1399)) ([10fc955](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/10fc95595de3f86aa221de65580a31252e0168f3))
* **claude:** let a checkpoint archive wait out a concurrent write ([#1417](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1417)) ([0fb9f2b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0fb9f2b3af60020de36feb9b572c0d35ee260752))
* **claude:** read cloud histories with large pages instead of failing the cycle ([#1401](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1401)) ([c8bea69](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c8bea69e19e51a0bbe47150bdc5db9a3257c6726))
* **claude:** read the request id from the transcript record, not from message ([9d82b8c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9d82b8cc101b66ecb6ebe71b5f867e295075c140))
* **claude:** refresh streamed usage across collection cycles ([fe37b35](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fe37b352e73524b53d77e85c0031462981e434ba))
* **claude:** retry a checkpoint write connection's setup statement while a commit holds the lock ([#1420](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1420)) ([ae7f15a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ae7f15a27f816245113f3459934b4f1501c333ab))
* **credentials:** find what retired the Console credential on 2026-11-14 ([789e9bf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/789e9bfa639b87ed68d727366e334aa46f6bdb80))
* **credentials:** show a source's failure as superseded when a working sibling answered since ([#1436](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1436)) ([389c5f0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/389c5f0e746c716a4aee474e70b273b214254460))
* **dev:** run worktree checks with the main checkout's venv instead of a linked one ([#1423](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1423)) ([aea3259](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/aea3259f6e0c6446a2e89f01ba71c4962cd36dcb))
* **sidecar:** decide edge updates from the platform asset's build, not the edge tag ([#1374](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1374)) ([8ba3782](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8ba3782ff364780dfd4856e239f35499d5dcbac6))
* **sidecar:** don't reinstall the running edge build when its platform asset lags ([#1368](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1368)) ([b33b0bb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b33b0bb16b8de149a31b937e730afe0534243e3e))
* **sidecar:** keep the "Authorized" state after a restart when the source is already delivering ([c973a61](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c973a61e12463d90b2913337d14f5bdef075552a))
* **sidecar:** key the re-authorization notice to the Keychain helper, not the app binary ([#1416](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1416)) ([42cbd0b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/42cbd0b945efcdff2102c565388498f28b4243ae))
* **sidecar:** log a failed update check at INFO and name the GitHub rate limit ([46e26bd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/46e26bda425ae7a717c93cce02e61cbcf0105cc4))
* **sidecar:** log and show why a Keychain source is blocked (denied, timed out, unavailable) ([d0c69c5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d0c69c5645684af692710d317f235c128b99b257))
* **sidecar:** read the GitHub CLI's active-token Keychain item on macOS ([#1418](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1418)) ([17327f6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/17327f6cb9d2b33b9ccbd23b86c8d71ec66a4fa0))
* **sidecar:** say why a source sync was not accepted instead of blaming the server ([2c7d35a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2c7d35a77302f2de0325ad44fb30d5e06c5c2842))
* **sidecar:** skip pushed events without an account when settling Cowork checkpoints ([#1419](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1419)) ([42711e7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/42711e7a8b8676d3bea8ab11e697b24972f5e183))
* **sidecar:** stop counting Claude Desktop Code calls twice from telemetry ([#1404](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1404)) ([df820f7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/df820f74a855569176831fc411c6351885bfdcae))
* **webapp:** fit the Insights header, project tabs and stat tiles on a phone ([#1438](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1438)) ([a782ff7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a782ff71550d5e7796f2025625e479e99b9e3314))
* **webapp:** lift the phone "Add provider" button above the nav and keep monogram tiles legible ([#1430](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1430)) ([bf807e8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bf807e8f7e3f747bbafc6eb1512f29eef692fc66))


### Performance Improvements

* **ingest:** upsert an event's rollups with one cached statement ([#1403](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1403)) ([55f6769](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/55f676956620da066e09002aa473997bd0712b7e))

## [3.0.0-beta.18](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.17...v3.0.0-beta.18) (2026-11-17)


### Features

* **pricing:** add Fable 5.2 rates ([#1314](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1314)) ([a223293](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a2232939384e9504cac2d53b7ff400b41824838b))
* **sidecar:** tell the user when Safari needs Full Disk Access, and ask on first open ([c1e75b7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c1e75b7fbbe3323b8d70b4591362493db5932c2d))


### Bug Fixes

* **accumulator:** drop default-account error cards nothing has rewritten for an hour ([#1322](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1322)) ([910833b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/910833b30a5289becacdcc00b97add071e6e2f2f))
* **claude:** keep the final streamed usage of a message when extracting output tokens ([c6882ee](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c6882eec33d1f595548ea0adb962e2c723eab02e))
* **collectors:** keep the current collectors when the provider config load fails ([#1321](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1321)) ([ef9468d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ef9468d10a05fed6d79c925cd71093fd8c338ad7))
* **data-health:** add a check that retires stale default cards next to a live real one ([#1323](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1323)) ([c68ed0a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c68ed0a4f7a4e44fe0588c5bf12b8674bf688aa5))
* **demo:** isolate random streams by seed section ([28e93b4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/28e93b48e4d8b624f950f4e37196a6aaebe3bbda))
* **sidecar:** don't offer Keychain scrapers for browsers that are not installed ([51ba69d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/51ba69d798a6b9e07ca5f4177eb7deb8bf95bae3))
* **sidecar:** isolate Keychain reads in a stable native helper ([da3e7bd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/da3e7bdc9618cc0d40524e822ca74d08fb766e8d))
* **sidecar:** keep LF line endings when a renewal rewrites a login on Windows ([#1313](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1313)) ([92b5d86](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/92b5d86e9e02d8101221e2e572f1e25302031e41))
* **sidecar:** treat MiniMax Code os-keyring logins as legacy, not unsupported ([#1315](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1315)) ([ebb2fda](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ebb2fdaf11d75e2101b627b2da516e06e65e02f4))

## [3.0.0-beta.17](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.16...v3.0.0-beta.17) (2026-11-11)


### Features

* **claude:** compare local scraping with the cloud usage block for bridge sessions ([f18df1b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f18df1b58ac1600f56afeaffba3fd11c8ca36d66))
* **claude:** enable the cloud-runner collector from the UI instead of an env var ([a6506f0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a6506f047a2dd5d5bf1646e3b22baec7202138a1))
* **claude:** feed the bridge-session comparison from the live session list ([52e2286](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/52e228635bada12281f3f131ef4d97a4fe65f604))
* **claude:** surface cloud-runner collector health in the app ([3d3b681](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3d3b681d9a8f0eb16f8cbed9fe9af36a8fb2c47f))
* **data-health:** log how long a locked batch waited, so a stuck apply can be diagnosed ([fdec264](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fdec26462854734df324624e53f2b4631f1e546e))
* **fleet:** show session names in the top-sessions card ([f0f4237](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f0f423735ca5d412870bb3466791a77d7b2f229f))
* **ollama:** report the plan tier and the free-usage model list ([1ff627d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1ff627da521c8760abc1de86603ebf46381c31ad))
* **ollama:** show allowance spend that no tracked event explains ([53e9503](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/53e950325411254073d75939d6af379f046aadf9))
* **pricing:** price Ollama Cloud models at ollama.com/pricing rates ([7e2cad6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7e2cad60403481c0d0f1609f832dd29f6484b478))
* **pricing:** time-of-day rates for DeepSeek peak hours and Ollama off-peak ([eea53d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eea53d472fdb12fbc7cf898f1d10f84b9c86a27f))
* **sidecar:** add a structure-only reader for a Kimi Code data directory ([f2c3455](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f2c34559b4b3ef11afa8fc9b8681c8ab48f84e51))
* **sidecar:** keep the MiniMax Code login alive ([#1308](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1308)) ([8c9b18a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8c9b18ae317531758b7054b13668bd7c954efb5d))
* **webapp:** show the session name on the recent-session cards ([#1256](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1256)) ([71c31e7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/71c31e7d6eaf5641b981065c600f1c1f3249fcfa))


### Bug Fixes

* **ci:** make the app module-boundary test match its allowlist on Windows ([#1298](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1298)) ([8210547](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8210547e003e8e63af53ab2296fd4d3abc811de8))
* **ollama:** read the cookie's account from the profile page ([#1300](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1300)) ([28000e5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/28000e55d0464e4b846bf9c96f5a5974a107c13b))
* **ollama:** read the credits and monthly usage from /dashboard for cookie-only accounts ([0e46d38](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0e46d384926850913f08a9f21e63349d3037bfe1))
* **ollama:** report that the settings page no longer shows the allowance ([#1297](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1297)) ([d02cc92](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d02cc923f1f4220a080fb8757643d52dfc02dfc8))
* **security:** do not forward session cookies to a different origin on redirect ([7351e7e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7351e7eea8f0f1939508b0973c01dbe3afa42328))
* **security:** record unfixed Debian image findings instead of failing ([#1220](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1220)) ([d7c18b2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d7c18b2bc9650d16df9c9a422245b919922a6f37))
* **security:** retry the DNS helper's UDP port reservation on Windows access-denied (WinError 10013) ([9ca959d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9ca959d833284ec034ad55fb73def53ae0a002be))
* **sidecar:** normalize the providerID before the OpenRouter gateway fold ([f3d1ddc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f3d1ddca58c7b2109839508bac237e9c4d63093f))

## [3.0.0-beta.16](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.15...v3.0.0-beta.16) (2026-11-02)


### Features

* **claude:** collect cloud-runner usage from session history ([#1076](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1076)) ([73abe84](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/73abe8452ec6931978c0c799ee83c2b8714006ab))
* **claude:** derive cloud-runner usage events from session history ([#1074](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1074)) ([b730012](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b730012e12ef0425af3fa6999ef9872bc9f5fd4d))
* **claude:** label cloud-runner usage as anthropic-cloud and attribute it to the session's repository ([#1102](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1102)) ([b4a51b7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b4a51b764e955b579ac4eefacda55019454e6b9b))
* **claude:** store cloud session titles as session names ([#1109](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1109)) ([a9d4c49](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a9d4c49a389119c7d4c24613725aadfec062a9bf))
* **data-health:** label a multi-repo cloud session's unlabelled events with its lead repository ([09969fb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/09969fb87257224e41cbbed38b322e2cd18b0278))
* **data-health:** re-price events whose estimate is stale, without a full recost ([#1116](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1116)) ([#1117](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1117)) ([d659896](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d659896b4c508cfff4239bc9fb9fe3720065da63))
* **data-health:** remove the first cloud collector's coarse events ([#1075](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1075)) ([6843642](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/68436429c491493c2af2f939d09c0053ffea6b90))
* **fleet:** merge a re-paired machine from either card, and keep its push counts ([#1053](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1053)) ([a524063](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a524063f8b285aa3ae3a9aa815b68724e98446c4))
* **fleet:** show a paired device's hostname and offer to adopt its legacy sidecar ([#1028](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1028)) ([45d4e27](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/45d4e2724745deb5385490fc4a0abfac1069bbc5))
* **fleet:** store and show session names ([#1107](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1107)) ([bccb1ab](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bccb1abe0351b8d2bc62f453df7b0beabedf09ce))
* **fleet:** tabbed sidecar settings with a compact Keychain sources table ([#1066](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1066)) ([ad88daa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ad88daaca8d7e45839c85d03f10bcc494f4d16ef))
* **fleet:** warn when a paired device never completes a source sync ([#1058](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1058)) ([8d3e16c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8d3e16cdba7756df1e9aa50d31109e311240e8c4))
* **pricing:** price Haiku 5.5 prompts over 100k tokens at the higher tier ([#1106](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1106)) ([e48c9a3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e48c9a34453061d1cb2832c513cf90534de1f15d))
* **settings:** configurable worktree directory patterns for project labels ([#1105](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1105)) ([cb81b2e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cb81b2e900bd3cffb9be9c7788f4b529dbd9fab3))
* **sidecar:** compact Keychain scrapers section with Authorize all enabled ([#1067](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1067)) ([61a0ead](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/61a0ead19154d7ee10e9b39722db1426b9260cfd))
* **sidecar:** send Claude Code session names ([#1111](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1111)) ([8355099](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8355099ec88bee1f4179f330d0250113e5b04a53))
* **sidecar:** send session names from Codex and agy ([#1114](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1114)) ([cb6cb5e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cb6cb5eb90e59444bf27677d2a9c1249b08fd410))
* **sidecar:** send session titles from opencode and MiniMax Code ([#1115](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1115)) ([280b79f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/280b79f15cbbc3f6b27be46431c6ac09b80d7e88))
* **webapp:** filter sessions by model, branch, subagent use and unattributed project ([#1103](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1103)) ([66d9c9a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/66d9c9a7ea1a3491ed837f4be5e1c3e46badd529))
* **webapp:** move the Sessions project filter into the provider Filters popover ([#1098](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1098)) ([b0e519a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b0e519a444e995492862ea2ce0079ef2c31f091b))


### Bug Fixes

* **claude:** keep the cloud collector's catch-up cadence when a cycle cannot see its login ([#1100](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1100)) ([f3f1bc1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f3f1bc1d2d367744858975be28936b873f794d7f))
* **claude:** log each login's outcome in the cloud collector cycle ([#1062](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1062)) ([c5d1969](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c5d1969f68c0cf567a582c23fefdfcadbe72a05b))
* **claude:** name the failing step of a cloud collector sweep in its log ([#1064](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1064)) ([562d422](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/562d42203bb872a949965ba3b4c86e302e885758))
* **claude:** treat an omitted terminal next_cursor as the end of the cloud session list ([#1069](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1069)) ([cbfbb35](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cbfbb35b4a24cccee1ccfe797225564ce46f37af))
* **credentials:** name Git Credential Manager as owner of the GitHub Windows credential ([#1056](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1056)) ([3402af0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3402af03d49b2529d3aa98df198cdbb01a9d1d26))
* **data-health:** classify unpriced events with the reported-cost rule recost uses ([#1152](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1152)) ([1976d63](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1976d635b5da38ebdda1d1b8f9480e91c65b72d0)), closes [#1125](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1125)
* **data-health:** exclude Hermes traffic and prefer stored raw providerID for OpenRouter check ([#1135](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1135)) ([be65f9b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/be65f9ba9ab0ea8067ad13cd2a7745a1e1587f51))
* **data-health:** label a session that moved from a parent folder into a worktree by its repository ([defa94a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/defa94a38ab865275b34ac0c0536f98754ae9220))
* **data-health:** label events from worktree directories (.wt, .worktrees) by their repository directory ([#1101](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1101)) ([23ededd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/23ededda2ede5dcb8d85f2135c473d183317e0ff))
* **data-health:** re-price old events that were billed through the family fallback ([#1118](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1118)) ([#1119](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1119)) ([2d74466](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2d7446642e963aa7b4ceac93cebb3dbd35f1a545))
* **data-health:** retry batch writes on a locked database and explain a failed fix in plain language ([7ca75e5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7ca75e5771028ef0a668200f81298e7ea337db29))
* **data-health:** stale_priced_models uses shared sql_cost for per-event detection ([#1142](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1142)) ([ae8995d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ae8995d78eb9c3596271e21c6a18c19abaf1d61b))
* **docker:** bump python base to 3.12.16 (CVE-2026-115557) ([#1079](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1079)) ([92f05de](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/92f05ded1af532a7954d1e2b5bedbe0f996b4716))
* **fleet:** keep per-source enabled/priority when a legacy sidecar is merged ([#1061](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1061)) ([80b3933](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/80b3933445aaf35e5189b7d4c94c5724979a768b))
* **fleet:** retry on SQLite lock contention during chunked maintenance updates ([#1055](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1055)) ([8e100de](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8e100de4c7eefdf5553cc9f71042841c9084c9bf))
* **fleet:** tell the sidecar when the server failed to store session names ([#1113](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1113)) ([7737fae](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7737fae91d9ecde7b9be7c8ea65ca38b60e25407))
* **github:** read the actual Windows credential target ([#1052](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1052)) ([93cb313](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/93cb313669151e68f6156623fbdea28a35a55658))
* **poller:** keep the Mac pairing hint for keychain and origin-less sources ([#1032](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1032)) ([53e0e56](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/53e0e568c7ec99184350ed6cabedcf8ee7b1a0e3))
* **poller:** say a credential stopped reporting instead of "collector no longer active" ([#1029](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1029)) ([0187864](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0187864c3c96f2397e896821374e9edcf705b01a))
* **pricing:** add the haiku-5.5 row, correct the sonnet-5.5 cache-read rate, warn once on an unknown model ([#1099](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1099)) ([6f09574](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6f09574c16541912c35f8a94d21a72aafbd9e655))
* **pricing:** recost zero-cost events on new seed rows; align unpriced classification with recost ([#1136](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1136)) ([f7b430f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f7b430f14829926f0d101672ae467ace3a620aba))
* **pricing:** seed gpt-6.1-terra and OpenCode-routed MiniMax M3 / Kimi rates ([#1077](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1077)) ([0a90400](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0a90400cc61d92c0be89ce60a1318802839f44f9))
* **sidecar:** keep an authorized sibling when a later member of its Keychain item fails ([#1070](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1070)) ([c34a3ec](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c34a3ecfa3daf0cd600c11f57a1d76c18e3a7201)), closes [#1068](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1068)
* **sidecar:** persist the cwd -&gt; repository cache and find out why recent events still lack project_ref ([#1104](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1104)) ([561b5b1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/561b5b132aaa774f6453c16bbfb2970e060e99d7))
* **tests:** give oversized chat-fixture params a short id so Windows can run them ([#1036](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1036)) ([b540360](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b54036070114dcd9e11ae65bb4aa2595b0c932ef))
* **webapp:** keep data-health group Show samples / Fix buttons inline on long labels ([#1133](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1133)) ([159f391](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/159f39107438b214bb6dbda661e17bbab9b40f74))
* **web:** show machine names instead of device ids, and fit tall dialogs on screen ([#1054](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1054)) ([e85de71](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e85de715db43d9c08ed3179bbed8a3f2f905f48f))


### Performance Improvements

* **webapp:** make the Sessions browser sort cheap ([#1110](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1110)) ([0b9bfcd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0b9bfcdeb16282034bc2e1fa6851b1f88c618b5a))

## [3.0.0-beta.15](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.14...v3.0.0-beta.15) (2026-10-27)


### Features

* add bounded ordinary Claude Chat fixture diagnostic ([#996](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/996)) ([1b72924](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1b72924ae704dc5d4612c03c5e479a4d20c16f7f))
* **api:** let the rankings say how much they left out ([#971](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/971)) ([a05988f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a05988f4e59678a0339d6c123f2ac394eccab658))
* **claude:** accept session_ and cse_ forms of a cloud verification target ([#1020](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1020)) ([73a2650](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/73a2650271c7a0b87aa1c29446fb6d37c14b8c43))
* **claude:** add offline cloud diagnostic verification ([#917](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/917)) ([34946cb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/34946cb114ea754240102117f580f0d20a801a3a))
* **claude:** add opt-in structural cloud-history diagnostics ([#942](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/942)) ([7a6623e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7a6623ecfaef7705221fb713629e27e1196a4d7f))
* **claude:** add source-pinned cloud history diagnostic ([#908](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/908)) ([4d28629](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4d2862933a7e07d5d5eb115d52c5fa99c909dd7b))
* **claude:** collect usage for Claude Code cloud-runner sessions ([#1022](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1022)) ([14feb62](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/14feb62856ebd42f5ec742fe64ae1e8169ed2335))
* **claude:** preserve terminal verification checkpoints ([#985](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/985)) ([c4d2453](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c4d2453a282ec4de758987a9e12f0a64ab2dfee8))
* **claude:** report the cloud-history environment kind as a safe label ([#1000](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1000)) ([8873953](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/88739532c648bf980b06dc5c112ce9dbfe55ba66))
* **claude:** verify complete cloud histories with durable checkpoints ([#972](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/972)) ([f69e1d0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f69e1d05ac7bc916467ab810a629801117cfb0b0))
* **credentials:** show a merged-away account in the fleet view ([2d77d1c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2d77d1cedbeb11982edb067acdb8497496b715cf))
* **credentials:** show that an account was merged into another one ([784a03e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/784a03e78324d7ada7b6b891939d311ec2baba32))
* **credentials:** the merge journals what it moved ([a3139a5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a3139a5a4ec8d80274e3e65a27b8bb0d6c108765))
* **credentials:** un-merge a merged account ([83fd343](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83fd34341ed947160a86bb59d48c43fdc3a4dc48))
* **fleet:** never lose a pending usage event ([#910](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/910)) ([83c5bd3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83c5bd3c6ccc00219936a2f7a9d887f37b2b78d9))
* **hermes:** write the watermark as an append-only log ([#959](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/959)) ([e2c64ea](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e2c64eab33415da21c8eea91ee93e18a75fc0fa8))
* **insights:** rank sessions and hosts, add a last-24-hours range ([9c54290](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9c54290f2517089f6db76e7a46490112a5c1c6a5))
* **project:** name the git repository a working directory belongs to ([#923](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/923)) ([5256eb2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5256eb2ac31c0e4c67263c66f2078359667bd39b))


### Bug Fixes

* **ci:** include copied runtime helpers in image input filters ([#1025](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1025)) ([f44c271](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f44c271125d361a8e2ea47e07f7d96d95cfa7892))
* **ci:** make docs and Hermes native tests portable on Windows ([c0d3026](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c0d3026769a65fed8cd38397cc398852638ab0a7))
* **claude:** accept omitted terminal cursors in verification ([#986](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/986)) ([5fa8a3d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5fa8a3d77bfec3aa9a2d12691215a6a1f573bd7c))
* **claude:** accept read-only Code sources in cloud diagnostic ([#935](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/935)) ([b764a89](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b764a894afe547a1e182c724020fb4a34c30d526))
* **claude:** audit cloud payload usage in explicit v2 diagnostics ([#955](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/955)) ([0154dfe](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0154dfe6940d4f231903190bbb48c903a0d217a4))
* **claude:** inspect failed list boundaries without resuming jobs ([#978](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/978)) ([0d2b646](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0d2b6467d8d992533ab6f8e72da2b0720c742cf2))
* **claude:** read the top-level environment_kind of a cloud session row ([#1019](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/1019)) ([369ea64](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/369ea64bf68441cf75df17d163203ffd261fddd9))
* **claude:** recognize sidecar path origins in cloud diagnostic ([#939](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/939)) ([5d86239](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5d86239cea0d9eb8bc067ba3bb10978f4c6cc451))
* **claude:** retain sanitized rejected-list observations ([#983](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/983)) ([a9fcc21](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a9fcc211f4d7093cd048bfb1d1f5a5a17546169e))
* **credentials:** a merged-away account follows the merge ([d0b003c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d0b003c7dc5149b3a7364ce4ad79f0785681bbd0))
* **credentials:** a retired account holds no credential ([f3d8ad2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f3d8ad2c0121e8ca3bb27d27ec34a78f9b390feb))
* **credentials:** read an expiry's unit from its magnitude, not as milliseconds ([#899](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/899)) ([0e0cf7f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0e0cf7f954dd7e96d5c98cc64c620fe704a22472)), closes [#779](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/779)
* **demo:** test the scratch-dir lock only where there is one ([#979](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/979)) ([0f76026](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0f760266c5bea99ebc72d79870afc9e87a1a2e5b))
* **fleet:** schedule Hermes event collection on every poll ([#930](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/930)) ([35e497a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/35e497ae7e52ed1df12f831774c3c006ea9a08f6))
* **fleet:** schedule MiniMax Code collection on every poll ([#928](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/928)) ([5df7b23](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5df7b234fd23f3908dd191c72dd5243f704a7ab8))
* **hermes:** prune the watermark slices of a vanished Hermes database ([#926](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/926)) ([0fbe082](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0fbe0826ca039c7a55f7fa061718986d16231359))
* **hermes:** reclaim the watermark slices of a deleted Hermes session ([#958](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/958)) ([d616329](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d61632957917c2af66afbab78cb77e2559975567))
* **hermes:** resolve canonical events from the native collector identity ([#931](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/931)) ([7b4d0e8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7b4d0e871c7fb8756c9e139512195a40ac2fd0c5))
* **opencode:** the reclassify script reads opencode v2's session_message table ([#902](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/902)) ([6150852](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6150852b00c4511e3c2d31ba2bb6e20a0f55b980)), closes [#633](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/633)
* **project:** derive the project label independently of the server's OS ([#922](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/922)) ([239740d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/239740d785406ced1400703a87da48ea0afa8955))
* **settings:** stop filing an account under the family's representative ([#900](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/900)) ([4f0242f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4f0242f745c5ad2cd8cf64893f3e47f21cd70792)), closes [#795](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/795)
* **sidecar:** attribute Hermes events to the provider they used ([#932](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/932)) ([3a88b22](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3a88b22cf1750a5cdf8a82b70b16c2d43d8217c5))
* **tests:** let the Windows runner's suite pass ([#984](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/984)) ([73a9571](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/73a957101483f15059846e7fa80dc08d93ae57fa))
* **webapp:** keep the selected tab in view, and guard the layout a jsdom test cannot see ([#975](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/975)) ([b0474dd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b0474ddc77d67a681cd11b70f58203be374696db))
* **webapp:** make the charts say what they mean ([#968](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/968)) ([262adfe](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/262adfeb58269087c0452c0d27528579773c11f0))
* **webapp:** make the dashboard usable on a phone ([#967](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/967)) ([aaa53e0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/aaa53e0c66799d99359f3f77339fd7ec37667069))
* **webapp:** resolve P0/P1 findings from the UI/UX audit ([#947](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/947)) ([03947d0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/03947d0f87acebea15d531088c5db02adf18fb11))
* **webapp:** stop the dashboard from rendering numbers and states dishonestly ([#966](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/966)) ([3841c41](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3841c41a1cab75b236814e364004666f07c227df))
* **webapp:** use the dashboard's own vocabulary and make it reachable ([#969](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/969)) ([4a4065d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4a4065d78e9cce417f1bf425ffefac922e69449e))

## [3.0.0-beta.14](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.13...v3.0.0-beta.14) (2026-10-24)


### Features

* **audit:** add offline Claude usage accounting evidence ([#897](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/897)) ([008ca54](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/008ca544778777ed84c68afdd080c1ea6333bbd6))
* **credentials:** mark a retired account as archived and leave it unrefreshed ([eb89056](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eb89056b1a5dda4e44052695f8e6270accdf970f))
* **data-health:** flag MiniMax Code background work filed as a conversation ([#890](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/890)) ([6dd9e1f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6dd9e1f662591cd085d7dc557e88f8f79c6576e4))
* **sessions:** count turns instead of requests in the session message counts ([#889](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/889)) ([dfdaead](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dfdaeadbfc0131260a5aefd7a6158490b047d203))
* **sidecar:** attribute MiniMax Code background-task sessions to their parent ([#879](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/879)) ([c5cae11](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c5cae113f18c4eadea5e425d47cf1c4af7a22383))
* **sidecar:** report an unreadable browser cookie store to the server ([#793](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/793)) ([4ee6b58](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4ee6b58d7d7854c0b79855627fcf999ba60b4d19))


### Bug Fixes

* **ci:** run the browser security matrix in the pinned Playwright image ([#893](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/893)) ([763ef6b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/763ef6ba453c2a67a226cda55efacf9ce2dc66d7))
* **credentials:** archiving an account evicts its cached credential ([a50d013](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a50d0131a3127e6621c6e6b84dfba34f05888ac4))
* **credentials:** park credentials on archived accounts and mark retired providers ([05ccda4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/05ccda448b77c2c36c4344ec90c7fcac9972eb83))
* **sidecar:** keep the POSIX ownership checks off the Windows native gate ([#875](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/875)) ([3f025ce](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3f025ce1ba0e5501b1447393656ae70a97abe600))
* **sidecar:** read every MiniMax Code store, not just the first ([#868](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/868)) ([6f5c117](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6f5c1171be13d67a922b47bd4531a712247b717b))
* **sidecar:** read the Windows app-data root from %APPDATA% and probe the desktop app's profile dir ([#882](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/882)) ([fa5965b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fa5965be8b8561053b199fa05e4e1ced9628af45))
* **sidecar:** the manifest answer replaces the hint cache instead of merging ([4827393](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4827393c6edbd442ec4a22c9d3487362829b023f))

## [3.0.0-beta.13](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.12...v3.0.0-beta.13) (2026-10-23)


### Features

* **sidecar:** add a read-only host probe for the MiniMax Code store ([#850](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/850)) ([3e422d0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3e422d0e1e510a399d883f1b78033bb395bb15da))
* **sidecar:** add Keychain consent and Fleet source controls ([#807](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/807)) ([00c4432](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/00c4432829fda62b532c6dddc6313da1d29f4496))
* **sidecar:** read the Antigravity token from the macOS Keychain ([#827](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/827)) ([a9f643a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a9f643a28a695aa0e90f82ad00cd11279a3cf679))


### Bug Fixes

* **ci:** restore the image-policy tripwire and pin every CI action ([#852](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/852)) ([d846888](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d846888418371604f13c150ad1b9ec8f7dc9eebe))
* **credentials:** a label that names its app should not repeat it ([a36c839](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a36c83902ff7d5d50902adf828a14d007c106877))
* **docker:** drop the builder's exact apt pins ([#866](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/866)) ([b794224](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b794224c668dd09c87a23f7b113753c75ec60a71))
* **fleet:** clarify Windows source revocation and reporting ([#859](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/859)) ([7788a0e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7788a0ea6506c2ded7fd8cd524cfbd85d3e0afc1))
* **sidecar:** quarantine native Keychain probes in disposable CI ([#801](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/801)) ([66f53ef](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/66f53ef96e7db225ef95c4a7024876ccc6f55aea))
* **test:** stop the config reload from leaking a stale settings object ([#860](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/860)) ([6dc2b8c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6dc2b8c3c77c75bae0419da161fa7292315215c6))
* **webapp:** a credential's detail reads the same everywhere ([3a3bc90](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3a3bc90dbaf14f5d887d35992b40662657264bf9))

## [3.0.0-beta.12](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.11...v3.0.0-beta.12) (2026-10-23)


### Features

* **fleet:** carry the credential's client into the fleet dialog ([e36e84b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e36e84b99906ec37e72185e0ed38161f1e4aa1d3))
* **sidecar:** read MiniMax Code's runtime ledger for usage events ([#840](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/840)) ([df143d9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/df143d90a0ad1a56cf9daf241a1e92365a9a5e28))
* **sidecar:** read the Antigravity token from the Windows Credential Manager ([#732](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/732)) ([8c4ac8c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8c4ac8c3c2927dd5d8f75ddd1ee9b41652039681))


### Bug Fixes

* **ci:** report the dead worker and stop the master cleanly ([0de4e8e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0de4e8edc8ac7e393a9332d185d5a737fb402efd)), closes [#832](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/832)

## [3.0.0-beta.11](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.10...v3.0.0-beta.11) (2026-10-23)


### Features

* add a source_app dimension for usage events ([af51b7b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/af51b7bc95915b5b4d6e47caa9d2a19bee09fed0))
* **antigravity:** derive the API User-Agent from the sidecar-reported agy version ([b32fa5f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b32fa5fd7bd4645fdc36b9c86e15c951538fd944)), closes [#687](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/687)
* **claude:** track Console API credit balances ([#667](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/667)) ([264c25c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/264c25ce6e336e47e5e5dec226cebf2975db9264))
* **credentials:** name the credential source so a cookie never reads like a file ([5c822eb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5c822ebc1bf5eb5b449d863da37914f9b5d2215f))
* demo seeder and reproducible screenshot pipeline ([#647](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/647)) ([dd6bb8b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dd6bb8b7513d09de2c5deb2ab5d2bae5b7b10555))
* **minimax:** read the MiniMax Code app login for the coding-plan quota ([c9412a4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c9412a451d95f8a9b1bbac786b00efd376e6fca4))
* **sidecar:** add guarded macOS Claude Keychain renewal ([#751](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/751)) ([d99dfcf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d99dfcf37594c0e3d6c744013bf060c887ade811))
* **sidecar:** collect exact Cowork token history on macOS ([#664](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/664)) ([683dfda](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/683dfda17e830aeb4e2ae844237a0a167898d491))
* **sidecar:** discover macOS Claude subscription and Console sessions ([#674](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/674)) ([02ddff1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/02ddff13e917aec338d0d1d712a530224619cdc5))
* **sidecar:** discover native Claude Desktop and Code OAuth sources ([#680](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/680)) ([cb0002d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cb0002d1e278e5f561976beec70a311cd371d416))
* surface the server build SHA in Settings -&gt; About ([#695](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/695)) ([2600c4e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2600c4e8b5b6ad0afcfe72d4af88c66b297d62a0))
* **webapp:** lint the frontend ([3d7d5b8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3d7d5b8ff8feb0064d63f2a04d9467f289ea12ea))


### Bug Fixes

* **antigravity:** report the Gemini and Argon quota pools ([#688](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/688)) ([defec20](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/defec20502fcbb1e725cd93352a564419b3b2cd9))
* **ci:** address the post-merge review findings ([#772](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/772)) ([3329634](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/33296344f9566d52446e002cc6d430f24378a53f))
* **ci:** audit the vulnerability database release upstream currently advertises ([17c6cbb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/17c6cbb9e858ae6242015302e47e9e265ce4a734))
* **ci:** give Windows native gate time to finish ([#661](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/661)) ([eebc338](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eebc338e100a82f9a4bf2fe9312d98913679bcd4))
* **ci:** install a git hook that resolves its interpreter at run time ([c097005](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c0970053a7727792673bb22a1b88fad56343e29d))
* **ci:** rebuild the sidecar when its bundled app/ code changes ([#719](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/719)) ([bf4b588](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bf4b588b72b47385d5846187e9e112ba7cda7120)), closes [#686](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/686)
* **ci:** recover transient sidecar release failures ([#684](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/684)) ([dc1cd4d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dc1cd4d4a82d754bf76baa5f355bf9ed9319f9f9))
* **ci:** retry the release signing step and document the audit publish gate ([#752](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/752)) ([d4bf732](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d4bf732c9b7d508c202c1d02e1e04de295704517))
* **ci:** split the native Windows pytest suite into parallel shards ([#738](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/738)) ([a218244](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a218244983e351d1d2a813fb47219f9cb57936d8))
* **ci:** the Windows suite fails loudly instead of hanging the run ([fd00a9b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fd00a9b50f9802ab407f7b62f93ee55f4dea8321)), closes [#794](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/794)
* **claude:** a balance-only OAuth response proves nothing ([#824](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/824)) ([dc32264](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dc3226471e3cbb10404c86d9bd16ce9e438ef8d9))
* **claude:** a boolean is not a percentage the account published ([c33cc9f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c33cc9f4f921e0212a3de3ecc4f758e74a171a63))
* **claude:** name auto-discovered accounts and detect their billing model ([19db03c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/19db03c97112a456c08e0229517b9bb880c11cc4))
* **claude:** preserve organization selection during refresh ([#670](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/670)) ([3ccaafa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3ccaafa96caab810f8931f659c46f6fa83a78c8e))
* **claude:** price an OAuth-token account and a multi-organization one ([#815](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/815)) ([21b3087](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/21b308790fa4d09efeda3ac074f7f7c67633c427))
* **claude:** price the accounts that predate detection ([#819](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/819)) ([c7ba9bf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c7ba9bf0f00de1cae0ea97afd9a6a4fa6f4a583d))
* **cli:** stop non-ASCII output from crashing the Windows console ([#697](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/697)) ([e4f9ea1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e4f9ea10b429283c741c0879739bfd283d390a5c))
* **data-health:** move OpenRouter-served OpenCode events onto openrouter ([#645](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/645)) ([ea6f760](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ea6f760fc02f33893eed05f5dc7009463a8d6f4b))
* **data-health:** wrap long values in fix dialog; move rotated xAI rules instead of deleting ([#644](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/644)) ([53dbf44](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/53dbf443a11c3bba26c85f1a806bee77018fb64f))
* **demo:** rebuild the SPA when webapp/dist is stale ([#677](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/677)) ([cdac223](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cdac223f9d039a1a1d20c0cc02ebb5dcd057fdb3))
* **demo:** wait out skeleton shimmer before landing captures ([#714](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/714)) ([1e9d852](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1e9d8523b5a4a1170ee6fbf707c1c1b611405d37))
* **dev:** isolate the contributor checks from the local checkout ([d7fb9a4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d7fb9a4ecef0961a135a00367f7c69380fe0cb8b))
* **dev:** removing a worktree must not delete what it links to ([#841](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/841)) ([c61b296](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c61b296d18fd2addd085c211c339fdf4d3074967))
* **fleet:** keep the untagged-credential warning on one line ([#694](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/694)) ([c8a1e91](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c8a1e91a42d890bf7b1605782dde84c860cb455b))
* **gitignore:** ignore these directories even when they are symlinks ([#737](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/737)) ([df4d457](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/df4d4579ae49d8027e18834331a34eec6df035ab))
* **lint:** honour .gitignore when type-checking ([#727](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/727)) ([c70cf1b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c70cf1b3d41b6115bd725a663626b89aa4593769))
* **macos:** configure bundled CA trust before frozen networking ([#646](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/646)) ([dca10f4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dca10f40ca92f93adf29bc14efdc8aac159e1512))
* **ollama:** read the Ollama Cloud quota from /api/balance ([4b59585](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4b595856fe382b65459c985233ff037e969d476f))
* **pricing:** canonicalise the Gemini 4 Argon model id ([af6ce09](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/af6ce093cf85a1cbb6523ac1bce53ae139e04154)), closes [#686](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/686)
* **pricing:** seed MiniMax M3.1 Flash rates and keep free-tier ids at $0 ([#703](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/703)) ([2d1acd4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2d1acd4e7e9e7829a773d8c189ff6fc4d02b0c72))
* **pricing:** seed opencode DeepSeek and Gemini 4 Argon; normalize Hermes Gemini ids ([#643](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/643)) ([86cbffc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/86cbffcfe83e62059ffa60cb567e2b0a1b57525c))
* **providers:** handle deactivated fleet cards, ollama api totals, and data health unpriced exclusions ([#682](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/682)) ([9f29749](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9f29749042bbf0537ae3e6ae74913c839a8ed632))
* **security:** renew util-linux exceptions and scope expiry to the finding ([255e47e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/255e47e43298daa603a0649e3349b920dba7a4e7)), closes [#799](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/799)
* **settings:** show and price every Claude account ([c2c9992](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c2c9992fda2736036f4e7710f9191461127a5749))
* **sidecar:** a stale PID lock must not block a Windows start ([#831](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/831)) ([64de554](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/64de554c3377d6bf72ea308b19d87804b17cda60))
* **sidecar:** classify unreadable browser cookie stores once per cycle ([#733](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/733)) ([957be71](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/957be71d44f1f1162bbc49323e8f17d9d6f3bd83))
* **sidecar:** detect in-place Cowork transcript rewrites by content, not timestamp ([#800](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/800)) ([db0717b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/db0717b1f4f017ed5eca7ae3d1ded0831ed68cb3)), closes [#798](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/798)
* **sidecar:** harden Safari discovery and complete macOS Claude acceptance ([#715](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/715)) ([61a3eb2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/61a3eb2fe01f423b7ed58064cdcd8f533fc0ccf5))
* **sidecar:** make tray update check poll selected channel ([#650](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/650)) ([6bcc143](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6bcc143fcca5c481d419f4b2f6e8512cf0a356ad))
* **sidecar:** preserve upload stats and discover Claude Desktop credentials ([#659](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/659)) ([24b1721](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/24b17217f45bbbd03088aad308650fcfbe26bfd8))
* **sidecar:** renew opencode v2 xAI login in opencode.db; heal split lineage ([#637](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/637)) ([66bd9a5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/66bd9a52efd941884d98101c7e455f3c242453b2))
* **sidecar:** serialize tray refreshes and throttle manual checks ([#653](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/653)) ([e5e9743](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e5e97436a388c77a800d63cf2cfca5c5a678e4c1))
* **test:** give the keychain worker room to boot before its deadline ([80416fe](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/80416fe303f6cbb4a03e3579ee83f864ee318e85))
* **test:** give the test clients one event loop instead of one per request ([#758](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/758)) ([a8dd44f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a8dd44fccc436bef4041f3fac5ad490ec16c9391))
* **test:** honour an explicit PYTEST_DEBUG_TEMPROOT ([#748](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/748)) ([a8da9e9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a8da9e9591bcd5fb4b3126a9abfdc442a343ec00))
* **test:** keep a bare pytest working when the temp root is hostile ([#710](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/710)) ([99c5d42](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/99c5d420e92d83d9ba91f997d49ad22131b9c5f3))
* **test:** skip the demo SPA symlink tests when Windows denies symlinks ([#698](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/698)) ([e957e43](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e957e430ddf0d05af3df6593a7c27392d3532088))
* **test:** stop the keychain shutdown test from racing the worker's spawn ([#812](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/812)) ([496cf28](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/496cf28c4cc86ec194dd027aec957c5511bb3203)), closes [#811](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/811)
* **webapp:** drop the tsconfig baseUrl option TypeScript 7 removed ([#742](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/742)) ([eb8c229](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eb8c229f36b3e6a72ccf45b39bf9ef0683836f93))
* **webapp:** name an Anthropic cookie in the fleet dialog like every other source ([33cf9ff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/33cf9ffe33139814111d4414cd01e0ab5760a849))
* **webapp:** state the Node floor the dependency tree actually supports ([#813](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/813)) ([0d09ce1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0d09ce14eafb9519550542cbb5b1e2bb08bc3740)), closes [#763](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/763)
* **web:** keep the trajectory chart's limit label inside the plot ([#676](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/676)) ([a0e660b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a0e660b2a022541eba8a765bdcb5b2cc0a03c51c))


### Performance Improvements

* **tests:** make the test suite 5x faster ([#768](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/768)) ([8640ddc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8640ddcb56c67ed5e1ddf3c7050ef7d44a1c6001))
* **tests:** narrow the mocked-Session scan to the modules that can capture it ([adc3c35](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/adc3c353fd2b5d42818794632d30a39d80dd1364))
* **webapp:** run vitest in vmThreads and make the reload interceptable ([#777](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/777)) ([0a95bba](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0a95bbadfdfc2f50997b16c3090bc5ca886c17f3))

## [3.0.0-beta.10](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.9...v3.0.0-beta.10) (2026-10-14)


### Bug Fixes

* make the full validation gate portable on Windows ([#631](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/631)) ([adf7af9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/adf7af90586f8550816e96a082a98d33590e0549))
* repair native Windows updater and settings boundaries ([#622](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/622)) ([85c0dfe](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/85c0dfe32aa454e53384035edad8c75137b400ff))
* **sidecar:** read opencode v2 credential table; stop renewing v2 xAI login ([#636](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/636)) ([c878174](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c878174afef7671b1182f52844957c125d808f59))
* **sidecar:** read opencode v2 session_message usage ([#634](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/634)) ([af92be9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/af92be93df1ae2d6702077655dd8a37388f698ea))
* **webapp:** readable rank-bar axes and wrapping data-health rows on mobile ([#632](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/632)) ([6367464](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/63674643f4d38ab08d55291f0f8adc90d6287df8))
* **windows:** preserve rollback state after failed native swap and rollback ([#629](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/629)) ([655ac61](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/655ac61960c7df7505310ffda3f9f1e2cb7ef652))

## [3.0.0-beta.9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.8...v3.0.0-beta.9) (2026-10-12)


### Features

* configure additional CLI login directories per machine ([#614](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/614)) ([e2d40e4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e2d40e4ccf00d0e0399a0d0d00fed74a9c6d1400))
* show migration notice for removed server login sources ([#615](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/615)) ([4c6b7cd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4c6b7cd6257d6e89ca1776abfea573d6584feb8e))


### Bug Fixes

* forward Kimi CLI device identity with its token bundle ([#616](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/616)) ([e443859](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e44385938eb6a0809cbc89e652311e4560133af8))
* reduce server RAM with bounded usage aggregation ([#619](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/619)) ([f1d9369](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f1d93690229f71668f555da8f99a0ed11f807408))

## [3.0.0-beta.8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.7...v3.0.0-beta.8) (2026-10-11)


### Bug Fixes

* **deploy:** use Python for Compose healthchecks ([#611](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/611)) ([1a59d06](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1a59d06dc82f53d061037c035738e4a65e2828fb))
* **security:** close application audit trust-boundary gaps ([#601](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/601)) ([1f35acf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1f35acfa13c47f38b2b9e644533a61ae1b9cd61a))
* **security:** enforce replay, transport and signed update boundaries ([#604](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/604)) ([502e602](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/502e602c6dc2a196d847e1fdf188d15bbb5d3a59))
* **security:** gate image promotion on reviewed vulnerability reports ([#607](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/607)) ([87d0e6d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/87d0e6d5c3dd8c04d445cee197fd4c2609285331))
* **security:** review GnuTLS hostname verification finding ([#612](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/612)) ([f50d4bb](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f50d4bbbbb25751409159459af1d72bdf6cfb285))
* **sidecar:** bound update resources and verify release bundle compatibility ([#609](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/609)) ([17e9f24](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/17e9f248fc179bf53d217f2de0b10e5411642c87))


### Performance Improvements

* reduce sidecar collection memory ([#598](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/598)) ([2e58912](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2e58912a1c1e01ddd6182de0638c175c1e67a655))

## [3.0.0-beta.7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.6...v3.0.0-beta.7) (2026-10-08)


### Features

* fleet-wide keep-alive default (Settings → System) ([#584](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/584)) ([6ba2a0c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6ba2a0c009e33452ec79b0580cb3a3e180b1e1d1)), closes [#572](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/572)
* per-login keep-alive overrides per sidecar ([#585](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/585)) ([653f6b5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/653f6b575375780d1cae1f69bb3dd52678c202bd))
* per-sidecar auto-update and update channel ([#593](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/593)) ([2acfe2d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2acfe2d532680e7fee842b111d4ce60491cfa531))
* set a sidecar's log level from the dashboard ([#594](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/594)) ([4a53007](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4a53007ad1825394ea128659e7d9417aa1b2c639))
* **sidecar:** keep the Claude Code login alive (sidecar keep-alive renewer) ([#579](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/579)) ([628b567](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/628b56700a9b400c12e53ccb175fc23aa0acb6ad))
* **sidecar:** keep the Codex login alive (sidecar keep-alive renewer) ([#583](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/583)) ([7ef7c69](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7ef7c69993c1f8a0e679ba5a4dfbb3b8da9a8e4d))
* **ui:** clearer per-sidecar keep-alive control and an action where the problem shows ([#574](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/574)) ([f766cef](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f766cef5b42eb475bf7d4de6e32ed26bcebdb26e))
* **webapp:** sidecar settings dialog; fix per-login keep-alive selects ([#590](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/590)) ([e0dbefa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e0dbefa45a98f19a0b3fdaed7f96bf83313fa186))


### Bug Fixes

* don't spend an Anthropic refresh token on a usage-endpoint 429 ([#582](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/582)) ([13072a6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/13072a650d0ad78d256eb709476fad29534061fe)), closes [#578](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/578)
* right-align provider header filters ([#596](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/596)) ([89c8f49](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/89c8f49621d17d1d9698ab7bbd44bc79dd174573))
* send Anthropic token refreshes in the shape the endpoint accepts ([#580](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/580)) ([b7473f0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b7473f00c3dc6fffcc61293dad1e96f8132db3af))
* **sidecar:** exit for systemd even when an older update left a nested bootloader chain ([#581](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/581)) ([f99e381](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f99e381af42cff5f41e324b418410bd588844627)), closes [#569](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/569)
* **sidecar:** install updates found before the first check-in ([#591](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/591)) ([31ec5e1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/31ec5e1dea35685d912e251efbdbf28a2b5eebc0))

## [3.0.0-beta.6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.5...v3.0.0-beta.6) (2026-10-05)


### Bug Fixes

* **sidecar:** reclaim stale PyInstaller runtime dirs and avoid nested re-exec ([#570](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/570)) ([cf2dc55](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cf2dc551d4a598f7fcdff98f92f2eb1d48349915))

## [3.0.0-beta.5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.4...v3.0.0-beta.5) (2026-10-05)


### Features

* **fleet:** show and clear a pending keep-alive override ([#564](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/564)) ([c052ca9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c052ca9a29d94f590e1fea1e81a1f995241646a8))


### Bug Fixes

* **audit:** record credential refresh, delete and bulk remove in the audit log ([#561](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/561)) ([981478a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/981478a340b8a9185cf6ad7cb00612ca51303706)), closes [#550](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/550)
* failing-reason parsing and multi-provider assign response ([#563](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/563)) ([5edb961](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5edb961d22d0d0cebefc13349a304a230d5ab1af))
* **home:** re-show dismissed banners after the problem recovers and returns ([#559](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/559)) ([b81a85e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b81a85e047f0dfec16f1edb6b3bcb0f81e9ce049)), closes [#549](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/549)
* **sidecar:** re-exec Linux self-update into a fresh PyInstaller runtime ([#565](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/565)) ([9703db0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9703db073791e27efa12efe532d69b1d2010e89a))

## [3.0.0-beta.4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.3...v3.0.0-beta.4) (2026-10-05)


### Features

* assign unassigned Gemini usage to archived Gemini or Antigravity accounts ([#509](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/509)) ([b4a5fe0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b4a5fe020e2826f3ea269b4a527fa8218e762c14))
* clearer credential origins, denser rows, and filterable rules ([#516](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/516)) ([c113dd1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c113dd1adb1684ff37e294153d8f2b54f864fbd9))
* credentials follow-ups (bulk remove, re-test, duplicates, diagnostics) ([#522](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/522)) ([348fb74](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/348fb74bba1825c08b7bab02d4a90ce2573a5080))
* data-health check for assignment rules no machine matches ([#531](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/531)) ([23a0cf5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/23a0cf5736ca5ff4dae303ee157602077eb03aa1))
* detect Copilot editor tokens, drop the v2/token fallback ([#530](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/530)) ([679efd2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/679efd240d5a1521537eaf3359afb3acb4978050))
* **home:** remember dismissed attention banners across reloads ([#506](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/506)) ([3bc29a9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3bc29a9f3d952c6af42a10d221a9f642f0f371c4))
* per-row scope in the Untagged dialog and a no-match marker on rules ([#532](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/532)) ([8ab7094](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8ab7094054c023cadf55eb0572c97264da15f967))
* seed pricing for GPT-6.1 Sol, Fable 5.1, Opus 5.5, Sonnet 5 and 5.5 ([#504](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/504)) ([304a9d6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/304a9d6e9fdbd1020f7c4fe0114a153f6332cb2a))
* streamline GitHub credential detection and restore device-flow login ([#521](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/521)) ([ca8f8d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ca8f8d4cfecbbb2da5494bacce9b942d66753b2a))
* wildcard key paths, Copilot CLI token file, any github.com app id ([#540](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/540)) ([c424c72](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c424c726b854c437d7a6b7e436c6c2cf59181f5f))


### Bug Fixes

* align data health check titles across severity badges ([#507](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/507)) ([0e08868](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0e0886832ab8c045d5441456f4c9505547669b0a))
* don't warn about a copied login on a machine that stopped checking in ([#533](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/533)) ([15512a7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/15512a70eccc479e03087179b67dd519c8669b05))
* keep the xAI login alive from the sidecar and say why a card is stale ([#514](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/514)) ([cd3b86e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cd3b86eceb5496381da3e4066e7591cd28d5bc17))
* key GitHub accounts by login and merge email-keyed gauge series ([#515](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/515)) ([f46d086](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f46d086c5fa03dd8f629e47d0f81f51d366ed8e9))
* key xAI credential origins on a stable JWT claim and retire superseded source rows ([#541](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/541)) ([ea3fa65](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ea3fa65e893abc04302a37b24058e50677c77088))
* price Hermes Gemini usage redirected to Antigravity ([#554](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/554)) ([baf7640](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/baf76400a55b638d844a71e44ae5f7130d298001)), closes [#508](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/508)
* **sidecar:** free the PID file before a self-update re-exec; guard frozen-build imports ([#528](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/528)) ([bcd04a7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bcd04a7b01885f9ce039299b3ad2714cfd57be14))
* **sidecar:** honour CLAUDE_CONFIG_DIR / CODEX_HOME for login discovery ([#539](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/539)) ([4240d3d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4240d3dcd5069007ea783b02ced75f01e81b9507))
* **sidecar:** shrink macOS tray glyph to match native menu-bar icons ([#510](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/510)) ([5cd7432](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5cd7432e5b9276a333497305f871d89c4d32adfb))
* **sidecar:** take over a pid file that holds our own PID on self-update ([#555](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/555)) ([05cc510](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/05cc5101bf97e28ceab09f0c8492e31f9f93e008))
* **sidecar:** tray builds honour claude_config_dirs/codex_home and report unknown keep-alive ([#556](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/556)) ([b8f5b82](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b8f5b82dd44e599ba58852ae91a4a0446d18d5ae))
* single confirmation gate in data health fix dialog ([#503](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/503)) ([1745f56](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1745f56c0f17ca6c8ef6226547307d76c7bed504))

## [3.0.0-beta.3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.2...v3.0.0-beta.3) (2026-10-03)


### Features

* add usage source and cache filters to statistics ([#449](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/449)) ([ae1601f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ae1601f15d6dc646b5224c0cb6e28b8b9f392af7))
* list and probe every credential source on the provider Debug tab ([#434](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/434)) ([#501](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/501)) ([67bcebd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/67bcebdeffa3844eb73402281103227d97c48a8a))
* unified credentials view with per-source provenance ([#451](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/451)) ([d6ed0aa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d6ed0aa6e725cca91ef44cebfa49428928fc2a54))
* warn on Home when an unmapped credential is stopping collection ([#493](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/493)) ([#499](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/499)) ([caa3662](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/caa36623bdbb291bc8e0be3fa55c3c767482417b))
* warn when credential alerts have no delivery channel ([#479](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/479)) ([#500](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/500)) ([d91a811](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d91a8119c840661ba50d9eaa99de9e743587c131))


### Bug Fixes

* add misidentified_gauge_series check and harden github identity shortcut ([#440](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/440)) ([0995f91](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0995f91307a463600a5c59333c96a00114b4b6ec))
* **alerts:** share one refresh-credential predicate ([#453](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/453)) ([#455](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/455)) ([cba3edc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cba3edce83076517d7fdda7a82de20893d5d4c52))
* **antigravity:** fail over to identity-keyed sources, keep the agy login fresh ([7822d3c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7822d3c5eda75a28b75301ee8ecde3e974a7f54f))
* canonicalize credential_sources and account labels at startup ([#477](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/477)) ([#496](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/496)) ([43d62c1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/43d62c11b0298cff9f79379904f2ae9ed40ad8d1))
* carry an account binding across a credential rotation ([#494](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/494)) ([c00ad87](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c00ad87b7c215b7d4d4a902e5ac05e15729d0f61))
* catch account switches behind Kimi cookies ([#490](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/490)) ([4bec9ad](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4bec9ade935ad77d1d2b61c3017c5deee61c832c))
* **data-health:** purge legacy-provider rollup rows during retag ([#450](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/450)) ([de3df71](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/de3df71ea4ac83217302df693428f428046ebd93)), closes [#441](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/441)
* demote expired credential bundles in source failover ([#489](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/489)) ([2fd40b8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2fd40b8946a9600090eeeb4267ff23e572c6b7ec))
* discover and surface Claude Code OAuth credentials ([#433](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/433)) ([b3ab082](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b3ab08229b5dd9fbd9083dff209098903da1705d))
* drop a cookie tag when the browser switches account ([#462](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/462)) ([#473](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/473)) ([1a697b8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1a697b895861e5d1547d51a606291ccf7a2f6dbe))
* ensure collector fails over on 403 and error result cards ([#435](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/435)) ([98d22fa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/98d22fa795add8de111419ca97de874301d945c7))
* evict stale cross-window error cards when provider recovers ([#438](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/438)) ([ce047b5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ce047b5c456e8727ca5b7ba53f75b83eada139b8))
* harden credential source handling (stale sources, label leak, ingest keys, refresh) ([#448](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/448)) ([eb4048f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eb4048fe20e0caf141c2476b64f876fadc70827e))
* harden Windows sidecar updates ([#466](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/466)) ([3344457](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3344457d2bc89c2c37a4724f1eb9660d890ce83d))
* hide zero-balance payg cards from at-risk rail ([#437](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/437)) ([eb0be2d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/eb0be2dca7798af1124a6b3afc599b14ed52472b))
* identify a bare Claude OAuth token from its own profile ([#488](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/488)) ([e3138ba](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e3138ba5117382a4fec9cad41fd9e89aee876ded))
* include current day in provider usage views ([#427](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/427)) ([c161930](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c161930e7aca1a92223379dab979af5ff89c876f))
* key-scope static env-key origins; legacy tags keep applying ([#443](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/443)) ([#463](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/463)) ([730c974](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/730c97479600a8e197d38e8b47b5ec52afbf6ce2))
* let the CLI renew a login the server reads from its own CLI file ([#458](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/458)) ([#467](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/467)) ([2a0baff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2a0baffea90e4d59e54f060100515f753c0af407))
* log refresh failures and let a newer spent lineage win ([#483](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/483)) ([f513e28](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f513e288581653f7ea576dcba5f4b98dbf9fbe4f))
* never refresh a machine's rotating OAuth login on the server ([#445](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/445)) ([#459](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/459)) ([44e962e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/44e962e3654000030fd347d24a5b0350629864a4))
* prefer the access token's JWT exp over a stored expiry_date ([#484](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/484)) ([b56caf3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b56caf35d01a2d69fa5298717f42b344e20c566e))
* preserve quota on partial auth failures ([#428](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/428)) ([d320880](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d3208800de116a9c29eab3992a4b27fcbe303d1f))
* repair and prevent orphaned credential_sources after an account rename ([#481](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/481)) ([51ed97a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/51ed97a61e579b8523fe570e32e2b04dc63a72c4))
* report never-tried credential sources as untried, not healthy ([#485](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/485)) ([#497](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/497)) ([df10c90](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/df10c900b9321f274c545ad609648e5b4f656fbb))
* rest rejected credentials between retries and report sources that keep failing ([#498](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/498)) ([cb652a6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cb652a6c158e57b235828acc6bf0277980fb5635))
* restart Windows sidecar after self-update ([#495](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/495)) ([9aa0c69](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9aa0c69e547e7e95246e9b2653a0aae5dd9063f4))
* restore sidecar credential health and collection ([#429](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/429)) ([d05af53](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d05af537ed12e907eba00ad616b689a0dd9ba450))
* scope provider details to quota windows ([#464](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/464)) ([96289df](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/96289dff7872644cfc7bac35af2a7672fb40eac5))
* **security:** keep secrets out of the queue, logs, error bodies and plaintext files ([#446](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/446)) ([#457](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/457)) ([6122475](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/61224757d68ec2b730b588f733345d097f4b4161))
* stop inactive providers from collecting sidecar credentials ([#430](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/430)) ([b3f3ab9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b3f3ab99202915ffd260856fed13dc897ef39cb6))
* suppress Windows sidecar collection consoles ([#471](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/471)) ([c319320](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c3193200d90559db3bee4ae30a6550a91839cbda))
* **tests:** stop the xAI extractor tests aging out of a rolling window ([#476](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/476)) ([2698713](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/26987138c502a8220063b012cce46b136d413f66))
* unify provider account identities when email label is supplied ([b3b130b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b3b130be87369125b20ad6794258442206775b2a))
* verify Anthropic and ChatGPT env/cookie credentials on the server ([#460](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/460)) ([#470](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/470)) ([0220387](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/02203876462507f69fefebcbe04fb34a6b8f47fd))
* verify unidentified Gemini credentials on the server; decode ChatGPT's profile claim ([#444](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/444)) ([#461](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/461)) ([84498c5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/84498c5698c3ff6ce130235c6b6d337bfa340bd7))
* **xai:** add oauth token refresh and fix source failover for auth failures ([#436](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/436)) ([001f1fc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/001f1fc7f51416ddab5a9bc754feb17a4ee59d87))
* **xai:** treat an omitted credits gauge as zero usage ([#475](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/475)) ([caf9e63](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/caf9e63daeac42b99bd091dbba1cc181d5b2fad5))


### Performance Improvements

* back off re-verifying pending sources that can't prove their account ([#487](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/487)) ([8ed6557](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8ed6557ea18ab8e099a470d8711d5bdb2d89d809))

## [Unreleased]

### Changed

* Expose account selection and card error details in the raw debug endpoint.

## [3.0.0-beta.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v3.0.0-beta.1...v3.0.0-beta.2) (2026-09-29)


### Features

* clarify fleet account mapping ([#423](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/423)) ([50510d7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/50510d7cb5b300cd04ad732b1405ee706f8d89dc))
* improve unassigned usage triage ([#417](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/417)) ([8b1d107](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8b1d107e3786d393762926d71459709c5d8b0842))
* surface sidecar account mapping ([#416](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/416)) ([d241296](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d241296b889db14154fc41560303697d2df4dfc2))


### Bug Fixes

* apply saved credential mappings to usage events ([#422](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/422)) ([b248c43](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b248c43b0777717631f38218f0e848edea8a46ee))
* assign sidecar credentials to verified identities ([#410](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/410)) ([927c350](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/927c35007e245ebb8fc70866031a035ea1bfa91e))
* discover Claude CLI OAuth credentials ([#424](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/424)) ([284030e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/284030e195a9086992183ee0cfbd0e00ca8bb8f4))
* **docker:** remove server imports from scripts package ([d8befa7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d8befa7f7e64c220f67d6301a63628e4564b0ebf))
* improve account management and collection ([#420](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/420)) ([3305b3d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3305b3dd6579a787b43f336192fd21ea9b59e258))
* persist pending credential previews and reconcile tags ([#419](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/419)) ([bfd93f1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/bfd93f124160bd246bf5dc6d0fe7c6e23affa450))
* resolve Hermes session providers and allow provider setup in unassigned usage ([#421](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/421)) ([4ac11ae](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4ac11ae10d65a092b7a9a23dbd70d39a9841eb86))
* share OpenCode account attribution across tiers ([#411](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/411)) ([661a93a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/661a93a0ee4d5a786091775e61a0f053f660f05a))

## [3.0.0-beta.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.12.0...v3.0.0-beta.1) (2026-09-29)


### ⚠ BREAKING CHANGES

* **auth:** a server bound to a non-localhost APP_HOST now refuses to start unless ADMIN_API_KEY or TRUSTED_PROXY_IPS is set.

### Features

* add a beta release channel ([#409](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/409)) ([2941dba](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2941dbafec7ce0d807aca26fdbb118e727a98552))
* **antigravity:** add account-merge script for default-&gt;email dedup ([#314](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/314)) ([5247f79](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5247f79fafcded48bbc33869305202a70fc51e6f))
* **backend:** add per-type token breakdown and since/until date range to history/insights endpoints ([#278](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/278)) ([26a9b3e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/26a9b3e373744eb1be69ad39daeadc0027bf0ca1))
* **backend:** multi-account hardening for existing single-account APIs ([#281](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/281)) ([b753fd6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b753fd63c500283dc81766622b5ac96ff97092bb))
* **collectors/xai:** collect Grok completed-turn usage ([ea97e76](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ea97e76b63e5926ab30891232853b92346ba51be))
* **collectors/xai:** real cli-chat-proxy collector + OpenCode CLI auto-discovery ([b7ecc88](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b7ecc889f73d865d88c7d0f05f7221e2bb1792c4))
* **data-health:** checks, jobs, and API endpoints ([#374](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/374)) ([7f5242e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7f5242e4d7a0087b2155bb751dc498726d2fb1a4))
* **deepseek:** add DeepSeek pay-as-you-go provider (balance card + BYOK retag) ([dae4812](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dae4812456a167e045f64561b2104579aa6aa9e7))
* **fleet:** manage credential tags + harden per-sidecar scoping ([#322](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/322) follow-ups) ([#324](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/324)) ([ae1e560](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ae1e560812c3f104ef879023d5c0c30e1952fc75))
* **fleet:** scope credential tag-hints per sidecar ([#319](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/319)) ([#322](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/322)) ([33d8c12](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/33d8c122613d7bbda1333ed834e75d99d004759d))
* **fleet:** surface silent sidecar failures and per-provider identity sources ([#328](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/328)) ([1d5f482](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1d5f4820ca3f549fb032059cd22608db2c016c92))
* **frontend:** archive providers — hide discontinued providers from dashboard ([#292](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/292)) ([582b431](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/582b431bfd92dde0ddb92e528d5807da4c3d9203))
* **frontend:** DateRangeTabs, history account scoping, WindowDetail token breakdown ([#279](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/279)) ([6959497](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6959497880962351ac3093e1820113d87be3bf64))
* **frontend:** stacked bars for Top Models and Top Projects with token/cost breakdown ([#280](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/280)) ([38ba5af](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/38ba5af7b8054a4f73987d9a19da8758a718ae83))
* improve discovered credential management ([#402](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/402)) ([a683326](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a683326c8100e7302abb6b86341f5a4ea8d5a5d2))
* **kimi_coding:** /me identity enrichment — email account label, tier, V2 gating ([#271](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/271)) ([1bfd1a4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1bfd1a475c4dc902a17abf0751def7c1f9e69c7a))
* make data health findings easier to understand ([#403](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/403)) ([4ba9b73](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4ba9b73cbb1e9d3304cb735a23508d8a05fe8340))
* manage multiple credential sources per provider account ([#405](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/405)) ([7f5ef92](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7f5ef920339eb91cab09aee4d87200d93b21baa3))
* **minimax:** tag-hint flow for events ([#290](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/290) extension) ([#318](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/318)) ([63a62da](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/63a62da2c1d820104b592baca705c30e902eb321))
* **pricing:** seed xAI/grok per-model rates ([#350](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/350)) ([ceb6d4d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ceb6d4d5adad73562f5be9c81b550173d9e9d0d3))
* **sidecar:** .dmg + NSIS installers, branding, rollback, download card and one-click pairing ([#321](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/321)) ([133200c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/133200c128e398101822f0062a6c89695a00a0ac))
* **sidecar:** extend key-scoped credential origins to OpenCode siblings ([14782a5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/14782a57ed56eefc2f99b455557c672131d85363)), closes [#349](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/349)
* **sidecar:** extract Hermes Agent session events from state.db ([#392](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/392)) ([#394](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/394)) ([376d30e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/376d30e78ef2932038e3e8bde0ce587ffca07ecb))
* **sidecar:** fold opencode-ollama events onto the ollama card ([#308](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/308)) ([655d9a2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/655d9a23ef4d74261a503117c9591d2124f80e86))
* **sidecar:** key-scoped identity for OpenCode CLI credentials ([#348](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/348)) ([0a0f115](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0a0f1153f877d729ca2bf8a4637471ea606eddf9))
* **sidecar:** opencode CLI auto-discovery for sibling providers + ollama bearer api ([#340](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/340)) ([f4c3780](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f4c3780c017ceb97f45b7baf1e9fb5f2dd4fbd9d))
* **sidecar:** per-account credential pipeline + server identity hints ([#283](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/283)) ([9759188](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/975918852b38219ce1bbd717abb5bcc1f8a56cb5))
* **sidecar:** server-orchestrated credential tagging (silent listener) ([#290](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/290)) ([69d4dcf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/69d4dcf03e396c944f094ce022d9aefa87c1607d))
* **webapp:** Data health page ([#376](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/376)) ([70899d9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/70899d9a8220416453d039e9878a07be981d4d03))
* **webapp:** empty-canvas providers page + multi-account rendering ([#294](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/294)) ([8a7b012](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8a7b012aef3c97fdcc92ab0124ec1114f179ed66))
* **webapp:** provider setup wizard + clear credentials ([#287](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/287)) ([#295](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/295)) ([7af78fa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7af78fa4f3e890ddad0114e3c5c3fd584a63b4c2))
* **webapp:** unify the time-range picker across history, insights, and provider tabs ([#396](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/396)) ([87da6d1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/87da6d11128ff8c879a5c2f82623f438a520db70))
* **webhooks:** alert when a credential becomes expired or invalid ([#365](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/365)) ([2bf3062](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2bf30622975f2e5f986f3e2fa773e6af2bd79caa))
* **webhooks:** per-account thresholds for multi-account providers ([#298](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/298)) ([fcc3989](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fcc3989ea98e3bfbd1b65fbd7f018970be00dc8c))


### Bug Fixes

* address major release blockers ([#363](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/363)) ([f997597](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f997597e528422643ca207c06720fb4836cc7b52))
* **api:** require admin auth on collect/reset and GitHub device-flow endpoints ([#379](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/379)) ([01586bf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/01586bf7ec38e4f9f9db3d925dc1429a145d803b))
* **auth:** require admin credentials off-loopback and scope Remote-User fallback ([#386](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/386)) ([9627c4d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9627c4d69ea59147d71683d1fba8573a4d81a099))
* **backend:** normalise accumulator reset_at parsing to prevent mixed-awareness crash ([26a9b3e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/26a9b3e373744eb1be69ad39daeadc0027bf0ca1))
* close data health safety gaps ([#387](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/387)) ([11c7d47](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/11c7d473d775cfae0e1bf56659846cd359578938))
* **collectors/opencode:** rewrite for console api; debug/raw headers; provider PUT cookie split ([#339](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/339)) ([43fc063](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/43fc0637a9a0928ec4c971136abef931b7b4c760))
* **collectors:** parse redesigned ollama.com settings page; dual-name session cookie ([#330](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/330)) ([6a647f3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6a647f351cb90c0d81e22acf597d09a55cd388d5))
* correct provider account counts and credential labels ([#393](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/393)) ([9e39716](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9e39716ef13a7d674363d406b235d17ce443987d))
* **deploy:** force APP_HOST in compose and load .env for make run ([#385](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/385)) ([c208298](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c2082983e18e638c461e57c531ecdfe1e91b37fe))
* **events:** account-independent event identity; re-attribute on retag instead of double counting ([#326](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/326)) ([07b5269](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/07b52692052c9f48c27e77cdde6d835f4407737e))
* group pending usage assignment by session ([#398](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/398)) ([daaeb44](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/daaeb447402b5c9c26333a8b3ac937b8a9e27e39))
* **home:** match archived card size; surface collection failures; purge residual stale health ([61760f7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/61760f79275ed64ef6d3c77283417bf19bec9132))
* **identity:** one canonical account_id on every write path; stop cross-host identity leaks ([#325](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/325)) ([ae17099](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ae1709970fe5bc3840ec365df098c7d58ef8aff3))
* keep sidecar credentials with their owners ([#335](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/335)) ([b6c95f7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b6c95f78d8d9e105338ca2e1d00ca32c74d29a54))
* **kimi_coding:** mirror dashboard API key into the token cache ([#352](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/352)) ([00385c3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/00385c3794bc8f6a9d30a0e426e5c37ac0a4752b)), closes [#343](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/343)
* **kimi_coding:** suppress inactive weekly/code pools on V2 plans; pass-through OpenCode account ([#267](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/267)) ([0058039](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/005803961b495304ceff2547fd2a54214f1c55d2))
* offer stable server updates to beta builds ([#413](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/413)) ([1b76577](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1b765778add1c75bbf3f5a21689f9c7986f9324e))
* **opencode:** set account_id from discovered email, not just account_label ([#282](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/282)) ([b8e5d67](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b8e5d673c3ae624088df3f1a695ef264041f95d0))
* preserve explicit account attribution for usage data ([#359](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/359)) ([f3a758e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f3a758e737bd5fc081b8b3250428d734ac87d9a6))
* preserve fleet instructions across event batches ([#338](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/338)) ([969695e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/969695e0a1e688618e568c6751d21ab9151bf596))
* **pricing:** seed chatgpt cache-write rates and capture Codex cache-write tokens ([#377](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/377)) ([337a49f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/337a49fd22b45d46539bb25aa0dbd0e3605d6e93))
* **providers:** add DELETE endpoint for provider-config ([#317](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/317)) ([27bb647](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/27bb6479eb6b0d568e145323d034608bdbdc5a0b))
* **quota:** align stale critical gate on explicit pct_used; add structured collection_failing flag ([791d708](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/791d7082f274a041877d828d929812752cda1c67))
* reconcile provider cards from complete snapshots ([#399](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/399)) ([e43ceab](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e43ceab5ea5402f3854dcc5e76752885b4d20f98))
* **registry:** mirror opencode auth.json file rules for openrouter, minimax, kimi_coding ([#355](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/355)) ([39b1ab7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/39b1ab734f9e6311db962eddd670dea268c0397f)), closes [#351](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/351)
* repair setup and clarify antigravity collection ([#389](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/389)) ([17af93a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/17af93a3d632fff78b32922dba789aad0793d1af))
* scope stale gate to pct-bearing cards, add staleness badge ([e660f31](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e660f31dce4beae2f91801294277bd15c93c27fb))
* scope stale gate to pct-bearing cards, add staleness badge ([e660f31](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e660f31dce4beae2f91801294277bd15c93c27fb))
* **scripts:** enforce twin-divergence gate, dry-run preview, fallback discovery, e2e test ([#316](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/316)) ([b31917d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b31917d098ebf440f733f985d26846b3a03093fb))
* secure sidecar offline queue ([4786dff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4786dff6d47d052089f326506dddb079e48a5088))
* **security:** redact secrets from /system/debug/raw captures ([#364](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/364)) ([a346bfa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a346bfae7602c3504e63423461dab96822baa2f9))
* **security:** sign /fleet/config; no cross-account credential fallback; opencode pins to cookie owner ([#315](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/315)) ([#327](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/327)) ([31a8e60](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/31a8e60ce8e723ccd7e948b0a054e0e483425944))
* **sidecar:** antigravity raw model wins over used_claude flags ([2df30b6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2df30b66459bdd3038494d670ae9f5d3fb93daad))
* **sidecar:** antigravity raw model wins over used_claude flags ([dbcb67f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dbcb67f841fc961a292e6c1e2505b95e3ab87e36)), closes [#302](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/302)
* **sidecar:** broaden claude raw match and prefer display over empty-raw flags ([a6f71ad](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a6f71ad881588bf9df46b1542042e3dbe95e052d))
* **sidecar:** glob kimi-cli credential file (per-install env-&lt;hash&gt; name) ([#270](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/270)) ([c35a126](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c35a126add2c7e9e438624155e00095d35091367))
* **sidecar:** honor TLS and queue config and map Kimi API keys ([#388](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/388)) ([8303f81](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8303f816f1b792d621b39db878012710e2f1dadf))
* **sidecar:** map opencode message variant to effort ([#306](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/306)) ([5420c43](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5420c433459ed7731cb9c0feeb77e3b9c954f855))
* **sidecar:** pass the full path list to anthropic/chatgpt/gemini event parsers ([#323](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/323)) ([af6592e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/af6592e3a08069b7be214af11ec21dd1832238c0))
* **sidecar:** pin claude raw case handling and name haiku→opus tradeoff ([50f4fa6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/50f4fa68ec79b3dc79e89ae4aeef7dfc07c7c68e))
* **sidecar:** preserve antigravity model minor versions and capture effort ([#305](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/305)) ([814b826](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/814b826c83121eb35feb06874971333107e2657a))
* **sidecar:** retain queued events on events_error ([#342](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/342)) ([995827b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/995827bca7aecafbdf33e7f96182f3df0bc0ee2c))
* **test,api:** reload-proof settings patching for manifest tests ([#297](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/297)) ([ec3f97e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ec3f97ecc9a50132543b036651a21c49b231395f))
* **token-health:** per-account expiry alerts, invalid status, env-sourced credentials ([#362](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/362)) ([b33c1c8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b33c1c8eb547231094dbbd28284cde5b612f0e9c))
* v3 pre-release data-integrity and startup-perf fixes ([a8257e1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a8257e1bad1eae6fc2383491b996e4a0b18e1983))
* **webapp,api:** mask credential hashes, re-sync detail dialog, and surface discovered provider accounts ([#309](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/309)) ([0392612](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/03926126f449e0cb941661c84f1817e16a951159))
* **webapp:** surface effort badge in events table ([#304](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/304)) ([c6d367a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c6d367a9c608cfec0973e148603c622ac6884704))
* **webhooks:** serialize alert checks so overlapping polls can't double-deliver ([#382](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/382)) ([8d22e88](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8d22e887c34e33d3104b051d979e12cb011bab32))


### Performance Improvements

* **data-health:** replace per-pair detect() queries with grouped SQL ([#380](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/380)) ([4bd5a06](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4bd5a06cd6558502fda2482c90f3bfa533ad7572))
* preload pricing for bulk event consumers ([#391](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/391)) ([4740528](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4740528ae49f7ac69aa40b77df299b6cfefdf91f))
* **scripts:** recost_events rebuilds only the pairs Phase B changed ([#381](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/381)) ([4e57b94](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4e57b94f62831e79827b42bd88851d8c18e5076a))

## [2.12.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.10...v2.12.0) (2026-09-18)


### Features

* **kimi_coding:** Kimi Code API key auth, CLI credential fallback, OpenCode event fold-in ([#265](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/265)) ([c763894](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c763894c0631fdf67b2f8002d6e9fd91feafac12))

## [2.11.10](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.9...v2.11.10) (2026-09-13)


### Bug Fixes

* exclude bot-authored PRs by author, not actor; correct guard comment ([#259](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/259)) ([b7a12f2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b7a12f2ad9aacc8af265209cf168a2c7fcd97ecd))
* **pwa:** prevent service worker precache from intercepting forward-auth navigation ([#263](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/263)) ([ef4fcd2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ef4fcd2cc1cd687cf052a331edc37d75706ebfae))

## [2.11.9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.8...v2.11.9) (2026-09-09)


### Bug Fixes

* **chatgpt:** preserve full Codex model slugs, capture effort, fix pricing ([#253](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/253)) ([fd2a219](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fd2a21901dc8fa1397f3091f5f7e1976ef1aad6d))
* **sidecar:** also look for opencode.db at ~/.opencode/opencode.db ([#258](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/258)) ([2f0d7c6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2f0d7c6a222afb9c393731caab59018446106a9f))
* **ui:** always show window in badge labels, drop redundant provider prefix ([#255](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/255)) ([1724362](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1724362f3f4f94437c0115e4a927fdaec08a8808))
* **webapp:** show empty-state for token-mix donut when bucket has no tokens ([#257](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/257)) ([f873032](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f8730320ed3b7efc4b46f2240f82661ce61c4d28))

## [2.11.8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.7...v2.11.8) (2026-09-09)


### Bug Fixes

* **chatgpt:** emit both session and weekly Codex quota windows ([#248](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/248)) ([b90b8a5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b90b8a5555910652112cdb1084949a2aa1823087))

## [2.11.7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.6...v2.11.7) (2026-09-02)


### Bug Fixes

* **minimax:** show exhausted session/weekly windows instead of hiding them ([#244](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/244)) ([d6c865c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d6c865c208642c64b8c8fa2057f1ccc430b93dc2))

## [2.11.6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.5...v2.11.6) (2026-09-02)


### Bug Fixes

* **docker:** bump pinned curl to the Debian security patch actually in the repo ([#242](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/242)) ([c70ac36](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c70ac36afc5b3ea618c61e8c21e28d8956a0b7c7))

## [2.11.5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.4...v2.11.5) (2026-09-02)


### Bug Fixes

* collapse duplicate usage_events from stale 'default' account_id ([#238](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/238)) ([1f42974](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1f429748d92c6831363dcb67a8add653f5a92e5c))
* **minimax:** parse real coding-plan quota schema, fold OpenCode traffic in, add notional cost ([#237](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/237)) ([23a3403](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/23a3403434e6eab1e0fc7e463d69ced59ed47348))

## [2.11.4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.3...v2.11.4) (2026-07-30)


### Bug Fixes

* **webapp:** break infinite reload loop on Android PWA SSO expiry ([#229](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/229)) ([8fff09d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8fff09d19efe2031980d7389c86373a84717d5c3))

## [2.11.3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.2...v2.11.3) (2026-07-28)


### Bug Fixes

* **antigravity:** extract and report tier from loadCodeAssist paidTier ([#227](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/227)) ([334d529](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/334d5293370508ca2183b86fe216b6e810fbd0dd))

## [2.11.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.1...v2.11.2) (2026-07-27)


### Bug Fixes

* **sw:** remove redundant requestWillFetch plugin causing TypeError on navigation ([#226](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/226)) ([3568cd4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3568cd44e0b5236e7034f26d2e61167bc1306597))
* **sw:** use requestWillFetch plugin to stop following SSO redirects on navigation ([769883e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/769883e091969647c3b2fa6988fd7ba33d96e863))

## [2.11.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.11.0...v2.11.1) (2026-07-27)


### Bug Fixes

* suppress mypy call-arg and ruff PLR0917 on CI ([31a10cf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/31a10cf314365e807f7f73ed476958f7d40a3ffb))
* **webapp:** stop infinite reload loop when upstream SSO session expires ([f1d643a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f1d643ae7fae2830c70dbd3eab570455ed7c9591))

## [2.11.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.10.3...v2.11.0) (2026-07-23)


### Features

* **debug:** show output from every strategy in debug/raw endpoint ([#215](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/215)) ([36c39dc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/36c39dcd12de5b28b1d27a3bfeba250985bcf303)), closes [#212](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/212)
* **webapp:** add drag-to-reorder UI for collector strategy priority ([#214](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/214)) ([0d71ffa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0d71ffa072f40e8e81debb28147cbc14804a8861))


### Bug Fixes

* **anthropic:** parse new limits[] quota shape (adds per-model Fable weekly) ([#210](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/210)) ([1e24b39](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1e24b399714fa80853d8e959d6862922fea4ff3f))
* **anthropic:** price 1h cache writes correctly, capture discarded JSONL dimensions ([#216](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/216)) ([02024c8](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/02024c89fac4b0a3c2d051046a24241bd0a29d85))

## [2.10.3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.10.2...v2.10.3) (2026-07-19)


### Bug Fixes

* **webapp:** stop masking expired upstream SSO sessions as a backend outage ([#206](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/206)) ([020c2cf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/020c2cfd7d1e508909f804005cd911563f484ea2))

## [2.10.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.10.1...v2.10.2) (2026-07-19)


### Bug Fixes

* **perf:** eliminate 2s dashboard load and cross-provider data leak ([#204](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/204)) ([c817e46](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c817e463c972b85c55c71ce39b8790eda7982069))

## [2.10.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.10.0...v2.10.1) (2026-07-19)


### Bug Fixes

* **home:** decouple summary cards from the slow cumulative query ([#201](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/201)) ([2710e06](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2710e066ef850f6efd8414cdbeb3de73fae7c654))
* resolve CodeQL duplicate-import alert + forward-auth test isolation ([#198](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/198)) ([d919869](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d919869b8ce53f5e1da291ed5d03cae136888e2b))
* **sidecar:** preserve exec bit through macOS self-update swap ([#203](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/203)) ([934c250](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/934c25074e62ab9849c129f23441e2f2ba2414e3))
* **webapp:** auto-recover BootGate from transient backend outages ([#200](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/200)) ([8217fb9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8217fb9ee735017a30ed72fe88c334e17061e85c))

## [2.10.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.9.0...v2.10.0) (2026-07-16)


### Features

* **auth:** support Authentik/forward-auth headers with optional group allowlist ([#191](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/191)) ([4b5765d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4b5765d5edf0d689f9e883e5733ae184558e7502))
* **webapp:** add pull-to-refresh gesture ([#194](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/194)) ([994751f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/994751fca5e4058899c0e079a93f5ac2471cf0d5))


### Bug Fixes

* gate Claude workflow on trusted commenters, enable real PR reviews ([#192](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/192)) ([9e32274](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9e32274818f04e6a6e9a4ae0bcc478ed176bffd6))

## [2.9.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.8.1...v2.9.0) (2026-07-14)


### Features

* **pwa:** add Apple launch/splash screens for iOS home-screen install ([#183](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/183)) ([79cbea7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/79cbea71d3771ed99de3a21fb85ad72421fa53e2))
* **ui:** add shimmer sweep animation to Skeleton ([#181](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/181)) ([60e3f7a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/60e3f7aaff74de4ff1a3054bad23015704fac4f8))


### Bug Fixes

* **opencode-free:** all-time token total now respects exclude-cache toggle ([#185](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/185)) ([96afd92](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/96afd92cf56f40b1a96d977e99c143d81b8a3090))
* **opencode:** stop lumping BYOK/OpenRouter/Ollama usage into the Go tier ([#188](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/188)) ([ff64a65](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ff64a6510a7599cbf4b94e60c6e7ddff305942d7)), closes [#182](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/182)

## [2.8.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.8.0...v2.8.1) (2026-07-12)


### Bug Fixes

* stop open quota windows from hiding all closed history of the same type ([#177](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/177)) ([0303d4c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0303d4cf6d817064fe1bb59bb8bd505952b5c2db))

## [2.8.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.7.2...v2.8.0) (2026-07-12)


### Features

* enable strict-checks for detect-secrets in test-frontend ([#173](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/173)) ([d64f9cc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d64f9ccdac8c9ca5514f79ecb1819d12ded1bcb2))


### Bug Fixes

* sharpen 90d history chart resolution and fill open quota-window totals ([#176](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/176)) ([edabfc5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/edabfc5611e061c4222da0b27e78e54dd2acb903))
* sidecar runtime resilience, fleet update staleness, chatgpt identity mismatch ([#175](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/175)) ([3d7d360](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/3d7d36077a66f687320e09769c3be2b96d58470a))

## [2.7.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.7.1...v2.7.2) (2026-07-05)


### Bug Fixes

* stop an expired Antigravity token from clobbering a valid cached one ([#170](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/170)) ([6b8646e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6b8646edadc770d245a558b28d1920ae78eb1933))

## [2.7.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.7.0...v2.7.1) (2026-07-02)


### Bug Fixes

* drop retired Anthropic Sonnet Weekly quota window ([#169](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/169)) ([72c731e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/72c731e94b7967a7c50c9b61232a068bbeb0fc78))
* reconcile Insights token/cost tiles with lifetime totals ([#167](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/167)) ([1a9bfa5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/1a9bfa57f2af55f1ab5a90c123271826bf761450))

## [2.7.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.6.2...v2.7.0) (2026-06-29)


### Features

* consolidate session project labels to the repo root ([#164](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/164)) ([e3b4212](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e3b4212315c5f0147eae258aa4bf04bd05c32665))


### Bug Fixes

* antigravity empty forecast chart + opencode duplicate "rolling free" window ([c3b7219](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c3b7219b8d796e09d1a3bf7f5de7d887bf1e22c3))
* **forecast:** match forecast by full card identity, not window_type alone ([8ed6fbf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8ed6fbffbdf8daf413a0293f978895e6590117f9))
* **opencode:** stop emitting duplicate "rolling free" window card ([09d23ed](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/09d23ed57598c6fa636a7d0be7f2ffbe8947aad9))
* stop reset_at jitter from flooding usage_windows ([#165](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/165)) ([f2e6bd7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f2e6bd7e4aba61f63fb3aa7a47c7f9790f460342))

## [2.6.2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.6.1...v2.6.2) (2026-06-19)


### Bug Fixes

* **antigravity:** label cards with the email instead of "Default" ([#153](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/153)) ([9466c19](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9466c19748b806ad31e2e6523a4c38809346e291))

## [2.6.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.6.0...v2.6.1) (2026-06-19)


### Bug Fixes

* add "expiry_date" to the allowed key tuple in fleet.py (one line). ([3196945](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/319694558ec2cfab12281a6d07bc41431063790e))
* **antigravity:** resolve token identity mismatch that blanked quota ([#152](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/152)) ([f9b33af](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f9b33af76ac6c0e7cc176e88b4aa4b1bcc985963))
* **token-cache:** restore cookie lookup for durable-identity collectors + pass expiry_date through ingest ([3196945](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/319694558ec2cfab12281a6d07bc41431063790e))

## [2.6.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.5.0...v2.6.0) (2026-06-19)


### Features

* **antigravity:** cloud API quota collector + sidecar event extractor ([#146](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/146)) ([0565080](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/05650809cc68966a91fc56f23f640a12152ec4ce))
* **antigravity:** resolve email via userinfo + cleanup stale LSP-era data ([#148](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/148)) ([dda572e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/dda572e4b57ca2b6261ef9a8e35278a5511b63d0))
* **dashboard:** polymorphic card hero for token-tracking and pay-by-use providers ([#138](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/138)) ([a9dd18c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a9dd18cbfe90d0d2881e2f7c999dd5c064ed4787))
* **detail:** polymorphic Overview/Forecast/KPIs for token & spend providers ([#140](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/140)) ([e0244dd](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e0244ddd07cd672bcc0b7dce9a95834e5c62e0fe))
* **fleet:** add sidecar-update badge to the nav rail ([#147](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/147)) ([7de2b9a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/7de2b9a9951196fd77c8c405878501bff7a13cc0))
* **github:** resolve stable account_id from login/email instead of "default" ([#144](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/144)) ([baf49fa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/baf49fa9dd42cdb0fd7f6777f607d4fedd559a0b))


### Bug Fixes

* **antigravity:** collapse 11 quota cards into 4 stable pool windows ([c39d68d](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c39d68da1926b7ca8d8a0ff1db39b6c0a57e7325))
* **antigravity:** collapse 11 quota cards into 4 stable pool windows ([c68d0fa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c68d0faad84b41b6ee61dba78964f57b0129fac1))
* **config:** move inline .env.example comments to own lines (Docker Compose token poisoning) ([#143](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/143)) ([ed58e4c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ed58e4c43e0d9eb627c34fca0f659cfff2a628de))
* **debug:** update stale DebugTab comment and message for antigravity ([12398ab](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/12398ab1f4346400c71e4e2301a608a8fc02096e))
* **fleet:** populate synthetic token-card totals from usage_events ([#139](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/139)) ([709c6b5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/709c6b5d7081b4dc5ae5a2cde572a78c35436a9b))
* **github:** prefer login over display name as identity/label when no email ([#145](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/145)) ([d061182](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d0611828c1e9a1942e4bc69538a978ed15870ac9))
* **github:** surface swallowed collector errors and improve debug endpoint ([#142](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/142)) ([69ccd38](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/69ccd38b5228a544ae541f7ef836760e3c2ff73a))
* **mobile:** settings back-nav, token-health cards, about buttons, insights label truncation ([9a26e22](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9a26e222122ad0ce4fb693d9dd85ef2230c29847))
* **mobile:** settings back-nav, token-health cards, about buttons, insights labels ([a574726](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/a574726f9d5d02b0089a56142bdf0b2786735c29))
* **overview:** show month by-model donut for token/spend providers ([#141](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/141)) ([83a580e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/83a580edff92b49a1e06205d9fe1ff5dff5978cb))

## [2.5.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.4.0...v2.5.0) (2026-06-17)


### Features

* **dashboard:** show account identity on provider cards ([ee570d4](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ee570d487ccaadf5be85cb8aa81facc709d102a8))
* **dashboard:** show account identity on provider cards for multi-account users ([#127](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/127)) ([11cff2f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/11cff2f565c558a55e7625935b090a3d08ed4d09))
* **settings:** restore GitHub device flow login to provider settings UI ([#120](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/120)) ([0a3b7aa](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/0a3b7aa2b85333f68986a34572520f7c34b4ac87))
* **token-health:** sortable/filterable table + fix source-clobber cache bug ([#135](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/135)) ([5c02533](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/5c02533d7e15de20fc96ee8f885e1133b6d5a8a0))
* **token-health:** surface redundant flag, TTL, and generic account tokens ([40315fc](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/40315fcae3a5f011e492b98d4f13ccef99b48584))
* **token-health:** surface redundant flag, TTL, and generic account tokens ([#125](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/125) [#126](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/126) [#128](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/128)) ([68b73d3](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/68b73d3d7e7686ed2869a8f5b66e9f91aedb79e5))
* **token-health:** surface sidecar name in token cache UI ([#123](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/123)) ([4d8645b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4d8645bc26eceae5f12f662579b5f22f23c2d8e2))
* **tokens:** show sidecar originator as a badge ([#134](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/134)) ([8720e60](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/8720e6053d02f087ba5e04ce97dc108a21cd31eb))


### Bug Fixes

* **app:** mount TooltipProvider at root to fix blank /settings/tokens ([#133](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/133)) ([725539b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/725539bf8387fd9f5f02f1dde3ed0aa50ac6e0e4))
* **debug:** add credential diagnostics to raw provider debug endpoint ([#119](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/119)) ([c103e3f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c103e3f470ff917453c16acd87b87bf7030820b7))
* **github:** handle new dict-shaped quota_snapshots API response ([#129](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/129)) ([94a5e9c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/94a5e9ca06bc4314cc2a78708a8ed1085bc6a9bc))
* **home:** at-risk rail now features the window that is actually at risk ([#132](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/132)) ([cda76b6](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/cda76b6cfd0842a14183c2724658dc547c040b88))
* **tokens:** keep the freshest token in cache; stop stale sidecar pushes clobbering refreshes ([#124](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/124)) ([2e731ea](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/2e731ea2dcd3f8cbb6a5a86607cb294fe8f04bd3))

## [2.4.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.3.1...v2.4.0) (2026-06-17)


### Features

* **fleet:** add Update all button and rail update badge ([#115](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/115)) ([97466ef](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/97466efce3f4861a431a7ed9898551677fa932f4))


### Bug Fixes

* **gemini:** ship id_token from sidecar so quota resolves the email account ([#116](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/116)) ([834dbe2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/834dbe255bd7511dc918c6253cb5908ea183d153))
* **github:** handle renamed Copilot quota keys and fix debug cache bypass ([#117](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/117)) ([549d395](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/549d3953fd872db643834da4e304c37de31cc331))
* **opencode:** always emit pct_used and unblock debug capture for sidecar-cookie providers ([#118](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/118)) ([9f7b72f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9f7b72f01b841d1ee00ce453e664203fd5ab4c4a))
* **sidecar:** normalize sidecar hostname to a stable id + merge duplicates ([#113](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/113)) ([d597de5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/d597de535f2c72f321b94387e0fa51434776d172))

## [2.3.1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.3.0...v2.3.1) (2026-06-16)


### Bug Fixes

* **sidecar-edge:** build only the tip of origin/main ([#106](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/106)) ([#110](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/110)) ([afbce9f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/afbce9f2371b85739407fd508829a91a020d20f1))
* **sidecar:** prevent duplicate instance from Launch at Login ([#107](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/107)) ([#108](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/108)) ([91e958f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/91e958f87f669a023b09b0667c78372becb4e6c6))

## [2.3.0](https://github.com/s3ntin3l8/runway-ai-usage-tracker/compare/v2.2.0...v2.3.0) (2026-06-16)


### Features

* **auth:** session-cookie admin auth with rotatable revocation ([#104](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/104)) ([e8fea8a](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e8fea8aed4f91e092d14fe2dda6f3547d6ea150f)), closes [#92](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/92) [#100](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/100) [#103](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/103)
* **branding:** unify brand mark and add installable PWA ([#98](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/98)) ([c3028d5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c3028d541ddcf33fd19531db2ce3ddb5cc188a9d))
* capture working-directory/project context in all extractors ([#82](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/82)) ([b460aff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b460aff0c0e3c09b24cb3b5e162384abc9656bbc))
* cost views respect the Exclude cache toggle ([#79](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/79)) ([e801f47](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/e801f4748987fb71b1f07884da851c5b71b4603b)), closes [#73](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/73)
* cross-provider Top Models chart + global insights stats ([#81](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/81)) ([14e69a5](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/14e69a525e0d7fe2dc665790ecb90f0b2db7af4d))
* **insights:** cross-provider overall tokens & cost chart ([#95](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/95)) ([c57c355](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/c57c3557160424c2081e5b8de0da0f2ae4e8ad5b))
* per-category cost breakdown + exclude-cache in session/cost views ([#80](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/80)) ([216f427](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/216f4276f198eb8558bebba272dc23c35c1a59bd))
* **provider:** polish forecast picker, cost tab, and session detail ([#68](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/68)) ([008dfc2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/008dfc2a075a5f2e733bdcf7d7d98336c15c3a7f))
* **provider:** selection-aware donut totals + exclude-cache toggle ([306bba7](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/306bba7aabb78bd50524f8f804b68e57b9dd52ae))
* **provider:** tab-level Month⟷Rolling time-scope toggle ([#87](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/87)) ([#97](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/97)) ([9b3f558](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/9b3f558b3111c89f4355a9bb06c38bd31a4380e8))
* surface project linking — Sessions tab, Top Projects, Top Tools ([#83](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/83)) ([b0834e2](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b0834e23ddc4a5ce7a7ee666ed02504dae4fda1a))
* **ui:** exclude-cache toggle now applies to tokens-per-day charts ([#75](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/75)) ([ebb4d96](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ebb4d962d5c3fac3c8f17733665ecdfadc24d8fc)), closes [#72](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/72)
* **ui:** extend "Exclude cache" toggle to all usage stat pages ([#67](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/67)) ([#69](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/69)) ([63724bf](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/63724bf2be2a97373638c1cabc05943e44f45ff9))
* **ui:** show originating sidecar in session lists ([#78](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/78)) ([040a42c](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/040a42c9672d3b03bf5d743c3a5351c37d57ae43)), closes [#71](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/71)
* **ui:** show server version at bottom of desktop rail ([f095bff](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/f095bff41fb0266c36d6b68aa7140acf3a8f020f))
* **ui:** token-composition bar + cache% in session info ([#76](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/76)) ([6f3c61e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/6f3c61e2d5f04198d30cea39a650fc12fa2b6e94))
* **webapp:** promote Global Insights to its own /insights page ([#94](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/94)) ([ffe077e](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/ffe077e2b7c25dfe5af83ee0db2af9de53ac6f99)), closes [#85](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/85)


### Bug Fixes

* **charts:** polish activity-by-hour heatmap layout ([fa5731b](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/fa5731b4dd40700dbebfe6901a67b40b22a859a3))
* move Quota windows below history-graph stats on History page ([#88](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/88)) ([88135f9](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/88135f93e578de267cdbb3721a082e6c9af4da86))
* **security:** normalize blank secrets and fail fast on bad encryption key ([#105](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/105)) ([4e36103](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/4e361037c1872ab00ee1617b20fa33191dbe20f0))
* **sidecar:** document intentional empty-except in _release_lock ([44f0848](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/44f084884d64d00129689d90ed7c49df35b1fe25))
* **sidecar:** release self-update lock before re-exec so updates don't wedge ([#93](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/93)) ([b94672f](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/b94672fe6a0ac7b001b5433a4c49719df96786da))
* **sidecar:** retry transient GitHub errors during self-update ([#61](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/61)) ([82cb9c1](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/82cb9c1e4f292de7368c2c6af92dda1310ee2cbe))
* **updates:** follow GitHub repo rename so sidecars get update notifications ([#90](https://github.com/s3ntin3l8/runway-ai-usage-tracker/issues/90)) ([273a6ca](https://github.com/s3ntin3l8/runway-ai-usage-tracker/commit/273a6ca3ba11cea0ad466f46202cb1802308de70))

## [2.2.0](https://github.com/s3ntin3l8/runway/compare/v2.1.0...v2.2.0) (2026-06-14)


### Features

* **updates:** server-release banner + manual "check for updates" trigger ([#60](https://github.com/s3ntin3l8/runway/issues/60)) ([8596224](https://github.com/s3ntin3l8/runway/commit/8596224d10beefafb3854dfc10c330e8a5aaf6b6))


### Bug Fixes

* **e2e:** type screenshot.py so local mypy pre-commit hook passes ([#58](https://github.com/s3ntin3l8/runway/issues/58)) ([792a874](https://github.com/s3ntin3l8/runway/commit/792a8747ddc5f5dc457b0871195f38c866e9c066))

## [2.1.0](https://github.com/s3ntin3l8/runway/compare/v2.0.1...v2.1.0) (2026-06-14)


### Features

* **deploy:** dev/prod data split + compose override for existing Traefik ([#53](https://github.com/s3ntin3l8/runway/issues/53)) ([1454c7c](https://github.com/s3ntin3l8/runway/commit/1454c7ccde7d6eef68801b2e2640f0de29f4671f))


### Bug Fixes

* **sidecar:** bundle certifi + resolve TLS trust store for HTTPS pushes ([#57](https://github.com/s3ntin3l8/runway/issues/57)) ([03cf962](https://github.com/s3ntin3l8/runway/commit/03cf962b550259731c9f154381fef8eecf0a0c5b))

## [2.0.1](https://github.com/s3ntin3l8/runway/compare/v2.0.0...v2.0.1) (2026-06-14)


### Bug Fixes

* expose server version in /system/settings so About shows it ([#49](https://github.com/s3ntin3l8/runway/issues/49)) ([fef5689](https://github.com/s3ntin3l8/runway/commit/fef568926953349d4e2326f9eb50500da8c3cd42))

## [2.0.0](https://github.com/s3ntin3l8/runway/compare/v1.1.0...v2.0.0) (2026-06-14)


### ⚠ BREAKING CHANGES

* the server now serves webapp/dist (Vite/React SPA).
    - app/main.py: /assets mount with immutable caching, SPA catch-all for
      deep links (serves dist files for dotted paths, guards traversal),
      CSP tightened to script-src 'self' (no inline tz injection — the app
      fetches /system/app-config at boot), Google Fonts hosts removed
    - delete frontend/ + tests/frontend/ + node wrapper test (React escapes
      by default; the html.js innerHTML guard is obsolete)
    - Dockerfile stage 1 builds webapp; final image ships webapp/dist only
    - CI frontend job: working-directory webapp (typecheck + vite build + vitest)
    - Makefile: css/watch → web/web-dev/web-test; root package.json is a
      thin web:* delegator; CLAUDE.md + README updated

### Features

* **api:** offset/total pagination on /usage/events ([7a11fa1](https://github.com/s3ntin3l8/runway/commit/7a11fa1f4224ccb5d596a0d26ecaa2444ea33a57))
* cut over to the v2 SPA — retire the vanilla-JS frontend ([bc4d6aa](https://github.com/s3ntin3l8/runway/commit/bc4d6aa0a5dcd65cf3ad1d07255da64336e0c094))
* **fleet:** server-initiated sidecar auto-update + per-sidecar push ([d959215](https://github.com/s3ntin3l8/runway/commit/d959215f0bc16fd41ef4db4364c7665958bfbea6))
* **fleet:** server-initiated sidecar auto-update + per-sidecar push ([f7730d4](https://github.com/s3ntin3l8/runway/commit/f7730d4c138420d50a2d92a5b4beb9ccc7165c6f))
* **pricing:** add Claude Fable 5 pricing and fix model-name truncation ([1336c7a](https://github.com/s3ntin3l8/runway/commit/1336c7a126f05eaa92be1a6c5575800c7a08e5b9))
* **pricing:** add Claude Fable 5 pricing and fix model-name truncation ([d9a0108](https://github.com/s3ntin3l8/runway/commit/d9a010869d2c23d9f8822cda6ede7ece3b0c6a19))
* **sidecar:** classify from-source runs as edge when ahead of the latest tag ([c477246](https://github.com/s3ntin3l8/runway/commit/c477246b86c91bd6f9bdc1328ea991d08cd1d51e))
* **sidecar:** classify from-source runs as edge when ahead of the latest tag ([dab2790](https://github.com/s3ntin3l8/runway/commit/dab279092ab5f194ca29e4e5140fab2345d65b80))
* **sidecar:** rolling edge builds, dashboard update channel, CLI update check ([28075ab](https://github.com/s3ntin3l8/runway/commit/28075ab496c67554c9e3af425c8a92c8d6573894))
* **sidecar:** rolling edge builds, dashboard update channel, CLI update check ([5d8750b](https://github.com/s3ntin3l8/runway/commit/5d8750b1bfb5ab045dd030e915e263b7ee705658))
* **sidecar:** self-update — download, verify, swap & restart ([3538117](https://github.com/s3ntin3l8/runway/commit/35381171adfbdb4252a60c6cc8522f57eec66f1b))
* **sidecar:** self-update — download, verify, swap & restart ([a0dc603](https://github.com/s3ntin3l8/runway/commit/a0dc603b10195f1ff5e5d9d52f8d6b71760465d7))
* **ui:** show per-sidecar update channel in the Fleet view ([4152195](https://github.com/s3ntin3l8/runway/commit/41521957043280c317740d9f83a76349c3493922))
* **ui:** show per-sidecar update channel in the Fleet view ([b304f66](https://github.com/s3ntin3l8/runway/commit/b304f666f8f12a52d569910ed4e9d3bcf4fd8b4d))
* **webapp:** design-system primitives, chart theme bridge, dev kit gallery ([64a9f02](https://github.com/s3ntin3l8/runway/commit/64a9f022ab36d78510e49011ec6e637cd0eda7e0))
* **webapp:** fleet registry and settings sections ([9f32865](https://github.com/s3ntin3l8/runway/commit/9f328657f645d8cab14c3018bce6987f31447f1e))
* **webapp:** global month selector across provider detail tabs ([#48](https://github.com/s3ntin3l8/runway/issues/48)) ([3f0ae80](https://github.com/s3ntin3l8/runway/commit/3f0ae8090d91020bf53a5e130634eb1d1275e037))
* **webapp:** history view — fill curves, token/cost stacks, window archive ([2a5312e](https://github.com/s3ntin3l8/runway/commit/2a5312e638c0c6fd5a2c24d68f5aa365a1f729df))
* **webapp:** per-model token donut on the activity page ([f966c44](https://github.com/s3ntin3l8/runway/commit/f966c44d99d8f820b7d8447796310857edea7643))
* **webapp:** provider detail route — overview, activity, forecast, cost, debug ([7c3a67e](https://github.com/s3ntin3l8/runway/commit/7c3a67e1efc0f5924525d2ec315f396810a4c306))
* **webapp:** provider logos, expandable sessions, light-mode heatmap fix ([899db31](https://github.com/s3ntin3l8/runway/commit/899db312e086df4767e505af865002da4b8a8f90))
* **webapp:** restore sidecar update channel selector ([7b3c832](https://github.com/s3ntin3l8/runway/commit/7b3c8326f255c00f3e7e494d4fd0cdad62573e32))
* **webapp:** restructure provider detail view ([18653f4](https://github.com/s3ntin3l8/runway/commit/18653f4534b8be31f8f5cb0af8a3c1b66c1f5795))
* **webapp:** revamp provider detail — Events tab, richer Overview, glide-path forecast ([a6c6d8b](https://github.com/s3ntin3l8/runway/commit/a6c6d8bb17b79a211aec089bf05660dcbce3c0f1))
* **webapp:** risk-first home — at-risk rail, provider grid, aggregates, banners ([2606250](https://github.com/s3ntin3l8/runway/commit/2606250af55fa677a2890e16b06631a3a62d6ef8))
* **webapp:** scaffold UI v2 — Vite + React + Tailwind v4 with semantic theme tokens ([e7992d7](https://github.com/s3ntin3l8/runway/commit/e7992d75724a684d1e16a64220a2ece4443f1f8f))
* **webapp:** surface model on quotas, restore debug panes, fleet polish ([620c1db](https://github.com/s3ntin3l8/runway/commit/620c1db22981a41eecf7d35dae8e02ead9b69074))


### Bug Fixes

* **fleet:** channel persistence + gate update for non-self-updatable sidecars + card polish ([e42b224](https://github.com/s3ntin3l8/runway/commit/e42b224cc4f4b88155d564476321b4361af8dc0e))
* **fleet:** channel persistence, gate update for non-self-updatable sidecars, card polish ([7cca229](https://github.com/s3ntin3l8/runway/commit/7cca229a8ef1d8e4f0ad00a7679a196891a722a3))
* **fleet:** sanitize sidecar_id in update-push logs (CodeQL log injection) ([b2afaec](https://github.com/s3ntin3l8/runway/commit/b2afaece2eacda894a8cad49d409b7f5ba80e447))
* move EDGE badge to sidecar name + de-flake minute-bucket test ([05aa124](https://github.com/s3ntin3l8/runway/commit/05aa124e5c6fae80c2ad69054de84a3ed3b7c5c8))
* **sidecar:** resolve CodeQL findings in self_update ([a64f25f](https://github.com/s3ntin3l8/runway/commit/a64f25fcc4f6376688a862227a14a29a440ce48d))
* **sidecar:** resolve CodeQL findings in self_update ([0774b80](https://github.com/s3ntin3l8/runway/commit/0774b806b6909828eb22827658e98b86389792bf))
* **token_cache:** drop token-derived account_id from metadata log ([4fcf972](https://github.com/s3ntin3l8/runway/commit/4fcf972233f7bb191039b8568b76b2897c9259c9))
* **ui:** move the EDGE channel badge next to the sidecar name ([bbc4b8a](https://github.com/s3ntin3l8/runway/commit/bbc4b8a376b56ddccc46970f56f080629a6f0dc0))
* **webapp:** derive pct from used/limit, honor collector health, window chips ([1054c03](https://github.com/s3ntin3l8/runway/commit/1054c037c986f98bab14896770aecf148151c4e9))
* **webapp:** don't offer raw capture for sidecar-only providers ([25bbfa8](https://github.com/s3ntin3l8/runway/commit/25bbfa873784ae72e8c2454ac99b805640920460))
* **webapp:** readable activity heatmap in light mode ([5bfdb32](https://github.com/s3ntin3l8/runway/commit/5bfdb32bae4878d5019a536f606e8230316a3e80))
* **webapp:** settings nav appends segments and blanks content ([6ca8fcf](https://github.com/s3ntin3l8/runway/commit/6ca8fcf6544e15984a462f1a87c6366c30da9e83))
* **webapp:** stray scrollbar arrows on tab strips ([27b795e](https://github.com/s3ntin3l8/runway/commit/27b795e025acc9fcb4fdbf6a00c1f7d3de3759ff))
* **webapp:** use function-form manualChunks for Vite 8 Rollup typing ([10d274d](https://github.com/s3ntin3l8/runway/commit/10d274d2ec1e68d4c9b8d5a466e99d1cc2b011d6))

## [1.1.0](https://github.com/s3ntin3l8/runway/compare/v1.0.0...v1.1.0) (2026-06-09)


### Features

* **cost:** fall back to family rate for versioned model ids ([b4e1d7e](https://github.com/s3ntin3l8/runway/commit/b4e1d7eb6f251545a86c50d8a9281c856351db94))
* **display:** add selectable accent color themes ([8fc6c59](https://github.com/s3ntin3l8/runway/commit/8fc6c59fd3d81a7fce515552568db46a613d238b))
* **display:** replace letter-box provider badges with SVG icons ([653670d](https://github.com/s3ntin3l8/runway/commit/653670ddf2e9ab8dc8c4163fedee03a241365654))
* **fleet:** flag sidecars running an outdated release ([c956b6f](https://github.com/s3ntin3l8/runway/commit/c956b6f9ecc0f0a0e96ffb7148cd20b226660488))
* **frontend:** show Claude model version in model-mix legend ([020e091](https://github.com/s3ntin3l8/runway/commit/020e091c9e26fe690764d7bcb07b2c9d996d8956))
* **sidecar:** preserve Claude model version in model_id slug ([1ecabf1](https://github.com/s3ntin3l8/runway/commit/1ecabf1acd0819a9997f5205702f6141527a4aa9))
* **sidecar:** slim local settings UI, drop vestigial polling config ([2b9a242](https://github.com/s3ntin3l8/runway/commit/2b9a2425ad807cb40ea626e6b96ba6497afa4280))


### Bug Fixes

* add hidden username field to auth form for accessibility ([6d376c4](https://github.com/s3ntin3l8/runway/commit/6d376c45f0e443bde6146e19075153f83255e418))
* await checkAuth before initUI to prevent auth portal being hidden by race condition ([4f02127](https://github.com/s3ntin3l8/runway/commit/4f02127ceeb9edf6796862fab7c252fed8db5073))
* **ci:** gate on secrets instead of silently rewriting the baseline ([f460001](https://github.com/s3ntin3l8/runway/commit/f46000124578326b456316a33bcb1baa2db7603c))
* **ci:** gate on secrets instead of silently rewriting the baseline ([6b51ec5](https://github.com/s3ntin3l8/runway/commit/6b51ec54782dcf739d88bd0b064b03e6b3e70930))
* **codeql:** clear all 129 open code-scanning alerts in code ([#30](https://github.com/s3ntin3l8/runway/issues/30)) ([f33d8d5](https://github.com/s3ntin3l8/runway/commit/f33d8d54ad8c31edfac0b31c655cde7824b8386f))
* correct Anthropic Opus/Haiku seed rates to effective pricing ([c3dd778](https://github.com/s3ntin3l8/runway/commit/c3dd778f0a7494a1da9507e4d6314f08a81b2034))
* **display:** remove icon box border; add opencode-free icon mapping ([9217fcb](https://github.com/s3ntin3l8/runway/commit/9217fcb758a1f42562f65f1c40bd768486bd89ab))
* **display:** token expiry banner follows accent color ([f1b065e](https://github.com/s3ntin3l8/runway/commit/f1b065ecc088f6cb875c8ad0e683eee473775b8f))
* **display:** wire --accent-soft to --accent-dim so tints follow accent ([ab079a9](https://github.com/s3ntin3l8/runway/commit/ab079a9e98833449ecdf26143684c3be052364d9))
* **fleet:** always use calendar-month data for per-model and sidecar attribution ([27c68c6](https://github.com/s3ntin3l8/runway/commit/27c68c6afff451ec1a2eb363018a5b861fb6c7d2))
* **forecast:** align batch and per-card boundary-bucket handling ([e2b7a9c](https://github.com/s3ntin3l8/runway/commit/e2b7a9cfb51d890e1a09496cbf4d8c3f5c87080d))
* **forecast:** label insufficient-data cards "Gathering data" ([9ecb667](https://github.com/s3ntin3l8/runway/commit/9ecb6677bde8c3619953325d19db2e328ea4f1f5))
* **forecast:** report near-limit cards instead of "Won't exhaust" ([a987464](https://github.com/s3ntin3l8/runway/commit/a98746471f1a927bb68c968a986b7a818cafcaac))
* **frontend:** send admin key when fetching provider debug data ([e9c417a](https://github.com/s3ntin3l8/runway/commit/e9c417a729a5e4c7e151e1ef5bd5d71023a3486d))
* **frontend:** send admin key when fetching provider debug data ([2108586](https://github.com/s3ntin3l8/runway/commit/2108586bc6d79e217ae19a80cf49c927ac8f9cdd))
* **frontend:** vendor Sortable.js — CSP script-src 'self' blocked the CDN ([c137014](https://github.com/s3ntin3l8/runway/commit/c137014fbcfe7f4acd0fd477108a9f3c737d0939))
* remove Claude Design / Cowork quota cards ([cbebb36](https://github.com/s3ntin3l8/runway/commit/cbebb367b396d55d3b3730eab39cfb5a1f80c46a))
* reset "This period"/"Yearly" gauges on the user's local timezone ([8a444cc](https://github.com/s3ntin3l8/runway/commit/8a444ccc505c8a88f3fae16e363e35260904f9aa))
* **tokens:** forward codex refresh_token and suppress redundant expired-token banner ([f383b60](https://github.com/s3ntin3l8/runway/commit/f383b60f24fc126dedc03a5cee6a5e04beb62489))
* update Codex usage window from weekly to monthly ([5b6e0ed](https://github.com/s3ntin3l8/runway/commit/5b6e0ed1a27f3431e09583c1b69728e33f3d066b))
* vendor Sortable.js (CSP) + de-flake heatmap-tz tests ([32136af](https://github.com/s3ntin3l8/runway/commit/32136af09f5c4c2ea2f1e61c761510237b5c58b2))

## [1.0.0](https://github.com/s3ntin3l8/runway/compare/v0.13.0...v1.0.0) (2026-05-26)


### ⚠ BREAKING CHANGES

* **chatgpt:** Old _strategy_local_logs fallback removed

### Features

* accumulate per-model tokens in OpenCode by_model enrichment ([7b95643](https://github.com/s3ntin3l8/runway/commit/7b95643055479da125a3d78cd2035f65ccc543d3))
* **accumulator:** record quota snapshots on every upsert_latest_usage ([fa54596](https://github.com/s3ntin3l8/runway/commit/fa545962c0655f5cf2810bfc2ac41a6d82332966))
* add by_model aggregation to history endpoint ([9fa6ab7](https://github.com/s3ntin3l8/runway/commit/9fa6ab7df8141679baeb53bc17ddc8044ff62524))
* add CSS for expandable history rows ([e72c2fc](https://github.com/s3ntin3l8/runway/commit/e72c2fc9c2ca0763d48e90e4e919cda60928fdc9))
* **anthropic:** implement model-aware enrichment strategy ([f269841](https://github.com/s3ntin3l8/runway/commit/f2698411830bf8c692f032c5750fd77a1f556a8b))
* **antigravity:** surface card-only sidecars and standardize taxonomy ([5c6fdfb](https://github.com/s3ntin3l8/runway/commit/5c6fdfbe8b6e3c285bc1e15b39dca1898b7eabc6))
* **api:** /cumulative reads from usage_period_rollup with by_model/by_sidecar splits ([c80c4b0](https://github.com/s3ntin3l8/runway/commit/c80c4b0e644042b388cd0fbbf3973d4b4cf128f2))
* **api:** /fleet response includes per-account window_aggregations.longest ([9946e61](https://github.com/s3ntin3l8/runway/commit/9946e6130b95f7700352c0a43dfb4ce0f53a7606))
* **api:** /fleet sources sidecar_contributions from usage_period_rollup ([17521ec](https://github.com/s3ntin3l8/runway/commit/17521ecf5ad1c1641af67bdf7fc649d9bad985c5))
* **api:** /fleet/ingest accepts events[] and dispatches to EventIngestor ([2e86b88](https://github.com/s3ntin3l8/runway/commit/2e86b8898ffe808d4e9ce47a65f4ed6dfb3cf691))
* **api:** /fleet/ingest returns authoritative reset_anchors ([59b501a](https://github.com/s3ntin3l8/runway/commit/59b501aeabab00b381ec33753c8168afa26548a4))
* **api:** /usage/cost-forecast and /usage/anomalies endpoints ([a940327](https://github.com/s3ntin3l8/runway/commit/a940327721d930c647270db9297e195f5b4324bd))
* **api:** /usage/events endpoint with filtering and pagination ([081625b](https://github.com/s3ntin3l8/runway/commit/081625bf245f61a055c781cfc759a290789e756d))
* **api:** add /api/v1/usage/fleet — Most-Restrictive-Wins aggregation ([e4f4382](https://github.com/s3ntin3l8/runway/commit/e4f4382866503abda4fedd55f20a9c29c34de5c0))
* **api:** add /history/windows, /history/chart, /history/window-detail endpoints ([724034e](https://github.com/s3ntin3l8/runway/commit/724034e31cc1814bb1481f7781de4a7d4b395cc2))
* **api:** expose CumulativeUsage via /api/v1/usage/cumulative ([52c2fe3](https://github.com/s3ntin3l8/runway/commit/52c2fe3b1b2bde82a63ab4e08b310ac3e3f696fd))
* **api:** migrate /api/limits to read from LatestUsage table ([63bbe01](https://github.com/s3ntin3l8/runway/commit/63bbe01e22ae853b1b07d300658bb4ef0c54dc96))
* background OAuth token auto-refresh + modal dialogs + docs restructure ([cd49915](https://github.com/s3ntin3l8/runway/commit/cd499156645009cf8b80ffb52a14493446473391))
* **charts:** replace echarts legend with interactive HTML legend ([80c0731](https://github.com/s3ntin3l8/runway/commit/80c0731851c126a02e660021eabecb8a14a39bf1))
* **charts:** switch to hourly resolution for &lt;=7-day windows ([b410293](https://github.com/s3ntin3l8/runway/commit/b4102939f2753a870c9581f17fb76b4a735d84dd))
* **chatgpt:** add local enrichment strategy for Codex session logs ([423269b](https://github.com/s3ntin3l8/runway/commit/423269b8870ff4339d6988ed7a8046fdb7f92487))
* **collectors:** align all providers to Total Consumption token tracking ([a5f7c2a](https://github.com/s3ntin3l8/runway/commit/a5f7c2a2e6601449d55c2a5348aba33d822b3899))
* **collectors:** drop *_local mixins; server keeps api+web only ([93d7780](https://github.com/s3ntin3l8/runway/commit/93d77800f9bafb142821dc444f554a2bb5720fe3))
* **collectors:** drop server-side browser cookie scraping ([c184ca1](https://github.com/s3ntin3l8/runway/commit/c184ca1ca289b0554656cb3a4bd8b58162996696))
* **dashboard:** add forecast RISK/EXHAUST counts to fleet-strip ([280ec83](https://github.com/s3ntin3l8/runway/commit/280ec83d8f33cbb814341ae4b51c6c10274813cb))
* **dashboard:** aggregate shared quota pools + suppress misleading forecasts ([950fe89](https://github.com/s3ntin3l8/runway/commit/950fe89590767b077957dd6710734498f7ed3b46))
* **dashboard:** forecast marker on Fleet Commander gauges ([b393c80](https://github.com/s3ntin3l8/runway/commit/b393c801f1320235a92ab04151e18e033e9f3e5a))
* **dashboard:** forecast projection line on hero sparkline + percent/time/wording fixes ([c3cc43e](https://github.com/s3ntin3l8/runway/commit/c3cc43e879add4b82af57a196bb3ae00c6f435dc))
* **dashboard:** per-pool forecast badges and PAYG EoM forecast on Fleet Commander cards ([6931f2d](https://github.com/s3ntin3l8/runway/commit/6931f2d31fbf419aa873607717c536f28c534cb1))
* **dashboard:** token alert banner + debug modal expiry fix ([ea9ed77](https://github.com/s3ntin3l8/runway/commit/ea9ed770a45cc64d0df1af3f935edd52cd97c06a))
* **dashboard:** v2 redesign — horizon cards, HUD navbar, fleet health, race-condition fix ([5821c30](https://github.com/s3ntin3l8/runway/commit/5821c303bb67b939044f7aea73c0fcefe6d35172))
* **db:** add LatestUsage and CumulativeUsage tables ([dfa4a6e](https://github.com/s3ntin3l8/runway/commit/dfa4a6e9e5af74853c9d47b5a7a505a2798aef62))
* **db:** add QuotaSnapshot model for pct_used history ([7669884](https://github.com/s3ntin3l8/runway/commit/7669884ccb788619ec93104b42e7e8ac32bfa6eb))
* **db:** remove sidecar_id from unique constraints on latest_usage and cumulative_usage ([7b41618](https://github.com/s3ntin3l8/runway/commit/7b41618092bb12cddf9675dabcf41a777c74c6d1))
* **db:** wire pricing seed into init_db ([92a64c8](https://github.com/s3ntin3l8/runway/commit/92a64c8b1c93514498ffc9d6d74c4f040b386065))
* **events:** add kind column and error event emission for provider failures ([49a4aa8](https://github.com/s3ntin3l8/runway/commit/49a4aa8fd2b160812b5e2bbbd7ae6db20a6b86c6))
* **fleet:** centralized poll orchestration via _last_provider_polls ([422af26](https://github.com/s3ntin3l8/runway/commit/422af2667e006c6c3ccf2fd0b17b24bc352d4d0e))
* **forecast:** add model_id to all Anthropic card builders ([5e2cec2](https://github.com/s3ntin3l8/runway/commit/5e2cec29ed28d386055f98868d05dd5ce7ffc61b))
* **forecast:** comprehensive fix for Claude and OpenCode forecasts ([8c28f3c](https://github.com/s3ntin3l8/runway/commit/8c28f3c769fbf3c8b24274db5a15654db48c57be))
* **forecast:** extract trajectory mini-chart to shared component ([1066de8](https://github.com/s3ntin3l8/runway/commit/1066de8d008092548bc63756db0048e0d5f11440))
* **forecast:** pipeline refactor, anchor-at-now projection, drill-down, glide-path ([f007e5e](https://github.com/s3ntin3l8/runway/commit/f007e5e74c104751613eb60f95a27cfb42184553))
* **forecast:** remove forecast tab — signals relocated to dashboard and history ([6423888](https://github.com/s3ntin3l8/runway/commit/64238889a79ef697083c27716a4355228f099b57))
* **forecast:** rewrite forecast on quota-snapshots with Theil-Sen regression ([ff15841](https://github.com/s3ntin3l8/runway/commit/ff15841cb71041d5a6fd4a04e92ea8757ae0823b))
* **forecast:** rewrite forecast service against usage_events ([11c8b7e](https://github.com/s3ntin3l8/runway/commit/11c8b7eda3bd0db1f79348019a80cb08dbd1d133))
* **frontend:** add Display settings panel with 2-col, soft chrome, compact toggles ([3d4dd68](https://github.com/s3ntin3l8/runway/commit/3d4dd68af73246b5e2fdfa168492d0b72c4702e4))
* **frontend:** add fetchEvents/fetchWindowHistory/fetchHeatmap/fetchSessions clients ([b0d6297](https://github.com/s3ntin3l8/runway/commit/b0d6297b667c86b3cec11e5799c3368ce5af90f7))
* **frontend:** dashboard hero v4 redesign + frontend refactor + auth/perf hardening ([08d4a7c](https://github.com/s3ntin3l8/runway/commit/08d4a7c9d54a63b3b4ad4948eefdb9e4fb4100fd))
* **frontend:** Fleet Commander card sources by_model and fuel-dump from window_aggregations ([f806412](https://github.com/s3ntin3l8/runway/commit/f8064128d0b9958576c644bd1da46e6ac9d68faf))
* **frontend:** Run Now button shows spinner/check/error states ([18aa282](https://github.com/s3ntin3l8/runway/commit/18aa282bd44c7299fe7831d3adcf339a415b872d))
* **frontend:** use the pill logo as the header brand mark ([b0b31d8](https://github.com/s3ntin3l8/runway/commit/b0b31d8ec13eed0767a031f54f7aaf9fb9a70a76))
* **gemini:** enrich cards with token_usage and by_model via local session parsing ([db98611](https://github.com/s3ntin3l8/runway/commit/db98611554f6bb34213bf9e8ec5e25f5f7079079))
* **gemini:** populate token_usage and by_model via enrichment strategy ([a6c8f24](https://github.com/s3ntin3l8/runway/commit/a6c8f24fd8101051fa9beb650c779c0f21c570c4))
* history page window-first redesign ([ebaaf91](https://github.com/s3ntin3l8/runway/commit/ebaaf917d866d55ceda3f715008474bc0ae1bb81))
* **history:** add account column to usage snapshot table ([a081eb2](https://github.com/s3ntin3l8/runway/commit/a081eb235a78e6b8138f97c057ece09ae3b5cee3))
* **history:** add summary tiles and /history/deltas endpoint ([6881311](https://github.com/s3ntin3l8/runway/commit/68813116001bc20e84a0e4e55231d8921c8ccca1))
* **history:** add token usage and cost tracking to history views ([1db1e00](https://github.com/s3ntin3l8/runway/commit/1db1e00eeba3b6ec8ee082bd328fec087ea06233))
* **history:** clarify cache semantics across chart, tile, and sparkline cards ([0d8e0b4](https://github.com/s3ntin3l8/runway/commit/0d8e0b4171691387dc82d9ee1728cb5343fb9e66))
* **history:** dashed projection overlay on percent chart when window type is selected ([26eebb3](https://github.com/s3ntin3l8/runway/commit/26eebb397de03e1844721c16a287dce1b935b867))
* **history:** flat snapshot table with tokens, cost, and live badges ([68059a6](https://github.com/s3ntin3l8/runway/commit/68059a6df6697dfd7a034b031467738a486d3a56))
* **history:** inline cache show/hide toggle on the chart ([a2b3fe4](https://github.com/s3ntin3l8/runway/commit/a2b3fe412ae487e9508ca0ab700e2f302e248fc7))
* **history:** restore Chart.js chart style with new data source ([d30539a](https://github.com/s3ntin3l8/runway/commit/d30539a318ad2159e750514e464c1e69f3bf09ba))
* **history:** v2 HUD restyle — hud-panel chrome, seg controls, HUD table ([4bb7940](https://github.com/s3ntin3l8/runway/commit/4bb794018ef528fe3661c3bbf5b53176935c6178))
* **identity:** add resolve_account_id canonical account identity resolver ([ace8f3a](https://github.com/s3ntin3l8/runway/commit/ace8f3a35d092a7bb10867cfbab2ff8456978816))
* **identity:** wire resolve_account_id and merge_card_json into LatestUsage and CumulativeUsage write paths ([2203bea](https://github.com/s3ntin3l8/runway/commit/2203bead8e6b121aa38a60b028a4cd03719d2fc0))
* include per-model tokens in Anthropic by_model enrichment ([78c422b](https://github.com/s3ntin3l8/runway/commit/78c422b618eda4580bef08cff51170601905cb63))
* include per-model tokens in Gemini by_model enrichment ([477e686](https://github.com/s3ntin3l8/runway/commit/477e686a637a32009c0ae4d4dcc33f67ad4971ec))
* **ingest:** add EventIngestor with dedup, cost calc, and rollup updates ([2215150](https://github.com/s3ntin3l8/runway/commit/2215150eebd8839d2b0f347e1ffb5fca3223cee7))
* **ingest:** support deltas and poller db upsert ([90cf122](https://github.com/s3ntin3l8/runway/commit/90cf122b9d4615341ff22307d7f8227b21be1959))
* **merge:** add merge_card_json for fusing server and sidecar card payloads ([ff25736](https://github.com/s3ntin3l8/runway/commit/ff25736c17f7b361952e94933e3ec8f8fb350a43))
* **modal:** "models" section label on session cards ([68e25c6](https://github.com/s3ntin3l8/runway/commit/68e25c65955c7c73fb229db43420e3ad10f7e953))
* **modal:** add .m-detail CSS rule for session card second row ([a4f7018](https://github.com/s3ntin3l8/runway/commit/a4f7018f0472dfca690e01e4ad1ae3a3e694cd64))
* **modal:** add hover tooltips to hour-of-day heatmap ([7e671db](https://github.com/s3ntin3l8/runway/commit/7e671dbc5893d918c9e1fc76256ecd6c9621aef7))
* **modal:** add hover tooltips to monthly cost chart ([23404a3](https://github.com/s3ntin3l8/runway/commit/23404a3a2d22084ce143ebd6dfe339b8cfcbbd6e))
* **modal:** add quota trajectory section to provider modal Overview tab ([b1cac1f](https://github.com/s3ntin3l8/runway/commit/b1cac1fa84ee0cca7bd4a683e2fe258058f4a639))
* **modal:** cost pane with monthly bars, forecast, sidecar breakdown ([01e6d36](https://github.com/s3ntin3l8/runway/commit/01e6d36928049421335eee4b753d651374cf5fe4))
* **modal:** debug pane with provider metadata, sidecars, token health ([eadb315](https://github.com/s3ntin3l8/runway/commit/eadb315a4de08f654a5dc4e25d3813d952e9aff8))
* **modal:** enrich session cards with title, token breakdown, cache hit % ([7e41beb](https://github.com/s3ntin3l8/runway/commit/7e41beb0468338f59740d558c6661ba3b1422764))
* **modal:** overview pane with hero, KPIs, model mix, sidecars, history ([825de1e](https://github.com/s3ntin3l8/runway/commit/825de1e1ecebeed2ea1f1ef5d1e56f21c2dc5af0))
* **modal:** per-model breakdown rows on session cards ([8fe2a2f](https://github.com/s3ntin3l8/runway/commit/8fe2a2f717f9eef6b58ba8cb3a6e0c279c5c23cc))
* **modal:** provider detail modal scaffold + tab switching ([4223afd](https://github.com/s3ntin3l8/runway/commit/4223afd90468b0ab320c0ee1f80b7cdb519058cf))
* **modal:** replace events log with recent session cards in overview pane ([14eff5a](https://github.com/s3ntin3l8/runway/commit/14eff5a09da473cf76fed441f62be0cc0623fb68))
* **modal:** usage pane with heatmap, top sessions, throughput ([7a9d775](https://github.com/s3ntin3l8/runway/commit/7a9d775c84b1218102abc583dae4d64cbe361124))
* **modal:** wire overview tab to fetch 3 recent sessions ([ed56f2b](https://github.com/s3ntin3l8/runway/commit/ed56f2b9a755dd5fc41fe282cd7e1722c11101ed))
* **observability:** audit log, PII redaction, dashboard view ([c205610](https://github.com/s3ntin3l8/runway/commit/c2056101e8c32af891aa9a8bc94605f21c2dd0c6))
* **opencode:** add token breakdown fields and fix window type detection ([06c779b](https://github.com/s3ntin3l8/runway/commit/06c779bc224416f869391dd47b59c39d07d7cb83))
* **pricing:** add ChatGPT gpt-5.x model pricing and cost backfill script ([e44a900](https://github.com/s3ntin3l8/runway/commit/e44a900b3f2d720e0e4d5db84ff476b0da2ec481))
* **pricing:** add cost_calculator with effective-from price lookup ([a90c41b](https://github.com/s3ntin3l8/runway/commit/a90c41bf81deb9a977069152cdf11029d55672b4))
* **pricing:** seed provider_pricing with public rates ([d5a7d0c](https://github.com/s3ntin3l8/runway/commit/d5a7d0c8642040d152f58d0489a0ea830681cba9))
* **query:** add query_window_aggregation for per-window usage rollups ([16036a1](https://github.com/s3ntin3l8/runway/commit/16036a1111ab9488fd394ada6fa91b643f2adbe9))
* **query:** add query_windows, query_chart, query_window_detail ([fda9153](https://github.com/s3ntin3l8/runway/commit/fda9153690bccb67f3c6361db5b9ebcd99fdbd45))
* restore history & forecast pages after event-sourced refactor ([427417d](https://github.com/s3ntin3l8/runway/commit/427417d7700a63294fea284d83ffb6ecf695a14c))
* rewrite history table with expandable rows ([456d1e7](https://github.com/s3ntin3l8/runway/commit/456d1e767a7b7f0b630d63633d96025dcf526703))
* **rollups:** incremental period rollup updates per event ([b44566f](https://github.com/s3ntin3l8/runway/commit/b44566f86c1f900586625d073c17106dc3c547b3))
* **schemas:** replace UsageDelta with UsageEventPush in IngestRequest ([2048e08](https://github.com/s3ntin3l8/runway/commit/2048e08f64ceb30f95f9029bf168a2ca411684bf))
* **security:** multi-host startup gates + standard response headers ([c80a70c](https://github.com/s3ntin3l8/runway/commit/c80a70c2acabce75505a56496ee1bd7c43cc07c5))
* **server:** drop keychain access from collector_manager + credential_provider ([9126f39](https://github.com/s3ntin3l8/runway/commit/9126f396601ec9c10d72ad4047af9028d044879b))
* **services:** implement UsageAccumulator for delta processing ([e8df13f](https://github.com/s3ntin3l8/runway/commit/e8df13f8e5471554ccece2503087ad0e2b557102))
* **sessions:** add sort_by=recent param to sessions endpoint ([46747d0](https://github.com/s3ntin3l8/runway/commit/46747d0a9052f41e0d6b78759a013981a8a1b7d4))
* **sessions:** add token breakdown and cache hit % to session query ([94b24ec](https://github.com/s3ntin3l8/runway/commit/94b24ec5c964f80e8605af19358e4a7fec3a11dc))
* **sessions:** tag and surface subagent activity on session cards ([ba74ff9](https://github.com/s3ntin3l8/runway/commit/ba74ff91221c729c23bbc13140fe973fe1dd63ef))
* **settings:** v2 HUD restyle + accordion provider rows ([8d40256](https://github.com/s3ntin3l8/runway/commit/8d40256fb370bb144ecbead39f9867d02156336e))
* **sidecar:** add Anthropic event extractor ([96cc06b](https://github.com/s3ntin3l8/runway/commit/96cc06b7cf237a97f4156a5946c72ee283fdd736))
* **sidecar:** add ChatGPT/Codex event extractor ([b628c46](https://github.com/s3ntin3l8/runway/commit/b628c46f78160f28064860dd7149d9de1ee138ee))
* **sidecar:** add Gemini event extractor ([613e28a](https://github.com/s3ntin3l8/runway/commit/613e28ab60c51b33e9000e5b65396f954a7d1bb6))
* **sidecar:** add OpenCode event extractor with provider-supplied cost ([e775ea5](https://github.com/s3ntin3l8/runway/commit/e775ea5a8fe31ab43944a63e425ffba7f4c3fc03))
* **sidecar:** emit Anthropic events instead of cumulative deltas ([d05717f](https://github.com/s3ntin3l8/runway/commit/d05717f47423cd0fa6ae0348d27f7dd3282efd31))
* **sidecar:** emit email as account_id for Gemini and Codex enrichment from id_token ([819f3fe](https://github.com/s3ntin3l8/runway/commit/819f3fe357f4a8b93a6d591669a924ebf24651c0))
* **sidecar:** emit tokens_*/cost_usd deltas for Fleet HUD Wingman Pods ([c05b7ed](https://github.com/s3ntin3l8/runway/commit/c05b7eda358ee8569eeab2aee3e1b4a5adeb0737))
* **sidecar:** heartbeat-driven cadence so refresh button feels instant ([ac11c1e](https://github.com/s3ntin3l8/runway/commit/ac11c1ea86f43e4ec27d5767f007dc8a0cbf5d9e))
* **sidecar:** honor RUNWAY_API_URL / RUNWAY_API_KEY env vars ([895fb24](https://github.com/s3ntin3l8/runway/commit/895fb24757bdc590011bf9643ed448d9c17d5703))
* **sidecar:** implement usage delta tracking ([383d639](https://github.com/s3ntin3l8/runway/commit/383d6398c517ad445042126eeadc3d331f5d89ea))
* **sidecar:** log reset_anchors from ingest response ([4aee88c](https://github.com/s3ntin3l8/runway/commit/4aee88c34b1583bcd0d80f614042e0485b50c132))
* **sidecar:** persistent event-push watermark ([ec9e0e4](https://github.com/s3ntin3l8/runway/commit/ec9e0e4ed412ac78e5f9f4e9c3c6f8ae73bb36d1))
* **sidecar:** port Anthropic JSONL token enrichment from main ([cef7268](https://github.com/s3ntin3l8/runway/commit/cef7268d7b09b54297901933431c076fc069dad2))
* **sidecar:** port Gemini session token enrichment from main ([a22ecce](https://github.com/s3ntin3l8/runway/commit/a22ecce6f2e9fe202ba448f7c28fd31543554b31))
* **sidecar:** port OpenCode token enrichment from main ([216aafe](https://github.com/s3ntin3l8/runway/commit/216aafe2ab74bcec42d32bbdc45f7ef2cd3782a1))
* **sidecar:** propagate discovered account identity onto provider cards ([4298d75](https://github.com/s3ntin3l8/runway/commit/4298d75faaf4f7f3b04d424baae6aaa6612b4665))
* **sidecar:** ship Linux binaries (tray + headless CLI) ([f4c3541](https://github.com/s3ntin3l8/runway/commit/f4c354164de65b40a9330bebf26541464861cb5b))
* **sidecar:** wire chatgpt/gemini/opencode event extraction ([b86b3eb](https://github.com/s3ntin3l8/runway/commit/b86b3eb2862923b71d51015c2b8fa5773613694e))
* **spark:** add _buildQuotaSparkSvg and _buildXLabelsFromPoints for overview pane ([34b5b4e](https://github.com/s3ntin3l8/runway/commit/34b5b4e011587f15028f8e94524d17d0a7f7f944))
* **spark:** add _niceMax and _fmtTick axis scale helpers ([933fcd2](https://github.com/s3ntin3l8/runway/commit/933fcd27e4f18f41d1f66b3ec75d42fe87dd0297))
* **spark:** add hover tooltip showing time label and token count ([21f2718](https://github.com/s3ntin3l8/runway/commit/21f27184dec60976664cca9306751c01d5227406))
* **spark:** add X-axis label builder and axis/tooltip CSS ([9e74a30](https://github.com/s3ntin3l8/runway/commit/9e74a307e508a84a8dffef741340208c75e011ba))
* **spark:** compute Y grid lines from niceMax, return {svgHtml, yTicks, series} ([da7726e](https://github.com/s3ntin3l8/runway/commit/da7726ec5b459e423a068082cb0d70806ae81e95))
* **spark:** fetch quota chart data for overview tab and wire hover tooltip ([d13ed78](https://github.com/s3ntin3l8/runway/commit/d13ed78ee045516461b5828bdef6fec1bdb8eb0d))
* **spark:** rewrite wireOverviewSparkTabs and add wireOverviewSparkHover ([3e31da7](https://github.com/s3ntin3l8/runway/commit/3e31da7551448f1bad0b5f249527d711e124d1c0))
* **spark:** wire quota sparkline structure into buildOverviewPane ([e66c898](https://github.com/s3ntin3l8/runway/commit/e66c8982db91dedfa6f3f0b5ff04f3838cef8329))
* **spark:** wire Y-axis labels, X-axis labels, and unit meta into tab switching ([83439f8](https://github.com/s3ntin3l8/runway/commit/83439f8b7cb8abbb4032ac3b7a50a2c3465f75a4))
* standardize token counting and display across all collectors ([4ff65d6](https://github.com/s3ntin3l8/runway/commit/4ff65d643ee3d9346b9b2f18547a6bae561d14ed))
* **tz:** render timestamps in user's local timezone ([3db6d1f](https://github.com/s3ntin3l8/runway/commit/3db6d1f398286fe887d0d7b4f74ec794096375a2))
* UI-driven poll cadence + sidecar pause/resume ([da8bb10](https://github.com/s3ntin3l8/runway/commit/da8bb10d394bba705f34ff6f05eacde9f8d0b5db))
* **ui:** add dimension filters (account, window) to dashboard ([edefe54](https://github.com/s3ntin3l8/runway/commit/edefe54230b9fcc40e864be32dfe4bb76dc0d467))
* **ui:** add hero-equal class for equal width columns ([aaaf134](https://github.com/s3ntin3l8/runway/commit/aaaf134efb4c0cb99e835df6babee30d24153f51))
* **ui:** add styled tooltip to provider status light ([8fe15f0](https://github.com/s3ntin3l8/runway/commit/8fe15f0ff3f2e77cb973c8f45c7d62a89d0b9eea))
* **ui:** Fleet HUD frontend — Fleet Commander cards, Wingman Pods, Fuel Dump bar ([4ecaaa1](https://github.com/s3ntin3l8/runway/commit/4ecaaa1284a4d0992b8c84b17671395cbcf26d54))
* **ui:** implement Fleet HUD glide paths and Velocity cards ([3a5869d](https://github.com/s3ntin3l8/runway/commit/3a5869dd34b3ca43ae0ad8084c71531a76266b8b))
* **ui:** implement hero layout for forecast status summary ([a6be988](https://github.com/s3ntin3l8/runway/commit/a6be988ea7e25e7a08027ef98b78b4c1e1848bde))
* **ui:** increase forecast chart vertical space ([51c420e](https://github.com/s3ntin3l8/runway/commit/51c420e65166e457166fc0f53ac0ff8f38bd7d9c))
* **ui:** make forecast hero boxes equal size ([4680511](https://github.com/s3ntin3l8/runway/commit/46805114344e07ac989cf92cd08c9563a9156640))
* **ui:** match forecast table styling with history view ([4784007](https://github.com/s3ntin3l8/runway/commit/4784007cb1ebfced74eefadac72a024e9fc56386))
* **ui:** redesign forecast layout to match history view ([da4b380](https://github.com/s3ntin3l8/runway/commit/da4b380e38910f1db04151507f3401f7691912b2))
* **ui:** replace forecast dropdowns with dashboard-style chips ([8f9f954](https://github.com/s3ntin3l8/runway/commit/8f9f9543f3c4a1267dd9f9bd7760c69ee1d88602))
* **ui:** show token total on cards with token_usage data ([c428a47](https://github.com/s3ntin3l8/runway/commit/c428a47a38893471b2c8aabb000aa007488eb7a2))
* **ui:** split forecast kpis into critical and healthy groups ([399f3ec](https://github.com/s3ntin3l8/runway/commit/399f3ec9a2c3567594802e5c0073d123709b5f32))
* **ui:** widen detail modal from max-w-4xl to max-w-5xl ([a4052f0](https://github.com/s3ntin3l8/runway/commit/a4052f0aa3b5c0ac3d14dc11bae3a0b937f0f807))
* **windows:** add close_window aggregation ([a36d69d](https://github.com/s3ntin3l8/runway/commit/a36d69d6a41b00bfe86c503bcaf6bb9bdee9be21))
* **windows:** detect window-close at LatestUsage upsert ([de1d1f1](https://github.com/s3ntin3l8/runway/commit/de1d1f10059a9a3afa7d5664afd24925321027b1))


### Bug Fixes

* **accumulator+charts:** self-heal stale window_type rows + hard cap session X-axis ([0dedf0c](https://github.com/s3ntin3l8/runway/commit/0dedf0ca214becf36fb1565093559668790b8cac))
* **accumulator:** clear stale error stamps when fresh quota arrives ([c9cccc4](https://github.com/s3ntin3l8/runway/commit/c9cccc47948199262cab3daf5b886fedd786b3f3))
* **accumulator:** evict stale aggregate error cards when per-model data arrives ([f96418c](https://github.com/s3ntin3l8/runway/commit/f96418c0ca81a62d411aa67c4530ca40abbca18d))
* **accumulator:** guard cross-window-type delete for aggregate cards (model_id='') ([6f4cdd5](https://github.com/s3ntin3l8/runway/commit/6f4cdd546234bc048f2c95e5a921e62b4960a281))
* **accumulator:** satisfy mypy on delete().where() column comparisons ([fab4507](https://github.com/s3ntin3l8/runway/commit/fab4507303048d0a6ff29968db4f09aca85cba48))
* add missing provider_id to aggregated OpenCode cards and add frontend safeguards ([b531f3f](https://github.com/s3ntin3l8/runway/commit/b531f3f1972596c51e2cec1cf359785467322363))
* **anthropic:** deduplicate cards and simplify _primary_strategy ([7a6db8b](https://github.com/s3ntin3l8/runway/commit/7a6db8bb36655fe1138d81272ad44fcce7d16ed9))
* **anthropic:** implement global error prioritization and fix Claude CLI fallback ([e39267f](https://github.com/s3ntin3l8/runway/commit/e39267fd5d9b6916254181b34e8424cd36e0063f))
* **anthropic:** skip unknown null API keys to prevent duplicate cards ([571aebf](https://github.com/s3ntin3l8/runway/commit/571aebf5d27e4d40157184cec540d4c561fa8aee))
* **anthropic:** update Claude Design card title and fix token leakage ([b066fc8](https://github.com/s3ntin3l8/runway/commit/b066fc82df3a0322c5bc9109710cecaa6eb8ceed))
* **anthropic:** use primary card reset_at for enrichment window boundaries ([5464fea](https://github.com/s3ntin3l8/runway/commit/5464feabbdb95f225aa9589ae53e5a8e22f8d637))
* **antigravity:** emit account_id from sidecar; drop dead server collector ([5ddd203](https://github.com/s3ntin3l8/runway/commit/5ddd20376657b74df6966d52a8ae0757703ff97c))
* **antigravity:** include passive providers in poll cadence + prune ghost rows ([a659688](https://github.com/s3ntin3l8/runway/commit/a659688bc49d7a77857adf542b9673c65ea5c761))
* **antigravity:** only show card when IDE running or quota file exists ([4cfcd71](https://github.com/s3ntin3l8/runway/commit/4cfcd71890699eeb7abbe6cb937f2d79bf99665f))
* **antigravity:** parse ISO 8601 resetTime from LSP ([7d964d5](https://github.com/s3ntin3l8/runway/commit/7d964d5c6d38405cf0e1fc964b23c30926046ad2))
* **antigravity:** treat all MODEL_* internal ids as placeholders ([6727096](https://github.com/s3ntin3l8/runway/commit/6727096aa66cad791dd1eabbb239f429e694577b))
* capture primary metadata in chatgpt collector ([96fd7e4](https://github.com/s3ntin3l8/runway/commit/96fd7e493445d0793e862684d64cd4d2323b5112))
* **chart:** correct session forecast horizon, anchor, and add end labels ([c6ffb7e](https://github.com/s3ntin3l8/runway/commit/c6ffb7eff5fe47e64c5cdc2ef8e355f347b28e9d))
* **charts:** containLabel true and locale-aware tooltip formatting ([eee41c4](https://github.com/s3ntin3l8/runway/commit/eee41c45b46d534e8b6cd73e51aa56cf42da228a))
* **chatgpt:** roll forward old window reset in local enrichment ([9bd979f](https://github.com/s3ntin3l8/runway/commit/9bd979fe9adb9e1efb05790140923df789f4a33a))
* **chatgpt:** support chunked NextAuth.js session tokens and oai-sc cookie ([b2f6c4b](https://github.com/s3ntin3l8/runway/commit/b2f6c4ba26f938b6d8de7dd70e3c086d9b4bbeba))
* **collectors:** wrap sync file I/O in async paths (audit H5) ([1d6ed9e](https://github.com/s3ntin3l8/runway/commit/1d6ed9e2b9f3f82dd244910ca44e0c5e00a43417))
* **config:** unify config dir to runway (from runway-tracker) ([dc4b91e](https://github.com/s3ntin3l8/runway/commit/dc4b91e95c1c066b30059a9fc4e12ce75421cc89))
* correct provider attribution and unit formatting for intercepted error cards ([f7ab49b](https://github.com/s3ntin3l8/runway/commit/f7ab49b933328777188c35d3aaeadd56253b11a7))
* **dashboard:** center + flow-wrap the 2-col empty cume subtitle ([e004766](https://github.com/s3ntin3l8/runway/commit/e004766c425ae8cdd487a67256710cc4792759fb))
* **dashboard:** collapse empty cumulative tray to one full-width row ([cd92b01](https://github.com/s3ntin3l8/runway/commit/cd92b01b00820ba216936375df4b2a098dd42ee8))
* **dashboard:** fix PAYG badge z-index and unify single-quota card layout ([8756e43](https://github.com/s3ntin3l8/runway/commit/8756e438ac67f31aba3309a713457ab4ab511d11))
* **dashboard:** force 2-line empty cume in 2-col mode ([55fdf7a](https://github.com/s3ntin3l8/runway/commit/55fdf7ae4a97a9c6c94fa1f77d5dd001a8833e29))
* **dashboard:** keep empty cumulative label on one line, split sub for 1-col ([6ba9631](https://github.com/s3ntin3l8/runway/commit/6ba9631b46a5596eccf67d9e3b68c00f4dfe953e))
* **dashboard:** make empty cumulative tray text larger and breathe ([54e2e72](https://github.com/s3ntin3l8/runway/commit/54e2e727d3ae706b04403c6520a160b84f11c20b))
* **dashboard:** make every cume row 3 lines for visual consistency ([e9de3ba](https://github.com/s3ntin3l8/runway/commit/e9de3ba159dde6618366edd4020359154b441bda))
* **dashboard:** move glide-path comment below meter bar in pool rows ([a0f087e](https://github.com/s3ntin3l8/runway/commit/a0f087eaf1e6df0492efb0516104ef5d4505e0fc))
* **dashboard:** push fc-velo cells below PAYG badge; add glide status to pool rows ([67895b9](https://github.com/s3ntin3l8/runway/commit/67895b9139e45c4dace62456ea2908f8ff1246fc))
* **dashboard:** stretch empty-cume row so subtitle can wrap, not overflow ([cb2e1c1](https://github.com/s3ntin3l8/runway/commit/cb2e1c12de052a7f154ef29d4eccce182a12c56a))
* **dashboard:** suppress modal-open click during edit/drag mode ([7511442](https://github.com/s3ntin3l8/runway/commit/751144234b5edd3572ecc42db6c5e01aedfb4d41))
* **dashboard:** surface reset time + EXHAUSTED label on fully-drained crit cards ([b3d1c9d](https://github.com/s3ntin3l8/runway/commit/b3d1c9db366d10e058adf4812e8bd589b836923d))
* **dashboard:** token banner link, text polish + session chart 12h guard ([4f61e5d](https://github.com/s3ntin3l8/runway/commit/4f61e5d96316da606705deeae0a984284252b63d))
* **dashboard:** unset .card .sub ellipsis on empty cumulative subtitle ([5234f26](https://github.com/s3ntin3l8/runway/commit/5234f267c89f60cc469397e77aabd8b28f4b7375))
* **dashboard:** wire drag-to-reorder for fleet commander cards ([85eb4c8](https://github.com/s3ntin3l8/runway/commit/85eb4c8a16157a375e33c90b9660292087adc1d8))
* **db:** add model_id to LatestUsage unique constraint via table recreation ([0b74e41](https://github.com/s3ntin3l8/runway/commit/0b74e41073c93afcf7ea8fefc7c9577f3e5bea33))
* **db:** apply WAL/busy_timeout at connect, drop BEGIN IMMEDIATE ([ab9c56c](https://github.com/s3ntin3l8/runway/commit/ab9c56c8ac6e170b0bc19c44aa7130b7fd2d501f))
* **db:** stub broken endpoints and remove compaction after schema reset ([706eabc](https://github.com/s3ntin3l8/runway/commit/706eabcbe1e4e61e927bb7cb431dcb3161df0085))
* **extractors:** stop double-counting cache tokens for gemini + chatgpt ([5d9599b](https://github.com/s3ntin3l8/runway/commit/5d9599b501b67eda40accfda779f2a682ac1595f))
* **filterbar:** keep search box on same row when chips overflow ([727b202](https://github.com/s3ntin3l8/runway/commit/727b2028046d1356b4e10c4c94886f167764d093))
* **filterbar:** prevent chip text wrap and hide scrollbar ([35d6ffe](https://github.com/s3ntin3l8/runway/commit/35d6ffeeedc49461d3488fe0e79337f71efbfec3))
* **fleet:** align provider_ids and unblock per-model dashboard data ([26e98d1](https://github.com/s3ntin3l8/runway/commit/26e98d1997c1d0227ce9706d32ed6850eede7b1c))
* **forecast:** ensure ECharts library loads before rendering chart ([7997d37](https://github.com/s3ntin3l8/runway/commit/7997d37949bc8bcc6468f1e76b4739c94582f813))
* **forecast:** remove service_name from identity key for quota matching ([d64cdd2](https://github.com/s3ntin3l8/runway/commit/d64cdd21a453e0f2b2dde32dd69e2910c11425ef))
* **forecast:** resolve mypy union-attr and ruff E711 for SQLAlchemy NULL check ([6c6bf71](https://github.com/s3ntin3l8/runway/commit/6c6bf71f86549e8942b2c8cde39ed584162c09a3))
* **forecast:** trim batch snapshot cache to current window before regression ([51a997a](https://github.com/s3ntin3l8/runway/commit/51a997ad13a19c8fc2da89162888aa4ea31472be))
* **frontend:** use the pill logo as favicon ([f4a596f](https://github.com/s3ntin3l8/runway/commit/f4a596f0988af23ab9ec6572df00ae6ef3d09387))
* **gemini-oauth:** close the refresh loop so tokens stop flipping to expired ([9717126](https://github.com/s3ntin3l8/runway/commit/9717126954c3e66e33f923109c4d1b51c796506b))
* **gemini:** emit versioned 3.x model ids and add Gemini 3 pricing ([4ead1b3](https://github.com/s3ntin3l8/runway/commit/4ead1b37ac874c5a488f578227e2a371d1746002))
* **gemini:** extract account label from OAuth id_token ([06f8090](https://github.com/s3ntin3l8/runway/commit/06f80901d225746479b290b6ed444325984f1965))
* **gemini:** inherit account_label from cache metadata in fallback token path ([553512d](https://github.com/s3ntin3l8/runway/commit/553512dd66e66b4b400411285ea1fb7838c97ec0))
* **gemini:** keep the bucket carrying real quota when classes collide ([5240544](https://github.com/s3ntin3l8/runway/commit/5240544875104e988ea81ec06d0edb2995a14520))
* **gemini:** safe timestamp compare, dedupe model mapping, fix smoke test ([bf2c23f](https://github.com/s3ntin3l8/runway/commit/bf2c23faa58ab43452aba8125f114cde6f674ff2))
* **history:** apply provider filter client-side on snapshot table ([638020f](https://github.com/s3ntin3l8/runway/commit/638020fac51c03c2c8a034e87752a2f55ed03c3f))
* **history:** associate model breakdowns with specific windows ([c869db6](https://github.com/s3ntin3l8/runway/commit/c869db6ced125576e5cba4d96a977159412964b2))
* **history:** bucket fill series by window type, not calendar day ([f9b18fb](https://github.com/s3ntin3l8/runway/commit/f9b18fbe1306ee2f6c313c17610c4529268b9bb1))
* **history:** chart loading, fill dedup, variant labels, empty expand ([534e5c1](https://github.com/s3ntin3l8/runway/commit/534e5c11678de082b4b771baae61213f6cb7d597))
* **history:** connect forecast overlay to historical line end ([63b7ade](https://github.com/s3ntin3l8/runway/commit/63b7ade9e4a8b7932b19e42a2e045ff4fbad732c))
* **history:** correct burn rate, label ranges, per-model snapshot rows ([f5434bd](https://github.com/s3ntin3l8/runway/commit/f5434bdd1972430c9c6a8443105a5978b9b8e11d))
* **history:** correct pct_used derivation and deduplicate closed windows ([1064710](https://github.com/s3ntin3l8/runway/commit/1064710ad036f6699509e0c7868e83d9338f8f42))
* **history:** dedup open/closed windows, days filter, split columns ([13631a1](https://github.com/s3ntin3l8/runway/commit/13631a1714d62be74c11376be5a00ee0cee585e2))
* **history:** emit explicit UTC offset on naive snapshot timestamps ([d5abafc](https://github.com/s3ntin3l8/runway/commit/d5abafc7afa7cd51d2bbc9122b1da049c311f1fc))
* **history:** hide Services pills with no data in selected window ([74e8dfe](https://github.com/s3ntin3l8/runway/commit/74e8dfee1332f3134a22903e812c41aa3c6aae76))
* **history:** hide window selector on tokens/cost charts ([d5139e6](https://github.com/s3ntin3l8/runway/commit/d5139e650b3b4a180ef8c2f8c3aa416dc7ee4d2d))
* **history:** hide zero-usage sparkline cards + diagonal cache stripes ([9e25d45](https://github.com/s3ntin3l8/runway/commit/9e25d45a644312176ae337c963b5f2119250212e))
* **history:** improve data fidelity by fixing compaction data loss and delta truncation ([029dac2](https://github.com/s3ntin3l8/runway/commit/029dac21316ffde771290208f378bd1b4507a822))
* **history:** prevent metric double-counting via hierarchy filter ([55699d1](https://github.com/s3ntin3l8/runway/commit/55699d1611a885bb94ab9fc77c17f0f315ce3cbd))
* **history:** render per-model quota lines in chart ([77e043b](https://github.com/s3ntin3l8/runway/commit/77e043b85f1535bfc7c194306b6c7266edcdc49b))
* **history:** server-side multi-provider filter so pagination matches visible rows ([a0181ee](https://github.com/s3ntin3l8/runway/commit/a0181ee91d8f011cdd88cc0bdb2b2ce79da94be6))
* **history:** show fill series for all providers, match selected time range ([3f2d68f](https://github.com/s3ntin3l8/runway/commit/3f2d68f6aafa924228034c6d47aff85ac469c36f))
* **history:** shrink TIME column to content width ([b0e4df1](https://github.com/s3ntin3l8/runway/commit/b0e4df1cfc9833c7d8a518ee2c7e77e05a46b781))
* **history:** store arrays per window slot, add monthly column, filter by_model to session windows ([09365e3](https://github.com/s3ntin3l8/runway/commit/09365e36410ce4c72d9852f8e0b761329e71d65c))
* **history:** suppress burn rate inflation via first-read baseline and flattened payload ([0a127e0](https://github.com/s3ntin3l8/runway/commit/0a127e053fb2ce16a4bfd5938acd2069376fed43))
* **history:** surface mid-bucket peaks and fix zero-pct pagination ([18af59b](https://github.com/s3ntin3l8/runway/commit/18af59baa8315a74a26eb4ac80f24405df7cd691))
* **history:** use getUserTz() resolution chain for all date display ([040e46e](https://github.com/s3ntin3l8/runway/commit/040e46e165946bd6c5c44930882d946b25c10e19))
* **identity:** improve email regex and remove redundant condition ([b073c90](https://github.com/s3ntin3l8/runway/commit/b073c90fa02625dd05dcbfcb38861d70aad26f3d))
* **identity:** thread account_label through UsageDelta for consistent canonical_account_id resolution ([09bbcee](https://github.com/s3ntin3l8/runway/commit/09bbceee555a346d3703322e9942c2e087260476))
* **identity:** widen TLD regex and document provider_id parameter ([6ef2625](https://github.com/s3ntin3l8/runway/commit/6ef2625ae40c83a2e39fa9c751cb86e46d440968))
* **ingest:** atomic batch ingest + concurrency-safe rollups ([c18cbf7](https://github.com/s3ntin3l8/runway/commit/c18cbf775435c90a996a6845e7bf66e330cae23f))
* **ingest:** rate-limit POST /ingest at 600/minute per source IP ([5b95a14](https://github.com/s3ntin3l8/runway/commit/5b95a147805b3fb9d44fa2cf526ab3fd912fdcfb))
* **ingest:** wake poller on token push, force collector re-sync ([3f09c44](https://github.com/s3ntin3l8/runway/commit/3f09c448a937e729df1a87ee8358394b398db7fc))
* **lint:** apply ruff format to satisfy CI formatter check ([a1b1baf](https://github.com/s3ntin3l8/runway/commit/a1b1baf3c9d9034b920bf0fec15f8408b21c7e42))
* **lint:** sort datetime imports in recost_events.py ([9a9ac1b](https://github.com/s3ntin3l8/runway/commit/9a9ac1b30580ac94b719748fb3f4313d8592193b))
* **logging:** render server + sidecar log timestamps in user's local tz ([2175b7a](https://github.com/s3ntin3l8/runway/commit/2175b7a298fec047002219ee360c00a5de89a96e))
* **merge:** fix _join_distinct to split comma tokens before dedup ([ff12388](https://github.com/s3ntin3l8/runway/commit/ff123885bfe8893682e02ad5a47b8560785c1675))
* **modal:** compute window-reset countdown from reset_at, not the reset label ([eca5f8c](https://github.com/s3ntin3l8/runway/commit/eca5f8c09d0535cab76561a626f45fae9e601af2))
* **modal:** kill horizontal scrollbar in provider detail modal ([32e18e0](https://github.com/s3ntin3l8/runway/commit/32e18e00d7c6a7912e9194c115135c0789365ad5))
* **modal:** kill horizontal scrollbar in provider detail modal ([06a9863](https://github.com/s3ntin3l8/runway/commit/06a98631f50c31ca00f47e69052876e2c585f5d7))
* **modal:** normalise heatmap API dicts in sparkline and heatgrid builders ([c1924f3](https://github.com/s3ntin3l8/runway/commit/c1924f3f3ed48cf0e564a015aad69cbb0f25c225))
* **modal:** populate debug timing fields and fix token health filter ([29e07b7](https://github.com/s3ntin3l8/runway/commit/29e07b7d95755989392384c0d4eb2016872cdeef))
* **mypy:** resolve type errors in event_query and credential_provider ([c25d760](https://github.com/s3ntin3l8/runway/commit/c25d760ad753fc2a035aedb2f63314459a92b028))
* **mypy:** silence call-overload false positives in history SQL select ([52dc77a](https://github.com/s3ntin3l8/runway/commit/52dc77a043c1eea5e452f92bcf23728322f51f04))
* **mypy:** suppress SQLAlchemy/SQLModel false-positive type errors ([c2443c8](https://github.com/s3ntin3l8/runway/commit/c2443c89ad5adfa8288c89a7a44d3920702456c4))
* **oauth:** add token-endpoint backoff and gate aggressive recovery on 429 ([e103ba7](https://github.com/s3ntin3l8/runway/commit/e103ba75f282e5dbff380f1ea61a49592229a296))
* **opencode:** correct pct_used, remove debug dump, and add web API tests ([b2607c1](https://github.com/s3ntin3l8/runway/commit/b2607c1296dbc5817e2cb50527086b329175fa23))
* **opencode:** deduplicate fleet cards from stale pre-fix sidecar events ([e925bbd](https://github.com/s3ntin3l8/runway/commit/e925bbd927eb66470c073cd74ffac7ec39bbf00a))
* **opencode:** keep synthetic free-tier entry alive after a rollup wipe + fix modal model-mix fallback ([a650bfd](https://github.com/s3ntin3l8/runway/commit/a650bfdf8796946e1e40c06fc2f41c3f77efb7ac))
* **opencode:** robust model naming and server-side identity propagation ([14a3402](https://github.com/s3ntin3l8/runway/commit/14a3402e76aaf1d8f6db3047739b9c0c4753e2f0))
* **opencode:** split free-tier events + show calendar-month per-model strip ([3559e26](https://github.com/s3ntin3l8/runway/commit/3559e26847e3764e78718f9a190a269d04e518d8))
* **opencode:** support new React Suspense format for /usage page ([dc8195f](https://github.com/s3ntin3l8/runway/commit/dc8195f1f94781ae49046d01b6f5133481da2cb2))
* **poller:** repair closed-transaction bug and source label accuracy ([aa1c1c6](https://github.com/s3ntin3l8/runway/commit/aa1c1c69dcb558cc864c01daa8bd31bc07ebc161))
* **poller:** upsert collected cards into LatestUsage; fix force-collect ([796ccb6](https://github.com/s3ntin3l8/runway/commit/796ccb6e490603cdeed554bdfc0b72601bbbc20e))
* preserve token_usage and msgs in history additional entries ([4db90f7](https://github.com/s3ntin3l8/runway/commit/4db90f738b085adbc29fb6a4d769c6349dc995c9))
* **pricing:** align Gemini cost calculation with official rates ([d2f993d](https://github.com/s3ntin3l8/runway/commit/d2f993d57557a65e9979c8739de17f47919a9c30))
* **quota:** cluster pools by explicit pool_id, not behavioral similarity ([cf0fe1c](https://github.com/s3ntin3l8/runway/commit/cf0fe1ce1609279e4deb7b6aa9acb5dd84cc1800))
* roll forward old window reset in gemini and anthropic local enrichment ([0a9b994](https://github.com/s3ntin3l8/runway/commit/0a9b994eb35c97dd8dfc33885741ce8540ac89e1))
* security and reliability hardening from code review ([2bdf65c](https://github.com/s3ntin3l8/runway/commit/2bdf65c4e3bda1f55e7d9514110f530dff861a22))
* **sessions:** add tokens_reasoning to breakdown, tighten cache_hit_pct test ([f924676](https://github.com/s3ntin3l8/runway/commit/f9246761154078eb2afafeca9e27b6e1a2337b96))
* **sessions:** split cache read/write, replace hit% with cache% of total tokens ([1f017b5](https://github.com/s3ntin3l8/runway/commit/1f017b563174f30124a90a1b92ea4e9a6b191107))
* **settings:** eager-load nav counts + show real strategy IDs in provider meta ([c4e88db](https://github.com/s3ntin3l8/runway/commit/c4e88db8479c6b8012650435176b3ea8ed49e10b))
* **settings:** fix host/port mono spacing and browser-pref input overflow ([e20a12f](https://github.com/s3ntin3l8/runway/commit/e20a12f22e13cb695e5191a9f24166508c775ef1))
* **settings:** prevent timezone select from overflowing the control column ([f7f40fe](https://github.com/s3ntin3l8/runway/commit/f7f40fe2e3040d0741647de3edecc88df37cb173))
* **settings:** replace misleading strategy meta with effective poll interval ([b5600c0](https://github.com/s3ntin3l8/runway/commit/b5600c0ea8d31961d7e7091151493c666bb704f1))
* **sidecar:** align config + HMAC secret with the project's .env ([4ffe14e](https://github.com/s3ntin3l8/runway/commit/4ffe14e70b57f9913f9f62a3860d30785cf1daf3))
* **sidecar:** always classify Antigravity as weekly for history continuity ([c7ea177](https://github.com/s3ntin3l8/runway/commit/c7ea177f4628ad7c92fbffd3d29129e042270b40))
* **sidecar:** coerce antigravity model_id, harden clock-skew detection ([287d63d](https://github.com/s3ntin3l8/runway/commit/287d63d5ab4b311d19c31a1e1fb05030bb94c64d))
* **sidecar:** drop deprecated *_jsonl_enrichment rules from registry ([1fb3c9c](https://github.com/s3ntin3l8/runway/commit/1fb3c9c940c3e80c4128aeeb7482ed7e3a4afc7c))
* **sidecar:** emit 100% card for Antigravity models with exhausted quotaInfo ([e794e68](https://github.com/s3ntin3l8/runway/commit/e794e68cf3c6f83272f094c3ab5651a223e58953))
* **sidecar:** emit critical health for exhausted Antigravity cards ([c9bf3a6](https://github.com/s3ntin3l8/runway/commit/c9bf3a6bd290e9f00b12513edc08696e22535baa))
* **sidecar:** infer Antigravity window_type dynamically from reset_at duration ([1f64758](https://github.com/s3ntin3l8/runway/commit/1f647585aa16e0721fcb53b09b4086d020fbd0b6))
* **sidecar:** pass -a to lsof so port discovery is scoped to the LSP PID ([ae08766](https://github.com/s3ntin3l8/runway/commit/ae087668303e9806544d060eb2f972e484480b03))
* **sidecar:** repair scripts.sidecar_pkg import + batch event posts; bump server body cap ([bd9cc22](https://github.com/s3ntin3l8/runway/commit/bd9cc22d93181b1ec366c3283447a6a6bd5c1f75))
* **sidecar:** report a real version instead of "unknown" ([6875b07](https://github.com/s3ntin3l8/runway/commit/6875b071872a2ed8f60b6edde06599e6055b9660))
* **sidecar:** scope Antigravity pool_id by quota family ([31f6522](https://github.com/s3ntin3l8/runway/commit/31f65227363ddd0928b31bd37e1700b0329a339c))
* **sidecar:** use OpenCode account email instead of hardcoded "default" ([34d5c16](https://github.com/s3ntin3l8/runway/commit/34d5c162177cc636f7db109ddc2142c579205cf4))
* **sidecar:** window Gemini token enrichment to 24h and align with daily quota cards ([5da73ec](https://github.com/s3ntin3l8/runway/commit/5da73ece8487316ae6d1db3e0c9d90ba7f556954))
* **test:** move DaemonRunner test out of TestCodexAccountEmail to correct class ([7a172a6](https://github.com/s3ntin3l8/runway/commit/7a172a6f464785b8790d91f08ab41f133c9bc69e))
* **test:** parameterize table name in migration test SQL helper ([371c300](https://github.com/s3ntin3l8/runway/commit/371c300f5ef6e49641d4aec471b84b2f8e14773a))
* **tests:** reset slowapi rate-limit counters between integration tests ([8dbab11](https://github.com/s3ntin3l8/runway/commit/8dbab11ea9a6e75d8aff76e7c98c95af051ab8c8))
* **tests:** update test_ingest_invalid_payload to reflect optional metrics field ([0ec3365](https://github.com/s3ntin3l8/runway/commit/0ec3365d2037e02edc5c38c191aedef939f2f6a4))
* **tests:** use relative timestamps and mock Session in poller wake test ([c4030da](https://github.com/s3ntin3l8/runway/commit/c4030da2846e7fff7d6aa6fd0283a3c4ceb68976))
* truncate long card subtitles to prevent badge overflow ([3a77134](https://github.com/s3ntin3l8/runway/commit/3a77134b018b2437f566e590d482a8d69bc8e973))
* truncate long card titles and subtitles to prevent badge overflow ([e71959c](https://github.com/s3ntin3l8/runway/commit/e71959ccf6433cafc110256f9f86206e5587b813))
* truncate long card titles and subtitles to prevent badge overflow (input.css) ([eed3495](https://github.com/s3ntin3l8/runway/commit/eed34951d01175d19f9faa0dfe0c6b18bf07d46b))
* **tz:** inject timezone config synchronously into HTML on page serve ([31b9740](https://github.com/s3ntin3l8/runway/commit/31b974012e58a49ef32e0e10487f1e9564a40071))
* **ui:** fix status light tooltips and cleanup dead code ([2715cb4](https://github.com/s3ntin3l8/runway/commit/2715cb4cb78b518d9d8009f49d9d01c2f211e028))
* **ui:** improve reset time display with today/tomorrow labels ([d9f9ac4](https://github.com/s3ntin3l8/runway/commit/d9f9ac421b2beae270c983f797256b983b8106ac))
* **ui:** locale-aware number formatting in provider sparkline strip ([189fbd9](https://github.com/s3ntin3l8/runway/commit/189fbd9b8d86f9ba19f2e3f2302b7edb5eb35514))
* **ui:** remove timezone suffix from local time display ([e4c4289](https://github.com/s3ntin3l8/runway/commit/e4c42894d0778ec5619473b893ee54c53c9a8e59))
* **ui:** restore relative time on card HUD, keep formatResetDisplay for modal only ([a2c1c2c](https://github.com/s3ntin3l8/runway/commit/a2c1c2c51eafe879fc1b9931d2de618debb2d6a4))
* **ui:** use formatResetDisplay for modal reset field ([cbd3a43](https://github.com/s3ntin3l8/runway/commit/cbd3a43e3b69ef0b1106e237fa41334b04cfa8b2))
* **window:** exclude kind='error' events from window aggregations ([3cf5cb4](https://github.com/s3ntin3l8/runway/commit/3cf5cb4e271b358fe96578adbe19ef6280c14698))
* **xss:** escapeHTMLAttr also escapes \", &, &lt;, &gt; ([c04d3ff](https://github.com/s3ntin3l8/runway/commit/c04d3ff60f270afc6c5428262ee56e29b8ce67cf))


### Performance Improvements

* **history:** SQL-based aggregation for dramatic performance improvement ([f316fe8](https://github.com/s3ntin3l8/runway/commit/f316fe8d6bb6cc6d6b5978be117bbf7d938982e8))
* **history:** SQL-side snapshot bucketing + client SWR cache ([4cfe78f](https://github.com/s3ntin3l8/runway/commit/4cfe78fd8e514cd5e1ad701ad04684003c7bac40))
* **queries:** batch N+1 in query_snapshots live windows (audit H2) ([c5b640c](https://github.com/s3ntin3l8/runway/commit/c5b640c2a685452284b914d274dd78faf8dfb776))


### Reverts

* **compaction:** restore main's bucket_fn implementation ([5f99b87](https://github.com/s3ntin3l8/runway/commit/5f99b872071bf4f1453025674542194075a66a1a))

## [0.13.0](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.12.2...v0.13.0) (2026-04-24)


### Features

* account label overlay, special-model window routing, and history table rework ([a78dafe](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a78dafe3df19dc24981cf46a9fc2dede1f286a60))
* Add enrichment pattern for combining API + local token data ([62193be](https://github.com/s3ntin3l8/ai-usage-tracker/commit/62193be613de7e38852cdabbcb2e6e5002d89fa6))
* **anthropic:** enrich API/web quota cards with local log token data ([78fa375](https://github.com/s3ntin3l8/ai-usage-tracker/commit/78fa3755b1a53cebe4e21e15b3c59f7835154dcd))
* **anthropic:** fold model-specific seven-day quotas into weekly window type ([bb09bd2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/bb09bd2a62d830d8b0a49ca2ada772a0bd2abeb8))
* **antigravity:** enrich card fields with provider_id, account_label, model_id, used_value, reset_at ([c57ce6a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c57ce6a31e883cd6ed928ba972accf6574fd5602))
* **claude:** optimize web api collector and improve raw data debugging ([6d27af0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6d27af0db882092b23f2bd4f335b67c09649c637))
* **claude:** support credits format in extra_usage ([00899ce](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00899ce7e82e10a68681e694c9cef7a2f639b171))
* **collectors:** standardize architecture and align file naming conventions ([1b95f78](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1b95f7809904c295418f66183069550a6cc10557))
* **config, docs:** Unify config dir to 'runway-tracker' and enhance collector docs ([6fd2c10](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6fd2c10343b480ed483bdc21ee66d729dd78e639))
* **external_metrics:** deduplicate antigravity cards across sidecars, keep latest per account ([d4e4110](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d4e4110d577b993b8e6221e988df28646f221ea0))
* **forecast:** add forecast service, schemas, and unit tests ([9a5f747](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9a5f7471adb3e338cf0580a63589643d2a4c148d))
* **forecast:** add FORECAST SPA view with KPI strip, table and chart ([bd16dec](https://github.com/s3ntin3l8/ai-usage-tracker/commit/bd16decf9e7b83dbc484c9d2754fcb20deece0d8))
* **forecast:** add GET /api/v1/usage/forecast endpoint + integration tests ([ce4632e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ce4632ebf3f61ab9e4cd8039f71ff4e21b4e46b4))
* **forecast:** add GET /api/v1/usage/forecast endpoint with filter tests ([7f1659e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7f1659eab165bcb04c0a0214cdeeb3976f26fa0d))
* **forecast:** add inline forecast projections to dashboard cards ([959ff74](https://github.com/s3ntin3l8/ai-usage-tracker/commit/959ff749cae13e32826daacaeef1aff014ecf3c4))
* **forecast:** add inline forecast projections to dashboard cards ([eb55832](https://github.com/s3ntin3l8/ai-usage-tracker/commit/eb55832efd244e8761c258998722093993ad652f))
* **forecast:** add usage forecasting feature ([a62806d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a62806d67aa96698f88bf2bd7f9bb0127b079d83))
* **identity:** implement unified identity extraction and fix account label persistence ([49e243d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/49e243db0358f1b66db51c3fd586b69968485f3c))
* implement aggressive Anthropic token refresh on 429 errors ([16e82e4](https://github.com/s3ntin3l8/ai-usage-tracker/commit/16e82e4a6284322428bf8cab701355c9eda20fa1))
* implement auth portal and fix internal oauth connection ([f857238](https://github.com/s3ntin3l8/ai-usage-tracker/commit/f85723827098b7468ef61ed14029a7b08f867561))
* **opencode:** enrich web-API cards with local DB token breakdown ([9432013](https://github.com/s3ntin3l8/ai-usage-tracker/commit/943201313ca52054fbec7d26a80957ef4e7d0bb1))
* **opencode:** manual auth cookie + /usage page Free/API tier cards ([2ba126b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/2ba126b4dac37f48451e6c553127159fd00617cb))
* **sidecar:** add circle outline to macOS menubar icon ([d77fb3a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d77fb3a426d20f70fc627f4eaddccadfbe12df6c))
* **sidecar:** add kimi_coding provider entry to registry ([39b6d73](https://github.com/s3ntin3l8/ai-usage-tracker/commit/39b6d733e03888c0741f2639e4d25f37538d8ab9))
* **sidecar:** browser-based settings UI ([85857c5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/85857c519ae5fac504e23dc842038704f3ddc06d))
* **sidecar:** clean white template icon for macOS menubar ([c4a1e8c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c4a1e8c5f7d73bcf4c3fe7b7db9dc9f6af70c2cd))
* **sidecar:** detailed per-provider logging + antigravity LSP probing ([7ab206a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7ab206aa045a82cd2acd902c4cb814edf1196e3f))
* **sidecar:** enrich antigravity cards with structured fields, fix file paths ([7dc98e8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7dc98e821742f2e2aa06a082b0346b5f18877f99))
* **sidecar:** fleet management features — version reporting, stale alerts, remote trigger, hot reload, Linux autostart ([0fd11b2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/0fd11b22e7806773ca2676f4cb078e4af5e2074d))
* **sidecar:** increase settings page width from 480px to 600px ([5132e96](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5132e96003edbc15e2bbc052a8eafe64578d20aa))
* **sidecar:** logging, fleet registration, about dialog, logo icon with status dot ([99e0c26](https://github.com/s3ntin3l8/ai-usage-tracker/commit/99e0c266b390c7738e8b79ee03f7d903cd56ffd1))
* **sidecar:** settings improvements, log viewer, provider toggles, fleet logs ([e43d174](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e43d1742ffdd08ea3c2777cb88984f0fb5a04c8a))
* **source:** split data_source mechanism and input_source origin ([8d7cf1e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8d7cf1e95d2f33792427b87e74c2269db0a433ea))
* standardize polling intervals and enhance UI transparency ([ee538c8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ee538c821bf7b9e647bb89ef1ae91a4cc7f2480a))
* **token-health:** show token source (sidecar vs local) in Token Health panel ([4986f99](https://github.com/s3ntin3l8/ai-usage-tracker/commit/4986f9920fba6e33a2fd9368b91316e73a941d86))
* **token-health:** surface ProviderConfig API keys and session cookies ([a323772](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a3237725579b5c4c68fe2e5d3975f9f8747ee3f7))
* **ui:** add peak tracking to history charts ([34d0574](https://github.com/s3ntin3l8/ai-usage-tracker/commit/34d0574bfd0b381cd3887fe5360f98fc8a78796c))
* **ui:** aviation HUD redesign — B612 Mono, amber phosphor, CSS token system ([c1f6a62](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c1f6a627566b4b2c9dd6a1f35def56e740474ed6))
* **ui:** refine Token Health dashboard and account identity discovery ([5442df5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5442df5fd4cd421fd9fff77f7dc9ca3c54bd5f6a))


### Bug Fixes

* account_label, chart windows, credit providers ([a20ea82](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a20ea827006577468dd52b5d26e09f31ec22a968))
* add raw history endpoint, fix chart data flow, improve formatting ([7539740](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7539740344e9156c6904c59ba7a0dfd917fd9853))
* **anthropic-oauth:** include seven_day_omelette in window name_map and core_keys ([286f72e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/286f72e06d83e15fa8c97300860cdcd0e0f72341))
* **antigravity:** fix _format_reset guard, add missing credit card keys, add sub-minute display ([4d34154](https://github.com/s3ntin3l8/ai-usage-tracker/commit/4d341546b279c5f0d3fda57cf66f2ca04805aa41))
* chatgpt account_label always default + raw data view invisible ([7c8fe50](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7c8fe5063283edb33cd70314208e424080108534))
* **claude:** improve tier extraction and add debug labels ([d9f30c5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d9f30c5f24bebd17d06b753cb6ade6509c684176))
* **collectors:** guard tier_label NameError when extra_data is present without windows ([c45e04d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c45e04dfb4bf5f9a5c688fad3586a5ba8db60f81))
* **collectors:** hold reference to fire-and-forget create_task in anthropic_web ([6051ee9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6051ee9043a2d48cb71060a20ce48fe5113d182d))
* **external_metrics:** always copy card before appending to candidates ([b01173c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b01173c80ac675150817a05b71fe6f4df6de0343))
* **forecast:** align filter guards with history endpoint, patch public API in tests ([1244437](https://github.com/s3ntin3l8/ai-usage-tracker/commit/12444374906739d4e04de428fd9d612ab4fef166))
* **forecast:** prevent provider filter self-narrowing on filtered reload ([31f0f3f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/31f0f3f053e27ad73c47c744251be59d9cb09348))
* **forecast:** report near-zero projections as stable (fixes Claude appearing unchanged) ([70fb664](https://github.com/s3ntin3l8/ai-usage-tracker/commit/70fb6647d532121ffc452cea21a88f7b01e44809))
* **forecast:** require 4 samples before projecting, show stable without number ([d29c87a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d29c87a49eba19795b39c72dca5f441f63681fec))
* **forecast:** resolve mypy type errors and strengthen percent-unit test ([b0f7155](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b0f71553547701ee9bb798aa2ce236eb80e9cdd2))
* **frontend:** correct '&lt;' escape entity in two view modules ([be14a36](https://github.com/s3ntin3l8/ai-usage-tracker/commit/be14a3654ef4c6903c5215bb3e22814d4398a297))
* **frontend:** pass event explicitly to handleResetProvider instead of reading window.event ([b3b5454](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b3b5454a4abf3073fa09ca47743125797e5f0e89))
* **frontend:** register chart resize listener once at module load ([686f67a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/686f67a215a771f2b64b938692d178baa48bf655))
* **frontend:** remove duplicate initHistoryView and gate post-auth dashboard load ([150eaf8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/150eaf848a37f7f1c45f3c66b5337b97a2411a5b))
* **frontend:** use data-value attributes and event delegation for filter pills ([fb226e6](https://github.com/s3ntin3l8/ai-usage-tracker/commit/fb226e6d271aeafbb399fea74f20a14c27b89c0b))
* **gemini:** reverse token priority to avoid picking up sidecar tokens in local mode ([057e50e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/057e50e938a8e97a026c7e9c2f1cb5940509f971))
* **health:** prioritize custom account labels for file-based tokens ([c3c374c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c3c374ce728f383490a20f5df198cafa059990e2))
* hide zero values in history table ([9120458](https://github.com/s3ntin3l8/ai-usage-tracker/commit/912045885f47ae852e00dd30e4f69130e6aedae7))
* **history:** services filter now applies to chart as well as table ([e353291](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e353291696c380ae3afea90e7879768e0a56f8f3))
* **history:** use epoch-based bucketing so snapshots within a bucket collapse ([10de0ba](https://github.com/s3ntin3l8/ai-usage-tracker/commit/10de0ba74a10b68c725f3648783a428cb715785a))
* improve window classification and account_label display ([84a0c71](https://github.com/s3ntin3l8/ai-usage-tracker/commit/84a0c71529ce14ae28eaa86b27bc43d587e7f099))
* **networking:** allow remote access when APP_HOST=0.0.0.0 ([68671db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/68671db274fb5917d6249f8a87a8b0fbeee711e9))
* **poller:** include service and window identity in dormancy hash ([290af11](https://github.com/s3ntin3l8/ai-usage-tracker/commit/290af11e22a52f1f15165de76f17b2f0b93beb0d))
* **providers:** restore settings UI input fields and fix Ollama data source detection ([5087caa](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5087caae28cac982645157d2e48f284f1f617818))
* **sidecar:** 5 security/correctness bugs from code review ([286d497](https://github.com/s3ntin3l8/ai-usage-tracker/commit/286d4975ecbbefb3d001c3929f2c7c74a9a74d40))
* **sidecar:** 6 bugs + cleanup from code review ([f9d1b58](https://github.com/s3ntin3l8/ai-usage-tracker/commit/f9d1b588afc2b6135d58bc6e6842e3db79b7cabb))
* **sidecar:** add pystray-level diagnostics to tray.run() ([e240bec](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e240bec5ee4553779978dd684804bc81a75a2eb8))
* **sidecar:** add Windows GitHub CLI path for hosts.yml token extraction ([a2106f1](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a2106f13cc3e1c6548d09e19fc40a7fdf7c05f32))
* **sidecar:** address five bugs found in code review ([ccfaf25](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ccfaf25ee4b1eb87f9f3764b555bee33d622a7cd))
* **sidecar:** enable console=True + add startup diagnostics for tray debugging ([f46e38b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/f46e38bf828fae968051cde03a73eb499e82e262))
* **sidecar:** explicitly set icon.visible=True in setup callback ([5c89a4a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5c89a4a89049e543fcc806d75d8b1e79a52a2c23))
* **sidecar:** fix f-string lint in tray diagnostics ([f530ed3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/f530ed3e697aef1b6532ab2b550556a696da71bf))
* **sidecar:** guard notify() call against Windows notification failures ([8f37cd6](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8f37cd64cc20bc1b5724c667249a09225cc03a90))
* **sidecar:** guard reset_ts parsing, align credit health fallback, use is-None check ([44dba60](https://github.com/s3ntin3l8/ai-usage-tracker/commit/44dba604d35de5add162a04855b4114d1baba7e4))
* **sidecar:** remove unused sys import in __main__.py ([d882cd3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d882cd358b8864145f18444a3b82b89465bf2de4))
* **sidecar:** use PowerShell for Antigravity LSP process/port detection ([c655699](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c65569971c040988d75bd433407a65d2e9ef3eb1))
* stabilize brittle history test and add pip-audit ([77be7db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/77be7dbd332be7d15fd74b9d997d2361a07ddad9))
* **tests:** give forecast endpoint tests an in-memory DB session ([00727c1](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00727c18d9013e8efa63c462045b0a43120facce))
* **tests:** isolate test_ingest_key_default_detection from .env file ([b106d62](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b106d62a65064378743243df29212b86b58af46b))
* **tests:** prevent flaky multi-day history test from spilling into a 4th day ([d156f20](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d156f20dd22c23dea6a35d77d57c161cc81f82e1))
* **tray:** transparent icon background + larger icon size ([efc2df3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/efc2df353ace3f52fc934012b52b4978540a742d))
* **ui:** remove spurious backtick that terminated buildCard template literal early ([176615c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/176615cc42ff23f6ace87ff0f29fe288fe1f2482))
* update .env file path in dev makefile target ([b146f18](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b146f18ac5af5f4e69ea3a6b4cb0cb0b139b5e0e))
* use bucketed timestamps for grouping to handle slight timing differences ([a1b187e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a1b187e0186fab87762082123eeb2b696ea751bd))


### Performance Improvements

* **charts:** keep ECharts instance alive across metric/window/peak toggles ([6afb035](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6afb0353c657fbf012288f36f769128c4bb26cf6))
* **frontend:** skip auto-refresh when tab is hidden; catch up on visibility ([4ce6805](https://github.com/s3ntin3l8/ai-usage-tracker/commit/4ce680581ee528be94ad0360f11f4d7f006efac1))
* **history:** scale raw DB fetch limit to requested output size ([5002d26](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5002d2648e4ad381738fe64fa09beeb83b0b9e71))
* **smart-collector:** shallow copy in _tag_as_cached, keep deepcopy for fresh result ([7a9ddf0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7a9ddf0d83216d4e789703dbcf49f8b7ea75fe22))

## [0.12.2](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.12.1...v0.12.2) (2026-04-14)


### Bug Fixes

* **build:** declare sidecar.py stdlib imports as PyInstaller hiddenimports ([401a54f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/401a54f321d162c2c73aed668a6dab40ad981be8))

## [0.12.1](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.12.0...v0.12.1) (2026-04-14)


### Bug Fixes

* **build:** resolve PyInstaller spec paths from repo root via SPECPATH ([9a9a236](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9a9a2367c940b82e31891615f85d54921f460848))

## [0.12.0](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.11.1...v0.12.0) (2026-04-14)


### Features

* **5A:** Chart.js token volume charts on History tab (stacked bar + line toggle) ([30a6dc2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/30a6dc2e99bccf1732ee8e4beb58b343e5344210))
* **5B:** add CSV export to /api/v1/usage/history?format=csv ([8f1046e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8f1046e355274bda8a889c8a4cd72b6632a84cb7))
* **5B:** add WebhookConfig SQLModel table ([45a511d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/45a511d5442a17410e97fefbabfbb8a91275d9e5))
* **5B:** CSV download button in History and Webhook Alerts section in Settings ([672a511](https://github.com/s3ntin3l8/ai-usage-tracker/commit/672a51174ef1cc780c1ffc9e1ff35435350af49a))
* **5B:** webhook breach detection service with Discord and Slack payloads ([36cc907](https://github.com/s3ntin3l8/ai-usage-tracker/commit/36cc90707d6bdebbbc7e4cd4658982587bb20947))
* **5B:** webhook CRUD API, test endpoint, and poller breach detection integration ([054bd11](https://github.com/s3ntin3l8/ai-usage-tracker/commit/054bd11c35e67aec2168a596f9e070086de8ac82))
* **5C:** smart polling sleep mode — 2h interval after 45min of no quota change ([b4b043a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b4b043a354d440d8195bcd50f42843859827d97f))
* add configurable network binding with security warnings ([8aa8a01](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8aa8a016d3f731c4598b61b825ed7057d671eda5))
* add data retention compaction service (60d hourly, 180d daily) ([90a0323](https://github.com/s3ntin3l8/ai-usage-tracker/commit/90a0323755be98f6227d302903d6312bf57cae0a))
* add Dockerfile and .dockerignore for containerized deployment ([c8db689](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c8db68955c5fcc5ea25995fa9cac46c2e15a1253))
* add JsonFormatter for LOG_FORMAT=json structured logging ([bb4499f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/bb4499f61f0943e266410af4983b641fbac27727))
* add multi-model support for Antigravity IDE tracking ([ad03a0f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ad03a0f6534367a14563991d1342a588eb00d2a8))
* add sidecar and ingestion improvement ideas to documentation ([3bbaac8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3bbaac83b558dd23a0e651447f02c0130184e005))
* Add Sidecar Ingest API for external metric tracking ([93632d9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/93632d9c0ea7c34ed78727e12db9a4a2e3e1230f))
* add usage_url links and last updated timestamp to detail modal ([8df811c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8df811c3dd14dfc133a84d63a222e7afafa7e410))
* align Claude collector with robust gold standard ([feb86cc](https://github.com/s3ntin3l8/ai-usage-tracker/commit/feb86cc0d04dfc7b8862aa5f4949ca8433bfb897))
* align collectors with robust strategies and harden authentication ([5f18223](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5f18223698c576646286338b820a4a64cfb90fdb))
* **auth:** implement aggressive credential autodiscovery for GitHub and Gemini ([ad322c9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ad322c99829c79cca786389e15a37cd4b19cba3e))
* **backend:** add /api/v1/system/dashboard-layout GET+PUT ([04df5bd](https://github.com/s3ntin3l8/ai-usage-tracker/commit/04df5bdcc188659272848f4e14e500fa07200216))
* **backend:** add dashboard_layout_json column to SystemConfig ([c0b2097](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c0b209725cfccf9af61859aa4d3b582d262ff030))
* **chatgpt:** implement web scraping for account tier and cookie harvesting ([91cc13e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/91cc13e7a5d58f3a38046de993b4c04bcef5214d))
* **ci:** add sidecar-release workflow to build PyInstaller binaries on version tags ([5074c0f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5074c0f1dc47b6f7657f374940dcc066efb7155a))
* **claude:** add provider identity and keyring support ([0f131da](https://github.com/s3ntin3l8/ai-usage-tracker/commit/0f131da6c62dd507b323aaab2f5197be3033b542))
* **claude:** add Web API fallback via Chrome cookies and enhanced local log parsing ([c701cce](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c701ccebf896a21338e005adddd62eaef935e146))
* **collector:** implement global timeout for concurrent collections ([6996a4a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6996a4a729ad4098cfbdca759ed54a54015e30b3))
* **collector:** lazy load collectors and move limits to config ([9194187](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9194187e84e122aa76e3d6779a38edf9d93db65e))
* **collectors:** implement consistent API error caching across all collectors ([f1a9730](https://github.com/s3ntin3l8/ai-usage-tracker/commit/f1a97307cf7fe99c7f9d4feebab659dc28060959))
* **collectors:** Implement smart differential fetching to reduce API calls ([ff72bc2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ff72bc29b2283b346b54aec464220bb0868ec6f7))
* **dashboard-reorder:** drag service rows on the dashboard summary card ([fb4a2f3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/fb4a2f3833e93b3f5021a5440558fcd9e085be52))
* enable OpenCode Go dollar-based usage and GitHub Copilot live tracking ([faa0c0e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/faa0c0e48d6586e479f1b24d9d9fbb5cd4acd8ea))
* enhance Antigravity credits and Claude paid usage tracking ([09ac1d9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/09ac1d9836307a0a8eeecaa27134f21384106037))
* enhance branding and documentation ([e458f44](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e458f448dbc388e13f529e8a1cd120152ec1b9cf))
* enhance quota cards with raw values, data sources, and unlimited state ([6fa3082](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6fa3082c7629068f307dffe7d78713c03a1739c4))
* enhance sidecar with Claude cookie scraping and Flatpak/Snap browser support ([a27594a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a27594ad420633913a01989653b25d4b2dfe5c4a))
* Feature 5D — native desktop sidecar (macOS menubar + Windows tray) ([1dcc7a3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1dcc7a30aedc99bbdaeed4d80263561d7a54432c))
* Feature 5D — native desktop sidecar (macOS menubar + Windows tray) ([1dcc7a3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1dcc7a30aedc99bbdaeed4d80263561d7a54432c))
* finalize AI usage tracker with 11 resilient collectors and documentation ([057e5a0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/057e5a0f6408ddbebfd721b7e35e0c0a29461f7b))
* **frontend:** add code splitting with separate view modules ([3d33df2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3d33df2cf8dba8fac4d959be11b7bb54a8aa28e2))
* **frontend:** Add comprehensive JSDoc annotations for type safety ([a235cf0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a235cf0e8c1675d68e7d22cb7c75fcc26a02a278))
* **frontend:** add editMode + layout cache to STATE ([b986cd9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b986cd96d517a71298164478bcddfc8e8190e544))
* **frontend:** add getDashboardLayout + putDashboardLayout ([46abe8f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/46abe8f0acafcdb246c853b0072e9d0cb30258a6))
* **frontend:** add layout helpers for dashboard reorder ([ef2411b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ef2411b36fa497f639133ba88b04d41fcd204167))
* **frontend:** add Sortable.js lazy CDN loader ([33ab94a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/33ab94a2a184810b766a984b43f7813f476d6d8e))
* **frontend:** auto-refresh, bright mode, pace icons, layout improvements ([8ba4bc8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8ba4bc890f8367c474e937c9e67804ae7ceb2e15))
* **frontend:** edit-mode toggle + drag-to-reorder via Sortable.js ([35f0414](https://github.com/s3ntin3l8/ai-usage-tracker/commit/35f041487239b849fc623d50404d0605df15276f))
* **frontend:** extract dashboard into separate lazy-loaded module ([7593478](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7593478c20279787e0ca8b879d26c8d940a32ad9))
* **frontend:** extract Fleet view into separate module ([4fbd5a8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/4fbd5a865e3163c6020a403172c81cbfde97ebcd))
* **frontend:** persist active tab via URL hash ([b3eee58](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b3eee58ec74c19cb80c9f598261318b1b220bf47))
* **frontend:** persist ui state and toggle visibility for cards ([a75717c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a75717c15907a9db423a20ccda8dba981b5938e9))
* **frontend:** render dashboard with saved layout applied ([07e6159](https://github.com/s3ntin3l8/ai-usage-tracker/commit/07e6159a74963664d6c565d2502f8743897c154f))
* **frontend:** stamp data-provider-id/data-card-key + grip glyph ([cf7a6fa](https://github.com/s3ntin3l8/ai-usage-tracker/commit/cf7a6fa9f9b39db4217dcd037159f8a1cdea0faf))
* **frontend:** unify header controls as icon-only buttons ([8235435](https://github.com/s3ntin3l8/ai-usage-tracker/commit/82354356e57b2969542a569c6c94fc718646076b))
* **gemini:** consolidate model quota cards into families ([cd75dd2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/cd75dd2e79a2dfe068ec3171efd647e30fa15afe))
* **history:** adapt bucket granularity to selected time window ([d53365a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d53365a45a4c4119fcc48cb09125fad0252c857e))
* implement Antigravity IDE 9th service with real-time telemetry from quota.json ([e5e6321](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e5e6321d61d613d5f50b94b87a979789eb94bdb9))
* implement ChatGPT Codex local log parser for remaining capacity ([d1b0927](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d1b09277464ac02a9b4acbd4701b2381d8cdea39))
* implement Claude OAuth token refresh with persistence ([a23d612](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a23d612cff167dabb58cafc3f624ea9c602fee12))
* implement cross-platform path support and improve chrome cookie extraction ([ed166b7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ed166b71aa0e8010a7192419c0dd948557af03be))
* implement GitHub Copilot API integration with subscription fallback ([578799a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/578799a699eb21cbbffc3b7439f1c960a934980e))
* implement GitHub OAuth Device Flow and multi-browser cookie support cleanup ([06902d2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/06902d25d3334c624be583ea68424d5bac462ddc))
* implement multi-browser cookie support (Chrome, Edge, Firefox, Safari) and enhance sidecar extraction ([79e9f1d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/79e9f1d668a7101b22137519b05269dd9f0ba4a6))
* implement sidecar ingestion API and listener pattern ([c522934](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c522934519c628064de3dc7f90d391cc50678768))
* implement UI drill-down for detailed quota metrics ([6c26b86](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6c26b86ac490d967ba0ee4087670405ec4f13296))
* initial local-first AI runway dashboard with 8 collectors ([daee28b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/daee28bf7fe03c427c061e7ecd4f73981716ea93))
* integrate internal monitoring improvements and harden collectors ([92b64c2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/92b64c2196ee27853a5e50f7065b317337f4c1b4))
* keychain consolidation, OAuth auto-discovery, and codebase hardening ([b56ddb5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b56ddb5a37d9176467728001a9ed9c1c2416481d))
* migrate Settings to pydantic_settings.BaseSettings with LOG_FORMAT field ([50da05c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/50da05c28c07c99d1c8f135af32e2bf8e66aa305))
* **opencode:** add multi-window limit cards (5h, week, month) ([5d83c67](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5d83c67b9622971881f0ff9650d3fd605b1ae0ea))
* **opencode:** add sidecar aggregation for multi-host usage ([b0e7f3d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b0e7f3d534829b8636d9b489977a9dcc746af2a4))
* **opencode:** implement web API collector with Chrome cookie support ([b18b1d1](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b18b1d17e235c06d92bbd1b0e0d57d6921b25351))
* replace Tailwind CDN with production build setup ([00326f6](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00326f687dc9c56067a02b6d0813e98c315824bd))
* setup CI/CD workflow and enhance test structure for GHCR ([e3eab6d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e3eab6d69ae1e2d61b5848f7abcdc276ab75bec7))
* **sidecar-app:** add autostart login-item install for macOS and Windows ([89dae97](https://github.com/s3ntin3l8/ai-usage-tracker/commit/89dae974b14733a180c3fd2999ff0ecaf235d322))
* **sidecar-app:** add GitHub Releases update checker ([52b49d7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52b49d77d34ccbefe40d426eafb498d54cf3a05d))
* **sidecar-app:** add PyInstaller spec files for macOS and Windows ([94fe008](https://github.com/s3ntin3l8/ai-usage-tracker/commit/94fe0084c1b5dc32e3b185372ef917b53094caf3))
* **sidecar-app:** add sidecar_app package skeleton with tray, daemon, and config modules ([8668210](https://github.com/s3ntin3l8/ai-usage-tracker/commit/866821052b38b360f3353526956987fe9dfd77ca))
* **sidecar-app:** wire first-run notification and menu action callbacks ([17a14a2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/17a14a20d107c98f3190b380859fef5246c5872b))
* split zai/kimi into API and Plan/Coding variants ([6692bb4](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6692bb4122365e6b1b87943c96c6626e48e13c2f))
* trigger daily snapshot compaction in background poller ([a444d10](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a444d10cc53091d9fa94418b40b89452c21edb13))
* **ui:** add buildProviderSummaryCard component ([52e028c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52e028c3f40a8446b7505cc56a0c7fab67582fd6))
* **ui:** add health overview bar to dashboard ([00ac8e3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00ac8e3f0bcb3e4afb8c9a238741511fdf5b41a2))
* **ui:** add provider drill-down modal with sparklines ([691139c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/691139c712d28d08c577a8f1e3d41155d5830889))
* **ui:** add provider sparkline strip to history tab ([792265d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/792265de19bb0bec3eb6ba03a807a2b4084caf3c))
* **ui:** add time range, metric switcher, and CSV filter to history tab ([50affd5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/50affd58777756e2862ed8f4bb79564835bbf275))
* **ui:** add Window filter dimension to dashboard filter bar ([97ea70f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/97ea70f8c98d406d01209360541f6e5b5d5dcd11))
* **ui:** wire provider summary cards into dashboard grid ([09ac40f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/09ac40f221c089f1b6dc20a25cf5ca297790fcb6))
* update zAI collector to use verified monitor endpoint ([d052f51](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d052f511d81ffab743f0d9a72ae69de2faefab25))
* upgrade Gemini collector with OAuth API support and sidecar integration ([1482190](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1482190752d304f55177f7613b60948ffe06e1b5))


### Bug Fixes

* **5B:** address code review issues in webhook CRUD API ([ece8b84](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ece8b84fb8e14abc93355015c296aaec187ee65c))
* **5B:** address code review issues in WebhookConfig and webhooks service ([5c25b43](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5c25b43482246c8b66a02ad51032d74c4cb65238))
* address post-redesign UI and backend issues ([ae0bd82](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ae0bd822bdb9d258dbc3c6365602ada4bb288e9c))
* **anthropic:** offload blocking file I/O in _get_claude_local_enhanced to asyncio.to_thread ([00d7780](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00d77808a4dca5e6687ba80b69be5a5c7ed180f8))
* **backend:** prevent duplicate cards when default + dynamic collectors coexist for same provider ([ccde053](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ccde053d58a8c6fe9f85b573200c37fc515264c6))
* **build:** declare setuptools package discovery in pyproject.toml ([9af08fc](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9af08fc1995bc3cce24b3a98c8ba9b8b1e66081a))
* **chrome_cookies:** use AES-128-CBC instead of AES-GCM for v10/v11 cookie decryption on macOS and Linux ([0440c6e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/0440c6eccf731eb2f6f1b2bb789ec958f39db619))
* **ci:** move Docker + sidecar builds into release-please.yml ([8c88844](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8c8884463895de136806fcc0f7a7eddb8dd9b02f))
* **ci:** trigger build-and-push on release published event ([9e579db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9e579db8cf8542e3f5f52ea737cc8dfef06f33d4))
* **collector:** fix Kimi and MiniMax providers with new features ([a747c80](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a747c80db1278435469a36e02660b0336d77bd74))
* **collector:** improve Anthropic and related collectors ([9ad1782](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9ad1782c035dcb804c0416f7066bde1f9f75549a))
* **collector:** improve GitHub Copilot collector ([8200bcf](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8200bcf194c8cadcf34af18526759bb262aaa521))
* **collector:** improve Ollama and other collectors ([5cb30fd](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5cb30fd7f73c738d9bd636e603b939321246fdc9))
* **collector:** improve OpenRouter and OpenCode collectors ([a748c1c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a748c1c62aa6412683097ac751e53ba63baad523))
* **collector:** merge zAI collectors into single provider ([3c48eb7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3c48eb7279b129249c5e7351c3e68ef531f87587))
* comprehensive bug fixes and test improvements ([7c7ebb4](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7c7ebb4070897307acc271ce8e019d7e2b553a9e))
* consistent timezone handling and OpenCode rolling window display ([b78020c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b78020c95ec3edae33c3cbf123210d1e2a8975ec))
* **core:** improve backend services and configuration ([ccf4630](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ccf46302ac694117225f7a08f2bc0ed044d9a0ea))
* **dashboard-reorder:** allow modal open in edit mode, subtle smaller grip ([9e46dd8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9e46dd8d9a0e7bb387b02542ada1e927761fba58))
* **dashboard-reorder:** bright-mode styles, exit on tab switch, whole-card drag, subitem reorder ([5d36fbe](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5d36fbea6b3cc5c6e87c16082d97d7741a4c1a1c))
* font sizes, polling, filter default, GitHub identity, bright mode ([6111da7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6111da76184acbceb40942d1fec7d059bdd6fd23))
* **frontend:** correctly calculate remaining value in card subtitle ([7d0d808](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7d0d808ce68ff5cdd4bc64452c0be031e814dd53))
* **frontend:** define isDisabled in buildModalContent to fix ReferenceError ([6b6c8d8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6b6c8d867cc67a5509c1ee08d6e2675e37eaf162))
* **frontend:** don't re-sort provider modal items after applyOrder ([084e76f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/084e76ff3f265623cc0708efcff2fe171184c0f0))
* **frontend:** improve settings UI and components ([ab12f07](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ab12f071b1906adaa0f374b950dca6c4e4b900c1))
* **frontend:** remove purple square from provider icons ([7060779](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7060779e6b9ef85ce79aafccdd673bc2e960d0b9))
* **frontend:** remove TZ from modal, fix tier badge truncation, widen status line ([95abdeb](https://github.com/s3ntin3l8/ai-usage-tracker/commit/95abdeb6ad0b783aab2d30a11486b8b43331585c))
* **gemini:** show all model quotas including gemini-3 with project discovery ([47e0c62](https://github.com/s3ntin3l8/ai-usage-tracker/commit/47e0c6225aeb3c8f5f546399de7cc1db2d259599))
* **github:** extract quotas from user response for free tier ([06ab2cc](https://github.com/s3ntin3l8/ai-usage-tracker/commit/06ab2ccf62f195f0b38524614bcb1eed4d0764ff))
* history fractional days, Anthropic windows/tier, readability, modal ([4139414](https://github.com/s3ntin3l8/ai-usage-tracker/commit/413941417b7745672690f90e5c5e793fc1c3b53e))
* **history:** prevent LIMIT from hiding older days in history tab ([349b321](https://github.com/s3ntin3l8/ai-usage-tracker/commit/349b3218d4a7ffa4ee22348bbf6915586216b67f))
* implement critical error handling and security improvements ([75360b5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/75360b5e8defac6266f6e4628447ae81dcb114b8))
* **ingest:** always write back redacted detail when oauth_token present without refresh_token ([e491e8e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e491e8e365fae2e57757688651f2bd18d30603ff))
* **ingest:** return 503 when INGEST_API_KEY is empty to prevent insecure HMAC acceptance ([6ab8045](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6ab80451ef8d1a61a3e47db79e98f0ccb3c8ff38))
* **lint:** apply ruff format to all files and fix noqa placement ([350108d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/350108dee05ec0cb873b7c0c694cdb4d8c9db8a3))
* **lint:** resolve all ruff warnings across codebase ([672603e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/672603e262d8b5b8d504f891ab49a4bd72191828))
* **lint:** resolve mypy errors blocking CI ([3455a6a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3455a6ac23bf51a57acb5ca94560d72d625a1f3b))
* move Gemini OAuth credentials to environment variables in scripts ([8cc90ad](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8cc90ad1883159ff6d396ef7e8b603260ef49d0b))
* **opencode:** handle deprecated API endpoint gracefully ([9fef7b0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9fef7b08bfb9249e52e042aad223abd33d7afd3d))
* remove deleted tailwind.config.js and excluded scripts/ from Dockerfile ([3ad6a75](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3ad6a75a78676e40100536c8093c85384cc8a5b8))
* remove stale REFRESH_CONFIG and setChartView imports that broke app module load ([e5fa6b6](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e5fa6b6acab1a06dcc4ad4c59a45a8eef44dc014))
* resolve CI failures from Dependabot PRs ([02f8372](https://github.com/s3ntin3l8/ai-usage-tracker/commit/02f8372720ec0133a4bf1ee0526b1c001dab2cc2))
* resolve crashes, security vulnerabilities, and sidecar integration issues ([1a4287d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1a4287d809b9e79e33e4cda76f3a586652896bd5))
* resolve provider token handoff bug in ingestion process ([bda000a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/bda000a61d9bad3e7656528b7e8dbba128ee039f))
* **security:** reject default INGEST_API_KEY at runtime, require explicit configuration ([b69b6a0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b69b6a0d8733d27fcf8e761f44b8e020770a9687))
* **server:** always read index.html from disk, remove in-memory HTML cache ([8195767](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8195767bc2ee3bf827fb3390fee37235dcb164c1))
* **sidecar-app:** remove invalid onefile=True from windows.spec EXE ([c27daab](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c27daab24f54ba06dc8b07bc1d1a610ec619d8ec))
* **sidecar-app:** silence OSError in _windows_install for locked-down registry ([352e329](https://github.com/s3ntin3l8/ai-usage-tracker/commit/352e3295dde32a19836023f5a1bab7a58d802197))
* **sidecar-app:** use sys._MEIPASS for frozen PyInstaller path resolution ([6f06680](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6f066803426a3dee3ae6081005c8757559159f08))
* **sidecar-app:** use xdg-open from PATH instead of hardcoded /usr/bin ([52db149](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52db1497c1fd04000ca5e64af40f6c1bd071f3da))
* **sidecar:** fix remaining _windows_cred_cache = None assignments in shutdown and daemon paths ([49bf558](https://github.com/s3ntin3l8/ai-usage-tracker/commit/49bf55874e0860f5d00a29f2c5fde4b5f95fce0c))
* **sidecar:** initialize _windows_cred_cache as empty dict instead of None to prevent TypeError on write ([e16beba](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e16bebabca4a16e4e9aa4d3c81ac3c2a8fae214b))
* **sidecar:** set default max_size_mb=10 in queue_rotate to prevent TypeError crash when called without args ([06e75dd](https://github.com/s3ntin3l8/ai-usage-tracker/commit/06e75dd7ae654fcfa5cecd33f4b72e401cc41a9d))
* **tests:** remove unused imports and sort import block in test_sidecar_autostart ([fa1f9f2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/fa1f9f20041cadd6beb7480356348a24a412148a))
* **tests:** stub GEMINI_OAUTH_CLIENT_ID/SECRET in refresher fallback test ([74a744d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/74a744db77b28e9ffa60ec945eb847fc28806bf2))
* **tests:** update collector tests ([65b7e22](https://github.com/s3ntin3l8/ai-usage-tracker/commit/65b7e2295a62bb750aeed16479cb7ed5cc9c749b))
* **test:** update registry count assertion to 13 (added kimi_k2) ([635d971](https://github.com/s3ntin3l8/ai-usage-tracker/commit/635d9714ecd840b4a84bbf45051cb63871e508af))
* **test:** use tuple for RECOGNIZED_COOKIE_NAMES (frozenset is unordered) ([06ef093](https://github.com/s3ntin3l8/ai-usage-tracker/commit/06ef0931bfcc8161c8dda39f45e234ed1e510428))
* **token-refresh:** add settings fallback for client_id/secret and ChatGPT support ([993a4be](https://github.com/s3ntin3l8/ai-usage-tracker/commit/993a4bee19ba9561cb3ca8e227fc9de858047fb0))
* **ui:** add daily to window filter sort order (session→daily→weekly→biweekly→monthly→prepaid) ([a7b8583](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a7b85834152b33fdad9995062ca05bb095661d8f))
* **ui:** apply card-layout to buildProviderSummaryCard (the actual dashboard card) ([3cf2c99](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3cf2c99c76f6feb0190b4ca885413b545147f733))
* **ui:** bump modal detail text to ~150% — labels text-xl, values text-2xl ([7e99bea](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7e99bea440f599a92e2806e1a6520c0d34926e23))
* **ui:** card bottom shading, larger modal text, TZ display, and identity fixes ([a5ff2b8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a5ff2b8c7c33d2651f32e37bde9d7af273472022))
* **ui:** card shading extends to bottom via grid-template-rows layout ([57b8a4c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/57b8a4c02b2be27f13ffa204a60b08b27b66626f))
* **ui:** double font sizes in provider group modal service rows ([921d340](https://github.com/s3ntin3l8/ai-usage-tracker/commit/921d34054c033219496c3864575a9334026fb87c))
* **ui:** escape formatResetDisplay output and validate sparkline numeric values ([13928db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/13928dbb31be5a6990b03db80b640066f05fda83))
* **ui:** health bar empty-state guard and bar segment border-radius ([8e6c7a0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8e6c7a0321efa21a7ea4fb911a29ac07cc7e2b30))
* **ui:** increase font sizes in provider group modal (buildProviderModal) ([40e0a4a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/40e0a4a2ec932a073033a4f02d4b4c03ff34f383))
* **ui:** larger modal text and matched health/tier badge style ([ab68dba](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ab68dba348a49cfd08a11f13971c80ec22dc0a9e))
* **ui:** metric switcher filter sync, percent bucketing correctness, unknown provider handling ([6b0d96b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6b0d96bf280015442c4fd43b6c7ab9bd73dc3562))
* **ui:** provider card remaining coercion and tier badge from worst item ([6398b51](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6398b51e75dc38893c6b5cdfd195cd5aae2f61a2))
* **ui:** remove redundant icon escaping and guard service_name null in history table ([593eb94](https://github.com/s3ntin3l8/ai-usage-tracker/commit/593eb94f98d411cb39ebcf4d35975629eb2e1f61))
* **ui:** reorder filter buttons Window→Account→Source, sort window pills logically ([a6b6357](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a6b6357f0819ab502e40bca0aca37aaa19e173ef))
* **ui:** swap card-layout to auto/1fr so top zone keeps natural height ([8a66125](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8a661252aed6107c33fc5f1fdbe032f45aa08c96))
* **ui:** use escapeHTML for text content in provider modal, harden health sort ([3709f43](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3709f43be81e78dcf2f196d977a2fe943acc6c99))


### Performance Improvements

* **frontend:** add modal skeleton loading and history API caching ([d390202](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d390202de4488f6556cdb1d35057295a59594f12))
* **frontend:** optimize initial page load performance ([1a88520](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1a885201bdf675ccec0770dc9bc24acb8cbd54ed))
* **sidecar:** add performance optimizations for daemon mode ([ec27124](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ec271246023b3d7ce850aa3a4b19134a379cb87c))

## [0.11.1](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.11.0...v0.11.1) (2026-04-14)


### Bug Fixes

* **tests:** stub GEMINI_OAUTH_CLIENT_ID/SECRET in refresher fallback test ([74a744d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/74a744db77b28e9ffa60ec945eb847fc28806bf2))

## [0.11.0](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.10.1...v0.11.0) (2026-04-14)


### Features

* **backend:** add /api/v1/system/dashboard-layout GET+PUT ([04df5bd](https://github.com/s3ntin3l8/ai-usage-tracker/commit/04df5bdcc188659272848f4e14e500fa07200216))
* **backend:** add dashboard_layout_json column to SystemConfig ([c0b2097](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c0b209725cfccf9af61859aa4d3b582d262ff030))
* **dashboard-reorder:** drag service rows on the dashboard summary card ([fb4a2f3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/fb4a2f3833e93b3f5021a5440558fcd9e085be52))
* **frontend:** add editMode + layout cache to STATE ([b986cd9](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b986cd96d517a71298164478bcddfc8e8190e544))
* **frontend:** add getDashboardLayout + putDashboardLayout ([46abe8f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/46abe8f0acafcdb246c853b0072e9d0cb30258a6))
* **frontend:** add layout helpers for dashboard reorder ([ef2411b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ef2411b36fa497f639133ba88b04d41fcd204167))
* **frontend:** add Sortable.js lazy CDN loader ([33ab94a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/33ab94a2a184810b766a984b43f7813f476d6d8e))
* **frontend:** edit-mode toggle + drag-to-reorder via Sortable.js ([35f0414](https://github.com/s3ntin3l8/ai-usage-tracker/commit/35f041487239b849fc623d50404d0605df15276f))
* **frontend:** persist active tab via URL hash ([b3eee58](https://github.com/s3ntin3l8/ai-usage-tracker/commit/b3eee58ec74c19cb80c9f598261318b1b220bf47))
* **frontend:** render dashboard with saved layout applied ([07e6159](https://github.com/s3ntin3l8/ai-usage-tracker/commit/07e6159a74963664d6c565d2502f8743897c154f))
* **frontend:** stamp data-provider-id/data-card-key + grip glyph ([cf7a6fa](https://github.com/s3ntin3l8/ai-usage-tracker/commit/cf7a6fa9f9b39db4217dcd037159f8a1cdea0faf))
* **frontend:** unify header controls as icon-only buttons ([8235435](https://github.com/s3ntin3l8/ai-usage-tracker/commit/82354356e57b2969542a569c6c94fc718646076b))
* **history:** adapt bucket granularity to selected time window ([d53365a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d53365a45a4c4119fcc48cb09125fad0252c857e))


### Bug Fixes

* **backend:** prevent duplicate cards when default + dynamic collectors coexist for same provider ([ccde053](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ccde053d58a8c6fe9f85b573200c37fc515264c6))
* **ci:** move Docker + sidecar builds into release-please.yml ([8c88844](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8c8884463895de136806fcc0f7a7eddb8dd9b02f))
* **dashboard-reorder:** allow modal open in edit mode, subtle smaller grip ([9e46dd8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9e46dd8d9a0e7bb387b02542ada1e927761fba58))
* **dashboard-reorder:** bright-mode styles, exit on tab switch, whole-card drag, subitem reorder ([5d36fbe](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5d36fbea6b3cc5c6e87c16082d97d7741a4c1a1c))
* **frontend:** don't re-sort provider modal items after applyOrder ([084e76f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/084e76ff3f265623cc0708efcff2fe171184c0f0))
* **frontend:** remove purple square from provider icons ([7060779](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7060779e6b9ef85ce79aafccdd673bc2e960d0b9))
* **frontend:** remove TZ from modal, fix tier badge truncation, widen status line ([95abdeb](https://github.com/s3ntin3l8/ai-usage-tracker/commit/95abdeb6ad0b783aab2d30a11486b8b43331585c))
* **history:** prevent LIMIT from hiding older days in history tab ([349b321](https://github.com/s3ntin3l8/ai-usage-tracker/commit/349b3218d4a7ffa4ee22348bbf6915586216b67f))
* **token-refresh:** add settings fallback for client_id/secret and ChatGPT support ([993a4be](https://github.com/s3ntin3l8/ai-usage-tracker/commit/993a4bee19ba9561cb3ca8e227fc9de858047fb0))

## [0.10.1](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.10.0...v0.10.1) (2026-04-14)


### Bug Fixes

* **ci:** trigger build-and-push on release published event ([9e579db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9e579db8cf8542e3f5f52ea737cc8dfef06f33d4))

## [0.10.0](https://github.com/s3ntin3l8/ai-usage-tracker/compare/v0.9.0...v0.10.0) (2026-04-14)


### Features

* **ci:** add sidecar-release workflow to build PyInstaller binaries on version tags ([5074c0f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5074c0f1dc47b6f7657f374940dcc066efb7155a))
* Feature 5D — native desktop sidecar (macOS menubar + Windows tray) ([1dcc7a3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1dcc7a30aedc99bbdaeed4d80263561d7a54432c))
* Feature 5D — native desktop sidecar (macOS menubar + Windows tray) ([1dcc7a3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1dcc7a30aedc99bbdaeed4d80263561d7a54432c))
* **frontend:** add code splitting with separate view modules ([3d33df2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3d33df2cf8dba8fac4d959be11b7bb54a8aa28e2))
* **frontend:** extract dashboard into separate lazy-loaded module ([7593478](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7593478c20279787e0ca8b879d26c8d940a32ad9))
* **frontend:** extract Fleet view into separate module ([4fbd5a8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/4fbd5a865e3163c6020a403172c81cbfde97ebcd))
* **sidecar-app:** add autostart login-item install for macOS and Windows ([89dae97](https://github.com/s3ntin3l8/ai-usage-tracker/commit/89dae974b14733a180c3fd2999ff0ecaf235d322))
* **sidecar-app:** add GitHub Releases update checker ([52b49d7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52b49d77d34ccbefe40d426eafb498d54cf3a05d))
* **sidecar-app:** add PyInstaller spec files for macOS and Windows ([94fe008](https://github.com/s3ntin3l8/ai-usage-tracker/commit/94fe0084c1b5dc32e3b185372ef917b53094caf3))
* **sidecar-app:** add sidecar_app package skeleton with tray, daemon, and config modules ([8668210](https://github.com/s3ntin3l8/ai-usage-tracker/commit/866821052b38b360f3353526956987fe9dfd77ca))
* **sidecar-app:** wire first-run notification and menu action callbacks ([17a14a2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/17a14a20d107c98f3190b380859fef5246c5872b))
* **ui:** add buildProviderSummaryCard component ([52e028c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52e028c3f40a8446b7505cc56a0c7fab67582fd6))
* **ui:** add health overview bar to dashboard ([00ac8e3](https://github.com/s3ntin3l8/ai-usage-tracker/commit/00ac8e3f0bcb3e4afb8c9a238741511fdf5b41a2))
* **ui:** add provider drill-down modal with sparklines ([691139c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/691139c712d28d08c577a8f1e3d41155d5830889))
* **ui:** add provider sparkline strip to history tab ([792265d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/792265de19bb0bec3eb6ba03a807a2b4084caf3c))
* **ui:** add time range, metric switcher, and CSV filter to history tab ([50affd5](https://github.com/s3ntin3l8/ai-usage-tracker/commit/50affd58777756e2862ed8f4bb79564835bbf275))
* **ui:** add Window filter dimension to dashboard filter bar ([97ea70f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/97ea70f8c98d406d01209360541f6e5b5d5dcd11))
* **ui:** wire provider summary cards into dashboard grid ([09ac40f](https://github.com/s3ntin3l8/ai-usage-tracker/commit/09ac40f221c089f1b6dc20a25cf5ca297790fcb6))


### Bug Fixes

* address post-redesign UI and backend issues ([ae0bd82](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ae0bd822bdb9d258dbc3c6365602ada4bb288e9c))
* **collector:** fix Kimi and MiniMax providers with new features ([a747c80](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a747c80db1278435469a36e02660b0336d77bd74))
* **collector:** improve Anthropic and related collectors ([9ad1782](https://github.com/s3ntin3l8/ai-usage-tracker/commit/9ad1782c035dcb804c0416f7066bde1f9f75549a))
* **collector:** improve GitHub Copilot collector ([8200bcf](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8200bcf194c8cadcf34af18526759bb262aaa521))
* **collector:** improve Ollama and other collectors ([5cb30fd](https://github.com/s3ntin3l8/ai-usage-tracker/commit/5cb30fd7f73c738d9bd636e603b939321246fdc9))
* **collector:** improve OpenRouter and OpenCode collectors ([a748c1c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a748c1c62aa6412683097ac751e53ba63baad523))
* **collector:** merge zAI collectors into single provider ([3c48eb7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3c48eb7279b129249c5e7351c3e68ef531f87587))
* **core:** improve backend services and configuration ([ccf4630](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ccf46302ac694117225f7a08f2bc0ed044d9a0ea))
* font sizes, polling, filter default, GitHub identity, bright mode ([6111da7](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6111da76184acbceb40942d1fec7d059bdd6fd23))
* **frontend:** improve settings UI and components ([ab12f07](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ab12f071b1906adaa0f374b950dca6c4e4b900c1))
* history fractional days, Anthropic windows/tier, readability, modal ([4139414](https://github.com/s3ntin3l8/ai-usage-tracker/commit/413941417b7745672690f90e5c5e793fc1c3b53e))
* **lint:** apply ruff format to all files and fix noqa placement ([350108d](https://github.com/s3ntin3l8/ai-usage-tracker/commit/350108dee05ec0cb873b7c0c694cdb4d8c9db8a3))
* **lint:** resolve all ruff warnings across codebase ([672603e](https://github.com/s3ntin3l8/ai-usage-tracker/commit/672603e262d8b5b8d504f891ab49a4bd72191828))
* **lint:** resolve mypy errors blocking CI ([3455a6a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3455a6ac23bf51a57acb5ca94560d72d625a1f3b))
* remove stale REFRESH_CONFIG and setChartView imports that broke app module load ([e5fa6b6](https://github.com/s3ntin3l8/ai-usage-tracker/commit/e5fa6b6acab1a06dcc4ad4c59a45a8eef44dc014))
* **server:** always read index.html from disk, remove in-memory HTML cache ([8195767](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8195767bc2ee3bf827fb3390fee37235dcb164c1))
* **sidecar-app:** remove invalid onefile=True from windows.spec EXE ([c27daab](https://github.com/s3ntin3l8/ai-usage-tracker/commit/c27daab24f54ba06dc8b07bc1d1a610ec619d8ec))
* **sidecar-app:** silence OSError in _windows_install for locked-down registry ([352e329](https://github.com/s3ntin3l8/ai-usage-tracker/commit/352e3295dde32a19836023f5a1bab7a58d802197))
* **sidecar-app:** use sys._MEIPASS for frozen PyInstaller path resolution ([6f06680](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6f066803426a3dee3ae6081005c8757559159f08))
* **sidecar-app:** use xdg-open from PATH instead of hardcoded /usr/bin ([52db149](https://github.com/s3ntin3l8/ai-usage-tracker/commit/52db1497c1fd04000ca5e64af40f6c1bd071f3da))
* **tests:** remove unused imports and sort import block in test_sidecar_autostart ([fa1f9f2](https://github.com/s3ntin3l8/ai-usage-tracker/commit/fa1f9f20041cadd6beb7480356348a24a412148a))
* **tests:** update collector tests ([65b7e22](https://github.com/s3ntin3l8/ai-usage-tracker/commit/65b7e2295a62bb750aeed16479cb7ed5cc9c749b))
* **test:** update registry count assertion to 13 (added kimi_k2) ([635d971](https://github.com/s3ntin3l8/ai-usage-tracker/commit/635d9714ecd840b4a84bbf45051cb63871e508af))
* **test:** use tuple for RECOGNIZED_COOKIE_NAMES (frozenset is unordered) ([06ef093](https://github.com/s3ntin3l8/ai-usage-tracker/commit/06ef0931bfcc8161c8dda39f45e234ed1e510428))
* **ui:** add daily to window filter sort order (session→daily→weekly→biweekly→monthly→prepaid) ([a7b8583](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a7b85834152b33fdad9995062ca05bb095661d8f))
* **ui:** apply card-layout to buildProviderSummaryCard (the actual dashboard card) ([3cf2c99](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3cf2c99c76f6feb0190b4ca885413b545147f733))
* **ui:** bump modal detail text to ~150% — labels text-xl, values text-2xl ([7e99bea](https://github.com/s3ntin3l8/ai-usage-tracker/commit/7e99bea440f599a92e2806e1a6520c0d34926e23))
* **ui:** card bottom shading, larger modal text, TZ display, and identity fixes ([a5ff2b8](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a5ff2b8c7c33d2651f32e37bde9d7af273472022))
* **ui:** card shading extends to bottom via grid-template-rows layout ([57b8a4c](https://github.com/s3ntin3l8/ai-usage-tracker/commit/57b8a4c02b2be27f13ffa204a60b08b27b66626f))
* **ui:** double font sizes in provider group modal service rows ([921d340](https://github.com/s3ntin3l8/ai-usage-tracker/commit/921d34054c033219496c3864575a9334026fb87c))
* **ui:** escape formatResetDisplay output and validate sparkline numeric values ([13928db](https://github.com/s3ntin3l8/ai-usage-tracker/commit/13928dbb31be5a6990b03db80b640066f05fda83))
* **ui:** health bar empty-state guard and bar segment border-radius ([8e6c7a0](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8e6c7a0321efa21a7ea4fb911a29ac07cc7e2b30))
* **ui:** increase font sizes in provider group modal (buildProviderModal) ([40e0a4a](https://github.com/s3ntin3l8/ai-usage-tracker/commit/40e0a4a2ec932a073033a4f02d4b4c03ff34f383))
* **ui:** larger modal text and matched health/tier badge style ([ab68dba](https://github.com/s3ntin3l8/ai-usage-tracker/commit/ab68dba348a49cfd08a11f13971c80ec22dc0a9e))
* **ui:** metric switcher filter sync, percent bucketing correctness, unknown provider handling ([6b0d96b](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6b0d96bf280015442c4fd43b6c7ab9bd73dc3562))
* **ui:** provider card remaining coercion and tier badge from worst item ([6398b51](https://github.com/s3ntin3l8/ai-usage-tracker/commit/6398b51e75dc38893c6b5cdfd195cd5aae2f61a2))
* **ui:** remove redundant icon escaping and guard service_name null in history table ([593eb94](https://github.com/s3ntin3l8/ai-usage-tracker/commit/593eb94f98d411cb39ebcf4d35975629eb2e1f61))
* **ui:** reorder filter buttons Window→Account→Source, sort window pills logically ([a6b6357](https://github.com/s3ntin3l8/ai-usage-tracker/commit/a6b6357f0819ab502e40bca0aca37aaa19e173ef))
* **ui:** swap card-layout to auto/1fr so top zone keeps natural height ([8a66125](https://github.com/s3ntin3l8/ai-usage-tracker/commit/8a661252aed6107c33fc5f1fdbe032f45aa08c96))
* **ui:** use escapeHTML for text content in provider modal, harden health sort ([3709f43](https://github.com/s3ntin3l8/ai-usage-tracker/commit/3709f43be81e78dcf2f196d977a2fe943acc6c99))


### Performance Improvements

* **frontend:** add modal skeleton loading and history API caching ([d390202](https://github.com/s3ntin3l8/ai-usage-tracker/commit/d390202de4488f6556cdb1d35057295a59594f12))
* **frontend:** optimize initial page load performance ([1a88520](https://github.com/s3ntin3l8/ai-usage-tracker/commit/1a885201bdf675ccec0770dc9bc24acb8cbd54ed))

## [0.9.0] - 2026-04-13

### Added
- **Chart.js Visualizations (Phase 5A)**: Interactive token volume charts on the History tab with stacked bar and line toggles.
- **CSV Export (Phase 5B)**: Ability to download usage history as CSV via the UI and `/api/v1/usage/history?format=csv`.
- **Webhook Alerts (Phase 5B)**: Full CRUD API and background monitoring for usage breaches with Discord and Slack support.
- **Smart Polling (Phase 5C)**: Implemented "sleep mode" — 2h interval after 45min of no quota change to optimize resource usage.
- **Data Retention & Compaction (Phase 4.5)**: Background compaction service (60d hourly, 180d daily) to manage database growth.
- **Pydantic Settings (Phase 4.5)**: Migrated configuration to `pydantic-settings` for more robust environment variable handling.
- **Structured JSON Logging (Phase 4.5)**: Added `JsonFormatter` for `LOG_FORMAT=json` support, ideal for containerized environments.
- **Fleet Registry & Token Health (Phase 4)**: Improved fleet management, status tracking for multi-host deployments, and real-time health checks for cached credentials.
- **Instant-Cache Serving (Phase 4)**: Optimized poller and collector management for faster dashboard loading.
- **Modernized CI/CD Infrastructure**:
    - Integrated **Ruff** for linting and formatting, **Mypy** for type analysis.
    - Added **pip-audit** for dependency vulnerability scanning (no API key required).
    - Added **Hadolint** for Dockerfile linting and **Frontend Check** for CSS builds.
    - Added **Dependabot** for automated weekly updates (actions, pip, npm).
    - Added **Codecov** integration with coverage thresholds (63% project, 70% patch).
    - Added concurrency groups (cancel stale PR runs) and job timeouts.
    - Added **Makefile** with `install`, `dev`, `test`, `lint`, `format`, `css`, `sidecar`, `clean` targets.
    - Implemented `pyproject.toml` for centralized tool configuration.
    - Reorganized `.gitignore` and `.dockerignore` for better repository hygiene.
- **Test Coverage**: Added 82 new tests (317 total); coverage improved from 65% → 69%.
    - New: `test_token_refresher.py`, `test_builder.py`, `test_utils.py`.
    - Fixed 4 stale patch targets broken by the `oauth_base` refactor.

### Changed
- Refined Dashboard UI with glassmorphism aesthetics and improved interactive feedback.
- Updated `external_metrics` service for better multi-host data aggregation.
- Updated Docker build pipeline to only trigger on versioned tags (`v*`).

### Fixed
- Resolved over 1,200 linting and formatting issues across the codebase.
- Fixed numerous type-related bugs and inconsistencies identified by Mypy.
- Addressed various issues in webhook CRUD API and configuration validation.
- Fixed several edge cases in collector token refreshing and error handling.
