"""Universal Android ad-dismissal library.

Reactively detects and dismisses interstitial and rewarded video ads across
ad networks (Mintegral, Liftoff, Unity, SuperSonic, Digital Turbine, Moloco,
InMobi, AppLovin, etc.) using single-dump XML inspection and screen-relative
heuristics.
"""

from .handlers import (
    AdManager,
    AdHandler,
    reset_ad_id,
    sleep,
    jclick,
    tap_element_center,
    find_known_button_in_xml,
    find_close_button,
    find_close_button_in_xml,
)

__version__ = "0.2.0"
__all__ = [
    "AdManager",
    "AdHandler",
    "reset_ad_id",
    "sleep",
    "jclick",
    "tap_element_center",
    "find_known_button_in_xml",
    "find_close_button",
    "find_close_button_in_xml",
]
