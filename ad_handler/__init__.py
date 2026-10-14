"""Universal Android ad-dismissal library.

A strategy-based library for detecting and dismissing ads across multiple
ad networks (Mintegral, Liftoff, Unity, SuperSonic, Digital Turbine, etc.)
on Android apps using uiautomator2.

Basic usage:
    from ad_handler import AdManager
    
    mgr = AdManager(
        device,
        package="com.myapp",
        app_visible=lambda d: d(resourceId="...").exists()
    )
    if mgr.has_ad():
        result = mgr.dismiss()  # returns 'dismissed', 'timeout', 'unknown'
"""

from .handlers import (
    AdManager,
    AdHandler,
    make_manager,
    reset_ad_id,
    # Handlers
    MintegralHandler,
    LiftoffHandler,
    UnityHandler,
    SuperSonicHandler,
    DigitalTurbineHandler,
    MolocoHandler,
    InMobiHandler,
    NativeVideoHandler,
    AppLovinHandler,
    # Utilities
    sleep,
    wait_for,
    jclick,
    tap_element_center,
    find_close_button,
    find_close_button_in_xml,
    force_close_ad,
)

__version__ = "0.1.0"
__all__ = [
    "AdManager",
    "AdHandler",
    "make_manager",
    "reset_ad_id",
    "MintegralHandler",
    "LiftoffHandler",
    "UnityHandler",
    "SuperSonicHandler",
    "DigitalTurbineHandler",
    "MolocoHandler",
    "InMobiHandler",
    "NativeVideoHandler",
    "AppLovinHandler",
    "sleep",
    "wait_for",
    "jclick",
    "tap_element_center",
    "find_close_button",
    "find_close_button_in_xml",
    "force_close_ad",
]
