## Visual check

20 shots (5 scenes) compared: **8 changed** in 2 scene(s), 0 new, 0 removed, 12 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `dashboard-used-up` | changed 4 of 4 | desktop: 45752–49697 px, area 1139×569 at 257,128 (50% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1675 → 390×1643, 52772–55907 px, area 390×1561 at 0,114 (93.2% of the shot), in `div.grid in region "All providers"` |
| `dashboard` | changed 4 of 4 | desktop: 43157–46743 px, area 1139×403 at 257,190 (35.4% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1587 → 390×1555, 49711–52714 px, area 390×1308 at 0,279 (82.4% of the shot), in `div.grid in region "All providers"` |

**Text changes**

`dashboard-used-up`:

```diff
- link "used up OpenCode dev@example.com Monthly ·":
+ link "used up OpenCode Monthly ·":
- text: OpenCode dev@example.com Monthly ·
+ text: OpenCode Monthly ·
- button "Antigravity (dev@example.com), 100% used":
+ button "Antigravity, 100% used":
- paragraph: dev@example.com
- button "ChatGPT (dev@example.com), 96% used":
+ button "ChatGPT, 96% used":
- paragraph: dev@example.com
- button "GitHub Copilot (demo-dev), 61% used":
+ button "GitHub Copilot, 61% used":
… 12 more changed line(s)
```

`dashboard`:

```diff
- button "ChatGPT (dev@example.com), 96% used":
+ button "ChatGPT, 96% used":
- paragraph: dev@example.com
- button "OpenCode (dev@example.com), 62% used — $18.60 used (62.0%) · OpenCode Go API":
+ button "OpenCode, 62% used — $18.60 used (62.0%) · OpenCode Go API":
- paragraph: dev@example.com
- button "GitHub Copilot (demo-dev), 61% used":
+ button "GitHub Copilot, 61% used":
- paragraph: demo-dev
- text: 100% at reset
- button "Claude (Anthropic) (dev@example.com), 61% used":
+ text: just lasts until reset
… 8 more changed line(s)
```
