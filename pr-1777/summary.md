## Visual check

20 shots (5 scenes) compared: **8 changed** in 2 scene(s), 0 new, 0 removed, 12 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `dashboard-used-up` | changed 4 of 4 | desktop: 55266–60869 px, area 1136×578 at 257,208 (50.7% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1643 → 390×1949, 164189–169508 px, area 390×1774 at 0,175 (91% of the shot), in `div.flex` |
| `dashboard` | changed 4 of 4 | desktop: 53356–58534 px, area 1136×551 at 257,103 (48.3% of the shot), in `div.grid in region "All providers"`<br>phone: size 390×1555 → 390×1861, 161557–166269 px, area 390×1774 at 0,87 (95.3% of the shot), in `div.flex` |

**Text changes**

`dashboard-used-up`:

```diff
+ region "Next up":
+ heading "Most room right now" [level=2]
+ list "Most room right now":
+ listitem:
+ link "Ollama Cloud 23% used":
+ /url: /provider/ollama?account=dev%40example.com
+ listitem:
+ link "Antigravity Argon 28% used":
+ /url: /provider/antigravity?account=dev%40example.com
+ heading "Frees up next" [level=2]
+ list "Frees up next":
+ listitem:
… 14 more changed line(s)
```

`dashboard`:

```diff
+ region "Next up":
+ heading "Most room right now" [level=2]
+ list "Most room right now":
+ listitem:
+ link "Ollama Cloud 23% used":
+ /url: /provider/ollama?account=dev%40example.com
+ listitem:
+ link "Gemini 29% used":
+ /url: /provider/gemini?account=dev%40example.com
+ heading "Frees up next" [level=2]
+ list "Frees up next":
+ listitem:
… 14 more changed line(s)
```
