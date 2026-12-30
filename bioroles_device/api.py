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

MODE_MAP = {
	0: "0 - Fingerprint",
	1: "1 - Card",
	2: "2 - Password",
	3: "3 - Face",
	4: "4 - Palm",
}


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
	"""Handle the 'reg' message from a device.

	Proven payload shape (from main branch):
	  {"cmd":"reg", "sn":"...", "cpusn":"...", "devinfo":{"modelname":..., "firmware":..., "mac":..., "usersize":..., ...}}

	The device identity and capacity info sits INSIDE the nested `devinfo` block --
	not at the top level. The main branch worked because it passed devinfo through.
	"""
	data = _payload(kwargs)
	sn = data.get("sn")
	if not sn:
		return {}
	devinfo = data.get("devinfo") or {}
	if not isinstance(devinfo, dict):
		devinfo = {}
	# Translate 'modelname' key the device uses to 'model_name' field on the DocType.
	# Face/palm capacity & usage names are speculative -- populated when the firmware
	# actually sends them; otherwise they stay blank.
	fields = {}
	for src in (
		"modelname",
		"usersize", "fpsize", "cardsize", "pwdsize", "logsize",
		"facesize", "palmsize", "photosize",
		"useduser", "usedfp", "usedcard", "usedpwd", "usedlog", "usednewlog",
		"usedface", "usedpalm", "usedphoto",
		"fpalgo", "firmware", "mac",
	):
		if src in devinfo:
			target = "model_name" if src == "modelname" else src
			fields[target] = devinfo[src]
	# cpusn + live_ip sit at the top level of the reg payload, not inside devinfo.
	if data.get("cpusn") is not None:
		fields["cpusn"] = data.get("cpusn")
	if data.get("live_ip"):
		fields["live_ip"] = data.get("live_ip")
	doc = _get_or_create_device(sn, fields)
	# Auto-queue a getdevinfo on every real reg (not heartbeat) so biometric settings
	# and config fields stay fresh whenever the device reconnects or reboots.
	# Heartbeats call register with just {sn, live_ip}; skip those to avoid spam.
	try:
		has_real_data = bool(devinfo) or data.get("cpusn") is not None
		if has_real_data:
			# Don't queue if there's already a pending getdevinfo for this device.
			exists = frappe.db.exists("Bio Device Command Queue", {
				"device": sn,
				"status": "Pending",
				"cmd_json": ["like", "%getdevinfo%"],
			})
			if not exists:
				enqueue_command(sn, {"cmd": "getdevinfo", "stn": True})
	except Exception:
		# Never let auto-queue break the register response.
		frappe.log_error(frappe.get_traceback(), "register: auto-queue getdevinfo failed")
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
	"""Handle 'senduser' from a device. All exceptions caught, logged, and swallowed
	so the bridge never retries on them -- read Error Log on Frappe for the real trace."""
	try:
		return _ingest_user_impl(kwargs)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "ingest_user failed")
		return {"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S"), "error": "logged"}


def _ingest_user_impl(kwargs):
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

	if not user:
		# Still no user doc -- something fundamental is wrong with the schema.
		frappe.log_error(
			f"Could not get/create Bio Device User for enrollid={enrollid}",
			"ingest_user: no user doc",
		)
		return {"cloudtime": _now().strftime("%Y-%m-%d %H:%M:%S")}

	# Append or update the credential row from the device's push.
	# Use getattr with default so missing child-table field doesn't AttributeError.
	backupnum = data.get("backupnum")
	record = data.get("record")
	if backupnum is not None and record:
		cred_type = BACKUPNUM_TYPE.get(backupnum, "Fingerprint")
		creds = getattr(user, "credentials", None) or []
		row = next((r for r in creds if getattr(r, "backupnum", None) == backupnum), None)
		if not row:
			try:
				row = user.append("credentials", {})
				row.backupnum = backupnum
			except Exception:
				row = None
		if row is not None:
			row.credential_type = cred_type
			if cred_type in ("Card", "Password"):
				row.record_text = record
			else:
				row.record_blob = record

	# Record the assignment for this device. Guarded in case assigned_devices
	# field isn't present on the deployed DocType yet.
	try:
		_ensure_assignment(user, sn, status="Enrolled")
	except Exception:
		frappe.log_error(frappe.get_traceback(), "_ensure_assignment failed")

	try:
		user.save(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "user.save failed in ingest_user")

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


