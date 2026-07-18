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
