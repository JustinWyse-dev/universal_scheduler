# Decisions for the owner

For the associate program director who owns Roundup (the owner), with Leadership where a decision would
change Roundup's ground rules. Each open decision says what Roundup does today (the default, which holds
until someone decides), where that lives in the code, and who should weigh in. Roles only, never names.

When a decision is made, write the date and the role that made it under it, move it to
[Decided](#decided) at the end, and change the default in the code. What Roundup needs from other people
is in [ASKS.md](ASKS.md).

## Decide now

### 1. The limits marked TO CONFIRM

- **Today:** Roundup checks against the placeholder numbers below, and **About the data** lists each one
  as TO CONFIRM, so a program manager can't yet fully trust a flag built on one.
- **Where:** rule numbers in `roundup/rules_catalog.toml` (each rule's `settings` and `status`), which
  `roundup/config.py` reads; the other settings in `roundup/config.py`.
- **Who:** the team named in each row.

| Limit | Today | Where | Confirms |
|---|---|---|---|
| A horse's lessons | 3 a day, 12 a week | `rules_catalog.toml`, `horse_work_limit` | Equestrian |
| Horses working in the Indoor Arena at once | 5; in Winter, lessons at the Equestrian Center count against it | `rules_catalog.toml`, `arena_horse_limit` | Equestrian |
| More lessons at once than instructors who usually work then | checked for Equestrian | `rules_catalog.toml`, `staffable_capacity` | Equestrian |
| Participants one staff member supports | 6 at support level I, 3 at level II, 1 at level III; Booking uses it to work out the staff a group needs | `config.py`, `SUPPORT_RATIO` | Program managers (Recreation, Groups & Military) |
| Programs in one Recreation time block | 6 in Summer and Fall, 2 in Winter and Spring; individual lessons count toward it, and whether they should is part of the question | `rules_catalog.toml`, `block_capacity`; `config.py`, `SEASONS` and `BLOCK_CAP_CODES` | Recreation |
| Hourly staff's week | 41 hours at most | `rules_catalog.toml`, `weekly_hours` | Leadership |
| Days off | at least 2 a week, volunteers aside | `rules_catalog.toml`, `days_off` | Leadership |
| Program specialists' hours | 30 to 40 a week | `rules_catalog.toml`, `specialist_hours` | Leadership |
| Shared bikes | 8 adaptive bikes for cycling and mountain biking, 6 fat tire bikes | `rules_catalog.toml`, the `[[pool]]` entries and `equipment_pool` | Equipment team |
| Lodge turnovers | 25 rooms in the 6 hours before the 4 PM check-in | `rules_catalog.toml`, `lodge_turnover` | Lodge & operations |
| Days the center is closed | Christmas Day and New Year's Day; Booking never offers them, and bookings already on them still show everywhere. Sundays are open unless a closure on the calendars says otherwise | `rules_catalog.toml`, `[[red_day]]` (and `[[full_lodge_day]]` for days the lodge is full) | Leadership |
| A booking in a closed room | a conflict Lodge & operations decides, never a double-booking | `rules_catalog.toml`, `room_closed` | Lodge & operations |
| Volunteers still needed | flagged from 3 days out | `rules_catalog.toml`, `volunteer_unfilled` | Volunteer team |
| A group facilitator booked for a group's whole day | helping with a program during it is allowed, not a double-booking | `rules_catalog.toml`, the `[[allowed]]` entry `facilitator_day_and_program` | Groups & Military |
| Sales: the periods shown | the next 7, 14 and 28 days | `config.py`, `SALES_LOOK_AHEAD_DAYS` | Group reservations and marketing |
| Sales: last-minute spots | open spots within 3 days | `config.py`, `SALES_LAST_MINUTE_DAYS` | Group reservations and marketing |
| Sales: a class to push | under half full, with at least 4 spots left | `config.py`, `SALES_PUSH_BELOW` and `SALES_PUSH_MIN_SPOTS` | Group reservations and marketing |
| Sales: the next step for a group booked ahead | one step per Salesforce stage, from "Make first contact and offer dates" onward | `config.py`, `SALES_STAGE_STEPS` | Group reservations and marketing |
| Sales: groups to invite back | a visit from two weeks before to 60 days after this date last year, looking back 2 years | `config.py`, `SALES_LEAD_SEASON_DAYS` and `SALES_LEAD_YEARS` | Group reservations and marketing |

Smaller settings are marked TO CONFIRM too: season boundaries and which programs run in which season,
ski lesson and shift times, the hours behind Morning, Afternoon and Evening on My availability,
instructor level names, the school-schedule codes, Booking's group presets, the TV board's timing, when a
source counts as out of date (30 hours), the share of NAC's daily Salesforce API allowance at which
Roundup slows down (70%) and stops (85%), and the goals of the three one-department pilots (the
`[[pilot]]` entries in `rules_catalog.toml`; none turns a check off). The README's "Still to confirm with
NAC staff" and the About the data page list them.

**To record one:** change the value, set the catalog rule's `status` to `"confirmed"` (or remove the TO
CONFIRM note in `config.py`), and run the tests: `tests/test_catalog.py` checks every catalog entry. The
catalog holds NAC's defaults; the team a rule belongs to can still change it for its own programs on
Conflicts > Rules, which Roundup keeps in its own store.

### 2. Volunteer names on NAC's own copy

- **Today:** off. With real data, confirmed volunteers are counted, never named. The sample always shows
  its invented names.
- **Where:** `SHOW_VOLUNTEER_NAMES` in `roundup/config.py`, turned on with
  `ROUNDUP_SHOW_VOLUNTEER_NAMES=1` on the computer that runs the real copy; `Context.volunteer_names_ok`
  in `roundup/ui.py` reads it.
- **What turning it on changes:** confirmed volunteers show as first name and last initial in the
  calendar's Day and Agenda views and in an event's details, for everyone who uses NAC's own copy. Never
  on the TV board, in exports or in screenshots.
- **To decide:** the setting was approved on Dec 16, 2026, but it is still off. Confirm it, and turn it
  on where the real copy runs: the owner's PC now, the Azure copy later.
- **Who:** the owner, with the volunteer team.

### 3. The public demo: shared or private

- **Today:** shared. Everyone using the public demo shares one invented schedule, kept in memory, so what
  one tester sends reaches the next and the TV board. It starts over each night and whenever the live
  copy restarts or is updated; it also restarts when it wakes up after some hours without a visitor.
  Starting it over by hand (**Sample data** > **Start the sample data over** in the sidebar) asks for a reset code
  that the owner holds, kept as the Streamlit secret `ROUNDUP_DEMO_RESET_CODE` (ask 9 in
  [ASKS.md](ASKS.md)); until the secret is set, the live demo doesn't offer it.
- **Where:** `DEMO_STORE` in `roundup/config.py` (`"shared"` unless the host sets
  `ROUNDUP_DEMO_STORE=private`); `open_store` and `_demo_box` (the Sample data box and its reset code) in
  `roundup/ui.py`; `shared_demo_store` and `reset_demo_store` in `roundup/store.py`.
- **The trade-off:** shared lets two people test a hand-off, such as a staff member sending a week and a
  manager approving it, or a shift picked up on Home reaching the TV board. But anything a visitor types
  (a request title, a duty, a horse's name) is seen by every visitor, the TV board included, until the
  demo starts over, and one tester's changes can surprise the next. The public demo may hold only
  invented data.
- **To decide:** keep it shared, with the reset code; or add `ROUNDUP_DEMO_STORE = "private"` to the
  Streamlit Cloud secrets, so each browser tab gets a private copy that lasts until it is reloaded, and
  hand-offs between two people stop working.
- **Who:** the owner.

### 4. Approvals checked by program, once sign-in exists

- **Today:** the store refuses a program manager's decision for anyone outside the team the page passes
  (`avail.team` on My programs; `store.decides_for`). Leadership decides for anyone. With no sign-in, "My
  programs" is each manager's own pick, so this keeps the pages and the store in step rather than
  protecting anything.
- **Where:** `Store.decide` and `Store.decide_submission` in `roundup/store.py`; the pages that approve
  are `_approve_tab` in `roundup/views/team_availability.py` and `pending_list` in
  `roundup/views/assign.py`.
- **To decide:** once Microsoft sign-in is on, should the team the store checks come from a People table
  keyed by each person's Entra ID, rather than from My programs?
- **Who:** the owner, with Leadership.

## Later: decisions that would change ground rule 3

Roundup writes nothing to any other system (ground rule 3 in `CLAUDE.md`), and it reaches Salesforce only
to read (rule 9). Each step below would change that, so each is its own decision, and nothing is built
until the owner and Leadership approve it with the people named. The order follows sections 5 and 6 of
[FUNCTIONAL_REVIEW_2026-12-16.md](FUNCTIONAL_REVIEW_2026-12-16.md). The default for each is "no": Roundup
keeps working as it does today.

### 5. Salesforce write-back, first step: Roundup's own records

- **Today:** Roundup never writes to Salesforce. Assignments and approved weekly hours live only in
  Roundup's own store.
- **Where:** `roundup/salesforce/` only reads: `tests/test_salesforce_live.py` fails if any request but
  GET (and the one request for a sign-in token) appears there. The store's `TABLES` in
  `roundup/store.py` are already shaped like the Salesforce objects they could become.
- **The proposal:** Roundup writes two new objects of its own, `Roundup_Assignment__c` and
  `Roundup_Availability__c`, and never a booking. One integration user may create and edit those two and
  nothing else; nothing is ever deleted (undo sets Status to Withdrawn); each record carries a Roundup
  key, so sending it again updates instead of duplicating; and three switches turn it off: a Roundup
  setting (off by default), a "writes allowed" checkbox the Salesforce admin controls, and deactivating
  the user. Two weeks in a sandbox, then 4 to 6 weeks in one program, with every write reviewed each
  week.
- **Decides:** the owner and Leadership, with the Salesforce admin, who builds and controls it.
- **Before it can start:** ground rules 3 and 9 amended for those two objects only; Microsoft sign-in on
  Azure (ask 4 in [ASKS.md](ASKS.md)); the read-only connection running (ask 5); a People table, so each
  record names a Salesforce user or Entra ID rather than a name; and a Withdrawn status for assignments.

### 6. Change requests through a staging object

- **Today:** Roundup makes a change-requests file on Prepare files (capacity drops, staff and horse swaps,
  attendance), and the Salesforce admin checks it and applies it with Salesforce's own tools.
- **Where:** `roundup/exports/change_requests.py` and `roundup/views/prepare.py`. The file's columns
  already follow the proposed `Roundup_Change_Request__c` object.
- **The proposal:** Roundup writes those requests as records, and a Flow the Salesforce admin owns checks
  each one and applies it.
- **Decides:** the owner and Leadership, with the Salesforce admin.
- **Before it can start:** the write-back pilot (5) has run cleanly, and the admin's Flow is built and
  tested in a sandbox.

### 7. Writing to Outlook

- **Today:** Roundup only reads the shared calendars. Staff see Roundup's assignments in Roundup, or add
  My schedule's calendar file (`.ics`) to Outlook or a phone themselves.
- **Where:** the calendar file is made by `roundup/ics.py` and offered on My schedule
  (`roundup/views/my_schedule.py`); Outlook is read only through
  `/refresh-data` (`.claude/commands/refresh-data.md`) and `roundup/sources/outlook.py`.
- **The proposal:** put published assignments straight onto people's Outlook calendars.
- **Decides:** the owner and Leadership, with NAC IT.
- **Before it can start:** the write-back pilot (5); a Microsoft Graph permission to write calendars,
  limited to the mailboxes involved, which IT grants; ground rule 3 amended.

### 8. Roundup in place of the ski sheet

- **Today:** the ski sheet is the master: it says who teaches. A ski assignment made in Roundup is a
  second copy to keep in step with the sheet.
- **Where:** Roundup imports the sheet (`roundup/sources/ski.py`, through `roundup/import_schedule.py`),
  lines it up with Salesforce by half day (`roundup/skisync.py`), and the ski TV board reads it
  (`roundup/tv.py`).
- **The proposal:** make Roundup the place ski assignments are made, with the TV board and the Salesforce
  comparison reading from it, and retire the sheet.
- **Decides:** the owner and Leadership, with the Ski & Snowboard team.
- **Before it can start:** the write-back pilot (5), since Roundup's plans live in one file on one PC
  today and the record of who teaches needs a lasting home; and the ski team's agreement.

## Waiting for the owner's yes: Wave 11's defaults

Five questions went to the owner during Wave 11; four aren't answered yet, and the fifth (13) is past. So the
work could go on, Wave 11 is built on the defaults below, with one more its last part added (18); each holds
until the owner answers. None of them is the owner's answer: when one comes, write the date and the role under
it, move it to [Decided](#decided), and change the code if the answer differs.

### 9. A program manager's ready-made fix: publish at once, or a draft?

- **Default:** a program manager's ready-made fix on Conflicts offers both **Assign and publish** and **Save as
  a draft**, as the Assign form does. Leadership's is still published at once, and a fix that would break a
  conflict itself still stays a draft.
- **Default, Change this booking** (Wave 11's last part): a program manager and Leadership both get **Publish**
  and **Save as a draft**; a change that would break a conflict gets only **Save as a draft anyway**, as the
  Assign form keeps one.
- **Who:** the owner.

### 10. Cancelling or confirming a booking in Roundup, and dragging on the Calendar

- **Default:** Roundup never marks a booking cancelled or confirmed in its own copy (Roundup's store refuses
  it). Dragging a card on the Calendar only opens **Change this booking** with the new time filled in; nothing
  is saved on the drop.
- **Default:** a click on an empty part of Week or Work week does nothing; a day opens on a click only in Month,
  as before. "Add a duty this day" from the Calendar isn't built: should a click there open the day, with it?
- **Who:** the owner.

### 11. Someone on time off: take their place, or add beside them?

- **Default:** when someone on a booking is on time off, a fix takes their place (it replaces them) rather than
  adding someone beside them. Details' best fit, its Free then, Who could cover and the Assign pop-up all rank
  and save it that way, so "Scheduled on time off" settles with "No instructor".
- **Who:** the owner.

### 12. Recording who made a change

- **Default:** "Your changes" and the audit log record the role, and whether an admin made the change
  (`by_admin`), as they do today; there is no column for the person yet. The Azure wave may add a staff id,
  never a name or an email.
- **Who:** the owner.

### 18. "Changed in Roundup": how long it shows, and its mark

- **Default:** a booking a published Roundup plan changed says "✎ Changed in Roundup" for 7 days after the
  change (`CHANGED_MARK_DAYS` in `roundup/config.py`, TO CONFIRM), on the Calendar, Home's timeline, My schedule
  and the program boards. It shares the ✎ icon with a draft ("✎ Draft"): the words and the look tell them apart
  (navy for a change, dotted for a draft). `ui.CHANGED_MARK` is the one place to give changes another icon.
- **Who:** the owner.

(13, the quick fixes before the presentation, is past: see [Decided](#the-quick-fixes-before-the-presentation).)

## Waiting for the owner's yes: Wave 12's defaults

Wave 12 (each role's Home, Dec 22-23, 2026) is built on the owner's five answers ([Decided](#each-roles-home-the-owners-five-answers))
and, where they don't say, on the defaults below. None of them is the owner's answer: each holds until the owner
answers, then moves to Decided with its date. **Who:** the owner (14 and 15 with the program managers).

### 14. Volunteer offers and the volunteer team's sign-off

- Leadership's offers of volunteer spots wait for the volunteer team's sign-off, like a program manager's (one
  path is safer than two). Instructor and staff offers are unchanged.
- A spot the volunteer team pushes reads "! Urgent" in the needs-people orange, never red ("red" means No
  instructor only, and the catalog's red days are closed days). Is "Urgent" the right word?
- The team is asked to sign off every program manager's or Leadership's ask, plus spots short within 3 days
  (`needs.soon_days()`, the catalog's unfilled-volunteer days, TO CONFIRM; the team can change it on Conflicts >
  Rules). The ski team's front- and back-of-house shifts are counted, never offered.
- "Not now" sets a spot aside until tomorrow (Utah's day), with no reason kept.
- Volunteer offers made before Wave 12 stay open and count as signed off.
- A volunteer offer or ask is withdrawn by the role that made it or by the volunteer team; once the team has
  offered it, only the team can, and nobody else sees a Withdraw.
- "I can help" shows a volunteer only on spots the volunteer team offered.
- Volunteers lose Program schedules' Volunteer spots and Volunteer shifts tabs; on the ski Day board they see the
  count of volunteer spots short, never the list. A booking's status and the Volunteers board's counts (which
  name nobody) stay: should those be hidden from volunteers too?
- The TV board's "Shifts to pick up" band still counts every short shift and tags only the team's offers
  "Offered on Home". Should it show only the offered ones?
- No sample plants: the team's list shows Roundup's own suggestions from the sample, and asks are made live.
- The team's To do row "Fill N volunteer spots within 3 days" stays beside the new list (it also counts the ski
  team's shifts and spots filled in HandsOn Connect).

### 15. Home for program managers and Leadership

- Day first: the switcher, the week strip, the tiles and the day's picture on the first screen, To do under the
  day. Should To do split into "Fix first" and "To approve" in the next wave?
- One program opens on Team day (its staff as rows, "✕ Needs an instructor:" above, time off counted under);
  Ski & Snowboard on its ski board and Equestrian on its Day sheet; Whole center as before (Time blocks for
  Leadership, the Timeline for a program manager); the List on phones. `FIRST_PICTURE` and `DEFAULT_PICTURE` in
  `roundup/views/manager_home.py`, TO CONFIRM with the program managers.
- Leadership opens on Whole center, a program manager on the first of My programs (or the program `?cal=` or
  Program schedules last showed). The pick isn't remembered across visits: should it be?
- The switcher is a segmented control labeled "Program" on a computer (up to 7 choices) and a select box on a
  phone or with more; each program shows its worst count as an icon, a number and words (on a phone, the icon and
  the number).
- The week strip isn't drawn on a phone (it would wrap to four rows above the tiles).
- A day on the week strip reads "✓ All ready" only when every lesson is ready; a day with a lesson whose
  staffing is unknown reads "N lessons".
- `manager_home.render` stays a copy of `home.render`'s planner part tonight, with a guard test; one shared body
  comes after Wave 11's rounds 2 and 3.

### 16. Staff and volunteers' Home, and privacy

- A staff member opens on Now and next on a day they work, then To do; a volunteer on Spots that need you (when
  the team offered any), then Your next shift, then To do. Confirm stays in To do, one place to answer. When the
  Now and next card shows and To do has nothing, To do isn't drawn.
- A staff member sees co-workers by first name and last initial, staff only; volunteers are counted. The
  Equestrian session sheet's manager on duty is shown, labeled, to Equestrian staff only.
- Two privacy settings per program, both on: whether staff see who else in the program is working today, and who
  is with them on their bookings. The manager on duty is always named; hours, availability, levels and time-off
  reasons are never shown to staff. This wave they cover only what Home adds for a staff member; booking cards,
  Program schedules, the Calendar and Ski lessons still say who teaches. Are those the right two, and should they
  reach those pages too?

### 17. Barn cat easter eggs, reminders and check-in

- Five still barn cat spots, on for every role in both modes and on the public sample, with one switch
  (`ROUNDUP_BARN_CAT_EGGS`) to turn them off. Keep all five?
- Email reminders: nothing is built and nothing sends. Once they're built, should they come from the Azure copy
  through NAC's mail, or from HandsOn Connect for volunteers?
- Check-in: decided Dec 23, 2026 (Front-desk check-in, under [Decided](#decided)); its numbers are 39 to 41.

## Waiting for the owner's yes: Wave 13's defaults

Wave 13 (Home, round 2, Dec 23, 2026) follows the Home benchmark (each role's Home researched and walked on Dec 22)
and, where it doesn't say, the defaults below. None of them is the owner's answer: each holds until the owner
answers, then moves to [Decided](#decided) with its date. **Who:** the owner, and the program managers for the
Team day. The questions for the owner come after the defaults.

### 19. How the chip line works

- **Default:** a program manager's and Leadership's chips filter the picture in place: the Team day dims the rest,
  and the Timeline, Time blocks and List draw only those bookings. On the ski board and the Day sheet, which can't
  be filtered, each count opens its bookings in Details.
- **Why:** the benchmark's chips are a filter. The program boards are drawn by Program schedules and keep their own
  order.

### 20. What Fix first lists

- **Default:** only the day shown, and nothing that has ended. Numbered, at most 5, in this order: a shift someone
  can't make, no instructor, a conflict that is yours to decide, staff, a horse, volunteers. Then one Tomorrow line
  of counts, not numbered.
- **Why:** a missing instructor stops a lesson, and a shift someone dropped is the most urgent of those. Volunteers
  come last because the volunteer team fills them.

### 21. Fix first's fixes

- **Default:** the best fit, with Assign and publish and Save as a draft right there; Other options opens the Assign
  pop-up. Fix it or Ways to fix it on a conflict; Ask the volunteer team on volunteer spots.
- **Why:** the owner's rule: the best fit is approved in place, with no trip to another page.

### 22. Where Fix first's numbers show

- **Default:** numbered pins only on the Team day and the Lodge grid.
- **Why:** the Timeline's chart and the program boards would each need their own drawing; a later wave.

### 23. To do for program managers and Leadership

- **Default:** folded under "All of To do (N)" below the day; drawn open when it has nothing, so the all-clear and
  the barn cat show.
- **Why:** the benchmark puts the day first and To do one click away. Its urgent rows already show in Fix first and
  To approve.

### 24. To do for Lodge & operations, Group reservations and the volunteer team

- **Default:** open on Home.
- **Why:** for these roles To do is the work list.

### 25. Changed since you looked

- **Default:** kept per browser, in a cookie that holds only a time (a Utah minute); a first visit counts from
  midnight. It lists Roundup's own changes (the audit log), by every role, on that Home's bookings, plus a line when
  Roundup read the schedules again. On a program manager's and Leadership's rail and the volunteer team's Home;
  Lodge's and Groups' Homes come later.
- **Why:** Roundup has no per-person sign-in until Azure, and a time alone names nobody.

### 26. The day by program

- **Default:** Whole center's day is one row per program (`ui.day_timeline`); bookings that overlap show as one
  block that opens them all.
- **Why:** the benchmark draws the day by program as blocks.

### 27. The next 14 days

- **Default:** counts per program per day, for the 5 programs with the most problems, then Everything else; a cell
  opens its bookings in Details. Whole center has no week strip: the 14 days look further ahead.
- **Why:** it fits at 1366 px and shows where help is needed.

### 28. The week strip on a phone

- **Default:** shown under the day, wrapping.
- **Why:** it was on computers only, but the benchmark's phone sketch has it.

### 29. The Team day's details

- **Default:** time off for the whole day is counted under the grid; time off for part of a day is drawn on the
  lane. "Not confirmed" shows in words only.
- **Why:** lanes for people who aren't there waste rows, and a third look would crowd the bars.

### 30. Names, not codes

- **Decided:** Dec 23, 2026: names everywhere, never codes. See [Names everywhere, never
  codes](#names-everywhere-never-codes) under Decided.

### 31. A staff member's Home

- **Default:** Confirm on the booking itself. To do shows at most 2 rows of what the page doesn't already show.
  Could you take one? looks 7 days ahead and shows at most 3 open needs. Changed for you uses Roundup's change
  marks for the next 7 days.
- **Why:** the benchmark's staff sketch.

### 32. A volunteer's Home

- **Default:** Wave 12's order, except on a shift day, when that shift's card comes first. Add to my calendar on the
  card. The title stays My day.
- **Why:** owner answer 1 keeps spots first, but on a shift day the shift is what matters.
- **Replaced** in Wave 16 by default 48: the next shift always comes first, the offered spots right under it.

### 33. The volunteer team's window

- **Default:** the coverage board opens on the next 3 days; the choices are 12 hours, 24 hours, 3 days and This
  week.
- **Why:** it matches the catalog's 3 days for volunteer spots still short (`needs.soon_days`).
- **Replaced** in Wave 16 by default 53: the board filters by how soon, opening on Today and Tomorrow.

### 34. Lodge's free rooms and vehicles

- **Default:** one line under the grid.
- **Why:** lanes for free rooms would push the problems off the screen.

### 35. Group reservations' holds

- **Default:** counted in days to the hold's first day. Open times for groups is a link to Sales.
- **Why:** Roundup has no real hold-lapse dates yet.

### 36. Home's tabs

- **Default:** Who's working, Vehicles & rooms and Availability. Tomorrow moves into Fix first's Tomorrow line.
- **Why:** the benchmark's tabs.
- **Replaced** in Wave 16 by default 47: two links with counts in place of the tabs.

### 37. Only Leadership decides

- **Default:** To do's row for the exceptions only Leadership approves, at the top of Leadership's rail.
- **Why:** To do already counts them, so nothing new has to be kept in step.

### 38. The phone's header

- **Default:** one line: Data as of, and Viewing as. The dates covered show on a computer only.
- **Why:** the benchmark.

### Questions for the owner

- Fix first lists, in order: a shift someone can't make, no instructor, your conflicts, staff, horses,
  volunteers (20). Is that the right order? And should tomorrow's problems be numbered too, or stay one line?
- To confirm with the program managers: the Team day as a program's first picture (answer 4a), with the ski and
  Equestrian boards for those programs.
- To do is folded under the day for program managers and Leadership (23). Is that right, or should its first two
  rows always show?
- Changed since you looked counts from this browser's last visit (25). Is that fine until sign-in comes with
  Azure, or should it be since 8:00 AM for everyone?
- The Team day shows "Not confirmed" in words only (29). Should it have its own look?
- Names instead of codes (30): answered on Dec 23, 2026: names everywhere.
- The volunteer team's board opens on the next 3 days (33). Replaced by default 53 (Today and Tomorrow).
- Lodge: should free rooms and vehicles stay on one line under the grid (34), or get rows of their own?

## Waiting for the owner's yes: Wave 14's defaults

Wave 14 (front-desk check-in, Dec 23, 2026) is built on the owner's Dec 23 answer (Front-desk check-in, under
[Decided](#decided)) and on the defaults below, each marked TO CONFIRM in `roundup/config.py`. Each holds until the
owner answers. **Who:** the owner, with the Ski & Snowboard team.

### 39. How often a desk sees the other desks' taps

- **Default:** every 30 seconds (`CHECKIN_REFRESH_SECONDS`): a board with check-in reads the taps made at other desks
  that often while it is on screen (the ski Day tab, the ski program manager's Home or Front desk). A desk's own tap
  shows at once.
- **Why:** quick enough for two desks at one door, without redrawing the board under a finger.

### 40. How long check-ins are kept

- **Default:** today and yesterday (`CHECKIN_KEEP_DAYS`, 2), then deleted. Yesterday's marks show without buttons.
- **Why:** check-in is for the morning's rush, not an attendance record. Keeping them longer would make one.

### 41. The front desk's highlight on the ski sheet

- **Default:** none listed (`SKI_DESK_FILLS` is empty). Once the ski team says which fill the desk marks arrivals
  with on the ski sheet, Roundup reads that fill as no fill. Roundup never reads a highlight as a check-in.
- **Why:** the sheet's other fills mean something (no instructor, needs a volunteer, offered, a session); the desk's
  colour must never be read as one of them.

### Questions for the owner (check-in)

- Roles that can't check in see the ski board without check-in. Should they see its counts ("Instructors here 6 of
  9") too?
- An instructor is checked in once a day. Should a split shift (morning, then afternoon) ask again?
- Offsite lessons (another resort) and group lessons with a head count: check in at the desk too, or leave them out?
- After how many minutes past a lesson's start should someone not here be called a no-show, if ever?
- Who works the desk: are they all on Roundup's staff list as Ski & Snowboard staff? A shared desk sign-in would need
  its own role, which isn't built.

## Waiting for the owner's yes: the finish waves' defaults

The finish waves (Wave 16 on) build every change drafted in the plans, as the owner asked on Dec 26, 2026 (under
[Decided](#decided)). Where a plan left a question open, Roundup is built on the default below, which holds until the
owner answers. **Who:** the owner, and the program managers for the Team day.

### 42. A duty or shift with nobody on it

- **Default:** it reads "! Needs 1 staff" (orange) everywhere, never "✕ No instructor"; a lesson nobody teaches keeps
  the red "No instructor" (`counts.duty_needs_staff`, `readiness.status_of`).
- **Why:** red stops the eye for a lesson with no instructor (Status colors). A shift short of staff is a need, as
  Open needs lists it.

### 43. A lesson whose only instructor is in a draft

- **Default:** to the roles that see drafts it still needs an instructor: "✕ No instructor" (rule `need_publish`),
  counted "(1 with a draft)" on Home's chips, program lines and week strip, never "All ready", until the draft is
  published.
- **Why:** a draft puts nobody on the lesson for anyone else, and one lesson should say one thing on every page.

### 44. "This week"

- **Default:** today to Sunday on every page (`counts.this_week`): To do's "Decide 2 conflicts this week" and its
  Review, the week strip and Open needs.
- **Why:** To do counted seven days while the rest stopped at Sunday.

### 45. How far Conflicts counts

- **Default:** the next 14 days. Conflicts opens on them, and its bottom line and the menu's "Conflicts (N)" count
  the same days (`conflicts.DAYS`, `ui.CONFLICT_DAYS`).
- **Why:** the menu counted 28 days and the page 14, so they said two numbers.

### 46. A Team day with many people (reconcile question A)

- **Default:** past 10 people, the people with a problem first and the rest folded under "N more working today ·
  Show" (`team_day.ROWS_SHOWN`). Nothing scrolls inside the page.
- **Why:** a box that scrolls inside the page hides people and fights the page's own scroll.

### 47. One program's Home: links in place of tabs (reconcile question B)

- **Default:** under the day, two links with counts, "Vehicles & rooms: 1 double-booked today" and "Team
  availability: 3 waiting for approval", in place of Wave 13's three tabs (36). Whole center keeps Who's working
  above them.
- **Why:** Home never keeps a second copy of another page, and the Team day already shows who is working in the
  program.

### 48. A volunteer's Home starts with their next shift (reconcile question C)

- **Default:** the next shift's card first (today's while one isn't over), with Confirm, then Spots that need you
  right under it. It replaces 32.
- **Why:** the shift is what a volunteer comes to check. An answer under the spots never moves the card.

### 49. Leadership's Whole center opens on its problems

- **Default:** the chips open with the problems picked; Show all is one click.
- **Why:** Leadership's first question is what needs it.

### 50. The conflicts chip counts bookings

- **Default:** "⚠︎ 2 with a conflict" counts the bookings in a conflict, as the picture marks them; the Conflicts
  page and Home's Conflicts pop-up count the conflicts themselves.
- **Why:** a chip filters the picture's bookings, so it counts them.

### 51. A chip with nothing in it

- **Default:** a zero is quiet and comes after the chips that count something.
- **Why:** the eye goes first to what needs it.

### 52. Names on Home open that person's day

- **Default:** for a role that plans, a name on the Team day and in Who's working opens Someone's schedule on that
  person and day. Other roles see names only.
- **Why:** the next question about a person is their day.

### 53. The volunteer team's board: how soon (it replaces 33)

- **Default:** one filter by how soon (Today, Tomorrow, In 2 to 7 days, Later), opening on Today and Tomorrow, with
  Show all. The board's one count covers the next 14 days, in spots.
- **Why:** the team works the soonest first, and 14 days matches Open needs.

### 54. Lodge & operations moves rooms and vehicles (reconcile question 7)

- **Default:** Lodge & operations may move a booking's room or vehicle itself, in Roundup's own store: never a
  person, a time or a volunteer count. Built in Wave 20 (right `places`, `Store.move_place`): Details' "Find another
  vehicle" or "Find another room" opens "Another room or vehicle", whose "Move it to Van 03" is published at once, in
  the audit log, with Undo. Vehicles & rooms leads Lodge & operations' Fix menu. A program manager's move stays a
  draft; Leadership's is published at once.
- **Why:** the rooms and vehicles are theirs to run; before, they could only send every fix to a program manager.

### 55. Whose changes "Your changes" lists, and who may undo them

- **Default:** with sign-in on, "yours" is the signed-in person: every change carries their one-way tag, never a
  name, and only they may undo it (an admin's too). With sign-in off, it is this role's changes in My programs, plus
  changes about no booking or a booking with no program; another role's change can't be undone. Leadership also sees
  Everyone's changes, with no Undo.
- **Why:** on a shared computer or the public sample, a role is not a person, but signed in it is.

### 56. Assignments without Needs someone

- **Default:** Assignments is Drafts, Your changes and Duties; marking a horse out moved to Equestrian's Horses tab in
  Wave 18 (59), and `/assign?tab=horses` opens it there. Finding people for a
  booking is Open needs' job: an old Needs someone link, and To do's "Find an instructor for N lessons", open Open
  needs on those bookings.
- **Why:** one place to fill a booking, which leads with the best fit, instead of two lists that said it twice.

### 57. Leadership's Calendar opens on what needs attention

- **Default:** Leadership's Week opens once a session with the problem chips picked; Show all brings everything
  back. Other roles open on everything.
- **Why:** as on Whole center (49), Leadership's first question is what needs it.

### 58. Two schedule facts still to confirm

- **Default:** Moab Rafting runs in spring, summer and fall only (`CALENDARS['moab']['seasons']`, Apr 16 to Nov 24),
  so in winter the Program picker says "out of season" instead of "nothing booked"; the Equestrian session sheet has
  one tab per Monday-to-Sunday week, so it covers to the Sunday of its last tab. Both are TO CONFIRM, with the
  Adventure team and with Equestrian.
- **Why:** an empty week should say why, and where a sheet stops decides when Roundup says its copy has run out.

### 59. A horse's state in words

- **Default:** Working, Resting, Farrier, Vet, Out of work (and Other), each with its dates ("Resting until Thu Dec
  24"), and Retired; never a medical detail. A horse is marked out on Equestrian's Horses tab, and a horse that is out
  is never offered for a lesson. Older blocks read in the new words ("Vet or farrier" reads "Vet").
- **Why:** plain words a barn manager uses, and the horse's week and its days out in one place.

### 60. The order of holds

- **Default:** Program schedules > Groups & Military > Holds lists the next 60 days: a hold whose booking starts
  within 14 days first, soonest first; then holds standing 14 days or more, longest first; then the rest, soonest
  first. Each reads "◐ On hold 12 days · starts in 10 days" with its next step, the same on Group reservations' Home.
  The numbers are TO CONFIRM with Group reservations.
- **Why:** how long a hold has stood and how soon the group comes are what Group reservations follows up on.

### 61. A hold's age

- **Default:** from its "Date Scheduled" line; else "last changed N days ago"; else not shown.
- **Why:** the sources don't record when a hold was made, and Roundup never pretends.

### 62. Two holds on one room or vehicle

- **Default:** a check (ⓘ, "Decide which to confirm, then release the other"), not a conflict; a hold against a
  confirmed booking stays a conflict. A draft duty is never a hold.
- **Why:** early holds may share a date until one is confirmed.

### 63. A lodge stay's group name

- **Default:** named from the Big Picture plan only when the plan has exactly one group that night; else "Program
  stay" or "Guest".
- **Why:** a lodge reservation carries no group name, and one planned group is the only safe match.

### 64. Vehicle seats and rooms for meetings only

- **Default:** seats by kind are placeholders (`config.VEHICLE_SEATS`: Van 12, Bus 24, Suburban 7, Car 4, Trailer 0),
  TO CONFIRM with Lodge & operations; a room only meetings use (the Board Room in the data) is never offered for a
  program. Another vehicle is offered the same kind first, then seats, never a trailer alone.
- **Why:** no source lists a vehicle's seats or a room's use.

### 65. Turnovers over the limit

- **Default:** marked ⓘ, a check, never ⚠︎, on Lodge's boards, its Home and Vehicles & rooms.
- **Why:** the lodge turnover rule is a check, and each mark means one thing (⚠︎ only a conflict).

### 66. A double-booking's day

- **Default:** a double-booked room, vehicle or horse is dated the day the two bookings meet (the later start), so a
  lodge stay from Sunday that another joins on Tuesday is double-booked on Tuesday.
- **Why:** the day the clash happens is the day someone has to fix it.

### 67. The TV boards: three pages

- **Default:** at most three pages (`config.TV_MAX_PAGES`), the last one's last line summing up the rest ("This
  afternoon: 13 more lessons"); every row two lines tall; the ski board grouped by start and meeting place, about 12
  lessons a page at 1920 x 1080; the waitlist line labelled "Lessons requested (waitlist):". TO CONFIRM on the screens.
- **Why:** a wall is read in two seconds from across the room, and paging past three hides the soonest.

### 68. A conflict that holds up the volunteer file

- **Default:** a conflict on an Equestrian session-sheet lesson in the next 14 days is its own row in the deciding
  program manager's (or Leadership's) To do, "Settle Tue Dec 29: Bramble is on two lessons at once", worked out from
  the hits; nothing is stored or sent. Prepare files' check is a review ("Ready 22 · Needs a look 3") with "Leave Dec
  29 out", which builds the file again without that day.
- **Why:** it puts the conflict in the right To do without a new table or a message, and one bad day never holds up
  the whole file.

### 69. Who's free's order (Wave 22)

- **Default:** the best fit's order (`needs.fit_key`) inside each state: instructors by level, then the program's
  other staff, interns last as "Intern · assists".
- **Why:** the owner's best-fit order (Dec 23), so every list of who could do a booking reads the same.

### 70. One mark, one meaning (Wave 22)

- **Default:** a request is "⧗ Requested", never "?" (Staffing unknown's mark); a hold is "◐ Hold", striped inside a
  solid edge; a draft or an estimate has a dotted edge; cancelled is a grey "– Cancelled" (✖ read as No instructor's
  ✕); In hand on Conflicts has a person icon; GoMeddo's "Partly ready" is "!" with its words; hours over the limit are
  a navy clock with "42 h of 40", read "Over the limit"; two holds on one place are an ⓘ check ("Two holds on Board
  Room"), never "Double-booked". Dashed is a conflict's alone, and no status pill has a striped edge: "Not confirmed
  yet", a request waiting for a yes and "Can't make it" have solid edges, time off asked for a dotted one. An ⓘ
  check keeps its grey dashed edge and Team day's on-call band its dashed one, each said in words.
- **Why:** each mark meant two things on some page (◐ was a hold, In hand and Partly ready; dashed was a conflict and
  staffing unknown, Not confirmed yet, time off asked for and can't make it).

### 71. Closed days on the boards and schedules (Wave 22)

- **Default:** "Closed: Christmas Day" from `rules.closed_days` under the day's head on the week boards, My schedule
  and Someone's schedule; the bookings on that day still show.
- **Why:** Booking already says it so, and one list of closed days serves every page.

### 72. Codes Roundup doesn't know (Wave 22)

- **Default:** dropped, as the TV boards drop them ("PC ALL - Winter Club" reads "Winter Club"); a name the owner gives
  a code goes in `words.CODE_WORDS` (empty, TO CONFIRM), a one-line change.
- **Why:** a code nobody can read helps nobody; the program's name beside a booking already says whose it is.

### 73. A wait (Wave 22)

- **Default:** Streamlit's spinner with words that name what loads ("Finding who could take it…"), only around work
  that can take over a second; it shows only after about half a second, so a quick answer never flashes.
- **Why:** a wait past a second should say what it waits for.

### 74. Lodge's turnover checks in Fix first (Wave 22)

- **Default:** a lodge turnover over the limit and two holds on one place are ⓘ checks in Lodge & operations' Fix
  first, after its conflicts and numbered with them, each a pin on its bar.
- **Why:** Lodge & operations answer for turnovers, and Fix first is where its day's work is.

### 75. Find for staff and volunteers (Wave 22)

- **Default:** "Check the spelling" and See who's free only for the roles that plan; staff and volunteers get a line
  about what Find searches for them.
- **Why:** they can't find colleagues or assign by design, so those words would send them nowhere.

### 76. Team availability's first tab (Wave 22)

- **Default:** To approve when something waits for this role's yes, else Coverage (the volunteer team: Requests).
- **Why:** the menu's count says what waits; with nothing waiting, coverage is the question.

### 77. Tips (Wave 19)

- **Default:** under the title, for every role, each standing alone. Wave 19 builds them; Wave 22 doesn't.
- **Why:** Streamlit can't pin a box to a control without a custom component.

### 78. Booking over several dates (not built yet)

- **Default:** the clear dates go into Copy for Salesforce and Print ("4 of 5 dates are clear: …"); nothing is saved.
- **Why:** the owner ruled out penciling found times into Roundup from Booking (Dec 23). It was the last, optional
  step of Wave 22's operations package and is left for a later wave.

### 79. Home is the staff Home's shape for every planner (Wave 23)

- **Default:** a program manager's and Leadership's Home is the day, Needs you today and This week, the way a staff
  member's Home is their day, Now and next and This week. Needs you today holds at most three things, each with its fix
  in place (one Decide for a conflict), then "N more" and one "Waiting for your yes" row. This week is seven short
  rows. The ski and Equestrian Homes draw their board alone, full width, without Program schedules' strips, pickers
  and keys. The scoreboard ("Programs today, worst first"), the rail of inboxes, All of To do and the side menu's counts
  are gone; marks are explained in Help, never on the page.
- **Why:** the owner's review (Dec 28, 2026): far too busy, one spot per item, the staff Home is the model. It
  reverses the Home study's Leadership scoreboard and decision 15's first screen.

### 80. Start with (Wave 23)

- **Default:** Leadership and program managers pick what Roundup opens on, in the side menu under View as: the whole
  center today, one program today, this week's Calendar or the decisions waiting on Conflicts. It is kept per browser in
  cookie `rb_start` (a view key and a program key only, never a name or a staff id), with sign-in on too; the address
  always wins. Leadership starts on the whole center, a program manager on their first program. A program picked on
  Home's Showing still lasts only the visit.
- **Why:** each leader starts the day with a different question. It answers decision 15's "should it be
  remembered?": what you start with, yes; what you picked in passing, no.

### 82b. No counts in the side menu (Wave 23)

- **Default:** the side menu shows no counts; each count shows once, on its own page or Home. Leadership's and
  program managers' menus are pared to 10 links: Find; Today (Home, Calendar, Programs); Fix (Conflicts, Open needs);
  Plan (Assignments, Team availability, Staff & hours, Sales or Booking). Someone called out and Someone's schedule
  are under More pages.
- **Why:** one spot per item (owner, Dec 28, 2026); a count in the menu repeated what Home already said.

### Questions for the owner (Wave 22)

Each is built as said, and holds until the owner answers.

- Ski lesson types in words on Ski lessons and the ski Day board: "Single" and "Priority Booking" read "Private
  lesson", "Session" reads "Group lesson · 3 participants", "Equipment" reads "Equipment lesson" (the TV boards keep
  "Ski lesson" and "Snowboard lesson"). Is that how the ski team says them? **Built:** yes, those words.
- AUD-01 (booked in Salesforce, not on the ski sheet) and AUD-02 (on the ski sheet, not booked in Salesforce) as
  quiet ⓘ checks rather than conflicts on the ski Audit. **Built:** yes.
- A To do row for program managers and Leadership from noon the day before, naming staff who haven't confirmed
  tomorrow's bookings; Roundup still sends nothing. **Built:** yes.
- Booking's support levels shortened to "I · independent", "II · some support", "III · one-to-one", so the form is one
  row at 1366 px (the longer words stay in Details and Help). **Built:** yes.
- On a phone, chips and Conflicts' kinds wrap onto a second line rather than scroll sideways (nothing hidden in a
  sideways scroll, the polish rule). **Built:** wrap, no change.
- Find's See who's free hidden from staff and volunteers, who can't assign. **Built:** hidden.
- A volunteer's own pages never show other volunteers' first names from a booking's notes, even with volunteer names
  turned on. **Built:** yes.
- For the ski program manager: should someone already on a shift be offered as the best fit for another shift at the
  same time, and should "Already at work" lead the ski cover lists? **Built:** no change.

## Decided

### Roundup opens on today, and every drafted change is built

- **Decided:** Dec 26, 2026, 9 PM, by the owner: build every change drafted in the plans, with the UI research first;
  Roundup opens on today; solid sample data comes next, in its own package.
- **What Roundup does:** Wave 16 builds the first part. Roundup opens on today by Utah's clock, never the server's:
  a fresh visit whose address has a day gone by opens today and offers that day once ("You had Wed Dec 23 open."),
  and the address keeps `day=` only for another day (`ui.had_day_line`, `ui.keep_day_in_address`,
  `data.app_today`). The rest of the drafted changes follow in Waves 17 to 20. The sample data package comes after
  Wave 16, which changes no sample row.
- **Where:** CLAUDE.md, the Pages bullet. Tests: `tests/test_today.py`.

### The tool report's six questions: use the defaults

- **Decided:** Dec 23, 2026, by the owner, answering "Use the defaults" to the six questions of the whole-tool report:
  1. **The best fit's order.** Instructors first, by level, then the program's other staff, interns last as
     "Assists".
  2. **Staff confirm the day.** One Confirm for the day's bookings, not one for each booking.
  3. **Fine as booked.** With one of three fixed reasons (Planned this way, They share it, The data is wrong), in
     place of "Approve as an exception" and "Not a problem".
  4. **One ski time.** The ski sheet's time shows everywhere; Salesforce's only in Details and the Audit.
  5. **Booking.** Nothing is pencilled into Roundup from Booking.
  6. **Shift swaps.** Not for now.
- **What Roundup does:** Wave 16 builds 1 to 3: the best fit (`needs.fit_key` in `fixes.rank_people`, "Intern ·
  assists"), Confirm the day (`answer.confirm_day`, and To do's one row a day) and Fine as booked
  (`store.FINE_REASONS`, `rulesettings.fine_as_booked`). Wave 18 builds 4: a ski lesson starts at its row's own
  time on the sheet on every page and both TV boards (`sources/ski.lesson_window`), and Details says "Salesforce says
  12:30 PM." under When only where Salesforce differs (`skidays.salesforce_line`). Wave 20 keeps 5: Booking's found
  time has Copy for Salesforce, Print for the group and Plan a group day, and nothing is saved. 6 builds nothing.
- **Where:** CLAUDE.md, the Open needs page, A staff member's Home, To do, Conflicts page, Ski & Snowboard handoff
  and Booking bullets. Tests: `tests/test_best_fit.py`, `tests/test_home_align_roles.py`,
  `tests/test_conflicts_list.py`, `tests/test_ski_time.py`, `tests/test_booking_grid.py`.

### Names everywhere, never codes

- **Was:** Wave 13's default 30: a program's name only on Home's pictures and rows.
- **Decided:** Dec 23, 2026, by the owner's direction that the whole-tool research leads: programs, vehicles,
  resorts and kinds of booking read in words on every page, Home included, never a code alone.
- **What Roundup does:** `roundup/words.py` names every code. Home's pictures, rows and hover text, Details, To do,
  Find, both TV boards and Ski lessons use it, and a Timeline bar too narrow for any words shows only its marks. The
  Calendar's cards and the program boards keep the booking's own title for now (a later wave).
- **Where:** CLAUDE.md, the Words on screen and Home bullets. Tests: `tests/test_words.py`,
  `tests/test_words_names.py`.

### The quick fixes before the presentation

- **Was:** Wave 11's question 13, whose default was that nothing went to the live copy before the owner's
  presentation.
- **Decided:** Dec 22, 2026. The question is past: the presentation was on Dec 22, 2026, and the quick fixes
  (Wave 11's first part: no "not allowed" cursor, no highlight that opens nothing, To do and the approvals count
  clearing once a shift is covered, Someone called out saying what is true, "Review the draft" opening Drafts, no
  move into the past) went live that night, after it, under the owner's standing rule to push tested work as it
  lands.

### Each role's Home: the owner's five answers

- **Decided:** Dec 22, 2026, by the owner, answering the questions from the role-by-role research:
  1. **What volunteers see.** Volunteers see only the urgent spots the volunteer team pushes, plus their own
     shifts. The volunteer manager's Home shows "what should be pushed out to everyone ... but still needs a
     final sign off from them". On whether a program manager's offer waits for that sign-off: "Yes, sign-off
     first."
  2. **Reminders.** Email reminders are optional and off by default.
  3. **Names.** "show everything, all the names for now, with settings program managers can use for privacy".
  4. **Program managers' Home.** (a) The first picture: "lets start with your rec then confirm with them later".
     (b) The Ski & Snowboard and Equestrian managers land on their own boards: "yes". (c) "one at a time with a
     very, very clear switcher".
  5. **Check-in** is an in-person, physical process: Roundup has none. (Narrowed on Dec 23, 2026: the front desk
     checks people in on the ski day board; see Front-desk check-in, below.)
- **What Roundup does:** Wave 12 builds on them. The volunteer team signs off every volunteer offer
  (`roundup/signoffs.py`, `roundup/views/signoff.py`); volunteers see only what the team offered and their own
  shifts; staff names show, with two settings per program (`roundup/privacy.py`, Staff & hours' "What your staff
  see"); program managers and Leadership see one program at a time with a "Program" switcher, the day first, and
  the ski and Equestrian boards (`roundup/views/manager_home.py`). Nothing sends. The defaults the answers left open
  are above (14 to 17).
- **Where:** CLAUDE.md, the Home, Offered shifts and Privacy settings bullets. Tests: `tests/test_signoff.py`,
  `tests/test_team_signoff.py`, `tests/test_manager_home.py`, `tests/test_manager_boards.py`,
  `tests/test_my_day.py`, `tests/test_privacy.py`, `tests/test_boards.py`.

### Front-desk check-in on the ski day board

- **Decided:** Dec 23, 2026, by the owner, accepting the check-in design. It changes the Dec 22 answer 5 (Roundup
  has no check-in): check-in stays in person, at the front desk, and the desk now marks it on Roundup's ski board.
  - Check-in is in the one ski day view Roundup already draws: the Ski & Snowboard Day tab on Program schedules, the
    ski program manager's Home and a ski staff member's Front desk are one board, with no page of its own.
  - Ski & Snowboard staff, program managers with Ski & Snowboard in My programs (or none picked) and Leadership
    check instructors and participants in. No new sign-in role.
  - A ski staff member's Home has "My day | Front desk", and the desk's browser remembers which (a desk-mode flag
    only, never a name or an id).
  - Check-in never shows on the TV boards.
  - Instructors checking themselves and their own participants in isn't built yet: the owner asked on Dec 23, 2026
    for it in a later wave.
- **What Roundup does:** Wave 14 (`roundup/checkin.py`, `roundup/views/checkin_view.py`,
  `roundup/views/front_desk.py`; store table `check_ins`). A tap is kept in Roundup only, with no name, and goes to
  no other system. Its numbers wait for the owner's yes (39 to 41).
- **Where:** CLAUDE.md, the Front-desk check-in bullet and ground rule 6. Tests: `tests/test_checkin.py`,
  `tests/test_checkin_store.py`, `tests/test_checkin_board.py`, `tests/test_front_desk.py`.

### Who may act on Conflicts

- **Decided:** Dec 16, 2026, by the owner. Leadership, Lodge & operations and the Volunteer team review
  and edit on Conflicts (review hits, change rule settings, approve exceptions) for what they answer for:
  Leadership is not view-only. Group reservations reviews only.
- **What Roundup does:** `RIGHTS` in `roundup/store.py` gives Leadership, Lodge & operations and the
  Volunteer team `review`, `rules` and `overrides`, Group reservations `review`, and program managers all
  three as well as their planning rights. `roundup/rulesettings.py` narrows each right to the rules a
  role answers for, the role the rules catalog names to approve a rule's exceptions
  (`exception_approver` in `roundup/rules_catalog.toml`):
  - program managers: the program, people, horse and equipment rules, on their own programs only;
  - Leadership: hours, days off and specialists' hours;
  - Lodge & operations: vehicles, rooms and lodge turnovers;
  - the Volunteer team: volunteers still needed.

  Only a rule's own team or Leadership may say a hit is "Not a problem"; nobody clears another team's
  hit. Another role that reviews, Group reservations among them, may say "I'm on it" on a check, but
  never on a hit about people's time, and those hits take no free-text note, so no reason for time off
  is ever kept (`PEOPLE_RULES` and `takes_note` in `roundup/rulesettings.py`).
- **Where:** `RIGHTS` in `roundup/store.py`; `answers_for`, `may_clear`, `may_take_on`, `may_approve`
  and `may_change` in `roundup/rulesettings.py`; the Conflicts page, `roundup/views/conflicts.py`.
  Tests: `tests/test_conflict_controls.py`.
- **Until sign-in:** anyone can pick any role under "View as", so these rights show what each role would
  do and protect nothing yet.

### Leadership assigns and fixes, and its yes is final

- **Decided:** Dec 21, 2026, by the owner. Leadership assigns instructors and fixes problems the way a
  program manager does, for every program, and what it approves takes effect at once: it doesn't go to
  anyone else.
- **What Roundup does:** `RIGHTS` in `roundup/store.py` gives Leadership a program manager's planning
  rights (assign, duties, availability, approve, horses, volunteer needs, publish, answer for someone's
  shift, offer a shift), but not the import files, instructor levels or availability requests. Leadership
  has no My programs, so it sees and approves every program's. `answers_for` in `roundup/rulesettings.py`
  lets it decide a program manager's rules' hits too (changing those rules stays with program managers). A
  ready-made fix it picks on Conflicts is published at once (`AT_ONCE`, `publishes_at_once`); one that
  would break a conflict itself is saved as a draft, as the Assign form keeps one. Its menu has Open needs,
  Assignments and Team availability, and its To do lists what a program manager's does, for every program.
- **Where:** `roundup/store.py`, `roundup/rulesettings.py`, `roundup/todo.py`, `roundup/views/conflicts.py`,
  `ui.MENUS`. Tests: `tests/test_store.py`, `tests/test_conflict_controls.py`, `tests/test_todo.py`,
  `tests/test_approvals_count.py`, `tests/test_presentation_repairs.py`.

### Everyone uses Roundup, volunteers included

- **Decided:** Dec 21, 2026, by the owner: "everyone goes here - staff, managers, leadership, volunteers -
  this is the one stop shop for all." Each person signs in and Roundup opens on their own list: staff,
  program managers and Leadership with their NAC Microsoft account (Entra ID); volunteers' sign-in comes with
  the Azure wave, matched by their HandsOn Connect ID, with no email one-time passcodes (decided Dec 22, 2026).
- **What Roundup does:** the role comes from the person's Entra app role (`roundup/auth.py`), including
  `Roundup.Volunteer`; a volunteer's Home, My schedule and My availability already show only their own
  shifts and the spots offered to them (see them today under "View as" in the sample). A signed-in volunteer
  Roundup can't match to a schedule yet sees `my_schedule.UNMATCHED`, never anyone else's.
- **Still needed:** volunteers' sign-in, designed in the Azure wave (no passcodes; ask 3 in [ASKS.md](ASKS.md)
  still describes guest accounts with a one-time code and is out of date), and HandsOn Connect's shifts by
  volunteer ID (ask 6), so each volunteer is matched by that ID and Roundup never reads contact details. This
  replaces the earlier ask to keep volunteers out of sign-in.

### Automatic read-only feeds and nightly backups

- **Decided:** Dec 22, 2026, by the owner, for the Azure wave (the last wave), so both are in place before
  real data goes on Azure.
- **What Roundup will do:**
  - **Read schedules on a timer, on NAC's host, read-only.** Outlook's shared calendars come through
    Microsoft Graph, with an application permission limited to those calendars' mailboxes, never every
    mailbox. Salesforce comes through its live reader (`roundup/salesforce/`, rule 9).
  - **Import by hand what has no read-only path.** For now that's the ski and Equestrian sheets and HandsOn
    Connect. `/refresh-data` stays as the fallback.
  - **Keep the last good copy** of a source it can't read, and say so.
  - **Back up its own store every night.** Each copy is checked and kept a set number of days, and a copy is
    checked again before it's restored. The file share's own daily backup stays as a second copy.
- **Ground rule 3 holds:** Roundup writes nothing to any other system. Only its words about what reads a
  live system change, and no AI tool runs a live reader or sees a secret.
- **Later:** a database server (Azure SQL) in place of the one store file, for when more people or a second
  copy of the app use it. The Azure wave's plan says what that takes.
- **Where:** [AZURE_READINESS.md](AZURE_READINESS.md), "Before real data", items 9 and 10.
