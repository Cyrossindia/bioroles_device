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
# Whitelisted "action" methods -- called from the Bio Device Desk form's action buttons.
# Each one queues a command into Bio Device Command Queue; the bridge picks it up on the next
# poll (which happens right after any device message, so within seconds of the device's next
# heartbeat / punch / etc). Returns the queued row's name so the UI can toast a confirmation.
#
# Every server-initiated command from the WEBSOCKET+JSON "cloud solution protocol" v2.0 is
# covered here (25 commands, corresponding to §2 items 1-25 and 27-35 in the protocol doc).
# Terminal-initiated commands (reg, sendlog, senduser, sendqrcode) are handled elsewhere in
# this file -- they arrive from the device, not from a button.
# ---------------------------------------------------------------------------------------------

# =============== User management ===============

@frappe.whitelist()
def get_user_list(device: str):
	"""§2.1 Fetch the device's full user list (paged; the device returns up to 40 users per page
	and pagination is driven by 'stn')."""
	return enqueue_command(device, {"cmd": "getuserlist", "stn": True})


@frappe.whitelist()
def get_user_info(device: str, enrollid: int, backupnum: int = 0):
	"""§2.2 Fetch one credential slot for one user. backupnum: 0-9 fingerprint, 10 pwd, 11 card,
	50 photo, 20-27 face, 30-37 palm."""
	return enqueue_command(device, {
		"cmd": "getuserinfo",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def set_user_info(device: str, enrollid: int, name: str, backupnum: int, record, admin: int = 0):
	"""§2.3 Push a credential to the device (download to device). `record` is a template string
	for fingerprint/face/palm/photo, or a numeric string for card/password."""
	return enqueue_command(device, {
		"cmd": "setuserinfo",
		"enrollid": int(enrollid),
		"name": name,
		"backupnum": int(backupnum),
		"admin": int(admin),
		"record": record,
	})


@frappe.whitelist()
def delete_user(device: str, enrollid: int, backupnum: int = 13):
	"""§2.4 Delete a user credential. backupnum: 0-9 = specific fingerprint slot, 10 = password,
	11 = card, 12 = all fingerprints, 13 = everything (default). USE WITH CARE."""
	return enqueue_command(device, {
		"cmd": "deleteuser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def get_user_name(device: str, enrollid: int):
	"""§2.5 Read just the display name of one user."""
	return enqueue_command(device, {
		"cmd": "getusername",
		"enrollid": int(enrollid),
	})


@frappe.whitelist()
def set_user_name(device: str, records_json: str):
	"""§2.6 Batched rename. `records_json` = JSON list of {enrollid, name}, up to 50 entries.
	Example: '[{"enrollid":1,"name":"Alice"},{"enrollid":2,"name":"Bob"}]'"""
	try:
		records = json.loads(records_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(records, list):
		frappe.throw("records_json must be a JSON list")
	return enqueue_command(device, {
		"cmd": "setusername",
		"count": len(records),
		"record": records,
	})


@frappe.whitelist()
def enable_user(device: str, enrollid: int, enabled: int = 1):
	"""§2.7 / §2.8 Enable (1) or disable (0) a user without deleting them."""
	return enqueue_command(device, {
		"cmd": "enableuser",
		"enrollid": int(enrollid),
		"enflag": int(enabled),
	})


@frappe.whitelist()
def clean_users(device: str):
	"""§2.9 Delete ALL users stored on the device. USE WITH CARE."""
	return enqueue_command(device, {"cmd": "cleanuser"})


# =============== Log management ===============

@frappe.whitelist()
def get_new_logs(device: str):
	"""§2.10 Pull unsynced logs only (paged, up to 1000/page)."""
	return enqueue_command(device, {"cmd": "getnewlog", "stn": True})


@frappe.whitelist()
def get_all_logs(device: str, from_date: str = None, to_date: str = None):
	"""§2.11 Pull all logs in an optional YYYY-MM-DD date range (paged)."""
	cmd = {"cmd": "getalllog", "stn": True}
	if from_date:
		cmd["from"] = from_date
	if to_date:
		cmd["to"] = to_date
	return enqueue_command(device, cmd)


@frappe.whitelist()
def clean_logs(device: str):
	"""§2.12 Delete ALL logs stored on the device."""
	return enqueue_command(device, {"cmd": "cleanlog"})


# =============== System-level ===============

@frappe.whitelist()
def init_system(device: str):
	"""§2.13 Wipe ALL users AND ALL logs on the device (settings preserved). USE WITH CARE."""
	return enqueue_command(device, {"cmd": "initsys"})


@frappe.whitelist()
def reboot_device(device: str):
	"""§2.14 Immediate reboot. Device sends no reply -- it just reboots."""
	return enqueue_command(device, {"cmd": "reboot"})


@frappe.whitelist()
def clean_admins(device: str):
	"""§2.15 Demote all administrators on the device to normal users."""
	return enqueue_command(device, {"cmd": "cleanadmin"})


@frappe.whitelist()
def sync_time(device: str):
	"""§2.16 (settime) Push server time to the device."""
	return enqueue_command(device, {
		"cmd": "settime",
		"cloudtime": frappe.utils.now(),
	})


@frappe.whitelist()
def set_device_info(device: str, settings_json: str):
	"""§2.17 Update device-wide settings (deviceid, language, volume, screensaver, verifymode,
	sleep, userfpnum, loghint, reverifytime). Pass any subset as JSON, e.g.
	'{"volume": 8, "verifymode": 0, "userfpnum": 3}'. See docs/protocol.md §14 for all fields."""
	try:
		settings = json.loads(settings_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(settings, dict):
		frappe.throw("settings_json must be a JSON object")
	return enqueue_command(device, {"cmd": "setdevinfo", **settings})


@frappe.whitelist()
def get_device_info(device: str):
	"""§2.18 Read back all device-wide settings currently in effect."""
	return enqueue_command(device, {"cmd": "getdevinfo"})


# =============== Access control ===============

@frappe.whitelist()
def open_door(device: str, doornum: int = None):
	"""§2.19 Momentary door unlock. `doornum` (1-4) only on multi-door access controllers;
	omit to open all doors."""
	cmd = {"cmd": "opendoor"}
	if doornum:
		cmd["doornum"] = int(doornum)
	return enqueue_command(device, cmd)


@frappe.whitelist()
def set_access_config(device: str, config_json: str):
	"""§2.20 Set access-controller config (open delay, door sensor, alarms, anti-passback,
	interlock, multi-open, Wiegand, dayzone/weekzone/lockgroup schedules). Pass any subset as
	JSON. See docs/protocol.md §16 -- there's a lot; example minimal:
	'{"opendelay": 5, "doorsensor": 1}'"""
	try:
		config = json.loads(config_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(config, dict):
		frappe.throw("config_json must be a JSON object")
	return enqueue_command(device, {"cmd": "setdevlock", **config})


@frappe.whitelist()
def get_access_config(device: str):
	"""§2.21 Read back all access-controller config from the device."""
	return enqueue_command(device, {"cmd": "getdevlock"})


@frappe.whitelist()
def get_user_access(device: str, enrollid: int):
	"""§2.22 Get a user's per-door schedule / valid time window."""
	return enqueue_command(device, {
		"cmd": "getuserlock",
		"enrollid": int(enrollid),
	})


@frappe.whitelist()
def set_user_access(device: str, records_json: str):
	"""§2.23 Batched set of per-user access schedules. Example:
	'[{"enrollid": 1, "weekzone": 1, "group": 1, "starttime": "2025-01-01 00:00:00",
	   "endtime": "2099-12-31 23:59:00"}]'"""
	try:
		records = json.loads(records_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(records, list):
		frappe.throw("records_json must be a JSON list")
	return enqueue_command(device, {
		"cmd": "setuserlock",
		"count": len(records),
		"record": records,
	})


@frappe.whitelist()
def delete_user_access(device: str, enrollid: int):
	"""§2.24 Remove one user's access-schedule record from the device."""
	return enqueue_command(device, {
		"cmd": "deleteuserlock",
		"enrollid": int(enrollid),
	})


@frappe.whitelist()
def clean_user_access(device: str):
	"""§2.25 Remove ALL per-user access schedules from the device."""
	return enqueue_command(device, {"cmd": "cleanuserlock"})


@frappe.whitelist()
def get_device_time(device: str):
	"""§2.26 gettime -- read the device's current clock."""
	return enqueue_command(device, {"cmd": "gettime"})


# =============== Questionnaire (on-device event picker) ===============

@frappe.whitelist()
def get_questionnaire(device: str):
	"""§2.29 Read current questionnaire (event-picker) config from the device."""
	return enqueue_command(device, {"cmd": "getquestionnaire", "stn": True})


@frappe.whitelist()
def set_questionnaire(device: str, config_json: str):
	"""§2.30 Configure the on-device event picker (in/out/on-duty/off-duty style prompt).
	Pass full config as JSON -- see docs/protocol.md §18 for the schema."""
	try:
		config = json.loads(config_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(config, dict):
		frappe.throw("config_json must be a JSON object")
	return enqueue_command(device, {"cmd": "setquestionnaire", **config})


# =============== Holidays ===============

@frappe.whitelist()
def get_holidays(device: str):
	"""§2.31 Read all holiday entries configured on the device (up to 30)."""
	return enqueue_command(device, {"cmd": "getholiday", "stn": True})


@frappe.whitelist()
def set_holidays(device: str, holidays_json: str):
	"""§2.32 Set holiday entries (up to 30). Example:
	'[{"name": "New Year", "startday": "01-01", "endday": "01-01", "shift": 0, "dayzone": 0}]'"""
	try:
		holidays = json.loads(holidays_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(holidays, list):
		frappe.throw("holidays_json must be a JSON list")
	return enqueue_command(device, {"cmd": "setholiday", "holidays": holidays})


# =============== User info blob / public message ===============

@frappe.whitelist()
def set_user_profile(device: str, enrollid: int, profile: str):
	"""§2.33 Attach a free-text note (<=200 bytes) to a user (enrollid > 0) or set the device's
	public greeting (enrollid = 0)."""
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": int(enrollid),
		"profile": profile,
	})


@frappe.whitelist()
def get_user_profile(device: str, enrollid: int):
	"""§2.34 Read a user's free-text note (enrollid > 0) or the device's public greeting (0)."""
	return enqueue_command(device, {
		"cmd": "getuserprofile",
		"enrollid": int(enrollid),
	})


# =============== Remote enrollment ===============

@frappe.whitelist()
def remote_enroll_user(device: str, enrollid: int, name: str, backupnum: int = 0, admin: int = 0):
	"""§2.35 Trigger the device to prompt for a new credential capture. flag=10 means the device
	prompts the person standing in front of it to capture the credential specified by backupnum
	(fingerprint/card/face/photo/etc), rather than pushing a pre-captured template."""
	return enqueue_command(device, {
		"cmd": "adduser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
		"admin": int(admin),
		"name": name,
		"flag": 10,
	})


# =============== Escape hatch ===============

@frappe.whitelist()
def send_custom_command(device: str, cmd_json: str):
	"""Queue an arbitrary command JSON string as-is. For any edge case the specific methods above
	don't cover -- pass the full JSON payload (e.g. '{"cmd": "setdevinfo", "volume": 8}')."""
	try:
		cmd = json.loads(cmd_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(cmd, dict) or "cmd" not in cmd:
		frappe.throw("Payload must be a JSON object with a 'cmd' field")
	return enqueue_command(device, cmd)
