"""Universal Android ad-dismissal library.

Reactive loop: each tick takes a single XML dump, checks if the host app is back,
escapes external apps, and looks for known close/skip buttons or corner close icons.
If an ad fails to dismiss, saves the XML dump and attempt log to disk for easy debugging.
"""

from datetime import datetime
from pathlib import Path
from typing import Optional
import logging
import random
import re
import time

log = logging.getLogger(__name__)

DISMISS_TIMEOUT = 90

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def sleep(lo, hi=None):
    """Interruptible sleep -- Ctrl+C works during waits."""
    secs = random.uniform(lo, hi) if hi is not None else lo
    end = time.monotonic() + secs
    while time.monotonic() < end:
        time.sleep(max(0.0, min(0.5, end - time.monotonic())))


def jclick(d, x, y, jitter=8, hold=None):
    """Tap near (x, y) with slight random offset to look more human."""
    dx = random.uniform(-jitter, jitter) if isinstance(jitter, float) else random.randint(-jitter, jitter)
    dy = random.uniform(-jitter, jitter) if isinstance(jitter, float) else random.randint(-jitter, jitter)
    tx, ty = x + dx, y + dy
    if hold:
        d.swipe(tx, ty, tx, ty, duration=random.uniform(hold * 0.7, hold * 1.3))
    else:
        d.click(tx, ty)


def tap_element_center(d, element, jitter=8):
    """Tap the center of a uiautomator2 element using its bounds."""
    b = element.info["bounds"]
    cx, cy = (b["left"] + b["right"]) // 2, (b["top"] + b["bottom"]) // 2
    jclick(d, cx, cy, jitter=jitter)
    return cx, cy


# ---------------------------------------------------------------------------
# XML parsing & button detection (single-dump, screen-relative)
# ---------------------------------------------------------------------------

