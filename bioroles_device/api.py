"""
bioroles_device.api -- S2 rewrite (multi-device, person-centric)

Data model (post-refactor):

  Bio Device User
    - enrollid (unique, global identifier for the person across the fleet)
    - user_name (display label only)
    - admin, enabled, employee
    - credentials (child Table: Bio Device Credential -- canonical per person)
    - assigned_devices (child Table: Bio Device Assignment)

  Bio Device Assignment (child of Bio Device User)
    - device, status, pushed_at, last_error

The bridge still calls the whitelisted endpoints below with the device's native
WEBSOCKET+JSON payloads; wrapped in {"data": {...}} so Frappe doesn't misinterpret
the embedded "cmd" field as an RPC command name.
"""

import json
from datetime import datetime

import frappe
from frappe.utils import now_datetime


# =============================================================================
# Shared helpers
# =============================================================================

BACKUPNUM_TYPE = {
	**{i: "Fingerprint" for i in range(0, 10)},
	10: "Password",
	11: "Card",
	**{i: "Face" for i in range(20, 28)},
	**{i: "Palm" for i in range(30, 38)},
	50: "Photo",
}

MODE_MAP = {0: "0 - Fingerprint", 1: "1 - Card", 2: "2 - Password"}


def _payload(data):
	"""Bridge sends {"data": {...}}. Accept wrapped/raw, handle string-serialized inner data,
	fall back to form_dict / request body if nothing arrived as kwargs."""
	if not data:
		data = dict(frappe.local.form_dict or {})
		if not data.get("data"):
			try:
				raw = frappe.request.get_data(as_text=True) if frappe.request else ""
				if raw:
					parsed = json.loads(raw)
					if isinstance(parsed, dict):
						data = parsed
			except Exception:
				pass
	if isinstance(data, str):
		data = json.loads(data)
	if isinstance(data, dict) and "data" in data:
		inner = data["data"]
		if isinstance(inner, str):
			try:
				inner = json.loads(inner)
			except Exception:
				pass
		return inner or {}
	return data or {}


def _now():
	return now_datetime()


# =============================================================================
# Bio Device bookkeeping
# =============================================================================

def _get_or_create_device(sn, fields=None):
	"""Upsert a Bio Device row and touch last_seen."""
	if not sn:
		return None
	exists = frappe.db.exists("Bio Device", sn)
	if not exists:
		doc = frappe.get_doc({"doctype": "Bio Device", "sn": sn, "status": "Online"})
		doc.insert(ignore_permissions=True)
	else:
		doc = frappe.get_doc("Bio Device", sn)
	for k, v in (fields or {}).items():
		if v is not None and hasattr(doc, k):
			try:
				setattr(doc, k, v)
			except Exception:
				pass
	doc.status = "Online"
	doc.last_seen = _now()
	doc.save(ignore_permissions=True)
	return doc


# =============================================================================
# Bio Device User (person) helpers
# =============================================================================

def _find_user_by_enrollid(enrollid):
	"""Return Bio Device User doc for this enrollid, or None."""
	if enrollid is None:
		return None
	name = frappe.db.get_value("Bio Device User", {"enrollid": int(enrollid)}, "name")
	if not name:
		return None
	return frappe.get_doc("Bio Device User", name)


def _next_free_enrollid():
	"""Smallest free enrollid globally. Starts at 1."""
	row = frappe.db.sql("select coalesce(max(enrollid), 0) from `tabBio Device User`")[0][0]
	return int(row) + 1


def _ensure_assignment(user_doc, device_sn, status="Enrolled"):
	"""Ensure the user has an assignment row for this device; create if missing."""
	for row in user_doc.get("assigned_devices", []):
		if row.device == device_sn:
			row.status = status
			row.pushed_at = _now()
			row.last_error = None
			return row
	row = user_doc.append("assigned_devices", {
		"device": device_sn,
		"status": status,
		"pushed_at": _now(),
	})
	return row


