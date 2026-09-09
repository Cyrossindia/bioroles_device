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
