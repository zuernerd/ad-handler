"""Universal Android ad-dismissal library (v2).

Strategy-based: each ad network is a small handler with detect() / dismiss().
Uses a single XML dump for fast multi-network detection instead of sequential
.exists() calls.  All coordinate thresholds are screen-relative.

Usage:
    from ad_handler import AdManager

    mgr = AdManager(d, package="com.luckydollarapp",
                    app_visible=lambda d: d(resourceId="...").exists)
    if mgr.has_ad():
        mgr.dismiss()

    # Or register a custom handler:
    mgr.register(MyCustomAdHandler())
"""

import re
import time
import random
import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def sleep(lo, hi=None):
    """Interruptible sleep -- Ctrl+C works during waits.

    sleep(secs)      → sleep exactly *secs*
    sleep(lo, hi)    → sleep a random duration between *lo* and *hi*
    """
    secs = random.uniform(lo, hi) if hi is not None else lo
    end = time.monotonic() + secs
    while time.monotonic() < end:
        time.sleep(max(0.0, min(0.5, end - time.monotonic())))


def wait_for(selector, timeout=10):
    """Poll a u2 selector with short timeouts so Ctrl+C still works."""
    for _ in range(timeout):
        if selector.exists(timeout=1):
            return True
    return False


def jclick(d, x, y, jitter=8, hold=None):
    """Tap near (x, y) with slight random offset to look more human.

    If *hold* is set (seconds), simulate a realistic finger contact duration
    instead of an instant tap.  Typical human taps are 0.05–0.15 s.
    """
    if isinstance(jitter, float):
        dx = random.uniform(-jitter, jitter)
        dy = random.uniform(-jitter, jitter)
    else:
        dx = random.randint(-jitter, jitter)
        dy = random.randint(-jitter, jitter)
    tx, ty = x + dx, y + dy
    if hold:
        hold_actual = random.uniform(hold * 0.7, hold * 1.3)
        d.swipe(tx, ty, tx, ty, duration=hold_actual)
    else:
        d.click(tx, ty)


def tap_element_center(d, element, jitter=8):
    """Tap the center of an element using its bounds."""
    bounds = element.info["bounds"]
    center_x = (bounds["left"] + bounds["right"]) // 2
    center_y = (bounds["top"] + bounds["bottom"]) // 2
    jclick(d, center_x, center_y, jitter=jitter)
    return center_x, center_y


# ---------------------------------------------------------------------------
# Screen-aware close-button finder
# ---------------------------------------------------------------------------

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def _parse_bounds(bounds_str):
    """Parse '[l,t][r,b]' into (l, t, r, b)."""
    m = _BOUNDS_RE.match(bounds_str)
    if m:
        return tuple(int(x) for x in m.groups())
    return None


