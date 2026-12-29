// Bio Device User form: buttons for all user-scoped commands in the WEBSOCKET+JSON protocol.
// The record's `device` and `enrollid` fields provide the context for every action -- you don't
// have to fill them in.

frappe.ui.form.on("Bio Device User", {
    refresh(frm) {
        if (frm.is_new()) return;
        const device = frm.doc.device;
        const enrollid = frm.doc.enrollid;
        if (!device || !enrollid) return;

        const enqueue = (method, args, {confirmMsg, successMsg} = {}) => {
            const doIt = () => {
                frappe.call({
                    method: `bioroles_device.api.${method}`,
                    args: {device, enrollid, ...args},
                    freeze: true,
                    freeze_message: __("Queueing…"),
                    callback: (r) => {
                        if (r.message !== undefined) {
                            frappe.show_alert({
                                message: successMsg || __("Queued. Will apply on the device's next contact."),
                                indicator: "green",
                            }, 5);
                        }
                    },
                });
            };
            if (confirmMsg) frappe.confirm(confirmMsg, doIt);
            else doIt();
        };

        const prompt = (title, fields, method, opts) => {
            frappe.prompt(fields, (vals) => enqueue(method, vals, opts), title, __("Queue"));
        };

        // ---- Sync From Device: pull the device's current view of this user ----
        frm.add_custom_button(__("User Name"), () => {
            enqueue("user_get_name", {}, {successMsg: __("Requested name. Reply will appear in Command Queue.")});
        }, __("Sync From Device"));

        frm.add_custom_button(__("Credential"), () => {
            prompt(__("Get Credential Info"),
                [{fieldname: "backupnum", label: "Backup Num",
                  fieldtype: "Select",
                  options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n20\n21\n22\n23\n24\n25\n26\n27\n30\n31\n32\n33\n34\n35\n36\n37\n50",
                  default: "0",
                  description: "0-9 fp slot, 10 pwd, 11 card, 20-27 face, 30-37 palm, 50 photo",
                  reqd: 1}],
                "user_get_info");
        }, __("Sync From Device"));

        frm.add_custom_button(__("Access Schedule"), () => {
            enqueue("user_get_access", {}, {successMsg: __("Requested access schedule.")});
        }, __("Sync From Device"));

        frm.add_custom_button(__("Profile Note"), () => {
            enqueue("user_get_profile", {}, {successMsg: __("Requested profile note.")});
        }, __("Sync From Device"));

        // ---- Push To Device: send things from Frappe to the device ----
        frm.add_custom_button(__("Rename"), () => {
            prompt(__("Rename User on Device"),
                [{fieldname: "name", label: "New Name", fieldtype: "Data", reqd: 1,
                  default: frm.doc.user_name || ""}],
                "user_set_name");
        }, __("Push To Device"));

        frm.add_custom_button(__("Credential"), () => {
            prompt(__("Push Credential to Device"),
                [
                    {fieldname: "backupnum", label: "Backup Num", fieldtype: "Int", reqd: 1,
                     description: "0-9 fp, 10 pwd, 11 card, 20-27 face, 30-37 palm, 50 photo"},
                    {fieldname: "record", label: "Record", fieldtype: "Long Text", reqd: 1,
                     description: "Template string for fp/face/palm/photo, numeric for card/pwd"},
                    {fieldname: "admin", label: "Role (0 normal / 1 admin / 2 super)",
                     fieldtype: "Int", default: 0},
                ],
                "user_set_info");
        }, __("Push To Device"));

        frm.add_custom_button(__("Access Schedule"), () => {
            prompt(__("Push Access Schedule"),
                [
                    {fieldname: "weekzone", label: "Week Zone (door 1)", fieldtype: "Int", reqd: 1,
                     default: 1, description: "1-8 (refers to a Week Zone defined on Bio Device)"},
                    {fieldname: "weekzone2", label: "Week Zone (door 2)", fieldtype: "Int",
                     description: "Only for multi-door access controllers"},
                    {fieldname: "weekzone3", label: "Week Zone (door 3)", fieldtype: "Int"},
                    {fieldname: "weekzone4", label: "Week Zone (door 4)", fieldtype: "Int"},
                    {fieldname: "group", label: "Multi-Person Group (0-9)", fieldtype: "Int",
                     default: 0, description: "0 = no group. See lockgroup on Bio Device."},
                    {fieldname: "starttime", label: "Valid From", fieldtype: "Datetime",
                     reqd: 1, description: "Membership start"},
                    {fieldname: "endtime", label: "Valid Until", fieldtype: "Datetime",
                     reqd: 1, description: "Membership expiry -- device blocks access after this"},
                ],
                "user_set_access");
        }, __("Push To Device"));

        frm.add_custom_button(__("Profile Note"), () => {
            prompt(__("Push Profile Note"),
                [{fieldname: "profile", label: "Profile Text (max 200 bytes)",
                  fieldtype: "Small Text", reqd: 1}],
                "user_set_profile");
        }, __("Push To Device"));

        // ---- Enable / Disable ----
        frm.add_custom_button(__("Enable User"), () => {
            enqueue("user_enable", {enabled: 1}, {successMsg: __("Enable queued.")});
        }, __("Status"));

        frm.add_custom_button(__("Disable User"), () => {
            enqueue("user_enable", {enabled: 0}, {
                confirmMsg: __("Disable this user on the device? They won't be able to authenticate until enabled again."),
                successMsg: __("Disable queued."),
            });
        }, __("Status"));

        // ---- Remote Enroll: device prompts for capture ----
        frm.add_custom_button(__("Trigger Remote Enrollment"), () => {
            prompt(__("Trigger Device Enrollment"),
                [
                    {fieldname: "backupnum", label: "Credential Type",
                     fieldtype: "Select",
                     options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n50",
                     default: "0",
                     description: "0-9 fp slot, 10 pwd, 11 card, 50 photo",
                     reqd: 1},
                    {fieldname: "name", label: "Name (as it appears on device)",
                     fieldtype: "Data", default: frm.doc.user_name || ""},
                    {fieldname: "admin", label: "Role",
                     fieldtype: "Select", options: "0\n1\n2", default: "0"},
                ],
                "user_remote_enroll", {
                    successMsg: __("Device will prompt for enrollment. The person must be at the device."),
                });
        }, __("Actions"));

        // ---- Danger Zone ----
        frm.add_custom_button(__("Delete Credential (single)"), () => {
            prompt(__("Delete Credential from Device"),
                [{fieldname: "backupnum", label: "What to delete",
                  fieldtype: "Select",
                  options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n12\n13",
                  default: "13",
                  description: "0-9 = specific fp slot, 10 = pwd, 11 = card, 12 = all fp, 13 = everything",
                  reqd: 1}],
                "user_delete", {
                    confirmMsg: __("Delete this credential from the device? Cannot be undone."),
                });
        }, __("Danger Zone"));

        frm.add_custom_button(__("Delete Access Schedule"), () => {
            enqueue("user_delete_access", {}, {
                confirmMsg: __("Delete this user's access schedule? They'll fall back to default access rules."),
            });
        }, __("Danger Zone"));

        // ---- Realtime auto-refresh ----
        frappe.realtime.on("bio_device_user_updated", (data) => {
            if (data && data.device === frm.doc.device && data.enrollid === frm.doc.enrollid
                && !frm.is_dirty()) {
                frappe.show_alert({message: __("Device replied. Refreshing…"), indicator: "blue"}, 3);
                frm.reload_doc();
            }
        });
    },
});
// =============================================================================
// PHASE 3 additions for bio_device_user.js
// -----------------------------------------------------------------------------
// Add this as a SEPARATE frappe.ui.form.on("Bio Device User", ...) block
// alongside your existing one.
// =============================================================================

