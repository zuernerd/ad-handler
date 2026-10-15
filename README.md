# ad-handler

Dismisses interstitial and rewarded video ads on Android apps via [uiautomator2](https://github.com/openatom/uiautomator2). Uses a reactive single-XML-dump loop per tick with screen-relative coordinates to handle multi-phase video/playable/endcard ads across networks without sequential ADB polling.

**Important:** Much of this code is AI-generated and may not work out of the box. I never intended a 100% success rate as it would be easily flagged by ad networks anyways. Also ads are constantly changing, so this is more of a framework for building your own handlers than a plug-and-play solution.

## Install

```bash
pip install ad-handler
```

## Usage

```python
import uiautomator2 as u2
from ad_handler import AdManager

d = u2.connect()
mgr = AdManager(
    d,
    package="com.myapp",
    app_visible=lambda d: d(resourceId="com.myapp:id/main_view").exists(),
)

if mgr.has_ad():
    result = mgr.dismiss()  # 'dismissed' | 'timeout'
```

### AdManager parameters

- **`device`** — uiautomator2 device object from `u2.connect()`
- **`package`** — your app's package name (e.g. `"com.myapp"`). Used to detect when an ad has opened an external app (Play Store, browser, etc.) so the manager knows to press back.
- **`app_visible`** — a callable `(d) -> bool` that returns `True` when your app is on screen and no ad is showing. This is how the manager knows a dismissal succeeded:
  ```python
  app_visible=lambda d: d(resourceId="com.myapp:id/main_view").exists()
  ```
- **`snapshot_dir`** — directory where failed ad dismissals automatically save `<timestamp>.xml` and `<timestamp>.log` files for debugging new or changed ads (defaults to `"ad_snapshots"`, set to `None` to disable).
- **`handlers`** — optional list of custom `AdHandler` instances checked before the built-in reactive rules.

## How it adapts to unknown or changed ads

On each tick (~1.5s), `mgr.dismiss()` takes a single `d.dump_hierarchy()` snapshot and runs through a priority cascade:
1. **Escape external apps / notification shade:** Presses back if Play Store or a browser was opened.
2. **Check `app_visible`:** Returns `"dismissed"` as soon as the host app is back.
3. **Known Close / Skip patterns:** Matches common `resource-id`, `text`, and `content-desc` values across Mintegral, Liftoff, Unity, SuperSonic/ironSource, Digital Turbine, Moloco, InMobi, AppLovin, etc., and taps the element's bounds center directly from XML.
4. **Screen-relative corner heuristics:** If the screen stays static, finds small buttons in the top-right or top-left corners using percentage-based screen thresholds.
5. **Stuck-screen escalation:** Tries Android `back` and blind corner taps if an ad is unresponsive.
6. **Snapshot + Log on timeout:** Writes both the final UI XML (`ad_timeout_<timestamp>.xml`) and a timestamped action trace (`ad_timeout_<timestamp>.log`) to `snapshot_dir`.

## Custom handlers

For ads needing special interaction, subclass `AdHandler` and register it:

```python
from ad_handler import AdHandler

class MyNetworkHandler(AdHandler):
    name = "MyNetwork"

    def detect(self, xml: str) -> bool:
        return "my-network-root" in xml

    def dismiss(self, d, manager) -> str:
        d(resourceId="my-close-btn").click()
        return "dismissed"

mgr.register(MyNetworkHandler())
```

## Utilities

```python
from ad_handler import sleep, jclick, find_close_button

sleep(2)          # interruptible sleep — Ctrl+C works
sleep(1, 3)       # random between 1–3s

jclick(d, x, y)             # tap with ±8px jitter
jclick(d, x, y, hold=0.1)   # hold tap for ~0.1s

pos = find_close_button(d)  # (x, y) of top-right X button, or None
```

## GAID reset
Resets to a new random GAID by navigating through Android's settings. Only works on Android 12+ and may not work on all devices due to manufacturer customizations.

```python
from ad_handler import reset_ad_id

new_gaid = reset_ad_id(d)
```

## License

MIT
