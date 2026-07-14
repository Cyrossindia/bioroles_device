import json

import frappe
from frappe.model.document import Document


class BioDeviceCommandQueue(Document):
	pass


def enqueue_command(device: str, cmd: dict):
	"""Call this from anywhere in your app (a button handler, a scheduled job, etc.)
	to have a server-initiated command delivered next time the bridge polls for this device."""
	doc = frappe.new_doc("Bio Device Command Queue")
	doc.device = device
	doc.cmd_json = json.dumps(cmd)
	doc.status = "Pending"
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return doc.name
