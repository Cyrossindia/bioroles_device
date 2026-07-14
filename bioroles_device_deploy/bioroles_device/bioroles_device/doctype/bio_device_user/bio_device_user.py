import frappe
from frappe.model.document import Document


class BioDeviceUser(Document):
	def validate(self):
		# enrollid is only unique per-device, not globally -- enforce that here since
		# autoname is a hash (Frappe has no native composite-unique constraint via JSON).
		existing = frappe.db.get_value(
			"Bio Device User",
			{"device": self.device, "enrollid": self.enrollid, "name": ["!=", self.name]},
			"name",
		)
		if existing:
			frappe.throw(
				f"Bio Device User already exists for device {self.device}, enrollid {self.enrollid}: {existing}"
			)


def get_or_create(device: str, enrollid: int, user_name: str = None, admin: int = 0) -> "BioDeviceUser":
	"""Idempotent upsert helper used by the api.py ingestion handlers."""
	name = frappe.db.get_value("Bio Device User", {"device": device, "enrollid": enrollid}, "name")
	if name:
		doc = frappe.get_doc("Bio Device User", name)
	else:
		doc = frappe.new_doc("Bio Device User")
		doc.device = device
		doc.enrollid = enrollid

	if user_name is not None:
		doc.user_name = user_name
	admin_map = {0: "0 - Normal", 1: "1 - Administrator", 2: "2 - Super User"}
	doc.admin = admin_map.get(admin, "0 - Normal")

	if doc.is_new():
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return doc
