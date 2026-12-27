## Visual check

60 shots (15 scenes) compared: **8 changed** in 2 scene(s), 0 new, 0 removed, 52 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `provider-ollama` | changed 4 of 4 | desktop: size 1440×2023 → 1440×1859, 327339–329515 px, area 1440×1836 at 0,187 (90.8% of the shot)<br>phone: size 390×2344 → 390×2232, 106607–108658 px, area 390×2068 at 0,276 (88.2% of the shot), in `div.flex in tabpanel "Overview"` |
| `provider` | changed 4 of 4 | desktop: size 1440×2057 → 1440×1976, 234561–237378 px, area 1440×1870 at 0,187 (90.9% of the shot), in `div.flex in tabpanel "Overview"` / `div.px-4`<br>phone: size 390×2473 → 390×2406, 97432–99651 px, area 390×2197 at 0,276 (88.8% of the shot), in `div.flex in tabpanel "Overview"` |

**Text changes**

`provider-ollama`:

```diff
- text: 33% 67% conf
+ text: 33% Monthly · 67% conf
- paragraph: Estimated cost per day (7d)
- text: — current month only
+ paragraph: Estimated cost this month
+ text: $0.45 up 12%
+ paragraph: vs 1–14 Sep
- heading "Usage anomalies" [level=2]
- text: today vs prior 30 days
- status: No usage anomalies detected.
- heading "Current quota window" [level=2]
+ region "Quota windows":
… 17 more changed line(s)
```

`provider`:

```diff
- text: 89% 68% conf
+ text: 89% Weekly · 68% conf
- paragraph: Estimated cost per day (7d)
- text: — current month only
+ paragraph: Estimated cost this month
+ text: $85.10 down 13%
+ paragraph: vs 1–14 Sep
- heading "Usage anomalies" [level=2]
- text: today vs prior 30 days
- status: No usage anomalies detected.
- heading "Current quota window" [level=2]
+ region "Quota windows":
… 29 more changed line(s)
```
