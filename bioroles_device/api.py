"""
Whitelisted endpoints for the WEBSOCKET+JSON bridge <-> Frappe integration.

This file has three sections:
  1. Terminal-initiated handlers  (reg, sendlog, senduser, sendqrcode)  -- called by the bridge
     when a device speaks first.
  2. Reply dispatcher (handle_terminal_reply)  -- called by the bridge when a `ret` message
     arrives that's a reply to a server-initiated `cmd` we sent earlier. Parses each ret type
     into the appropriate DocType field(s) so the form shows readable data instead of raw JSON.
  3. Action methods (Sync From Device / Push To Device) -- called from bio_device.js form
     buttons. Each Sync method queues a `get*` command; each Push method serialises the current
     form fields into a `set*` command and queues it.

Auth: allow_guest=True on bridge-facing methods (bridge authenticates via API key/secret header,
not a session). Whitelisted-only on the form-button methods (session-authenticated user).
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

# Enum-to-label maps for select fields. Keep the "N - Label" format because we
# store the full string in the DB (Frappe's Select fields save the whole option text).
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
	"""Merge kwargs with JSON body, tolerating the bridge's {"data": {...}} envelope."""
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
	"""Fire a realtime event so an open Bio Device form auto-refreshes."""
	frappe.publish_realtime(event, {"sn": sn}, user=None, after_commit=True)


# ---------------------------------------------------------------------------------------------
# 1. Terminal-initiated handlers (unchanged from before)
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
# 2. Reply dispatcher: bridge calls this when the device replies to a server-initiated command.
# ---------------------------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def handle_terminal_reply(**kwargs):
	"""Route each `ret` type to its parser, which updates the Bio Device record accordingly."""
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

	# Dispatch to the right parser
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
	"""§18 getdevinfo reply -> Bio Device settings fields."""
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)
	for field, target in [
		("deviceid", "device_id"), ("language", "language"), ("volume", "volume"),
		("screensaver", "screensaver"), ("userfpnum", "user_fp_num"),
		("loghint", "log_hint"), ("reverifytime", "reverify_time"),
	]:
		if field in data:
			doc.set(target, data[field])
	if "sleep" in data:
		doc.sleep_mode = bool(data["sleep"])
	if "verifymode" in data:
		doc.verify_mode = VERIFY_MODE_OPTS.get(int(data["verifymode"]), doc.verify_mode)
	doc.save(ignore_permissions=True)


def _parse_gettime(sn: str, data: dict):
	"""§gettime reply -> device_time field."""
	t = data.get("time") or data.get("cloudtime")
	if t:
		frappe.db.set_value("Bio Device", sn, "device_time", t)


def _parse_getdevlock(sn: str, data: dict):
	"""§21 getdevlock reply -> access-control fields + schedule child tables."""
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)

	direct = {
		"opendelay": "open_delay", "alarmdelay": "alarm_delay",
		"mutiopen": "muti_open", "tryalarm": "try_alarm",
	}
	for src, target in direct.items():
		if src in data:
			doc.set(target, data[src])
	if "interlock" in data:
		doc.interlock = bool(data["interlock"])
	if "tamper" in data:
		doc.tamper_alarm = bool(data["tamper"])
	if "cardoutput" in data:
		doc.card_output = bool(data["cardoutput"])
	# Select fields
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

	# Child tables
	doc.set("day_zones", [])
	for i, dz in enumerate(data.get("dayzone", []) or [], start=1):
		row = doc.append("day_zones", {"zone_no": i})
		for j, section in enumerate((dz.get("day") or [])[:5], start=1):
			row.set(f"section{j}", section.get("section") if isinstance(section, dict) else section)

	doc.set("week_zones", [])
	days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
	for i, wz in enumerate(data.get("weekzone", []) or [], start=1):
		row = doc.append("week_zones", {"zone_no": i})
		week_days = wz.get("week") or []
		for j, dname in enumerate(days):
			if j < len(week_days):
				d = week_days[j]
				row.set(dname, d.get("day") if isinstance(d, dict) else d)

	doc.set("lock_groups", [])
	for lg in data.get("lockgroup", []) or []:
		doc.append("lock_groups", {"group_code": lg.get("group") if isinstance(lg, dict) else lg})

	doc.save(ignore_permissions=True)


