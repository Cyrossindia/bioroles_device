// =============================================================================
// bio_device.js  (restored dropdowns + Users tab)
// =============================================================================

frappe.ui.form.on("Bio Device", {
    refresh(frm) {
        if (frm.is_new()) return;

        const call = (method, args, msg) => {
            frappe.call({
                method: "bioroles_device.api." + method,
                args: args,
                freeze: true,
                callback: () => {
                    if (msg) frappe.show_alert({message: __(msg), indicator: "green"}, 5);
                },
            });
        };

        // ---- Actions ------------------------------------------------------
        frm.add_custom_button(__("Open Door"), () => {
            frappe.prompt(
                [{fieldname: "door_num", label: "Door Number (1-4, blank = all)", fieldtype: "Int"}],
                (v) => call("open_door", {device: frm.doc.name, door_num: v.door_num}, "Open Door queued."),
                __("Open Door"), __("Queue")
            );
        }, __("Actions"));
        frm.add_custom_button(__("Reboot Device"), () => {
            frappe.confirm(__("Reboot this device now?"),
                () => call("reboot_device", {device: frm.doc.name}, "Reboot queued."));
        }, __("Actions"));
        frm.add_custom_button(__("Push Server Time"), () => {
            call("push_device_time", {device: frm.doc.name}, "Time push queued.");
        }, __("Actions"));
        frm.add_custom_button(__("Sync Time From Device"), () => {
            call("sync_device_time", {device: frm.doc.name}, "Time sync queued.");
        }, __("Actions"));

        // ---- Sync From Device --------------------------------------------
        frm.add_custom_button(__("Device Settings"), () => {
            call("sync_devinfo", {device: frm.doc.name}, "Device Settings sync queued.");
        }, __("Sync From Device"));
        frm.add_custom_button(__("Access Config"), () => {
            call("sync_devlock", {device: frm.doc.name}, "Access Config sync queued.");
        }, __("Sync From Device"));
        frm.add_custom_button(__("Public Message"), () => {
            call("sync_public_message", {device: frm.doc.name}, "Public Message sync queued.");
        }, __("Sync From Device"));

        // ---- Push To Device ----------------------------------------------
        frm.add_custom_button(__("Device Settings"), () => {
            frappe.prompt([
                {fieldname: "volume", label: "Volume (0-10)", fieldtype: "Int", default: 6},
                {fieldname: "screensaver", label: "Screensaver Timeout (sec)", fieldtype: "Int"},
                {fieldname: "verify_mode", label: "Verify Mode (0-4)", fieldtype: "Int", default: 0},
                {fieldname: "user_fp_num", label: "FP per user (1-10)", fieldtype: "Int", default: 3},
                {fieldname: "sleep_mode", label: "Sleep Mode (0/1)", fieldtype: "Int", default: 0},
                {fieldname: "reverify_time", label: "Re-verify Delay (min)", fieldtype: "Int", default: 0},
            ], (v) => {
                const params = Object.fromEntries(Object.entries(v).filter(([k, val]) => val !== undefined && val !== ""));
                call("push_devinfo", {device: frm.doc.name, params: JSON.stringify(params)}, "Device Settings push queued.");
            }, __("Push Device Settings"), __("Queue"));
        }, __("Push To Device"));
        frm.add_custom_button(__("Access Config"), () => {
            frappe.prompt([
                {fieldname: "open_delay", label: "Door Open Delay (sec)", fieldtype: "Int", default: 5},
                {fieldname: "door_sensor", label: "Door Sensor (0=off, 1=NC, 2=NO)", fieldtype: "Int", default: 0},
                {fieldname: "alarm_delay", label: "Alarm Delay (min)", fieldtype: "Int", default: 10},
                {fieldname: "antpass", label: "Anti-pass (0=off, 1=In, 2=Out, 3=Two-way)", fieldtype: "Int", default: 0},
                {fieldname: "try_alarm", label: "Wrong-attempt alarm threshold", fieldtype: "Int", default: 0},
                {fieldname: "wg_format", label: "Wiegand Format (0=26bit, 1=34bit)", fieldtype: "Int", default: 0},
                {fieldname: "wg_output", label: "Wiegand Output (0-2)", fieldtype: "Int", default: 0},
            ], (v) => {
                const params = Object.fromEntries(Object.entries(v).filter(([k, val]) => val !== undefined && val !== ""));
                call("push_devlock", {device: frm.doc.name, params: JSON.stringify(params)}, "Access Config push queued.");
            }, __("Push Access Config"), __("Queue"));
        }, __("Push To Device"));
        frm.add_custom_button(__("Public Message"), () => {
            frappe.prompt(
                [{fieldname: "message", label: "Message (max 200 bytes)", fieldtype: "Small Text", reqd: 1}],
                (v) => call("push_public_message", {device: frm.doc.name, message: v.message}, "Public Message push queued."),
                __("Push Public Message"), __("Queue")
            );
        }, __("Push To Device"));

        // ---- Danger Zone --------------------------------------------------
        frm.add_custom_button(__("Clean All Logs"), () => {
            frappe.confirm(
                __("Delete every attendance/access log on this device? Logs already in Frappe are kept."),
                () => call("clean_logs", {device: frm.doc.name}, "Clean logs queued.")
            );
        }, __("Danger Zone"));
        frm.add_custom_button(__("Clean All Users"), () => {
            frappe.confirm(
                __("Delete EVERY user from this device? Frappe records are NOT deleted but the device will not recognise anyone."),
                () => call("clean_users", {device: frm.doc.name}, "Clean users queued.")
            );
        }, __("Danger Zone"));
        frm.add_custom_button(__("Initialize System"), () => {
            frappe.confirm(
                __("FULLY wipe users + logs on the device? Settings are kept. This is destructive."),
                () => call("init_system", {device: frm.doc.name}, "Init system queued.")
            );
        }, __("Danger Zone"));

        // ---- Advanced -----------------------------------------------------
        frm.add_custom_button(__("Send Custom Command"), () => {
            frappe.prompt(
                [{
                    fieldname: "cmd_json",
                    label: "Raw JSON Command",
                    fieldtype: "Code",
                    options: "JSON",
                    reqd: 1,
                    description: 'Example: {"cmd":"opendoor","doornum":1}',
                }],
                (v) => call("send_custom_command", {device: frm.doc.name, cmd_json: v.cmd_json}, "Custom command queued."),
                __("Send Custom Command"), __("Queue")
            );
        }, __("Advanced"));

        // ---- Users tab ----------------------------------------------------
        render_users_tab(frm);
    },
});

