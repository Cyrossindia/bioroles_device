import frappe
from frappe.model.document import Document


class BioDeviceLog(Document):
	def before_insert(self):
		self.is_door_event = 1 if (self.enrollid or 0) == 0 else 0
