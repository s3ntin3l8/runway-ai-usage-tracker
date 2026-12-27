## Visual check

60 shots (15 scenes) compared: **9 changed** in 3 scene(s), 0 new, 0 removed, 51 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `dashboard-used-up` | changed 4 of 4 | desktop: size 1440×1169 → 1440×900, 454344–468799 px, area 1440×1078 at 0,91 (92.2% of the shot)<br>phone: size 390×2519 → 390×1675, 373880–380874 px, area 390×2444 at 0,75 (97% of the shot) |
| `dashboard` | changed 4 of 4 | desktop: size 1440×961 → 1440×900, 149626–165891 px, area 1440×870 at 0,91 (90.5% of the shot)<br>phone: size 390×2142 → 390×1587, 258961–268338 px, area 390×2067 at 0,75 (96.5% of the shot) |
| `provider-ollama` | changed 1 of 4 | desktop: 2965 px, area 530×167 at 857,472 (3% of the shot), in `img "Quota usage trajectory chart" (div.h-full)` |

**Text changes**

`dashboard-used-up`:

```diff
- region "Providers needing attention":
- heading "Needs attention" [level=2]
- paragraph: At or heading towards their limit
- button "ChatGPT, 96% used":
- paragraph: ChatGPT
- paragraph: dev@example.com
- text: limit in ~6h 96% ChatGPT · Weekly
- meter "ChatGPT quota used"
- timer: resets in 1d 4h
- button "OpenCode, 100% used — $41.00 used (68.3%) · OpenCode Go API":
- paragraph: OpenCode
- paragraph: dev@example.com
… 137 more changed line(s)
```

`dashboard`:

```diff
- region "Providers needing attention":
- heading "Needs attention" [level=2]
- paragraph: At or heading towards their limit
- button "ChatGPT, 96% used":
- paragraph: ChatGPT
- paragraph: dev@example.com
- text: limit in ~6h 96% ChatGPT · Weekly
- meter "ChatGPT quota used"
- timer: resets in 1d 4h
- button "OpenCode, 68% used — $41.00 used (68.3%) · OpenCode Go API":
- paragraph: OpenCode
- paragraph: dev@example.com
… 111 more changed line(s)
```
