// Bio Device User form script — person-centric (enrollid = unique identifier)
// Menus (post-trim 2027-01-02):
//   Sync From Device: Credential, Access Schedule, Profile Note
//   Push To Device:   Credential, Access Schedule, Profile Note, Enable/Disable toggle
//   Advanced:         Trigger Remote Enrollment, Delete User from Device, Delete Access Schedule
// Devices tab: list of assigned_devices with Add / Remove actions

function _bdu_call(method, args, callback) {
	frappe.call({
		method: "bioroles_device.api." + method,
		args: args || {},
		callback(r) {
			if (!r.exc) {
				frappe.show_alert({ message: __("Queued"), indicator: "green" });
				if (callback) callback(r);
			}
		},
	});
}

function _pick_device_dialog(frm, title, onPick) {
	const devices = (frm.doc.assigned_devices || []).map((r) => r.device).filter(Boolean);
	if (!devices.length) {
		frappe.msgprint(__("This user is not assigned to any device yet. Add one in the Devices tab first."));
		return;
	}
	if (devices.length === 1) { onPick(devices[0]); return; }
	const d = new frappe.ui.Dialog({
		title: __(title),
		fields: [
			{ fieldname: "device", fieldtype: "Select", label: __("Device"), options: devices.join("\n"), reqd: 1, default: devices[0] },
		],
		primary_action_label: __("Go"),
		primary_action(values) { d.hide(); onPick(values.device); },
	});
	d.show();
}

frappe.ui.form.on("Bio Device User", {
	refresh(frm) {
		if (frm.is_new()) return;
		const enrollid = frm.doc.enrollid;

		// ----- Sync From Device -----
		// Removed: "User Name" (name is already stored in Frappe, rarely useful to re-pull).
		frm.add_custom_button(__("Credential"), () => {
			_pick_device_dialog(frm, "Sync Credential from", (device) => _credential_pick(device, enrollid, "user_get_info"));
		}, __("Sync From Device"));

		frm.add_custom_button(__("Access Schedule"), () => {
			_pick_device_dialog(frm, "Sync Access Schedule from", (device) =>
				_bdu_call("user_get_access", { device, enrollid })
			);
		}, __("Sync From Device"));

		frm.add_custom_button(__("Profile Note"), () => {
			_pick_device_dialog(frm, "Sync Profile Note from", (device) =>
				_bdu_call("user_get_profile", { device, enrollid })
			);
		}, __("Sync From Device"));

		// ----- Push To Device -----
		frm.add_custom_button(__("Credential"), () => {
			_pick_device_dialog(frm, "Push Credential to", (device) => _push_credential_dialog(frm, device));
		}, __("Push To Device"));

		frm.add_custom_button(__("Access Schedule"), () => {
			_pick_device_dialog(frm, "Push Access Schedule to", (device) => _push_access_dialog(frm, device));
		}, __("Push To Device"));

		frm.add_custom_button(__("Profile Note"), () => {
			_pick_device_dialog(frm, "Push Profile Note to", (device) => _push_profile_dialog(frm, device));
		}, __("Push To Device"));

		// Status toggle: one smart button that reads the current Enabled checkbox value
		// and pushes the opposite state. Replaces the old separate Enable/Disable dropdown.
		const isEnabled = !!frm.doc.enabled;
		frm.add_custom_button(
			isEnabled ? __("Disable User on Devices") : __("Enable User on Devices"),
			() => {
				const nextState = isEnabled ? 0 : 1;
				frappe.confirm(
					__("{0} this user on all assigned devices?", [isEnabled ? __("Disable") : __("Enable")]),
					() => {
						_bdu_call("user_enable", { user_name: frm.doc.name, enabled: nextState }, () => {
							// Reflect new state on the form
							frm.set_value("enabled", nextState);
							frm.save();
						});
					}
				);
			},
			__("Push To Device")
		);

		// ----- Advanced -----
		frm.add_custom_button(__("Trigger Remote Enrollment"), () => {
			_pick_device_dialog(frm, "Remote enroll on", (device) => _remote_enroll_dialog(frm, device));
		}, __("Advanced"));

		// Replaces "Delete Credential (single)" with a full user delete from a device.
		frm.add_custom_button(__("Delete User from Device"), () => {
			_pick_device_dialog(frm, "Delete user from", (device) => {
				frappe.confirm(
					__("Delete this user (enrollid {0}) completely from {1}? This removes name and all credentials.", [enrollid, device]),
					() => _bdu_call("user_delete", { device, enrollid, backupnum: 13 })
				);
			});
		}, __("Advanced"));

		frm.add_custom_button(__("Delete Access Schedule"), () => {
			_pick_device_dialog(frm, "Delete access schedule from", (device) => {
				frappe.confirm(__("Delete access schedule on {0}?", [device]), () =>
					_bdu_call("user_delete_access", { device, enrollid })
				);
			});
		}, __("Advanced"));

		// Devices tab: inline "+ Add to Device" / "Refresh" buttons live inside the
		// HTML wrapper (see _render_assigned_devices). No dropdown needed.
		_render_assigned_devices(frm);
	},
});

