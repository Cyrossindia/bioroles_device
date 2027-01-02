// Bio Device form script
// Menu structure (post-trim 2027-01-02):
//   Actions:         Open Door, Reboot Device
//   Sync From Device: Device Settings, Access Config, Public Message, Sync Time, Pull All Users
//   Push To Device:   Access Config, Public Message, Push Server Time
//   Advanced:         Clean All Logs, Clean All Users, Demote All Admins, Initialize System, Send Custom Command
// Users tab: enrolled list + Add Users bulk dialog + remove per-row
// Inline Push buttons per section on Details + Network tabs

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
		// Removed: "Push Changed Settings" (redundant -- per-section inline push buttons exist).
		frm.add_custom_button(__("Access Config"), () => _push_devlock_dialog(frm), __("Push To Device"));
		frm.add_custom_button(__("Public Message"), () => _call("push_public_message", { device: sn }), __("Push To Device"));
		frm.add_custom_button(__("Push Server Time"), () => _call("push_device_time", { device: sn }), __("Push To Device"));

		// Apply firmware-aware field visibility: hide fields the device doesn't support.
		_apply_firmware_capabilities(frm);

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

		// Users tab: inline "+ Add Users" / "Refresh" buttons live inside the HTML
		// wrapper (see _render_enrolled_users). No dropdown needed.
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

// ---------------------------------------------------------------------------
// Firmware-aware visibility + Push Changed Settings
// ---------------------------------------------------------------------------

// Fields that only make sense on v2.25+ firmware. Hidden on v1.x devices.
// In addition to this list, the DocType also carries `depends_on` for safety.
const V225_ONLY_FIELDS = [
	// Biometric
	"disable_face", "disable_match", "live_level", "face_wakeup_seconds",
	"palm_enabled", "palm_vein_level", "palm_det_level",
	// UI/Display
	"hide_ip", "key_lock",
	// Door
	"door_sensor_type", "door_firealarmin", "door_interlock", "threat", "access_times",
	// Server
	"use_ntp", "ntp_timezone",
];

function _is_v2(frm) {
	const fw = (frm.doc.firmware || "").toString();
	// Heuristic: firmware string starting with 'V2' or 'v2' -> v2.x family
	return /^v?2/i.test(fw);
}

function _apply_firmware_capabilities(frm) {
	const isV2 = _is_v2(frm);
	V225_ONLY_FIELDS.forEach((fname) => {
		try {
			frm.toggle_display(fname, isV2);
		} catch (e) { /* field not on form */ }
	});
	// Hint for v1.x devices so user knows some things are hidden
	if (!isV2) {
		frm.dashboard.add_comment(
			__("Some advanced settings are hidden because this device's firmware ({0}) doesn't support them.", [frm.doc.firmware || "v1.x"]),
			"blue",
			true
		);
	}
}

// Fields we track as pushable. Order matches DEVINFO_FIELD_MAP server-side.
// Any of these, if dirty (changed in the form since load), will be sent on Push.
const PUSHABLE_FIELDS = [
	// UI
	"volume", "language", "screensavertime", "sleeptime", "screensaver_wakeup",
	"showresulttime", "show_avatar", "show_battery", "label_style", "tts_voice",
	"disable_menu", "hide_privacy", "verifyfail_hint", "hide_ip", "key_lock",
	// Biometric
	"face_match_level", "face_double_check", "live_detect", "mask_threshold",
	"identify_distance", "fp_match_level", "fps_per_user", "wear_mask",
	"palm_enabled", "palm_vein_level", "palm_det_level",
	"disable_face", "disable_match", "live_level", "face_wakeup_seconds",
	// User Policy
	"verifymode", "user_add_enable", "managers", "reverify_time", "reverify_nolock",
	"userid_format", "rfid_free_reg", "rfid_auto_reg", "rfid_module_type",
	"bio_to_card", "bio_verify_waiver", "bio_deletion", "bio_user_deletion", "maintenance_card",
	// Door
	"door_opentime", "door_alarm_time", "door_mutiopen", "door_trycount",
	"door_antipass", "door_password", "multiusers", "timezone_punchs",
	"access_denied_nolog", "outof_notimzone_denied",
	"door_sensor_type", "door_firealarmin", "door_interlock", "threat", "access_times",
	// Time & Attendance
	"date_format", "time_format", "use_dst", "dst_start", "dst_end", "default_shift",
	"saturday_attend", "sunday_attend", "shift_weekend", "shift_weekend_ot",
	"allow_latetime", "allow_earlytime", "auto_sign",
	// Network - LAN
	"lan_ip", "lan_subnet", "lan_gateway", "lan_port", "lan_dhcp",
	// Network - WLAN
	"wlan_enabled", "wlan_dhcp", "wlan_ssid", "wlan_password",
	"wlan_ip", "wlan_subnet", "wlan_gateway",
	// Server
	"server_ip", "server_hostname", "server_port", "use_ntp", "ntp_timezone",
];

