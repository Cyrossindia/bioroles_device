// Bio Device form buttons -- one for every server-initiated command in the
// WEBSOCKET+JSON "cloud solution protocol" v2.0.
//
// Groups (matches the sections in api.py):
//   Actions       -- most-used day-to-day operations
//   Users         -- user CRUD + query on the device
//   Logs          -- log pull / cleanup
//   Access        -- access-controller schedules, per-user access, dayzone/weekzone
//   System        -- settings, holidays, questionnaire, profiles
//   Danger Zone   -- destructive wipes
//   Advanced      -- raw JSON escape hatch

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
                    freeze_message: __("Queueing command…"),
                    callback: (r) => {
                        if (r.message) {
                            frappe.show_alert({
                                message: successMsg || __("Command queued. It will be delivered on the device's next contact."),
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

        // ==================================================================
        // Actions -- most-common day-to-day
        // ==================================================================
        frm.add_custom_button(__("Open Door"), () => {
            prompt(__("Open Door"),
                [{fieldname: "doornum", label: "Door Number (1-4, blank for all)", fieldtype: "Int"}],
                "open_door");
        }, __("Actions"));

        frm.add_custom_button(__("Sync Time"), () => {
            enqueue("sync_time", {}, {successMsg: __("Time sync queued")});
        }, __("Actions"));

        frm.add_custom_button(__("Get Device Time"), () => {
            enqueue("get_device_time", {});
        }, __("Actions"));

        frm.add_custom_button(__("Get Device Info"), () => {
            enqueue("get_device_info", {});
        }, __("Actions"));

        frm.add_custom_button(__("Set Device Info"), () => {
            prompt(__("Set Device Info"),
                [{
                    fieldname: "settings_json", label: "Settings (JSON)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: 'Any subset of: {"deviceid": 1, "language": 0, "volume": 6, "screensaver": 30, "verifymode": 0, "sleep": 0, "userfpnum": 3, "loghint": 1000, "reverifytime": 0}'
                }],
                "set_device_info");
        }, __("Actions"));

        frm.add_custom_button(__("Reboot Device"), () => {
            enqueue("reboot_device", {}, {
                confirmMsg: __("Reboot the device now? It will be offline for ~30 seconds."),
                successMsg: __("Reboot queued"),
            });
        }, __("Actions"));

        // ==================================================================
        // Users -- read/write user credentials on the device
        // ==================================================================
        frm.add_custom_button(__("Sync User List"), () => {
            enqueue("get_user_list", {}, {successMsg: __("User list sync queued")});
        }, __("Users"));

        frm.add_custom_button(__("Get User Info"), () => {
            prompt(__("Get User Info"),
                [
                    {fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1},
                    {fieldname: "backupnum", label: "Backup Num (credential slot)",
                     fieldtype: "Select",
                     options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n50",
                     default: "0",
                     description: "0-9 fp, 10 pwd, 11 card, 50 photo"},
                ],
                "get_user_info");
        }, __("Users"));

        frm.add_custom_button(__("Push User Credential"), () => {
            prompt(__("Push User Credential to Device"),
                [
                    {fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1},
                    {fieldname: "name", label: "Name", fieldtype: "Data", reqd: 1},
                    {fieldname: "backupnum", label: "Backup Num", fieldtype: "Int", reqd: 1,
                     description: "0-9 fp, 10 pwd, 11 card, 20-27 face, 30-37 palm, 50 photo"},
                    {fieldname: "admin", label: "Role (0 normal / 1 admin / 2 super)", fieldtype: "Int", default: 0},
                    {fieldname: "record", label: "Record", fieldtype: "Long Text", reqd: 1,
                     description: "Template string for fp/face/palm/photo, or numeric for card/pwd"},
                ],
                "set_user_info");
        }, __("Users"));

        frm.add_custom_button(__("Get User Name"), () => {
            prompt(__("Get User Name"),
                [{fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1}],
                "get_user_name");
        }, __("Users"));

        frm.add_custom_button(__("Set User Names (bulk)"), () => {
            prompt(__("Rename Users (bulk, up to 50)"),
                [{
                    fieldname: "records_json", label: "Records (JSON list)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: '[{"enrollid":1,"name":"Alice"},{"enrollid":2,"name":"Bob"}]'
                }],
                "set_user_name");
        }, __("Users"));

        frm.add_custom_button(__("Enable/Disable User"), () => {
            prompt(__("Enable / Disable User"),
                [
                    {fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1},
                    {fieldname: "enabled", label: "Enabled?", fieldtype: "Check", default: 1},
                ],
                "enable_user");
        }, __("Users"));

        frm.add_custom_button(__("Remote Enroll"), () => {
            prompt(__("Remote Enroll User"),
                [
                    {fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1},
                    {fieldname: "name", label: "Name", fieldtype: "Data", reqd: 1},
                    {fieldname: "backupnum", label: "Credential Type",
                     fieldtype: "Select",
                     options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n50",
                     default: "0",
                     description: "0-9 fp slot, 10 pwd, 11 card, 50 photo"},
                    {fieldname: "admin", label: "Role",
                     fieldtype: "Select",
                     options: "0\n1\n2",
                     default: "0"},
                ],
                "remote_enroll_user", {
                    successMsg: __("Device will prompt for enrollment. Person must be at the device."),
                });
        }, __("Users"));

        // ==================================================================
        // Logs
        // ==================================================================
        frm.add_custom_button(__("Pull New Logs"), () => {
            enqueue("get_new_logs", {}, {successMsg: __("New-log pull queued")});
        }, __("Logs"));

        frm.add_custom_button(__("Pull All Logs (date range)"), () => {
            prompt(__("Pull All Logs"),
                [
                    {fieldname: "from_date", label: "From (YYYY-MM-DD)", fieldtype: "Date"},
                    {fieldname: "to_date", label: "To (YYYY-MM-DD)", fieldtype: "Date"},
                ],
                "get_all_logs");
        }, __("Logs"));

        // ==================================================================
        // Access control
        // ==================================================================
        frm.add_custom_button(__("Get Access Config"), () => {
            enqueue("get_access_config", {});
        }, __("Access"));

        frm.add_custom_button(__("Set Access Config"), () => {
            prompt(__("Set Access Config"),
                [{
                    fieldname: "config_json", label: "Config (JSON)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: 'Any subset -- e.g. {"opendelay":5,"doorsensor":1,"alarmdelay":0,"threat":0,"antpass":0,"interlock":0,"mutiopen":0,"tryalarm":0,"wgformat":0,"wgoutput":0,"cardoutput":0}. Full schedule structures (dayzone/weekzone/lockgroup) also go in here.'
                }],
                "set_access_config");
        }, __("Access"));

        frm.add_custom_button(__("Get User Access"), () => {
            prompt(__("Get User Access Schedule"),
                [{fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1}],
                "get_user_access");
        }, __("Access"));

        frm.add_custom_button(__("Set User Access (bulk)"), () => {
            prompt(__("Set User Access Schedule (bulk)"),
                [{
                    fieldname: "records_json", label: "Records (JSON list)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: '[{"enrollid":1,"weekzone":1,"group":1,"starttime":"2025-01-01 00:00:00","endtime":"2099-12-31 23:59:00"}]'
                }],
                "set_user_access");
        }, __("Access"));

        frm.add_custom_button(__("Delete User Access"), () => {
            prompt(__("Delete User Access"),
                [{fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1}],
                "delete_user_access", {
                    confirmMsg: __("Remove this user's access schedule?"),
                });
        }, __("Access"));

        frm.add_custom_button(__("Clean All User Access"), () => {
            enqueue("clean_user_access", {}, {
                confirmMsg: __("Remove ALL per-user access schedules? This cannot be undone."),
            });
        }, __("Access"));

        // ==================================================================
        // System -- holidays, questionnaire, profiles
        // ==================================================================
        frm.add_custom_button(__("Get Holidays"), () => {
            enqueue("get_holidays", {});
        }, __("System"));

        frm.add_custom_button(__("Set Holidays"), () => {
            prompt(__("Set Holidays (up to 30)"),
                [{
                    fieldname: "holidays_json", label: "Holidays (JSON list)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: '[{"name":"New Year","startday":"01-01","endday":"01-01","shift":0,"dayzone":0}]'
                }],
                "set_holidays");
        }, __("System"));

        frm.add_custom_button(__("Get Questionnaire"), () => {
            enqueue("get_questionnaire", {});
        }, __("System"));

        frm.add_custom_button(__("Set Questionnaire"), () => {
            prompt(__("Set Questionnaire"),
                [{
                    fieldname: "config_json", label: "Config (JSON)",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: '{"title":"Punch Event","voice":"please select","errmsg":"please select","radio":true,"optionflag":0,"usequestion":true,"useschedule":false,"card":0,"items":["in","out","onduty","offduty"]}'
                }],
                "set_questionnaire");
        }, __("System"));

        frm.add_custom_button(__("Get User Profile"), () => {
            prompt(__("Get User Profile"),
                [{fieldname: "enrollid", label: "Enroll ID (0 = public message)", fieldtype: "Int", reqd: 1}],
                "get_user_profile");
        }, __("System"));

        frm.add_custom_button(__("Set User Profile"), () => {
            prompt(__("Set User Profile"),
                [
                    {fieldname: "enrollid", label: "Enroll ID (0 = device public message)", fieldtype: "Int", reqd: 1},
                    {fieldname: "profile", label: "Text (<=200 bytes)", fieldtype: "Small Text", reqd: 1},
                ],
                "set_user_profile");
        }, __("System"));

        // ==================================================================
        // Danger Zone -- destructive wipes
        // ==================================================================
        frm.add_custom_button(__("Delete User (device-side)"), () => {
            prompt(__("Delete User"),
                [
                    {fieldname: "enrollid", label: "Enroll ID", fieldtype: "Int", reqd: 1},
                    {fieldname: "backupnum", label: "What to delete",
                     fieldtype: "Select",
                     options: "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n12\n13",
                     default: "13",
                     description: "0-9 = fp slot, 10 = pwd, 11 = card, 12 = all fp, 13 = everything"},
                ],
                "delete_user", {
                    confirmMsg: __("Delete this credential from the device? This cannot be undone."),
                });
        }, __("Danger Zone"));

        frm.add_custom_button(__("Clean All Logs"), () => {
            enqueue("clean_logs", {}, {
                confirmMsg: __("Delete ALL logs on the device? This cannot be undone."),
            });
        }, __("Danger Zone"));

        frm.add_custom_button(__("Clean All Users"), () => {
            enqueue("clean_users", {}, {
                confirmMsg: __("Delete ALL users on the device? This cannot be undone."),
            });
        }, __("Danger Zone"));

        frm.add_custom_button(__("Demote All Admins"), () => {
            enqueue("clean_admins", {}, {
                confirmMsg: __("Convert all device administrators to normal users?"),
            });
        }, __("Danger Zone"));

        frm.add_custom_button(__("Initialize System (wipe users+logs)"), () => {
            enqueue("init_system", {}, {
                confirmMsg: __("Wipe ALL users AND ALL logs? Settings preserved. Cannot be undone."),
            });
        }, __("Danger Zone"));

        // ==================================================================
        // Advanced
        // ==================================================================
        frm.add_custom_button(__("Send Custom Command"), () => {
            prompt(__("Send Custom Command"),
                [{
                    fieldname: "cmd_json", label: "Raw JSON",
                    fieldtype: "Code", options: "JSON", reqd: 1,
                    description: 'Example: {"cmd": "setdevinfo", "volume": 8}'
                }],
                "send_custom_command");
        }, __("Advanced"));
    },
});