// ---------------------------------------------------------------------------
// Devices tab -- render assigned_devices as checkbox table with bulk remove
// ---------------------------------------------------------------------------

function _render_assigned_devices(frm) {
	const wrapper = frm.fields_dict.devices_html;
	if (!wrapper) return;
	const rows = frm.doc.assigned_devices || [];

	const topBar = `
		<div style="display:flex;gap:8px;margin-bottom:8px;">
			<button class="btn btn-sm btn-primary" id="bdu-dev-add-top">${__("+ Add to Device")}</button>
			<button class="btn btn-sm btn-default" id="bdu-dev-refresh-top">${__("Refresh")}</button>
		</div>`;

	if (!rows.length) {
		wrapper.$wrapper.html(`
			${topBar}
			<div class="text-muted" style="padding:1rem;border:1px dashed var(--border-color);border-radius:4px;">
				${__("This user is not on any device yet. Use 'Add to Device' to assign one.")}
			</div>
		`);
		wrapper.$wrapper.find("#bdu-dev-add-top").on("click", () => _add_to_device_dialog(frm));
		wrapper.$wrapper.find("#bdu-dev-refresh-top").on("click", () => _render_assigned_devices(frm));
		return;
	}

	const trs = rows.map((r) => `
		<tr>
			<td style="padding:6px 10px;width:36px;">
				<input type="checkbox" class="bdu-dev-check" value="${frappe.utils.escape_html(r.device || '')}" />
			</td>
			<td style="padding:6px 10px;">${frappe.utils.escape_html(r.device || "")}</td>
			<td style="padding:6px 10px;">${frappe.utils.escape_html(r.status || "")}</td>
			<td style="padding:6px 10px;">${r.pushed_at ? frappe.datetime.str_to_user(r.pushed_at) : ""}</td>
			<td style="padding:6px 10px;">
				<a class="btn btn-xs btn-default" href="/app/bio-device/${encodeURIComponent(r.device || '')}">${__("Open")}</a>
			</td>
		</tr>
	`).join("");

	wrapper.$wrapper.html(`
		${topBar}
		<table class="table table-bordered" style="margin-top:0.5rem;margin-bottom:0.5rem;">
			<thead><tr>
				<th style="width:36px;"><input type="checkbox" id="bdu-dev-check-all" /></th>
				<th>${__("Device")}</th><th>${__("Status")}</th><th>${__("Pushed At")}</th><th>${__("Actions")}</th>
			</tr></thead>
			<tbody>${trs}</tbody>
		</table>
		<div style="display:flex;gap:8px;">
			<button class="btn btn-sm btn-danger" id="bdu-dev-remove-selected">${__("Remove Selected")}</button>
			<span class="text-muted" style="align-self:center;font-size:0.85em;">${__("Tick rows then click Remove Selected to unassign from those devices.")}</span>
		</div>
	`);

	wrapper.$wrapper.find("#bdu-dev-add-top").on("click", () => _add_to_device_dialog(frm));
	wrapper.$wrapper.find("#bdu-dev-refresh-top").on("click", () => _render_assigned_devices(frm));
	wrapper.$wrapper.find("#bdu-dev-check-all").on("change", function () {
		wrapper.$wrapper.find(".bdu-dev-check").prop("checked", this.checked);
	});
	wrapper.$wrapper.find("#bdu-dev-remove-selected").on("click", () => {
		const picked = [];
		wrapper.$wrapper.find(".bdu-dev-check:checked").each(function () { picked.push($(this).val()); });
		if (!picked.length) { frappe.msgprint(__("Tick at least one device to remove.")); return; }
		frappe.confirm(
			__("Unassign user from {0} device(s)?", [picked.length]),
			() => {
				frappe.call({
					method: "bioroles_device.api.unassign_user_from_devices",
					args: { user_name: frm.doc.name, devices: JSON.stringify(picked) },
					callback: (r2) => {
						if (!r2.exc) {
							frappe.show_alert({ message: __("Queued unassign for {0} device(s)", [picked.length]), indicator: "orange" });
							frm.reload_doc();
						}
					},
				});
			}
		);
	});
}

