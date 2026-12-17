# Decisions the owner still has to make

For the associate program director who owns Roundup (the owner), with Leadership where a decision would
change Roundup's ground rules. Each decision says what Roundup does today (the default, which holds until
someone decides), where that lives in the code, and who should weigh in. Roles only, never names.

When a decision is made, write the date and the role that made it under it, then change the default in
the code. What Roundup needs from other people is in [ASKS.md](ASKS.md).

## Decide now

### 1. The limits marked TO CONFIRM

**Today:** Roundup checks against the placeholder numbers below, and **About the data** lists each one as
TO CONFIRM, so a program manager can't yet fully trust a flag built on one.
**Where:** rule numbers in `roundup/rules_catalog.toml` (each rule's `settings` and `status`), which
`roundup/config.py` reads; the other settings in `roundup/config.py`.
**Who:** the team named in each row.

| Limit | Today | Where | Confirms |
|---|---|---|---|
| A horse's lessons | 3 a day, 12 a week | `rules_catalog.toml`, `horse_work_limit` | Equestrian |
| Horses working in the Indoor Arena at once | 5; in Winter, lessons at the Equestrian Center count against it | `rules_catalog.toml`, `arena_horse_limit` | Equestrian |
| More lessons at once than instructors who usually work then | checked for Equestrian | `rules_catalog.toml`, `staffable_capacity` | Equestrian |
| Participants one staff member supports | 6 at support level I, 3 at level II, 1 at level III; Booking uses it to work out the staff a group needs | `config.py`, `SUPPORT_RATIO` | Program managers (Recreation, Groups & Military) |
| Programs in one Recreation time block | 6 in Summer and Fall, 2 in Winter and Spring; individual lessons count | `rules_catalog.toml`, `block_capacity`; `config.py`, `SEASONS` and `BLOCK_CAP_CODES` | Recreation |
| Hourly staff's week | 41 hours at most | `rules_catalog.toml`, `weekly_hours` | Leadership |
| Days off | at least 2 a week, volunteers aside | `rules_catalog.toml`, `days_off` | Leadership |
| Program specialists' hours | 30 to 40 a week | `rules_catalog.toml`, `specialist_hours` | Leadership |
| Shared bikes | 8 adaptive bikes for cycling and mountain biking, 6 fat tire bikes | `rules_catalog.toml`, the `[[pool]]` entries and `equipment_pool` | Equipment team |
| Lodge turnovers | 4 rooms a day, before the 4 PM check-in | `rules_catalog.toml`, `lodge_turnover` | Lodge & operations |
| Volunteers still needed | flagged from 3 days out | `rules_catalog.toml`, `volunteer_unfilled` | Volunteer team |
| A group facilitator booked for a group's whole day | helping with a program during it is allowed, not a double-booking | `rules_catalog.toml`, the `[[allowed]]` entry `facilitator_day_and_program` | Groups & Military |
| Sales: the periods shown | the next 7, 14 and 28 days | `config.py`, `SALES_LOOK_AHEAD_DAYS` | Group reservations and marketing |
| Sales: last-minute spots | open spots within 3 days | `config.py`, `SALES_LAST_MINUTE_DAYS` | Group reservations and marketing |
| Sales: a class to push | under half full, with at least 4 spots left | `config.py`, `SALES_PUSH_BELOW` and `SALES_PUSH_MIN_SPOTS` | Group reservations and marketing |
| Sales: the next step for a group booked ahead | one step per Salesforce stage, from "Make first contact and offer dates" onward | `config.py`, `SALES_STAGE_STEPS` | Group reservations and marketing |
| Sales: groups to invite back | a visit from two weeks before to 60 days after this date last year, looking back 2 years | `config.py`, `SALES_LEAD_SEASON_DAYS` and `SALES_LEAD_YEARS` | Group reservations and marketing |

Smaller settings are marked TO CONFIRM too: season boundaries and which programs run in which season,
ski lesson and shift times, the hours behind Morning, Afternoon and Evening on My availability,
instructor level names, the school-schedule codes, the TV board's timing, when a source counts as out of
date (30 hours), and the share of NAC's daily Salesforce API allowance at which Roundup slows down (70%)
and stops (85%). The README's "Still to confirm with NAC staff" and the About the data page list them.

**To record one:** change the value, set the catalog rule's `status` to `"confirmed"` (or remove the TO
CONFIRM note in `config.py`), and run the tests: `tests/test_catalog.py` checks every catalog entry. The
catalog holds NAC's defaults; the team a rule belongs to can still change it for its own programs on
Conflicts > Rules, which Roundup keeps in its own store.

