# ad-handler

Dismisses interstitial and rewarded video ads on Android apps via [uiautomator2](https://github.com/openatom/uiautomator2). Identifies the ad network from a single XML dump and runs the appropriate dismiss flow — no sequential polling.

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
    result = mgr.dismiss()  # 'dismissed' | 'timeout' | 'unknown'
```

### AdManager parameters

- **`device`** — uiautomator2 device object from `u2.connect()`
- **`package`** — your app's package name (e.g. `"com.myapp"`). Used to detect when an ad has opened an external app (Play Store etc.) so the manager knows to press back.
- **`app_visible`** — a callable `(d) -> bool` that returns `True` when your app is on screen and no ad is showing. This is how the manager knows a dismissal succeeded. Typically a check for a UI element that only exists in your app:
  ```python
  app_visible=lambda d: d(resourceId="com.myapp:id/main_view").exists()
  # or a package check:
  app_visible=lambda d: d.app_current()["package"] == "com.myapp"
  ```
- **`handlers`** — optional list of `AdHandler` instances to use instead of the built-in set. Useful if you only care about specific networks or want full control over handler order.

## Supported networks

Mintegral, Liftoff, Unity, SuperSonic/ironSource, Digital Turbine (Fyber/InnerActive), Moloco, InMobi, native VideoView, AppLovin (catch-all fallback)

## Custom handlers

Subclass `AdHandler` and register it:

```python
from ad_handler import AdHandler

class MyNetworkHandler(AdHandler):
    name = "MyNetwork"

    def detect(self, xml: str) -> bool:
        return "my-network-root" in xml

    def dismiss(self, d, manager) -> str:
        d(resourceId="my-close-btn").click()
        return "dismissed"

mgr.register(MyNetworkHandler())          # inserts before the AppLovin catch-all
mgr.register(MyNetworkHandler(), first=True)  # or at the very front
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