def _int_to_ip(n):
	"""Convert a uint32 (big-endian) to dotted-decimal, e.g. 3232235562 -> '192.168.0.42'.
	Devices send IP addresses as integers in the getdevinfo reply.
	"""
	if n is None or n in ("", 0):
		return None
	try:
		n = int(n)
	except (TypeError, ValueError):
		return None
	return f"{(n >> 24) & 0xFF}.{(n >> 16) & 0xFF}.{(n >> 8) & 0xFF}.{n & 0xFF}"


def _parse_getdevinfo(sn, data):
	"""Device replied to a getdevinfo query with its CONFIGURATION (not identity).

	Model/firmware/mac/capacity come from the 'reg' message handled by register(),
	NOT from getdevinfo. This parser writes config fields: device_id, language,
	volume, verify_mode, network settings, etc.
	"""
	if not sn or not data.get("result", True):
		return
	if not frappe.db.exists("Bio Device", sn):
		return
	doc = frappe.get_doc("Bio Device", sn)
	# Flat config fields (main-branch mapping)
	for src, target in [
		("deviceid", "device_id"),
		("language", "language"),
		("volume", "volume"),
		("screensaver", "screensaver"),
		("userfpnum", "user_fp_num"),
		("loghint", "log_hint"),
		("reverifytime", "reverify_time"),
	]:
		if src in data and hasattr(doc, target):
			try:
				doc.set(target, data[src])
			except Exception:
				pass
	if "sleep" in data and hasattr(doc, "sleep_mode"):
		doc.sleep_mode = bool(data["sleep"])
	# Biometric settings (face, fingerprint, palm) -- writes only if the field exists
	for src, target in [
		("fcmatch_level", "face_match_level"),
		("face_double_check", "face_double_check"),
		("live_detect", "live_detect"),
		("mask_treshold", "mask_threshold"),
		("identify_distance", "identify_distance"),
		("fpmatch_level", "fp_match_level"),
		("fps_peruser", "fps_per_user"),
		("enable_palm", "palm_enabled"),
		("palm_vein_level", "palm_vein_level"),
		("palm_det_level", "palm_det_level"),
	]:
		if src in data and hasattr(doc, target):
			try:
				doc.set(target, data[src])
			except Exception:
				pass
	# Network config: LAN / WLAN / Server. Convert uint32 to dotted IP.
	network_map = [
		# LAN
		("netipaddress", "lan_ip", True),
		("netmask", "lan_subnet", True),
		("netgateway", "lan_gateway", True),
		("netportnum", "lan_port", False),
		("use_eth_dhcp", "lan_dhcp", False),
		# WLAN
		("wlan_ip_address", "wlan_ip", True),
		("wlan_net_mask", "wlan_subnet", True),
		("wlan_gateway", "wlan_gateway", True),
		("wlan_ssid", "wlan_ssid", False),
		("wlan_pwd", "wlan_password", False),
		("use_wlan", "wlan_enabled", False),
		("use_wlan_dhcp", "wlan_dhcp", False),
		# Server
		("serverip", "server_ip", True),
		("server_dns_name", "server_hostname", False),
		("serverport", "server_port", False),
	]
	for src, target, is_ip in network_map:
		if src in data and hasattr(doc, target):
			v = _int_to_ip(data[src]) if is_ip else data[src]
			if v is not None:
				try:
					doc.set(target, v)
				except Exception:
					pass
	try:
		doc.save(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "_parse_getdevinfo save failed")


REPLY_PARSERS = {
	"getusername": _parse_getusername,
	"getdevinfo": _parse_getdevinfo,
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


# =============================================================================
# Per-user reply parsers and command methods (restored from main branch)
# =============================================================================

def _notify_user_form(user_name):
	"""Fire realtime so an open Bio Device User form auto-refreshes."""
	try:
		frappe.publish_realtime("bio_device_user_updated", {"user": user_name}, user=None, after_commit=True)
	except Exception:
		pass


def _parse_getuserinfo(sn, data):
	"""Device replied to getuserinfo for one user's credential slot."""
	if not data.get("result"):
		return
	user = _find_user_by_enrollid(data.get("enrollid"))
	if not user:
		return
	backupnum = data.get("backupnum")
	record = data.get("record")
	cred_type = BACKUPNUM_TYPE.get(backupnum, "Fingerprint")
	row = next((r for r in (user.credentials or []) if r.backupnum == backupnum), None)
	if not row:
		row = user.append("credentials", {})
		row.backupnum = backupnum
	row.credential_type = cred_type
	if cred_type in ("Card", "Password"):
		row.record_text = record
	else:
		row.record_blob = record
	try:
		user.save(ignore_permissions=True)
		_notify_user_form(user.name)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "_parse_getuserinfo save failed")


