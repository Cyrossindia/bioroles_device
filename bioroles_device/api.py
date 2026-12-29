"""
Whitelisted endpoints for the WEBSOCKET+JSON bridge <-> Frappe integration.

Structure:
  1. Terminal-initiated handlers (reg, sendlog, senduser, sendqrcode) - bridge calls when the
     device speaks first.
  2. Reply dispatcher (handle_terminal_reply) - bridge calls when a `ret` message arrives
     for a command we sent. Parses each ret type and writes into typed Custom Fields on
     the Bio Device record.
  3. Sync / Push action methods called from bio_device.js.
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

VERIFY_MODE_OPTS = {
	0: "0 - Card OR Fingerprint OR Password",
	1: "1 - Card AND Fingerprint",
	2: "2 - Password AND Fingerprint",
	3: "3 - Card AND Fingerprint AND Password",
	4: "4 - Card AND Password",
}
DOOR_SENSOR_OPTS = {0: "0 - Disabled", 1: "1 - Normally Closed", 2: "2 - Normally Open"}
THREAT_OPTS = {0: "0 - Disabled", 1: "1 - Open Door + Alarm", 2: "2 - Alarm Only", 3: "3 - Open Door Only"}
INPUT_ALARM_OPTS = {0: "0 - Disabled", 1: "1 - Alarm 1", 2: "2 - Alarm 2"}
ANTPASS_OPTS = {0: "0 - Disabled", 1: "1 - Host Inside", 2: "2 - Host Outside"}
WG_FORMAT_OPTS = {0: "0 - 26-bit", 1: "1 - 34-bit"}
WG_OUTPUT_OPTS = {0: "0 - Enroll ID", 1: "1 - 1+Enroll ID", 2: "2 - Device ID + Enroll ID"}


# ---------------------------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------------------------

def _payload(**kwargs) -> dict:
	"""Merge kwargs + JSON body, unwrapping bridge's {"data": {...}} envelope."""
	data = dict(kwargs) if kwargs else {}
	try:
		body = frappe.request.get_json(silent=True) or {}
	except Exception:
		body = {}
	if isinstance(body, dict):
		if list(body.keys()) == ["data"] and isinstance(body["data"], dict):
			body = body["data"]
		data.update(body)
	if isinstance(data.get("data"), dict) and len(data) == 1:
		data = data["data"]
	return data


def _get_or_create_device(sn: str, devinfo: dict = None):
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


def _notify_form(sn: str, event: str = "bio_device_updated"):
	"""Fire realtime so an open Bio Device form auto-refreshes."""
	frappe.publish_realtime(event, {"sn": sn}, user=None, after_commit=True)


def _select_int(val, opts_map):
	"""Convert '2 - Something' back to 2."""
	if val is None or val == "":
		return None
	if isinstance(val, int):
		return val
	try:
		return int(str(val).split(" - ", 1)[0])
	except Exception:
		return None


# ---------------------------------------------------------------------------------------------
# 1. Terminal-initiated handlers
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def register(**kwargs):
	data = _payload(**kwargs)
	sn = data["sn"]
	device = _get_or_create_device(sn, {**data.get("devinfo", {}), "cpusn": data.get("cpusn")})
	frappe.db.commit()
	_notify_form(sn, "bio_device_registered")
	return {
		"cloudtime": frappe.utils.now(),
		"nosenduser": bool(device.no_send_user) if device.no_send_user is not None else True,
	}


@frappe.whitelist(allow_guest=True)
def ingest_logs(**kwargs):
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)
	logindex = data.get("logindex")
	inserted = 0
	for rec in data.get("record", []):
		enrollid = rec.get("enrollid", 0)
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
		log.insert(ignore_permissions=True)
		inserted += 1
	frappe.db.commit()
	if inserted:
		frappe.publish_realtime("bio_device_log", {"sn": sn, "count": inserted}, user=None)
	return {"cloudtime": frappe.utils.now(), "access": 1, "message": ""}


@frappe.whitelist(allow_guest=True)
def ingest_user(**kwargs):
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)
	enrollid = data["enrollid"]
	backupnum = data["backupnum"]
	user = get_or_create_user(sn, enrollid, user_name=data.get("name"), admin=data.get("admin", 0))
	cred_type = BACKUPNUM_TYPE.get(backupnum, "Fingerprint")
	record = data.get("record")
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
	data = _payload(**kwargs)
	sn = data["sn"]
	_get_or_create_device(sn)
	frappe.publish_realtime("bio_device_qrcode", {"sn": sn, "record": data.get("record")}, user=None)
	return {"sn": sn, "access": 0, "enrollid": 0, "username": "", "message": "not configured", "voice": ""}


