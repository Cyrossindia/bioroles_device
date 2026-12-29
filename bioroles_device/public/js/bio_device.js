// Bio Device form: sync/push buttons + realtime auto-refresh.
// Custom Fields (device_id, verify_mode, open_delay, ...) are added via the fixtures/custom_field.json
// in this app; api.py's reply parsers write into them; api.py's push_* methods read from them.

frappe.ui.form.on("Bio Device", {
    refresh(frm) {
        if (frm.is_new()) return;
        const device = frm.doc.name;

        const enqueue = (method, args, {confirmMsg, successMsg} = {}) => {
            const doIt = () => {
                frappe.call({
                    method: `bioroles_device.api.${method}`,
                    args: {device, ...args},
                    freeze: true,
                    freeze_message: __("Queueing…"),
                    callback: (r) => {
                        if (r.message) {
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

        // ---- Actions ----
        frm.add_custom_button(__("Open Door"), () => {
            prompt(__("Open Door"),
                [{fieldname: "doornum", label: "Door # (1-4, blank for all)", fieldtype: "Int"}],
                "open_door");
        }, __("Actions"));

        frm.add_custom_button(__("Sync Time From Device"), () => {
            enqueue("sync_device_time", {}, {successMsg: __("Requested device time.")});
        }, __("Actions"));

        frm.add_custom_button(__("Push Server Time"), () => {
            enqueue("push_device_time", {}, {successMsg: __("Pushing server time.")});
        }, __("Actions"));

        frm.add_custom_button(__("Reboot Device"), () => {
            enqueue("reboot_device", {}, {
                confirmMsg: __("Reboot the device? It will be offline for ~30 seconds."),
            });
        }, __("Actions"));

        // ---- Sync From Device ----
        frm.add_custom_button(__("Device Settings"), () => {
            enqueue("sync_devinfo", {}, {successMsg: __("Requested settings. Form will refresh when device replies.")});
        }, __("Sync From Device"));

        frm.add_custom_button(__("Access Config"), () => {
            enqueue("sync_devlock", {}, {successMsg: __("Requested access config.")});
        }, __("Sync From Device"));

        frm.add_custom_button(__("Public Message"), () => {
            enqueue("sync_public_message", {}, {successMsg: __("Requested public message.")});
        }, __("Sync From Device"));

        // ---- Push To Device ----
        frm.add_custom_button(__("Device Settings"), () => {
            enqueue("push_devinfo", {}, {successMsg: __("Pushing device settings.")});
        }, __("Push To Device"));

        frm.add_custom_button(__("Access Config"), () => {
            enqueue("push_devlock", {}, {successMsg: __("Pushing access config.")});
        }, __("Push To Device"));

        frm.add_custom_button(__("Public Message"), () => {
            enqueue("push_public_message", {}, {successMsg: __("Pushing public message.")});
        }, __("Push To Device"));

        // ---- Danger Zone ----
        frm.add_custom_button(__("Clean All Logs"), () => {
            enqueue("clean_logs", {}, {confirmMsg: __("Delete ALL logs on the device? Cannot be undone.")});
        }, __("Danger Zone"));
        frm.add_custom_button(__("Clean All Users"), () => {
            enqueue("clean_users", {}, {confirmMsg: __("Delete ALL users on the device? Cannot be undone.")});
        }, __("Danger Zone"));
        frm.add_custom_button(__("Demote All Admins"), () => {
            enqueue("clean_admins", {}, {confirmMsg: __("Convert all admins to normal users?")});
        }, __("Danger Zone"));
        frm.add_custom_button(__("Initialize System"), () => {
            enqueue("init_system", {}, {confirmMsg: __("Wipe ALL users AND logs? Cannot be undone.")});
        }, __("Danger Zone"));

        // ---- Advanced ----
        frm.add_custom_button(__("Send Custom Command"), () => {
            prompt(__("Send Custom Command"),
                [{fieldname: "cmd_json", label: "Raw JSON", fieldtype: "Code", options: "JSON", reqd: 1,
                  description: 'Example: {"cmd": "opendoor", "doornum": 2}'}],
                "send_custom_command");
        }, __("Advanced"));

        // ---- Realtime auto-refresh ----
        frappe.realtime.on("bio_device_updated", (data) => {
            if (data && data.sn === frm.doc.name && !frm.is_dirty()) {
                frappe.show_alert({message: __("Device replied. Refreshing…"), indicator: "blue"}, 3);
                frm.reload_doc();
            }
        });
    },
});
// =============================================================================
// PHASE 2 additions for bio_device.js
// -----------------------------------------------------------------------------
// Append the contents of the refresh() function below INSIDE your existing
// refresh handler in bio_device.js (merge the frm.add_custom_button calls
// into the existing ones), OR add it as a SEPARATE frappe.ui.form.on block
// (Frappe runs them in sequence, so this works cleanly).
// =============================================================================

frappe.ui.form.on("Bio Device", {
    refresh(frm) {
        if (frm.is_new()) return;

        // -----------------------------------------------------------------
        // PHASE 2: Enrolled Users tab + Add Users bulk button
        // -----------------------------------------------------------------

        // Render an "Enrolled Users" section at the bottom of the form.
        // Uses dashboard_section for a clean read-only list; clicking a row
        // navigates to that Bio Device User.
        frappe.call({
            method: "bioroles_device.api.get_enrolled_users",
            args: { device: frm.doc.name },
            callback: (r) => {
                if (!r.message) return;
                const rows = r.message;
                let html = `<div style="margin-top:12px"><h4>Enrolled Users (${rows.length})</h4>`;
                if (rows.length === 0) {
                    html += `<p class="text-muted">No users enrolled on this device yet.</p>`;
                } else {
                    html += `<table class="table table-bordered table-condensed" style="font-size:12px"><thead><tr>
                        <th>Enroll ID</th><th>User Name</th><th>Employee</th><th>Enabled</th><th></th>
                    </tr></thead><tbody>`;
                    rows.forEach(u => {
                        const link = `/app/bio-device-user/${encodeURIComponent(u.name)}`;
                        html += `<tr>
                            <td>${u.enrollid || ""}</td>
                            <td>${frappe.utils.escape_html(u.user_name || "")}</td>
                            <td>${frappe.utils.escape_html(u.employee || "")}</td>
                            <td>${u.enabled ? "✓" : "✗"}</td>
                            <td><a href="${link}" class="btn btn-xs btn-default">Open</a></td>
                        </tr>`;
                    });
                    html += `</tbody></table>`;
                }
                html += `</div>`;

                // Inject into the form -- use the sidebar/footer area
                const target = frm.fields_dict._enrolled_users_wrapper || null;
                if (target) {
                    target.$wrapper.html(html);
                } else {
                    // No HTML field to inject into -- show as a dashboard section
                    frm.dashboard.add_section(html, __("Enrolled Users"));
                }
            },
        });

        // "Add Users" bulk button under the Actions group
        frm.add_custom_button(__("Add Users (bulk)"), () => {
            frappe.call({
                method: "bioroles_device.api.list_employees_not_on_device",
                args: { device: frm.doc.name },
                callback: (r) => {
                    const candidates = r.message || [];
                    if (candidates.length === 0) {
                        frappe.msgprint(__("All active Employees are already enrolled on this device."));
                        return;
                    }

                    // Build a multi-select dialog
                    const options_html = candidates.map(e =>
                        `${e.name}: ${frappe.utils.escape_html(e.employee_name || "")}${e.department ? " (" + frappe.utils.escape_html(e.department) + ")" : ""}`
                    );

                    const d = new frappe.ui.Dialog({
                        title: __("Add Users to {0}", [frm.doc.name]),
                        fields: [
                            {
                                fieldname: "employees",
                                fieldtype: "MultiSelectPills",
                                label: __("Employees"),
                                get_data: () => candidates.map(e => ({
                                    value: e.name,
                                    description: e.employee_name,
                                })),
                            },
                            {
                                fieldname: "action",
                                fieldtype: "Select",
                                label: __("Enrollment Action"),
                                options: "metadata\nremote_enroll\ncopy_from_primary",
                                default: "metadata",
                                description: __("metadata = create record only; remote_enroll = prompt device for fingerprint capture; copy_from_primary = copy template from another device this employee is already on"),
                            },
                        ],
                        primary_action_label: __("Add"),
                        primary_action: (values) => {
                            const selected = values.employees || [];
                            if (!selected.length) {
                                frappe.msgprint(__("Pick at least one employee."));
                                return;
                            }
                            frappe.call({
                                method: "bioroles_device.api.bulk_enroll_users",
                                args: {
                                    device: frm.doc.name,
                                    employees: JSON.stringify(selected),
                                    action: values.action,
                                },
                                freeze: true,
                                freeze_message: __("Enrolling..."),
                                callback: (r) => {
                                    const res = r.message || {};
                                    frappe.show_alert({
                                        message: __("Created {0}, skipped {1}, errors {2}",
                                            [(res.created || []).length, (res.skipped || []).length, (res.errors || []).length]),
                                        indicator: (res.errors || []).length ? "orange" : "green",
                                    }, 7);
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
// PHASE 4 bio_device.js -- APPEND
// Renders the "Enrolled Users" tab + simpler Add/Remove flow.
// Requires a Tab Break + HTML field in bio_device.json (see 04_tab_fields.json).
// =============================================================================

frappe.ui.form.on("Bio Device", {
    refresh(frm) {
        if (frm.is_new()) return;

        // --- PHASE 4: Enrolled Users tab ---
        render_enrolled_users_tab(frm);

        // Add Users button -- under the "Users" dropdown (for discoverability alongside the Users tab)
        frm.add_custom_button(__("Add Users"), () => open_add_users_dialog(frm), __("Users"));
        frm.add_custom_button(__("Refresh list"), () => render_enrolled_users_tab(frm), __("Users"));
    },
});

function render_enrolled_users_tab(frm) {
    const target = frm.fields_dict.enrolled_users_html;
    if (!target) return;
    target.$wrapper.html(`<p class="text-muted">Loading…</p>`);

    frappe.call({
        method: "bioroles_device.api.get_enrolled_users",
        args: { device: frm.doc.name },
        callback: (r) => {
            const rows = r.message || [];
            if (rows.length === 0) {
                target.$wrapper.html(
                    `<div style="padding:20px;text-align:center" class="text-muted">
                        No users enrolled on this device yet. Click <b>Users → Add Users</b> to enroll someone from another device.
                    </div>`
                );
                return;
            }

            let html = `
                <div style="margin-bottom:10px">
                    <b>${rows.length}</b> user${rows.length === 1 ? "" : "s"} enrolled
                </div>
                <table class="table table-bordered table-condensed" style="font-size:13px">
                    <thead><tr>
                        <th style="width:30px"><input type="checkbox" id="bdu-select-all"></th>
                        <th>Enroll ID</th>
                        <th>User Name</th>
                        <th>Enabled</th>
                        <th style="width:80px"></th>
                    </tr></thead>
                    <tbody>`;
            rows.forEach(u => {
                const link = `/app/bio-device-user/${encodeURIComponent(u.name)}`;
                html += `<tr>
                    <td><input type="checkbox" class="bdu-row" data-name="${frappe.utils.escape_html(u.name)}" data-username="${frappe.utils.escape_html(u.user_name || '')}"></td>
                    <td>${u.enrollid || ""}</td>
                    <td>${frappe.utils.escape_html(u.user_name || "")}</td>
                    <td>${u.enabled ? "✓" : "✗"}</td>
                    <td><a href="${link}" class="btn btn-xs btn-default">Open</a></td>
                </tr>`;
            });
            html += `</tbody></table>
                <button class="btn btn-sm btn-danger" id="bdu-remove-selected" style="margin-top:8px">
                    Remove selected from this device
                </button>`;
            target.$wrapper.html(html);

            // Wire select-all
            target.$wrapper.find("#bdu-select-all").on("change", function () {
                target.$wrapper.find(".bdu-row").prop("checked", this.checked);
            });

            // Wire remove button
            target.$wrapper.find("#bdu-remove-selected").on("click", function () {
                const selected = target.$wrapper.find(".bdu-row:checked").map(function () {
                    return { name: $(this).data("name"), user_name: $(this).data("username") };
                }).get();

                if (selected.length === 0) {
                    frappe.msgprint(__("Select at least one user to remove."));
                    return;
                }
                frappe.confirm(
                    __("Remove {0} user(s) from this device? A deleteuser command will be queued.", [selected.length]),
                    () => {
                        let pending = selected.length;
                        selected.forEach(s => {
                            frappe.call({
                                method: "bioroles_device.api.remove_user_from_device",
                                args: { device_user_name: s.name },
                                callback: () => {
                                    pending--;
                                    if (pending === 0) {
                                        frappe.show_alert({message: __("Removed {0} user(s).", [selected.length]), indicator: "green"}, 5);
                                        render_enrolled_users_tab(frm);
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

function open_add_users_dialog(frm) {
    frappe.call({
        method: "bioroles_device.api.get_users_on_other_devices",
        args: { this_device: frm.doc.name },
        callback: (r) => {
            const candidates = r.message || [];
            if (candidates.length === 0) {
                frappe.msgprint(__("No users exist on any other device to copy from. Enroll someone first on another device."));
                return;
            }

            const d = new frappe.ui.Dialog({
                title: __("Add Users to {0}", [frm.doc.name]),
                size: "large",
                fields: [
                    {
                        fieldname: "info_html",
                        fieldtype: "HTML",
                        options: `<p class="text-muted" style="margin-bottom:10px">
                            Select users from other devices to add here. The display name is pushed to the device, and credentials are copied over if the source device has any. The user may still need to enroll fingerprints on this device if the templates aren't compatible.
                        </p>`,
                    },
                    {
                        fieldname: "users_html",
                        fieldtype: "HTML",
                    },
                ],
                primary_action_label: __("Add Selected"),
                primary_action: () => {
                    const selected = d.$wrapper.find(".addu-row:checked").map(function () {
                        return { name: $(this).data("name"), user_name: $(this).data("username") };
                    }).get();
                    if (selected.length === 0) {
                        frappe.msgprint(__("Select at least one user."));
                        return;
                    }
                    let pending = selected.length;
                    selected.forEach(s => {
                        frappe.call({
                            method: "bioroles_device.api.add_user_to_device",
                            args: {
                                device: frm.doc.name,
                                source_bdu: s.name,
                                source_user_name: s.user_name,
                            },
                            callback: () => {
                                pending--;
                                if (pending === 0) {
                                    frappe.show_alert({message: __("Added {0} user(s).", [selected.length]), indicator: "green"}, 5);
                                    d.hide();
                                    render_enrolled_users_tab(frm);
                                }
                            },
                        });
                    });
                },
            });

            // Build the user picker table
            let picker = `<table class="table table-bordered table-condensed" style="font-size:13px">
                <thead><tr>
                    <th style="width:30px"><input type="checkbox" id="addu-select-all"></th>
                    <th>User Name</th>
                    <th>Source Device</th>
                    <th>Enroll ID (source)</th>
                </tr></thead><tbody>`;
            candidates.forEach(c => {
                picker += `<tr>
                    <td><input type="checkbox" class="addu-row" data-name="${frappe.utils.escape_html(c.name)}" data-username="${frappe.utils.escape_html(c.user_name || '')}"></td>
                    <td>${frappe.utils.escape_html(c.user_name || "")}</td>
                    <td>${frappe.utils.escape_html(c.device)}</td>
                    <td>${c.enrollid || ""}</td>
                </tr>`;
            });
            picker += `</tbody></table>`;
            d.fields_dict.users_html.$wrapper.html(picker);

            d.$wrapper.find("#addu-select-all").on("change", function () {
                d.$wrapper.find(".addu-row").prop("checked", this.checked);
            });

            d.show();
        },
    });
}