### 2. Volunteer names on NAC's own copy

**Today:** off. With real data, confirmed volunteers are counted, never named. The sample always shows
its invented names.
**Where:** `SHOW_VOLUNTEER_NAMES` in `roundup/config.py`, turned on with
`ROUNDUP_SHOW_VOLUNTEER_NAMES=1` on the computer that runs the real copy; `Context.volunteer_names_ok` in
`roundup/ui.py` reads it.
**What turning it on changes:** confirmed volunteers show as first name and last initial in the
calendar's Day and Agenda views and in an event's details, for everyone who uses NAC's own copy. Never on
the TV board, in exports or in screenshots.
**To decide:** the setting was approved on Dec 16, 2026, but it is still off. Confirm it, and turn it on
where the real copy runs: the owner's PC now, the Azure copy later.
**Who:** the owner, with the volunteer team.

### 3. Who may act on Conflicts

**Today:** as built on Dec 16, 2026. `RIGHTS` in `roundup/store.py` lets Leadership, Lodge & operations
and the Volunteer team review hits, change rules and approve exceptions (`review`, `rules` and
`overrides`), lets Group reservations review, and lets program managers do all three as well as plan.
Before that, Leadership, Lodge & operations and Group reservations could change nothing, and the
Volunteer team only its volunteer needs, files and requests.
`roundup/rulesettings.py` narrows each right to the rules a role answers for, the role the rules catalog
names as approver: program managers the program, people, horse and equipment rules, on their own
programs only; Leadership hours, days off and specialists' hours; Lodge & operations vehicles, rooms and
lodge turnovers; the Volunteer team volunteers still needed. Only that team or Leadership may say a hit
is "Not a problem"; nobody clears another team's hit. Any other role that reviews may say "I'm on it" on
a check, but not on a hit about people's time, and those hits take no free-text note (`PEOPLE_RULES` and
`takes_note`).
**To decide:** keep the wider rights, or put Leadership, Lodge & operations, the Volunteer team and
Group reservations back to view only on Conflicts (take `review`, `rules` and `overrides` out of their
sets in `RIGHTS`).
**Who:** the owner, with Leadership.
There is no sign-in in this draft, so anyone can pick any role under "View as": the rights show what each
role would do, and protect nothing until sign-in is on.

### 4. The public demo: one shared copy, or one per visitor