# ---------------------------------------------------------------------------------------------
# 2. Reply dispatcher
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def handle_terminal_reply(**kwargs):
	data = _payload(**kwargs)
	ret = data.get("ret")
	sn = data.get("sn")
	if not sn or not ret:
		return {"ok": False, "reason": "missing sn or ret"}

	# Ack the matching queued command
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
				"status": "Acked", "reply_json": json.dumps(data),
			})
			break

	# Dispatch to parser
	parser = REPLY_PARSERS.get(ret)
	if parser:
		try:
			parser(sn, data)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"handle_terminal_reply parser: {ret}")

	frappe.db.commit()
	_notify_form(sn)
	return {"ok": True}


def _parse_getdevinfo(sn: str, data: dict):
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)
	for src, target in [
		("deviceid", "device_id"), ("language", "language"), ("volume", "volume"),
		("screensaver", "screensaver"), ("userfpnum", "user_fp_num"),
		("loghint", "log_hint"), ("reverifytime", "reverify_time"),
	]:
		if src in data:
			doc.set(target, data[src])
	if "sleep" in data:
		doc.sleep_mode = bool(data["sleep"])
	if "verifymode" in data:
		doc.verify_mode = VERIFY_MODE_OPTS.get(int(data["verifymode"]), doc.verify_mode)
	doc.save(ignore_permissions=True)


def _parse_gettime(sn: str, data: dict):
	t = data.get("time") or data.get("cloudtime")
	if t:
		frappe.db.set_value("Bio Device", sn, "device_time", t)


def _parse_getdevlock(sn: str, data: dict):
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)
	for src, target in [
		("opendelay", "open_delay"), ("alarmdelay", "alarm_delay"),
		("mutiopen", "muti_open"), ("tryalarm", "try_alarm"),
	]:
		if src in data:
			doc.set(target, data[src])
	if "interlock" in data:
		doc.interlock = bool(data["interlock"])
	if "tamper" in data:
		doc.tamper_alarm = bool(data["tamper"])
	if "cardoutput" in data:
		doc.card_output = bool(data["cardoutput"])
	if "doorsensor" in data:
		doc.door_sensor = DOOR_SENSOR_OPTS.get(int(data["doorsensor"]), doc.door_sensor)
	if "threat" in data:
		doc.threat_alarm = THREAT_OPTS.get(int(data["threat"]), doc.threat_alarm)
	if "InputAlarm" in data or "inputalarm" in data:
		v = int(data.get("InputAlarm", data.get("inputalarm", 0)))
		doc.input_alarm = INPUT_ALARM_OPTS.get(v, doc.input_alarm)
	if "antpass" in data:
		doc.antpass = ANTPASS_OPTS.get(int(data["antpass"]), doc.antpass)
	if "wgformat" in data:
		doc.wg_format = WG_FORMAT_OPTS.get(int(data["wgformat"]), doc.wg_format)
	if "wgoutput" in data:
		doc.wg_output = WG_OUTPUT_OPTS.get(int(data["wgoutput"]), doc.wg_output)

	# Raw JSON blobs for schedules (deferred to a future commit to render as grids)
	if "dayzone" in data:
		doc.dayzone_json = json.dumps(data["dayzone"], indent=2)
	if "weekzone" in data:
		doc.weekzone_json = json.dumps(data["weekzone"], indent=2)
	if "lockgroup" in data:
		doc.lockgroup_json = json.dumps(data["lockgroup"], indent=2)

	doc.save(ignore_permissions=True)


def _parse_getuserprofile(sn: str, data: dict):
	if not data.get("result"):
		return
	enrollid = data.get("enrollid")
	record = data.get("record", "")
	if enrollid == 0:
		frappe.db.set_value("Bio Device", sn, "public_message", record)


REPLY_PARSERS = {
	"getdevinfo": _parse_getdevinfo,
	"gettime": _parse_gettime,
	"getdevlock": _parse_getdevlock,
	"getuserprofile": _parse_getuserprofile,
}


