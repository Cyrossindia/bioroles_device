// =============================================================================
// bio_device.js  (S2 rewrite -- multi-device, person-centric)
// -----------------------------------------------------------------------------
// Single source of truth for the Bio Device form client script.
// Renders the Users tab from assigned_devices (not from the old device Link
// field on Bio Device User, which is gone).
// =============================================================================

frappe.ui.form.on("Bio Device", {
    refresh(frm) {
        if (frm.is_new()) return;

        // --- Action dropdown (device-wide commands) ---------------------------
        frm.add_custom_button(__("Open Door"), () => {
            frappe.prompt(
                [{fieldname: "door_num", label: "Door Number (1-4, blank = all)", fieldtype: "Int"}],
                (vals) => call("open_door", {device: frm.doc.name, door_num: vals.door_num}, "Open Door queued."),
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

        // --- Users tab --------------------------------------------------------
        render_users_tab(frm);
    },
});

function call(method, args, success_msg) {
    frappe.call({
        method: "bioroles_device.api." + method,
        args: args,
        freeze: true,
        callback: () => {
            if (success_msg) frappe.show_alert({message: __(success_msg), indicator: "green"}, 5);
        },
    });
}

function render_users_tab(frm) {
    const target = frm.fields_dict.enrolled_users_html || frm.fields_dict.users_html;
    // Users tab HTML field is "users_html" per the new Bio Device JSON.
    // (If you kept the Phase 4 field "enrolled_users_html" for backward compat, we fall back.)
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
                    No users on this device. Click <b>+ Add Users</b> to assign existing people, or enroll someone directly at the device.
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
                const selected = target.$wrapper.find(".bd-row:checked").map(function () {
                    return $(this).data("name");
                }).get();
                if (!selected.length) {
                    frappe.msgprint(__("Select at least one user."));
                    return;
                }
                frappe.confirm(
                    __("Remove {0} user(s) from this device?", [selected.length]),
                    () => {
                        frappe.call({
                            method: "bioroles_device.api.remove_users_from_device",
                            args: { device: frm.doc.name, user_names: JSON.stringify(selected) },
                            freeze: true,
                            callback: (r) => {
                                const res = r.message || {};
                                frappe.show_alert({
                                    message: __("Removed {0}, skipped {1}", [(res.removed||[]).length, (res.skipped||[]).length]),
                                    indicator: "green",
                                }, 5);
                                render_users_tab(frm);
                            },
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
                frappe.msgprint(__("Every existing user is already on this device, or no users exist yet. Enroll someone at a device first."));
                return;
            }

            const d = new frappe.ui.Dialog({
                title: __("Add Users to {0}", [frm.doc.name]),
                size: "large",
                fields: [{ fieldname: "picker_html", fieldtype: "HTML" }],
                primary_action_label: __("Add Selected"),
                primary_action: () => {
                    const selected = d.$wrapper.find(".bd-pick:checked").map(function () {
                        return $(this).data("name");
                    }).get();
                    if (!selected.length) { frappe.msgprint(__("Select at least one user.")); return; }
                    frappe.call({
                        method: "bioroles_device.api.add_users_to_device",
                        args: { device: frm.doc.name, user_names: JSON.stringify(selected) },
                        freeze: true,
                        callback: (r) => {
                            const res = r.message || {};
                            frappe.show_alert({
                                message: __("Added {0}, skipped {1}", [(res.added||[]).length, (res.skipped||[]).length]),
                                indicator: "green",
                            }, 5);
                            d.hide();
                            render_users_tab(frm);
                        },
                    });
                },
            });

            let picker = `<table class="table table-bordered table-condensed" style="font-size:13px">
                <thead><tr>
                    <th style="width:30px"><input type="checkbox" id="bd-pick-all"></th>
                    <th>Enroll ID</th>
                    <th>Display Name</th>
                </tr></thead><tbody>`;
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
