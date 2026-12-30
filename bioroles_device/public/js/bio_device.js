// Bio Device form script
// Menu structure (per user spec):
//   Actions:         Open Door, Reboot Device
//   Sync From Device: Device Settings, Access Config, Public Message, Sync Time
//   Push To Device:   Device Settings, Access Config, Public Message, Sync Time
//   Advanced:         Clean All Logs, Clean All Users, Demote All Admins, Initialize System, Send Custom Command
// Users tab: enrolled list + Add Users bulk dialog + remove per-row

function _call(method, args, callback) {
	frappe.call({
		method: "bioroles_device.api." + method,
		args: args || {},
		callback: function (r) {
			if (!r.exc) {
				frappe.show_alert({ message: __("Queued"), indicator: "green" });
				if (callback) callback(r);
			}
		},
	});
}

frappe.ui.form.on("Bio Device", {
	refresh(frm) {
		if (frm.is_new()) return;
		const sn = frm.doc.name;

		// ----- Actions -----
		frm.add_custom_button(__("Open Door"), () => _call("open_door", { device: sn }), __("Actions"));
		frm.add_custom_button(__("Reboot Device"), () => {
			frappe.confirm(__("Reboot {0}?", [sn]), () => _call("reboot_device", { device: sn }));
		}, __("Actions"));

		// ----- Sync From Device -----
		frm.add_custom_button(__("Device Settings"), () => _call("sync_devinfo", { device: sn }), __("Sync From Device"));
		frm.add_custom_button(__("Access Config"), () => _call("sync_devlock", { device: sn }), __("Sync From Device"));
		frm.add_custom_button(__("Public Message"), () => _call("sync_public_message", { device: sn }), __("Sync From Device"));
		frm.add_custom_button(__("Sync Time"), () => _call("sync_device_time", { device: sn }), __("Sync From Device"));
		frm.add_custom_button(__("Pull All Users"), () => {
			frappe.confirm(
				__("Ask {0} to dump every enrolled user back to Frappe? May take a minute for devices with many users.", [sn]),
				() => _call("pull_all_users", { device: sn }, () => {
					frappe.show_alert({
						message: __("Queued. Users and credentials will appear as the device replies. Refresh in 30-60 seconds."),
						indicator: "blue",
					});
				})
			);
		}, __("Sync From Device"));

		// ----- Push To Device -----
		frm.add_custom_button(__("Device Settings"), () => _push_devinfo_dialog(frm), __("Push To Device"));
		frm.add_custom_button(__("Access Config"), () => _push_devlock_dialog(frm), __("Push To Device"));
		frm.add_custom_button(__("Public Message"), () => _call("push_public_message", { device: sn }), __("Push To Device"));
		frm.add_custom_button(__("Sync Time"), () => _call("push_device_time", { device: sn }), __("Push To Device"));

		// ----- Advanced -----
		frm.add_custom_button(__("Clean All Logs"), () => {
			frappe.confirm(__("Clear all logs on {0}?", [sn]), () => _call("clean_logs", { device: sn }));
		}, __("Advanced"));
		frm.add_custom_button(__("Clean All Users"), () => {
			frappe.confirm(__("Delete all users on {0}?", [sn]), () => _call("clean_users", { device: sn }));
		}, __("Advanced"));
		frm.add_custom_button(__("Demote All Admins"), () => {
			frappe.confirm(__("Demote all admins on {0}?", [sn]), () => _call("clean_admins", { device: sn }));
		}, __("Advanced"));
		frm.add_custom_button(__("Initialize System"), () => {
			frappe.confirm(__("Factory-reset {0}? Device will reboot.", [sn]), () => _call("init_system", { device: sn }));
		}, __("Advanced"));
		frm.add_custom_button(__("Send Custom Command"), () => _custom_command_dialog(frm), __("Advanced"));

		// ----- Users tab -----
		frm.add_custom_button(__("Add Users"), () => _add_users_dialog(frm), __("Users"));
		frm.add_custom_button(__("Refresh"), () => _render_enrolled_users(frm), __("Users"));

		_render_enrolled_users(frm);
	},
});

// ---------------------------------------------------------------------------
// Push dialogs
// ---------------------------------------------------------------------------