def _parse_getholiday(sn: str, data: dict):
	"""§31 getholiday reply -> holidays child table."""
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)
	doc.set("holidays", [])
	for h in data.get("holidays", []) or []:
		doc.append("holidays", {
			"holiday_name": h.get("name"),
			"startday": h.get("startday"),
			"endday": h.get("endday"),
			"shift": h.get("shift"),
			"dayzone": h.get("dayzone"),
		})
	doc.save(ignore_permissions=True)


def _parse_getquestionnaire(sn: str, data: dict):
	"""§29 getquestionnaire reply -> questionnaire fields."""
	if not data.get("result"):
		return
	doc = frappe.get_doc("Bio Device", sn)
	doc.q_title = data.get("title") or doc.q_title
	doc.q_voice = data.get("voice") or doc.q_voice
	doc.q_errmsg = data.get("errmsg") or doc.q_errmsg
	if "radio" in data:
		doc.q_radio = bool(data["radio"])
	if "optionflag" in data:
		doc.q_optionflag = data["optionflag"]
	if "usequestion" in data:
		doc.q_use = bool(data["usequestion"])
	if "useschedule" in data:
		doc.q_use_schedule = bool(data["useschedule"])
	if "card" in data:
		doc.q_card = bool(data["card"])

	doc.set("q_items", [])
	for i, item in enumerate(data.get("items", []) or [], start=1):
		doc.append("q_items", {"item_no": i, "label": item})

	doc.set("q_schedules", [])
	for i, sched in enumerate(data.get("schedules", []) or [], start=1):
		# Format "HH:MM-HH:MM*item_index"
		start, end, item_idx = "", "", 0
		try:
			times, item_idx = sched.rsplit("*", 1)
			start, end = times.split("-")
			item_idx = int(item_idx)
		except Exception:
			pass
		doc.append("q_schedules", {
			"window_no": i, "start_time": start, "end_time": end, "item_index": item_idx,
		})

	doc.save(ignore_permissions=True)


def _parse_getuserprofile(sn: str, data: dict):
	"""§34 getuserprofile reply. If enrollid=0, it's the public message on Bio Device."""
	if not data.get("result"):
		return
	enrollid = data.get("enrollid")
	record = data.get("record", "")
	if enrollid == 0:
		frappe.db.set_value("Bio Device", sn, "public_message", record)


def _parse_getdevlock_ack(sn: str, data: dict):
	pass  # set* commands just ack


REPLY_PARSERS = {
	"getdevinfo": _parse_getdevinfo,
	"gettime": _parse_gettime,
	"getdevlock": _parse_getdevlock,
	"getholiday": _parse_getholiday,
	"getquestionnaire": _parse_getquestionnaire,
	"getuserprofile": _parse_getuserprofile,
}


# ---------------------------------------------------------------------------------------------
# Outbound queue polling (unchanged)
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
# 3. Sync From Device (queue a get*)
# ---------------------------------------------------------------------------------------------

@frappe.whitelist()
def sync_devinfo(device: str):
	return enqueue_command(device, {"cmd": "getdevinfo"})


@frappe.whitelist()
def sync_devlock(device: str):
	return enqueue_command(device, {"cmd": "getdevlock"})


@frappe.whitelist()
def sync_holidays(device: str):
	return enqueue_command(device, {"cmd": "getholiday", "stn": True})


@frappe.whitelist()
def sync_questionnaire(device: str):
	return enqueue_command(device, {"cmd": "getquestionnaire", "stn": True})


@frappe.whitelist()
def sync_public_message(device: str):
	return enqueue_command(device, {"cmd": "getuserprofile", "enrollid": 0})


@frappe.whitelist()
def sync_device_time(device: str):
	return enqueue_command(device, {"cmd": "gettime"})


# ---------------------------------------------------------------------------------------------
# Push To Device (serialize form -> set*)
# ---------------------------------------------------------------------------------------------

