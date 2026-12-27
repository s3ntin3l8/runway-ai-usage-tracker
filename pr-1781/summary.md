## Visual check

20 shots (5 scenes) compared: **8 changed** in 2 scene(s), 0 new, 0 removed, 12 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `provider-ollama` | changed 4 of 4 | desktop: size 1440×1859 → 1440×1608, 386179–386273 px, area 1440×1327 at 0,532 (71.4% of the shot)<br>phone: 26 px, area 8×7 at 269,984 (0% of the shot), in `span.text-fg-subtle in region "Quota windows"` |
| `provider` | changed 4 of 4 | desktop: size 1440×1976 → 1440×1726, 385631–385725 px, area 1440×1327 at 0,649 (67.2% of the shot)<br>phone: 9545–9707 px, area 338×1276 at 17,988 (46% of the shot), in `div.flex in tabpanel "Overview"` |

**Text changes**

`provider-ollama`:

```diff
- text: monthly window
+ text: Monthly window
```

`provider`:

```diff
- text: weekly window
+ text: Weekly window
```