function _push_devinfo_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Push Device Settings"),
		fields: [
			{ fieldname: "volume", fieldtype: "Int", label: "Volume (0-10)" },
			{ fieldname: "language", fieldtype: "Int", label: "Language code" },
			{ fieldname: "reverifytime", fieldtype: "Int", label: "Re-verify time (sec)" },
			{ fieldname: "screensavertime", fieldtype: "Int", label: "Screensaver time (sec)" },
		],
		primary_action_label: __("Push"),
		primary_action(values) {
			d.hide();
			_call("push_devinfo", { device: frm.doc.name, params: JSON.stringify(values) });
		},
	});
	d.show();
}

function _push_devlock_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Push Access Config"),
		fields: [
			{ fieldname: "opendelay", fieldtype: "Int", label: "Door open delay (sec)" },
			{ fieldname: "alarmdelay", fieldtype: "Int", label: "Alarm delay (sec)" },
			{ fieldname: "mutiopen", fieldtype: "Int", label: "Multi-user open (count)" },
		],
		primary_action_label: __("Push"),
		primary_action(values) {
			d.hide();
			_call("push_devlock", { device: frm.doc.name, params: JSON.stringify(values) });
		},
	});
	d.show();
}

function _custom_command_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Send Custom Command"),
		fields: [
			{
				fieldname: "cmd_json",
				fieldtype: "Code",
				options: "JSON",
				label: "JSON payload",
				default: '{"cmd": "getdevinfo"}',
			},
		],
		primary_action_label: __("Send"),
		primary_action(values) {
			d.hide();
			_call("send_custom_command", { device: frm.doc.name, cmd_json: values.cmd_json });
		},
	});
	d.show();
}

// ---------------------------------------------------------------------------
// Users tab — enrolled list
// ---------------------------------------------------------------------------

function _render_enrolled_users(frm) {
	const wrapper = frm.fields_dict.enrolled_users_html;
	if (!wrapper) return;
	frappe.call({
		method: "bioroles_device.api.get_enrolled_users",
		args: { device: frm.doc.name },
		callback: (r) => {
			const rows = r.message || [];
			// Top-of-table action bar: Add + Refresh
			const topBar = `
				<div style="display:flex;gap:8px;margin-bottom:8px;">
					<button class="btn btn-sm btn-primary" id="bdu-add-top">${__("+ Add Users")}</button>
					<button class="btn btn-sm btn-default" id="bdu-refresh-top">${__("Refresh")}</button>
				</div>`;
			if (!rows.length) {
				wrapper.$wrapper.html(`
					${topBar}
					<div class="text-muted" style="padding:1rem;border:1px dashed var(--border-color);border-radius:4px;">
						${__("No users enrolled on this device yet. Use 'Add Users' to enroll some.")}
					</div>
				`);
				wrapper.$wrapper.find("#bdu-add-top").on("click", () => _add_users_dialog(frm));
				wrapper.$wrapper.find("#bdu-refresh-top").on("click", () => _render_enrolled_users(frm));
				return;
			}
			const trs = rows.map((u) => `
				<tr>
					<td style="padding:6px 10px;width:36px;">
						<input type="checkbox" class="bdu-row-check" value="${frappe.utils.escape_html(u.name)}" />
					</td>
					<td style="padding:6px 10px;">${frappe.utils.escape_html(String(u.enrollid || ""))}</td>
					<td style="padding:6px 10px;">${frappe.utils.escape_html(u.user_name || "")}</td>
					<td style="padding:6px 10px;">${frappe.utils.escape_html(u.employee || "")}</td>
					<td style="padding:6px 10px;">${u.enabled ? __("Enabled") : __("Disabled")}</td>
					<td style="padding:6px 10px;">
						<a class="btn btn-xs btn-default" href="/app/bio-device-user/${encodeURIComponent(u.name)}">${__("Open")}</a>
					</td>
				</tr>
			`).join("");
			wrapper.$wrapper.html(`
				${topBar}
				<table class="table table-bordered" style="margin-top:0.5rem;margin-bottom:0.5rem;">
					<thead><tr>
						<th style="width:36px;"><input type="checkbox" id="bdu-check-all" /></th>
						<th>${__("Enrollid")}</th><th>${__("Name")}</th><th>${__("Employee")}</th><th>${__("Status")}</th><th>${__("Actions")}</th>
					</tr></thead>
					<tbody>${trs}</tbody>
				</table>
				<div style="display:flex;gap:8px;">
					<button class="btn btn-sm btn-danger" id="bdu-remove-selected">${__("Remove Selected")}</button>
					<span class="text-muted" style="align-self:center;font-size:0.85em;">${__("Tick rows then click Remove Selected to deassign from this device.")}</span>
				</div>
			`);
			wrapper.$wrapper.find("#bdu-add-top").on("click", () => _add_users_dialog(frm));
			wrapper.$wrapper.find("#bdu-refresh-top").on("click", () => _render_enrolled_users(frm));
			wrapper.$wrapper.find("#bdu-check-all").on("change", function () {
				wrapper.$wrapper.find(".bdu-row-check").prop("checked", this.checked);
			});
			wrapper.$wrapper.find("#bdu-remove-selected").on("click", () => {
				const picked = [];
				wrapper.$wrapper.find(".bdu-row-check:checked").each(function () { picked.push($(this).val()); });
				if (!picked.length) { frappe.msgprint(__("Tick at least one user to remove.")); return; }
				frappe.confirm(
					__("Remove {0} user(s) from {1}?", [picked.length, frm.doc.name]),
					() => {
						frappe.call({
							method: "bioroles_device.api.remove_users_from_device",
							args: { device: frm.doc.name, users: JSON.stringify(picked) },
							callback: (r2) => {
								if (!r2.exc) {
									frappe.show_alert({ message: __("Queued remove for {0} user(s)", [picked.length]), indicator: "orange" });
									_render_enrolled_users(frm);
								}
							},
						});
					}
				);
			});
		},
	});
}

