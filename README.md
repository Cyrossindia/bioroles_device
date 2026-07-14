# bioroles_device — implementation package

Everything needed to connect your bioroles-OEM biometric/access terminal to `cyross1.frappe.cloud`
without the vendor's Flask+MySQL reference server.

```
bioroles_device/       ← the Frappe app: push this folder's CONTENTS to your GitHub repo root
pyproject.toml         ← goes at repo root next to bioroles_device/
websocket_bridge.py    ← runs on your separate Ubuntu server, not inside Frappe Cloud
ubuntu_setup.sh        ← deploys websocket_bridge.py as a systemd service on that Ubuntu server
docs/protocol.md       ← full device WEBSOCKET+JSON command reference (for when you extend the app)
docs/doctypes.md       ← schema notes for DocTypes beyond the four already built
```

## Why two separate deployments

The device speaks raw WebSocket (RFC6455) directly, not HTTPS and not Frappe's Socket.IO layer —
so there are two independent pieces:

1. **`bioroles_device` app** → installed on `cyross1`, holds the DocTypes and the API endpoints the
   bridge calls.
2. **`websocket_bridge.py`** → a small always-on process on your Ubuntu server that terminates the
   device's raw socket and relays parsed messages to `cyross1` over normal HTTPS.

They talk to each other only over `https://cyross1.frappe.cloud/api/method/bioroles_device.api.*`
with an API key/secret — no other coupling.

## Step 1 — Push the app to GitHub

```bash
git clone https://github.com/<org>/bioroles_Device.git
cd bioroles_Device
cp -r /path/to/this/bioroles_device_deploy/bioroles_device .
cp /path/to/this/bioroles_device_deploy/pyproject.toml .
git add .
git commit -m "Add bioroles_device Frappe app"
git push
```

## Step 2 — Install it on cyross1

Frappe Cloud dashboard → your Bench Group → **Apps → Add App from GitHub** → this repo, branch
`main` → **Deploy**. Once deployed: **Sites → cyross1 → Apps → Install App → bioroles_device**.

## Step 3 — Create the bridge's API key

Desk on `cyross1` → **User** → new service user (e.g. `bridge@cyross1.local`) → give it
`System Manager` for now → open the user → **API Access** → **Generate Keys** → copy the API Key
and API Secret (secret is shown once).

## Step 4 — Configure and deploy the bridge

Edit `websocket_bridge.py`, fill in near the top:

```python
FRAPPE_BASE_URL = "https://cyross1.frappe.cloud/api/method/bioroles_device.api"
FRAPPE_API_KEY = "..."
FRAPPE_API_SECRET = "..."
```

Then on your Ubuntu server:

```bash
sudo bash ubuntu_setup.sh /path/to/websocket_bridge.py
journalctl -u bio-device-bridge -f
```

## Step 5 — Point the device at the bridge

On the device menu: `Comm set → server → server ip` = your Ubuntu server's public IP,
`serPortNO` = 7788.

## Step 6 — Verify

Watch `journalctl -u bio-device-bridge -f` while the device boots/reconnects — you should see the
`reg` message land, and a new **Bio Device** record appear in Desk on `cyross1` with `sn` populated.
Enroll a fingerprint on the device and check for a matching **Bio Device User** + **Bio Device Log**
entry once it punches.

## What's already wired vs. what's a TODO

Already working end-to-end: device registration (`reg`), attendance/access log ingestion
(`sendlog`), keypad-enrolled user sync (`senduser`), and a `Bio Device Command Queue` +
`pending_commands` mechanism for pushing server-initiated commands (an `open_door` example method
is included).

Left as TODOs in `bioroles_device/api.py`, clearly marked: QR-code access matching logic
(`verify_qrcode` currently always denies), and saving punch images as real Frappe File attachments
rather than discarding them. Lock/schedule/holiday/questionnaire DocTypes aren't scaffolded yet —
`docs/doctypes.md` has the schema for those when you're ready to add them, following the same
pattern as `Bio Device Log`.