_NODE_RE = re.compile(r"<node\b([^>]+)>")
_BOUNDS_RE = re.compile(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"')
_ATTR_RE = re.compile(r'(\w[\w-]*)="([^"]*)"')

# Known close / skip resource-id substrings across Mintegral, Liftoff, Unity,
# SuperSonic, Digital Turbine, Moloco, InMobi, AppLovin, etc.
CLOSE_ID_PATTERNS = re.compile(
    r"(?:"
    r"mbridge_iv_close|m-playable-close|m-playable-skip|"
    r"ia_clickable_close_button|skip_container|"
    r"ecCloseBtn|android-store-view-close|"
    r"skipButton|next-button|last-chance-endcard-next-button|close-or-skip-button|"
    r"base-corner-top-right|close_button|close-button|btn_close|btn_skip|"
    r"ad_close|iv_close|closeBtn"
    r")(?![\w-])",
    re.IGNORECASE,
)

# Exact text or content-desc values for close/skip buttons
CLOSE_TEXT_PATTERNS = re.compile(
    r"^(?:Close|Close button|Close Ad|Skip|Skip Ad|Skip video|✕|×|✖|X|Back|Continue to app)$",
    re.IGNORECASE,
)

# Indicators that a video is actively playing / counting down
VIDEO_ACTIVE_PATTERNS = re.compile(
    r"(?:android\.widget\.VideoView|videoProgressBar|video_progress_bar|playlistContainer|"
    r"mbridge_tv_count|left to be rewarded|\b\d+\s*s(?:ec(?:ond)?s?)?\s+(?:left|remaining)\b|"
    r"reward(?:ed)?\s+in\s+\d+)",
    re.IGNORECASE,
)

# Corner elements that are privacy/info/mute/timer controls, NOT close buttons
IGNORE_CORNER_PATTERNS = re.compile(
    r"(?:coppa|privacy|私隐|隐私|adchoice|feedback|report|"
    r"mbridge_sound_switch|mbridge_tv_count|left to be rewarded)",
    re.IGNORECASE,
)


def _iter_xml_nodes(xml):
    """Yield (attrs_dict, (l, t, r, b)) for every valid node with positive area in *xml*."""
    for m in _NODE_RE.finditer(xml):
        raw = m.group(1)
        bm = _BOUNDS_RE.search(raw)
        if not bm:
            continue
        l, t, r, b = (int(x) for x in bm.groups())
        if r <= l or b <= t:
            continue
        attrs = dict(_ATTR_RE.findall(raw))
        if attrs.get("package") == "com.android.systemui":
            continue
        yield attrs, (l, t, r, b)


def _center(bounds):
    l, t, r, b = bounds
    return (l + r) // 2, (t + b) // 2


def _is_excluded_point(pos, excluded_points, radius=25):
    px, py = pos
    return any(abs(px - ex) <= radius and abs(py - ey) <= radius for ex, ey in excluded_points)


def find_known_button_in_xml(xml, sw=None, sh=None, excluded_points=()):
    """Search XML for a known close/skip resource-id, text, or content-desc.

    Returns (label, (cx, cy)) or None.
    """
    def _valid_bounds(bounds):
        l, t, r, b = bounds
        if sw and sh and ((r - l) > sw * 0.45 or (b - t) > sh * 0.15):
            return False
        return not _is_excluded_point(_center(bounds), excluded_points)

    # Pass 1: explicit resource-id match (highest confidence)
    for attrs, bounds in _iter_xml_nodes(xml):
        rid = attrs.get("resource-id", "")
        if rid and CLOSE_ID_PATTERNS.search(rid) and _valid_bounds(bounds):
            return f"id:{rid.split('/')[-1]}", _center(bounds)

    # Pass 2: exact text or content-desc match
    for attrs, bounds in _iter_xml_nodes(xml):
        for key in ("text", "content-desc"):
            val = attrs.get(key, "").strip()
            if val and CLOSE_TEXT_PATTERNS.match(val) and _valid_bounds(bounds):
                return f"{key}:{val}", _center(bounds)

    return None


def find_close_button_in_xml(xml, sw, sh, include_top_left=False, excluded_points=()):
    """Find a small corner button (X / >>) from a cached XML dump string.

    Uses screen-relative thresholds so it works on any resolution.
    Checks top-right first; if *include_top_left* is True, also checks top-left.
    Returns (cx, cy) or None.
    """
    max_size = int(sw * 0.13)      # max width/height (~140px on 1080w)
    min_size = int(sw * 0.015)     # ignore tiny 1px spacers
    top_band = int(sh * 0.14)      # top 14% of screen
    min_cy = int(sh * 0.025)       # below status bar edge
    right_zone = int(sw * 0.80)    # right 20%
    left_zone = int(sw * 0.20)     # left 20%

    allowed_classes = {
        "android.widget.FrameLayout",
        "android.widget.ImageView",
        "android.widget.Image",
        "android.widget.Button",
        "android.widget.TextView",
        "android.view.View",
    }

    nodes = list(_iter_xml_nodes(xml))

    # Collect bounds of privacy/COPPA/timer elements so wrapper Views over them are also ignored
    ignored_bounds = [
        bounds for attrs, bounds in nodes
        if IGNORE_CORNER_PATTERNS.search(
            f"{attrs.get('resource-id', '')} {attrs.get('text', '')} {attrs.get('content-desc', '')}"
        )
    ]

    right_candidates = []
    left_candidates = []

    for attrs, bounds in nodes:
        if attrs.get("class") not in allowed_classes:
            continue
        l, t, r, b = bounds
        w, h = r - l, b - t
        cy = (t + b) // 2
        if not (min_size <= w <= max_size and min_size <= h <= max_size):
            continue
        if t >= top_band or cy <= min_cy:
            continue

        cx = (l + r) // 2
        if _is_excluded_point((cx, cy), excluded_points):
            continue
        if any(il <= cx <= ir and it <= cy <= ib for il, it, ir, ib in ignored_bounds):
            continue

        area = w * h
        if l >= right_zone:
            right_candidates.append((area, (cx, cy)))
        elif include_top_left and r <= left_zone:
            left_candidates.append((area, (cx, cy)))

    if right_candidates:
        return min(right_candidates, key=lambda item: item[0])[1]
    if left_candidates:
        return min(left_candidates, key=lambda item: item[0])[1]
    return None


def find_close_button(d, include_top_left=False):
    """Find corner close button via live UI query."""
    try:
        xml = d.dump_hierarchy()
        sw, sh = d.window_size()
        return find_close_button_in_xml(xml, sw, sh, include_top_left=include_top_left)
    except Exception:
        return None


def _xml_fingerprint(xml):
    """Lightweight signature of the layout to detect whether the screen is static or changing."""
    nodes = [
        f"{a.get('class','')}:{a.get('resource-id','')}:{a.get('text','')}:{b}"
        for a, b in _iter_xml_nodes(xml)
    ]
    return "|".join(nodes[:60])


# ---------------------------------------------------------------------------
# Escape & recovery helpers
# ---------------------------------------------------------------------------

def _escape_external_app(d, app_package=None, trace=None):
    """If an ad opened an external app (Play Store, browser, etc.), press back."""
    escaped = False
    for _ in range(3):
        try:
            current = d.app_current().get("package", "")
        except Exception:
            break
        if not current or current == "com.android.systemui":
            break
        if app_package and current == app_package:
            break
        msg = f"External app ({current}) -- pressing back"
        log.info(msg)
        if trace is not None:
            trace.append(msg)
        d.press("back")
        escaped = True
        sleep(1)
    return escaped


def _dismiss_notification_shade(d, xml="", trace=None):
    """Dismiss notification shade if accidentally pulled down."""
    if "com.android.systemui:id/notification_panel" in xml:
        msg = "Notification shade detected -- pressing back"
        log.info(msg)
        if trace is not None:
            trace.append(msg)
        d.press("back")
        sleep(0.5)
        return True
    return False


def _save_snapshot(snapshot_dir, xml, trace, result):
    """Save XML hierarchy and matching `.log` file when an ad fails or is unknown."""
    if not snapshot_dir:
        return None
    try:
        folder = Path(snapshot_dir)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = folder / f"ad_{result}_{stamp}"

        xml_path = base.with_suffix(".xml")
        log_path = base.with_suffix(".log")

        xml_path.write_text(xml or "<!-- empty xml -->", encoding="utf-8")
        log_path.write_text("\n".join(trace) + "\n", encoding="utf-8")
        log.info(f"Saved debug snapshot to {xml_path} and {log_path}")
        return base
    except Exception as exc:
        log.warning(f"Failed to save ad snapshot: {exc}")
        return None


# ---------------------------------------------------------------------------
# Custom handler interface (optional extension point)
# ---------------------------------------------------------------------------

class AdHandler:
    """Optional base class for custom ad handlers.

    Implement `detect(xml) -> bool` and `dismiss(d, manager) -> str`.
    """
    name: str = "custom"

    def detect(self, xml: str) -> bool:
        return False

    def dismiss(self, d, manager: "AdManager") -> str:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# AdManager -- reactive ad dismissal loop
# ---------------------------------------------------------------------------

class AdManager:
    """Detect and dismiss ads on Android using a single reactive XML loop.

    Parameters:
        device:       uiautomator2 device object
        package:      host app package name (used to escape Play Store / browser redirects)
        app_visible:  callable(d) -> bool -- True when the host app is back on screen
        handlers:     optional list of custom AdHandler instances checked before built-in rules
        snapshot_dir: directory to save `.xml` and `.log` files when dismissal fails
                      (defaults to `"ad_snapshots"`, set to `None` to disable)
    """

    def __init__(self, device, package=None, app_visible=None, handlers=None, snapshot_dir="ad_snapshots"):
        self.d = device
        self.package = package
        self.app_visible = app_visible or (lambda d: False)
        self.handlers = list(handlers or [])
        self.snapshot_dir = snapshot_dir

    def register(self, handler, *, first=False):
        if first:
            self.handlers.insert(0, handler)
        else:
            self.handlers.append(handler)

    def has_ad(self) -> bool:
        return not self.app_visible(self.d)

    def dismiss(self, timeout=DISMISS_TIMEOUT) -> str:
        """Reactively dismiss the current ad across any number of video/endcard phases.

        Returns 'dismissed' or 'timeout'.
        """
        trace = []

        def record(msg):
            stamp = f"[{time.monotonic() - start_time:5.1f}s] {msg}"
            log.info(msg)
            trace.append(stamp)

        start_time = time.monotonic()
        deadline = start_time + timeout
        sw, sh = self.d.window_size()

        record(f"Ad detected (screen {sw}x{sh}, package={self.package}) -- starting reactive loop")

        last_xml = ""
        last_fp = ""
        static_ticks = 0
        last_tap = None
        tap_counts = {}
        bad_taps = []

        while time.monotonic() < deadline:
            # 1. Escape external apps (Play Store, browser) first
            if _escape_external_app(self.d, self.package, trace=trace):
                if last_tap:
                    bad_taps.append(last_tap)
                    record(f"Blacklisted tap {last_tap} (opened external app)")
                    last_tap = None
                if self.app_visible(self.d):
                    record("Host app visible after escaping external app")
                    return "dismissed"

            # 2. Check if host app is back
            if self.app_visible(self.d):
                record("Host app is visible -- ad dismissed")
                return "dismissed"

            # 3. Single XML dump for this tick
            try:
                xml = self.d.dump_hierarchy()
                last_xml = xml
            except Exception as exc:
                record(f"dump_hierarchy failed: {exc}")
                sleep(1.5)
                continue

            if _dismiss_notification_shade(self.d, xml, trace=trace):
                continue

            # 4. Run any user-registered custom handlers first
            for handler in self.handlers:
                if handler.detect(xml):
                    record(f"Custom handler matched: {handler.name}")
                    res = handler.dismiss(self.d, self)
                    if res == "dismissed" or self.app_visible(self.d):
                        record(f"Dismissed via custom handler {handler.name}")
                        return "dismissed"

            # Track whether the UI structure is static or changing
            fp = _xml_fingerprint(xml)
            if fp == last_fp:
                static_ticks += 1
            else:
                static_ticks = 0
                last_fp = fp

            # 5. Known close / skip button in XML (resource-id, text, content-desc)
            known = find_known_button_in_xml(xml, sw, sh, excluded_points=bad_taps)
            if known:
                label, pos = known
                count = tap_counts.get(pos, 0) + 1
                tap_counts[pos] = count
                if count >= 3:
                    bad_taps.append(pos)
                jclick(self.d, *pos)
                last_tap = pos
                record(f"Tapped known button '{label}' at {pos}")
                sleep(1.5, 2.5)
                continue

            # 6. If a video is actively playing and no skip button is visible yet, wait
            if VIDEO_ACTIVE_PATTERNS.search(xml) and static_ticks < 6:
                sleep(1.5)
                continue

            # 7. Heuristic corner X / skip button (top-right first, then top-left after a few static ticks)
            if static_ticks >= 2:
                corner_pos = find_close_button_in_xml(
                    xml, sw, sh, include_top_left=(static_ticks >= 4), excluded_points=bad_taps
                )
                if corner_pos:
                    count = tap_counts.get(corner_pos, 0) + 1
                    tap_counts[corner_pos] = count
                    if count >= 3:
                        bad_taps.append(corner_pos)
                    jclick(self.d, *corner_pos)
                    last_tap = corner_pos
                    record(f"Tapped corner close candidate at {corner_pos} (static_ticks={static_ticks})")
                    sleep(1.5, 2.5)
                    continue

            # 8. AppLovin / WebView quirk: "Google Play" button opens store then unlocks endcard X
            if static_ticks >= 5 and 'text="Google Play"' in xml:
                gp = re.search(r'text="Google Play"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml)
                if gp:
                    cx, cy = _center(tuple(int(x) for x in gp.groups()))
                    pos = (cx, max(cy, int(sh * 0.04)))
                    jclick(self.d, *pos, jitter=5)
                    last_tap = None
                    record(f"Tapped 'Google Play' at {pos} to advance stuck ad")
                    sleep(3, 5)
                    _escape_external_app(self.d, self.package, trace=trace)
                    static_ticks = 0
                    continue

            # 9. Escalation when stuck on a static screen with no detectable buttons
            if static_ticks == 5 and "m-playable-skip-page" in xml:
                pos = (int(sw * 0.917), int(sh * 0.041))
                jclick(self.d, *pos)
                last_tap = pos
                record(f"Mintegral skip-page visible -- blind tap top-right at {pos}")
                sleep(1.5, 2.5)
                continue
            elif static_ticks == 6:
                record("Screen static for ~9s -- trying Android Back button")
                self.d.press("back")
                sleep(1.5)
                continue
            elif static_ticks == 8:
                pos = (int(sw * 0.92), int(sh * 0.045))
                jclick(self.d, *pos)
                last_tap = pos
                record(f"Screen static -- blind tap top-right at {pos}")
                sleep(1.5)
                continue
            elif static_ticks >= 10:
                pos = (int(sw * 0.07), int(sh * 0.045))
                jclick(self.d, *pos)
                last_tap = pos
                record(f"Screen static -- blind tap top-left at {pos}")
                static_ticks = 3  # reset escalation cycle
                sleep(1.5)
                continue

            sleep(1.5)

        # Final check before declaring timeout
        _escape_external_app(self.d, self.package, trace=trace)
        if self.app_visible(self.d):
            record("Host app visible at end of timeout window")
            return "dismissed"

        record("Ad dismiss timed out")
        _save_snapshot(self.snapshot_dir, last_xml, trace, "timeout")
        return "timeout"


# ---------------------------------------------------------------------------
# GAID reset utility
# ---------------------------------------------------------------------------

_GAID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _confirm_adid_reset(d) -> bool:
    """Look for and tap the confirmation button after triggering ad ID reset."""
    for text in ("Confirm", "OK", "CONFIRM", "RESET"):
        if d(text=text).click_exists(timeout=2):
            return True
    return False


def reset_ad_id(d) -> Optional[str]:
    """Reset the Google Advertising ID and force GMS to generate a new one.

    Returns the new GAID (or None if reset failed).
    """
    log.info("Resetting advertising ID ...")
    d.shell("am start -a com.google.android.gms.adsidentity.ACTION_ADS_IDENTITY_SETTINGS")
    sleep(3)

    confirmed = False
    for label in ("Reset advertising ID", "Delete advertising ID"):
        el = d(text=label)
        if el.exists(timeout=3):
            el.click()
            sleep(1)
            confirmed = _confirm_adid_reset(d)
            break

    if not confirmed:
        log.info("Button not found — falling back to legacy page with DPAD")
        d.press("back")
        sleep(1)
        d.shell("am start -a com.google.android.gms.settings.ADS_PRIVACY")
        sleep(2)
        d.shell("input keyevent KEYCODE_DPAD_DOWN")
        sleep(0.3)
        d.shell("input keyevent KEYCODE_ENTER")
        sleep(1)
        confirmed = _confirm_adid_reset(d)

    if not confirmed:
        log.warning("Ad ID reset confirmation not found — skipping")
        d.press("back")
        return None

    sleep(1)
    try:
        d.shell("am force-stop com.google.android.gms")
    except Exception:
        pass
    sleep(3)

    gaid = None
    try:
        d.shell("am start -a com.google.android.gms.adsidentity.ACTION_ADS_IDENTITY_SETTINGS")
        sleep(3)
        d(scrollable=True).scroll.toEnd()
        sleep(1)
        xml = d.dump_hierarchy()
        m = _GAID_RE.search(xml)
        if m:
            gaid = m.group(0)
        d.press("back")
    except Exception:
        pass

    log.info("Advertising ID reset complete. New GAID: %s", gaid)
    return gaid
