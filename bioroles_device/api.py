"""
Whitelisted endpoints called by the standalone WebSocket bridge (scripts/websocket_bridge.py in the
skill). Each method takes the raw, already-JSON-decoded device message as the request body and
returns whatever the bridge needs to build its `ret` reply to the device.

Auth: the bridge authenticates with a Frappe API key/secret (Authorization: token <key>:<secret>),
NOT a session cookie -- these are allow_guest=True and rely on the token header instead. If you'd
rather require the token strictly, drop allow_guest and always send the Authorization header from
the bridge (recommended for production; allow_guest is left here so the skeleton works before you've
wired auth end-to-end).

Deploy note (Frappe Cloud): this file lives in a custom app pushed via a GitHub repo, added to your
bench group and installed on your site through the Frappe Cloud dashboard -- same as any other custom
app. Nothing here is Frappe-Cloud-specific.
"""

import json

import frappe

from bioroles_device.bioroles_device.doctype.bio_device_user.bio_device_user import get_or_create as get_or_create_user
from bioroles_device.bioroles_device.doctype.bio_device_command_queue.bio_device_command_queue import enqueue_command


BACKUPNUM_TYPE = {
	**{i: "Fingerprint" for i in range(0, 10)},
	10: "Password",
	11: "Card",
	**{i: "Face" for i in range(20, 28)},
	**{i: "Palm" for i in range(30, 38)},
	50: "Photo",
}

MODE_MAP = {0: "0 - Fingerprint", 1: "1 - Card", 2: "2 - Password"}
INOUT_MAP = {0: "0 - In", 1: "1 - Out"}


def _payload(**kwargs) -> dict:
	"""Return a merged dict of everything the caller passed us, tolerant of both JSON bodies and
	form/query-string params. Frappe passes whitelisted-function kwargs from either source into
	kwargs already; this also folds in a raw JSON body if the caller sent one that way.

	The bridge wraps the device payload inside a 'data' key to avoid Frappe interpreting a
	top-level 'cmd' field as an RPC command name -- so we unwrap it here transparently. Callers
	that don't wrap (e.g. a direct query-param or form-data call, or a JSON body without the
	wrapper) still work unchanged."""
	data = dict(kwargs) if kwargs else {}
	try:
		body = frappe.request.get_json(silent=True) or {}
	except Exception:
		body = {}
	if isinstance(body, dict):
		# Unwrap the bridge's {"data": {...}} envelope if present.
		if list(body.keys()) == ["data"] and isinstance(body["data"], dict):
			body = body["data"]
		# Body wins where both are present -- devices send full JSON via the bridge.
		data.update(body)
	# 'data' may also arrive as a form-encoded kwarg from Frappe's argument coercion.
	if isinstance(data.get("data"), dict) and len(data) == 1:
		data = data["data"]
	return data


def _get_or_create_device(sn: str, devinfo: dict = None) -> "frappe.model.document.Document":
	if frappe.db.exists("Bio Device", sn):
		doc = frappe.get_doc("Bio Device", sn)
	else:
		doc = frappe.new_doc("Bio Device")
		doc.sn = sn

	devinfo = devinfo or {}
	for field in ("modelname", "usersize", "fpsize", "cardsize", "pwdsize", "logsize",
	              "useduser", "usedfp", "usedcard", "usedpwd", "usedlog", "usednewlog",
	              "fpalgo", "firmware", "mac"):
		if field in devinfo:
			target = "model_name" if field == "modelname" else field
			doc.set(target, devinfo[field])

	if "cpusn" in devinfo:
		doc.cpusn = devinfo["cpusn"]

	doc.status = "Online"
	doc.last_seen = frappe.utils.now()

	if doc.is_new():
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return doc


# ---------------------------------------------------------------------------------------------
# Terminal-initiated messages (device sends `cmd`, bridge forwards here, we reply what it needs)
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def register(**kwargs):
	"""Handles a device `reg` message. See references/protocol.md #1."""
	data = _payload(**kwargs)
	sn = data["sn"]
	device = _get_or_create_device(sn, {**data.get("devinfo", {}), "cpusn": data.get("cpusn")})

	frappe.db.commit()
	frappe.publish_realtime("bio_device_registered", {"sn": sn}, user=None)

	return {
		"cloudtime": frappe.utils.now(),
		# True = don't want the device auto-pushing senduser on local enrollment; we'll pull via
		# getuserlist instead. Flip to False if you'd rather have the device push proactively.
		"nosenduser": device.no_send_user if device.no_send_user is not None else True,
	}


