---
description: Pull a read-only snapshot of NAC schedules (Outlook calendars + Metabase) into data/raw/
argument-hint: "[days-back] [days-ahead]  (default 7 28)"
---

# /refresh-data

Pull a fresh, **read-only** snapshot of NAC schedules into `data/raw/`. The
Streamlit app only reads the files this writes; it never calls a connector.

## Ground rules (stop if any can't be met)

- **Read-only.** Never create, edit, accept, decline or delete anything in Outlook, Metabase or Salesforce.
- **Real data stays on this machine.** Write only under `data/raw/`. Before writing anything, run
  `git check-ignore data/raw/x`; it must print `data/raw/x`. If it doesn't, stop and fix `.gitignore`.
- **Data minimization.** Never pull or store disability, health, height/weight, contact (phone, email in
  text, address), scholarship or payment fields. Strip Teams/Zoom join links, meeting IDs and passcodes.
  Don't open full event bodies (`read_resource`); the search results' `summary` preview is enough.
- Never use `aa.experiences`, `aa.month_totals` or `aa.month_totals_v2`.

## 1. Window

Default: 7 days back through 28 days ahead of today (`REFRESH_DAYS_BACK` / `REFRESH_DAYS_AHEAD` in
`roundup/config.py`). `$ARGUMENTS` may override: first number = days back, second = days ahead.
Call the first day START and the last day END (inclusive), as `YYYY-MM-DD`.

## 2. Clear staging

Delete `data/raw/staging/` if it exists. Everything below writes into it.

## 3. Outlook calendars (Microsoft 365 connector)

Calendars (mailboxes at `@nationalabilitycenter.org`) are listed in `OUTLOOK_CALENDARS` in
`roundup/config.py`: `adventureschedule`, `customschedule`, `vehicleschedule`, `camps`,
`internschedule`, `equestrian` (NAC Equestrian), `volunteer` (NAC Volunteer) and `coachinterns`
(COACH Interns). The Ski & Snowboard
calendar is `nac.skiboard@nationalabilitycenter.org`; it is commented out there because this account
gets "item not found" (no shared access yet). Once access is granted, uncomment it and it will be pulled
like the others.

`intern.schedule@` and `coach.interns@` (in `CALENDAR_ALIASES`) are other spellings of `internschedule@`
and `coachinterns@`. Pull each calendar once, under the name in `OUTLOOK_CALENDARS`, never under both
spellings. If that name returns "item not found", try the other spelling once and write its pages under
the main name (`cal: "coachinterns"`); `roundup.refresh` also files an alias under the main name. The Volunteer and
COACH calendars mostly hold copies of programs already on another calendar. The app merges copies with
the same subject, start and end, so report any copy whose subject differs from the program calendar's.
If one of them returns "item not found", skip it, say so, and carry on with the rest.

Pull each calendar in its own subagent (they can run in parallel). For each:

1. Load the tool with ToolSearch `select:mcp__61521990-5c4e-4354-b025-c190fcde9dc3__outlook_calendar_search`.
2. Call it with `query: "*"`, `calendarOwnerEmail: <mailbox>@nationalabilitycenter.org`,
   `afterDateTime: "<START>T00:00:00"`, `beforeDateTime: "<END+1 day>T00:00:00"`, `limit: 25`, `offset: 0`.
   Keep calling with `offset = nextOffset` until a page has no `nextOffset`.
3. After each page, Write `data/raw/staging/outlook/<calendar>/page_<offset, 4 digits>.jsonl`: one JSON
   object per event, one per line, with exactly these keys:

| key | value |
|---|---|
| `cal` | calendar short name, e.g. `adventureschedule` |
| `id` | event `id` exactly |
| `subject` | `subject`, with phone numbers, email addresses and URLs removed. If it reveals a medical, health or personal reason (doctor, surgery, sick, therapy…), replace that part with `Time off`. |
| `start`, `end` | `start.dateTime` / `end.dateTime` exactly as returned (wall-clock) |
| `tz` | `start.timeZone` |
| `all_day` | `isAllDay` |
| `location` | `location` or `""` |
| `attendees` | `namedAttendees` as `[[name, address], …]` (or `[]`), **only** addresses at `@nationalabilitycenter.org` or `@discovernac.org`. Drop partners, schools and other guests entirely. |
| `categories` | `categories` list |
| `show_as` | `showAs` |
| `cancelled` | `isCancelled` |
| `notes` | From `summary`, keep **only** these lines if present, joined with ` \| `: `Lesson Time…`, `Staff…`, `Interns/Volunteer…`, `Scheduled By <name>`, `Date Scheduled <date>`. Drop everything else (participant names, MOD phone numbers, medical or personal details, links, meeting IDs, passcodes). When unsure, drop it. |

