## Visual check

64 shots (16 scenes) compared: **4 changed** in 1 scene(s), 0 new, 0 removed, 60 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `settings-system-load-error` | changed 4 of 4 | desktop: 7262–8033 px, area 931×864 at 17,19 (62.1% of the shot), in `div.ptr`<br>phone: 4197–4755 px, area 347×807 at 25,22 (85.1% of the shot), in `div.flex`<br>axe `landmark-one-main` fixed (1 nodes)<br>axe `page-has-heading-one` fixed (1 nodes) |

**Text changes**

`settings-system-load-error` (desktop dark, desktop light):

```diff
+ link "Skip to main content":
+ /url: "#main"
+ complementary:
+ text: Runway
+ navigation "Primary":
+ link "Home":
+ /url: /
+ link "Insights":
+ /url: /insights
+ link "History":
+ /url: /history
+ link "Fleet":
… 32 more changed line(s)
```

`settings-system-load-error` (phone dark, phone light):

```diff
+ link "Skip to main content":
+ /url: "#main"
+ main:
+ button "Back to Settings"
+ heading "System" [level=1]
+ heading "Could not load the system settings" [level=2]
+ paragraph: Database is locked
+ button "Retry"
+ heading "Maintenance" [level=2]
+ button "Force collect"
+ button "Wake poller"
+ button "Database cleanup…"
… 11 more changed line(s)
```
