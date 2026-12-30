# Copyright (c) 2025, Cyross Industries and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class BioDeviceUser(Document):
	"""Person-centric user in the Bioroles device fleet.

	Keyed by enrollid (globally unique). Device assignments live in the
	`assigned_devices` child table, not on the parent. No `device` field.
	"""

	def validate(self):
		# Ensure enrollid is present and unique.
		if self.enrollid is None:
			frappe.throw("Enroll ID is required")

		try:
			enrollid = int(self.enrollid)
		except (TypeError, ValueError):
			frappe.throw(f"Enroll ID must be numeric, got: {self.enrollid!r}")

		# Uniqueness check by enrollid, excluding self.
		conflict = frappe.db.exists(
			"Bio Device User",
			{"enrollid": enrollid, "name": ["!=", self.name or ""]},
		)
		if conflict:
			frappe.throw(
				f"Enroll ID {enrollid} is already assigned to {conflict}. "
				"Each person must have a unique enrollid."
			)