# ---------------------------------------------------------------------------------------------
# Outbound queue polling
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def pending_commands(sn=None, **kwargs):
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
# 3. Sync From Device
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def sync_devinfo(device: str):
	return enqueue_command(device, {"cmd": "getdevinfo"})


@frappe.whitelist()
def sync_devlock(device: str):
	return enqueue_command(device, {"cmd": "getdevlock"})


@frappe.whitelist()
def sync_public_message(device: str):
	return enqueue_command(device, {"cmd": "getuserprofile", "enrollid": 0})


@frappe.whitelist()
def sync_device_time(device: str):
	return enqueue_command(device, {"cmd": "gettime"})


# ---------------------------------------------------------------------------------------------
# Push To Device
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def push_devinfo(device: str):
	doc = frappe.get_doc("Bio Device", device)
	cmd = {"cmd": "setdevinfo"}
	for target, field in [
		("deviceid", "device_id"), ("language", "language"), ("volume", "volume"),
		("screensaver", "screensaver"), ("userfpnum", "user_fp_num"),
		("loghint", "log_hint"), ("reverifytime", "reverify_time"),
	]:
		v = doc.get(field)
		if v is not None:
			cmd[target] = v
	cmd["sleep"] = 1 if doc.get("sleep_mode") else 0
	vm = _select_int(doc.get("verify_mode"), VERIFY_MODE_OPTS)
	if vm is not None:
		cmd["verifymode"] = vm
	return enqueue_command(device, cmd)


@frappe.whitelist()
def push_devlock(device: str):
	doc = frappe.get_doc("Bio Device", device)
	cmd = {"cmd": "setdevlock"}
	for target, field in [
		("opendelay", "open_delay"), ("alarmdelay", "alarm_delay"),
		("mutiopen", "muti_open"), ("tryalarm", "try_alarm"),
	]:
		v = doc.get(field)
		if v is not None:
			cmd[target] = v
	cmd["interlock"] = 1 if doc.get("interlock") else 0
	cmd["tamper"] = 1 if doc.get("tamper_alarm") else 0
	cmd["cardoutput"] = 1 if doc.get("card_output") else 0
	for target, field, opts in [
		("doorsensor", "door_sensor", DOOR_SENSOR_OPTS),
		("threat", "threat_alarm", THREAT_OPTS),
		("InputAlarm", "input_alarm", INPUT_ALARM_OPTS),
		("antpass", "antpass", ANTPASS_OPTS),
		("wgformat", "wg_format", WG_FORMAT_OPTS),
		("wgoutput", "wg_output", WG_OUTPUT_OPTS),
	]:
		v = _select_int(doc.get(field), opts)
		if v is not None:
			cmd[target] = v

	# Include raw JSON blobs if present
	for src_field, target in [("dayzone_json", "dayzone"), ("weekzone_json", "weekzone"), ("lockgroup_json", "lockgroup")]:
		raw = doc.get(src_field)
		if raw:
			try:
				cmd[target] = json.loads(raw)
			except (TypeError, ValueError):
				pass

	return enqueue_command(device, cmd)


@frappe.whitelist()
def push_public_message(device: str):
	doc = frappe.get_doc("Bio Device", device)
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": 0,
		"profile": doc.get("public_message") or "",
	})


@frappe.whitelist()
def push_device_time(device: str):
	return enqueue_command(device, {"cmd": "settime", "cloudtime": frappe.utils.now()})


# ---------------------------------------------------------------------------------------------
# One-off action commands
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def open_door(device: str, doornum: int = None):
	cmd = {"cmd": "opendoor"}
	if doornum:
		cmd["doornum"] = int(doornum)
	return enqueue_command(device, cmd)


@frappe.whitelist()
def reboot_device(device: str):
	return enqueue_command(device, {"cmd": "reboot"})


@frappe.whitelist()
def clean_logs(device: str):
	return enqueue_command(device, {"cmd": "cleanlog"})


@frappe.whitelist()
def clean_users(device: str):
	return enqueue_command(device, {"cmd": "cleanuser"})


@frappe.whitelist()
def clean_admins(device: str):
	return enqueue_command(device, {"cmd": "cleanadmin"})


@frappe.whitelist()
def init_system(device: str):
	return enqueue_command(device, {"cmd": "initsys"})


@frappe.whitelist()
def send_custom_command(device: str, cmd_json: str):
	try:
		cmd = json.loads(cmd_json)
	except (TypeError, ValueError):
		frappe.throw("Invalid JSON")
	if not isinstance(cmd, dict) or "cmd" not in cmd:
		frappe.throw("Payload must be a JSON object with a 'cmd' field")
	return enqueue_command(device, cmd)