def _resolve_enrollid_conflict(incoming_enrollid, incoming_name, device_sn):
	"""
	Device walked up and enrolled someone with enrollid N, but N is already
	taken globally by a different person. Pick a new free enrollid, queue a
	rename on the device so the device's record matches the new number.

	Returns the new enrollid to use.
	"""
	new_enrollid = _next_free_enrollid()
	# The device still thinks the user has incoming_enrollid; rename it there.
	# setusername takes a batch; a single-user rename is a batch of one.
	enqueue_command(device_sn, {
		"cmd": "setusername",
		"count": 1,
		"record": [{"enrollid": int(incoming_enrollid), "name": incoming_name or ""}],
	})
	# TODO(S3): research whether the device supports changing an existing user's
	# enrollid. If not, we'd need to delete + re-enroll. For now, log the conflict.
	frappe.logger().warning(
		"Enrollid conflict on %s: device sent %s, globally assigned to another user. Assigning %s.",
		device_sn, incoming_enrollid, new_enrollid,
	)
	return new_enrollid


# =============================================================================
# Terminal-facing endpoints (called by bridge, allow guest)
# =============================================================================

@frappe.whitelist(allow_guest=True)
def register(**kwargs):
	"""Handle the 'reg' message from a device."""
	data = _payload(kwargs)
	sn = data.get("sn")
	if not sn:
		return {}
	fields = {
		"model_name": data.get("devname") or data.get("model"),
		"firmware": data.get("firmware"),
		"mac": data.get("mac"),
		"fpalgo": data.get("fpalgo"),
		"usersize": data.get("usersize"), "fpsize": data.get("fpsize"),
		"cardsize": data.get("cardsize"), "pwdsize": data.get("pwdsize"),
		"logsize": data.get("logsize"),
		"useduser": data.get("useduser"), "usedfp": data.get("usedfp"),
		"usedcard": data.get("usedcard"), "usedpwd": data.get("usedpwd"),
		"usedlog": data.get("usedlog"), "usednewlog": data.get("usednewlog"),
	}
	doc = _get_or_create_device(sn, fields)
	return {
		"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S"),
		"nosenduser": bool(getattr(doc, "no_send_user", 0)),
	}


@frappe.whitelist(allow_guest=True)
def ingest_logs(**kwargs):
	"""Handle 'sendlog' from a device: insert Bio Device Log rows, resolve user links."""
	data = _payload(kwargs)
	sn = data.get("sn")
	if not sn:
		return {}
	_get_or_create_device(sn)
	for rec in data.get("record", []):
		enrollid = rec.get("enrollid")
		user = _find_user_by_enrollid(enrollid) if enrollid else None

		log = frappe.get_doc({
			"doctype": "Bio Device Log",
			"device": sn,
			"logindex": data.get("logindex"),
			"enrollid": enrollid,
			"bio_device_user": user.name if user else None,
			"is_door_event": 1 if (enrollid in (0, None)) else 0,
			"event_time": rec.get("time"),
			"mode": MODE_MAP.get(rec.get("mode")),
			"inout": "0 - In" if rec.get("inout") == 0 else "1 - Out",
			"event_code": rec.get("event"),
			"verifymode": rec.get("verifymode"),
			"temp": rec.get("temp"),
		})
		log.insert(ignore_permissions=True)

	return {
		"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S"),
		"access": 1,
		"message": "",
	}