frappe.ui.form.on("Bio Device User", {
    refresh(frm) {
        if (frm.is_new()) return;

        // -----------------------------------------------------------------
        // PHASE 3: Devices tab -- show all other devices this employee is on
        // -----------------------------------------------------------------

        if (!frm.doc.employee) {
            // Nothing to cross-reference without an Employee link
            frm.dashboard.add_section(
                `<p class="text-muted">Link this record to an Employee to see their other device enrollments.</p>`,
                __("Other Devices")
            );
        } else {
            frappe.call({
                method: "bioroles_device.api.get_assigned_devices",
                args: { employee: frm.doc.employee },
                callback: (r) => {
                    const rows = (r.message || []).filter(u => u.name !== frm.doc.name);
                    let html = "";
                    if (rows.length === 0) {
                        html = `<p class="text-muted">${frappe.utils.escape_html(frm.doc.employee)} is not enrolled on any other device.</p>`;
                    } else {
                        html = `<table class="table table-bordered table-condensed" style="font-size:12px"><thead><tr>
                            <th>Device</th><th>Enroll ID</th><th>User Name</th><th>Enabled</th><th></th>
                        </tr></thead><tbody>`;
                        rows.forEach(u => {
                            const link = `/app/bio-device-user/${encodeURIComponent(u.name)}`;
                            html += `<tr>
                                <td>${frappe.utils.escape_html(u.device)}</td>
                                <td>${u.enrollid || ""}</td>
                                <td>${frappe.utils.escape_html(u.user_name || "")}</td>
                                <td>${u.enabled ? "✓" : "✗"}</td>
                                <td><a href="${link}" class="btn btn-xs btn-default">Open</a></td>
                            </tr>`;
                        });
                        html += `</tbody></table>`;
                    }
                    frm.dashboard.add_section(html, __("Other Devices for this Employee"));
                },
            });
        }

        // "Add to Device" button under the Actions group
        frm.add_custom_button(__("Add to Another Device"), () => {
            if (!frm.doc.employee) {
                frappe.msgprint(__("Set the Employee link first so we know who to add."));
                return;
            }
            frappe.call({
                method: "bioroles_device.api.list_devices_not_assigned_to_employee",
                args: { employee: frm.doc.employee },
                callback: (r) => {
                    const devices = r.message || [];
                    if (devices.length === 0) {
                        frappe.msgprint(__("{0} is already enrolled on every device.", [frm.doc.employee]));
                        return;
                    }
                    const d = new frappe.ui.Dialog({
                        title: __("Add {0} to Device", [frm.doc.user_name || frm.doc.employee]),
                        fields: [
                            {
                                fieldname: "device",
                                fieldtype: "Select",
                                label: __("Device"),
                                options: devices.map(dev => dev.name).join("\n"),
                                reqd: 1,
                            },
                            {
                                fieldname: "action",
                                fieldtype: "Select",
                                label: __("Enrollment Action"),
                                options: "metadata\nremote_enroll\ncopy_from_primary",
                                default: "copy_from_primary",
                                description: __("copy_from_primary = copies credentials from this device to the new one (fastest if templates match); remote_enroll = prompt the new device for a fresh scan; metadata = just create the record."),
                            },
                        ],
                        primary_action_label: __("Add"),
                        primary_action: (values) => {
                            frappe.call({
                                method: "bioroles_device.api.assign_user_to_device",
                                args: {
                                    employee: frm.doc.employee,
                                    device: values.device,
                                    action: values.action,
                                    user_name: frm.doc.user_name,
                                },
                                freeze: true,
                                freeze_message: __("Assigning..."),
                                callback: (res) => {
                                    const m = res.message || {};
                                    if (m.status === "already_exists") {
                                        frappe.show_alert({message: __("Already enrolled on that device."), indicator: "orange"}, 5);
                                    } else {
                                        frappe.show_alert({message: __("Enrolled. Open the new record to confirm."), indicator: "green"}, 5);
                                    }
                                    d.hide();
                                    frm.reload_doc();
                                },
                            });
                        },
                    });
                    d.show();
                },
            });
        }, __("Actions"));
    },
});

