# ad-handler

Dismisses interstitial and rewarded video ads on Android apps via [uiautomator2](https://github.com/openatx/uiautomator2). It uses a reactive single-XML-dump loop per tick with screen-relative coordinates to handle multi-phase video/playable/end-card ads across ad networks without sequential ADB polling.

**Project status:** This is a framework for building your own handlers, not a 100% plug-and-play solution. Much of the code is AI-generated, I never intended a 100% success rate, and ad networks are constantly changing their layouts, so expect to extend the patterns yourself.

## Demo

https://github.com/user-attachments/assets/a44747c0-4a5e-45fb-b346-7db3489ca6bd

[Download the demo MP4](docs/ad-handler-demo.mp4)

> **Demo note:** The ad shown is a simulated demo ad based on the behavior of real ads. Real ads are not shown in this demo.

## Requirements

- Python 3.8+
- An Android device or emulator with USB debugging enabled
- uiautomator2 initialized on the device:

  ```bash
  python -m uiautomator2 init
  ```

## Install

Install directly from GitHub (not published on PyPI):

```bash
pip install git+https://github.com/zuernerd/ad-handler.git
```

Or clone it and install in editable mode:

```bash
git clone https://github.com/zuernerd/ad-handler.git
cd ad-handler
pip install -e .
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

See [`examples/basic_usage.py`](examples/basic_usage.py) for a runnable polling loop.

### AdManager parameters

- **`device`**: uiautomator2 device object from `u2.connect()`
- **`package`**: your app's package name (e.g. `"com.myapp"`). Used to detect when an ad has opened an external app (Play Store, browser, etc.) so the manager knows to press back.
- **`app_visible`**: a callable `(d) -> bool` that returns `True` when your app is on screen and no ad is showing. This is how the manager knows a dismissal succeeded. It is called several times per tick, so keep it fast:
  ```python
  app_visible=lambda d: d(resourceId="com.myapp:id/main_view").exists()
  ```
  Note that `has_ad()` is just `not app_visible(d)`. If your predicate only matches one screen, other in-app screens (loading screens, settings, etc.) will be treated as ads. Broaden the predicate if that causes false positives.
- **`handlers`**: optional list of custom `AdHandler` instances checked before the built-in reactive rules.
- **`snapshot_dir`**: directory where failed ad dismissals automatically save `ad_timeout_<timestamp>.xml` and `ad_timeout_<timestamp>.log` files for debugging new or changed ads (defaults to `"ad_snapshots"`, set to `None` to disable).

## How it adapts to unknown or changed ads

On each tick (~1.5s), `mgr.dismiss()` takes a single `d.dump_hierarchy()` snapshot and runs through a priority cascade:

1. **Escape external apps / notification shade:** Presses back if Play Store or a browser was opened, or if the notification shade was pulled down.
2. **Check `app_visible`:** Returns `"dismissed"` as soon as the host app is back.
3. **Custom handlers:** Runs any registered `AdHandler` whose `detect(xml)` matches the dump.
4. **Known Close / Skip patterns:** Matches common `resource-id`, `text`, and `content-desc` values seen on Mintegral, Liftoff, Unity, SuperSonic/ironSource, Digital Turbine, Moloco, InMobi, AppLovin, etc., and taps the element's bounds center directly from the XML.
5. **Wait out active video:** While a video is playing and no skip button exists yet, it waits instead of tapping.
6. **Screen-relative corner heuristics:** Once the screen stays static, finds small buttons in the top-right or top-left corners using percentage-based screen thresholds.
7. **Stuck-screen escalation:** Tries Android `back` and blind corner taps if an ad is unresponsive, and works around the AppLovin/WebView "Google Play" quirk that unlocks the end-card X.
8. **Snapshot + log on timeout:** Writes the final UI hierarchy (`ad_timeout_<timestamp>.xml`) and a timestamped action trace (`ad_timeout_<timestamp>.log`) to `snapshot_dir`.

### Debugging an unknown ad

When `dismiss()` returns `"timeout"`, open the saved `.log` to see what was tried, and the `.xml` to find the actual close/skip node (`resource-id`, `text`, or `content-desc`). Then add a pattern to `handlers.py` or write a custom handler.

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

sleep(2)          # interruptible sleep; Ctrl+C works
sleep(1, 3)       # random between 1-3s

jclick(d, x, y)             # tap with ±8px jitter
jclick(d, x, y, hold=0.1)   # hold tap for ~0.1s

pos = find_close_button(d)  # (x, y) of top-right X button, or None
```

The XML-only helpers (`find_known_button_in_xml(xml, ...)` and `find_close_button_in_xml(xml, sw, sh, ...)`) work on an already-captured dump without extra ADB calls.

## GAID reset

Resets the Google Advertising ID by navigating through Android's settings. Requires a device with Google Play services; intended for Android 12+ and may not work on all devices due to manufacturer customizations. It force-stops `com.google.android.gms` to make GMS generate a fresh ID, which may briefly disrupt Play services.

```python
from ad_handler import reset_ad_id

new_gaid = reset_ad_id(d)  # returns the new ID string, or None on failure
```

## Limitations

- **Reactive only:** it can only tap a close/skip button after the ad UI exposes it. Rewarded videos still have to run until the skip button appears.
- **Does not block ad requests:** this is not an ad blocker. DNS/VPN blockers (AdGuard, AdAway, Pi-hole, etc.) are complementary, but they generally break rewarded ads since the ad must actually play.
- **Heuristics can mis-tap:** corner detection and blind escalation taps are best-effort guesses on unknown layouts.
- **One device per manager,** driven from a PC over ADB via uiautomator2; no root or on-device accessibility service is required.
- No automated test suite yet; success depends on the ad networks and apps you encounter.

## Responsible use

This project is intended for personal and educational use on your own devices, and as a base for building your own handlers. Automating interactions with ads or resetting advertising IDs may violate the terms of service of apps and ad networks, and can get accounts banned. Do not use it to generate invalid traffic or ad fraud.

## License

MIT