@frappe.whitelist(allow_guest=True)
def ingest_user(**kwargs):
	"""
	Handle 'senduser' from a device: device just enrolled a user.
	Look up by enrollid; if not found, create. If found with a different device set,
	add this device to assigned_devices.
	"""
	data = _payload(kwargs)
	sn = data.get("sn")
	enrollid = data.get("enrollid")
	if not sn or enrollid is None:
		return {}
	_get_or_create_device(sn)

	user = _find_user_by_enrollid(enrollid)
	if not user:
		# Fresh enrollid -- create the person
		try:
			user = frappe.get_doc({
				"doctype": "Bio Device User",
				"enrollid": int(enrollid),
				# user_key kept as a defensive fallback in case the deployed schema
				# still uses `autoname: field:user_key`. On the new format autoname
				# it is ignored.
				"user_key": f"BDU-{int(enrollid)}",
				"user_name": data.get("name") or "",
				"admin": "0 - Normal",
				"enabled": 1,
			})
			user.insert(ignore_permissions=True)
		except frappe.UniqueValidationError:
			# Race: another ingestion created it first. Refetch.
			user = _find_user_by_enrollid(enrollid)
	else:
		# Update name if the device sent one and we don't have one stored
		if data.get("name") and not user.user_name:
			user.user_name = data.get("name")

	# Append or update the credential row from the device's push
	backupnum = data.get("backupnum")
	record = data.get("record")
	if backupnum is not None and record:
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

	# Record the assignment for this device
	_ensure_assignment(user, sn, status="Enrolled")
	user.save(ignore_permissions=True)

	return {"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S")}


@frappe.whitelist(allow_guest=True)
def verify_qrcode(**kwargs):
	"""Placeholder -- customise per deployment's access-grant logic."""
	return {"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S"), "access": 1}


@frappe.whitelist(allow_guest=True)
def handle_terminal_reply(**kwargs):
	"""Dispatch 'ret' replies from the device for server-initiated commands."""
	data = _payload(kwargs)
	ret = data.get("ret")
	parser = REPLY_PARSERS.get(ret)
	if parser:
		try:
			parser(data.get("sn"), data)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"reply parser failed: {ret}")
	# Mark any matching Command Queue row as Acked
	_mark_queue_acked(data.get("sn"), ret, data)
	return {"ok": True}


# -----------------------------------------------------------------------------
# Reply parsers (per-command)
# -----------------------------------------------------------------------------

def _parse_getusername(sn, data):
	if not data.get("result"):
		return
	user = _find_user_by_enrollid(data.get("enrollid"))
	if user:
		user.user_name = data.get("name") or user.user_name
		user.save(ignore_permissions=True)


REPLY_PARSERS = {
	"getusername": _parse_getusername,
	# Add more as needed. The dispatcher is extensible; most replies just need
	# to flip the Command Queue row's status, which _mark_queue_acked handles.
}


# =============================================================================
# Command Queue (server -> device)
# =============================================================================

def enqueue_command(device, cmd):
	"""Enqueue a command for the device. Bridge polls after each inbound message."""
	doc = frappe.get_doc({
		"doctype": "Bio Device Command Queue",
		"device": device,
		"cmd_json": json.dumps(cmd),
		"status": "Pending",
	})
	doc.insert(ignore_permissions=True)
	return doc.name


def _mark_queue_acked(device, ret, data):
	if not device or not ret:
		return
	rows = frappe.get_all(
		"Bio Device Command Queue",
		filters={"device": device, "status": "Sent"},
		fields=["name", "cmd_json"],
		order_by="sent_at desc",
		limit=20,
	)
	for row in rows:
		try:
			cmd_obj = json.loads(row.cmd_json or "{}")
			if cmd_obj.get("cmd") == ret:
				frappe.db.set_value("Bio Device Command Queue", row.name, {
					"status": "Acked",
					"reply_json": json.dumps(data),
				})
				break
		except Exception:
			continue


@frappe.whitelist(allow_guest=True)
def pending_commands(**kwargs):
	"""Return + mark-sent all Pending commands for this device."""
	data = _payload(kwargs) if kwargs else {}
	sn = data.get("sn") or frappe.form_dict.get("sn")
	if not sn:
		return []
	_get_or_create_device(sn)
	rows = frappe.get_all(
		"Bio Device Command Queue",
		filters={"device": sn, "status": "Pending"},
		fields=["name", "cmd_json"],
		order_by="creation asc",
		limit=20,
	)
	commands = []
	for row in rows:
		try:
			commands.append(json.loads(row.cmd_json or "{}"))
			frappe.db.set_value("Bio Device Command Queue", row.name, {
				"status": "Sent",
				"sent_at": _now(),
			})
		except Exception:
			continue
	return commands


