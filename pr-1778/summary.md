## Visual check

20 shots (5 scenes) compared: **8 changed** in 2 scene(s), 0 new, 0 removed, 12 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `dashboard-used-up` | changed 4 of 4 | desktop: 46603–50836 px, area 1138×477 at 257,327 (41.9% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1949 → 390×2001, 25389–25996 px, area 390×304 at 0,1697 (15.2% of the shot), in `div#root` |
| `dashboard` | changed 4 of 4 | desktop: 44264–48186 px, area 1138×477 at 257,195 (41.9% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1861 → 390×1913, 25389–25996 px, area 390×304 at 0,1609 (15.9% of the shot), in `div#root` |

**Text changes**

`dashboard-used-up`:

```diff
- paragraph: Estimated cost (MTD)
+ paragraph: Estimated cost this month
- paragraph: Projected cost (EOM)
+ paragraph: "1–14 Oct: 5% below Sep"
+ paragraph: Projected for October
- paragraph: Estimated cost per day (7d)
- text: $9.94
+ paragraph: "September: $326.95"
+ paragraph: Top 2 of 5 providers
+ list:
+ listitem: Claude (Anthropic) $85.10
+ listitem: ChatGPT $45.56
… 1 more changed line(s)
```

`dashboard`:

```diff
- paragraph: Estimated cost (MTD)
+ paragraph: Estimated cost this month
- paragraph: Projected cost (EOM)
+ paragraph: "1–14 Oct: 5% below Sep"
+ paragraph: Projected for October
- paragraph: Estimated cost per day (7d)
- text: $9.94
+ paragraph: "September: $326.95"
+ paragraph: Top 2 of 5 providers
+ list:
+ listitem: Claude (Anthropic) $85.10
+ listitem: ChatGPT $45.56
… 1 more changed line(s)
```