Places are not reasons: "MMC" (McGrath Mountain Center), "on Campus" and "OFF" stay as written; only a
medical or personal reason becomes `Time off`. When a page is too long to show, the connector saves it to a
file and names the path: convert that file with a short Python script rather than copying events by hand
(hand-copied ids break the "Open in Outlook" links).

4. Report back only: events written, pages, the date range covered, distinct attendee addresses that
   look like rooms, vehicles or other resources (with display names), any address that looks like a
   shared calendar not in `OUTLOOK_CALENDARS` (Ski & Snowboard, Equestrian and the like), and up to 5
   subjects that look hard to parse. No participant names.

## 4. Metabase (Salesforce data)

Load `execute_query` with ToolSearch `select:mcp__35ddccd1-643e-4d7b-9db0-cbac1883c4ab__execute_query`.
Database 34 (BigQuery), schema `aa`. Run each query below with START/END substituted, `row_limit: 2000`,
following `next_cursor` until `truncated` is false. Write each result to
`data/raw/staging/metabase/<name>.json` as `{"columns": [<col names in order>], "rows": [<rows exactly as returned>]}`.
Most results are too long to show and are saved to a file whose path the tool names (one JSON line with
`cols`, `rows`, `truncated` and `next_cursor`). Build the staging file from those saved pages with a short
Python script (`cols[i].name` gives the column names); never retype rows. Each page's `next_cursor` is in
its saved file.

**portal_offerings** (`aa.portal_offering`, table 2839; offerings with capacity only):
```json
{"lib/type":"mbql/query","database":34,"stages":[{"lib/type":"mbql.stage/mbql","source-table":2839,
 "fields":[["field",{},52339],["field",{},52340],["field",{},52360],["field",{},52361],["field",{},52362],
  ["field",{},52352],["field",{},52356],["field",{},52354],["field",{},52363],["field",{},52345],
  ["field",{},52351],["field",{},52364],["field",{},52365],["field",{},52366],["field",{},52367],
  ["field",{},52373],["field",{},52374],["field",{},52358],["field",{},52368],["field",{},52369],["field",{},52375]],
 "filters":[["between",{},["field",{},52360],"START","END"],[">",{},["field",{},52364],0]],
 "order-by":[["asc",{},["field",{},52360]],["asc",{},["field",{},52361]]]}]}
```

**lodge** (`aa.lodge_reservations`, table 2740, Booker25; stays overlapping the window):
```json
{"lib/type":"mbql/query","database":34,"stages":[{"lib/type":"mbql.stage/mbql","source-table":2740,
 "fields":[["field",{},51712],["field",{},51715],["field",{},51716],["field",{},51717],["field",{},51718],
  ["field",{},51721],["field",{},51724],["field",{},51728],["field",{},51727],["field",{},51714]],
 "filters":[[">=",{},["field",{},51716],"START"],["<=",{},["field",{},51715],"END"]],
 "order-by":[["asc",{},["field",{},51715]]]}]}
```

**group_estimates** (`aa.group_exp`, table 200, future rows only; estimates, no revenue or scholarship):
```json
{"lib/type":"mbql/query","database":34,"stages":[{"lib/type":"mbql.stage/mbql","source-table":200,
 "fields":[["field",{},24800],["field",{},24804],["field",{},50029],["field",{},24814],["field",{},24815],
  ["field",{},24817],["field",{},24818],["field",{},24823],["field",{},49996],["field",{},47820],
  ["field",{},24819],["field",{},52405]],
 "filters":[["=",{},["field",{},24821],1],["between",{},["field",{},24804],"START","END"]],
 "order-by":[["asc",{},["field",{},24804]]]}]}
```

