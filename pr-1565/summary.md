## Visual check

24 shots (6 scenes) compared: **12 changed** in 3 scene(s), 0 new, 0 removed, 12 identical.

| Scene | Result | Where and what |
| --- | --- | --- |
| `provider-activity` | changed 4 of 4 | desktop: 2495–2635 px, area 55×369 at 302,1731 (0.7% of the shot), in `div.w-full in tabpanel "Activity"`<br>phone: 1769–1856 px, area 55×630 at 74,2249 (3% of the shot), in `div.w-full in tabpanel "Activity"` |
| `provider-ollama` | changed 4 of 4 | desktop: 728–770 px, area 834×9 at 274,1757 (0.3% of the shot), in `div.grid in tabpanel "Overview"`<br>phone: 728–770 px, area 55×555 at 34,1467 (3.3% of the shot), in `div.flex in tabpanel "Overview"` |
| `provider` | changed 4 of 4 | desktop: 641–667 px, area 833×9 at 274,1791 (0.3% of the shot), in `div.grid in tabpanel "Overview"`<br>phone: 641–667 px, area 55×556 at 34,1595 (3.2% of the shot), in `div.flex in tabpanel "Overview"` |

**Text changes**

`provider-activity` (desktop dark, desktop light):

```diff
- row "Expand details for session an06016b an06016b haiku-4.5 opus-4.8 sonnet-4.6 orbit-api demo-mbp 38m 26 2.97M $3.00…
- cell "Expand details for session an06016b":
- button "Expand details for session an06016b"
- cell "an06016b"
+ row "Expand details for session 016b3786 016b3786 haiku-4.5 opus-4.8 sonnet-4.6 orbit-api demo-mbp 38m 26 2.97M $3.00…
+ cell "Expand details for session 016b3786":
+ button "Expand details for session 016b3786"
+ cell "016b3786"
- row "Expand details for session an0603c1 an0603c1 opus-4.8 sonnet-4.6 haiku-4.5 orbit-api demo-mbp 1h 44m 26 2.89M $3…
- cell "Expand details for session an0603c1":
- button "Expand details for session an0603c1"
- cell "an0603c1"
… 68 more changed line(s)
```

`provider-activity` (phone dark, phone light):

```diff
- row "Expand details for session an06016b an06016b haiku-4.5 opus-4.8 sonnet-4.6 38m 26 2.97M":
- cell "Expand details for session an06016b":
- button "Expand details for session an06016b"
- cell "an06016b"
+ row "Expand details for session 016b3786 016b3786 haiku-4.5 opus-4.8 sonnet-4.6 38m 26 2.97M":
+ cell "Expand details for session 016b3786":
+ button "Expand details for session 016b3786"
+ cell "016b3786"
- row "Expand details for session an0603c1 an0603c1 opus-4.8 sonnet-4.6 haiku-4.5 1h 44m 26 2.89M":
- cell "Expand details for session an0603c1":
- button "Expand details for session an0603c1"
- cell "an0603c1"
… 68 more changed line(s)
```

`provider-ollama`:

```diff
- text: ol01021f demo-workstation ended 17h 41m ago gpt-oss:120b Duration now Messages 1 Tokens 139.7K Cost < $0.01
+ text: 021f19fc demo-workstation ended 17h 41m ago gpt-oss:120b Duration now Messages 1 Tokens 139.7K Cost < $0.01
- text: Input 3.5K Output 3.6K Cache read 125.2K Cache create 7.3K 95% cache ol0103bb demo-workstation ended 23h 25m ag…
+ text: Input 3.5K Output 3.6K Cache read 125.2K Cache create 7.3K 95% cache 03bb3835 demo-workstation ended 23h 25m ag…
- text: Input 24.9K Output 8.6K Cache read 346.3K Cache create 14.2K 91% cache ol010427 demo-workstation ended 1d ago q…
+ text: Input 24.9K Output 8.6K Cache read 346.3K Cache create 14.2K 91% cache 0427ebb3 demo-workstation ended 1d ago q…
```

`provider`:

```diff
- text: an0100b4 demo-mbp ended 12h 19m ago opus-4.8 sonnet-4.6 Duration 46m Messages 8 Tokens 854.2K Cost $1.03
+ text: 00b466e1 demo-mbp ended 12h 19m ago opus-4.8 sonnet-4.6 Duration 46m Messages 8 Tokens 854.2K Cost $1.03
- text: Input 62.8K Output 16.5K Cache read 743.6K Cache create 31.3K 91% cache an010162 demo-mbp ended 12h 55m ago son…
+ text: Input 62.8K Output 16.5K Cache read 743.6K Cache create 31.3K 91% cache 016245c0 demo-mbp ended 12h 55m ago son…
- text: Input 42K Output 11.8K Cache read 513.9K Cache create 21.4K 91% cache an0104de demo-mbp ended 17h 55m ago opus-…
+ text: Input 42K Output 11.8K Cache read 513.9K Cache create 21.4K 91% cache 04de644b demo-mbp ended 17h 55m ago opus-…
```