**Today:** shared. Everyone using the public demo shares one invented schedule, kept in memory, so what
one tester sends reaches the next and the TV board. It starts over each night, whenever the live copy
restarts or loads new code, and when anyone chooses **Start the demo over** under **Demo data** in the
sidebar.
**Where:** `DEMO_STORE` in `roundup/config.py` (`"shared"` unless the host sets
`ROUNDUP_DEMO_STORE=private`); `open_store` and `_demo_box` in `roundup/ui.py`; `shared_demo_store` and
`reset_demo_store` in `roundup/store.py`.
**The trade-off:** shared lets two people test a hand-off, such as a staff member sending a week and a
manager approving it. But anyone with the public address can clear everyone's changes, and anything a
visitor types (a request title, a duty, a horse's name) is seen by every visitor, the TV board included,
until the demo starts over. The public demo may hold only invented data.
**To decide:** keep it shared; or add `ROUNDUP_DEMO_STORE = "private"` to the Streamlit Cloud secrets, so
each visitor gets a copy of their own (one browser tab, until it is reloaded) and hand-offs between two
people stop working; or keep it shared and let only someone with a code start it over (not built).
**Who:** the owner.

### 5. Approvals checked by program, once sign-in exists

**Today:** any program manager can approve any instructor's availability or time off. `Store.decide`
and `Store.decide_submission` in `roundup/store.py` check the role's `approve` right, not the program;
the pages are `_approve_tab` in `roundup/views/team_availability.py` and `pending_list` in
`roundup/views/assign.py`. With no sign-in, "My programs" is each manager's own pick, so a check by
program in the store would protect nothing yet.
**To decide:** once Microsoft sign-in is on, should the store itself refuse an approval for someone
outside the signed-in manager's programs, taken from a People table keyed by each person's Entra ID?
**Who:** the owner, with Leadership.

## Later: decisions that would change ground rule 3

Roundup writes nothing to any other system (ground rule 3 in `CLAUDE.md`), and it reaches Salesforce only
to read (rule 9). Each step below would change that, so each is its own decision, and nothing is built
until the owner and Leadership approve it with the people named. The order follows sections 5 and 6 of
[FUNCTIONAL_REVIEW_2026-12-16.md](FUNCTIONAL_REVIEW_2026-12-16.md).

### 6. Salesforce write-back, first step: Roundup's own records

**Today:** Roundup never writes to Salesforce. `tests/test_salesforce_live.py` fails if any request but
GET (and the one request for a sign-in token) appears in `roundup/salesforce/`. Assignments and approved
weekly hours live only in Roundup's own store; its `TABLES` in `roundup/store.py` are already shaped like
the Salesforce objects they could become.
**The proposal:** Roundup writes two new objects of its own, `Roundup_Assignment__c` and
`Roundup_Availability__c`, and never a booking. One integration user may create and edit those two and
nothing else; nothing is ever deleted (undo sets Status to Withdrawn); each record carries a Roundup key,
so sending it again updates instead of duplicating; and three switches turn it off: a Roundup setting
(off by default), a "writes allowed" checkbox the Salesforce admin controls, and deactivating the user.
Two weeks in a sandbox, then 4 to 6 weeks in one program, with every write reviewed each week.
**Decides:** the owner and Leadership, with the Salesforce admin, who builds and controls it.
**Before it can start:** ground rules 3 and 9 amended for those two objects only; Microsoft sign-in on
Azure (ask 4 in [ASKS.md](ASKS.md)); the read-only connection running (ask 5); a People table, so each
record names a Salesforce user or Entra ID rather than a name; and a Withdrawn status for assignments.

### 7. Change requests through a staging object

**Today:** Roundup makes a change-requests file on Prepare files (capacity drops, staff and horse swaps,
attendance), and the Salesforce admin checks it and applies it with Salesforce's own tools
(`roundup/exports/change_requests.py`, `roundup/views/prepare.py`). Its columns already follow the
proposed `Roundup_Change_Request__c` object.
**The proposal:** Roundup writes those requests as records, and a Flow the Salesforce admin owns checks
each one and applies it.
**Decides:** the owner and Leadership, with the Salesforce admin.
**Before it can start:** the write-back pilot (6) has run cleanly, and the admin's Flow is built and
tested in a sandbox.

### 8. Writing to Outlook

**Today:** Roundup only reads the shared calendars. Staff see Roundup's assignments in Roundup, or add My
schedule's calendar file (`.ics`) to Outlook or a phone themselves (`roundup/views/my_schedule.py`).
**The proposal:** put published assignments straight onto people's Outlook calendars.
**Decides:** the owner and Leadership, with NAC IT.
**Before it can start:** the write-back pilot (6); a Microsoft Graph permission to write calendars,
limited to the mailboxes involved, which IT grants; ground rule 3 amended.

### 9. Roundup in place of the ski sheet

**Today:** the ski sheet is the master: it says who teaches. Roundup imports it (`roundup/sources/ski.py`,
through `roundup/import_schedule.py`), lines it up with Salesforce by half day (`roundup/skisync.py`), and
the ski TV board reads it (`roundup/tv.py`). A ski assignment made in Roundup is a second copy to keep in
step with the sheet.
**The proposal:** make Roundup the place ski assignments are made, with the TV board and the Salesforce
comparison reading from it, and retire the sheet.
**Decides:** the owner and Leadership, with the Ski & Snowboard team.
**Before it can start:** the write-back pilot (6), since Roundup's plans live in one file on one PC today
and the record of who teaches needs a lasting home; and the ski team's agreement.