def _select_int(val, opts_map):
	"""Turn '2 - Something' back into 2."""
	if val is None or val == "":
		return None
	if isinstance(val, int):
		return val
	try:
		return int(str(val).split(" - ", 1)[0])
	except Exception:
		return None


@frappe.whitelist()
def push_devinfo(device: str):
	"""§17 setdevinfo -- serialise settings tab into the payload."""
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
	cmd["sleep"] = 1 if doc.sleep_mode else 0
	vm = _select_int(doc.verify_mode, VERIFY_MODE_OPTS)
	if vm is not None:
		cmd["verifymode"] = vm
	return enqueue_command(device, cmd)


@frappe.whitelist()
def push_devlock(device: str):
	"""§20 setdevlock -- serialise access-control tab into the payload."""
	doc = frappe.get_doc("Bio Device", device)
	cmd = {"cmd": "setdevlock"}
	for target, field in [
		("opendelay", "open_delay"), ("alarmdelay", "alarm_delay"),
		("mutiopen", "muti_open"), ("tryalarm", "try_alarm"),
	]:
		v = doc.get(field)
		if v is not None:
			cmd[target] = v
	cmd["interlock"] = 1 if doc.interlock else 0
	cmd["tamper"] = 1 if doc.tamper_alarm else 0
	cmd["cardoutput"] = 1 if doc.card_output else 0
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

	# Schedules
	dayzones = []
	for dz in doc.day_zones:
		sections = []
		for j in range(1, 6):
			s = dz.get(f"section{j}")
			if s:
				sections.append({"section": s})
		dayzones.append({"day": sections})
	if dayzones:
		cmd["dayzone"] = dayzones

	weekzones = []
	days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
	for wz in doc.week_zones:
		weekzones.append({"week": [{"day": wz.get(d) or 0} for d in days]})
	if weekzones:
		cmd["weekzone"] = weekzones

	lockgroups = [{"group": lg.group_code} for lg in doc.lock_groups if lg.group_code]
	if lockgroups:
		cmd["lockgroup"] = lockgroups

	return enqueue_command(device, cmd)


@frappe.whitelist()
def push_holidays(device: str):
	"""§32 setholiday -- serialise holidays child table."""
	doc = frappe.get_doc("Bio Device", device)
	holidays = [{
		"name": h.holiday_name,
		"startday": h.startday,
		"endday": h.endday,
		"shift": h.shift or 0,
		"dayzone": h.dayzone or 0,
	} for h in doc.holidays]
	return enqueue_command(device, {"cmd": "setholiday", "holidays": holidays})


@frappe.whitelist()
def push_questionnaire(device: str):
	"""§30 setquestionnaire -- serialise punch-prompt tab."""
	doc = frappe.get_doc("Bio Device", device)
	cmd = {
		"cmd": "setquestionnaire",
		"title": doc.q_title or "",
		"voice": doc.q_voice or "",
		"errmsg": doc.q_errmsg or "",
		"radio": bool(doc.q_radio),
		"optionflag": doc.q_optionflag or 0,
		"usequestion": bool(doc.q_use),
		"useschedule": bool(doc.q_use_schedule),
		"card": 1 if doc.q_card else 0,
		"items": [i.label for i in doc.q_items if i.label],
	}
	schedules = []
	for s in doc.q_schedules:
		if s.start_time and s.end_time:
			schedules.append(f"{s.start_time}-{s.end_time}*{s.item_index or 0}")
	# Protocol expects exactly 8 slots
	while len(schedules) < 8:
		schedules.append("00:00-00:00*0")
	cmd["schedules"] = schedules[:8]
	return enqueue_command(device, cmd)


@frappe.whitelist()
def push_public_message(device: str):
	"""§33 setuserprofile with enrollid=0 = device public message."""
	doc = frappe.get_doc("Bio Device", device)
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": 0,
		"profile": doc.public_message or "",
	})


@frappe.whitelist()
def push_device_time(device: str):
	"""§16 settime -- push server's current time."""
	return enqueue_command(device, {"cmd": "settime", "cloudtime": frappe.utils.now()})


# ---------------------------------------------------------------------------------------------
# One-off action commands still needed as buttons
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