**group_history** (`aa.group_exp`, table 200, past rows only, for the Sales page's "Past groups to
invite back"). Call HSTART the day `SALES_LEAD_YEARS` (2) years before START. Organization, date,
program and group size only: never revenue, prices, scholarship or opportunity names. Cancelled
bookings and group names that mention a family or household (a private party, not an organization)
are left out here and dropped again in step 5. About 6,000 rows: expect three pages.
```json
{"lib/type":"mbql/query","database":34,"stages":[{"lib/type":"mbql.stage/mbql","source-table":200,
 "fields":[["field",{},24800],["field",{},24804],["field",{},50029],["field",{},24814],["field",{},24815],
  ["field",{},24818],["field",{},24823],["field",{},49996],["field",{},24819]],
 "filters":[["=",{},["field",{},24821],0],["between",{},["field",{},24804],"HSTART","END"],
  ["does-not-contain",{"case-sensitive":false},["field",{},24814],"cancel"],
  ["does-not-contain",{"case-sensitive":false},["field",{},50029],"family"],
  ["does-not-contain",{"case-sensitive":false},["field",{},50029],"household"]],
 "order-by":[["asc",{},["field",{},24804]]]}]}
```

HandsOn Connect (volunteer shifts) is **not** in Metabase. If volunteer shifts are needed, export them
from HandsOn Connect and drop the file in `data/raw/manual/` (see `MANUAL_SOURCES` in config.py).

## 5. Build the snapshot

```powershell
.\.venv\Scripts\python.exe -m roundup.refresh --start START --end END
```

This cleans the staging files a second time (phones, emails, links, meeting IDs, non-whitelisted
columns), writes `data/raw/outlook_events.csv`, `portal_offerings.csv`, `lodge.csv`,
`group_estimates.csv`, `group_history.csv` and `refreshed_at.txt`, then deletes `data/raw/staging/`.
If the group_history pull failed or was skipped, the last `group_history.csv` is kept, and it says so.

## 6. Ski & Snowboard sheet (when the user has it)

Salesforce never lists an instructor: instructors come from the ski team's sheet (a Google Sheet, one
tab per day). The app lines the two up by day and half day (`roundup/skisync.py`), so the sheet should
be as fresh as the Salesforce pull.

- Ask the user for the sheet downloaded as Excel (in Google Sheets: File > Download > Microsoft Excel),
  or use a path they already gave. Do not open, copy or quote the workbook: it holds participant names
  and support notes. The importer keeps initials and the schedule shape only.
- Import it. Only cleaned rows are written, to `data/raw/ski_schedule.csv`:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski "<path to the .xlsx>"
```

- The last line it prints says how the sheet lines up with Salesforce. Pass that on.
- If the user has no fresh copy, skip this step and say so: the ski board shows when the sheet was last
  imported, and days past the sheet show Salesforce bookings without instructors.
- Before the first import of the check-off document, the lesson coverage sheet or the Salesforce "Ski and
  Snowboard daily log" export (the ski audit's step 1), ask the user to save the exports under
  `data_private\schedule-sources\ski\<date>\` with participant notes, medical, disability, age, weight and
  contact columns deleted. Check that `git check-ignore` prints a path there, then run
  `.\.venv\Scripts\python.exe -m roundup.profile_exports "data_private\schedule-sources\ski\<date>"`. It prints
  only file, tab and row counts and fill colors, and writes PROFILE.md beside the exports. Never open
  PROFILE.md or the exports: the user reads it and passes on structure facts only (what each fill means, the
  heading over cancelled rows, section words, the start-time format, column headings, the check-offs'
  new-hire divider, whether rows carry a Salesforce or HandsOn Connect id).
- When the user gives them, import the ski team's other documents after the refresh (both match names to the
  staff list in `data/raw/`, so the refresh comes first; a name that matches nobody is only counted):

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-checkoffs "<path to the check-off .xlsx>"
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-coverage "<path to the lesson coverage .xlsx>"
```

- Salesforce's ski bookings (the "Ski and Snowboard daily log" report, exported to Excel) only on a host with
  `ROUNDUP_SKI_AUDIT_PARTICIPANTS=1`, `ROUNDUP_MATCH_KEY` set and NAC's `[ski_bookings]` columns in
  `data_private\salesforce\mapping.toml`; otherwise it says matching is off and imports nothing:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-bookings "<path to the daily log .xlsx>"
```

- Each prints counts only. The ski and ski-bookings imports also keep a dated copy in `data/raw/snapshots/`
  (What changed, and AUD-12), deleted after 30 days.

## 7. Equestrian session sheet (when the user has it)

The Equestrian team's sheet (a Google Sheet, one tab per week) holds every private, group and EAL
session with its horses and volunteer roles. The NAC Equestrian Outlook calendar holds the groups too;
the app pairs them (`roundup/eqsync.py`) only for days the Outlook pull covers, so pick a refresh end
date at or past the sheet's last day when the user wants the whole sheet compared.

- Ask for the sheet downloaded as Excel, or use a path the user already gave. Do not open, copy or quote
  the workbook: it holds riders' and volunteers' names and support and medical notes. The importer keeps
  initials, instructor first names, horses, group names and volunteer counts only.
- Import it. Only cleaned rows are written, to `data/raw/equestrian_schedule.csv`:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule equestrian "<path to the .xlsx>"
```

- The last line it prints says how the sheet lines up with the Outlook calendar. Pass that on.

## 8. Report

Tell the user the row counts per file, the window, anything unparsed or unmapped (the About the data page
shows the details), and any new room/vehicle/ski-calendar addresses to add to `roundup/config.py`. For
Ski & Snowboard, say which days the sheet covers and any half day where Salesforce has more people booked
than the sheet has in lessons. For Equestrian, say which days the sheet covers and how many groups have
different times or are on only one side.
