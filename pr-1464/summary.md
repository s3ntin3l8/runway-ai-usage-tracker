## Visual check

56 shots (14 scenes) compared: **12 changed** in 4 scene(s), 4 new, 0 removed, 40 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `settings-api-keys-create` | new 4 of 4 |  |
| `settings-api-keys` | changed 4 of 4 | desktop: size 1440×1288 → 1440×900, 572493–584136 px, area 1440×1201 at 0,87 (93.2% of the shot)<br>phone: 13743–14679 px, area 357×453 at 17,22 (49.1% of the shot), in `div.flex` |
| `settings-claude-account-later` | changed 2 of 4 | desktop: 2074–2155 px, area 94×289 at 251,180 (1.5% of the shot), in `navigation "Settings sections" (nav.flex)` |
| `settings-provider-account-menu` | changed 2 of 4 | desktop: 2074–2155 px, area 94×289 at 251,180 (1.5% of the shot), in `navigation "Settings sections" (nav.flex)` |
| `settings` | changed 4 of 4 | desktop: 2331–2458 px, area 94×289 at 251,180 (1.5% of the shot), in `navigation "Settings sections" (nav.flex)`<br>phone: 6606–6920 px, area 331×338 at 27,190 (34% of the shot), in `navigation "Settings sections" (nav.flex)` |

**Text changes**

`settings-api-keys` (desktop dark, desktop light):

```diff
+ link "API keys":
+ /url: /settings/api-keys
- textbox "Search providers":
- /placeholder: Search providers…
- button "Reorder Claude": Drag to reorder
- 'button "Claude 1 account · poll 900s connections: collecting"':
- paragraph: Claude
- paragraph: 1 account · poll 900s
- text: "connections: collecting"
- button "Reorder Antigravity": Drag to reorder
- button "Antigravity Not configured unconfigured":
- paragraph: Antigravity
… 78 more changed line(s)
```

`settings-api-keys` (phone dark, phone light):

```diff
- heading "Settings" [level=1]
- navigation "Settings sections":
- link "Providers API keys, cookies, collection strategies":
- /url: /settings/providers
- link "Credentials Where each account's credentials and data come from":
- /url: /settings/credentials
- link "Alerts Discord / Slack threshold & credential alerts":
- /url: /settings/webhooks
- link "System Polling, timezone, maintenance":
- /url: /settings/system
- link "Display Theme":
- /url: /settings/display
… 17 more changed line(s)
```

`settings` (desktop dark, desktop light):

```diff
+ link "API keys":
+ /url: /settings/api-keys
```

`settings` (phone dark, phone light):

```diff
+ link "API keys Read-only keys for scripts and schedulers":
+ /url: /settings/api-keys
```
