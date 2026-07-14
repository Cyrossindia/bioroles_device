# WEBSOCKET+JSON Protocol — Full Command Reference

Transport: raw WebSocket, RFC6455, JSON/UTF-8, default port 7788, no TLS unless added at the bridge.
All examples below are normalized to standards-compliant JSON (the OEM source PDF has curly-quote and
comma-for-colon typos in places — ignore those, this file is corrected).

Legend: **T→S** = terminal-initiated (device sends `cmd`, you reply `ret`). **S→T** = server-initiated
(you send `cmd`, device replies `ret`).

---

## 1. `reg` (T→S) — device registers on connect

```json
{
  "cmd": "reg",
  "sn": "ZX0006827500",
  "cpusn": "123456789",
  "devinfo": {
    "modelname": "tfs30",
    "usersize": 3000, "fpsize": 3000, "cardsize": 3000, "pwdsize": 3000, "logsize": 100000,
    "useduser": 1000, "usedfp": 1000, "usedcard": 2000, "usedpwd": 400, "usedlog": 100000,
    "usednewlog": 5000,
    "fpalgo": "thbio3.0",
    "firmware": "th600w v6.1",
    "time": "2016-03-25 13:49:30",
    "mac": "00-01-A9-01-00-01"
  }
}
```

Reply success:
```json
{"ret": "reg", "result": true, "cloudtime": "2016-03-25 13:49:30", "nosenduser": true}
```
`nosenduser: true` tells the device NOT to auto-push newly keypad-enrolled users via `senduser` —
use this if you'd rather pull the full list yourself via `getuserlist`. Reply failure:
```json
{"ret": "reg", "result": false, "reason": "did not reg"}
```

---

## 2. `sendlog` (T→S) — device pushes attendance/access/door-event logs

```json
{
  "cmd": "sendlog",
  "sn": "zx12345678",
  "count": 2,
  "logindex": 10,
  "record": [
    {
      "enrollid": 1,
      "time": "2016-03-25 13:49:30",
      "mode": 0,
      "inout": 0,
      "event": 0,
      "temp": 36.5,
      "verifymode": 13,
      "image": "<base64>"
    }
  ]
}
```

Field meaning depends on whether `enrollid` is 0:

**`enrollid != 0`** (a real user event):
- `mode`: 0 fingerprint, 1 card, 2 password (some docs show 3 for card — check per-model firmware note)
- `inout`: 0 = master machine (inside), 1 = child machine (outside) — access controllers can have a
  child reader on the far side of the door
- `event`: 0 = normal; 1–16 are customizable, some keypad models (tfs20/tfs30) map F1–F4 press to
  specific values for on-duty/off-duty style tagging
- `temp`: people temperature, only on temperature-capable models
- `verifymode: 13`: QR-code verify, AI devices only
- `image`: base64 punch photo, AI face devices only

**`enrollid == 0`** (door/system status event, NOT a user event):
- `mode`: 0, `inout`: 1
- `event` is one of: `CLOSED`, `OPENED`, `HAND_OPEN` (exit button), `PROG_OPEN`/`PROG_CLOSE`
  (software-triggered), `ILLEGAL_OPEN`, `ILLEGAL_REMOVE` (tamper), `ALARM` (input alarm)

Reply success:
```json
{
  "ret": "sendlog", "result": true, "count": 2, "logindex": 10,
  "cloudtime": "2016-03-25 13:49:30", "access": 1,
  "message": "message"
}
```
`access: 1` opens the door / `0` refuses (only meaningful if the device is waiting on this reply to
decide). `message` is shown on AI-device screens when the device is in "server mode."

---

## 3. `senduser` (T→S) — device pushes a keypad-enrolled user

One message per credential slot (`backupnum`). Examples:

Fingerprint:
```json
{"cmd": "senduser", "sn": "zx12345678", "enrollid": 1, "name": "chingzou",
 "backupnum": 0, "admin": 0, "record": "<template string, <=1620 chars thbio3.0 / <=1024 thbio1.0>"}
```
RFID card: `"backupnum": 11, "record": 2352253` (numeric card number)
Password: `"backupnum": 10, "record": 12345678` (max 8 digits)

Reply:
```json
{"ret": "senduser", "result": true, "cloudtime": "2016-03-25 13:49:30"}
```

---

## 4. `sendqrcode` (T→S) — AI device pushes a scanned QR payload

```json
{"cmd": "sendqrcode", "sn": "AI07F123456", "record": "123456"}
```