function _push_changed_settings(frm) {
	// Collect dirty field values that are in PUSHABLE_FIELDS.
	// frm.doc.__unsaved_fields isn't always populated, so compare current vs __old_doc.
	const old_doc = frm.doc.__islocal ? {} : (frm.doc.__islocal ? {} : (frappe.model.get_doc(frm.doctype, frm.doc.name, true) || {}));
	const changes = {};
	PUSHABLE_FIELDS.forEach((fname) => {
		const cur = frm.doc[fname];
		if (cur === undefined || cur === null || cur === "") return;
		// If form is dirty on this field OR we just want to push the current value, include it.
		// Simpler: compare against the server's last-saved value via frm.doc.__onload or frm._doc_before_save
		// For now: let the user decide — show a dialog listing all dirty/changed fields.
		// A field is "dirty" if frm.is_dirty() is true AND the field is in the dirty set.
	});

	// Simpler path: show a dialog with the current values of pushable fields, let user pick which to push.
	const rows = PUSHABLE_FIELDS
		.filter((fname) => {
			// Only include fields that exist on the form (not hidden by firmware)
			const df = frm.fields_dict[fname];
			if (!df) return false;
			if (df.df && df.df.hidden) return false;
			const v = frm.doc[fname];
			return v !== undefined && v !== null && v !== "";
		})
		.map((fname) => {
			const df = frm.fields_dict[fname];
			const label = (df && df.df && df.df.label) || fname;
			return { fname, label, value: frm.doc[fname] };
		});

	if (!rows.length) {
		frappe.msgprint(__("No settings available to push. Sync from device first or edit a field."));
		return;
	}

	const trs = rows.map((r) => `
		<tr>
			<td style="padding:4px 10px;">
				<input type="checkbox" class="push-row" value="${r.fname}" ${frm.is_dirty() ? "checked" : ""}/>
			</td>
			<td style="padding:4px 10px;"><strong>${frappe.utils.escape_html(r.label)}</strong></td>
			<td style="padding:4px 10px;font-family:monospace;color:#888;">${frappe.utils.escape_html(String(r.value))}</td>
		</tr>
	`).join("");

	const d = new frappe.ui.Dialog({
		title: __("Push Changed Settings to {0}", [frm.doc.name]),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				options: `
					<p class="text-muted">${__("Tick the settings you want to push to the device. Only the ticked values will be sent.")}</p>
					<div style="max-height:400px;overflow-y:auto;border:1px solid var(--border-color);border-radius:4px;">
						<table class="table" style="margin:0;">
							<thead><tr>
								<th style="width:36px;"><input type="checkbox" id="push-check-all" /></th>
								<th>${__("Setting")}</th>
								<th>${__("Current Value")}</th>
							</tr></thead>
							<tbody>${trs}</tbody>
						</table>
					</div>
				`,
			},
		],
		primary_action_label: __("Push Selected"),
		primary_action() {
			const picked = {};
			d.$wrapper.find(".push-row:checked").each(function () {
				const fname = $(this).val();
				picked[fname] = frm.doc[fname];
			});
			if (!Object.keys(picked).length) { frappe.msgprint(__("Nothing ticked.")); return; }
			d.hide();
			frappe.call({
				method: "bioroles_device.api.push_devinfo_diff",
				args: { device: frm.doc.name, changes: JSON.stringify(picked) },
				callback(r) {
					const m = r.message || {};
					if (m.error) {
						frappe.msgprint({ message: m.error, title: __("Push failed"), indicator: "red" });
					} else {
						const pushed = Object.keys(m.pushed || {});
						const skipped = (m.skipped || []).length;
						frappe.show_alert({
							message: __("Queued push of {0} setting(s). {1}", [pushed.length, skipped ? "Skipped: " + skipped : ""]),
							indicator: "green",
						});
					}
				},
			});
		},
	});
	d.show();
	d.$wrapper.find("#push-check-all").on("change", function () {
		d.$wrapper.find(".push-row").prop("checked", this.checked);
	});
}

// ---------------------------------------------------------------------------
// Per-section Push buttons (added as Button fields in bio_device.json)
// Each handler pushes the current values of that section's fields only.
// ---------------------------------------------------------------------------