function render_users_tab(frm) {
    const target = frm.fields_dict.enrolled_users_html || frm.fields_dict.users_html;
    if (!target) return;
    target.$wrapper.html(`<p class="text-muted" style="padding:12px">Loadingâ€¦</p>`);

    frappe.call({
        method: "bioroles_device.api.get_enrolled_users",
        args: { device: frm.doc.name },
        callback: (r) => {
            const rows = r.message || [];
            const count = rows.length;

            let html = `
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px">
                    <div style="font-size:13px"><b>${count}</b> user${count === 1 ? "" : "s"} on this device</div>
                    <div style="display:flex; gap:6px">
                        <button class="btn btn-sm btn-default" id="bd-refresh">Refresh list</button>
                        <button class="btn btn-sm btn-primary" id="bd-add">+ Add Users</button>
                    </div>
                </div>`;

            if (count === 0) {
                html += `<div style="padding:20px;text-align:center" class="text-muted">
                    No users on this device. Click <b>+ Add Users</b> or enroll at the device.
                </div>`;
            } else {
                html += `
                    <table class="table table-bordered table-condensed" style="font-size:13px">
                        <thead><tr>
                            <th style="width:30px"><input type="checkbox" id="bd-select-all"></th>
                            <th>Enroll ID</th>
                            <th>Display Name</th>
                            <th>Status</th>
                            <th>Enabled</th>
                            <th style="width:60px"></th>
                        </tr></thead>
                        <tbody>`;
                rows.forEach(u => {
                    const link = `/app/bio-device-user/${encodeURIComponent(u.name)}`;
                    html += `<tr>
                        <td><input type="checkbox" class="bd-row" data-name="${frappe.utils.escape_html(u.name)}"></td>
                        <td>${u.enrollid || ""}</td>
                        <td>${frappe.utils.escape_html(u.user_name || "")}</td>
                        <td>${frappe.utils.escape_html(u.status || "")}</td>
                        <td>${u.enabled ? "âœ“" : "âœ—"}</td>
                        <td><a href="${link}" class="btn btn-xs btn-default">Open</a></td>
                    </tr>`;
                });
                html += `</tbody></table>
                    <button class="btn btn-sm btn-danger" id="bd-remove" style="margin-top:8px">Remove selected from this device</button>`;
            }
            target.$wrapper.html(html);

            target.$wrapper.find("#bd-refresh").on("click", () => render_users_tab(frm));
            target.$wrapper.find("#bd-add").on("click", () => open_add_users_dialog(frm));
            target.$wrapper.find("#bd-select-all").on("change", function () {
                target.$wrapper.find(".bd-row").prop("checked", this.checked);
            });
            target.$wrapper.find("#bd-remove").on("click", function () {
                const selected = target.$wrapper.find(".bd-row:checked").map(function () { return $(this).data("name"); }).get();
                if (!selected.length) { frappe.msgprint(__("Select at least one user.")); return; }
                frappe.confirm(
                    __("Remove {0} user(s) from this device?", [selected.length]),
                    () => {
                        frappe.call({
                            method: "bioroles_device.api.remove_users_from_device",
                            args: { device: frm.doc.name, user_names: JSON.stringify(selected) },
                            freeze: true,
                            callback: () => { render_users_tab(frm); },
                        });
                    }
                );
            });
        },
    });
}