# =============================================================================
# BEGIN Commit 2 additions - APPEND to api.py after existing code
# =============================================================================

# ---------------------------------------------------------------------------------------------
# Reply parsers for user-scoped ret types. Each writes back into the Bio Device User record.
# ---------------------------------------------------------------------------------------------

def _find_user(sn: str, enrollid) -> "frappe.model.document.Document | None":
	name = frappe.db.get_value("Bio Device User", {"device": sn, "enrollid": enrollid}, "name")
	if not name:
		return None
	return frappe.get_doc("Bio Device User", name)


def _parse_getusername(sn: str, data: dict):
	if not data.get("result"):
		return
	user = _find_user(sn, data.get("enrollid"))
	if user:
		user.user_name = data.get("name") or user.user_name
		user.save(ignore_permissions=True)
		_notify_user_form(sn, data.get("enrollid"))


def _parse_getuserinfo(sn: str, data: dict):
	if not data.get("result"):
		return
	user = _find_user(sn, data.get("enrollid"))
	if not user:
		return
	backupnum = data.get("backupnum")
	record = data.get("record")
	cred_type = BACKUPNUM_TYPE.get(backupnum, "Fingerprint")
	row = next((r for r in user.credentials if r.backupnum == backupnum), None)
	if not row:
		row = user.append("credentials", {})
		row.backupnum = backupnum
	row.credential_type = cred_type
	if cred_type in ("Card", "Password"):
		row.record_text = record
	else:
		row.record_blob = record
	user.save(ignore_permissions=True)
	_notify_user_form(sn, data.get("enrollid"))


def _parse_getuserlock(sn: str, data: dict):
	if not data.get("result"):
		return
	user = _find_user(sn, data.get("enrollid"))
	if not user:
		return
	# Store the reply payload as-is on the user record (fields are Custom Fields added later
	# via Customize Form: user_weekzone, user_group, user_starttime, user_endtime).
	for src, target in [
		("weekzone", "user_weekzone"), ("group", "user_group"),
		("starttime", "user_starttime"), ("endtime", "user_endtime"),
	]:
		if src in data:
			try:
				user.set(target, data[src])
			except Exception:
				pass
	user.save(ignore_permissions=True)
	_notify_user_form(sn, data.get("enrollid"))


def _parse_getuserprofile_user(sn: str, data: dict):
	"""Same handler covers the public-message case (enrollid=0) AND per-user notes."""
	if not data.get("result"):
		return
	enrollid = data.get("enrollid")
	if enrollid == 0:
		frappe.db.set_value("Bio Device", sn, "public_message", data.get("record", ""))
		return
	user = _find_user(sn, enrollid)
	if user:
		try:
			user.set("user_profile_note", data.get("record", ""))
			user.save(ignore_permissions=True)
			_notify_user_form(sn, enrollid)
		except Exception:
			pass


def _notify_user_form(sn: str, enrollid):
	frappe.publish_realtime(
		"bio_device_user_updated",
		{"device": sn, "enrollid": enrollid},
		user=None, after_commit=True,
	)


# Extend the dispatcher so handle_terminal_reply routes user replies too.
# (This assumes REPLY_PARSERS is defined earlier in the file. Merge the entries below into it.)
REPLY_PARSERS.update({
	"getusername": _parse_getusername,
	"getuserinfo": _parse_getuserinfo,
	"getuserlock": _parse_getuserlock,
	"getuserprofile": _parse_getuserprofile_user,  # overrides earlier one; handles both
})