def find_close_button_in_xml(xml, sw, sh):
    """Find the X close button from a cached XML dump string.

    Returns (cx, cy) or None.  Uses screen-relative thresholds so it works
    across resolutions.
    """
    max_size = int(sw * 0.12)     # ~130px on 1080
    top_band = int(sh * 0.12)     # top 12%
    right_zone = int(sw * 0.83)   # right 17%
    min_center_y = int(sh * 0.03) # ~67px — below status bar

    best = None
    best_area = float("inf")

    for m in re.finditer(
        r'(?:NAF="true"[^>]*)?class="(android\.widget\.FrameLayout|android\.widget\.Image(?:View)?|android\.view\.View)"'
        r'[^>]*(?:NAF="true"[^>]*)?bounds="(\[\d+,\d+\]\[\d+,\d+\])"',
        xml,
    ):
        cls, bounds_str = m.groups()
        bounds = _parse_bounds(bounds_str)
        if not bounds:
            continue
        l, t, r, b = bounds
        w, h = r - l, b - t
        if w <= 0 or h <= 0:
            continue
        cy = (t + b) // 2
        if w < max_size and h < max_size and t < top_band and l > right_zone and cy > min_center_y:
            area = w * h
            if area < best_area:
                best = ((l + r) // 2, cy)
                best_area = area

    return best


def find_close_button(d):
    """Find close button via live UI query (fallback when no XML cached)."""
    try:
        xml = d.dump_hierarchy()
        info = d.info
        return find_close_button_in_xml(xml, info["displayWidth"], info["displayHeight"])
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Escape helpers
# ---------------------------------------------------------------------------

def _escape_external_app(d, app_package=None):
    """If an ad opened an external app, press back to leave it.

    Returns True if an external app was detected.
    """
    try:
        current = d.app_current().get("package", "")
    except Exception:
        return False
    if not current or current == "com.android.systemui":
        return False
    if app_package and current == app_package:
        return False
    log.info(f"External app ({current}) -- pressing back")
    d.press("back")
    sleep(1)
    return True


def _dismiss_notification_shade(d):
    """Dismiss notification shade if accidentally pulled down."""
    if d(resourceId="com.android.systemui:id/notification_panel").exists(timeout=0.5):
        log.info("Notification shade -- dismissing")
        d.press("back")
        sleep(0.5)
        return True
    return False


# ---------------------------------------------------------------------------
# Ad handlers
# ---------------------------------------------------------------------------

class AdHandler:
    """Base class. Subclass and implement detect() and dismiss()."""
    name: str = "unknown"

    def detect(self, xml: str) -> bool:
        raise NotImplementedError

    def dismiss(self, d, manager: "AdManager") -> str:
        raise NotImplementedError


class MintegralHandler(AdHandler):
    name = "Mintegral"

    def detect(self, xml):
        return "mbridge_reward_root_container" in xml or "m-playable-skip" in xml \
               or "m-playable-close" in xml or "mbridge_reward_end_card" in xml

    def dismiss(self, d, manager):
        log.info("Type 3 ad (Mintegral)")

        pkg = manager.package
        native_close = d(resourceId=f"{pkg}:id/mbridge_iv_close")
        playable_skip = d(resourceId="m-playable-skip")
        playable_skip_page = d(resourceId="m-playable-skip-page")
        playable_close = d(resourceId="m-playable-close")

        # Wait up to 75s for whichever button appears first
        deadline = time.monotonic() + 80
        found = None
        while time.monotonic() < deadline:
            if native_close.exists(timeout=1):
                found = "native"
                break
            if playable_close.exists(timeout=0.5):
                found = "playable_close"
                break
            if playable_skip.exists(timeout=0.5) or playable_skip_page.exists(timeout=0.5):
                found = "playable"
                break
            # Check if endcard already showing (no video phase)
            if d(resourceId=f"{pkg}:id/mbridge_reward_end_card_like_tv").exists(timeout=0.5):
                found = None  # fall through to top-right close fallback
                break

        if found == "native":
            sleep(random.uniform(0.5, 1.5))
            native_close.click()
            log.info("Dismissed (native close button)")
            return "dismissed"

        if found == "playable_close":
            cx, cy = tap_element_center(d, playable_close)
            sleep(random.uniform(0.3, 1.0))
            log.info(f"Tapped m-playable-close at ({cx}, {cy})")
            return "dismissed"

        if found == "playable":
            # Playable ads: skip is available after ~15-20s but never becomes
            # "clickable". Wait 20s while checking for native close, then tap skip.
            for _ in range(20):
                if native_close.exists(timeout=0.5):
                    native_close.click()
                    log.info("Dismissed (native close appeared during playable)")
                    return "dismissed"
                if playable_close.exists(timeout=0.5):
                    cx, cy = tap_element_center(d, playable_close)
                    log.info(f"Tapped m-playable-close at ({cx}, {cy})")
                    return "dismissed"

            # Tap skip by bounds
            try:
                skip = d(resourceId="m-playable-skip")
                if not skip.exists(timeout=0.5):
                    skip = d(resourceId="m-playable-skip-page")
                cx, cy = tap_element_center(d, skip)
            except Exception:
                cx, cy = int(d.window_size()[0] * 0.92), 50
                jclick(d, cx, cy)
            log.info(f"Tapped skip at ({cx}, {cy})")
            sleep(3)

            # Endcard: look for m-playable-close
            if playable_close.exists(timeout=3):
                cx, cy = tap_element_center(d, playable_close)
                log.info(f"Tapped m-playable-close at ({cx}, {cy})")
            else:
                jclick(d, cx, cy)
                log.info("Tapped close (same position as skip)")
            sleep(2)

            # If still showing, try native close
            if native_close.exists(timeout=2):
                native_close.click()
            return "dismissed"

        # Fallback: look for any clickable close in top-right corner
        log.info("Mintegral: no known close ID, trying top-right clickable")
        close = d(className="android.widget.ImageView", clickable=True)
        if close.exists(timeout=2):
            # Pick the one in the top-right area
            for i in range(close.count):
                try:
                    b = close[i].info["bounds"]
                    if b["top"] < 200 and b["left"] > 800:
                        cx = (b["left"] + b["right"]) // 2
                        cy = (b["top"] + b["bottom"]) // 2
                        jclick(d, cx, cy)
                        log.info(f"Tapped Mintegral close at ({cx}, {cy})")
                        return "dismissed"
                except Exception:
                    continue

        log.warning("No close button appeared within timeout")
        return "timeout"


class LiftoffHandler(AdHandler):
    name = "Liftoff"

    def detect(self, xml):
        return "View Master Template" in xml or "Close button" in xml

    def dismiss(self, d, manager):
        log.info("Type 4 ad (Liftoff)")
        for card in range(5):
            close_text = d(text="Close button")
            close_id = d(resourceId="next-button")
            close_id2 = d(resourceId="last-chance-endcard-next-button")

            found = False
            for _ in range(40):
                if close_text.exists(timeout=0.3) or close_id.exists(timeout=0.3) or close_id2.exists(timeout=0.3):
                    found = True
                    break
            if not found:
                break

            sleep(random.uniform(1, 2))
            try:
                clicked = (close_text.click_exists(timeout=2)
                           or close_id.click_exists(timeout=2)
                           or close_id2.click_exists(timeout=2))
            except Exception:
                log.info(f"Stale close button (card {card + 1}), retrying")
                continue

            if not clicked:
                break
            log.info(f"Closed card {card + 1}")
            sleep(random.uniform(1, 2))

            if manager.app_visible(d):
                break

        log.info("Dismissed")
        return "dismissed"


class UnityHandler(AdHandler):
    name = "Unity"

    def detect(self, xml):
        return "ADVERTISEMENT" in xml or "Unity Ad Viewer" in xml

    def dismiss(self, d, manager):
        log.info("Type 5 ad (Unity)")

        skip = d(text="Skip", className="android.widget.Button")
        # Newer variant: no "Skip" text button — endcard shows a top-left
        # close button identified by content-desc="Close" instead.
        close_desc = d(description="Close", className="android.widget.Button")

        # Wait for whichever dismiss control appears first.
        for _ in range(40):
            if skip.exists(timeout=0.5):
                sleep(random.uniform(0.5, 1.0))
                skip.click()
                log.info("Tapped Skip")
                break
            if close_desc.exists(timeout=0.5):
                sleep(random.uniform(0.5, 1.0))
                close_desc.click()
                log.info("Tapped Close (content-desc)")
                sleep(2)
                if manager.app_visible(d):
                    return "dismissed"
                break
            sleep(0.5)
        else:
            log.warning("No Skip/Close appeared")
            return "timeout"

        # Handle endcard Close button (text or content-desc variants)
        sleep(random.uniform(2, 4))
        for _ in range(15):
            if manager.app_visible(d):
                break
            close_btn = d(text="Close", className="android.widget.Button")
            if close_btn.exists(timeout=0.5):
                sleep(random.uniform(0.5, 1.0))
                close_btn.click()
                log.info("Tapped endcard Close")
                sleep(2)
                break
            if close_desc.exists(timeout=0.5):
                sleep(random.uniform(0.5, 1.0))
                close_desc.click()
                log.info("Tapped endcard Close (content-desc)")
                sleep(2)
                break
            sleep(1)

        _escape_external_app(d, manager.package)
        return "dismissed"


class SuperSonicHandler(AdHandler):
    name = "SuperSonic"

    def detect(self, xml):
        return ('text="SuperSonic"' in xml or 'text="Ad Player"' in xml
                or 'resource-id="skipButton"' in xml)

    def dismiss(self, d, manager):
        log.info("Type 6 ad (SuperSonic/ironSource)")

        # Wait for video + skipButton
        for _ in range(35):
            if d(resourceId="skipButton").exists:
                break
            sleep(1)

        sleep(random.uniform(0.5, 1.5))

        # Tap skipButton by bounds (NAF wrapper issue)
        skip_btn = d(resourceId="skipButton")
        if skip_btn.exists:
            try:
                cx, cy = tap_element_center(d, skip_btn)
                log.info(f"Tapped skipButton at ({cx}, {cy})")
            except Exception:
                sw, _ = d.window_size()
                jclick(d, int(sw * 0.92), 115)
                log.info("Tapped fallback close coords")
        else:
            sw, _ = d.window_size()
            jclick(d, int(sw * 0.92), 115)
            log.info("Tapped fallback close coords")

        sleep(2)
        _escape_external_app(d, manager.package)

        # Verify dismissal with retries
        for attempt in range(3):
            _escape_external_app(d, manager.package)
            if manager.app_visible(d):
                break
            xml = d.dump_hierarchy()
            if 'text="SuperSonic"' not in xml and 'text="Ad Player"' not in xml:
                break
            log.info(f"Ad still showing (attempt {attempt + 2})")
            info = d.info
            pos = find_close_button_in_xml(xml, info["displayWidth"], info["displayHeight"])
            if pos:
                jclick(d, *pos)
                log.info(f"Tapped close at {pos}")
            else:
                sw, _ = d.window_size()
                jclick(d, int(sw * 0.92), 115)
            sleep(2)

        return "dismissed"


class NativeVideoHandler(AdHandler):
    name = "NativeVideo"

    def detect(self, xml):
        return "android.widget.VideoView" in xml

    def dismiss(self, d, manager):
        log.info("Type 2 ad (native video)")
        pos = find_close_button(d)

        for _ in range(60):
            if not d(className="android.widget.VideoView").exists:
                break
            sleep(1)
        log.info("Video done")

        sleep(random.uniform(2, 4))
        for _ in range(5):
            if not pos:
                pos = find_close_button(d)
            if pos:
                break
            sleep(1)

        if not pos:
            log.warning("X not found")
            return "timeout"

        d.click(*pos)
        log.info(f"First X at {pos}")
        sleep(random.uniform(3, 5))
        d.click(*pos)
        log.info(f"Second X at {pos}")
        return "dismissed"


class MolocoHandler(AdHandler):
    """Moloco MRAID ads. WebView with mraidContainer, close button top-right."""
    name = "Moloco"

    def detect(self, xml):
        return "mraidContainer" in xml or "playlistContainer" in xml

    def dismiss(self, d, manager):
        log.info("Moloco ad — waiting for endcard...")
        pkg = manager.package

        # Phases: video (pkg + playlistContainer + videoProgressBar),
        # transition (only systemui visible), endcard (pkg + mraidContainer).
        # Wait until we see mraidContainer = endcard loaded.
        for _ in range(65):
            try:
                xml = d.dump_hierarchy()
            except Exception:
                sleep(1)
                continue
            if pkg in xml and "mraidContainer" in xml:
                break
            sleep(1)
        else:
            log.warning("Moloco endcard never appeared")
            return "timeout"

        sleep(random.uniform(1, 2))
        pos = find_close_button_in_xml(xml, *d.window_size())
        if pos:
            jclick(d, *pos)
            log.info(f"Tapped close at {pos}")
        else:
            # Fallback: top-right NAF button (seen at [720,40][792,110] on 810w)
            sw, sh = d.window_size()
            pos = (int(sw * 0.93), int(sh * 0.05))
            jclick(d, *pos)
            log.info("Tapped top-right fallback")

        # Moloco often has playable→endcard: first tap skips playable,
        # second tap closes the store endcard.
        sleep(3)
        try:
            xml2 = d.dump_hierarchy()
        except Exception:
            xml2 = ""
        if pkg in xml2 and "mraidContainer" in xml2:
            pos2 = find_close_button_in_xml(xml2, *d.window_size())
            if pos2:
                jclick(d, *pos2)
                log.info(f"Tapped second close at {pos2}")
            elif pos:
                jclick(d, *pos)
                log.info("Tapped same position again for second close")
            sleep(2)
        return "dismissed"


class DigitalTurbineHandler(AdHandler):
    """Digital Turbine (Fyber/InnerActive) interstitial ads.

    Flow: video (40s) → endcard with X → possible second card with X.
    Identified by IAInterstitialView content-desc and ia_ad_content resource ID.
    """
    name = "DigitalTurbine"

    def detect(self, xml):
        return "IAInterstitialView" in xml or "ia_ad_content" in xml

    def dismiss(self, d, manager):
        log.info("Digital Turbine ad (Fyber/InnerActive)")
        pkg = manager.package

        # Phase 1: wait for video to finish (video_progress_bar disappears or close appears)
        close_id = f"{pkg}:id/ia_clickable_close_button"
        log.info("Waiting for video phase to end (~40s) ...")
        for tick in range(50):
            if d(resourceId=close_id).exists(timeout=1):
                break
            # Also check skip_container becoming clickable in the webview
            if d(resourceId="skip_container", clickable=True).exists(timeout=0.3):
                d(resourceId="skip_container", clickable=True).click()
                log.info("Tapped skip_container")
                sleep(2)
                break
        else:
            log.warning("Close button never appeared after video")
            return "timeout"

        # Phase 2: tap close button on endcard
        sleep(random.uniform(1, 2))
        close_btn = d(resourceId=close_id)
        if close_btn.exists(timeout=3):
            try:
                b = close_btn.info["bounds"]
                cx = (b["left"] + b["right"]) // 2
                cy = (b["top"] + b["bottom"]) // 2
                jclick(d, cx, cy)
                log.info(f"Tapped first close at ({cx}, {cy})")
            except Exception:
                close_btn.click()
                log.info("Tapped first close (direct)")
        else:
            log.warning("Close button not found for first card")
            return "timeout"

        sleep(random.uniform(2, 3))

        # Phase 3: second card may appear — wait for another close button
        if manager.app_visible(d):
            return "dismissed"

        log.info("Waiting for second card close button ...")
        for _ in range(30):
            if manager.app_visible(d):
                return "dismissed"
            if d(resourceId=close_id).exists(timeout=1):
                break
        else:
            # Try back press as fallback
            d.press("back")
            sleep(1)
            if manager.app_visible(d):
                return "dismissed"
            log.warning("Second close never appeared")
            return "timeout"

        sleep(random.uniform(1, 2))
        close_btn = d(resourceId=close_id)
        if close_btn.exists(timeout=2):
            try:
                cx, cy = tap_element_center(d, close_btn)
                log.info(f"Tapped second close at ({cx}, {cy})")
            except Exception:
                close_btn.click()
                log.info("Tapped second close (direct)")

        sleep(1)
        return "dismissed"


class InMobiHandler(AdHandler):
    """InMobi interstitial/rewarded ads.

    Flow (confirmed from UI dumps):
      1. Video plays (~12s).
      2. android-store-view popup auto-opens (in-app Play Store overlay).
         Close button: android-store-view-close, top-LEFT, content-desc="Back".
      3. defaultEndCardContainer appears with ecCloseBtn, top-RIGHT.
         Tap it to dismiss.
      4. Full Play Store may open — escaped by _escape_external_app.

    Detected by im_<id>_adPage resource IDs in the WebView tree.
    """
    name = "InMobi"

    def detect(self, xml):
        return ('resource-id="im_' in xml or "android-store-view" in xml
                or "InmobiExp" in xml or "ecCloseBtn" in xml)

    def dismiss(self, d, manager):
        log.info("InMobi ad — waiting for Play Store popup ...")
        sw, sh = d.window_size()

        # Phase 1: android-store-view pops up after video ends.
        # Close it via the top-left Back button (android-store-view-close).
        for _ in range(50):
            if d(resourceId="android-store-view-close").exists(timeout=1):
                break
            if d(resourceId="ecCloseBtn").exists(timeout=0.3):
                # Store popup already dismissed, skip straight to endcard
                log.info("InMobi: store popup already gone, proceeding to endcard")
                break
        else:
            log.warning("InMobi: store popup never appeared — tapping top-right fallback")
            jclick(d, int(sw * 0.92), int(sh * 0.06))
            sleep(2)
            return "dismissed"

        if d(resourceId="android-store-view-close").exists(timeout=0.5):
            sleep(random.uniform(0.5, 1.0))
            try:
                cx, cy = tap_element_center(d, d(resourceId="android-store-view-close"))
                log.info(f"Tapped android-store-view-close at ({cx}, {cy})")
            except Exception:
                # top-left: bounds [42,346][85,390] on 720x1600 → ~sw*0.088, sh*0.230
                jclick(d, int(sw * 0.088), int(sh * 0.230))
                log.info("Tapped android-store-view-close (fallback coords)")
            sleep(random.uniform(1.0, 1.5))

        if manager.app_visible(d):
            return "dismissed"

        # Phase 2: defaultEndCardContainer with ecCloseBtn top-right.
        log.info("InMobi: waiting for endcard close button ...")
        for _ in range(20):
            if manager.app_visible(d):
                return "dismissed"
            if d(resourceId="ecCloseBtn").exists(timeout=1):
                break
            if d(description="Close").exists(timeout=0.3):
                break
        else:
            log.warning("InMobi: endcard close never appeared — tapping top-right")
            jclick(d, int(sw * 0.92), int(sh * 0.06))
            sleep(2)
            _escape_external_app(d, manager.package)
            return "dismissed"

        sleep(random.uniform(0.5, 1.0))
        close = d(resourceId="ecCloseBtn")
        if not close.exists(timeout=0.5):
            close = d(description="Close")
        try:
            cx, cy = tap_element_center(d, close)
            log.info(f"Tapped InMobi endcard close at ({cx}, {cy})")
        except Exception:
            jclick(d, int(sw * 0.92), int(sh * 0.06))
            log.info("Tapped InMobi endcard close (fallback)")

        sleep(2)
        _escape_external_app(d, manager.package)  # Play Store may open after endcard
        return "dismissed"


class AppLovinHandler(AdHandler):
    """Catch-all fallback -- keep last in handler list."""
    name = "AppLovin"

    def detect(self, xml):
        return True  # intentionally broad

    def dismiss(self, d, manager):
        log.info("Type 1 ad (AppLovin)")

        for tick in range(60):
            if d(text="Google Play").exists(timeout=1):
                break
            # Re-check for other networks every 5s
            if tick % 5 == 4:
                xml = d.dump_hierarchy()
                for h in manager.handlers:
                    if h is self:
                        continue
                    if h.detect(xml):
                        log.info(f"Switching to {h.name} mid-wait")
                        return h.dismiss(d, manager)
            # After 35s with no progress, try escape strategies
            if tick == 35:
                log.info("No Google Play after 35s — trying back press")
                d.press("back")
                sleep(2)
                if manager.app_visible(d):
                    return "dismissed"
            # Every 10s, try close/skip buttons (handles native endcard ads)
            if tick >= 10 and tick % 5 == 0:
                sw, sh = d.window_size()
                pos = find_close_button(d)
                if pos:
                    log.info(f"Close button found at {pos} — tapping")
                    jclick(d, *pos)
                    sleep(2)
                    if manager.app_visible(d):
                        return "dismissed"
                # Try top-left skip (>|) for native endcards
                jclick(d, int(sw * 0.07), int(sh * 0.06), jitter=5)
                log.info("Tapped top-left skip (>|)")
                sleep(2)
                if manager.app_visible(d):
                    return "dismissed"
        else:
            log.warning("Google Play never appeared")
            return "timeout"

        log.info("Video done")
        sleep(random.uniform(1, 2))
        d(text="Google Play").click()
        log.info("Tapped Google Play")

        sleep(random.uniform(4, 8))
        _escape_external_app(d, manager.package)

        # Wait for the endcard X to render (takes 1-2s after leaving Play Store)
        sleep(1)
        _escape_external_app(d, manager.package)

        # Endcard: try top-left skip button (>|) first, then close X
        for _ in range(3):
            if manager.app_visible(d):
                return "dismissed"
            # Top-left skip button (>|) — most reliable on AppLovin endcards
            sw, sh = d.window_size()
            jclick(d, int(sw * 0.07), int(sh * 0.06), jitter=5)
            log.info("Tapped top-left skip (>|)")
            sleep(2)
            if manager.app_visible(d):
                return "dismissed"
            # Fallback: try close X (top-right)
            pos = find_close_button(d)
            if pos:
                jclick(d, *pos)
                log.info(f"Tapped X at {pos}")
                sleep(2)
        return "dismissed"


# ---------------------------------------------------------------------------
# Force-close -- last-resort dismissal
# ---------------------------------------------------------------------------

def force_close_ad(d, app_check=None, app_package=None):
    """Aggressively try to dismiss a stuck ad overlay."""
    sw, sh = d.window_size()

    strategies = [
        lambda: d(text="Close", className="android.widget.Button").click_exists(timeout=1),
        lambda: _tap_xml_close(d, sw, sh),
        lambda: _tap_resource_if_exists(d, "skipButton"),
        lambda: _tap_resource_if_exists(d, "base-corner-top-right"),
        lambda: d.press("back"),  # works on WebView landing pages
        lambda: jclick(d, int(sw * 0.92), int(sh * 0.05)),
    ]

    ext_app_count = 0
    for i, strategy in enumerate(strategies):
        if _escape_external_app(d, app_package):
            ext_app_count += 1
        _dismiss_notification_shade(d)
        if app_check and app_check():
            log.info("App back -- stopping force-close")
            return
        if ext_app_count >= 2 and i >= 3:
            log.info("External app loop -- stopping blind taps")
            break
        try:
            strategy()
            log.info(f"Force-close attempt {i + 1}")
        except Exception:
            pass
        sleep(1)
        if _escape_external_app(d, app_package):
            ext_app_count += 1


def _tap_xml_close(d, sw, sh):
    try:
        xml = d.dump_hierarchy()
        pos = find_close_button_in_xml(xml, sw, sh)
        if pos:
            jclick(d, *pos)
    except Exception:
        pass


def _tap_resource_if_exists(d, resource_id):
    el = d(resourceId=resource_id)
    if el.exists:
        b = el.info["bounds"]
        jclick(d, (b["left"] + b["right"]) // 2, (b["top"] + b["bottom"]) // 2)


# ---------------------------------------------------------------------------
# AdManager -- the main entry point
# ---------------------------------------------------------------------------

DEFAULT_HANDLERS = [
    MintegralHandler(),
    LiftoffHandler(),
    UnityHandler(),
    SuperSonicHandler(),
    DigitalTurbineHandler(),
    MolocoHandler(),
    InMobiHandler(),
    NativeVideoHandler(),
    AppLovinHandler(),   # catch-all -- always last
]

DISMISS_TIMEOUT = 65


class AdManager:
    """Detect and dismiss ads for any app.

    Parameters:
        device:       uiautomator2 device object
        package:      host app package name (for external-app detection)
        app_visible:  callable(d) -> bool -- True when the host app is on screen
        handlers:     list of AdHandler instances
    """

    def __init__(self, device, package=None, app_visible=None, handlers=None):
        self.d = device
        self.package = package
        self.app_visible = app_visible or (lambda d: False)
        self.handlers = list(handlers or DEFAULT_HANDLERS)

    def register(self, handler, *, first=False):
        if first:
            self.handlers.insert(0, handler)
        else:
            self.handlers.insert(max(len(self.handlers) - 1, 0), handler)

    def has_ad(self) -> bool:
        return not self.app_visible(self.d)

    def dismiss(self) -> str:
        """Detect and dismiss the current ad. Returns 'dismissed', 'timeout', or 'unknown'."""
        deadline = time.monotonic() + DISMISS_TIMEOUT
        log.info("Ad detected -- identifying ...")

        try:
            xml = self.d.dump_hierarchy()
        except Exception:
            xml = ""

        matched_handler = None
        for handler in self.handlers:
            if handler.detect(xml):
                matched_handler = handler
                break

        if not matched_handler:
            log.warning("No handler matched")
            return "unknown"

        log.info(f"Matched: {matched_handler.name}")
        result = matched_handler.dismiss(self.d, self)

        # Post-dismiss verification
        if result == "timeout" or not self.app_visible(self.d):
            remaining = deadline - time.monotonic()
            if remaining > 5:
                log.info("App not visible after dismiss -- force-closing")
                force_close_ad(
                    self.d,
                    app_check=lambda: self.app_visible(self.d),
                    app_package=self.package,
                )

        _escape_external_app(self.d, self.package)
        _dismiss_notification_shade(self.d)

        if self.app_visible(self.d):
            return "dismissed"

        log.warning("Ad dismiss incomplete")
        return result


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------

def make_manager(device, package, app_visible=None):
    return AdManager(device, package=package, app_visible=app_visible)


def _read_gaid_from_hierarchy(d) -> str | None:
    """Read the current GAID from the Ads Privacy page hierarchy."""
    try:
        xml = d.dump_hierarchy()
        m = re.search(r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})', xml)
        return m.group(1) if m else None
    except Exception:
        return None


def _confirm_adid_reset(d) -> bool:
    """Look for and tap the confirmation button after triggering ad ID reset."""
    for text in ("Confirm", "OK", "CONFIRM", "RESET"):
        if d(text=text).click_exists(timeout=2):
            return True
    return False


def reset_ad_id(d) -> str | None:
    """Reset the Google Advertising ID and force GMS to generate a new one.

    Uses the newer ADS_IDENTITY_SETTINGS intent which has a proper layout
    on Android 16.  Falls back to the legacy ADS_PRIVACY intent with DPAD
    navigation if the new page isn't available.

    Returns the new GAID (or None if reset failed).
    """
    log.info("Resetting advertising ID ...")

    # Prefer the new AdsIdentity page (proper layout, buttons are accessible)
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

    # Fallback: old ADS_PRIVACY page where the button is hidden behind the
    # action bar on Android 16 — use DPAD navigation.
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

    # Force-stop GMS so the cached old GAID is discarded and a new one
    # is generated on next access.  Killing GMS can disrupt the
    # uiautomator2 shell wrapper, so we catch errors here.
    sleep(1)
    try:
        d.shell("am force-stop com.google.android.gms")
    except Exception:
        pass  # command likely succeeded despite connection hiccup
    sleep(3)

    # Re-open the page and scroll down to read the new GAID.
    gaid = None
    try:
        d.shell("am start -a com.google.android.gms.adsidentity.ACTION_ADS_IDENTITY_SETTINGS")
        sleep(3)
        # GAID is below the fold — scroll down to reveal it
        d(scrollable=True).scroll.toEnd()
        sleep(1)
        xml = d.dump_hierarchy()
        m = re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', xml)
        if m:
            gaid = m.group(0)
        d.press("back")
    except Exception:
        pass

    log.info("Advertising ID reset complete. New GAID: %s", gaid)
    return gaid
