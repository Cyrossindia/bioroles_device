# Proposed Frappe DocType Schemas

These are starting points, not gospel — adjust naming/fields to fit the target app. All DocTypes
below assume a custom app (e.g. `bio_device`) rather than bolting onto core HR doctypes, per the
project's chosen data model. If a later phase wants attendance to also land in `Employee Checkin`,
add that as a second write inside the same whitelisted method rather than replacing this model.

---

## Bio Device

One row per physical terminal.

| Field | Type | Notes |
|---|---|---|
| `sn` | Data (unique, primary) | Terminal serial number, from `reg` |
| `cpusn` | Data | CPU serial, from `reg` |
| `model_name` | Data | e.g. `tfs30`, `th600w` |
| `firmware` | Data | |
| `mac` | Data | |
| `fpalgo` | Data | e.g. `thbio3.0` |
| `usersize` / `fpsize` / `cardsize` / `pwdsize` / `logsize` | Int | Capacities |
| `useduser` / `usedfp` / `usedcard` / `usedpwd` / `usedlog` / `usednewlog` | Int | Usage, refreshed on each `reg` |
| `no_send_user` | Check | Mirrors what you told the device in the `reg` reply |
| `last_seen` | Datetime | Bump on every message from this `sn` |
| `status` | Select: Online / Offline | Set Offline via a scheduled job if no message in N minutes |
| `bridge_host` | Data | Which bridge process/connection currently owns this device (useful once you have >1 bridge) |

---

## Bio Device User

One row per `enrollid` (per device — `enrollid` is only unique within a device's own namespace, so
the natural key is `(device, enrollid)`).

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | |
| `enrollid` | Int | |
| `user_name` | Data | |
| `admin` | Select: 0 Normal / 1 Administrator / 2 Super User | |
| `enabled` | Check | Mirrors `enableuser` |
| `employee` | Link → Employee | Optional, only if/when bridging into HR |

Unique index on (`device`, `enrollid`).

### Bio Device Credential (child table of Bio Device User)

| Field | Type | Notes |
|---|---|---|
| `backupnum` | Int | 0–9 fp, 10 password, 11 card, 20–27 face, 30–37 palm, 50 photo |
| `record_text` | Data | For password/card (numeric) |
| `record_blob` | Text / Attach | For fingerprint/face/palm templates and base64 photos — use Attach if you want it as a downloadable file, Long Text if you'll only ever push it back to a device programmatically |

---

## Bio Device Log

One row per attendance/access/door event. This is the highest-volume doctype — index accordingly.

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | |
| `logindex` | Int | From `sendlog`, used for dedup — unique with `device` |
| `enrollid` | Int | 0 = door/system event, not a user |
| `bio_device_user` | Link → Bio Device User | Resolved from `(device, enrollid)`, null if `enrollid = 0` |
| `event_time` | Datetime | |
| `mode` | Select: 0 Fingerprint / 1 Card / 2 Password | Only meaningful when `enrollid != 0` |
| `inout` | Select: 0 In / 1 Out | |
| `event_code` | Int | Raw `event` value — decode per the door-event enum when `enrollid = 0` |
| `temp` | Float | Only on temp-capable models |
| `verifymode` | Int | 13 = QR |
| `image` | Attach | Base64 punch photo, AI face models only |
| `is_door_event` | Check | Convenience flag = `(enrollid == 0)`, set at insert time |

Unique index on (`device`, `logindex`) for idempotent re-delivery handling.

---

## Bio Device Lock Config

One row per `Bio Device` (1:1) — access-control-wide settings.

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device (unique) | |
| `opendelay` | Int | Seconds |
| `doorsensor` | Select: 0 Disable / 1 NC / 2 NO | |
| `alarmdelay` | Int | Minutes, 0 = disable |
| `threat` | Select: 0 Disable / 1 Open+Alarm / 2 Alarm only / 3 Open only | |
| `input_alarm` | Select: 0 Disable / 1 Alarm1 / 2 Alarm2 | |
| `antpass` | Select: 0 Disable / 1 Host inside / 2 Host outside | |
| `interlock` | Check | |
| `mutiopen` | Int | 0 disable, 1-4 people required |
| `tryalarm` | Int | 0 disable, 1-10 attempts |
| `tamper` | Check | |
| `wgformat` | Select: 0 26-bit / 1 34-bit | |
| `wgoutput` | Select: 0 Enroll id / 1 1+Enroll id / 2 Device id+Enroll id | |
| `cardoutput` | Check | |
| `dayzone_json` | JSON | Raw `dayzone` array, up to 8 groups |
| `weekzone_json` | JSON | Raw `weekzone` array, up to 8 groups |
| `lockgroup_json` | JSON | Raw `lockgroup` array |

Keep the schedule structures as JSON rather than fully normalizing — they're only ever read/written
as a whole blob by the protocol, so normalizing buys little and adds a lot of child-table plumbing.

---

## Bio Device User Lock

Per-user access schedule, one row per `(device, enrollid)`.

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | |
| `enrollid` | Int | |
| `bio_device_user` | Link → Bio Device User | |
| `weekzone` | Int | Door 1 (or single-door devices) |
| `weekzone2` / `weekzone3` / `weekzone4` | Int | Doors 2-4, access controllers only |
| `lock_group` | Int | 0 = none, 1-9 = `lockgroup` membership |
| `starttime` / `endtime` | Datetime | Validity window |

---

## Bio Device Holiday

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | Or make this global/shared if holidays apply fleet-wide |
| `holiday_name` | Data | |
| `startday` / `endday` | Data | `MM-DD`, recurs yearly |
| `shift` | Int | |
| `dayzone` | Int | |

---

## Bio Device Questionnaire Config

One row per `Bio Device` (1:1).

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device (unique) | |
| `title` / `voice` / `errmsg` | Data | |
| `radio` | Check | Single vs multi-select |
| `optionflag` | Int | |
| `usequestion` / `useschedule` | Check | |
| `card` | Check | Card-swipe triggers prompt |
| `items_json` | JSON | List of up to 8 (multi) / 16 (single) items |
| `schedules_json` | JSON | List of up to 8 `"HH:MM-HH:MM*item_index"` strings |

---

## Bio Device QR Log

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | |
| `qr_record` | Data | Raw scanned payload |
| `enrollid` | Int | Resolved match, if any |
| `username` | Data | |
| `access_granted` | Check | |
| `message` / `voice` | Data | What was shown/said back |
| `scanned_at` | Datetime | |

---

## Bio Device User Profile

| Field | Type | Notes |
|---|---|---|
| `device` | Link → Bio Device | |
| `enrollid` | Int | 0 = device-wide public message |
| `profile_text` | Small Text | Max 200 bytes per protocol |
