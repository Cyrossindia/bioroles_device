app_name = "bioroles_device"
app_title = "Bioroles Device"
app_publisher = "Your Company"
app_description = "Bridge integration for bioroles-OEM WEBSOCKET+JSON biometric/access terminals"
app_email = "you@example.com"
app_license = "MIT"



# Register the client-side form script for Bio Device.
doctype_js = {
    "Bio Device": "public/js/bio_device.js",
    "Bio Device User": "public/js/bio_device_user.js",
}

# =============================================================================
# hooks.py additions for PHASES 1-3
# =============================================================================
# Append this to bioroles_device/hooks.py so the Bio Device Log before_insert
# hook fires to apply the device's In/Out direction override.
# =============================================================================

doc_events = {
    "Bio Device Log": {
        "before_insert": "bioroles_device.api.apply_access_direction"
    }
}