def _parse_getuserlock(sn, data):
	"""Device replied to getuserlock with the user's access schedule."""
	if not data.get("result"):
		return
	user = _find_user_by_enrollid(data.get("enrollid"))
	if not user:
		return
	for src, target in [
		("weekzone", "user_weekzone"),
		("group", "user_group"),
		("starttime", "user_starttime"),
		("endtime", "user_endtime"),
	]:
		if src in data and hasattr(user, target):
			try:
				user.set(target, data[src])
			except Exception:
				pass
	try:
		user.save(ignore_permissions=True)
		_notify_user_form(user.name)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "_parse_getuserlock save failed")


def _parse_getuserprofile(sn, data):
	"""Device replied to getuserprofile. enrollid=0 is the public message."""
	if not data.get("result"):
		return
	enrollid = data.get("enrollid")
	if enrollid == 0:
		if frappe.db.exists("Bio Device", sn):
			try:
				frappe.db.set_value("Bio Device", sn, "public_message", data.get("record", ""))
			except Exception:
				pass
		return
	user = _find_user_by_enrollid(enrollid)
	if user and hasattr(user, "user_profile_note"):
		try:
			user.set("user_profile_note", data.get("record", ""))
			user.save(ignore_permissions=True)
			_notify_user_form(user.name)
		except Exception:
			pass


# Extend dispatcher with the user-scoped reply parsers
REPLY_PARSERS.update({
	"getuserinfo": _parse_getuserinfo,
	"getuserlock": _parse_getuserlock,
	"getuserprofile": _parse_getuserprofile,
})


# -----------------------------------------------------------------------------
# User-scoped action commands (take device + enrollid)
# -----------------------------------------------------------------------------