// ---------------------------------------------------------------------------
// Add Users bulk dialog
// ---------------------------------------------------------------------------

function _add_users_dialog(frm) {
	frappe.call({
		method: "bioroles_device.api.list_employees_not_on_device",
		args: { device: frm.doc.name },
		callback: (r) => {
			const employees = r.message || [];
			if (!employees.length) {
				frappe.msgprint(__("All active employees are already enrolled on this device."));
				return;
			}
			const checkboxes = employees.map((e) =>
				`<div style="padding:4px 0;">
					<label style="cursor:pointer;">
						<input type="checkbox" value="${frappe.utils.escape_html(e.name)}" />
						${frappe.utils.escape_html(e.employee_name || e.name)}
						<span class="text-muted">(${frappe.utils.escape_html(e.name)}${e.department ? " - " + frappe.utils.escape_html(e.department) : ""})</span>
					</label>
				</div>`
			).join("");
			const d = new frappe.ui.Dialog({
				title: __("Add Users to {0}", [frm.doc.name]),
				size: "large",
				fields: [
					{
						fieldname: "action",
						fieldtype: "Select",
						label: __("Enrollment mode"),
						options: ["metadata", "remote_enroll", "copy_from_primary"].join("\n"),
						default: "metadata",
						description: __("metadata = just link. remote_enroll = prompt device to enroll fingerprint. copy_from_primary = push existing credentials."),
					},
					{
						fieldname: "list_html",
						fieldtype: "HTML",
						options: `<div style="max-height:400px;overflow-y:auto;border:1px solid var(--border-color);padding:8px;border-radius:4px;">${checkboxes}</div>`,
					},
				],
				primary_action_label: __("Add Selected"),
				primary_action(values) {
					const picked = [];
					d.$wrapper.find("input[type=checkbox]:checked").each(function () { picked.push($(this).val()); });
					if (!picked.length) { frappe.msgprint(__("Pick at least one employee.")); return; }
					d.hide();
					frappe.call({
						method: "bioroles_device.api.bulk_enroll_users",
						args: { device: frm.doc.name, employees: JSON.stringify(picked), action: values.action },
						callback: (r2) => {
							const m = r2.message || {};
							frappe.show_alert({
								message: __("Enrolled: {0}, skipped: {1}, errors: {2}", [
									(m.created || []).length,
									(m.skipped || []).length,
									(m.errors || []).length,
								]),
								indicator: "green",
							});
							_render_enrolled_users(frm);
						},
					});
				},
			});
			d.show();
		},
	});
}
