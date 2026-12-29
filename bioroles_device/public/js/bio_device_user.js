// =============================================================================
// bio_device_user.js  (S2 rewrite -- multi-device, person-centric)
// -----------------------------------------------------------------------------
// Devices tab renders assigned_devices directly. No user_name grouping heuristic.
// =============================================================================

frappe.ui.form.on("Bio Device User", {
    refresh(frm) {
        if (frm.is_new()) return;
        render_devices_tab(frm);
    },
});

function render_devices_tab(frm) {
    const target = frm.fields_dict.devices_html;
    if (!target) return;
    target.$wrapper.html(`<p class="text-muted" style="padding:12px">Loadingâ€¦</p>`);

    frappe.call({
        method: "bioroles_device.api.get_user_devices",
        args: { user_name: frm.doc.name },
        callback: (r) => {
            const rows = r.message || [];
            const count = rows.length;

            let html = `
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px">
                    <div style="font-size:13px">
                        <b>${frappe.utils.escape_html(frm.doc.user_name || "(unnamed)")}</b>
                        (enroll ID <b>${frm.doc.enrollid}</b>)
                        is on <b>${count}</b> device${count === 1 ? "" : "s"}
                    </div>
                    <div style="display:flex; gap:6px">
                        <button class="btn btn-sm btn-default" id="bdu-refresh">Refresh list</button>
                        <button class="btn btn-sm btn-primary" id="bdu-add">+ Add to Device</button>
                    </div>
                </div>`;

            if (count === 0) {
                html += `<div style="padding:20px;text-align:center" class="text-muted">
                    Not assigned to any device yet. Click <b>+ Add to Device</b>.
                </div>`;
            } else {
                html += `
                    <table class="table table-bordered table-condensed" style="font-size:13px">
                        <thead><tr>
                            <th style="width:30px"><input type="checkbox" id="bdu-select-all"></th>
                            <th>Device</th>
                            <th>Status</th>
                            <th>Last Pushed</th>
                            <th>Error</th>
                        </tr></thead>
                        <tbody>`;
                rows.forEach(row => {
                    const deviceLink = `/app/bio-device/${encodeURIComponent(row.device)}`;
                    const statusClass = row.status === "Enrolled" ? "text-success"
                                      : row.status === "Failed"   ? "text-danger"
                                      : "text-muted";
                    html += `<tr>
                        <td><input type="checkbox" class="bdu-row" data-device="${frappe.utils.escape_html(row.device)}"></td>
                        <td><a href="${deviceLink}">${frappe.utils.escape_html(row.device)}</a></td>
                        <td class="${statusClass}">${frappe.utils.escape_html(row.status || "")}</td>
                        <td>${row.pushed_at ? frappe.datetime.str_to_user(row.pushed_at) : "-"}</td>
                        <td>${frappe.utils.escape_html(row.last_error || "")}</td>
                    </tr>`;
                });
                html += `</tbody></table>
                    <button class="btn btn-sm btn-danger" id="bdu-remove" style="margin-top:8px">Remove from selected device(s)</button>`;
            }
            target.$wrapper.html(html);

            target.$wrapper.find("#bdu-refresh").on("click", () => render_devices_tab(frm));
            target.$wrapper.find("#bdu-add").on("click", () => open_add_to_device_dialog(frm));
            target.$wrapper.find("#bdu-select-all").on("change", function () {
                target.$wrapper.find(".bdu-row").prop("checked", this.checked);
            });
            target.$wrapper.find("#bdu-remove").on("click", function () {
                const selected = target.$wrapper.find(".bdu-row:checked").map(function () {
                    return $(this).data("device");
                }).get();
                if (!selected.length) { frappe.msgprint(__("Select at least one device.")); return; }
                frappe.confirm(
                    __("Remove this user from {0} device(s)?", [selected.length]),
                    () => {
                        frappe.call({
                            method: "bioroles_device.api.unassign_user_from_devices",
                            args: { user_name: frm.doc.name, devices: JSON.stringify(selected) },
                            freeze: true,
                            callback: (r) => {
                                const res = r.message || {};
                                frappe.show_alert({
                                    message: __("Removed from {0} device(s)", [(res.removed||[]).length]),
                                    indicator: "green",
                                }, 5);
                                frm.reload_doc();
                            },
                        });
                    }
                );
            });
        },
    });
}

function open_add_to_device_dialog(frm) {
    frappe.call({
        method: "bioroles_device.api.get_devices_user_not_on",
        args: { user_name: frm.doc.name },
        callback: (r) => {
            const devices = r.message || [];
            if (!devices.length) {
                frappe.msgprint(__("Already on every device."));
                return;
            }
            const d = new frappe.ui.Dialog({
                title: __("Add to Devices"),
                size: "large",
                fields: [{ fieldname: "picker_html", fieldtype: "HTML" }],
                primary_action_label: __("Add Selected"),
                primary_action: () => {
                    const selected = d.$wrapper.find(".bdu-pick:checked").map(function () {
                        return $(this).data("device");
                    }).get();
                    if (!selected.length) { frappe.msgprint(__("Select at least one device.")); return; }
                    frappe.call({
                        method: "bioroles_device.api.assign_user_to_devices",
                        args: { user_name: frm.doc.name, devices: JSON.stringify(selected) },
                        freeze: true,
                        callback: (r) => {
                            const res = r.message || {};
                            frappe.show_alert({
                                message: __("Added to {0} device(s)", [(res.added||[]).length]),
                                indicator: "green",
                            }, 5);
                            d.hide();
                            frm.reload_doc();
                        },
                    });
                },
            });

            let picker = `<table class="table table-bordered table-condensed" style="font-size:13px">
                <thead><tr>
                    <th style="width:30px"><input type="checkbox" id="bdu-pick-all"></th>
                    <th>Device</th>
                    <th>Model</th>
                    <th>Status</th>
                </tr></thead><tbody>`;
            devices.forEach(dev => {
                picker += `<tr>
                    <td><input type="checkbox" class="bdu-pick" data-device="${frappe.utils.escape_html(dev.name)}"></td>
                    <td>${frappe.utils.escape_html(dev.name)}</td>
                    <td>${frappe.utils.escape_html(dev.model_name || "")}</td>
                    <td>${frappe.utils.escape_html(dev.status || "")}</td>
                </tr>`;
            });
            picker += `</tbody></table>`;
            d.fields_dict.picker_html.$wrapper.html(picker);
            d.$wrapper.find("#bdu-pick-all").on("change", function () {
                d.$wrapper.find(".bdu-pick").prop("checked", this.checked);
            });
            d.show();
        },
    });
}
