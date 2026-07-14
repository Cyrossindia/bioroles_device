"""
WebSocket bridge skeleton: terminates raw RFC6455 connections from bioroles-OEM biometric/access
terminals and relays parsed protocol messages to Frappe over HTTPS. Runs as its own standalone
process (any small VPS with a public IP the devices can reach) -- deliberately NOT colocated inside
a Frappe Cloud-managed bench, since customer access there is scoped inside the bench container, not
the raw host. See SKILL.md "Architecture" for the full reasoning.

Not production-ready as-is: no TLS, no auth on the device-facing socket (the protocol doesn't define
any), no persistence of the outbound command queue across restarts. Fill in TODOs before deploying.

Install: pip install websockets httpx
Run:     python websocket_bridge.py
"""

import asyncio
import json
import logging

import httpx
import websockets

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bridge")

# --- Configuration -----------------------------------------------------------------------------
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 7788
FRAPPE_BASE_URL = "https://yoursite.frappe.cloud/api/method/bioroles_device.api"
FRAPPE_API_KEY = "REPLACE_ME"
FRAPPE_API_SECRET = "REPLACE_ME"
FRAPPE_HEADERS = {"Authorization": f"token {FRAPPE_API_KEY}:{FRAPPE_API_SECRET}"}

# --- Connection registry: sn -> websocket, so Frappe can address a specific device -------------
CONNECTED_DEVICES: dict[str, "websockets.WebSocketServerProtocol"] = {}


async def forward_to_frappe(method: str, payload: dict) -> dict:
    """POST a parsed device message to a whitelisted Frappe method; return its `message` payload."""
    url = f"{FRAPPE_BASE_URL}.{method}"
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, json=payload, headers=FRAPPE_HEADERS)
        resp.raise_for_status()
        return resp.json().get("message", {})


async def poll_outbound_queue(sn: str) -> list[dict]:
    """
    Ask Frappe if there are any queued server->terminal commands for this device
    (e.g. an admin clicked "sync users" or "unlock door" in the Desk UI).
    Expected to return a list of raw {"cmd": ..., ...} dicts ready to send as-is.
    """
    try:
        return await forward_to_frappe("pending_commands", {"sn": sn}) or []
    except Exception:
        log.exception("Failed to poll outbound queue for %s", sn)
        return []


async def handle_terminal(ws: "websockets.WebSocketServerProtocol"):
    sn = None
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log.warning("Non-JSON frame from %s: %r", ws.remote_address, raw)
                continue

            cmd = msg.get("cmd")
            sn = msg.get("sn", sn)
            if sn:
                CONNECTED_DEVICES[sn] = ws

            if cmd == "reg":
                resp = await forward_to_frappe("register", msg)
                await ws.send(json.dumps({
                    "ret": "reg",
                    "result": True,
                    "cloudtime": resp.get("cloudtime"),
                    "nosenduser": resp.get("nosenduser", True),
                }))

            elif cmd == "sendlog":
                resp = await forward_to_frappe("ingest_logs", msg)
                await ws.send(json.dumps({
                    "ret": "sendlog",
                    "result": True,
                    "count": msg.get("count"),
                    "logindex": msg.get("logindex"),
                    "cloudtime": resp.get("cloudtime"),
                    "access": resp.get("access", 1),
                    "message": resp.get("message", ""),
                }))

            elif cmd == "senduser":
                resp = await forward_to_frappe("ingest_user", msg)
                await ws.send(json.dumps({
                    "ret": "senduser",
                    "result": True,
                    "cloudtime": resp.get("cloudtime"),
                }))

            elif cmd == "sendqrcode":
                resp = await forward_to_frappe("verify_qrcode", msg)
                await ws.send(json.dumps({"ret": "sendqrcode", "result": True, **resp}))

            elif cmd and cmd.startswith("ret_ignore"):
                pass  # placeholder for reply-only messages you don't need to act on

            else:
                # This is a `ret` reply to a server-initiated command we sent earlier
                # (getuserlist, setuserinfo, opendoor, setdevlock, ...). Forward it verbatim
                # so Frappe-side logic (pagination loop, confirmation, etc.) can process it.
                if msg.get("ret"):
                    await forward_to_frappe("handle_terminal_reply", msg)

            # After handling this message, see if Frappe has anything queued to push down.
            if sn:
                for queued_cmd in await poll_outbound_queue(sn):
                    await ws.send(json.dumps(queued_cmd))

    except websockets.exceptions.ConnectionClosed:
        log.info("Device %s disconnected", sn)
    finally:
        if sn and CONNECTED_DEVICES.get(sn) is ws:
            del CONNECTED_DEVICES[sn]
            # TODO: notify Frappe this device went offline (last_seen / status update)


async def main():
    async with websockets.serve(handle_terminal, LISTEN_HOST, LISTEN_PORT, max_size=2**22):
        log.info("Bridge listening on %s:%s", LISTEN_HOST, LISTEN_PORT)
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())