// =============================================================================
// PHASE 4 bio_device_user.js -- APPEND
// Renders the "Devices" tab + Add/Remove flow.
// Requires a Tab Break + HTML field in bio_device_user.json (see 04_tab_fields.json).
// =============================================================================

frappe.ui.form.on("Bio Device User", {
    refresh(frm) {
        if (frm.is_new()) return;

        render_devices_tab(frm);

        frm.add_custom_button(__("Add to Device"), () => open_add_to_device_dialog(frm), __("Devices"));
        frm.add_custom_button(__("Refresh list"), () => render_devices_tab(frm), __("Devices"));
    },
});

function render_devices_tab(frm) {
    const target = frm.fields_dict.devices_html;
    if (!target) return;
    target.$wrapper.html(`<p class="text-muted">Loading…</p>`);

    if (!frm.doc.user_name) {
        target.$wrapper.html(
            `<p class="text-muted">Set a User Name first so we can find other devices this user is on.</p>`
        );
        return;
    }

    frappe.call({
        method: "bioroles_device.api.get_user_assignments",
        args: { user_name: frm.doc.user_name },
        callback: (r) => {
            const rows = r.message || [];
            if (rows.length === 0) {
                target.$wrapper.html(`<p class="text-muted">No device assignments found.</p>`);
                return;
            }

            let html = `
                <div style="margin-bottom:10px">
                    <b>${frappe.utils.escape_html(frm.doc.user_name)}</b> is on <b>${rows.length}</b> device${rows.length === 1 ? "" : "s"}
                </div>
                <table class="table table-bordered table-condensed" style="font-size:13px">
                    <thead><tr>
                        <th style="width:30px"><input type="checkbox" id="dev-select-all"></th>
                        <th>Device</th>
                        <th>Enroll ID</th>
                        <th>Enabled</th>
                        <th style="width:80px"></th>
                    </tr></thead>
                    <tbody>`;
            rows.forEach(u => {
                const isCurrent = u.name === frm.doc.name;
                const link = `/app/bio-device-user/${encodeURIComponent(u.name)}`;
                const deviceLink = `/app/bio-device/${encodeURIComponent(u.device)}`;
                html += `<tr>
                    <td>${isCurrent ? '<span class="text-muted">(this)</span>' : `<input type="checkbox" class="dev-row" data-name="${frappe.utils.escape_html(u.name)}">`}</td>
                    <td><a href="${deviceLink}">${frappe.utils.escape_html(u.device)}</a></td>
                    <td>${u.enrollid || ""}</td>
                    <td>${u.enabled ? "✓" : "✗"}</td>
                    <td>${isCurrent ? "" : `<a href="${link}" class="btn btn-xs btn-default">Open</a>`}</td>
                </tr>`;
            });
            html += `</tbody></table>
                <button class="btn btn-sm btn-danger" id="dev-remove-selected" style="margin-top:8px">
                    Remove from selected device(s)
                </button>`;
            target.$wrapper.html(html);

            target.$wrapper.find("#dev-select-all").on("change", function () {
                target.$wrapper.find(".dev-row").prop("checked", this.checked);
            });

            target.$wrapper.find("#dev-remove-selected").on("click", function () {
                const selected = target.$wrapper.find(".dev-row:checked").map(function () {
                    return $(this).data("name");
                }).get();

                if (selected.length === 0) {
                    frappe.msgprint(__("Select at least one device to remove this user from."));
                    return;
                }
                frappe.confirm(
                    __("Remove {0} from {1} device(s)? A deleteuser command will be queued.", [frm.doc.user_name, selected.length]),
                    () => {
                        let pending = selected.length;
                        selected.forEach(name => {
                            frappe.call({
                                method: "bioroles_device.api.remove_user_from_device",
                                args: { device_user_name: name },
                                callback: () => {
                                    pending--;
                                    if (pending === 0) {
                                        frappe.show_alert({message: __("Removed from {0} device(s).", [selected.length]), indicator: "green"}, 5);
                                        render_devices_tab(frm);
                                    }
                                },
                            });
                        });
                    }
                );
            });
        },
    });
}