@frappe.whitelist()
def user_get_name(device, enrollid):
	return enqueue_command(device, {"cmd": "getusername", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_get_info(device, enrollid, backupnum):
	return enqueue_command(device, {
		"cmd": "getuserinfo",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def user_get_access(device, enrollid):
	return enqueue_command(device, {"cmd": "getuserlock", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_get_profile(device, enrollid):
	return enqueue_command(device, {"cmd": "getuserprofile", "enrollid": int(enrollid)})


@frappe.whitelist()
def user_set_name(device, enrollid, name):
	return enqueue_command(device, {
		"cmd": "setusername",
		"count": 1,
		"record": [{"enrollid": int(enrollid), "name": name}],
	})


@frappe.whitelist()
def user_set_info(device, enrollid, backupnum, record, admin=0, name=None):
	user_name = name
	if not user_name:
		user = _find_user_by_enrollid(enrollid)
		user_name = (user.user_name if user else "") or ""
	return enqueue_command(device, {
		"cmd": "setuserinfo",
		"enrollid": int(enrollid),
		"name": user_name,
		"backupnum": int(backupnum),
		"admin": int(admin),
		"record": record,
	})


@frappe.whitelist()
def user_set_access(device, enrollid, weekzone, starttime, endtime,
                    weekzone2=None, weekzone3=None, weekzone4=None, group=0):
	rec = {
		"enrollid": int(enrollid),
		"weekzone": int(weekzone),
		"group": int(group),
		"starttime": starttime,
		"endtime": endtime,
	}
	if weekzone2:
		rec["weekzone2"] = int(weekzone2)
	if weekzone3:
		rec["weekzone3"] = int(weekzone3)
	if weekzone4:
		rec["weekzone4"] = int(weekzone4)
	return enqueue_command(device, {"cmd": "setuserlock", "count": 1, "record": [rec]})


@frappe.whitelist()
def user_set_profile(device, enrollid, profile):
	return enqueue_command(device, {
		"cmd": "setuserprofile",
		"enrollid": int(enrollid),
		"profile": profile,
	})


@frappe.whitelist()
def user_delete(device, enrollid, backupnum=13):
	"""backupnum=13 deletes everything (name + all credentials)."""
	return enqueue_command(device, {
		"cmd": "deleteuser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
	})


@frappe.whitelist()
def user_delete_access(device, enrollid):
	return enqueue_command(device, {
		"cmd": "deleteuserlock",
		"enrollid": int(enrollid),
	})


@frappe.whitelist()
def user_remote_enroll(device, enrollid, backupnum, name=None, admin=0):
	"""Prompt the device to run a fresh enrollment for this user+slot."""
	if not name:
		user = _find_user_by_enrollid(enrollid)
		name = (user.user_name if user else "") or ""
	return enqueue_command(device, {
		"cmd": "adduser",
		"enrollid": int(enrollid),
		"backupnum": int(backupnum),
		"admin": int(admin),
		"name": name,
		"flag": 10,
	})


# -----------------------------------------------------------------------------
# Device-level admin/clean commands
# -----------------------------------------------------------------------------

@frappe.whitelist()
def clean_admins(device):
	"""Demote all admins on the device back to normal users."""
	return enqueue_command(device, {"cmd": "cleanadmin"})


# -----------------------------------------------------------------------------
# Bulk enrollment + employee-browser helpers (adapted for multi-device schema)
# -----------------------------------------------------------------------------

@frappe.whitelist()
def list_employees_not_on_device(device):
	"""Employees who are NOT yet on this device (via assigned_devices child table)."""
	return frappe.db.sql(
		"""
		select e.name, e.employee_name, e.department
		from `tabEmployee` e
		where e.status = 'Active'
		  and not exists (
		    select 1
		    from `tabBio Device User` u
		    join `tabBio Device Assignment` a on a.parent = u.name
		    where u.employee = e.name and a.device = %s
		  )
		order by e.employee_name asc
		limit 200
		""",
		(device,),
		as_dict=True,
	)


@frappe.whitelist()
def list_devices_not_assigned_to_employee(employee):
	"""Devices this employee's Bio Device User is NOT on yet."""
	if not employee:
		return []
	return frappe.db.sql(
		"""
		select d.name, d.model_name, d.status
		from `tabBio Device` d
		where not exists (
		    select 1
		    from `tabBio Device User` u
		    join `tabBio Device Assignment` a on a.parent = u.name
		    where u.employee = %s and a.device = d.name
		)
		order by d.name asc
		""",
		(employee,),
		as_dict=True,
	)


@frappe.whitelist()
def bulk_enroll_users(device, employees, action="metadata"):
	"""Add multiple Employees to one device. employees: JSON list of Employee ids.
	action: 'metadata' (just link), 'remote_enroll' (also queue adduser prompt),
	        or 'copy_from_primary' (copy credentials from another device the employee is on).
	"""
	if isinstance(employees, str):
		employees = json.loads(employees)
	created, skipped, errors = [], [], []
	for emp in employees:
		try:
			# Find or create the person-centric Bio Device User
			existing_bdu = frappe.db.get_value("Bio Device User", {"employee": emp}, "name")
			if existing_bdu:
				user = frappe.get_doc("Bio Device User", existing_bdu)
				# Already on this device?
				if any(r.device == device for r in (user.assigned_devices or [])):
					skipped.append({"employee": emp, "reason": "already enrolled", "existing": existing_bdu})
					continue
			else:
				# Create new person with a next-free enrollid
				next_id = _next_free_enrollid()
				emp_name = frappe.db.get_value("Employee", emp, "employee_name") or emp
				user = frappe.get_doc({
					"doctype": "Bio Device User",
					"enrollid": next_id,
					"user_key": f"BDU-{next_id}",
					"user_name": emp_name,
					"employee": emp,
					"admin": "0 - Normal",
					"enabled": 1,
				})
				user.insert(ignore_permissions=True)

			_ensure_assignment(user, device, status="Pending")
			user.save(ignore_permissions=True)
			created.append({"employee": emp, "user": user.name, "enrollid": user.enrollid})

			if action == "remote_enroll":
				enqueue_command(device, {
					"cmd": "adduser",
					"enrollid": int(user.enrollid),
					"backupnum": 0,
					"admin": 0,
					"name": user.user_name or "",
					"flag": 10,
				})
			elif action == "copy_from_primary":
				# Push whatever credentials this person already has on another device
				for cred in (user.credentials or []):
					record = cred.record_text if cred.credential_type in ("Card", "Password") else cred.record_blob
					if not record:
						continue
					enqueue_command(device, {
						"cmd": "setuserinfo",
						"enrollid": int(user.enrollid),
						"name": user.user_name or "",
						"backupnum": cred.backupnum,
						"admin": 0,
						"record": record,
					})
			else:
				# metadata-only: still push the name so device shows something sensible
				enqueue_command(device, {
					"cmd": "setusername",
					"count": 1,
					"record": [{"enrollid": int(user.enrollid), "name": user.user_name or ""}],
				})
		except Exception as e:
			errors.append({"employee": emp, "error": str(e)})
			frappe.log_error(frappe.get_traceback(), f"bulk_enroll_users failed for {emp}")

	return {"created": created, "skipped": skipped, "errors": errors}


# =============================================================================
# Pull All Users From Device (getuserlist / getalluserid protocol flow)
# =============================================================================

@frappe.whitelist()
def pull_all_users(device):
	"""Queue a getuserlist command: device dumps every enrolled user back to us.
	
	Protocol varies by firmware — some reply once with the full list, others paginate.
	Our _parse_getuserlist handles both: upserts each record and if the reply indicates
	more pages (via `from`/`to`/`count` or a continuation flag), queues the next page.
	
	After each user record is upserted, we also queue a getuserinfo for that
	(enrollid, backupnum) to fetch the actual credential template/record.
	"""
	# stn=True on the first call tells the device to start from the beginning.
	return enqueue_command(device, {"cmd": "getuserlist", "stn": True})


def _parse_getuserlist(sn, data):
	"""Parse getuserlist reply from device. Each record carries enrollid, backupnum,
	admin, name. We upsert the Bio Device User, ensure assignment, and queue a
	getuserinfo for the credential data.
	"""
	if not sn or not data.get("result", True):
		return

	records = data.get("record") or data.get("records") or []
	if isinstance(records, dict):
		records = [records]

	for rec in records:
		try:
			enrollid = rec.get("enrollid")
			if enrollid is None:
				continue
			backupnum = rec.get("backupnum")
			rec_name = rec.get("name") or ""
			rec_admin = rec.get("admin", 0)

			user = _find_user_by_enrollid(enrollid)
			if not user:
				try:
					user = frappe.get_doc({
						"doctype": "Bio Device User",
						"enrollid": int(enrollid),
						"user_key": f"BDU-{int(enrollid)}",
						"user_name": rec_name,
						"admin": f"{int(rec_admin)} - Normal" if int(rec_admin) == 0 else f"{int(rec_admin)} - Admin",
						"enabled": 1,
					})
					user.insert(ignore_permissions=True)
				except Exception:
					user = _find_user_by_enrollid(enrollid)
					if not user:
						continue

			# Update display name if we have one and user didn't
			if rec_name and not user.user_name:
				user.user_name = rec_name

			# Ensure this device is in the user's assigned_devices
			_ensure_assignment(user, sn, status="Enrolled")

			try:
				user.save(ignore_permissions=True)
			except Exception:
				frappe.log_error(frappe.get_traceback(), "_parse_getuserlist: user.save failed")

			# Queue a getuserinfo for this (enrollid, backupnum) to pull the credential
			if backupnum is not None:
				try:
					enqueue_command(sn, {
						"cmd": "getuserinfo",
						"enrollid": int(enrollid),
						"backupnum": int(backupnum),
					})
				except Exception:
					pass
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"_parse_getuserlist: record {rec!r} failed")

	# Pagination: some firmware sends a chunk, then expects us to ask for the next.
	# Signals vary: `from`/`to`/`count` fields, or a `stn` flag.
	try:
		frm = data.get("from")
		to = data.get("to")
		count = data.get("count")
		# Heuristic: if the reply says we got records M..N of total T, and N < T-1, ask for more
		if frm is not None and to is not None and count is not None:
			if int(to) + 1 < int(count):
				enqueue_command(sn, {"cmd": "getuserlist", "stn": False, "start": int(to) + 1})
	except Exception:
		pass


# Register the parser in the dispatcher
REPLY_PARSERS["getuserlist"] = _parse_getuserlist