function open_add_users_dialog(frm) {
    frappe.call({
        method: "bioroles_device.api.get_users_not_on_device",
        args: { device: frm.doc.name },
        callback: (r) => {
            const candidates = r.message || [];
            if (!candidates.length) {
                frappe.msgprint(__("Every existing user is already on this device, or no users exist yet."));
                return;
            }
            const d = new frappe.ui.Dialog({
                title: __("Add Users to {0}", [frm.doc.name]),
                size: "large",
                fields: [{ fieldname: "picker_html", fieldtype: "HTML" }],
                primary_action_label: __("Add Selected"),
                primary_action: () => {
                    const selected = d.$wrapper.find(".bd-pick:checked").map(function () { return $(this).data("name"); }).get();
                    if (!selected.length) { frappe.msgprint(__("Select at least one user.")); return; }
                    frappe.call({
                        method: "bioroles_device.api.add_users_to_device",
                        args: { device: frm.doc.name, user_names: JSON.stringify(selected) },
                        freeze: true,
                        callback: () => { d.hide(); render_users_tab(frm); },
                    });
                },
            });
            let picker = `<table class="table table-bordered table-condensed" style="font-size:13px">
                <thead><tr><th style="width:30px"><input type="checkbox" id="bd-pick-all"></th><th>Enroll ID</th><th>Display Name</th></tr></thead><tbody>`;
            candidates.forEach(c => {
                picker += `<tr>
                    <td><input type="checkbox" class="bd-pick" data-name="${frappe.utils.escape_html(c.name)}"></td>
                    <td>${c.enrollid || ""}</td>
                    <td>${frappe.utils.escape_html(c.user_name || "")}</td>
                </tr>`;
            });
            picker += `</tbody></table>`;
            d.fields_dict.picker_html.$wrapper.html(picker);
            d.$wrapper.find("#bd-pick-all").on("change", function () {
                d.$wrapper.find(".bd-pick").prop("checked", this.checked);
            });
            d.show();
        },
    });
}