@frappe.whitelist(allow_guest=True)
def ingest_logs(**kwargs):
	"""Handles a device `sendlog` message. See references/protocol.md #2."""
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)  # bump last_seen even if reg hasn't happened this session

	logindex = data.get("logindex")
	inserted = 0
	for rec in data.get("record", []):
		enrollid = rec.get("enrollid", 0)

		# Dedup: same device + logindex + enrollid + time already recorded -> skip.
		# (logindex is a batch-level counter in the protocol, not strictly per-record, so we
		# combine it with enrollid/time for a safer per-record key. Tighten this if your device
		# firmware guarantees stronger per-record identifiers.)
		if frappe.db.exists("Bio Device Log", {
			"device": sn, "logindex": logindex, "enrollid": enrollid, "event_time": rec.get("time"),
		}):
			continue

		bio_user = None
		if enrollid:
			bio_user = frappe.db.get_value("Bio Device User", {"device": sn, "enrollid": enrollid}, "name")

		log = frappe.new_doc("Bio Device Log")
		log.device = sn
		log.logindex = logindex
		log.enrollid = enrollid
		log.bio_device_user = bio_user
		log.event_time = rec.get("time")
		log.mode = MODE_MAP.get(rec.get("mode"))
		log.inout = INOUT_MAP.get(rec.get("inout"))
		log.event_code = rec.get("event")
		log.verifymode = rec.get("verifymode")
		log.temp = rec.get("temp")
		# `image` (base64) would be saved as a File + attached here; omitted from the skeleton to
		# avoid silently writing large base64 blobs into the DB row -- see docx/pdf-style file
		# attach pattern in Frappe docs (frappe.get_doc({"doctype": "File", ...})) when you wire this.
		log.insert(ignore_permissions=True)
		inserted += 1

	frappe.db.commit()
	if inserted:
		frappe.publish_realtime("bio_device_log", {"sn": sn, "count": inserted}, user=None)

	return {
		"cloudtime": frappe.utils.now(),
		"access": 1,  # TODO: real access-control decision if you're gating the door on this reply
		"message": "",
	}


@frappe.whitelist(allow_guest=True)
def ingest_user(**kwargs):
	"""Handles a device `senduser` message (keypad-enrolled credential push). See protocol.md #3."""
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)

	enrollid = data["enrollid"]
	backupnum = data["backupnum"]
	user = get_or_create_user(sn, enrollid, user_name=data.get("name"), admin=data.get("admin", 0))

	cred_type = BACKUPNUM_TYPE.get(backupnum, "Fingerprint")
	record = data.get("record")

	# Upsert this credential slot within the child table rather than always appending.
	existing_row = next((r for r in user.credentials if r.backupnum == backupnum), None)
	if existing_row:
		row = existing_row
	else:
		row = user.append("credentials", {})
		row.backupnum = backupnum
	row.credential_type = cred_type
	if cred_type in ("Card", "Password"):
		row.record_text = record
	else:
		row.record_blob = record

	user.save(ignore_permissions=True)
	frappe.db.commit()

	return {"cloudtime": frappe.utils.now()}


@frappe.whitelist(allow_guest=True)
def verify_qrcode(**kwargs):
	"""Handles a device `sendqrcode` message. See protocol.md #4.

	TODO: wire real QR -> user/access matching logic for your use case (e.g. a QR value that
	encodes a visitor pass, or a pre-registered enrollid). This skeleton always denies and logs
	nothing beyond the realtime event, since there's no defined matching rule yet.
	"""
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)

	frappe.publish_realtime("bio_device_qrcode", {"sn": sn, "record": data.get("record")}, user=None)

	return {
		"sn": sn,
		"access": 0,
		"enrollid": 0,
		"username": "",
		"message": "not configured",
		"voice": "",
	}


@frappe.whitelist(allow_guest=True)
def handle_terminal_reply(**kwargs):
	"""Catch-all for `ret` replies to server-initiated commands the bridge doesn't otherwise need
	to act on immediately (getuserlist pages, setuserinfo/opendoor/setdevlock acks, etc.). Matches
	them back to a Bio Device Command Queue row where possible."""
	data = _payload(**kwargs)
	ret = data.get("ret")
	sn = data.get("sn")

	pending = frappe.get_all(
		"Bio Device Command Queue",
		filters={"device": sn, "status": "Sent"},
		fields=["name", "cmd_json"],
		order_by="creation asc",
	)
	for row in pending:
		try:
			cmd = json.loads(row.cmd_json)
		except (TypeError, ValueError):
			continue
		if cmd.get("cmd") == ret:
			frappe.db.set_value("Bio Device Command Queue", row.name, {
				"status": "Acked",
				"reply_json": json.dumps(data),
			})
			break

	frappe.db.commit()
	return {"ok": True}


# ---------------------------------------------------------------------------------------------
# Outbound queue -- the bridge polls this after handling each inbound message
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def pending_commands(sn=None, **kwargs):
	"""Returns queued server->terminal commands for a given `sn` and marks them Sent."""
	if not sn:
		data = _payload(**kwargs)
		sn = data.get("sn")
	if not sn:
		frappe.throw("sn is required")

	rows = frappe.get_all(
		"Bio Device Command Queue",
		filters={"device": sn, "status": "Pending"},
		fields=["name", "cmd_json"],
		order_by="creation asc",
		limit_page_length=20,
	)
	commands = []
	for row in rows:
		try:
			commands.append(json.loads(row.cmd_json))
		except (TypeError, ValueError):
			continue
		frappe.db.set_value("Bio Device Command Queue", row.name, {
			"status": "Sent", "sent_at": frappe.utils.now(),
		})

	frappe.db.commit()
	return commands


# ---------------------------------------------------------------------------------------------
# Example: how application code (a Desk button, a scheduled job) queues an outbound command
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def open_door(device: str, doornum: int = None):
	"""Example whitelisted method a Desk button could call: 'Open Door' on a Bio Device form."""
	cmd = {"cmd": "opendoor"}
	if doornum:
		cmd["doornum"] = int(doornum)
	return enqueue_command(device, cmd)