Reply:
```json
{
  "ret": "sendqrcode", "sn": "AI07F1234567", "result": true,
  "access": 1, "enrollid": 10, "username": "tom",
  "message": "ok", "voice": "ok"
}
```

---

## 5. `getuserlist` (S→T) — paged list of all users

Request first page:
```json
{"cmd": "getuserlist", "stn": true}
```
Reply (up to 40 records/page):
```json
{
  "ret": "getuserlist", "sn": "zx12345678", "result": true,
  "count": 40, "from": 0, "to": 39,
  "record": [
    {"enrollid": 1, "admin": 0, "backupnum": 0},
    {"enrollid": 2, "admin": 1, "backupnum": 0},
    {"enrollid": 3, "admin": 0, "backupnum": 10}
  ]
}
```
Request next page: `{"cmd": "getuserlist", "stn": false}` → device replies with `from`/`to` advanced.
Keep requesting until `record: []` / `count: 0` comes back — that's the end-of-list signal, not a
special "done" flag.

---

## 6. `getuserinfo` (S→T) / `setuserinfo` (S→T, download to device) — single credential

Request:
```json
{"cmd": "getuserinfo", "sn": "zx12345678", "enrollid": 1, "backupnum": 0}
```
Reply:
```json
{
  "ret": "getuserinfo", "sn": "zx12345678", "result": true,
  "enrollid": 1, "name": "chingzou", "backupnum": 0, "admin": 0,
  "record": "aabbccdd..."
}
```
`backupnum: 50` (photo) → `record` is base64. `backupnum: 11` (card) → `record` is numeric.
`backupnum: 10` (password) → `record` is numeric (max 8 digits).

`setuserinfo` (push a credential down to the device) uses the identical field shape but as a `cmd`:
```json
{"cmd": "setuserinfo", "enrollid": 1, "name": "chingzou", "backupnum": 0, "admin": 0,
 "record": "aabbccdd..."}
```
Reply: `{"ret": "setuserinfo", "result": true}`

---

## 7. `deleteuser` (S→T)

```json
{"cmd": "deleteuser", "enrollid": 1, "backupnum": 0}
```
`backupnum`: 0–9 = that fingerprint slot; 10 = password; 11 = card; **12 = all fingerprints**;
**13 = everything** (fingerprints + card + password + name). Reply: `{"ret": "deleteuser", "result": true}`

---

## 8. `getusername` (S→T) / `setusername` (S→T, batched)

```json
{"cmd": "getusername", "sn": "zx12345678", "enrollid": 1}
→ {"ret": "getusername", "result": true, "record": "chingzou"}
```
```json
{"cmd": "setusername", "count": 50,
 "record": [{"enrollid": 1, "name": "chingzou"}, {"enrollid": 2, "name": "chingzou2"}]}
→ {"ret": "setusername", "result": true}
```
Max 50 records per `setusername` message.

---

## 9. `enableuser` (S→T)

```json
{"cmd": "enableuser", "enrollid": 1, "enflag": 1}
```
`enflag`: 1 = enable, 0 = disable. Reply: `{"ret": "enableuser", "result": true}`

---

## 10. `cleanuser` (S→T) / `cleanlog` (S→T) / `cleanadmin` (S→T) / `initsys` (S→T)

All take no extra params, all reply `{"ret": "<same>", "result": true}`.
- `cleanuser`: delete all users.
- `cleanlog`: delete all logs.
- `cleanadmin`: demote all admins to normal users.
- `initsys`: delete all users AND all logs; settings/config untouched.

---

## 11. `getnewlog` (S→T, paged, unsynced only) / `getalllog` (S→T, paged, optional date range)

```json
{"cmd": "getnewlog", "stn": true}
```
```json
{"cmd": "getalllog", "stn": true, "from": "2018-11-1", "to": "2018-12-30"}
```
Reply shape (both), paged like `getuserlist` but up to 1000 records/page:
```json
{
  "ret": "getnewlog", "sn": "zx12345678", "result": true,
  "count": 1000, "from": 0, "to": 49,
  "record": [
    {"enrollid": 1, "time": "2016-03-25 13:49:30", "mode": 0, "inout": 0, "event": 0}
  ]
}
```
Same `enrollid == 0` door-event caveat as `sendlog` applies here.

---

## 12. `reboot` (S→T)

```json
{"cmd": "reboot"}
```
**No reply is sent** — the device reboots immediately on receipt.

---

## 13. `settime` (S→T) / `gettime` (S→T)

