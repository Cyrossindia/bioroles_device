app_name = "bioroles_device"
app_title = "Bioroles Device"
app_publisher = "Your Company"
app_description = "Bridge integration for bioroles-OEM WEBSOCKET+JSON biometric/access terminals"
app_email = "you@example.com"
app_license = "MIT"

# Custom Fields shipped via fixtures/custom_field.json get automatically imported
# on `bench migrate` (which Frappe Cloud runs after every deploy). This is how we
# extend the Bio Device DocType with device-settings / access-config / public-message
# fields without needing to modify the standard DocType schema (which Frappe Cloud
# blocks anyway).
fixtures = [
    {
        "dt": "Custom Field",
        "filters": [["name", "like", "Bio Device-%"]],
    }
]

# Register the client-side form script for Bio Device.
doctype_js = {
    "Bio Device": "public/js/bio_device.js",
}
