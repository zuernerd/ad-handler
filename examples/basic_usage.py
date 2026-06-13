#!/usr/bin/env python3
"""Basic usage example of ad-handler library."""

import uiautomator2 as u2
from ad_handler import AdManager
import logging

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Connect to device
device = u2.connect()

# Define app visibility check
def is_app_visible(d):
    """Check if your app is on screen (customize as needed)."""
    return d(resourceId="com.example.myapp:id/main_activity").exists(timeout=0.5)

# Create ad manager
mgr = AdManager(
    device,
    package="com.example.myapp",
    app_visible=is_app_visible
)

# Main loop: check and dismiss ads
def run():
    for i in range(100):  # Check up to 100 times
        if mgr.has_ad():
            print(f"\n[{i}] Ad detected!")
            result = mgr.dismiss()
            print(f"[{i}] Dismissal result: {result}")
            
            if result == "dismissed":
                print(f"[{i}] Ad dismissed successfully")
            elif result == "timeout":
                print(f"[{i}] Ad dismissal timed out")
            else:
                print(f"[{i}] Unknown ad network")
        else:
            print(f"[{i}] App visible, no ad")
        
        # Wait before next check
        from ad_handler import sleep
        sleep(5)

if __name__ == "__main__":
    run()