// ---------------------------------------------------------------------------
// Credential helpers
// ---------------------------------------------------------------------------

function _credential_pick(device, enrollid, method) {
	const d = new frappe.ui.Dialog({
		title: __("Pick credential slot"),
		fields: [
			{ fieldname: "backupnum", fieldtype: "Int", label: __("backupnum"), reqd: 1, default: 0, description: "0-9 FP, 10 PWD, 11 Card, 20-27 Face, 30-37 Palm, 50 Photo" },
		],
		primary_action_label: __("Sync"),
		primary_action(values) {
			d.hide();
			_bdu_call(method, { device, enrollid, backupnum: values.backupnum });
		},
	});
	d.show();
}

function _push_credential_dialog(frm, device) {
	const d = new frappe.ui.Dialog({
		title: __("Push Credential to {0}", [device]),
		fields: [
			{ fieldname: "backupnum", fieldtype: "Int", label: __("backupnum"), reqd: 1, default: 11 },
			{ fieldname: "record", fieldtype: "Data", label: __("Record (card no / password / template)"), reqd: 1 },
			{ fieldname: "admin", fieldtype: "Int", label: __("Admin level"), default: 0 },
		],
		primary_action_label: __("Push"),
		primary_action(values) {
			d.hide();
			_bdu_call("user_set_info", {
				device, enrollid: frm.doc.enrollid,
				backupnum: values.backupnum, record: values.record,
				admin: values.admin, name: frm.doc.user_name,
			});
		},
	});
	d.show();
}

function _push_access_dialog(frm, device) {
	const d = new frappe.ui.Dialog({
		title: __("Push Access Schedule to {0}", [device]),
		fields: [
			{ fieldname: "weekzone", fieldtype: "Int", label: __("Week zone"), reqd: 1, default: 1 },
			{ fieldname: "group", fieldtype: "Int", label: __("Group"), default: 0 },
			{ fieldname: "starttime", fieldtype: "Data", label: __("Start date (YYYY-MM-DD)"), reqd: 1 },
			{ fieldname: "endtime", fieldtype: "Data", label: __("End date (YYYY-MM-DD)"), reqd: 1 },
			{ fieldname: "weekzone2", fieldtype: "Int", label: __("Week zone 2 (optional)") },
			{ fieldname: "weekzone3", fieldtype: "Int", label: __("Week zone 3 (optional)") },
			{ fieldname: "weekzone4", fieldtype: "Int", label: __("Week zone 4 (optional)") },
		],
		primary_action_label: __("Push"),
		primary_action(values) {
			d.hide();
			_bdu_call("user_set_access", { device, enrollid: frm.doc.enrollid, ...values });
		},
	});
	d.show();
}