# ---------------------------------------------------------------------------------------------
# User-scoped whitelisted methods called from bio_device_user.js buttons
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def user_get_name(device: str, enrollid: int):
	return enqueue_command(device, {"cmd": "getusername", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_get_info(device: str, enrollid: int, backupnum: int):
	return enqueue_command(device, {
		"cmd": "getuserinfo",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def user_get_access(device: str, enrollid: int):
	return enqueue_command(device, {"cmd": "getuserlock", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_get_profile(device: str, enrollid: int):
	return enqueue_command(device, {"cmd": "getuserprofile", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_set_name(device: str, enrollid: int, name: str):
	# setusername is batched in the protocol; a single-user rename is just a batch of one.
	return enqueue_command(device, {
		"cmd": "setusername",
		"count": 1,
		"record": [{"enrollid": int(enrollid), "name": name}],
	})


@frappe.whitelist()
def user_set_info(device: str, enrollid: int, backupnum: int, record: str, admin: int = 0, name: str = None):
	user_name = name
	if not user_name:
		user_name = frappe.db.get_value("Bio Device User", {"device": device, "enrollid": enrollid}, "user_name") or ""
	return enqueue_command(device, {
		"cmd": "setuserinfo",
		"enrollid": int(enrollid),
		"name": user_name,
		"backupnum": int(backupnum),
		"admin": int(admin),
		"record": record,
	})


@frappe.whitelist()
def user_set_access(device: str, enrollid: int,
                    weekzone: int, starttime: str, endtime: str,
                    weekzone2: int = None, weekzone3: int = None, weekzone4: int = None,
                    group: int = 0):
	record = {
		"enrollid": int(enrollid),
		"weekzone": int(weekzone),
		"group": int(group),
		"starttime": starttime,
		"endtime": endtime,
	}
	if weekzone2:
		record["weekzone2"] = int(weekzone2)
	if weekzone3:
		record["weekzone3"] = int(weekzone3)
	if weekzone4:
		record["weekzone4"] = int(weekzone4)
	return enqueue_command(device, {
		"cmd": "setuserlock",
		"count": 1,
		"record": [record],
	})


@frappe.whitelist()
def user_set_profile(device: str, enrollid: int, profile: str):
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": int(enrollid),
		"profile": profile,
	})


@frappe.whitelist()
def user_enable(device: str, enrollid: int, enabled: int = 1):
	return enqueue_command(device, {
		"cmd": "enableuser",
		"enrollid": int(enrollid),
		"enflag": int(enabled),
	})


@frappe.whitelist()
def user_delete(device: str, enrollid: int, backupnum: int = 13):
	return enqueue_command(device, {
		"cmd": "deleteuser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def user_delete_access(device: str, enrollid: int):
	return enqueue_command(device, {
		"cmd": "deleteuserlock",
		"enrollid": int(enrollid),
	})


@frappe.whitelist()
def user_remote_enroll(device: str, enrollid: int, backupnum: int, name: str = None, admin: int = 0):
	if not name:
		name = frappe.db.get_value("Bio Device User", {"device": device, "enrollid": enrollid}, "user_name") or ""
	return enqueue_command(device, {
		"cmd": "adduser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
		"admin": int(admin),
		"name": name,
		"flag": 10,
	})

# =============================================================================
# END Commit 2 additions
# =============================================================================

# =============================================================================
# PHASES 1-3 additions -- APPEND to the end of bioroles_device/api.py
# =============================================================================
#
# Adds:
#   PHASE 1: apply_access_direction()       -- doc hook: overrides Bio Device Log.inout based on device's In/Out config
#   PHASE 2: get_enrolled_users(device)     -- returns Bio Device User rows for one device
#            bulk_enroll_users(device, employees, action) -- adds many users to one device
#   PHASE 3: get_assigned_devices(employee) -- returns all Bio Device Users for one employee (across devices)
#            assign_user_to_device(employee, device, enrollid, action, copy_from) -- adds one user to one device
#
# Paste everything below between the "BEGIN PHASES 1-3" and "END PHASES 1-3" markers.
# =============================================================================
# BEGIN PHASES 1-3
# =============================================================================


# --- PHASE 1: In/Out override --------------------------------------------------------------

def apply_access_direction(doc, method=None):
	"""
	Before a Bio Device Log is inserted, look at the Bio Device's access_direction
	setting and override inout accordingly. "Mixed" means keep whatever the device sent.
	Registered via hooks.doc_events in hooks.py.
	"""
	if not getattr(doc, "device", None):
		return
	direction = frappe.db.get_value("Bio Device", doc.device, "access_direction")
	if direction == "In":
		doc.inout = "0 - In"
	elif direction == "Out":
		doc.inout = "1 - Out"
	# direction == "Mixed" or None: keep whatever device sent


# --- PHASE 2: Enrolled Users on Bio Device -------------------------------------------------

@frappe.whitelist()
def get_enrolled_users(device):
	"""Return all Bio Device User rows linked to one device, for the Enrolled Users tab."""
	rows = frappe.db.sql(
		"""
		select name, enrollid, user_name, employee, admin, enabled
		from `tabBio Device User`
		where device = %s
		order by enrollid asc
		""",
		(device,),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def bulk_enroll_users(device, employees, action="metadata"):
	"""
	Add multiple Employees as Bio Device Users on one device.
	employees: JSON list of Employee ids.
	action: 'metadata' (just create the row), 'remote_enroll' (also queue adduser prompt on device),
	        or 'copy_from_primary' (find the employee's existing Bio Device User and copy credentials).
	Returns a summary {created: [...], skipped: [...], errors: [...]}.
	"""
	if isinstance(employees, str):
		employees = json.loads(employees)

	created, skipped, errors = [], [], []

	for emp in employees:
		# Check if this employee is already enrolled on this device
		existing = frappe.db.exists("Bio Device User", {"device": device, "employee": emp})
		if existing:
			skipped.append({"employee": emp, "reason": "already enrolled", "existing": existing})
			continue

		try:
			# Assign the next free enrollid on this device
			max_enrollid = frappe.db.sql(
				"select coalesce(max(enrollid), 0) from `tabBio Device User` where device = %s",
				(device,),
			)[0][0]
			next_enrollid = int(max_enrollid) + 1

			emp_name = frappe.db.get_value("Employee", emp, "employee_name") or emp

			user = frappe.get_doc({
				"doctype": "Bio Device User",
				"device": device,
				"enrollid": next_enrollid,
				"user_name": emp_name,
				"employee": emp,
				"enabled": 1,
				"admin": 0,
			})
			user.insert(ignore_permissions=True)
			created.append({"employee": emp, "enrollid": next_enrollid, "name": user.name})

			if action == "remote_enroll":
				# Queue a remote fingerprint enrollment prompt on the device
				enqueue_command(device, {
					"cmd": "adduser",
					"enrollid": next_enrollid,
					"backupnum": 0,
					"admin": 0,
					"name": emp_name,
					"flag": 10,
				})
			elif action == "copy_from_primary":
				# Find another Bio Device User row for the same employee that already has credentials
				source = frappe.db.sql(
					"""
					select u.name, u.device, u.enrollid
					from `tabBio Device User` u
					join `tabBio Device Credential` c on c.parent = u.name
					where u.employee = %s and u.device != %s
					limit 1
					""",
					(emp, device),
					as_dict=True,
				)
				if source:
					src_row = source[0]
					src_cred = frappe.db.sql(
						"""
						select backupnum, credential_type, record_text, record_blob
						from `tabBio Device Credential`
						where parent = %s
						""",
						(src_row.name,),
						as_dict=True,
					)
					for cred in src_cred:
						record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
						enqueue_command(device, {
							"cmd": "setuserinfo",
							"enrollid": next_enrollid,
							"name": emp_name,
							"backupnum": cred.backupnum,
							"admin": 0,
							"record": record,
						})
				else:
					# No source -- fall back to remote enroll
					enqueue_command(device, {
						"cmd": "adduser",
						"enrollid": next_enrollid,
						"backupnum": 0,
						"admin": 0,
						"name": emp_name,
						"flag": 10,
					})
		except Exception as e:
			errors.append({"employee": emp, "error": str(e)})
			frappe.log_error(frappe.get_traceback(), f"bulk_enroll_users failed for {emp}")

	return {"created": created, "skipped": skipped, "errors": errors}


# --- PHASE 3: Devices tab on Bio Device User -----------------------------------------------

@frappe.whitelist()
def get_assigned_devices(employee):
	"""All Bio Device User rows for one employee -- which devices they're enrolled on."""
	if not employee:
		return []
	return frappe.db.sql(
		"""
		select name, device, enrollid, user_name, enabled, admin
		from `tabBio Device User`
		where employee = %s
		order by device asc
		""",
		(employee,),
		as_dict=True,
	)


@frappe.whitelist()
def assign_user_to_device(employee, device, action="metadata", enrollid=None, user_name=None):
	"""
	Add one Employee to one device. Returns the created Bio Device User name.
	action: 'metadata', 'remote_enroll', or 'copy_from_primary'.
	enrollid: optional; auto-assigned if omitted.
	"""
	# Guard against duplicates
	existing = frappe.db.exists("Bio Device User", {"device": device, "employee": employee})
	if existing:
		return {"status": "already_exists", "name": existing}

	if not enrollid:
		max_enrollid = frappe.db.sql(
			"select coalesce(max(enrollid), 0) from `tabBio Device User` where device = %s",
			(device,),
		)[0][0]
		enrollid = int(max_enrollid) + 1

	if not user_name:
		user_name = frappe.db.get_value("Employee", employee, "employee_name") or employee

	user = frappe.get_doc({
		"doctype": "Bio Device User",
		"device": device,
		"enrollid": int(enrollid),
		"user_name": user_name,
		"employee": employee,
		"enabled": 1,
		"admin": 0,
	})
	user.insert(ignore_permissions=True)

	if action == "remote_enroll":
		enqueue_command(device, {
			"cmd": "adduser",
			"enrollid": int(enrollid),
			"backupnum": 0,
			"admin": 0,
			"name": user_name,
			"flag": 10,
		})
	elif action == "copy_from_primary":
		source = frappe.db.sql(
			"""
			select u.name as user_name_fk
			from `tabBio Device User` u
			join `tabBio Device Credential` c on c.parent = u.name
			where u.employee = %s and u.device != %s
			limit 1
			""",
			(employee, device),
			as_dict=True,
		)
		if source:
			src_cred = frappe.db.sql(
				"""
				select backupnum, credential_type, record_text, record_blob
				from `tabBio Device Credential`
				where parent = %s
				""",
				(source[0].user_name_fk,),
				as_dict=True,
			)
			for cred in src_cred:
				record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
				enqueue_command(device, {
					"cmd": "setuserinfo",
					"enrollid": int(enrollid),
					"name": user_name,
					"backupnum": cred.backupnum,
					"admin": 0,
					"record": record,
				})
		else:
			enqueue_command(device, {
				"cmd": "adduser",
				"enrollid": int(enrollid),
				"backupnum": 0,
				"admin": 0,
				"name": user_name,
				"flag": 10,
			})

	return {"status": "created", "name": user.name, "enrollid": enrollid}


@frappe.whitelist()
def list_employees_not_on_device(device):
	"""Dropdown source for the 'Add Users' dialog on Bio Device: Employees not yet enrolled on this device."""
	return frappe.db.sql(
		"""
		select e.name, e.employee_name, e.department
		from `tabEmployee` e
		where e.status = 'Active'
		  and not exists (
		    select 1 from `tabBio Device User` u
		    where u.employee = e.name and u.device = %s
		  )
		order by e.employee_name asc
		limit 200
		""",
		(device,),
		as_dict=True,
	)


@frappe.whitelist()
def list_devices_not_assigned_to_employee(employee):
	"""Dropdown source for the 'Add to Device' dialog on Bio Device User: devices this employee isn't on yet."""
	if not employee:
		return []
	return frappe.db.sql(
		"""
		select d.name, d.model_name, d.status
		from `tabBio Device` d
		where not exists (
		  select 1 from `tabBio Device User` u
		  where u.device = d.name and u.employee = %s
		)
		order by d.name asc
		""",
		(employee,),
		as_dict=True,
	)


# =============================================================================
# END PHASES 1-3
# =============================================================================
# =============================================================================
# PHASE 4 additions -- APPEND to bioroles_device/api.py
# =============================================================================
# Simpler API surface:
#   - add_user_to_device(device, source_user_name)  -- copies a user from another device
#   - remove_user_from_device(device_user_name)     -- deletes the row + queues deleteuser on device
#   - get_users_on_other_devices(this_device)       -- source list for the Add dialog
#   - get_user_assignments(user_name)               -- devices this user_name is on
#   - get_devices_not_assigned_to(user_name)        -- source list for Add to Device dialog
#
# Replaces the Phase 2/3 bulk helpers (they can stay or be removed; JS no longer calls them).
# =============================================================================
# BEGIN PHASE 4
# =============================================================================


def _next_enrollid(device):
	"""Returns the next free enrollid on a device."""
	max_val = frappe.db.sql(
		"select coalesce(max(enrollid), 0) from `tabBio Device User` where device = %s",
		(device,),
	)[0][0]
	return int(max_val) + 1


@frappe.whitelist()
def get_users_on_other_devices(this_device):
	"""
	Returns a de-duplicated list of users enrolled on OTHER devices,
	keyed by user_name. For each user_name we return one source record
	so the Add dialog can copy credentials from it.
	"""
	rows = frappe.db.sql(
		"""
		select u.name, u.device, u.enrollid, u.user_name
		from `tabBio Device User` u
		where u.device != %s
		  and ifnull(u.user_name, '') != ''
		order by u.user_name asc, u.device asc
		""",
		(this_device,),
		as_dict=True,
	)
	# Keep one source row per user_name (first occurrence)
	seen = {}
	for r in rows:
		if r.user_name not in seen:
			seen[r.user_name] = r
	return list(seen.values())


@frappe.whitelist()
def add_user_to_device(device, source_user_name=None, source_bdu=None, user_name=None):
	"""
	Add a user to a device.
	Either pass source_bdu (an existing Bio Device User to copy name + credentials from)
	or user_name (just register a fresh name on the device, enrollment happens later).

	Pushes a setusername so the device knows the display name; if a source Bio Device User
	has credentials, also pushes setuserinfo for each credential slot (card / fingerprint / face).

	Fingerprint templates are per-device cryptographically on some firmware -- if the device
	doesn't accept the pushed template, the user will still need to enroll fresh on this device.
	"""
	# Idempotent: skip if the same user_name already exists on this device
	target_name = user_name or source_user_name
	if target_name:
		existing = frappe.db.exists("Bio Device User", {"device": device, "user_name": target_name})
		if existing:
			return {"status": "already_exists", "name": existing}

	# Allocate enrollid
	enrollid = _next_enrollid(device)

	# Build the new record
	new_doc = frappe.get_doc({
		"doctype": "Bio Device User",
		"device": device,
		"enrollid": enrollid,
		"user_name": target_name,
		"enabled": 1,
		"admin": 0,
	})

	# Copy Employee link from source if provided (no match-by-employee for add, but we carry it forward)
	source_doc = None
	if source_bdu:
		try:
			source_doc = frappe.get_doc("Bio Device User", source_bdu)
			if source_doc.get("employee"):
				new_doc.employee = source_doc.employee
		except Exception:
			source_doc = None

	new_doc.insert(ignore_permissions=True)

	# Queue a push to the device: set the display name
	enqueue_command(device, {
		"cmd": "setusername",
		"count": 1,
		"record": [{"enrollid": enrollid, "name": target_name or ""}],
	})

	# If source has credentials, push them over too so the user can use the device immediately
	if source_doc and getattr(source_doc, "credentials", None):
		for cred in source_doc.credentials:
			record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
			if not record:
				continue
			enqueue_command(device, {
				"cmd": "setuserinfo",
				"enrollid": enrollid,
				"name": target_name or "",
				"backupnum": cred.backupnum,
				"admin": 0,
				"record": record,
			})

	return {"status": "created", "name": new_doc.name, "enrollid": enrollid}


@frappe.whitelist()
def remove_user_from_device(device_user_name):
	"""
	Delete one Bio Device User row and queue a deleteuser command to the device.
	device_user_name = the autoname/uuid of the Bio Device User doc.
	"""
	doc = frappe.get_doc("Bio Device User", device_user_name)
	device = doc.device
	enrollid = doc.enrollid
	frappe.delete_doc("Bio Device User", device_user_name, ignore_permissions=True)
	enqueue_command(device, {
		"cmd": "deleteuser",
		"enrollid": int(enrollid),
		"backupnum": 13,  # 13 = delete everything (name + all credentials)
	})
	return {"status": "removed", "device": device, "enrollid": enrollid}


@frappe.whitelist()
def get_user_assignments(user_name):
	"""All Bio Device User rows that share this user_name -- the devices this person is on."""
	if not user_name:
		return []
	return frappe.db.sql(
		"""
		select name, device, enrollid, user_name, enabled, admin
		from `tabBio Device User`
		where user_name = %s
		order by device asc
		""",
		(user_name,),
		as_dict=True,
	)


@frappe.whitelist()
def get_devices_not_assigned_to(user_name):
	"""Dropdown source: devices this user_name is NOT already on."""
	if not user_name:
		return frappe.db.sql(
			"select name, model_name, status from `tabBio Device` order by name asc",
			as_dict=True,
		)
	return frappe.db.sql(
		"""
		select d.name, d.model_name, d.status
		from `tabBio Device` d
		where not exists (
		  select 1 from `tabBio Device User` u
		  where u.device = d.name and u.user_name = %s
		)
		order by d.name asc
		""",
		(user_name,),
		as_dict=True,
	)


# =============================================================================
# END PHASE 4
# =============================================================================