```json
{"cmd": "settime", "cloudtime": "2016-03-25 13:49:30"} → {"ret": "settime", "result": true}
{"cmd": "gettime"} → {"ret": "gettime", "sn": "zx12345678", "time": "2022-11-09 19:31:49"}
```

---

## 14. `setdevinfo` (S→T) / `getdevinfo` (S→T)

All fields in `setdevinfo` are independently optional — send only what you want to change:
```json
{
  "cmd": "setdevinfo",
  "deviceid": 1,
  "language": 0,
  "volume": 0,
  "screensaver": 0,
  "verifymode": 0,
  "sleep": 0,
  "userfpnum": 3,
  "loghint": 1000,
  "reverifytime": 0
}
```
- `screensaver`: 0 = never, 1–255 = seconds of inactivity before screensaver.
- `sleep`: 0 = no sleep, 1 = sleep but fingerprint sensor stays on.
- `userfpnum`: fingerprints allowed per user, 1–10 (default 3).
- `loghint`: warn when free log slots drop below this (0 = no hint).
- `reverifytime`: minutes 0–255 before the same user can re-verify (anti-passback-lite).
- `verifymode` enum:
  - `0` VERIFY_KIND_FP_CARD_PWD — card OR fingerprint OR password
  - `1` VERIFY_KIND_CARD_ADD_FP — card AND fingerprint
  - `2` VERIFY_KIND_PWD_ADD_FP — password AND fingerprint
  - `3` VERIFY_KIND_CARD_ADD_FP_ADD_PWD — card AND fingerprint AND password
  - `4` VERIFY_KIND_CARD_ADD_PWD — card AND password

`getdevinfo` reply mirrors the same fields plus `result`/`sn`.

---

## 15. `opendoor` (S→T)

```json
{"cmd": "opendoor", "doornum": 1}
```
`doornum` (1–4) only applies to access controllers with multiple doors; omit to open all doors.
Normal attendance-only devices ignore `doornum` entirely. Reply: `{"ret": "opendoor", "result": true}`

---

## 16. `setdevlock` (S→T) / `getdevlock` (S→T) — access-control device config

All fields optional/independent on `setdevlock`:
```json
{
  "cmd": "setdevlock",
  "opendelay": 5,
  "doorsensor": 0,
  "alarmdelay": 0,
  "threat": 0,
  "InputAlarm": 0,
  "antpass": 0,
  "interlock": 0,
  "mutiopen": 0,
  "tryalarm": 0,
  "tamper": 0,
  "wgformat": 0,
  "wgoutput": 0,
  "cardoutput": 0,
  "dayzone": [
    {"day": [{"section": "06:00~07:00"}, {"section": "08:30~12:00"}, {"section": "13:00~17:00"},
              {"section": "18:00~21:00"}, {"section": "22:00~23:30"}]},
    {"day": [{"section": "00:01~23:59"}]}
  ],
  "weekzone": [
    {"week": [{"day": 1}, {"day": 1}, {"day": 1}, {"day": 1}, {"day": 1}, {"day": 2}, {"day": 2}]}
  ],
  "lockgroup": [{"group": 1234}, {"group": 126}, {"group": 348}, {"group": 139}, {"group": 15}]
}
```

Field notes:
- `doorsensor`: 0 disable, 1 normally-closed, 2 normally-open.
- `alarmdelay`: minutes (1–255) door can stay open before alarm; 0 = disable.
- `threat`: 0 disable, 1 open+alarm, 2 alarm only, 3 open only.
- `InputAlarm`: 0 disable, 1 alarm-1 output, 2 alarm-2 output.
- `antpass`: 0 disable, 1 host machine inside, 2 host machine outside.
- `mutiopen`: 0 disable, 1–4 = that many people must press finger simultaneously to open.
- `tryalarm`: 0 disable, 1–10 = wrong-finger attempts before alarm.
- `wgformat`: 0 = 26-bit Wiegand, 1 = 34-bit.
- `wgoutput`: 0 = enroll id, 1 = "1" + enroll id, 2 = device id + enroll id.
- `cardoutput`: if a user has a registered card but verifies by finger, output the card number on
  Wiegand anyway (1 = enable).
- **`dayzone`**: up to 8 groups ("days"), each with up to 5 time `section`s. A day with a single
  `"00:00~00:00"` section means "never accessible all day"; `"00:01~23:59"` means "accessible all day."