function open_add_to_device_dialog(frm) {
    if (!frm.doc.user_name) {
        frappe.msgprint(__("Set a User Name first."));
        return;
    }
    frappe.call({
        method: "bioroles_device.api.get_devices_not_assigned_to",
        args: { user_name: frm.doc.user_name },
        callback: (r) => {
            const devices = r.message || [];
            if (devices.length === 0) {
                frappe.msgprint(__("{0} is already on every device.", [frm.doc.user_name]));
                return;
            }

            const d = new frappe.ui.Dialog({
                title: __("Add {0} to Devices", [frm.doc.user_name]),
                size: "large",
                fields: [
                    {
                        fieldname: "info_html",
                        fieldtype: "HTML",
                        options: `<p class="text-muted" style="margin-bottom:10px">
                            Select device(s) to add this user to. The display name is pushed, credentials from this record are copied over if available. Fingerprint re-enrollment may still be needed on each device if templates aren't compatible.
                        </p>`,
                    },
                    {
                        fieldname: "devices_html",
                        fieldtype: "HTML",
                    },
                ],
                primary_action_label: __("Add Selected"),
                primary_action: () => {
                    const selected = d.$wrapper.find(".devpick-row:checked").map(function () {
                        return $(this).data("name");
                    }).get();
                    if (selected.length === 0) {
                        frappe.msgprint(__("Select at least one device."));
                        return;
                    }
                    let pending = selected.length;
                    selected.forEach(deviceName => {
                        frappe.call({
                            method: "bioroles_device.api.add_user_to_device",
                            args: {
                                device: deviceName,
                                source_bdu: frm.doc.name,
                                source_user_name: frm.doc.user_name,
                            },
                            callback: () => {
                                pending--;
                                if (pending === 0) {
                                    frappe.show_alert({message: __("Added to {0} device(s).", [selected.length]), indicator: "green"}, 5);
                                    d.hide();
                                    render_devices_tab(frm);
                                }
                            },
                        });
                    });
                },
            });

            let picker = `<table class="table table-bordered table-condensed" style="font-size:13px">
                <thead><tr>
                    <th style="width:30px"><input type="checkbox" id="devpick-select-all"></th>
                    <th>Device</th>
                    <th>Model</th>
                    <th>Status</th>
                </tr></thead><tbody>`;
            devices.forEach(dev => {
                picker += `<tr>
                    <td><input type="checkbox" class="devpick-row" data-name="${frappe.utils.escape_html(dev.name)}"></td>
                    <td>${frappe.utils.escape_html(dev.name)}</td>
                    <td>${frappe.utils.escape_html(dev.model_name || "")}</td>
                    <td>${frappe.utils.escape_html(dev.status || "")}</td>
                </tr>`;
            });
            picker += `</tbody></table>`;
            d.fields_dict.devices_html.$wrapper.html(picker);

            d.$wrapper.find("#devpick-select-all").on("change", function () {
                d.$wrapper.find(".devpick-row").prop("checked", this.checked);
            });

            d.show();
        },
    });
}

