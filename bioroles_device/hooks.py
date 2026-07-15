app_name = "bioroles_device"
app_title = "Bioroles Device"
app_publisher = "Your Company"
app_description = "Bridge integration for bioroles-OEM WEBSOCKET+JSON biometric/access terminals"
app_email = "you@example.com"
app_license = "MIT"

# Nothing else is required for this app to work: it exposes whitelisted methods under
# bioroles_device/api.py (reachable at /api/method/bioroles_device.api.<method>) and a handful of
# DocTypes. No scheduler events, no doc_events, no fixtures needed for the base skeleton.


# Register the client-side form script for Bio Device.
doctype_js = {
	"Bio Device": "bioroles_device/doctype/bio_device/bio_device.js",
}