const SECTION_FIELD_MAP = {
	push_ui_button: {
		label: "UI/Display",
		fields: [
			"volume", "language", "screensavertime", "sleeptime", "screensaver_wakeup",
			"showresulttime", "show_avatar", "show_battery", "label_style", "tts_voice",
			"disable_menu", "hide_privacy", "verifyfail_hint", "hide_ip", "key_lock",
		],
	},
	push_biometric_button: {
		label: "Biometric",
		fields: [
			"face_match_level", "face_double_check", "live_detect", "mask_threshold",
			"identify_distance", "fp_match_level", "fps_per_user", "wear_mask",
			"palm_enabled", "palm_vein_level", "palm_det_level",
			"disable_face", "disable_match", "live_level", "face_wakeup_seconds",
		],
	},
	push_user_policy_button: {
		label: "User/Verification Policy",
		fields: [
			"verifymode", "user_add_enable", "managers", "reverify_time", "reverify_nolock",
			"userid_format", "rfid_free_reg", "rfid_auto_reg", "rfid_module_type",
			"bio_to_card", "bio_verify_waiver", "bio_deletion", "bio_user_deletion", "maintenance_card",
		],
	},
	push_door_button: {
		label: "Door/Access",
		fields: [
			"door_opentime", "door_alarm_time", "door_mutiopen", "door_trycount",
			"door_antipass", "door_password", "multiusers", "timezone_punchs",
			"access_denied_nolog", "outof_notimzone_denied",
			"door_sensor_type", "door_firealarmin", "door_interlock", "threat", "access_times",
		],
	},
	push_ta_button: {
		label: "Time & Attendance",
		fields: [
			"date_format", "time_format", "use_dst", "dst_start", "dst_end", "default_shift",
			"saturday_attend", "sunday_attend", "shift_weekend", "shift_weekend_ot",
			"allow_latetime", "allow_earlytime", "auto_sign",
		],
	},
	push_lan_button: {
		label: "LAN",
		fields: ["lan_ip", "lan_subnet", "lan_gateway", "lan_port", "lan_dhcp"],
	},
	push_wlan_button: {
		label: "WLAN",
		fields: [
			"wlan_enabled", "wlan_dhcp", "wlan_ssid", "wlan_password",
			"wlan_ip", "wlan_subnet", "wlan_gateway",
		],
	},
	push_server_button: {
		label: "Server",
		fields: ["server_ip", "server_hostname", "server_port", "use_ntp", "ntp_timezone"],
	},
};

function _push_section(frm, btn_name) {
	const spec = SECTION_FIELD_MAP[btn_name];
	if (!spec) return;

	// Build the picked set from fields that:
	// - exist on the form
	// - are visible (not hidden by firmware capability)
	// - have a non-empty value
	const rows = spec.fields
		.filter((fname) => {
			const df = frm.fields_dict[fname];
			if (!df) return false;
			if (df.df && df.df.hidden) return false;
			const v = frm.doc[fname];
			return v !== undefined && v !== null && v !== "";
		})
		.map((fname) => {
			const df = frm.fields_dict[fname];
			const label = (df && df.df && df.df.label) || fname;
			return { fname, label, value: frm.doc[fname] };
		});

	if (!rows.length) {
		frappe.msgprint(__("No {0} settings are set. Sync from device first or edit a field.", [spec.label]));
		return;
	}

	const trs = rows.map((r) => `
		<tr>
			<td style="padding:4px 10px;">
				<input type="checkbox" class="push-row" value="${r.fname}" checked />
			</td>
			<td style="padding:4px 10px;"><strong>${frappe.utils.escape_html(r.label)}</strong></td>
			<td style="padding:4px 10px;font-family:monospace;color:#888;">${frappe.utils.escape_html(String(r.value))}</td>
		</tr>
	`).join("");

	const d = new frappe.ui.Dialog({
		title: __("Push {0} Settings to {1}", [spec.label, frm.doc.name]),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				options: `
					<p class="text-muted">${__("All ticked values will be sent to the device. Untick anything you don't want to overwrite.")}</p>
					<div style="max-height:400px;overflow-y:auto;border:1px solid var(--border-color);border-radius:4px;">
						<table class="table" style="margin:0;">
							<thead><tr>
								<th style="width:36px;"><input type="checkbox" id="push-check-all" checked /></th>
								<th>${__("Setting")}</th>
								<th>${__("Current Value")}</th>
							</tr></thead>
							<tbody>${trs}</tbody>
						</table>
					</div>
				`,
			},
		],
		primary_action_label: __("Push to Device"),
		primary_action() {
			const picked = {};
			d.$wrapper.find(".push-row:checked").each(function () {
				const fname = $(this).val();
				picked[fname] = frm.doc[fname];
			});
			if (!Object.keys(picked).length) { frappe.msgprint(__("Nothing ticked.")); return; }
			d.hide();
			frappe.call({
				method: "bioroles_device.api.push_devinfo_diff",
				args: { device: frm.doc.name, changes: JSON.stringify(picked) },
				callback(r) {
					const m = r.message || {};
					if (m.error) {
						frappe.msgprint({ message: m.error, title: __("Push failed"), indicator: "red" });
					} else {
						const pushed = Object.keys(m.pushed || {});
						frappe.show_alert({
							message: __("Queued push of {0} {1} setting(s)", [pushed.length, spec.label]),
							indicator: "green",
						});
					}
				},
			});
		},
	});
	d.show();
	d.$wrapper.find("#push-check-all").on("change", function () {
		d.$wrapper.find(".push-row").prop("checked", this.checked);
	});
}

// Wire every section button to _push_section
Object.keys(SECTION_FIELD_MAP).forEach((btn_name) => {
	frappe.ui.form.on("Bio Device", btn_name, (frm) => _push_section(frm, btn_name));
});