function _push_profile_dialog(frm, device) {
	const d = new frappe.ui.Dialog({
		title: __("Push Profile Note to {0}", [device]),
		fields: [{ fieldname: "profile", fieldtype: "Small Text", label: __("Profile text"), default: frm.doc.user_profile_note || "" }],
		primary_action_label: __("Push"),
		primary_action(values) {
			d.hide();
			_bdu_call("user_set_profile", { device, enrollid: frm.doc.enrollid, profile: values.profile });
		},
	});
	d.show();
}

function _remote_enroll_dialog(frm, device) {
	const d = new frappe.ui.Dialog({
		title: __("Trigger Remote Enrollment on {0}", [device]),
		fields: [
			{ fieldname: "backupnum", fieldtype: "Int", label: __("backupnum (0-9 FP, 11 Card, 20-27 Face)"), reqd: 1, default: 0 },
			{ fieldname: "admin", fieldtype: "Int", label: __("Admin level (0=normal, 10=admin)"), default: 0 },
		],
		primary_action_label: __("Prompt Device"),
		primary_action(values) {
			d.hide();
			_bdu_call("user_remote_enroll", {
				device, enrollid: frm.doc.enrollid,
				backupnum: values.backupnum, admin: values.admin, name: frm.doc.user_name,
			});
		},
	});
	d.show();
}

function _delete_credential_dialog(frm, device) {
	const d = new frappe.ui.Dialog({
		title: __("Delete Credential from {0}", [device]),
		fields: [{ fieldname: "backupnum", fieldtype: "Int", label: __("backupnum (13 = delete all)"), reqd: 1, default: 13 }],
		primary_action_label: __("Delete"),
		primary_action(values) {
			d.hide();
			frappe.confirm(__("Delete credential slot {0} on {1}?", [values.backupnum, device]), () =>
				_bdu_call("user_delete", { device, enrollid: frm.doc.enrollid, backupnum: values.backupnum })
			);
		},
	});
	d.show();
}

// ---------------------------------------------------------------------------
// Devices tab -- add to another device
// ---------------------------------------------------------------------------

function _add_to_device_dialog(frm) {
	const employee = frm.doc.employee;
	frappe.call({
		method: "bioroles_device.api.list_devices_not_assigned_to_employee",
		args: { employee: employee || "" },
		callback: (r) => {
			let devices = r.message || [];
			if (!devices.length && !employee) {
				// If no employee is set, fall back to a plain Bio Device list
				frappe.db.get_list("Bio Device", { fields: ["name", "model_name", "status"], limit: 100 }).then((all) => {
					if (!all.length) { frappe.msgprint(__("No devices available.")); return; }
					_render_add_to_device(frm, all);
				});
				return;
			}
			if (!devices.length) { frappe.msgprint(__("This employee is already enrolled on every device.")); return; }
			_render_add_to_device(frm, devices);
		},
	});
}

function _render_add_to_device(frm, devices) {
	const d = new frappe.ui.Dialog({
		title: __("Add to Another Device"),
		fields: [
			{ fieldname: "device", fieldtype: "Select", label: __("Device"), options: devices.map((x) => x.name).join("\n"), reqd: 1 },
			{
				fieldname: "action",
				fieldtype: "Select",
				label: __("Mode"),
				options: ["metadata", "remote_enroll", "copy_from_primary"].join("\n"),
				default: "copy_from_primary",
			},
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			d.hide();
			frappe.call({
				method: "bioroles_device.api.assign_user_to_devices",
				args: { user_name: frm.doc.name, devices: JSON.stringify([values.device]) },
				callback: () => {
					frappe.show_alert({ message: __("Added to {0}", [values.device]), indicator: "green" });
					frm.reload_doc();
				},
			});
		},
	});
	d.show();
}