# =============================================================================
# Session-authenticated endpoints -- called from Desk form buttons
# =============================================================================

# ---- Bio Device form: Users tab ----------------------------------------------

@frappe.whitelist()
def get_enrolled_users(device):
	"""Return users assigned to this device (via assigned_devices child table)."""
	rows = frappe.db.sql(
		"""
		select u.name, u.enrollid, u.user_name, u.employee, u.admin, u.enabled,
		       a.status, a.pushed_at
		from `tabBio Device User` u
		join `tabBio Device Assignment` a on a.parent = u.name and a.parenttype = 'Bio Device User'
		where a.device = %s and a.status != 'Removed'
		order by u.enrollid asc
		""",
		(device,),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def get_users_not_on_device(device):
	"""Dropdown source for Add Users: existing people NOT yet on this device."""
	rows = frappe.db.sql(
		"""
		select u.name, u.enrollid, u.user_name
		from `tabBio Device User` u
		where not exists (
		  select 1 from `tabBio Device Assignment` a
		  where a.parent = u.name and a.parenttype = 'Bio Device User'
		    and a.device = %s and a.status != 'Removed'
		)
		order by u.enrollid asc
		""",
		(device,),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def add_users_to_device(device, user_names):
	"""Assign existing users (by Bio Device User name) to this device."""
	if isinstance(user_names, str):
		user_names = json.loads(user_names)
	result = {"added": [], "skipped": []}
	for u_name in user_names:
		try:
			user = frappe.get_doc("Bio Device User", u_name)
		except Exception:
			result["skipped"].append({"name": u_name, "reason": "not found"})
			continue
		already = any(r.device == device and r.status != "Removed" for r in user.assigned_devices)
		if already:
			result["skipped"].append({"name": u_name, "reason": "already assigned"})
			continue
		_ensure_assignment(user, device, status="Pending")
		user.save(ignore_permissions=True)

		# Push name + credentials to the new device
		enqueue_command(device, {
			"cmd": "setusername",
			"count": 1,
			"record": [{"enrollid": user.enrollid, "name": user.user_name or ""}],
		})
		for cred in user.credentials:
			record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
			if not record:
				continue
			enqueue_command(device, {
				"cmd": "setuserinfo",
				"enrollid": user.enrollid,
				"name": user.user_name or "",
				"backupnum": cred.backupnum,
				"admin": 0,
				"record": record,
			})
		result["added"].append({"name": u_name, "enrollid": user.enrollid})
	return result


@frappe.whitelist()
def remove_users_from_device(device, user_names):
	"""Remove users from this device (delete the assignment + queue deleteuser)."""
	if isinstance(user_names, str):
		user_names = json.loads(user_names)
	result = {"removed": [], "skipped": []}
	for u_name in user_names:
		try:
			user = frappe.get_doc("Bio Device User", u_name)
		except Exception:
			result["skipped"].append({"name": u_name, "reason": "not found"})
			continue
		kept = []
		found = False
		for r in user.assigned_devices:
			if r.device == device:
				found = True
				continue  # drop it
			kept.append(r)
		if not found:
			result["skipped"].append({"name": u_name, "reason": "not assigned"})
			continue
		user.set("assigned_devices", kept)
		user.save(ignore_permissions=True)
		enqueue_command(device, {
			"cmd": "deleteuser",
			"enrollid": int(user.enrollid),
			"backupnum": 13,  # 13 = everything
		})
		result["removed"].append({"name": u_name, "enrollid": user.enrollid})
	return result


# ---- Bio Device User form: Devices tab ---------------------------------------

@frappe.whitelist()
def get_user_devices(user_name):
	"""Return the Bio Device Assignment rows for this user."""
	rows = frappe.db.sql(
		"""
		select a.device, a.status, a.pushed_at, a.last_error
		from `tabBio Device Assignment` a
		where a.parent = %s and a.parenttype = 'Bio Device User'
		order by a.device asc
		""",
		(user_name,),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def get_devices_user_not_on(user_name):
	"""Dropdown source for Add to Device: devices this user is NOT already on."""
	rows = frappe.db.sql(
		"""
		select d.name, d.model_name, d.status
		from `tabBio Device` d
		where not exists (
		  select 1 from `tabBio Device Assignment` a
		  where a.parent = %s and a.parenttype = 'Bio Device User'
		    and a.device = d.name and a.status != 'Removed'
		)
		order by d.name asc
		""",
		(user_name,),
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def assign_user_to_devices(user_name, devices):
	"""Add the user to each given device."""
	if isinstance(devices, str):
		devices = json.loads(devices)
	result = {"added": [], "skipped": []}
	user = frappe.get_doc("Bio Device User", user_name)
	for dev in devices:
		already = any(r.device == dev and r.status != "Removed" for r in user.assigned_devices)
		if already:
			result["skipped"].append({"device": dev, "reason": "already assigned"})
			continue
		_ensure_assignment(user, dev, status="Pending")
		enqueue_command(dev, {
			"cmd": "setusername",
			"count": 1,
			"record": [{"enrollid": user.enrollid, "name": user.user_name or ""}],
		})
		for cred in user.credentials:
			record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
			if not record:
				continue
			enqueue_command(dev, {
				"cmd": "setuserinfo",
				"enrollid": user.enrollid,
				"name": user.user_name or "",
				"backupnum": cred.backupnum,
				"admin": 0,
				"record": record,
			})
		result["added"].append({"device": dev})
	user.save(ignore_permissions=True)
	return result


@frappe.whitelist()
def unassign_user_from_devices(user_name, devices):
	"""Remove the user from each given device."""
	if isinstance(devices, str):
		devices = json.loads(devices)
	result = {"removed": [], "skipped": []}
	user = frappe.get_doc("Bio Device User", user_name)
	kept = []
	removed_set = set()
	for r in user.assigned_devices:
		if r.device in devices:
			removed_set.add(r.device)
			continue
		kept.append(r)
	user.set("assigned_devices", kept)
	user.save(ignore_permissions=True)
	for dev in devices:
		if dev in removed_set:
			enqueue_command(dev, {
				"cmd": "deleteuser",
				"enrollid": int(user.enrollid),
				"backupnum": 13,
			})
			result["removed"].append({"device": dev})
		else:
			result["skipped"].append({"device": dev, "reason": "not assigned"})
	return result


# ---- Doc hook: In/Out override on Bio Device Log ----------------------------
# Registered in hooks.doc_events. Reads the device's access_direction setting
# and overrides the log's inout field. "Mixed" (or missing field) leaves it alone.

def apply_access_direction(doc, method=None):
	if not getattr(doc, "device", None):
		return
	try:
		direction = frappe.db.get_value("Bio Device", doc.device, "access_direction")
	except Exception:
		return
	if direction == "In":
		doc.inout = "0 - In"
	elif direction == "Out":
		doc.inout = "1 - Out"


# ---- Device-wide buttons ----------------------------------------------------

@frappe.whitelist()
def open_door(device, door_num=None):
	cmd = {"cmd": "opendoor"}
	if door_num:
		cmd["doornum"] = int(door_num)
	return enqueue_command(device, cmd)


@frappe.whitelist()
def reboot_device(device):
	return enqueue_command(device, {"cmd": "reboot"})


@frappe.whitelist()
def push_device_time(device):
	t = _now().strftime("%Y-%m-%d %H:%M:%S")
	return enqueue_command(device, {"cmd": "settime", "cloudtime": t})


@frappe.whitelist()
def sync_device_time(device):
	return enqueue_command(device, {"cmd": "gettime"})


# =============================================================================
# Device-wide Sync / Push / Danger Zone commands
# =============================================================================

@frappe.whitelist()
def sync_devinfo(device):
	"""Query the device for its current settings."""
	return enqueue_command(device, {"cmd": "getdevinfo", "stn": True})


@frappe.whitelist()
def push_devinfo(device, params):
	"""Push device-wide settings. params = JSON dict of fields (volume, verify_mode, etc.)."""
	if isinstance(params, str):
		params = json.loads(params)
	cmd = {"cmd": "setdevinfo", "stn": True}
	cmd.update(params)
	return enqueue_command(device, cmd)


@frappe.whitelist()
def sync_devlock(device):
	"""Query the device's access-control configuration."""
	return enqueue_command(device, {"cmd": "getdevlock", "stn": True})


@frappe.whitelist()
def push_devlock(device, params):
	"""Push access-controller settings (door delay, antipass, interlock, etc.)."""
	if isinstance(params, str):
		params = json.loads(params)
	cmd = {"cmd": "setdevlock", "stn": True}
	cmd.update(params)
	return enqueue_command(device, cmd)


@frappe.whitelist()
def sync_public_message(device):
	"""Query the device's idle-screen greeting."""
	return enqueue_command(device, {"cmd": "getuserprofile", "enrollid": 0})


@frappe.whitelist()
def push_public_message(device, message):
	"""Set the device's idle-screen public greeting (enrollid 0 = public)."""
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": 0,
		"profile": message or "",
	})


@frappe.whitelist()
def clean_logs(device):
	"""Delete all attendance / access logs on the device. Device-side wipe only."""
	return enqueue_command(device, {"cmd": "cleanlog"})


@frappe.whitelist()
def clean_users(device):
	"""Delete all users from the device. Does NOT touch Frappe records."""
	return enqueue_command(device, {"cmd": "cleanuser"})


@frappe.whitelist()
def init_system(device):
	"""Factory-wipe the device (users + logs + settings)."""
	return enqueue_command(device, {"cmd": "initsys"})


@frappe.whitelist()
def send_custom_command(device, cmd_json):
	"""Advanced: raw JSON command. For technicians only."""
	try:
		parsed = json.loads(cmd_json) if isinstance(cmd_json, str) else cmd_json
	except Exception as e:
		frappe.throw(f"Invalid JSON: {e}")
	return enqueue_command(device, parsed)


# =============================================================================
# User-level fleet operations (apply to all assigned devices)
# =============================================================================

@frappe.whitelist()
def user_enable(user_name, enabled=1):
	"""Enable or disable a Bio Device User across every assigned device.
	enabled: 1 (enable) or 0 (disable)."""
	user = frappe.get_doc("Bio Device User", user_name)
	user.enabled = int(enabled)
	user.save(ignore_permissions=True)
	queued = []
	for assignment in user.assigned_devices:
		enqueue_command(assignment.device, {
			"cmd": "enableuser",
			"enrollid": int(user.enrollid),
			"enflag": int(enabled),
		})
		queued.append(assignment.device)
	return {"queued_on": queued, "enabled": int(enabled)}


# =============================================================================
# One-off wipe helper (test environment only)
# =============================================================================

@frappe.whitelist()
def wipe_user_data(confirm=None):
	"""Dangerous. Wipes Bio Device User + Bio Device Log + Bio Device Command Queue.
	Requires confirm="YES-WIPE" to run."""
	if confirm != "YES-WIPE":
		return {"error": "pass confirm='YES-WIPE' to proceed"}
	frappe.db.sql("delete from `tabBio Device Assignment`")
	frappe.db.sql("delete from `tabBio Device Credential`")
	frappe.db.sql("delete from `tabBio Device User`")
	frappe.db.sql("delete from `tabBio Device Log`")
	frappe.db.sql("delete from `tabBio Device Command Queue`")
	frappe.db.commit()
	return {"wiped": True, "at": _now().strftime("%Y-%m-%d %H:%M:%S")}