- **`weekzone`**: up to 8 groups ("weeks"), each mapping Monday–Sunday (7 entries, in order) to a
  `dayzone` index (1-based). **The relationship**: a user's `setuserlock.weekzone` value selects a
  weekzone group → that group's entry for *today's weekday* gives a dayzone index → that dayzone's
  `section`s are checked against the current time to allow/deny. Both layers are needed; a `weekzone`
  pointing at a dayzone with an always-open section will open every day it's scheduled, others won't.
- **`lockgroup`**: multi-person-unlock rule sets, referenced by digits — e.g. `"group": 129` means
  users tagged group 1, group 2, and group 9 (via `setuserlock.group`) must all present credentials
  together to unlock; `"group": 119` would need two group-1 users plus one group-9 user.

Reply (both directions): mirrors the same shape with `result`/`sn` added, or
`{"ret": "setdevlock", "result": false, "reason": 1}` on failure.

---

## 17. `getuserlock` (S→T) / `setuserlock` (S→T, batched) / `deleteuserlock` (S→T) / `cleanuserlock` (S→T)

```json
{"cmd": "getuserlock", "enrollid": 1}
→ {
    "ret": "getuserlock", "sn": "zx12345678", "result": true, "enrollid": 1,
    "weekzone": 1, "weekzone2": 1, "weekzone3": 1, "weekzone4": 1,
    "group": 1,
    "starttime": "2016-03-25 01:00:00", "endtime": "2099-03-25 23:59:00"
  }
```
`weekzone`–`weekzone4` are for access-controller doors 1–4 respectively (single-door devices only use
`weekzone`). `group`: 0 = no multi-person-unlock group, 1–9 = belongs to that `lockgroup` digit.

```json
{"cmd": "setuserlock", "count": 40, "record": [
  {"enrollid": 1, "weekzone": 1, "weekzone2": 1, "weekzone3": 1, "weekzone4": 1, "group": 1,
   "starttime": "2016-03-25 01:00:00", "endtime": "2099-03-25 23:59:00"}
]}
```
```json
{"cmd": "deleteuserlock", "enrollid": 1}   // single user
{"cmd": "cleanuserlock"}                    // all users
```

---

## 18. `getquestionnaire` (S→T) / `setquestionnaire` (S→T)

On-device "select an event" prompt (e.g. tag a punch as in/out/on-duty/off-duty), optionally gated
by a time schedule or requiring a card swipe first.

```json
{
  "cmd": "setquestionnaire",
  "title": "inout event",
  "voice": "please select",
  "errmsg": "please select",
  "radio": true,
  "optionflag": 0,
  "usequestion": true,
  "useschedule": true,
  "card": 0,
  "items": ["in", "out", "onduty", "offduty"],
  "schedules": ["00:01-11:12*1", "11:30-12:30*3", "13:00-19:00*4", "00:00-00:00*0",
                "00:00-00:00*0", "00:00-00:00*0", "00:00-00:00*0", "00:00-00:00*0"]
}
```
- `radio`: true = single choice, false = multiple choice (up to 8 items; single choice up to 16).
- `optionflag`: for multi-select, marks which item is mandatory.
- `schedules` format: `"HH:MM-HH:MM*item_index"`, up to 8 entries — restricts which items are valid
  choices during which time window.
- `card`: swiping a card triggers the questionnaire to appear (0 = disabled).

`getquestionnaire` request: `{"cmd": "getquestionnaire", "stn": true}` (mirrors `setquestionnaire`
shape in the reply).

---

## 19. `getholiday` (S→T) / `setholiday` (S→T)

```json
{
  "cmd": "setholiday",
  "holidays": [
    {"name": "holiday1", "startday": "01-01", "endday": "01-01", "shift": 0, "dayzone": 0}
  ]
}
```
Max 30 holiday entries. `startday`/`endday` are `MM-DD` (recur yearly). `shift`/`dayzone` reference
the attendance-shift / access dayzone to apply during the holiday window.

---

## 20. `setuserprofile` (S→T) / `getuserprofile` (S→T)

```json
{"cmd": "setuserprofile", "enrollid": 1, "profile": "message"}
```
`enrollid: 0` = device-wide public message; `enrollid: 1,2,3...` = per-user note. Max 200 bytes.

---

## 21. `adduser` (S→T) — remote-triggered self-enrollment

```json
{"cmd": "adduser", "enrollid": 1, "backupnum": 50, "admin": 0, "name": "TEST", "flag": 10}
```
`flag: 10` means "start automatic registration" — the device prompts the person standing at it to
capture the credential specified by `backupnum` right now, rather than you pushing pre-captured
template data via `setuserinfo`.
