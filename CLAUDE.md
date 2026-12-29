# CLAUDE.md: NAC Roundup

A Streamlit scheduling hub for the National Ability Center. Python 3.11+, entry point `app.py`,
dependencies in `requirements.txt` (`requirements-dev.txt` adds pytest). The owner works on Windows:
every command in docs must work in PowerShell, using `.\.venv\Scripts\python.exe`.

## Ground rules (never break these)

1. **Real data stays on this machine.** Write real data only to `data/raw/`. `data/raw/` is in
   `.gitignore`; check with `git check-ignore data/raw/x` before writing. Never commit real data,
   exports, tokens or secrets. The GitHub repository is public: anyone can read every commit.
2. **Two modes.** `DATA_MODE` (env var or `roundup/config.py`) is `real` (reads `data/raw/`), `sample`
   (reads `data/sample/`, invented names) or `auto`. If `data/raw/` has no snapshot the app falls
   back to sample mode and shows a "Sample data" banner. Sample mode is the only version that may be
   deployed publicly (Streamlit Community Cloud).
3. **Writes nothing to any other system.** Roundup never creates, edits or deletes anything in
   Outlook, Salesforce, GoMeddo, HandsOn Connect, Google or Metabase. It writes to two places only:
   - its own store, `data/raw/roundup.db` (in sample mode, an in-memory copy seeded from `data/sample/`,
     shared by everyone on that server; it starts over each night and whenever Roundup is updated or
     restarted)
   - export files under `data/raw/exports/`, which a person checks and uploads themselves

   Claude calls connectors only inside `/refresh-data`, and only to read. The Python app reads files,
   except for the live Salesforce reader in rule 9.
4. **Data minimization.** This hub needs schedules, not participant records (list below).
5. **Metabase tables.** Don't use `aa.experiences` (participant-level and sensitive). Never use
   `aa.month_totals` or `aa.month_totals_v2`.
6. **Roles.** Locally and on the public demo there is no login: the sidebar "View as" selector simulates
   roles (`?as=manager` in the address picks one; its person picker opens on someone with a booking in the next
   `ui.SOON_DAYS` days, `ui.on_soon`). The browser remembers "View as" and My programs for the next visit
   (`roundup/prefs.py`, cookie `rb_view`: role and program keys only, never a name or a staff id); the address
   wins, the TV board's display role is never remembered, and with sign-in on only My programs is (tests:
   `tests/test_my_programs.py`). A Ski & Snowboard staff member's Home view, My day or Front desk, is kept the same
   way in cookie `rb_desk` (`prefs.DESK_COOKIE`: "1" or "0", a desk-mode flag only, never a name or a staff id), with
   sign-in on too, since it is a view and not a role; `?desk=1` or `?desk=0` wins, and the session keeps a pick
   (`front_desk.SAVED`; tests: `tests/test_front_desk.py`). What a leader or a program manager opens on, Start with
   (the side menu's one "Open Roundup on" select under View as, `ui.start_options`), is kept in cookie `rb_start` (`prefs.START_COOKIE`: center, program:<key>, week or
   decide; never a name or a staff id), with sign-in on too, as `rb_desk`. On a fresh visit to Home's own address
   app.py opens the Calendar on Week (week) or Conflicts (decide) (`ui.start_page`); center and program:<key> open
   Home on Whole center or that program (`manager_home.default_program`). The address always wins, and Home in the
   menu opens Home (tests: `tests/test_frame_w23.py`, `tests/test_home_research.py`). Home's Changed since you looked keeps when this browser last opened Home in cookie
   `rb_seen` (`roundup/seen.py`): a Utah minute only, never a name, a staff id, a role or a page. On Azure
   (`ROUNDUP_AUTH=azure`, `roundup/auth.py`) the role comes from the person's Microsoft Entra app role and "View
   as" is locked, except for an admin (app role `Roundup.Admin`, `auth.is_admin`), who may view as any role or
   person (starting as Leadership): the header says "Admin viewing as …", and what they change is saved as that
   role and marked "(admin)" in the audit log (`ui.AdminStore`; the words are a hint, typed text can end "(admin)"
   too; the log's own column `by_admin`, `Store.BY_ADMIN`, is the record). With sign-in on, every change, an admin's
   too, also carries its person's one-way tag in `audit_log.by_key` (`ui.signed_in_store`, `Store.as_person`), so
   Your changes and Undo are that person's own. `ROUNDUP_ADMIN_VIEW_AS=off` (`config.ADMIN_VIEW_AS`) locks admins too,
   and `?as=` is ignored on
   Azure, for admins too. An admin's tab reloads once its sign-in ends or someone else opens Roundup in
   that browser (`auth.session_check_script`; every signed-in page sends a one-way tag, `auth.signin_key`,
   never a name or address). With sign-in on and no signed-in person or no Roundup role, nothing is
   shown, in the same words everywhere (`auth.SIGN_IN_FIRST`, `auth.no_role_words`): the TV board's own
   address (`?board=`) comes before ui.context, so app.py asks `auth.board_refusal` first; any Roundup role,
   or an admin while admin viewing is on, sees the board, and a signed-in board page sends the same one-way
   tag. A staff member or volunteer Roundup can't match to a schedule (signed in, address not on the
   shared calendars) sees `my_schedule.UNMATCHED` ("We couldn't match you to a schedule yet; the Roundup
   administrator can link you.") on Home, My schedule, My availability, Calendar and Conflicts: never a picker of
   other people's schedules, a download or a calendar file; their `ui.View.scope` is empty, as an unmatched
   volunteer's is, so no page shows them a colleague's bookings, hours, days off or time off
   (`ui.View.scope_violations`; tests: `tests/test_auth.py`, `tests/test_cp2_privacy.py`). Ski lessons' My days (`ski_instructor.whose`) is the signed-in person's
   on Azure (`&me=` is ignored), else View as's person, else `&me=<staff id>` in sample mode only; someone
   Roundup can't match gets `my_schedule.UNMATCHED` there. Either way the role decides what may change in
   Roundup's own store, nothing more. See `docs/AZURE_DEPLOY.md`.
7. The header always shows **Data as of <time>**.
8. Tests use only invented data. No real names, addresses or events in `tests/`, `data/sample/`,
   `roundup/config.py` or any other committed file.
9. **All Salesforce access goes through `roundup/salesforce/`.** No other module talks to Salesforce.
   - `SF_MODE` is `sample`, `snapshot` or `live`. Live is off by default.
   - Live mode refuses to start in sample mode, on `*.streamlit.app`, or without its secrets.
   - It sends only GET requests, plus the one POST that asks for its sign-in token.
   - It never uses `FIELDS(ALL)`. It queries only fields on the mapping's allowlist, and never a
     sensitive field.
   - It runs only on a host NAC approves, with secrets kept there. Claude never runs live mode, never
     connects to live Salesforce and never sees a secret. "Roundup reads Salesforce" and "Claude
     writes to Salesforce" are different things; only the first is allowed.

## Data minimization: never pull or store

- Disability, diagnosis, health, medical or support-need details
- Height, weight, age or date of birth
- Contact details: phone numbers, email addresses in text, home addresses, emergency contacts
- Partner and guest attendees (anyone outside `@nationalabilitycenter.org` / `@discovernac.org`)
- Scholarship, payment, price, revenue or billing fields
- Teams/Zoom/Meet join links, meeting IDs, passcodes, dial-in numbers
- Full event bodies (only the whitelisted note lines: Lesson Time, Staff, Interns/Volunteer,
  Scheduled By, Date Scheduled)
- Medical or personal reasons for time off (shown as "Time off")
- Participant names in individual-lesson subjects are masked to initials
  (`MASK_PARTICIPANT_NAMES` in `roundup/config.py`). So are supported volunteers' first names in
  COACH and Equestrian subjects (`MASK_NAME_CALENDARS`, `outlook.mask_names`); NAC people invited to
  the event keep theirs. The Equestrian session sheet keeps riders as initials and counts volunteers;
  its notes columns are never read
- Ski participants: initials only, plus a keyed hash (`roundup/skikey.py`, under the host's secret
  `ROUNDUP_MATCH_KEY`, never a value in a file) only with `ROUNDUP_SKI_AUDIT_PARTICIPANTS=1`; a lesson's
  equipment or support words only as a generic discipline term with `ROUNDUP_SKI_AUDIT_DISCIPLINE=1`. Both are
  off until the owner says yes (sample mode uses invented values either way). Never a HandsOn Connect number
  (only whether a cell had one), and the lesson coverage sheet's reasons are never read
- Program sheets' health, disability, age and notes columns: never read, in any mode

**Volunteer names (approved Dec 16, 2026).** Roundup is an inward-facing tool, so confirmed volunteers
may appear as first name plus last initial ("Sam R.") in Day and Agenda views, the Week card's hover
text and the Details panel. Sample mode always uses invented names. Real mode shows them only when
`SHOW_VOLUNTEER_NAMES` (env `ROUNDUP_SHOW_VOLUNTEER_NAMES`, off by default) is on; otherwise it shows
counts ("2 of 3 volunteers"). An admin's "View as" follows the same switch: with it off, volunteers are
"Volunteer 1", "Volunteer 2" and so on, and the header says only "Volunteer" (`ui.volunteer_names_shown`,
`View.hide_name`). Home's timeline, Conflicts' lines and the program week cards (`ui.glance`) follow the same
switch: with it off they count ("2 volunteers"). Staff & hours (`views/staff.py`) lists staff only: volunteers
are one counted line under the filters, never a row, a name, hours or pay. Never on the TV board, in exports,
in screenshots or in committed files. A download (`ui.downloads`: CSV and .ics; My schedule's .ics too) names staff
only, counts volunteers in its own `volunteers` column and writes the notes as Details shows them with names off
(`ui.export_frame`, `ics.to_ics(roster=, plans=)`, `people.shown_notes`), so it never names a volunteer, in any
mode, nor anyone who said they can't make it.

**Status colors (approved Dec 16, 2026).** One status per event, from `roundup/readiness.py`
(`status_of`), colors from `roundup/theme.py`: red "No instructor" (filled, ✕) beats orange "Needs
volunteers" (!), then a quiet green "Ready" (✓, only when the data proves it), neutral "Unknown" (?),
grey "Cancelled". Red is not a brand color; it is used because a missing instructor must stop the
eye. A conflict adds its own ⚠ badge. Always an icon plus a word. A duty or shift with nobody on it reads "!
Needs 1 staff" (`counts.duty_needs_staff`), never ✕; a lesson whose only instructor is in a Roundup draft reads "✕
No instructor" to the roles that publish (rule `need_publish`, `readiness.DRAFT_RULE`), counted "(1 with a draft)".
One mark, one meaning (Wave 22, `config.STATUSES`): dashed is a conflict's alone; staffing unknown is a solid grey
edge; a hold "◐ Hold" and a request "⧗ Requested" (never ?) are striped inside a solid edge, never a striped edge,
which reads as broken; a draft ✎ or an estimate ≈ has a dotted edge; cancelled is a grey "– Cancelled"; time off is
grey stripes saying Time off and whose, never why; a closure grey hatching (`ui.card_flag`, `holds.mark`). "Not
confirmed yet", a request waiting for a yes, "Can't make it", a lesson on your own time off (Ski lessons) and the lobby
board's "Offered on Home" have solid edges, time off asked for a dotted one; the only other dashed edges on a booking
or a count are an ⓘ check's grey one and Team day's on-call band, each said in words.

Cleaning happens twice: while `/refresh-data` pulls, and again in `roundup/refresh.py` and the
source readers (`roundup/sources/common.py`). Metabase readers keep only whitelisted columns
(`roundup/sources/metabase.py`).

## Where things live

- **Rules**: `roundup/rules.py`. Each rule is its own `check_*` function returning `Violation`s
  (severity `"conflict"`, `"check"`, `"approved"` or `"cleared"`, the event ids involved, a message and
  a recommendation). `run_all_checks()` runs them all, drops checks a pilot turned off
  (`drop_pilot_checks`), marks exceptions a role approved (`apply_approvals`, store table `overrides`)
  and hits someone called not a problem (`apply_reviews`, store table `reviews`); `find_availability()`
  reuses the same checks on candidate blocks. "Approved" and "cleared" (`rules.QUIET`) are still listed
  and never counted as a conflict. Two holds or requests on one room or vehicle are a check (`rules._two_holds`; a
  hold against a confirmed booking stays a conflict), and a double-booking is dated the day the two meet (the later
  start). Tests: `tests/test_rules.py`.
- **Rule results kept (speed)**: `roundup/rulecache.py`. `rules.run_all_checks` works out again only the
  days, weeks and vehicles, rooms or horses whose bookings or settings changed; the answer is always a full
  run's (`tests/test_perf.py`). `rules.CHECKS` says how each check's hits divide (day, weekly, horses,
  resource or whole) and what it reads. A new check needs a `CHECKS` entry. A check split into parts may
  use only rules.py, the catalog module, constants (capitalized names such as `C.SKI_SEASON`) and
  `rulecache.PLAN_FUNCTIONS`; a test fails otherwise, so make it whole instead. Each run looks a check up
  by name, so a test's stand-in is what runs, and its hits are never kept. Saved beside the snapshot as
  `rule_results.json` (data/raw/ by refresh.py, data/sample/ by sample_data, made from data/sample/
  itself) and read by `data.load_snapshot`. A copy whose text changed is never used, so the sample world
  never copies it: each world works out its own when its store seed is built (`sampleshift.seed_file`,
  best effort). A file that lands after its snapshot was read is read at the next miss.
  `Store.fingerprint()` is worked out again only after a write.
- **Rules catalog**: `roundup/rules_catalog.toml`, read by `roundup/catalog.py`. Every rule id in
  `rules.RULE_NAMES` has an entry (name, description, programs, severity, source document, the role
  that may approve an exception, status, settings); `[[allowed]]` overlaps, `[[pool]]` shared equipment
  and `[[pilot]]` departments live there too. A new rule needs a catalog entry: `tests/test_catalog.py`
  fails otherwise. Rule names and numbers come from the catalog; `config.py` reads its numbers from it. Each
  rule's `sentence` ("Flag {codes} booked at the same time: ...") is how Conflicts > Rules reads it, with a box where
  each number goes (`catalog.sentence`).
  Ski rules carry a `label` (AUD-01 to AUD-12, SKI-PREF-01 to 03), shown before the name in About the data and
  on Conflicts > Rules, whose Ski & Snowboard group holds the ski numbers (`rulesettings.GROUPS`; SKI-PREF-03's
  0 means no flag); `[[ski_checkoff]]` tables map a lesson's discipline to the check-offs it needs
  (`catalog.ski_checkoffs()`, TO CONFIRM; "slider" is left unmapped on purpose).
- **Rule settings**: `roundup/config.py` (time blocks, seasons, per-block limits, weekdays-only
  programs, support ratios, booking priority) and the catalog (hour limits, days off, bike sharing,
  horse limits, arena, pools, turnovers). Values marked `TO CONFIRM` still need NAC sign-off.
- **Closed is closed**: a closure ("CLOSED - MPR2: floor refinishing", "Board Room is closed",
  `outlook.is_closure`; the school district's "Unavailable: MPR2, MPR3" rows) is event_type `closure` with the
  rooms it names (`rules.CLOSURE`), never one side of a double-booking and never a booking (Lodge's count line and
  lanes; on Lodge's Home and Vehicles & rooms a grey hatching with its reason, "Closed: floor refinishing"; a program
  week board's day line says "Closed: …" and never counts it); rule
  `room_closed` (Lodge & operations, TO CONFIRM) flags a booking in a closed room, lodge room or shared area ("Move 1
  booking out of a closed room this week" in Lodge's To do, `todo._operations`), and its ready-made fix moves the
  booking to another room (`fixes.py`). A closure that names no place closes the center. Red days and full-lodge days
  are the catalog's `[[red_day]]` and `[[full_lodge_day]]` (config.RED_DAYS, FULL_LODGE_DAYS; Christmas and New
  Year's, TO CONFIRM): `rules.closed_days` gives each closed day and why, by the real date. They close days in Booking
  only (and a ready-made move to another time): a booking already on one still shows everywhere and is never flagged
  for it (`tests/test_sampleshift.py`). Lodge turnover is `rooms` in `window_hours` before check-in (25 in 6, TO
  CONFIRM; `rules.turnover_limit`, which the Lodge board and the Big Picture read too).
- **Conflicts page** (`roundup/views/conflicts.py`, rewritten in Wave 16): the dates (This week, today to Sunday;
  Next week; Next 14 days, `conflicts.DAYS`, which it opens on; `?range=week|next|14`, `?mine=1&from=&to=` kept) and
  Print for the meeting (`?print=1`: My programs' conflicts one to a line); the bottom line, "26 yours to decide in
  the next 14 days · 29 wait on others (...)": how many are yours (`rulesettings.yours`: `answers_for` on the hit's
  programs, `rulesettings.hit_departments`) and whom the rest wait on (`rulesettings.decider`). Then one row of kinds
  that filter (`st.pills` `conf_kinds`; `roundup/clash.py` `KINDS`, `KIND_OF`, `kind_of`: People on two bookings, Too
  many in one time block, ..., Checks, Fine as booked, Waiting on others; nothing picked is Yours to decide) and two
  panes: the list, two lines a row, and the open conflict (`conflicts.hit_pane(ctx, hit, page=, key=)`, also drawn by
  Home's Conflicts pop-up: what to do, `rules.headline`; by when, `rules.decide_by`; who decides, "Program manager or
  Leadership" for a program manager's rules, `conflicts._approver`; the clash on a time strip, `views/clash_view.py`;
  its ways to fix it; I'm on it and Fine as booked). On a phone the conflict opens under its row. Two tabs,
  Conflicts and Rules: holds and requests are on Program schedules > Groups & Military > Holds and Does it match? on
  each program's page, each said in a quiet line (`conflicts.HOLDS_LINK` atop the Conflicts tab, `_match_moved` under
  the tabs). Fine as booked takes one of three reasons (`store.FINE_REASONS`, owner,
  Dec 23, 2026: Planned this way and They share it approve it for the exception's approver,
  `rulesettings.fine_as_booked`; The data is wrong is a review). A card says "Rule from" only for a rule the catalog marks confirmed; the Rules tab
  says "Source not confirmed yet" and keeps "Numbers to confirm". A staff member's or volunteer's own
  outside-hours hit is said to them in conflicts.py (`_own`, `_to_you`), never in rules.py, whose message is
  in the rule digest and in review fingerprints. Reviews (I'm on it, Fine as booked as a review, Reopen) are store
  table `reviews`; approvals `overrides`. The Rules tab reads each rule as its catalog sentence, says who changes it
  (`rulesettings.change_words`) and what a new number would flag this week before it's saved (`rulesettings.preview`),
  has Reset to NAC's number and writes store table `rule_settings`
  (`roundup/rulesettings.py`), laid over the catalog with `catalog.using` / `catalog.activate`, and lists
  the catalog's standing exceptions. "Ways to fix it" (`roundup/fixes.py`) works out swaps, moves and
  adds from Roundup's own data (people in `fixes.rank_people`'s order, never someone who said they can't make
  that booking; a move only to a block still to come, `fixes.options(now=)` on Utah's clock, so the fixes are
  worked out again each quarter hour). A program manager gets Assign and publish and Save as a draft on each, as
  the Assign form has them (`conflicts._ways`; a default waiting for the owner, docs/DECISIONS.md 9); Leadership's
  one click is published at once (below); a fix that breaks a conflict is only "Save as a draft anyway". Then Fill
  it another way opens the Assign pop-up (Pages, below) with the hit's ready-made fixes first, never on a closure,
  and Move it opens Change this booking on When:
  an assignment with `replaces` takes that person's or resource's place; kind `move` gives a new time and keeps
  the old one in `replaces`, and `planning.merge` drops a move whose booking changed in its source since
  (Assignments says so; "Review the draft on Assignments" opens its Drafts tab). Rights stay narrow
  (`rulesettings.py`, which every write goes through): the catalog's exception approver decides a rule's hits
  (a program manager on its own programs) and Leadership may also say any hit isn't a problem; nobody clears
  another team's hit. Others may say "I'm on it" on a check, never on
  a hit about people's time, and those hits take no free-text note (no reason for time off is ever
  kept). Ready-made fixes show only to roles that assign (program managers and Leadership). The owner decided
  (Dec 16, 2026) that Leadership, Lodge & operations and the Volunteer team review and edit (hits, rule
  settings, exceptions) for what they answer for: Leadership is not view-only. And (Dec 21, 2026) that
  Leadership assigns instructors and fixes problems the way a program manager does, for every program, and
  that its yes is final: it decides a program manager's rules' hits too (`rulesettings.answers_for`; changing
  those rules stays with program managers, `may_change`), and a ready-made fix it picks is published at once
  (`store.AT_ONCE`, `store.publishes_at_once`; one that would break a conflict itself stays a draft, as the
  Assign form keeps one). A review keeps a
  fingerprint of the hit it saw (`rulesettings.fingerprint`): once the hit's bookings, times or numbers
  change, the review stops applying (state `changed`, "Changed since it was reviewed") and the hit counts
  again. It is kept in `reviews.fingerprint`; a review saved before that column (`<key>|fp=<12 hex>`) is moved
  into it when the store opens or writes it. Apply reviews through `rulesettings.apply_reviews` (rules.run_all_checks
  does too, so a trial week reads them as the page does), never by matching `violation_key` alone, which misses a hit
  changed since.
  Reopen follows the review it undoes: a "not a problem" only by a role that may clear the hit, an "I'm
  on it" also by one that may take it on. A hit is `waiting` (in hand, "Move … in Salesforce too", no
  "Ways to fix it") only when a published move whose copy in another system still has the old time would
  settle it once that copy catches up (`fixes.mark_waiting` runs the week's checks again). Decide-by is
  overdue once its time has passed (`todo.now_for`); a weekly hit is due at the person's next booking that
  hasn't started, and To do and Home's rail stop asking once nothing can change it (`todo.week_over`,
  `weeks_still_open`: its Sunday gone by, or no booking left that week for too many hours or days). The bottom line
  (`ui.decisions_due`, `ui.CONFLICT_DAYS` = `conflicts.DAYS`, 14) counts the days' hits that are yours to decide, as
  `counts.open_conflicts` counts them (Group reservations, which runs no rule, gets no number); the menu says no
  count (Wave 23). Wave 22: every headline is named in `clash.headline` (bookings by `words.title`, its subject a short name,
  "Casey B.'s", "Bus 05"); the hit, and so its review fingerprint, never changes. In hand has a person icon
  (`conflicts.IN_HAND`). In Home's pop-up each pane is its own box (`rb_cpane_`) and its decision buttons sit in a
  footer that stays on screen (`rb_cfoot_`; on a phone with larger text it ends the pane, `rb_cbottom_`,
  `conflicts.sticky_footer`); the first rules pass waits in a spinner that names it (`conflicts.checking_words`).
  Tests: `tests/test_conflict_controls.py`,
  `tests/test_conflicts_yours.py`, `tests/test_conflicts_list.py`, `tests/test_clash.py`.
- **TV board live**: `views/tv.py` reloads every `TV_REFRESH_SECONDS`; `tv.track` compares each reload
  with the last (people, needs, time and place; on the ski board type and resort too; `tv.PICTURE` goes up whenever
  `tv._row_key` changes shape, so a picture from older code marks nothing), so for `TV_UPDATED_MINUTES` a lesson or
  shift that changed or is new says "Just updated" (two marked shifts show on the band whatever their day), a lesson
  that left the board says why on a line under the header ("Cancelled", "Moved: …, now Tomorrow 10:00 AM", "Off the
  schedule") and a shift that left the band says "Just filled", "Cancelled", "Moved" or "No longer needed"
  (`tv.Gone`), never by whom ("· 1 more still needed" while another like it at that time is still on the band); one
  that is over or folded into its twin (`tv.folded_in`) says nothing, and a first look (another store, board day or
  date) marks nothing. Under the clock, "Last change in Roundup"
  (`Store.last_change`) once something changed today, nothing before. It always shows now: today on Utah's clock
  (`data.mountain_now`), in both modes; `?day=` never moves it, and after the day's last lesson it shows the next
  day with lessons within `TV_LOOK_AHEAD_DAYS`, labelled "Tomorrow" or "Next". Sample mode hides the sample's
  "as of". `/home` opens Home (Home is the first page, at `/`; `app.page_home_address`). A write in Roundup
  reaches the wall at its next refresh (`ui.load_planned` reads the plans and their fingerprint as one picture,
  `Store.reading`); each refresh opens the store once and draws `views/tv.wall` (pure: it never changes the
  cached snapshot). It stays up: after a code pull it reruns the whole app once, when the new code is the same
  at two refreshes in a row (`_follow_new_code`, `code_reload.stale`); a refresh that fails keeps the last board
  and logs only the error's type; a board that has missed three refreshes says "Not refreshed since 4:25 PM" in
  place of "Live · refreshed …". On a TV, Streamlit's own boxes (`stDialog`, its "Connection error") are hidden
  (`page_css(kiosk=True)`; a pop-up on the kiosk would have to undo that). With `ROUNDUP_DEMO_STORE=private`
  in sample mode the TV says changes made elsewhere don't reach it (`PRIVATE_NOTE`). A board pages at most
  `C.TV_MAX_PAGES` screens (3, TO CONFIRM), the last one's last line summing up the rest ("This afternoon: 13 more
  lessons", `tv.left_words`); every row is two lines tall (`tv.weight` is 1: two instructors then "+1 more",
  `tv.people_words`; four initials then "+2 more", `tv.who_words`; words in place of a dash where nobody is listed,
  `Row.staffing`), and the top bar's own clock is hidden on a board. "View as: Display (TV board)" gets "Open the
  lobby board" and "Open the ski board" under View as, with both addresses to copy (`views/tv.chooser`; it writes
  nothing). `?board=tv`'s red band is one line beside its heading: each item its time and the lesson's name
  (`views/tv.need_words`), as many as `tv.NEEDS_CHARS` (80) holds (`tv.needs_fit`, at most `tv.NEEDS_MOST`, 4), then
  "+ N more"; the Equestrian session sheet's open slot reads "No rider yet" (`tv.NO_RIDER`). Tests:
  `tests/test_tv_live.py`, `tests/test_tv_layout.py`.
- **Parsing**: `roundup/sources/outlook.py` (subject conventions such as `HOLD -`, `GF -`, `B05 -`,
  `CLOSED -`, program codes), `metabase.py`, `manual.py`; shared cleaning in `common.py`. Tests:
  `tests/test_parsers.py`.
- **Loading**: `roundup/data.py` is the only module pages call for data. Where each source's copy stops
  is `SourceTime.covers_to`; `data.where_data_stops(snap, keys, last)` gives the one plain line a page
  shows when its dates run past it.
- **Sample follows today**: the sample is made around `config.SAMPLE_ANCHOR_DATE` (Mon Dec 7, 2026), and its
  two weeks are templates, A (Dec 7-13) and B (Dec 14-20). Sample mode reads a world built from them
  (`roundup/sampleshift.py`): real week k (counted from the anchor's week) is template k % 2 moved by whole
  weeks, from `config.SAMPLE_WEEKS_BACK` weeks before today's to `SAMPLE_WEEKS_AHEAD` after it, so every week
  is full and the two take turns (the week of Mon Dec 21, 2026 is an A week). A date keeps its bookings and ids
  when the window moves (each tiled id carries its real week's number, `sampleshift.tile_id`; a Salesforce Id
  stays 18 characters), and school and ski lesson ids no longer count the rows before them. Rows outside the
  template weeks are left out, with three that run into week A (the session banner, a resident's lodge stay
  and a Sunday-to-Tuesday ski training), so the world has no Lodge Rooms 104, 105 or 201 (the owner accepted,
  Dec 21, 2026). Every file in data/sample is in exactly one of `sampleshift.TILED`, `REKEYED`,
  `FOLLOW_TODAY`, `COPIED`, `WRITTEN`, `DERIVED` or `REBUILT`; a new sample file fails a test until it is placed.
  `REBUILT` are the two copies of the ski sheet and of the ski bookings in snapshots/, made again in every world
  from its own files (`sampleshift.ski_snapshots`, never in the world id): six hours apart, the second at the
  world's "as of", the first with changes to the lessons just ahead taken back out (a Deer Valley swap 24 to 48
  hours out, or else the soonest within 24 hours, for AUD-12, so none as of a Saturday or Sunday midnight; one past
  54 hours and a Canyons swap that aren't; a lesson booked an hour before the "as of"; and Salesforce changes).
  In sample mode every source is "as of" midnight today in Utah (`sampleshift.as_of_today`; data/sample read in
  place too, `data.load_snapshot`) and goes out of date by the same rule as real data (`data.source_times`, by
  Utah's clock). The world is built once a day in
  `<temp>/roundup-sample/<world id>-<tiling code>-<first Monday>-<last Monday>-<day>`, as of that midnight, and
  nothing in it is booked or asked after its "as of" (`sampleshift._follow_clock`), with its own store seed
  (`store_seed-<code digest>.json`, planted the week after today's) and rule results
  worked out from it. The seed's van draft never goes on what the rules take for the van's own trip
  (`rules.same_trip`), so a seed planted on an A week has none. Seasons follow the template: the rules judge each
  day's time of year (`config.SKI_SEASON`, `SEASONS`, the arena's indoor seasons) on its template day
  (`sampleshift.template_day`, by `sampleshift.seasons(mode)` through `rules.judging_seasons_by`: `ui._load` and
  `ui._with_plans` wrap their runs, `ui.context` and `ui.fresh` set it for a page's own, beside `catalog.activate`),
  so the world keeps the sample's winter all year (no ski lesson "outside ski season" in May, Winter's block limits
  in July). Real data and the sample with the setting off judge the real date; kept rule results say which
  (`rules.seasons_key`). The seed's words go by the real date, and the ski Season tab shows the world's own weeks
  once they leave the real season ("The sample data is a winter that repeats"). Turn it off with
  `$env:ROUNDUP_SAMPLE_FOLLOWS_TODAY = "0"`
  (`config.SAMPLE_FOLLOWS_TODAY`); `tests/conftest.py` turns it off, so tests see the committed dates. Every
  organization the sample invents is "Sample ..." (a school "... (sample)"), and nothing in data/sample says
  "demo"; the planted availability requests are named from their first day.
  Tests: `tests/test_sampleshift.py`, `tests/test_sample_names.py`, `tests/test_real_clock.py`.
- **The sample's busy weeks** (Wave 16b, `roundup/sample_data.py`): after `_closures`, `Generator.build()` adds
  `_week_b_group` (`WEEK_B_GROUP`, a B-week group stay with its GF shifts, evening programs, bus trip, Big Picture row
  and lodge rooms), `_competition_training` (two invented Competition coaches on para alpine gate training Mon, Wed and
  Fri), `_teen_night` (camps, Fridays), `_more_trips` (early van and bus trips, ending by 9:00 AM, so the seed's van
  draft stays on V12) and `_fill_template_weeks` (Recreation and Adventure to `FILL_TARGET` programs a day, Mon to Sat;
  Saturday mornings and the second Wednesday's 9:00 block left alone); `portal()` adds Community and Competition
  offerings, `lodge()` `MORE_STAYS`. Most Equestrian lessons have their volunteers (one private short on days 1, 3, 5,
  9 and 11, the Wednesday and Friday group lessons, EAL and the Recovery Center group); `MORE_VOLUNTEERS` are on the
  ski sheet's weekend rows only. Every later row is added after every other, draws nothing from `self.rng` and raises
  no rule hit. The sample books Christmas and New Year's like any other day (red days close them in Booking only).
  Tests find bookings by what they are,
  never by counting the sample (`tests/test_sample_shape.py`).
- **Salesforce**: `roundup/salesforce/`. `gateway.SalesforceReader` is the one interface, with three
  backends: `sample.py` (JSON fixtures in `data/sample/salesforce/`, written by
  `roundup.sample_data`), `snapshot.py` (today's Metabase CSVs, renamed through the mapping) and
  `live.py` (REST, GET only; see rule 9). `settings.get_reader` picks one and explains any refusal.
  The mapping is a TOML allowlist: `mapping.example.toml` is committed and holds only public GoMeddo
  names and placeholders; NAC's real one lives in `data_private/salesforce/mapping.toml`.
  `sensitive.py` refuses any field whose name or label looks sensitive. `adapters.py` turns records
  into the existing parsers' rows, so the rules see exactly what they saw before (check with
  `python -m roundup.salesforce.golden check`). Tools: `propose_mapping`, `check_mapping`, `smoke`.
  Tests: `tests/test_salesforce.py`, `tests/test_salesforce_live.py` (a fake transport; nothing
  touches a network).
- **Needs, who's free, reconciliation**: `roundup/needs.py` (open needs per event: an instructor,
  staff, volunteers or a horse; `who_is_free` reuses `rules.free_staff` and never lists volunteers; a
  volunteer who picked up a spot in Roundup fills it (`planning.volunteers_added`) unless the booking lists
  them already: in its staff, or by first name on its "Interns/Volunteer:" line (`planning.merge` tags them
  `vol-listed`), whose "1 needed" was then written with them in it. Each is counted once: `people.who` leaves
  them off that line, and `readiness.volunteer_counts` counts them on cards and the calendar's day lines,
  `ui.volunteering_words` in Details and `tv._volunteers` on the TV board),
  `roundup/reconcile.py` (Recreation classes in Salesforce
  against the Adventure Schedule, both ways). The "Needs attention" strip under the header (planning roles,
  on `ui.STRIP_PAGES`; never over Program schedules, whose chips count the same problems) is
  `ui.attention_strip`: it counts what Open needs lists for the day, and its link
  carries `?day=` and, with one booking short, `?offer=`; its conflicts are Home's (`ui.strip_conflicts`: "2
  conflicts in Recreation", every program for Leadership; Lodge & operations' `ui.lodge_strip_hits`, as Lodge's
  Home counts). Each source's "as of" is `data.source_times`. Tests: `tests/test_needs.py`.
  `roundup/counts.py` (pure, Wave 16) is the one count every page reads: `this_week` (today to Sunday) and
  `next_week`; `open_conflicts` (Conflicts' hits for dates, programs and rules; `to_decide`, `yours`;
  `whole_week=False` for one day) and `conflict_words`; `draft_only`; `spots_short`, `spots_and_bookings` and
  `shifts_short` over `needs.volunteer_spots`, ski shifts included; `duty_needs_staff`; `day_groups` and `day_words`
  (a staff member's day in words). Tests: `tests/test_counts.py`.
- **Time off on every page**: `roundup/away.py` (pure) marks each lesson, session, group, camp, offering and
  training with who on it is on time off as it loads (`data.load_snapshot`: Outlook and ski-sheet time off;
  `planning.merge`: time off approved in Roundup too): columns `away`, `away_left`, `away_need`. A part day
  counts only where it overlaps (`planning.time_off(plans, id, day, start, end)`); never volunteers, never a
  cancelled booking. `readiness.status_of` and `needs.needs_of` read the mark, so a lesson whose instructors
  are all away reads "No instructor" ("The instructor on it is on time off.") on Home, the Calendar, Open
  needs, the TV board, To do and Details. Cards and Details count them ("1 instructor on time off"), never
  naming them or giving a reason, and the TV board leaves them off its instructors. The person stays on it, so
  the time-off conflict still shows, and someone added to cover makes it whole. Home's counts of who is off (the
  Team day's, Lodge's On duty) take in time off approved in Roundup too (`planning.off_on`). The seed plants one
  such lesson on its Wednesday.
  Tests: `tests/test_away.py`.
- **One booking, one row; the program overview**: `roundup/twins.py` (pure). `pairs` finds a Salesforce
  offering's Outlook or sheet twin (`rules.same_booking`; in Ski & Snowboard and Equestrian (one program
  code for the whole department) the titles must name the same program too, `rules.same_activity`); two
  offerings sold for one session share it. `fold` keeps the row that says who teaches and carries the
  twin's sign-ups (`booked_of`, "6 of 8"); `cautious` gives it the more cautious status of the two;
  `hidden` also leaves out the Salesforce ski lesson offerings on sheet days (`skisync.duplicate_ids`),
  which are no one lesson's twin. `roundup/overview.py` (pure): one line per program for a day
  (`program_lines`, `words`, `parts`: lessons, no instructor, need people, ready, staffing unknown, on
  time off, conflicts), each count with the ids it opens, matching hits to programs as Conflicts does
  (`rulesettings.hit_departments`, `staff=`); a lesson's away mark counts as time off; given `now`, a lesson over
  before it got its instructor or people is no longer a problem (`overview.ENDED`): the chips say it quietly, "1
  ended short-staffed", and Open needs, the attention strip and Home's This week leave it out. `ui.Context` folds
  once per snapshot (`ui._twins_of`):
  `fold_ski` (name kept) leaves out every hidden twin and the ski sheet's Salesforce copies, the row that stays
  carries the sign-ups (`twins.carried`, `fold_onto`), `statuses` are `twins.cautious`, `kept_ids` /
  `twin_of` / `twin_pairs` send a click, a conflict or Details on a hidden twin to its row, and `needs_of`
  carries a twin's needs onto it (`twins.needs_of`, as the TV board does; Open needs and Home pass it to
  `needs.open_needs`). So Home (its counts and its picture), the Calendar (its "Salesforce ski sign-ups" toggle
  adds the ski copies only), Open needs, Conflicts, Program schedules, Find, To do and the Assign form list each
  booking once, and the rules still see every row. Tests: `tests/test_twins.py`, `tests/test_overview.py`.
- **Instructors short ahead**: `roundup/forecast.py` (pure): for each program and half day of the next 14
  days, the instructors needed at the busiest moment (Salesforce offerings and the ski and Equestrian
  sheets, each lesson once, plus bookings Salesforce has beyond the sheet, for Equestrian at the times
  the sheet doesn't cover; two offerings sold for one session are one booking) against the instructors
  free then (availability on file, time off, the sheets' shifts and on call, what else is on their
  calendars; an offering's Outlook twin's staff teach it). Lessons that have ended today drop out.
  Volunteers are never counted or named; a program with nobody listed comes last; a camp or team
  training is "instructors needed", not lessons. Shown first on Team availability > Coverage, each line
  opening its lessons. Tests: `tests/test_forecast.py`.
- **Calendars**: `CALENDARS` in `roundup/config.py` (label, group, color family, tailored view; a label is the
  program's name, "Recreation", never "Rec");
  placement rules in `roundup/calendars.py`. Colors come from seven families (`CALENDAR_FAMILIES`):
  give a new calendar an existing family. Families must pass `tests/test_branding.py` in light and
  dark (contrast, color-blind separation, never mistaken for Moab Orange); see `docs/BRANDING.md`.
- **Calendar page**: `roundup/views/calendar_view.py`. Chips above the calendar start "On screen:" in Home's one
  chip look, words and order (`views/chips.py` through `HOME_KINDS`), then the Calendar's own Cancelled and "✎ Changed
  in Roundup"; a problem with nothing on screen is a quiet zero. On a computer they sit beside "On screen:" and wrap in
  the room left (`legend_css`), never under it on a line of their own. They are its key, and picking chips shows only those
  cards (session key `cal_show`; Show all clears it); Leadership's Week opens once a session with the problem chips
  picked (`preset_attention`). In Day, Work week and Week one line under each day's name sums it up (`DayLine`: "14
  lessons · ✕ 2 need an instructor · 18 of 24 volunteers", or "✓ All ready"; Work week's and Week's narrow days say a
  problem as its mark and count, "✕ 2", `DayLine.short_text`, read out in words), and a day with problems, from today
  on, gets a "3 to fix" chip at the top of its all-day row, as in Month, that lists them (`fix_chips`; a day gone by
  has nothing left to fix); Day over an empty grid says "Nothing booked in Recreation on Sun Dec 27."
  (`nothing_booked`); chips, day lines and "to fix" count
  only `overview.is_lesson` bookings (`counts_as_lesson`), as Home and the TV do. Every card leads with one status in
  an icon and words (`status_line`: a conflict adds "⚠︎" beside the status's mark, never Ready with Conflict), then the
  booking in words (`readiness.named_title`), who teaches, "6 of 8 signed up" (`signed_up`), volunteers and the place;
  a changed booking starts with "✎" in its own text. No card carries a calendar tag: its color bar does, and My
  calendars is the key. A Week card's hover text opens on pointer hover only, never on focus, never takes the pointer,
  hides while a card is dragged, and names volunteers only where `ctx.volunteer_names_ok` allows. Day has "Calendar |
  Staff lanes" for the roles that plan (`team_day.draw` for the bookings shown, `lanes_for`); a counted ski block lists
  its lessons that need an instructor first, each with Find someone (`open_group`) for the roles that assign. More
  filters say "Everyone", "Every place", "Every kind" and "All programs". Rows of 15
  minutes, 30 minutes or 1 hour; hours fitted to what is on screen (`fit_hours`; an overnight event
  shows only its ends), All hours, Fit to screen. Volunteers still needed count whatever status wins
  (`readiness.volunteers_needed`). One calendar per view (`calendar_key`; Month five weeks from this Monday,
  `MONTH_WEEKS`, Back and Forward moving 4 weeks; a phone's list one per range): Back, Forward and Today move it
  through its options (`validRange`, Agenda's `visibleRange`), never draw a new one. Month's cards grow to fit, and
  only a word wider than its card ends in "…"; a time stays whole, and a card too narrow for it leaves it out. A time
  grid card holds what fits in whole words (`CARD_FIT_JS`: its last line's parts go first, then the time, the status's
  second part and the title's last words), its spoken name and hover text saying it all. Agenda
  is in strict time order. The time grid opens on the first booking shown, or an hour before now when today is on
  screen (`scroll_hour`). On a phone the Calendar opens on Agenda, one line a booking (`phone_line`), and a "Filters (N
  on)" pop-over holds the chips, search, calendars, filters and Download; Month shows marks only; Day's title names its
  month short, "Sunday, Dec 27, 2026" (`title_for(short=True)`: a date never breaks, so whole it was wider than the
  line at extra-large text). A week's days are
  10rem (the grid scrolls sideways past that),
  narrowing to 7.5rem only in a frame that then holds the whole week (`DAY_FIT_REM`: 1366 px beside the menu).
  The calendar gets the height (Dec 21, 2026): no "Needs attention" strip here (not in `ui.STRIP_PAGES`; the
  chips and each day's "N to fix" chip count the same problems); the toolbar (Today, ‹ ›, the title with Help,
  the view) is one row at 1366 px beside the menu, wrapping the title between words, then the view, only where
  it must; Download ends the chips' row (`cal_legend`: the chips in `cal_chips_box`, then the `cal_download`
  container, drawn even with no chips), and on a phone the folded panel; on a computer the rows above the
  calendar sit half the usual gap apart, so at 1366x768 it starts about 260 px down (it was 448). The now
  line is `todo.now_for`: Utah's clock, in sample mode too while the sample shows today. A card a published Roundup
  plan changed says "✎ Changed in Roundup" (Roundup's own store, below), with its own chip; a draft stays dotted.
  A planner drags a card in Day, Work week or Week on a computer (`can_drag`, `drag_events`: editable per card, only
  where Roundup owns its time; 15-minute snap): the drop only opens Change this booking with the new time, and
  saves nothing (Cancel puts the card back). A click on a day opens it only in Month. Wave 22: a time-grid card
  carries its words in steps (status, booking, who, when; then fewer; then its status; then its marks, or for a card
  with no status of its own the first part of its title, "Bus 02"), and a container query shows the longest that fits
  (`card_steps`, `_steps_css`; widths in rem): never a word cut or an ellipsis, the full words in its own text and
  hover text. Week and Work week keep their hours column in place when the week scrolls sideways (`axis_css`).
  Agenda sums each day up under its heading with its N to fix chip first (`fix_chips`); a phone's Agenda line names
  rooms and vehicles (`place_names`); a counted block's list keeps Open all and Close in a sticky footer
  (`cal_grp_footer`). Time off reads "Time off · Wren G." (whose, never why).
  Tests: `tests/test_calendar_view.py`, `tests/test_calendar_page.py` (AppTest), `tests/test_calendar_finish.py`,
  `tests/test_calendar_w22.py`.
- **Program schedule files**: `roundup/sources/ski.py` (the ski sheet, a Google Sheet downloaded as
  Excel and imported with `.\.venv\Scripts\python.exe -m roundup.import_schedule ski "<xlsx>"`) and
  `roundup/sources/school.py` (`data/raw/school_district.csv`). Tests: `tests/test_schedules.py`.
- **Equestrian session sheet**: `roundup/sources/equestrian.py` (a Google Sheet with one tab per week,
  downloaded as Excel and imported with `.\.venv\Scripts\python.exe -m roundup.import_schedule equestrian
  "<xlsx>"`; writes `data/raw/equestrian_schedule.csv`). It covers to the Sunday of its last week tab
  (`data._find_ends`: the last lesson's Monday + 6; one tab per Monday-to-Sunday week, TO CONFIRM with Equestrian).
  Horses on it become resources (type `horse`).
  `roundup/eqsync.py` gives sheet instructors' first names the one matching person on the NAC Equestrian
  calendar and folds each Outlook group into the sheet's line for it (the Outlook copy is dropped, so
  nobody looks double-booked); the comparison is `Snapshot.eq_sync`. Sheet lessons have no program code
  (no time-block rules). The Equestrian page (`programs.view_equestrian`) has five tabs (`programs.EQ_TABS`):
  Day sheet, Week, Horses (`views/horses_view.py`: each horse's week against its limit and its state in words,
  "Resting until Thu Dec 24", "Farrier Tue Dec 22"; Mark it out with From, To and one of `store.HORSE_REASONS`, Back to
  work, Add a horse; older reasons read in the new words, `horses_view.reason_words`; then horses x days; it was
  Assignments' Horses tab, and `/assign?tab=horses` opens it; a horse out that day, `planning.horse_out`, is never
  offered for a lesson by Fill this booking, a Horse picker or a ready-made fix), Volunteer spots and Does it match?
  (below). The Day sheet is a board (`_board`), never a table cut off at its side: its words wrap, each lesson's notes
  sit under it, and it opens Details. Spots picked up in Roundup count on the Day sheet and in Volunteer spots
  (`programs._eq_filled`); "Lessons that still need volunteers" lists only lessons still to come. Its Week tab marks a
  lesson whose Outlook twin differs as a check, "ⓘ Times differ" or "ⓘ Only in Outlook" (`programs._eq_checks`), never
  a conflict mark. Tests: `tests/test_equestrian.py`.
- **Ski sheet and Salesforce**: `roundup/skisync.py`. Salesforce knows what is booked and never lists an
  instructor; the ski sheet knows who teaches. skisync matches them by day and half day and compares totals;
  matching lesson by lesson is `skiaudit`'s (below), on participant keys, never names, and only in sample mode
  or with `ROUNDUP_SKI_AUDIT_PARTICIPANTS=1`. Never add instructors to a
  Salesforce offering's `staff`: the same person would then look double-booked. Home and Calendar show
  each lesson once (`ui.Context.fold_ski`). A Salesforce ski lesson offering's status on every page is the sheet's
  half day (`skisync.half_day_staffing`: ready, none or unknown; `ui.Context._ski_offerings`), so Details, the
  Calendar's ski sign-ups and Sales agree. Tests: `tests/test_skisync.py`.
- **Ski & Snowboard handoff (Wave 4)**: `roundup/skischema.py` holds every ski column list (sheet rows, ski
  bookings, check-offs, lesson coverage, lessons, audit issues): a column changes there and nowhere else.
  - Sources: `sources/ski.py`'s rows carry start, section, lesson_type, fill, below_grid, resort, hoc, initials,
    pkey, discipline and tab (layout words `BELOW_GRID_WORDS`, `START_TIME_RE` TO CONFIRM); a line under a
    cancelled heading is below_grid, cancelled and makes no event. `sources/ski_checkoffs.py` and
    `ski_coverage.py` read the check-off document and the lesson coverage sheet (names matched to the staff list
    in memory, a name that matches nobody only counted; coverage reads only `HEADER_WORDS` columns).
    `salesforce/ski_bookings.py` is Salesforce's "Ski and Snowboard daily log" (the sample's fixture, or
    data/raw/ski_bookings.csv through the mapping's `[ski_bookings]` columns; nothing is imported while matching
    is off). `snapshots.py` keeps dated copies of the sheet and the bookings in data/raw/snapshots/, pruned after
    `SNAPSHOT_KEEP_DAYS`. Imports: `import_schedule ski-checkoffs`, `ski-coverage`, `ski-bookings` (counts
    only); `python -m roundup.profile_exports <folder>` profiles the real exports without a name (PROFILE.md
    beside them; it refuses a folder git doesn't ignore). `data.Snapshot` gains ski_rows (with each row's
    event_id), ski_checkoffs, ski_coverage and ski_bookings (with its fields and "as of"); an approved coverage
    request with no sub is "Time off" (`data._coverage_time_off`), so the away marks see it. The ski bookings go
    out of date on the sheet's rule; the check-offs and coverage never raise the banner. Every page shows the
    sheet's time (owner default 4, Dec 23, 2026; `sources/ski.lesson_window`: the row's own start to its half day's
    end) and its section-level type ("Equipment lesson · R.B.", `sources/ski.lesson_title`); Salesforce's time shows
    only in the Audit and, when it differs, as one line under When in Details ("Salesforce says 12:30 PM.",
    `skidays.salesforce_start` / `salesforce_line`). Tests: `tests/test_ski_time.py`.
  - Facts every ski screen shares (pure): `skidays.py` (`posted_window`, `lessons`, `needs_instructor`: none,
    draft or covered; `day_lines` / `line_words`, "Thu Dec 31 · 3 lessons need an instructor · AM 2, PM 1 · Deer
    Valley 1", never "red day" or a resort's code); `skicover.py` (`Inputs` / `inputs(snap)`; `cover_lists`: Same resort, Resort change
    and Call list on `needs.who_is_free`, each by fewest equipment lessons, then lessons, then name, and
    "Can't check ..." with nobody listed when a check-off can't be checked; `must_problems` for AUD-08 and 09;
    SKI-PREF-01 to 03; `open_requests`, `short_notice`, `dv_line`). `skiaudit.py` (pure): `belongs(status)`;
    `audit()` pairs grid rows with ski bookings on day, half day and participant key, never guessing ("Possible
    match: check."), AUD-01 to AUD-12 with each fix's words, every count equal to the rows its filter lists
    (`rows_for`, `count_for`); `changes` / `since` (What changed between snapshots); `python -m roundup.skiaudit
    summary [--from] [--days]` prints counts only. Ski checks read the catalog when they run and none is in
    `rules.CHECKS`, so Conflicts counts nothing twice. AUD-01 and AUD-02 are checks (ⓘ; owner, Dec 27, 2026); the
    Call list reads "Call first, then add them to the ski sheet's grid" (`skicover.CALL_FIRST`), as Assign's check
    does (`ski_cover.pick_problems`); an empty Who could cover list isn't drawn; `skicover.week_words` never says "0
    equipment lessons". Salesforce's time is a line of its own under When in Details, with no label
    (`details.SALESFORCE_ROW`, drawn by `edit.detail_rows` as `rb-ed-under`).
  - The sample: `sample_data._SkiPlanter` (its docstring lists every plant by weekday) puts AUD-01 to AUD-11,
    the lessons with no instructor, check-offs, coverage and the preference cases in both template weeks; the
    snapshots make AUD-12. `sample_store` plants `SKI_SEED`'s call-out, a published and a draft assignment.
  - Screens: the managers' Audit and Lesson coverage tabs (`views/ski_audit.py`) and the ski-only TV board (Ski
    section below), Who could cover for a ski lesson (`views/ski_cover.py`: Open needs and Pages below) and the
    Ski lessons page (`views/ski_instructor.py`, its own bullet below).
  - Tests: `tests/test_ski_sources.py`, `test_ski_bookings.py`, `test_snapshots.py`, `test_ski_readers.py`,
    `test_profile_exports.py`, `test_skidays.py`, `test_skicover.py`, `test_ski_audit.py`, `test_sample_ski.py`,
    `test_ski_audit_tab.py`, `test_ski_tv.py`, `test_ski_cover.py`, `test_ski_instructor.py`.
- **Program schedules boards**: `views/programs.py`. Each program's tabs come from `_tabs(view, labels)`,
  which keeps the open tab per program and in the address (`?tab=`). Lodge & operations opens on Lodge,
  Group reservations on Groups & Military, a program manager on My programs. A booking's status mark
  needs the session's context (`_cell(..., ctx=ctx)`; never a module-level copy). A week that runs past
  where a board's sources stop (`programs._VIEW_SOURCES`) says so in one line. Does it match?
  (`programs.MATCH_TAB`, `views/match_view.py`; Recreation, Adventure and Equestrian, for the roles that plan) lists
  where two systems that hold the same bookings disagree, one row a difference marked ⓘ with its next step in words,
  the ones that agree folded under "Show the N that match"; `programs.view_matched_week` gives Recreation and
  Adventure the tab beside their week. Groups & Military is Groups & holds (`views/groups_board.py`): Holds (the next
  `holds.WINDOW_DAYS` days, in `holds.order`, each in `holds.words`, "◐ On hold 12 days · starts in 10 days", with its
  next step; the booking in words, `holds.title`: "Van 12 · School field trip", a lodge stay "Lodge stay · 2 guests",
  `resday.stay_title`, as Group reservations' Home says it; two holds on one room or vehicle as ⓘ checks;
  `holds.ORDER_WORDS` says the order), Groups this week and Rooms by night. Lodge has four tabs
  (`programs.LODGE_TABS`): Lodge (the week's stays as bars named with head counts, `programs.stay_words`, a stay named
  from the Big Picture plan only where it plans one group that night, `groupsplan.plan_group`; each day's turnover
  line, `resday.turnover_line`), Rooms by night (`programs.rooms_by_night`, Groups & holds' too, the plan against
  what's reserved in its bottom rows), Turnovers (the next 14 days, a line a day, ⓘ over the limit) and Vehicles
  (`programs.vehicles_board`: a row per vehicle, a double-booking dashed with Find another vehicle under it). A
  `?cal=` naming no program says so with "Did you mean …?" (`programs.close_cal`). A row with nothing in it is marked
  (`rb-blank`) and says "None" as a card. A renamed tab keeps its old address (`_OLD_TABS`). A staff member or
  volunteer opens on their own program (`programs._own_cal`: their department's calendar, else the one
  with most of their bookings in the next 14 days, else Ski & Snowboard; `?cal=` still wins) without the
  planners' tabs (`programs._role_tabs`: the ski Calendar, Audit and Lesson coverage, Does it match?; Audit and
  Lesson coverage are a program manager's and Leadership's only,
  `_MANAGER_TABS`); a `?tab=` naming one opens the first tab. A volunteer doesn't get Equestrian's Volunteer spots
  or Ski & Snowboard's Volunteer shifts either (`programs._VOLUNTEER_HIDDEN`; owner answer 1, Dec 22, 2026: no list
  of spots the volunteer team hasn't offered them); an address naming either opens the first tab, and staff members
  keep both. On duty & time off (`cal=staff`) is the planners' own: a staff member or volunteer doesn't get it, and
  an address naming it opens their own program (`programs._may_open`, `_PLANNER_CALS`); every board they see keeps
  their own time off only (`programs._own_time_off_only`), and a card's hover text is `people.shown_notes`, never the
  raw notes. Home draws two boards from here: `ski_day_board(ctx, day, page=, key=)` (the ski Day tab under its day
  bar; `key` goes right after each widget key's `ski_`, `_after_ski`, so `SHORT_STRIP_CSS` styles every copy; it
  carries Front-desk check-in, below) and `eq_day_sheet(ctx, day)` (Equestrian's Day sheet). The Volunteers board counts
  (one row per booking, each day's volunteers and a daily total) and names nobody. A week puts 7, 4, 2 or
  1 days to a row by the room it has (`WEEK_CSS`, `WEEK_7_REM` and the rest). Wave 16: on a computer a Program
  picker (`programs._program_picker`, key `prog_pick`) comes first in the week toolbar, each choice "Program · its
  worst count" for the week (`_programs_for`, `_may_open`; in this week what has ended is left out, a count ends "this
  week", and "nothing left this week" only once all of it has ended); a choice longer than `programs.PICKER_CHARS`
  (measured in the browser against the 340 px box) drops its words in brackets, then its "this week"
  (`_program_choice`); on a phone, with large text or the easier-to-read font only the names, without words in brackets
  (`programs.SHORT_PICKER`, `picker_name`: an input can't wrap, and tests/layout_check.py flags one whose words are
  cut). A program
  with nothing on it says why: `CALENDARS` takes optional `seasons` (only Moab Rafting, Spring to Fall, TO CONFIRM;
  none means all year, judged by `rules.season_for`), the picker says "Moab Rafting · out of season" for a week wholly
  outside them (`programs._out_of_season`), and its empty week reads "Moab Rafting runs in spring, summer and fall
  (Apr 16 to Nov 24): nothing is booked in winter." (`programs._season_line`). A Week card leads with its status mark
  and word
  (`_card_label` on `readiness.card_bits(named=True)`), says who teaches, counts volunteers and sign-ups, a staff gap
  "! Needs 1 more staff" and a double-booked van or bus "⚠︎ Conflict: Bus 05 is double-booked" (`_vehicle_hits`),
  never Ready beside a conflict. Above the days, "This week:" chips (Home's `chips` look, counts from
  `calendar_view.chip_counts`; picking filters, session `prog_show`) and a "✕ Needs an instructor:" strip whose
  bookings open Fill this booking ("· In a draft" opens Details). Today's day header is outlined in navy; a week that
  doesn't fit one row starts with today's and folds the earlier days under "Earlier this week" (`_fold_week`,
  `prog_early`; the table boards below `BOARD_FITS_REM`, `board_fold`; Lodge's bars drawn again from today,
  `_lodge_fold`). Rooms by night and the Vehicles board keep 6.5rem a day as a table (`LODGE_CSS`; the days folded
  leave it, `--rb-days`) and scroll sideways in their frame below that, as on a Monday at 768 px, where nothing folds;
  drawn as cards they keep none. On a phone one day at a time, seven day buttons each with that day's worst mark
  (`prog_wk_day`). Wave 22: on a phone the "This week:" chips fold into one "Filters (N on)" pop-over
  (`_week_chips(folded=True)`) and the needs strip into one line, "✕ 2 need an instructor · Show" (`prog_need_fold`);
  the ski Day's short strip folds under "Short today · …" (`ski_short_label`), and the attention strip leaves
  Program schedules there. A closed day says "Closed: Christmas Day" under its head in grey hatching
  (`programs.closed_heads`, `CLOSED_CSS`; `rules.closed_days`); its bookings still show. Interns and horses with
  nothing all week fold under "6 more interns with nothing this week · Show" (`fold_empty`). An intern over the
  weekly limit is a navy clock, "42 h of 40" (`hours_total`), never ⚠︎. Boards name bookings in words
  (`ui.title_words`; EAL reads "Equine Assisted Learning"); eqsync's "Partly ready" is "!". The board is one
  `rb_hold_prog_board` box. Tests:
  `tests/test_programs_board.py`, `tests/test_programs_people.py`, `tests/test_week_boards.py`,
  `tests/test_lodge_board_width.py`, `tests/test_boards_w22.py`.
- **Ski section and TV board**: `view_ski` in `views/programs.py` has Audit, Day, Week, Season, Volunteer
  shifts, CE trainings, Calendar and Lesson coverage (short names: one row at 1366 px beside the menu). It opens every
  role on Day, the volunteer team on Volunteer shifts (`programs.ski_first_tab`); `?tab=` still wins. Audit and
  Lesson coverage (`views/ski_audit.py`, each drawn only while open) are a program manager's and Leadership's
  (`programs._MANAGER_TABS`, `_manages`); Calendar is every planning role's, drawn only once the team's Outlook
  calendar is connected (`programs.ski_calendar_connected`; until then `?tab=calendar` opens Day); a staff member gets
  Day to CE
  trainings, a volunteer the same without Volunteer shifts, and the Day tab's Short strip shows a volunteer its
  count of volunteer spots short as a chip, never the list (`programs._ski_short_strip`). The Audit: Today,
  Tomorrow, Next 14 days or Custom range; each source's "as of" and its own out-of-date line
  (`ski_audit.stale_line`, `C.SKI_AUDIT_STALE_HOURS`); "N of M lessons match in the next 14 days" (the days in words,
  `ski_audit.scope_words`, as its all-clear says them); a count per AUD label, Possible match
  and Can't check yet, each a filter whose count is its cards (`ski_audit.rows_for`, `count_for`); Find someone on
  AUD-08 and 09 (in the place of the person a must-rule holds against, `skicover.must_staff`) and 10 opens Fill this
  booking, on AUD-01 Open needs (`?cover=<booking_key>`); the old Salesforce match is
  its Half-day totals; What changed since a `skiaudit.SINCE` choice, counted back from `skiaudit.clock`, its "today"
  and "yesterday" on Utah's clock (`ski_audit.words_now`). Lesson coverage lists the coverage sheet's open, pending
  and approved requests ("ⓘ Check" when asked fewer than the notice days ahead), never a reason.
  Volunteer shifts is one tab with a front or back of house choice (`ski_vol_area`); the addresses
  front-of-house, back-of-house and salesforce-match still open (`_OLD_TABS`, `_OLD_SKI_AREAS`); its shifts show as
  seats ("●●○ 2 of 3", `programs.seats`), most short first. Day: each lesson says its type in words, as Ski lessons
  does ("Private lesson · R.B.", "Group lesson · 3 participants": `programs.ski_label`, `skidays.lesson_label`), on the
  board and in its Need an instructor list; Who could cover and "ⓘ Two resorts today"
  (SKI-PREF-02) for roles that plan; the Short strip ("✕ N lessons need an instructor", "! N volunteer spots short", ⓘ
  for Salesforce bookings the sheet doesn't show), the board's "need an instructor" and AUD-10 all count
  `programs.ski_lessons` through skidays ("(1 with a draft)"); under each half day, for a role that plans and never at
  the Front desk, "4 instructors free · 2 on call" (`skicover.free_counts`, never a volunteer); above the board, "Need
  an instructor · <day>" lists each such lesson, soonest first, resort by name, with Find someone (Fill this booking)
  for roles that assign (`programs.ski_to_find`, `_ski_find_list`). On a phone, away from the desk, morning then
  afternoon cards, red first, and no TV board link. The Audit's chips put the words first and the label small after
  ("Booked in Salesforce, not on the ski sheet · AUD-01 · 6"); Lesson coverage
  has Find a sub on each open request's lessons (`ski_audit.sub_lessons`), never a reason. Week: cells in words
  (`programs.week_cell_words`: "2 lessons", "On call", "On shift", "Off"), a "✕ Need an
  instructor" row and mark-only cells (`_cell(marks_only=True)`) that wrap after their bar (`_pair`); managers get
  lessons per instructor (SKI-PREF-03, flagged only once the Rules tab's most is above 0). Season: managers get
  SKI-PREF-01 as initials. Volunteer shifts and CE sign-ups come in as counts through
  `roundup/sources/ski_extra.py` (names are dropped; a tab with no file says what's needed); the season sums are in
  `roundup/skiseason.py`. Tests: `tests/test_ski_audit_tab.py`, `tests/test_ski_board.py`.
  The TV boards are `roundup/tv.py` (what they show) and `views/tv.py` (drawing, clock, paging, refresh). On a TV
  use `?board=ski-tv` (Ski & Snowboard), `?board=tv` (every program) or `?board=tv&programs=equestrian,rec` (only
  some programs); "View as: Display (TV board)" shows every program. `app.py` sends them all there before the
  page menu (with sign-in on, only after `auth.board_refusal`, rule 6). `?board=ski-tv` is Ski & Snowboard only
  (`tv.ski_board`, `tv.ski_day`): the ski sheet's lessons (`skidays.lessons` on `snap.ski_rows` and the merged,
  published events), never the department's other bookings or a Salesforce offering, with no "Shifts to pick up"
  band and no volunteer count. Today's lessons with no instructor come first (`skidays.needs_instructor`), each with
  its section-level type and, offsite, its resort by name, "Deer Valley" (`Row.section`, `Row.resort`; `tv.PICTURE`
  is 5), the rest by start time, in a lineup: grouped by start and meeting place, a heading and a line each
  (`tv.lineup`, `tv.lineup_pages`, in sixteenths of a lesson row, `tv.ROW_UNITS`, `HEAD_UNITS`, `LINE_UNITS`: 12
  lessons a page at 1920 x 1080). On top, a red band "✕ Days that
  need an instructor": one line a day (`skidays.line_words`) over `skidays.posted_window` from Utah's today,
  counting lessons not over yet, the soonest `C.SKI_TV_RED_LINES`, then "+ N more days" under its heading, never past
  day 14. Under it, with `C.SKI_TV_WAITLIST_DAYS`, a quieter line of lessons requested (`tv.waitlist_days`: waitlisted
  counts on Salesforce's ski lesson offerings not over yet; offerings, not people), the soonest
  `C.SKI_TV_WAITLIST_SHOWN` days, after "Lessons requested (waitlist):" (`tv.WAIT_LABEL`). A band weighs max(1,
  ceil(lines × `C.SKI_TV_BAND_LINE_ROWS`)) lesson rows (`tv.band_rows`; `tv.band_units` sixteenths on the lineup; a
  line longer than `tv.DAY_CHARS` counts as two), and a page keeps `C.SKI_TV_MIN_ROWS` lesson rows (`tv.ski_bands`:
  the waitlist line goes first, then the red band shortens). With `C.SKI_TV_ROLLOVER` on, after `C.SKI_TV_ROLLOVER_AT`
  it shows the next day with lessons. Salesforce ski lessons booked with no lesson on the sheet are logged
  (`views/tv.note_unmatched`: counts by campaign title, once per change), never shown. On `?board=tv` each booking
  shows once (`tv.one_each`, which is `twins.fold`), and "Shifts to pick up" carries what a hidden Salesforce twin
  still needs. Only horses on the roster are named as horses (`tv.horse_names`). The every-program band also lists
  the ski team's front- and back-of-house shifts still short (`tv.ski_shifts`: the rows Open needs' Volunteers tab
  lists, one each), counted ("Needs 2 volunteers", "Tomorrow morning"), never named, when Ski & Snowboard is shown;
  volunteer needs read "Needs N volunteers" everywhere on the wall. An address whose `programs=` names none Roundup
  knows shows every program and says so under the title (`views/tv.SCOPE_NOTE`). With real data, a day past where
  Roundup's copy stops says it "isn't loaded yet". The footer counts trainings apart from lessons. `?board=tv`'s
  band says whom to ask (`views/tv.how_to_help`: the volunteer team for volunteer spots, a program manager for an instructor
  or staff); only with a shift offered in Roundup on it does it say to pick it up on Home and show Home's
  short address: `TV_HOME_ADDRESS` (env `ROUNDUP_TV_HOME_ADDRESS`), else the board's own address (with
  sample data or sign-in on only), never this computer's. Settings `TV_*` and `SKI_TV_*` in `config.py`. Only
  instructor names and rider initials may appear on it, and check-in never shows on either TV board (owner, Dec 23,
  2026). Tests: `tests/test_tv.py`, `tests/test_ski_tv.py`.
- **Ski lessons** (`views/ski_instructor.py`, `/ski-instructor`; `?view=ski-instructor` switches there after
  `ui.context`, never in the `?board=` block, and `&me=` goes along in sample mode with sign-in off only):
  read-only, phone first. It is in Staff member's Today after Programs, under More pages for the other roles, and
  closed to volunteers (`ui.MENU_HIDE`). From the top: Your next lesson (`next_lesson`: the viewer's soonest lesson
  in the posted window not over yet, on Utah's clock; "No lessons for you in the next 14 days."); the days that need
  an instructor (`skidays.day_lines` / `line_words` over `posted_window`, the TV board's lines; a planner's say "(N
  with a draft)"), each a button that opens that day (`rb_skii_day_<iso>`); Shifts to pick up
  (`skicover.open_requests`: day, half, resort, section; no name, reason or button; the lesson coverage sheet's
  link when `C.SHEET_LINKS['ski_coverage']` is set); then one day for everyone, held inside the posted window
  (`shown_day`: a `?day=` past it shows day 14), or My days, which it opens on for someone with lessons there
  (`mine_first`), its lessons grouped by start and place ("9:00 AM · Canyons · 2 lessons"). A card says the type in
  words (`skidays.type_words`: Private lesson, Group lesson · 3 participants, Equipment lesson), never the viewer's own
  name ("Also teaching: …"); for a role that assigns, a lesson still to come that needs an instructor ends with Find
  someone, a link to the ski Day board. Everything under the source line is one `rb_hold_skii` box. Someone on time
  off over their own lessons reads it first, "You're on time off 12:00 PM–3:30 PM: your program manager will find
  cover for your 1:00 PM lesson." (`own_time_off`, never a reason), and those cards are greyed, with a solid grey
  edge. A card gives time, section-level type, "Offsite at Deer Valley" when offsite (`words.offsite`), instructor
  names and participant initials; never a discipline, a support need, an appointment number or a volunteer's name;
  time off is counted, never named; it opens no Details (Details would show notes and volunteers). Nothing on it writes. With real data it shows one line until `C.SKI_INSTRUCTOR_VIEW_REAL` (env
  `ROUNDUP_SKI_INSTRUCTOR_VIEW`) is on. Tests: `tests/test_ski_instructor.py`.
- **Front-desk check-in** (owner, Dec 23, 2026; `roundup/checkin.py`, pure; `views/checkin_view.py`; store table
  `check_ins`, `Roundup_Check_In__c`, right `check_in`): one ski day view, in `programs.ski_day_board`, so the ski Day
  tab, the ski program manager's Home picture and a ski staff member's Front desk (`views/front_desk.py`, the "My day
  | Front desk" switch under Home's toolbar) are one board. Who: Leadership, a program manager with Ski & Snowboard in
  My programs (or none picked), and a staff member whose staff-list department is Ski & Snowboard and who isn't a
  volunteer (`checkin.may_check_in`, `checkin.own_department`; the store checks it too); everyone else sees the board
  as before. Today only, on Utah's clock: "Check in" under an instructor's name or a participant's initials
  (`checkin.slots`) reads "✓ Here 9:02 AM", and a second tap or Undo takes it back, no confirm box; a double tap or
  two desks keep the first time (`Store.check_in` answers `CHECK_IN_SAME`). Taps go through one click component
  (`rb_checkin_clicks`); the bar counts "Instructors here 6 of 9 · Participants here 11 of 14", "Only who isn't here
  yet" moves no row under the finger until the next refresh, and after a lesson's start an unmarked person reads
  "10 min past start" in grey (Home's board says a lesson over once, on its bar). A fragment reads the other desks' taps every `C.CHECKIN_REFRESH_SECONDS` (30, TO
  CONFIRM; `checkin_view.no_timer` while the Day tab is closed). Stored: day, program, lesson key
  (`checkin.lesson_keys`), kind, slot (a staff id or a place, never initials), in or out, time, role, by_admin; no
  name, note or reason; one audit line naming nobody; kept `C.CHECKIN_KEEP_DAYS` (2, TO CONFIRM), then deleted
  (`Store.prune_check_ins`). No `Store.version()` bump, not in the fingerprint, `Store.last_change` or Your changes
  (`store.QUIET_TABLES`); never on the TV boards, in exports, the ski sheet or Salesforce, and the sample plants
  none. A desk highlight on the sheet is never a check-in: `C.SKI_DESK_FILLS` (TO CONFIRM) read as no fill
  (`sources/ski.fill_of`). Instructors checking themselves and their own participants in isn't built yet (a later
  wave). Tests: `tests/test_checkin.py`, `tests/test_checkin_store.py`, `tests/test_checkin_board.py`,
  `tests/test_front_desk.py`.
- **Roundup's own store and plans**: `roundup/store.py` (SQLite tables shaped like future Salesforce
  objects; `RIGHTS` says which "View as" role may change what, and every write checks it and lands in
  `audit_log`, whose `by_admin` column marks an admin's change; since Dec 21, 2026 Leadership may do what a
  program manager may, for every program, except make import files, set instructor levels or ask for
  availability; Wave 12 added the tables `offer_asks`, right `sign_off`, the volunteer team's, and
  `privacy_settings`, right `privacy`: Offered shifts and Privacy settings, below; Wave 14 `check_ins` and right
  `check_in`, Front-desk check-in above; Wave 16 a `reason` column on `overrides` (`Reason__c`), one of
  `store.FINE_REASONS`, Fine as booked's three, while `REVIEW_REASONS` keeps the older ones that saved reviews may
  hold; Wave 17 `audit_log` columns `by_key`, `batch` and `event_id`, below; Wave 20 right `places`, Lodge &
  operations', owner question 7's default: `Store.move_place` moves a booking to another room or vehicle
  (`store.PLACE_KINDS`), published at once for Lodge & operations and Leadership, a draft for a program manager, and
  Undo takes back a room or vehicle move of its own). An Undo removes only the row it saved
  (`store.saved_row` / `same_row`,
  `Store.remove(expect=)`), else says "Nothing left to undo: it was changed or taken back since." and its done line
  loses Undo (`assign.still_saved`, `assign.forget_undone`); ids are never given again (AUTOINCREMENT; an older file
  is rebuilt when it opens, `Store._never_reuse_ids`). `Store.change_booking` saves
  Change this booking (below) in one transaction, every row in the audit log, all drafts or all published; its
  kinds are `store.CHANGE_KINDS` (`<kind>_off` takes someone or something off, `volunteers_needed`), and Roundup
  never marks a booking cancelled or confirmed. **Undo any change** (Wave 17): `audit_log` keeps `by_key` (a one-way
  tag, never a name), `batch` (one id per click, `Store.batch()`) and `event_id`. `Store.undo(role, audit_id)` and
  `Store.undo_batch(role, batch)` take back what the store recorded (an assignment or part of Change this booking only
  as saved, a published draft back to a draft; a can't make it said for someone; time off a planner added; an offer, a
  hand up, an ask to the volunteer team; an approved availability answer, Wave 22: `availability_responses` keeps
  `undo_restore`, `Undo_Restore__c`, what an approval ended or replaced, and `Store._unapprove` puts it back), by
  whoever made it (`store.ONLY_THEIRS` otherwise; `STARTED` once the booking
  has started), each in one transaction and its own audit batch (`store.UNDONE`); an Undo takes back its click's whole
  batch, and each log line it writes names what it undid on its own row (`undo_batch(each=)`). `roundup/changes.py`
  (pure: `mine`, `everyone`, `history`, `may_undo`, `lines`, one line per click, a draft and its publish once) feeds
  `views/changes_view.py` (Your changes: Today or This week, See it, Undo where it works; Leadership also gets
  Everyone's, with no Undo). Check-ins are in none of them. "Yours" is the signed-in person on Azure, and this role's
  changes in My programs with sign-in off (docs/DECISIONS.md). Tests: `tests/test_changes_undo.py`. A store file from
  an older
  Roundup gets the new tables and columns when it opens (two workers at once are
  fine), its reviews' fingerprints moved into their column. `ui.open_store()` gives real mode the
  one file in `data/raw/` and sample mode a copy of `data/sample/store_seed.json` (built by
  `roundup/sample_store.py`; regenerate it with `sample_data`), one shared by every visitor when
  `DEMO_STORE = "shared"`, which starts over each night and whenever
  Roundup is updated. The sidebar's "Sample data" box says so; its "Start the sample data over" clears
  everyone's changes and asks for the code in the Streamlit secret `ROUNDUP_DEMO_RESET_CODE` (or the
  environment variable of that name; `ui.demo_reset_code`). With no code set it isn't shown; a wrong code
  changes nothing. The owner sets the secret on Streamlit Community Cloud next to `DATA_MODE`.
  `Store.reading()` reads several things as one picture (the store's lock and one SQLite read transaction, so
  it holds across workers too): keep the block to reads of the store, since every writer waits for it. The
  merged schedule is kept under `ui.plans_key` (the fingerprint, drafts in or not); a page's own key
  (`Context.plans_key`) is read before its plans, never after. Pages that
  save a decision there say everyone sees it and how long it lasts (`assign.mode_note`,
  `conflicts._shared`), never with the word "demo". `roundup/planning.py` lays assignments and
  duties over the events (drafts tagged `draft`, seen only by roles that can publish: program managers and,
  since Dec 21, 2026, Leadership, whose Home and Conflicts so count a draft's conflicts too), works out weekly
  hours and time off, and `preview()`s what a new assignment would break. A published duty never goes
  back to draft: "Save as a draft" on one adds a draft change beside it (a "staff" assignment on
  `duty-<id>` with `replaces`, `assign._duty_change`, seen by planners only, one at a time, named in the
  Duties tab's Status) and publishing it makes it the duty's own (`assign.fold_into_duties`, from
  `publish_drafts`). `rules.run_all_checks(...,
  plans=)` adds the availability and horse checks. Pages: `views/assignments.py` (Assignments; its planning parts,
  the Assign form, duties, availability and drafts, are `views/assign.py`) and `views/my_schedule.py` (My
  schedule). Assignments (Wave 17) is tabs found by label (`asg_tabs`): "Drafts (N)" first when a role that publishes
  has drafts that count (`avail.waiting_for`: My programs, from today on), then Your changes (`changes_view.render(ctx,
  key="asg")`), Duties (This week / Next week; Change, Remove asked once, Details; the Add a duty form opens on the
  program's usual kind, `assign.DUTY_KIND_FOR`); `?tab=horses` opens Equestrian's Horses on Program schedules
  (`assignments.HORSES_ADDRESS`). Drafts opens on a check line ("3 drafts in Recreation · 2 clear · 1 breaks a rule"),
  "Publish the 2 that are clear" and "Review the 1 with a conflict"; another program's drafts are read-only for a
  program manager, publishable for Leadership; after a Publish, one line with Undo (each row back to a draft while
  still as published). Needs someone is Open needs' now: `?tab=needs` and `?ids=` on /assign open Open needs. A
  `?tab=` is followed once, then leaves the address. Time off never has a reason, anywhere; it runs From one day To
  another (at most `assign.TIME_OFF_DAYS`, 31), one `availability_exceptions` row per day, each approved on its own,
  and before the button `assign.cover_html` names the bookings the person is on then (`booked_in`); a request says
  "On: …" (`assign.on_lines`), and after Approve "Find cover: <title>" opens Open needs on it (`?offer=`).
  **Changed in Roundup**: a published plan tags its booking `changed:<id>` (a move also `moved-from:`), and for
  `C.CHANGED_MARK_DAYS` (7, TO CONFIRM) it says "✎ Changed in Roundup" (`ui.CHANGED_MARK`, `theme.CHANGED`: navy,
  never orange; a draft stays dotted, "✎ Draft") on Calendar cards and their hover text, Home's timeline, My
  schedule and program board cells. A line saying a change was made links to where it shows (`ui.where_it_shows`,
  through `assign.note(shows=)`); it and its Undo stay until the next save there or the pop-up closes
  (`assign.forget_said`). Details' Planned in Roundup lines have Undo (`ui.plan_block`), and its Notes say whom a
  swap replaced and a moved booking's old time (`people.shown_notes(plans=)`). Your changes (`changes_view`, above)
  lists your changes today or this week, newest first, one line per click, each opening Details, Undo where it works;
  Publish the N drafts saves each draft with its own words (`assign.each_said`). Changed since you looked
  (`views/changed.py`) reads the same
  log through `changes.everyone`: every role's, never an Undo. `changes.lines` and `changes.history` name each saved
  summary's bookings as Home does (`changes.named_summary`); the store keeps what it saved. The Assign form offers only
  the kinds a booking uses (`assign.kinds_for`: a ski lesson a person, never a horse, room or vehicle), and the Drafts
  check line says whom they are for. The seed's answers and published plans are dated
  `sample_store.said_on`, before the clock. Tests: `tests/test_store.py`, `tests/test_needs_scope.py`,
  `tests/test_store_rights.py`, `tests/test_changes_marked.py`, `tests/test_your_changes.py`.
- **My schedule** (`views/my_schedule.py`): "Hours, week of ..." is Monday to Sunday of the shown day's week,
  spots a volunteer picked up in Roundup included (`week_hours`); Confirm all (`answer.confirm_all`, key
  `my-all`) when two or more bookings on the page still show Confirm (`unanswered`); each day says "Usually
  available 9:00 AM–5:00 PM" (`usually`, from `planning.hours_on`); a booking during time off asked for or
  approved (`time_off_spans`, `away_from`) says a program manager will find cover in place of Confirm and
  Can't make it. A planner's picker starts empty ("Pick a person", title "Someone's schedule"), My programs
  first (`pool`); Find fills it in (`my_person`). My availability's picker does the same. The side column's
  Weekly hours and Time off are lists that wrap (`ui._kv`, `off_words`), never canvas tables, and on a phone or
  with extra-large text the column goes under the days. "Show" picks a day, its week or two weeks (`SPANS`), and
  the arrows step by it. A link opens someone's schedule for a role that plans, `/my?person=<staff id>&day=&span=
  day|week`: the address follows the page (a staff id, never a name) and only a new address counts; a staff member
  or volunteer always sees their own. Someone's schedule (a role that plans, in its People menu; Someone's
  availability left the menu, `ui.PLANNER_LEAVE_OUT`, and its `?person=` opens here, `my_availability.to_their_schedule`):
  each choice "Sky L. · Instructor · Recreation" (`option_labels`); two tabs, Schedule and Availability
  (`?tab=availability`, `my_availability.person_view`); Schedule draws each day as Home's Team day does, the week's
  hours in words (`week_words`) and the answers counted (`counts_words`: "✓ 4 confirmed · ? 3 not confirmed yet"), a
  row per booking with Confirm for them, Can't make it, Mark Sky L. out and Find cover; days gone by fold
  (`earlier_days`). Wave 22: no tiles: one line, the week's hours in words ("35¾ of 41 hours this week · 5 days
  working"); the dates on the title row (`title_words`; a phone drops the weekdays); each row in words (`own_title`:
  "Supervisor, morning and afternoon", "Time off"); a booking with a conflict says "⚠︎ Conflict: …" under its row
  (`hits_by_booking`); a closed day reads "Closed: Christmas Day" (`rules.closed_days`), Someone's schedule too; "Add
  these to my calendar" first in the side column on a computer, under the days on a phone. Pickers never guess
  (`pick_person`): a name typed and Enter lists who matches, each a button, and opens nobody; on a phone or with
  larger text the choices are names alone (`narrow_labels`). Tests: `tests/test_my_schedule.py`,
  `tests/test_someones_schedule.py`, `tests/test_mine_w22.py`.
- **Their day, everyone that day** (`roundup/assistant.py`, pure; `views/day_panel.py`): one row per staff member
  for a day (`day_rows`), never a volunteer (counted only): their bookings, usual hours, time off as "Time off"
  (never its words or a reason), what they said they can't make, and whether a proposed time clashes by the
  double-booking rule (`clashing`; the booking itself, its twin and an optional gathering never do);
  `week_line` says "32 of 41 hours this week · days off Sat, Sun" from the numbers My schedule and Staff & hours
  show (My schedule's `week_hours` is `assistant.week_hours`). `day_panel.person_panel` and `team_panel` draw
  them as HTML grids of 15-minute columns that fill their box at any width (the hours thin out as it narrows, to
  none in a box too narrow for one, `day_panel.FIRST_ONLY`),
  the proposed time dotted, each booking opening Details, for a role that plans only (`team_panel` takes `ids=`,
  exactly those people in that order, and `volunteers=`, counted). Home's Team day is `views/team_day.py`
  (`draw(ctx, day, program=, people=, volunteers=, lessons=, off=, only=, pins=, key=, needs=, seats=, fix_buttons=)`
  on day_panel's grid): first the "Open" row, each lesson nobody teaches a red bar, then each shift short of staff
  and each horse need an orange one (nothing open, no row), then a lane per person, its head two lines
  (`team_day.lane_head`): the name, opening Someone's schedule (`team_day.person_token`; role and level in its hover
  text and spoken name); then one short line led by the week's hours bar, "36/40 h · 8–2:30" (`team_day.lane_hours_short`,
  `short_fact`: the shift, "On call", "Off 1–5" or "Time off"; hours in quarters, never a decimal, a navy clock over
  the limit; a head column of at least 10rem), so a lane is about 56 px; its full words ("36 of 40 hours this week · On
  shift 8:00 AM–2:30 PM · nothing assigned: open", `hours_words`, `fact`, "in the week of Mon Dec 28" outside Utah's
  this week) are its hover text and what a screen reader hears. Their shift is a pale band, on call a dashed
  one, part-day time off a grey "Time off" block (never why); each bar holds the longest of its words that fits (CSS
  container queries, `team_day.STEP_CSS`), never its mark alone (`team_day.word_steps`; a long title with no program
  in it lets its last words go, whole, down to two), and a problem's bar never drops its mark (`PROBLEM_MARKS`: its
  short steps are "⚠︎ Conflict" and "⚠︎ Weekly", never the bare title), and a bar too narrow for any
  names itself just after its end where the room holds it (`team_day.after_html`, `room_end`), every word in its
  title and aria-label; a navy now line on today; numbered pins (`pins=`, Needs you today's numbers); `only=` dims
  the rest. Home passes `fix_buttons=False`:
  the Open row's bars are pictures, their fixes in Needs you today, and no key line sits under the grid (the marks
  are in Help). Past `team_day.ROWS_SHOWN` (10) people, people with a problem first, the rest fold under "N more
  working today · Show" ("that day" on another day, as the seats line under it) (nothing scrolls inside the page).
  Volunteers as seats or counted, and "N on time off", under it. The Calendar's time grid fits its
  hours with the same `assistant.fit_hours`. Tests: `tests/test_assistant.py`, `tests/test_day_panel.py`,
  `tests/test_team_day.py`.
- **Planning depth**: banners (an all-day entry of 3+ days on the camps or intern calendars, e.g.
  "Winter Internship Week 2", is `event_type="banner"`: a container shown above the day, never on a
  timeline); the Big Picture plan (`roundup/sources/bigpicture.py`, imported with
  `.\.venv\Scripts\python.exe -m roundup.import_schedule bigpicture "<xlsx>"`, keeps group names, days,
  head counts and room counts only) compared in `roundup/groupsplan.py`; Equestrian lessons against
  GoMeddo with readiness in words and an icon (`eqsync.compare_gomeddo`, `eqsync.READINESS`); shared
  equipment (`rules.pool_use`, Vehicles & rooms); instructor levels (store table `staff_levels`,
  `planning.levels`, `ctx.levels`); which room or vehicle fits a booking, in one order everywhere (`roundup/places.py`,
  pure: `rank_rooms`, the rooms the program used most, then its own location, never a lodge room but for a stay or a
  room only meetings use, `meetings_only`; `rank_vehicles`, the same kind, then seats, never a trailer alone; seats by
  kind from `C.VEHICLE_SEATS`, TO CONFIRM; `free_sentence`), read by Vehicles & rooms, Fill this booking, the Assign
  form's pickers and Conflicts' fixes. Tests: `tests/test_groups.py`, `tests/test_vehicles_rooms.py`,
  `tests/test_rank.py`.
- **Import files (Prepare files page)**: `roundup/exports/` builds them and `views/prepare.py` shows the four
  steps (choose, preview, check, make). `common.py` holds the checks every file passes before it can be
  made: `stale_problems` (no source older than `EXPORT_MAX_AGE_HOURS`), `conflict_problems` (no row on an
  event with a conflict), `template_problems`; plus `manifest()` (SHA-256, sources, `expires_at`) and
  `save()` (real mode only, into `data/raw/exports/`). `hoc.py` fills the volunteer team's HandsOn Connect
  template (real one: `data_private/salesforce/hoc_import_template.csv`, never committed; sample:
  `data/sample/hoc_import_template.csv`); it's a draft-only pilot and never imports sign-ups. `gomeddo.py`
  never writes the four `B25__` date and time fields GoMeddo sets itself. `change_requests.py` follows the
  proposed `Roundup_Change_Request__c` object; reasons come from a pick list and staff swaps carry
  initials. Each role gets tabs only for the files it makes (`prepare.tabs_for`, `prepare.FILES`), then Files
  made; the rest are named under a closed "Files other teams make" with who makes each (`prepare.makers`, from
  `store.RIGHTS`); each role opens on its own file (`prepare.first_tab`; `?tab=` wins, `TAB_ADDRESS`). The preview
  reads like a schedule (`prepare.preview_frame`: the lesson's name, the day and time in words, what the file says,
  record numbers last; `fit_rem`, `ui.table_html`); the file and its SHA-256 never change. The check is a review,
  "Ready 22 · Needs a look 3" (`common.review_counts`), one line per problem with its day and who decides, and "Leave
  Dec 29 out" (`hoc.build(leave_out=)`, the manifest's `left_out`; Put it back undoes it); once made, one line says
  what was made and what's next (`prepare.made_line`). A program manager sees and sends only My programs' change
  requests (`prepare.in_my_programs`). Tests: `tests/test_prepare_review.py`. GoMeddo's season starts with no resource
  picked. "Check again and make the file" is a callback (`_want_file`): a second click with the same token (SHA-256 +
  `Store.version()`) makes nothing. A change request is "Proposed" (Waiting to go) until a file carries it
  (`change_requests.TO_SEND`); making the file marks it "Requested", listed under "Sent, waiting on
  Salesforce's admin" with Done in Salesforce, Turned down and Send again (`prepare.MARKS`). A file refused for
  old data says to ask the Roundup administrator (`common.ASK_REFRESH`), never a command. Roundup never applies
  a change, and no file holds a volunteer's name, a contact or a rider's full name. Prepare files has no
  pretend clock: `check_clock` is Utah's clock in both modes. Tests:
  `tests/test_exports.py` (a file refused for old data too), `tests/test_change_requests_flow.py`.
- **About the data** (`views/health.py`) speaks plainly to every role: setting names, files, folders and
  commands sit only in its closed "For the Roundup administrator" box (`health._for_admin`), drawn for the
  roles that plan and an admin, never a staff member or volunteer; the moved sample reads "data/sample, its two
  weeks repeated to follow today" (`health.folder_html`); the catalog's TO CONFIRM reads "To confirm"
  (`health._status_words`), as on Conflicts. Its rules table puts a rule's name before its label ("Booked in
  Salesforce, not on the ski sheet · AUD-01"), the viewer's own rules first with "Other rules (N)" (`health.own_rules`);
  the window reads in plain dates (`window_words`), empty columns are dropped (`filled_columns`) and a source it
  couldn't read has its own look (`source_line`); the
  administrator's box lists the ski files with their import kinds, snapshots/, the `[[ski_checkoff]]` tables and
  the ski switches, each on or off (`ROUNDUP_MATCH_KEY` only as set or not set). Tests: `tests/test_words.py`,
  `tests/test_catalog.py`.
- **Pages**: `roundup/views/` (one file per page; tailored program views in `programs.py`); shared UI,
  branding, the shared day (`?day=`) and the event pop-up in `roundup/ui.py`. Every page is registered
  with `st.navigation(position="hidden")`; the menu is `ui.page_menu` in the sidebar: each role's own
  sections, grouped by task (`ui.MENUS`; `ui.MENU_GROUPS`: Today, Fix, Plan, People; short labels in
  `ui.MENU_LABELS`; a role that plans reads "Someone's schedule", `ui.PLANNER_LABELS` and `ui.menu_label`),
  then "More pages" (`ui.MENU_HIDE` leaves out what a role never needs). No link carries a count (Wave 23,
  docs/DECISIONS.md 82b; `app.make_pages` takes none): Leadership and program managers have Find, then Today (Home,
  Calendar, Programs), Fix (Conflicts, Open needs) and Plan (Assignments, Team availability, Staff & hours, Sales or
  Booking); Someone called out and Someone's schedule are under More pages. Such a page also stays closed to
  that role when opened by its address: app.py's `page_closed` shows its name, who it is for (the roles
  whose own menu has it) and Go to Home, after the header, and draws nothing of the page. It is a
  deny-list, so a new page is open to every role until `ui.MENU_HIDE` lists it or `app.NEEDS_RIGHT` names a
  right it needs (`tests/test_page_gate.py`).
  Details is one part (`views/details.py`, Wave 17: `details.draw`, through `ui.event_detail`), the same whichever
  page opens it: one status line (the need said once, Changed in Roundup, a conflict's `clash.headline`; never Ready
  beside a conflict); What to do for the roles that plan (the best fit with Other choices, a conflict's best
  ready-made fix with its buttons in words, the ski hook); the facts with their pencils (`edit.detail_rows`); Notes
  with only the lines not shown above; History in Roundup (`changes.history`: newest first, five then Show all, Undo
  where `changes.may_undo`, "A volunteer"); one row of buttons; for planners "Where this comes from" folded.
  Several bookings open `details.many`, each row leading with its day. Wave 22: the buttons are Details' footer
  (`details.footer`, `rb_dt_footer_`), sticky at the pop-up's bottom wider than a phone; a button per need and never a
  generic "Assign someone or something" (a lodge stay keeps Assign a room, `ui._booking_actions`); What to do asks the
  volunteer team in place (`details.volunteer_ask`) and the button row leaves its copy out
  (`details.volunteer_ask_in_todo`); the best fit waits under "Working out the best fit…". The Offer and Ask pop-ups
  keep their button in a sticky footer (`rb_offer_footer_`); Change this booking's done line sits above its footer on
  a phone or with extra-large text (`rb_edit_said`). A staff member or volunteer answers their own
  booking there (`answer.buttons`), gets what it still needs in plain lines (`ui.need_lines`) and only the hits they
  would see on Conflicts. For a role that plans, Details on a ski sheet lesson (`ui.status_panel`'s
  ski hook, `ski_cover.details`) states its must-rule problems ("⚠︎ Conflict:") and checks ("ⓘ Check:"), then,
  when it needs an instructor or a must-rule is broken, the best fit or a "How to fix:" line and Who could
  cover in place of Other choices. A broken must-rule also puts Conflict in its status line (Conflicts
  doesn't count the ski must-rules yet: none runs in `rules.run_all_checks`), and with a conflict Ready says
  only "An instructor is on it." Lodge & operations' attention strip counts only vehicles, rooms, shared
  equipment and lodge turnovers (`ui.LODGE_RULES`, `ui._lodge_strip`). Every decision button (Approve,
  Decline, Publish, Discard, Confirm, Pick it up, No thanks, Withdraw, Reopen, Decide later) is
  `ui.action_button`: one kind and icon per verb (`ui.ACTIONS`, `ui.ACTION_WORDS`; yes is primary, no is
  secondary and never red, taking back or leaving for later is quiet), and approval lists share
  `ui.decision_row`, so their buttons line up from list to list (`tests/test_actions.py`). On a
  phone the sidebar folds away and closes itself when a page is picked. Under the menu: "View as" (with Open Roundup on
  under it for Leadership and program managers, `ui.start_with_box`, rule 6), Accessibility & display and the data
  source. On a computer
  (`ui.CORNER_MIN_PX`, 1100 px, and wider) the header's words sit in the top bar's corner beside the clock
  (`ui.header`'s hidden `#rb-meta-src`, copied by `brand.bar_script`'s rbMeta into `brand.now_html`'s rb-meta-slot):
  Sample data, Data as of (its hover text the dates covered and where a source stops first, `ui.stops_early`), and
  Viewing as, cut with "…" past `ui.CORNER_PX` (`ui.corner_cut`, its words in its title and aria-label). Narrower and on
  a phone, one quiet line under the bar. The clock leaves its date out where the page's h1 names the day
  (`ui.DAY_IN_TITLE`, `ui.day_in_title()`). The footer is one line, NAC's name and `C.FOOTER_LINE` (`ui.footer`); that
  Roundup never changes another system is said in Home's Help and About the data (`help.NEVER_CHANGES_LINE`). The
  attention strip shows only for planning roles on `ui.STRIP_PAGES`. Roundup opens on today (owner, Dec 26, 2026), by Utah's
  clock: a fresh visit whose address has a day gone by opens today and says "You had Wed Dec 23 open." with a way
  back (`ui.had_day_line`, beside Home's and Program schedules' titles), a day to come opens, and inside a session
  (`ui.count_run`) any day opens; the address carries `day=` only for another day (`ui.keep_day_in_address`); a
  session that picked no day follows midnight (`ui.TODAY_KEY`), and so does a date range nobody changed
  (`ui._range_default`); real data opens on Utah's today even past its copy (`data.app_today`); the server's own
  clock is never used for today (`tests/test_today.py` scans for it). The Calendar's Work week on a weekend opens the
  next work week, and a week wider than its frame opens scrolled to today (`calendar_view.TODAY_IN_VIEW_JS`). Speed: Booking works out only its open tab (`st.tabs(key=, on_change="rerun")` and
  `tab.open`; Streamlit 1.59 or later), Altair is imported only inside chart code (`ui.day_timeline`), and
  `tests/time_pages.py` times Home in sample mode (the sample world unless `$env:ROUNDUP_SAMPLE_FOLLOWS_TODAY = "0"`).
- **Fill it in place** (`views/fill.py`): one pop-up over any page, titled "Fill this booking" (`fill.TITLE`;
  `assign._open_assign(event_id, kind, replaces, why, page=, pick=, hit=)`, session `_rb_assign`). `ui.show_details`
  is the one pop-up router (Change
  this booking, then Assign, then Details; never two in a run; a page's own pop-ups ask `ui.pop_up_open`). Rebuilt
  in Wave 16 (Fill this booking): one top line, the booking in words, its day and time, its need with its mark and
  why (`fixes.need_of`, `fill.needs_here`: time off is a swap, so "Scheduled on time off" settles with "No
  instructor"; a decline is an add; a room, vehicle or horse hit replaces the one in it; volunteers are a count
  only; a need only a check asks for reads "ⓘ Check", never "No instructor"); then the top three picks
  (`fixes.rank_people`, or free rooms, vehicles, horses; a ski sheet lesson's lists,
  never a pick that breaks a ski must-rule), the first that breaks no conflict marked "Best fit", each card with its
  name as first name and initial (the full name in its hover text), role and level ("Instructor · Level 3", "Intern ·
  assists"), state, an hours bar and what it settles and breaks; Pick shows "✓ Picked" and their day beside it
  (day_panel); "More people (N)", "Left out (N), and why" and "How we pick" (`fixes.ORDER_WORDS`) folded under
  them; a footer that stays on screen (`assign.save_buttons` and Cancel). After a save, until it closes, only one
  line and its links (no picks, no "Left out" and no empty-list warning):
  "✓ Filled · Emery P. takes Wren G.'s place", See it on the Calendar (that day, Day view), their week, Undo; a draft
  "✎ Draft saved"; a ski sheet lesson ends "Write it on the ski sheet too." (`fill.SKI_TAIL`); "Back to To do" only
  when To do opened it (`fill.open_fill(back="todo")`). Its "Settles" reads the booking with the pick as published
  (`fill._status_after`, `drafts=False`). Details' buttons
  are `ui._booking_actions`: one per need ("Find an instructor", "Find someone to take Pat E.'s place", "Find
  another room", "Find a horse"), never on time off, closures, banners, meetings, estimates or Roundup duties
  (`fill.fillable`). Who could cover and Someone called out open the same check under the name
  (`fill.confirm_under`, `fill.filled_block`). Lodge & operations (right `places` without `assignments`,
  `fill.places_only`) gets "Another room or vehicle" (`fill.MOVE_TITLE`) instead, only on a room or vehicle need: the
  picks in places' order, each "Move it to Van 03" (`fill.move_label`), saved at once (`Store.move_place`), then "✓
  Moved to Van 03 · See it · Undo". On a phone or with extra-large text (`fill.compact`) its footer is one row of
  short labels, Publish · Save draft · Cancel (`rb_fill_footc_`, icons hidden; the same keys and spoken names), about
  115 px at 375 px; the top line says "Sat Dec 19 · All day" or "Sat Dec 19 to Mon Dec 21" (`fill.when_words`); the
  picks wait under "Finding who could take it…". Tests: `tests/test_fill.py`, `tests/test_fill_one.py`,
  `tests/test_need_of.py`, `tests/test_vehicles_rooms.py`.
- **Change this booking** (`views/edit.py`, session `_rb_edit`): for a role that assigns, on a booking still to
  come that isn't time off, a closure, a banner, cancelled or an estimate (`edit.can_change`). Details' rows
  (`edit.detail_rows`) open their control in place: When (on the quarter hour), Where, Teaching, Vehicles,
  Horses or Equipment, Volunteers needed; what Salesforce owns is text, with a change request where there is
  one (`edit.fields_for`). Then what it fixes and would break (`planning.Trial`), Publish and Save as a draft,
  or only "Save as a draft anyway" when it breaks a conflict (`edit.save_choices`), and Cancel. "Change this
  booking" has every field beside the scheduling assistant (everyone on it on a quarter-hour grid; a click on
  its top row moves the time; up to three suggested times). Suggested times (Wave 17) are only times still to come
  that clear what it was opened to fix (`open_edit(why=, rule=)`, said on its top line, "⚠︎ Conflict: …" or "ⓘ Check:
  …", `edit.top_line`), keep everyone inside their usual hours, free and off time off, keep its room, vehicle or horse
  free, sit in its program's time blocks on a day it runs, and break nothing new (`edit.look_for_times` on
  `planning.Trial`; `edit.really_new`), each saying why ("Clears the 10:30 block · Ellis H. free · The Hub free");
  with none that day, "No time on Tue clears it. Try Wed Jan 6." Moving From moves To by the same amount
  (`edit.follow_to`), and To lists only later times. The footer (its done line, See it on the Calendar, Undo, then
  Publish · Save as a draft · Cancel) stays on screen. Conflicts' Move it passes the hit's headline and rule, and the
  Calendar's drag the conflict the card has (`calendar_view.drag_whys`). Assignments → Duties' Change opens it for a
  duty; the Calendar's drag opens it with the new time. Its Undo puts the pop-up's fields back as the booking now is
  (`edit.undo`). A list that picks people, rooms or days never offers "Select all" (`select_all=False`: here, My
  availability's days, Prepare files' Resources and Blackout days); Offer's "Who to ask" keeps it. Tests:
  `tests/test_edit.py`, `tests/test_edit_page.py`, `tests/test_cp2_rights_undo.py`.
- **Help on every page**: `roundup/help.py`. `HELP` holds each page's help (what it answers, two or three
  things to do, where the data comes from; a new page needs an entry, `tests/test_help.py` checks) and the
  color key, built from `readiness` and `config.STATUSES`. A page draws its h1 with Help beside it with
  `help.title(PAGE, name)` (a question as the title keeps the page's name for screen readers; `shown=` for
  other words on screen, "Pat Example's schedule"), or, in a toolbar row (Home, Calendar, Program schedules,
  Open needs), `help.title_row` and `help.title_beside`; the row never wraps, so Help stays beside a long
  title, which wraps between words and never inside one (`access.TITLE_ROWS`; a week's dates are joined,
  "14–18"), where its lines come out most even (`text-wrap: balance`), and never between what
  `help.title_words` joins (a day and its year, a first name and its initial, a "·" and the word before it;
  Program schedules writes its week as the Calendar does, `programs.week_span`). Where the row is too narrow
  for the title's longest word and Help's label (a phone, or large text with the side menu open), Help shows
  only its icon and still reads "Help"; a page's own title row
  (`access.PAGE_TITLE_ROW`) measures itself for this (a CSS container query) and makes its title smaller
  when narrower still. Every page but the TV board has exactly one h1 and one Help (`tests/test_pages.py`);
  a closed page (`app.page_closed`) has its h1 and no Help, which would describe a page the person can't use.
  `help.empty` is an empty list that says what is empty, for which dates and what to do; its `kind` is one of four
  (`help.YET`, nothing yet; `DATES`, pick other dates; `FILTERS`, clear the filters; `SOURCE`, a source Roundup
  couldn't read, with a warning icon), each with its own words when the page gives none (`help.EMPTY_TODO`). Ski
  lessons' help links the lesson coverage sheet when `C.SHEET_LINKS["ski_coverage"]` is set, else says to ask the
  program manager for it (`help.linked_steps`). app.py runs every
  page through `help.run_page(nav)`, which shows "This page couldn't load" instead of a broken page, and calls
  `help.quiet_errors_when_deployed()` right after st.set_page_config, so a deployed copy hides error
  details from its first run (never inside a test: the option is the whole process's). With sign-in on,
  a broken page shows no details, so `test_pages.errors` counts that message as an error too. Import it as
  `help as page_help`: a bare `help` hides Python's own.
- **Home**: `views/home.py`. `home.render` sends each role to its own Home (the bullets after this one): program
  managers and Leadership to `views/manager_home.py`, a staff member to `views/my_day.py`, a volunteer to
  `views/volunteer_day.py`, Lodge & operations to `views/lodge_home.py`, Group reservations to
  `views/groups_home.py`, the volunteer team to `home._team_frame`. Every Home has the staff Home's shape (Wave 23,
  docs/DECISIONS.md 79): the day, what needs you, this week; no tiles, no scoreboard, no rail of inboxes. home.py
  keeps the parts they share: the title row (`home._toolbar`: the one h1 naming the day, a calendar pop-over that
  picks any day, Help, ‹ Today › and an optional picker); the day's one box (`home.DAY_BOX`, an `rb_hold_` box that
  keeps its height while it is drawn again, `ui._theme_marker`); the day as a list (`home.day_list` on `ui.day_list`:
  time order, the program in words but never the one Home shows, "✎ Changed in Roundup" first on a booking a published
  plan changed, a "Now" row on today, no all-day rows: `all_day=False`); the conflicts pop-up (`home.CONFLICTS`, through a token that rides `ui.board_clicks`, never a rule key;
  it draws `conflicts.hit_pane`; one a click answered leaves its line, with Undo, Reopen or Withdraw,
  `home.answered_here`, and with none left the heading says "Nothing left to decide on Thu Dec 24" and Close ends
  it); Changed since you looked (`home.changed_fold` on `views/changed.py` and `roundup/seen.py`: Roundup's own
  changes to that Home's bookings since this browser last opened Home, every role's, newest first, each opening
  Details, a volunteer "A volunteer", a first visit from midnight, and a line when Roundup read the schedules again);
  and the day's counts (`home.day_tiles`, worked out without drawing them: the red count is only what an instructor
  teaches, `todo.TEACH_TYPES`; Lodge's count line and `home.next_day_tiles` read them). For the Homes that still draw
  them: To do (`home._todo_panel`; its all-clear carries the napping barn cat), Shifts you offered (`home._offered`),
  On duty (`home._rail_duty`, `home.duty_links`), a person's own rows (`home._my_items`) and the empty state
  (`home._nothing_booked`). Home names programs, not codes: "AR - Morning Group" reads "Archery · Morning Group", a
  van "Bus 05" (`ui.title_words` on `words.title`, `readiness.named_title`), and so does Details (owner, Dec 23,
  2026); the Calendar and the program boards keep the booking's own title for now. A bar on the day by program
  (`ui.day_timeline`) carries the Calendar's marks and looks (✕ filled red, ! an orange border, ⚠︎ a dashed outline,
  ?, ✓), its hover text leads with the status in words and names the program, and its label is the longest that fits
  inside it (`ui.label_steps`, `fit_expr`, `ui.LABEL_IN` and `LABEL_END`): everyone on it, fewer, who teaches, the
  named title, "✓ Archery 10:30", "✓ Archery", "Archery"; a bar with a problem says it in words first ("⚠︎ Conflict ·
  Archery 10:30", `ui.problem_words`), a counted block what it holds, then "N bookings". Never a code, never a mark
  alone and never cut with "…": a bar too narrow for words shows its color and outline, its words in its hover text.
  Needs you today's numbers are pins on their bars (`day_timeline(pins=)`, a navy disc; the label moves past it). The
  all-day items are one quiet line on top of the picture (`ui.banner_line` / `_allday_strip`: "Running this week:
  Winter Internship Week 2 · All day: 2 estimates, 1 hold", Show lists each). Nobody the title names is named again
  (`people.named_in`). What the marks mean is in Home's Help (`help.key_items`: ✕, !, ⚠︎, ?, ✓, hold, draft), never a
  key on the page. Tests: `tests/test_home_w23.py`, `tests/test_home_round2.py` (each role's first parts, in order, at 1366
  and 375 px), `tests/test_timeline_labels.py`, `tests/test_people.py`, `tests/test_names_marks.py`,
  `tests/test_changed_since.py`.
- **Home for program managers and Leadership** (`views/manager_home.py`, Wave 23): three parts, nothing under
  them. The title row (`home._toolbar`): the h1 names the program and the day ("Recreation today · Tuesday, December
  22"; its hidden name stays "Home"), a calendar pop-over picks any day, then Help, ‹ Today › and Showing (key
  `home_program`, no word beside it), one row on a computer: the title wraps between words first, its lines evened
  out (`home.TOOLBAR_CSS`). Showing is a plain select box as wide as the name picked (`showing_px`), of My programs
  (with none picked, and for Leadership, every program with lessons in the week shown, busiest first,
  `week_programs`) and Whole center, names only. Home opens on this visit's pick, else `?cal=`, else Program schedules'
  program for a program manager, else Start with (rule 6), else Whole center for Leadership (and a program manager
  with none picked) and the first of My programs for any other (`default_program`); a pick opens Program schedules on
  it too, and a `?cal=` naming no program this viewer can pick says so, with "Did you mean …?". On the left the day as
  one picture, in `home.DAY_BOX`: one program's Team day (`views/team_day.py` with `fix_buttons=False`, under Their
  day, everyone that day); Whole center the day by program (`views/center_home.py`: `ui.day_timeline`, a row per
  program, Needs you today's numbers as pins); on a phone or with extra-large text a list (`home.day_list`; Whole
  center's `center_home.day_list`: time order, a Now row, a quiet "✓ Ready", no all-day rows). Ski & Snowboard and
  Equestrian draw their board alone at the full width, Needs you today in two lines above it
  (`home_rail.needs_compact`) and This week under it: the ski Day board through `programs.ski_day_board(home=True)`
  (check-in's bar with one quiet "Updated 9:42 AM" on its row, `checkin_view.board(home=True)`, and once every lesson
  has ended "All lessons over" there, `checkin_view.ALL_OVER`, nothing under each name; on a phone instructors off all
  day fold under "2 instructors off today"; no Short today strip,
  Flex and offsite, Show picker, chips, Booked in Salesforce row or "How to read this board") and the Day sheet through
  `programs.eq_day_sheet(home=True)` (no GoMeddo line, caption or scroll box), each lesson Needs you today lists
  carrying its number (`pins=`, `programs.pin_of`). Needs you today's two lines: the first need, its Assign and "2 more
  · Show"; the Waiting row in its own cell at the right (on the first line when nothing needs you). Program schedules
  keeps both as they are. A day with nothing on the program says "No Recreation lessons on Sun Dec 27." and offers the next day with
  lessons (`_empty_day`; the boards' `board_empty`, `programs.eq_sheet_empty`). On the right (`views/home_rail.py`,
  one `home_rail.RAIL_BOX`): Needs you today (N) (`home_rail.needs_today` on `roundup/fixfirst.py`: the day's problems
  that are this role's to fix, nothing that has ended, each booking once, numbered as their pins on the picture; for
  Leadership also the decisions only it makes that are due, `lead_due`), at most `home_rail.SHOWN` (3) rows, each
  with its one fix in place (the best fit with role, level, an hours bar and each check it breaks on a line of its
  own, `home_rail.check_words`, then Assign and publish and Save as a draft, settled in place; Other options opens
  Fill this booking; a conflict's one Decide, which opens Home's Conflicts pop-up, its mark's word and when under
  it, "Conflict · due by 1:00 PM today", `home_rail.due_words`; Ask the volunteer team), then "N more on Open needs" (or on Conflicts), then "Waiting for
  your yes: 1 time off · 2 drafts" (`home_rail.waiting_short`) with one Review; This week (`home_wk_0` to
  `home_wk_6`, `week_rows`: seven short rows, each day its worst of no instructor, need people and conflicts in words,
  "Tue 29 · ✕ 3 need an instructor", "Wed 30 · ⚠︎ 1 conflict", the conflicts the ones Needs you today lists on that
  day, `week_conflicts`: yours to decide, not ended, Leadership's own decisions on the day they're due; never the ski
  team's shifts; a day whose picture still marks a problem the counts leave out never reads "✓ All ready" but
  "nothing left to fix" (all ended) or "nothing for you to fix" (another team's), `picture_marks`; the day shown in
  navy);
  then "Changed since you looked (N)", folded, only when something changed. With large text on a computer: the day,
  Needs you today, This week, one under another; on a phone: the title row, Needs you today, the day, This week. What
  each mark means is in Help, never a key on the page. Gone in Wave 23 (docs/DECISIONS.md 79): the scoreboard, the
  chips, Show the day as and Time blocks, To approve's rows, Only Leadership decides, All of To do, Shifts you
  offered, Who's working, the links under the day and Next 14 days. Tests: `tests/test_home_w23.py`,
  `tests/test_home_research.py`, `tests/test_manager_home.py`, `tests/test_manager_boards.py`,
  `tests/test_home_rail.py`, `tests/test_fix_first.py`, `tests/test_center_home.py`, `tests/test_home_align.py`,
  `tests/test_counts_nothing_to_open.py`.
- **A staff member's Home** (`views/my_day.py`, its day's rows in `roundup/myday.py`, pure), their working day: on a
  computer Today, who else is working and Coming up on the left, Now and next, Changed for you, This week, Could you
  take one? and To do on the right; on a phone one column, Now and next first. Now and next (`my_day.now_and_next`,
  pure; on today while one of their bookings isn't over: "Now, until …", "Free until …", "Next, …", "Nothing more
  today."; with them, staff by first name and initial and volunteers counted, or only a count with the program's
  `shift_partners` setting off). Staff confirm the day (owner, Dec 23, 2026): "Confirm the day" (`answer.confirm_day`,
  `my_day.DAY_KEY`) is one button for the day's waiting bookings, on the Now and next card or under Today's heading,
  one write and one done line ("Confirmed Wed Dec 16: your shift and 2 lessons", `counts.day_groups` /
  `day_words`); each booking keeps only Can't make it. Today: their shift, each booking, the free gaps, a navy now
  line; a booking on their own time off asks nothing and says `my_day.TIME_OFF_LINE`. Hours are words ("7¾ hours",
  `myday.hours_spoken`), never a decimal. This week: a button a day (`my_wk_0` to `my_wk_6`) with its
  hours, the week's total and Confirm all. Could you take one?: the shifts offered to them, then up to 3 open needs
  in their program in the next 7 days they're free for, with "I can take this". To do: at most 2 rows of what the
  page doesn't already show (`my_day.todo_rest`: never a Confirm or an offer the page shows). Under the day: "Working in <department> today" (`assistant.working`, never a volunteer
  or anyone on time off; counted with `coworkers` off), "Manager on duty", and for Equestrian staff only the session
  sheet's "Equestrian manager on duty". A Ski & Snowboard staff member gets "My day | Front desk" right under the
  toolbar (`front_desk.offered`, the same people `checkin.own_department` lets check in): Front desk is the whole
  day's ski board with check-in (Front-desk check-in, above), remembered per browser (rule 6). Tests:
  `tests/test_my_day.py`, `tests/test_personal_home.py`, `tests/test_front_desk.py`, `tests/test_home_align_roles.py`.
- **A volunteer's Home** (`views/volunteer_day.py`): Your next shift first (today's while one isn't over; a card:
  "Who's leading it: …", "You're one of 3 volunteers", counted, Confirmed or "? Not confirmed yet", Confirm and Can't
  make it while it waits, Add to my calendar: that one shift as a calendar file, no notes and nobody's name;
  Details), then Spots that need you right under it (the open offers made to them, which only the volunteer team
  makes; "! Urgent", Pick it up and No thanks in `home_spots_list`); on the run an answer is given under the spots,
  the card stays where it was (`volunteer_day.CARD_FIRST`, `_answered_here`: nothing moves under a click). Then To do
  without the spots, Your shifts (two weeks, Confirm all; never another volunteer's name from a booking's notes, even
  with volunteer names on: `home._my_items(names=False)`, `volunteer_day.own_eyes`) and whom to ask. With no offers,
  "The volunteer team offers spots here when they need you." (`volunteer_day.TEAM_OFFERS`). Checking yourself in
  isn't built yet, and nothing sends (owner answers 2 and 5). Tests: `tests/test_my_day.py`,
  `tests/test_personal_home.py`.
- **Lodge & operations' and Group reservations' Homes**: `views/lodge_home.py` opens on one count line (room
  bookings, lodge stays, vehicle trips, conflicts, each opening what it counts), then the resource day
  (`roundup/resday.py`, pure: each room, lodge room and vehicle with something that day a lane, problems first, its
  line "⚠︎ Double-booked 1:30–2:00 PM", "Arrives 3:00 PM · 2 nights", "Out 9:00 AM–1:00 PM", "Closed: <reason>"
  (`resday.closed_words`, hatched); bars on day_panel's grid, a dashed box over a double-booked overlap, a navy now
  line; at most `lodge_home.LANES_SHOWN` (10) lanes, double-booked ones never folded, the rest under "N more rooms
  and vehicles in use, M with a problem · Show"; a list on a phone), the rooms and
  vehicles free all day on one line, beside a rail of Needs you today (`home_rail.fix_first`, which is
  `needs_today` since Wave 23; `fixfirst.LODGE`: the lodge rules' hits, numbered, each number a pin on its bar), This
  week, Tomorrow and On duty; then To do (open: its work list), Shifts you
  offered and a week strip (`home_lwk_0` to 6). `views/groups_home.py` opens on "Groups today: 5 groups · 3 holds to
  follow up", then a table of the day's groups (head count, what they do, rooms and stay, Confirmed solid or On hold
  dashed with Follow up; cards on a phone; `groups_home.columns`), Holds to follow up (`todo.on_hold`, in
  `holds.order`, each in `holds.words`), a link to Open times for groups,
  this week's conflicts on group bookings, then To do (open). Never a contact, a price or a participant's name.
  Tests: `tests/test_lodge_home.py`, `tests/test_groups_home.py`.
- **The volunteer team's Home** (`home._team_frame`): Urgent spots to offer (`views/signoff.py`'s panel), then the
  coverage board (`views/team_home.py` on `roundup/seats.py`, pure): every volunteer spot short in the next
  `seats.BOARD_DAYS` (14) days, one count in spots ("Volunteer spots short: ! 28 spots on 9 bookings and 2 ski shifts
  in the next 14 days"), one filter by how soon (`seats.how_soon`: Today, Tomorrow, In 2 to 7 days, Later; `st.pills`
  `home_vt_soon`, opening on Today and Tomorrow, with Show all, in place of Wave 13's 3-day window), then a row per
  booking or ski shift, unfilled first, then soonest, with its seats (a square each, "1 of 3") and the next step:
  "Offer it" (the Offer to volunteers pop-up), "Offered", "Asked by a program manager", "See Urgent spots to offer"
  (never a second button), "✓ Filled", or "Change it on the ski sheet"; at most `BOARD_ROWS`, then "N more on Open
  needs". Then "Changed since you looked (N)", folded, only when something changed; nothing else (Wave 23: no To
  do, Shifts you offered, On duty or Availability). Volunteers are counted, never named. Tests:
  `tests/test_coverage_board.py`, `tests/test_team_signoff.py`.
- **Privacy settings** (owner answer 3, Dec 22, 2026: every staff name for now, with settings program managers can
  use): `roundup/privacy.py` (pure) holds two per program, both on (`SETTINGS`: `coworkers`, staff see who else is
  working in the program today; `shift_partners`, who is on their bookings with them), read from store table
  `privacy_settings` (`Roundup_Privacy_Setting__c`: department, setting, value 1 or 0, the changing role, active or
  replaced; no name, note or reason) by `settings_of` and `shows` (the newest active row wins; anything missing is
  on). Right `privacy`: a program manager for My programs (any with none picked) and Leadership
  (`privacy.may_change`); `Store.set_privacy` writes one row and one audit line naming the program and the
  setting, never a person. Staff & hours' second tab, "What your staff see" (`?tab=privacy`), is for those roles
  (`views/staff._privacy_section`: a Program picker and a toggle per setting, saved in its callback with one quiet
  line, `staff.saved_words`). They cover only what a staff member's Home adds ("Working in …", "With …"); booking
  cards, Program schedules, the Calendar and Ski lessons still say who teaches (`privacy.REACH`). Volunteers' names
  keep their own rule. Tests: `tests/test_privacy.py`.
- **To do and shift answers**: `roundup/todo.py` (pure: each role's items, most urgent first) drawn by the To do
  panel (`home._todo_panel`) on a staff member's, a volunteer's, Lodge & operations' and Group reservations' Homes.
  A program manager's, Leadership's and the volunteer team's Homes have no To do since Wave 23 (docs/DECISIONS.md
  79): Needs you today, Waiting for your yes, the Team day and the coverage board do that work, so the items below
  that are theirs show on no page for now (`todo._manager`, `_leadership`, `unconfirmed`). "Confirm" / "Can't make it" buttons are `views/answer.py` (Home and My schedule);
  answers live in store table `confirmations` (`store.confirm_shift`; right `confirm` answers for
  yourself, `confirmations` for anyone). "Can't make it" takes the person off the event
  (`planning._apply_declines`), so it needs someone again, and off every list of who is on it: no note
  line names them back on (`people.who`; Details' Notes row is `people.shown_notes`, which also keeps
  volunteers' names off the "Interns/Volunteer:" line where names may not show), and the Assign form says "Pat E. can't make it" instead
  (`assign.on_it_now`). No reason is asked, and the optional note is one of a few fixed choices
  (`store.ANSWER_NOTES`; free text is never kept, so no health or personal reason can be), shown to
  planners only and never written to the audit log. A sub (a published assignment whose `replaces` names
  the person they stand in for) is asked to confirm "Cover … for Pat E.". Someone no longer on the staff
  list is "Someone" there and in "can't make it" (`todo._who`, as `ui.name_or_someone`), never an id. A staff
  member's "can't make it" asks for cover only while the merged booking still needs an instructor or staff
  (`avail.cover`, `COVER_NEEDS` on `needs.needs_of`; a draft cover counts for planners): a group someone else
  still teaches, or a shift covered since, drops out of To do and the approvals count (`avail.waiting`).
  Its headline and "Show all N" count only things to do (`todo.work`: never a row for information, nor "Confirm all
  N days at once"). Items due today and late ones are ordered by kind (`todo.KIND_ORDER`: a shift someone can't make, a
  lesson with no instructor, approvals, drafts, conflicts, holds, follow-ups, volunteer spots); a due date
  with no time counts as the end of that day. A program manager's volunteer spots are for information only
  (the volunteer team fills them, or offers the urgent ones on Home). Volunteer spots count as Open needs'
  Volunteers tab counts them "within N days" (`needs.spots_soon`; N is `needs.soon_days`, the catalog's
  `volunteer_unfilled.days_out`; nothing
  already over), and the row opens that tab on today. Each fact once: the day in when, the hours and place in
  the detail (with several, the first one's day only in when, `todo._first_titles`). "Confirm all" reads
  "Confirm both" for two (`answer.confirm_all_label`). Leadership gets a program manager's items for every
  program (approvals, drafts, a shift someone can't make, and "Find an instructor" with the Assign pop-up for
  lessons with nobody today and tomorrow), then its exceptions and this week's conflicts (`todo._leadership`).
  A program manager, Leadership and Lodge & operations get only this week's conflicts that are theirs to
  decide, "Decide 2 conflicts this week" (`todo._yours`, as Conflicts counts them, never one in hand or
  waiting); Group reservations gets none. A conflict on an Equestrian session-sheet lesson in the next
  `todo.FILE_DAYS` (14) days that the volunteer file waits on is its own row, "Settle Tue Dec 29: Bramble is on two
  lessons at once" (`todo.file_waits`), and leaves the weekly count. A row keeps its path: "Find an instructor for N
  lessons" opens Open needs on those N (`?ids=`, "The N from To do", each with its best fit, `views/needs.from_todo`;
  one booking's "Find someone" opens Fill this booking over Home instead, `fill.open_fill(back="todo")`, its done line
  then offering "Back to To do"), and Review opens Conflicts on this week, yours to decide
  (`?range=week&mine=1&from=&to=`, `conflicts._from_address`), with the same count. "This week" is today to Sunday
  everywhere (`counts.this_week`). A staff member confirms by the day: one row a day ("Confirm Thu Dec 24: your shift
  and 3 lessons", `counts.day_groups`) and one "Confirm all N days at once" (`todo.ALL_DAYS`); `todo.to_confirm` skips
  bookings during time off asked for or approved. To do says titles as Home does (`words.title`: "Pick up Archery ·
  Open Group", "Winter Club gear check", never "PC ALL - ..."; the ski sheet's "supervisor AM/PM" as "Supervisor,
  morning and afternoon", `words.supervisor`, as My schedule and a staff member's Home say it). From noon
  (`todo.UNCONFIRMED_FROM`) a program manager (My programs' people) and Leadership get "2 haven't confirmed tomorrow:
  Pat E., Sky L." (`todo.unconfirmed`): staff with a booking tomorrow they haven't answered, never a volunteer, a
  draft or time off; it opens their schedule on tomorrow, and Roundup sends nothing. Tests: `tests/test_todo.py`.
- **Offered shifts**: `roundup/offers.py` (pure: who could take it, where each offer stands, the `clash`
  re-check) and `views/offer.py`; store table `shift_offers` (`offer_shift`, `take_offer`, `pass_offer`,
  `withdraw_offer`; right `offers`, and the volunteer team may offer volunteer spots). A program manager (or
  Leadership) offers an open shift from Open needs (Who could cover, the Volunteers tab, or an event's
  details); each person asked gets "Pick it up" near the top of Home's To do (a volunteer, under Spots that need
  you), then "Take this shift?" with Confirm and
  "Decide later" (which closes the question and keeps the offer); "No thanks" on the row passes
  (`pass_offer`). The first to confirm is put on it, after a re-check that they're still free (one
  transaction; `take_offer` says why it refused); the others see "Taken: …". The loading is done before
  `take_offer`'s lock (`views/offer.schedule_now`); inside it `still_free` and `still_needed_now` re-check only
  the person's rows and the shift, reading the plans again only when something was written since. A need
  filled another way closes its open offers ("Filled another way", `store.OFFER_FILLED`), and the people
  asked see "Filled: …" (both stay in To do, for information, until the shift starts):
  `views/offer.close_filled` runs when an offer is taken, when someone says they can make it after all, and
  after every Publish on Assignments (`assign.publish_drafts`), and `take_offer` refuses an offer whose need
  was filled since and closes it.
  Filled means with published plans only (`offer._fresh`): a draft fills nothing and closes nothing, and
  the manager keeps Withdraw. On Home, "Find someone" for one booking (a shift someone can't make, a lesson with
  nobody) opens the Assign pop-up over Home (Fill it in place, above; one person who said they can take it is
  picked); several keep their link to Assignments. Someone not on the staff list is "someone",
  never an id (`ui.name_or_someone`). A duty gets the person on its own row (in place of one who said they
  can't make it: `store._said_no`; `avail.cover` then has nobody left to find for it); a lesson a published
  "staff" assignment; a volunteer spot a "volunteer" assignment, which fills a spot and never puts the
  volunteer in the event's `staff` (find a person's own spots with `planning.on_it` / `on_mask`, never
  `staff` alone). Volunteers are offered spots only as "Everyone free then", counted, never picked or
  named ("Taken by a volunteer"; the audit log says "A volunteer"). Someone who said they can't make a
  shift is never offered it again nor listed for it in "Who could cover", the Assign form's Person
  picker (`offers.decliners`) or Open needs' Who's free for what's booked then (`offers.declined_all`: who
  said no to every booking at that time): put back on, they'd come straight off until they confirm it. A
  volunteer asking for something is "A volunteer" to everyone else, and to an admin viewing as them with
  names off (`assign.asker`, `View.hide_name`). A draft
  can't be offered (publish it first). The TV board's "Shifts to pick up" band tags an offered shift
  "Offered on Home", never to whom, and drops it once it's taken. Tests: `tests/test_offers.py`,
  `tests/test_tv.py`.
  The volunteer team signs off every volunteer offer (owner answer 1, Dec 22, 2026). For a program manager or
  Leadership (`store.needs_sign_off`), `offer_shift` refuses a volunteer spot (`store.ASK_TEAM`, "Ask the volunteer
  team to offer it") and the offer pop-up, Open needs and Details ask the team instead: `Store.ask_to_offer`, store
  table `offer_asks` (`Roundup_Offer_Ask__c`: booking, kind, spots, the asking role, state waiting, set_aside,
  offered, declined, withdrawn or filled; no person, note or reason). The team's yes is `Store.sign_off` (right
  `sign_off`, the volunteer team only), which offers it to the volunteers free then; `set_aside` (Not now, until
  tomorrow), `decline_ask` and `withdraw_ask` answer it, and `views/offer.close_filled` also marks a waiting ask
  filled. Only the role that offered a volunteers batch, or the team, may withdraw it (`may_withdraw_offer`,
  `may_withdraw_ask`), and a Withdraw the store would refuse is never drawn. `roundup/signoffs.py` (pure) reads the
  asks (`state`: a set-aside holds only its own Utah day; `words`) and works out the team's list, `to_sign_off`:
  every waiting ask still short, plus Roundup's own suggestions short within `needs.soon_days()` that nobody offered
  or answered; never a ski shift, a draft or anything started. `views/signoff.py` draws it as "Urgent spots to
  offer" (Approve, Decline on an ask, Not now, Details, in `ui.decision_row`s; no reason asked) on the team's Home
  (the soonest five, then "N more on Open needs") and above Open needs' Volunteers tab (every one); its heading counts
  bookings, "Urgent spots to offer (11)", and the line under it the spots on them, "17 spots on 11 bookings"
  (`signoffs.heading`, `count_words`). An offer of volunteer spots says "Offered to 6 volunteers" everywhere
  (`offers.status_words`, `offer.asked_words`, `offer.offered_line`); Approve says how many it goes to, "Approve:
  offer to 12 volunteers" (`signoff.approve_label`), and an ask names who asked (`signoffs.asker_words`). A manager
  sees where each ask and offer stands in Open needs' offer pop-up (`?offer=`; since Wave 23 Shifts you offered is
  on Lodge & operations' and Group reservations' Homes only); "I can help" shows only on a spot the team offered.
  Offers made before Dec 22, 2026 stay open. Tests: `tests/test_signoff.py`, `tests/test_team_signoff.py`.
- **Someone called out** (`views/callout.py`, `/callout`, in the Fix menu of program managers and
  Leadership; `app.NEEDS_RIGHT` keeps it closed to roles without the `assignments` right): pick a staff member
  (never a volunteer) and the days. The picker lists the staff working today first, soonest first ("Indy T. ·
  Recreation · 10:30 AM", Utah's clock), then My programs, then everyone (`callout.picker`, kept while someone is
  picked: `callout.picks`); their day is `day_panel.person_panel`. One button, "Mark Indy T. out of 4 shifts", is one
  "can't make it" per shift (`Store.decline_shifts`, as `confirm_shift`: no note, no reason), with "Also add time off
  for these days" (all day; approved at once for someone in My programs, asked for otherwise; a day already off
  skipped, `off_already`), in one `Store.batch`. Its done line is said once where the button was, counted from the
  cover plan's own lists (`callout.plan_of`, `marked_counts`, `marked_words`: "Marked Pat E. out of 4 shifts · 2 need
  someone · 2 still have someone"). The cover plan has a row per shift that needs someone ("✕ No instructor" or "!
  Needs staff", then where offering it stands) with the best fit as Fix first draws it, Assign (the check under the
  name, `fill.confirm_under`) and Other choices (Fill this booking); a ski sheet lesson only people checked off for it,
  in the ski lists' order; everyone left out has a plain reason (`fixes.left_out` on `rules.why_not`). "Assign all N
  best fits" opens a review in place, judged together through `planning.Trial` (never one person on two shifts at
  once); whatever breaks a rule is saved as a draft; Publish all and Save all as drafts each write one batch; its
  review line says why each person is the one used (`callout.fit_why`, `fixes.why_line`). Every click has one Undo
  (`Store.undo_batch`).
  Open needs links to it from Who's free and from a need someone can't make. Hands up, store table `help_offers`
  (`Store.offer_help` / `withdraw_help`: your own only, no note and no reason), drawn by `callout.hand_up`: a staff
  member free for an open need says "I can take this" in Open needs, a volunteer "I can help" in Details
  (`ui._volunteer_hand`). Who could cover marks them for a program manager and Leadership ("Said they can take
  it"), never moving them up (their Home's To do row, `todo._hands`, is gone since Wave 23); the spot's pop-up
  offers it to the volunteers who said they can help, counted, never named. Details offers "Mark
  Pat E. out" for each person on staff on a booking still to come (`ui.mark_out_ids`: a role that assigns; never a
  volunteer, time off, a banner, a meeting, or a cancelled or ended booking), opening `/callout?person=&day=` (never
  a day before today). Tests: `tests/test_callout.py`, `tests/test_callout_plan.py`, `tests/test_mark_out.py`.
- **Open needs page**: `views/needs.py` draws what `roundup/needs.py` works out. Ranges are
  `needs.RANGES` (The day, This week to Sunday, Next week Monday to Sunday, Next 14 days; `range_days`);
  What needs people and Volunteers open on Next 14 days, and the title says the range (`views/needs.title_words`:
  "Open needs · Tue Dec 15 to Mon Dec 28", "· 3 from To do"). Wave 17 leads with the fix: one chip row (key
  `needs_kind_pick`, Home's chip look) counts each kind of need and filters; "How soon: Today 1 · Tomorrow 0 · In 2 to
  7 days 1 · Later 0" (`seats.how_soon`); each need is a card (mark and words, the booking by name opening Details,
  why, never a reason), and for a role that assigns its best fit as Fix first draws it (`views/needs.best_fit` on
  `fixes.rank_people`, kept per plans picture in `_rb_needs_fit`) with Assign (Fill this booking on that pick) and
  Other choices; on a phone one Find someone. Lessons whose only instructor is in a draft are listed for the roles
  that publish (`draft_only_needs`). `?ids=` lists only those bookings, with Show all. The day lists its numbered
  needs, then up to `TEAM_DAYS` (3) programs' staff lanes (`team_day.draw`), the numbers as pins; Leadership sees
  programs worst first, a program past `LEAD_FOLD` (5) needs folded to one line with Show; on a phone the worst
  program's first need, then one "Show 3 more needs in Recreation and 2 more programs" (`views/needs.phone_more_words`).
  The Volunteers tab lists
  every short volunteer
  spot once (`needs.volunteer_spots`: bookings that ask for volunteers, counted on their first day in the
  range, the session sheet, and the ski team's front- and back-of-house shifts, `skiseason.short`),
  counted and never named: the volunteer team gets its Urgent spots to offer first (Offered shifts, above), then How
  soon (`views/needs.VOL_SOON`, `seats.how_soon` in spots, opening on Today and Tomorrow, with Show all), then each
  short spot as a row of seats grouped by day (`views/needs.spot_rows`; a card on a phone or at extra-large text),
  with where it stands (`signoffs.stands_words`: "Offered to 12 volunteers · no answer yet", "Asked by the Equestrian
  program manager"; else "Not offered yet") and the reader's next step (`views/needs._vol_step`): "Offer it" (or
  "Offer it to the N who said they can help") for the team, "Ask the volunteer team" for a program manager or
  Leadership on My programs' bookings (every program's for Leadership; Withdraw on its own ask still waiting), "Change
  it on the ski sheet" on a ski shift. Who's free opens on the first of My programs with that program's time blocks
  and staff pool (`program_choices`, `time_blocks`, `pool_code`), on the block of the next booking there that needs
  someone (`opening_time`, Utah's clock; with none, "Nothing in Recreation needs anyone 9:00 AM to 10:15 AM. Next: Wed
  Dec 30, 2:15 PM." and a Go to button), one row per person ("11 people on the Recreation and Adventure teams are free
  then", `needs.who_words`; for a role that plans a state word, `FREE_STATE`, outside usual hours last, role, level and
  an hours bar); a program manager's
  (or Leadership's) Assign beside a name opens `assign.assign_form` on that person for what's booked then
  (`bookings_at`) that still needs someone, or says "Nothing then needs anyone" (`NOTHING_THEN`) and links that
  day's next need in the program. To a role that doesn't plan it names people only (`needs.person_html(brief=True)`:
  "Already at work" or "Free then", never a colleague's hours, level or other bookings) and tells a staff
  member who is on it `needs.FREE_ME`. `?tab=volunteers` (To do) opens on Volunteers, `?tab=free` (Home's
  On duty) on Who's free. Who could cover's Assign beside a name opens the check under it (`fill.confirm_under`:
  their day with the booking dotted in and what putting them on it breaks, then the save buttons); a horse need
  has Assign too. For a program manager or Leadership the volunteer pop-up is "Ask the volunteer team".
  Behind a pop-up opened for one booking, Open needs and Assignments name it (`needs.focus_line`,
  `booking_focus`; Open needs' tabs are keyed, `needs_tabs`, so the tab that was open stays open behind it)
  and never say nothing needs anyone; an all-clear says only what was checked
  (`nothing_open`, `no_spots`). Each tab's "where data stops" line is `data.where_data_stops` with
  `needs.NEEDS_SOURCES`, `FREE_SOURCES` (no volunteer shifts) or `SPOT_SOURCES`; a sheet that holds one
  department's bookings (ski, Equestrian) counts only when that department is shown (`needs.sources_for`).
  One pop-up at a time: a
  page that opens its own pop-up closes Details first (`ui._close_details`). A pop-up (`st.dialog`) reruns on
  its own with the Context of the last full run: start it with `ctx = ui.fresh(ctx)`. Details puts a best fit
  first for a booking to come that needs an instructor or staff (`fixes.best_add`, `ui._best_fit`): why, what
  adding them breaks (`planning.preview`'s hits) and the Assign form's own buttons (`assign.save_buttons`:
  "Assign and publish" and "Save as a draft", callbacks that say what they did in place, with Undo; no Undo
  when the publish closed offers people were asked to pick up, which Undo couldn't open again, nor on a
  Roundup duty, which is changed on Assignments → Duties). Who's free says "Working that day, free then" or
  "Not working that day" (`needs.BETWEEN`, `OFF_SHIFT`), for any day. A lesson on the ski sheet gets its own
  Who could cover (`views/ski_cover.py` on `skicover.cover_lists`): Same resort, Resort change and Call list,
  each with its count, only people checked off for it and free for all of it, never a volunteer, each with
  their week's lessons; "Can't check: no mapping." (or "Can't check yet: needs check-offs.") in their place
  when check-offs can't be checked, the Deer Valley line when `skicover.dv_line` gives one, then "Other lessons
  this half-day". Assign beside a name opens the Assign pop-up on that person, and the offer below goes to the
  same people.
  `?cover=<booking key>` (the ski Audit's AUD-01 link) opens the lists for a Salesforce ski booking that isn't
  on the sheet, with no buttons. `fixes` and `offers.who_could_take` take `ski=skicover.inputs(snap)` (Someone
  called out, Conflicts' ways to fix it and Offer this shift pass it; `ski=None` changes nothing).
  One order for every list of who could do a booking, `fixes.rank_people`: qualified (on a ski sheet lesson,
  checked off for it; for a booking an instructor teaches, `fixes.teaches`, instructors first by level,
  `needs.fit_key` on `needs.ROLE_TIER` then `needs.LEVEL_ORDER`, highest first, none on file last, then the program's
  other staff, interns last as "Intern · assists": owner, Dec 23, 2026; a staff shift or a duty skips this; each
  person carries role words, level, state and hours, `fixes.why_line` leading with "Instructor · Level 3 · …", and
  the hours name the booking's week when it isn't this one, `fixes.hours_words`; `fixes.ORDER_WORDS` says the
  order in words), free for the whole booking with its setup and takedown, already at work, within their usual
  hours, the fewest hours this week, My programs, the booking's own department, name (`needs.rank_key`; the ski
  lists keep their three groups, each in `skicover.rank_key`'s order); never anyone on it, who said they can't
  make it, on time off, or a volunteer. Details' best fit and Other choices, Who could cover, Someone called out,
  Conflicts' person fixes and the Assign form's Person picker all take it, so the first, marked "Best fit", is the
  same person everywhere, each with a plain why (`fixes.why_line`); Details, Fix first (`fixes.best_add`) and Fill
  this booking pass over only someone whose adding breaks a conflict, never for a check such as outside their weekly
  hours, which their card says (`tests/test_one_best_fit.py`). The Person picker uses Who could cover's rows;
  on a ski sheet lesson it lists only people checked off for it until "Show everyone" (which says why the rest
  aren't listed), and a pick that breaks a must-rule (`ski_cover.pick_problems`) is a conflict, so it saves as a
  draft only. Vehicles: the same kind first, then seats, never a trailer alone; horses: that day's lessons
  against the limit ("Bramble · 2 lessons that day, at most 4"). Wave 22: Who's free lists people in the best fit's
  order (`needs.who_is_free(lesson=True, levels=ctx.levels)`: instructors by level, other staff, interns last as
  "Intern · assists"); programs read by name alone (`needs.program_label`); Assign beside a name opens "Assign Pat
  E." (`views/needs.assign_title`). The tabs are one `rb_hold_needs_tabs` box, and a "Days with gaps:" line
  (`needs_day_<iso>`) jumps to a day, not on a phone. What needs people waits under "Finding what needs people…"
  (`NEEDS_WAIT`).
  Tests: `tests/test_needs.py`, `tests/test_rank.py`, `tests/test_presentation_repairs.py`, `tests/test_ski_cover.py`,
  `tests/test_best_fit.py`, `tests/test_popups_w22.py`.
- **Availability**: `roundup/avail.py` (pure: grids, summaries, request status, coverage), store tables
  `availability_requests` and `availability_responses` (`store.submit_availability`,
  `store.decide_submission`). A volunteer's availability needs no approval: the weeks they send and the
  time off they add count at once (`store.SELF_APPROVED`), so To approve never lists a volunteer. Pages:
  `views/my_availability.py` (an instructor or volunteer ticks mornings / afternoons / evenings for a
  request's dates or their regular week; `AVAILABILITY_PARTS` in `config.py`) and
  `views/team_availability.py` (tabs `team_tabs`: To approve (N), each item with what a yes leaves uncovered and a
  suggested answer, `roundup/approvals.py`, and "Approve the N that are clear"; Coverage, how many are free in each
  part of each day, which staff and who has nothing on file; Requests, to ask and follow who has answered; the
  volunteer team has no To approve and opens on Requests). Volunteers are counts or first name and initial, never full
  names, on shared pages. There is no reminder list to download (Roundup has no HandsOn Connect IDs, and its own ids
  are made from names): the page says how many volunteers haven't answered, and the volunteer team reminds them from
  HandsOn Connect. My availability sends only a change: a day left as it is keeps its exact hours on file, shown above
  the grid (`avail.merge_spans`; the ticks only round them); Send waits for a change and a tick, and bookings
  the new hours would leave out (`avail.outside_hours`) need "Send anyway"; "I can't help on any of these
  dates" answers a request with no hours only after "Yes, not available on every date". My availability says the
  usual week once in words (`usual_words`: "Your usual week: weekday mornings; Mon, Wed and Fri afternoons"); on a
  phone or with larger text each day is a row of Morning, Afternoon, Evening pills (`parts_as_rows`). Team
  availability opens on To approve when something waits for this role's yes (`?tab=approve` too), else on Coverage
  (the volunteer team on Requests; `team_availability.opening_tab`); its title row says the week ("Team availability ·
  Dec 21 – 27", `week_title`). Coverage starts on this week's Monday (`coverage_start`); its "Count" picks everyone or
  one open request's own people (`request_choices`, `asked_ids`) and "Start on its first day" (`team_cov_req_from`)
  moves it to that request's dates; the grid grows to fit and a phone opens on 1 week (`PHONE_SPAN`), its filters in
  one "Filters (N on)" pop-over; with nothing on file it says so beside "Ask for availability"; Weekly hours counts
  volunteers with a regular week (`avail.with_regular_week`). Roles are said with a capital (`words.role`). Tests:
  `tests/test_availability_requests.py`, `tests/test_people_w22.py`.
- **One approvals count**: `avail.waiting` / `avail.waiting_for(ctx)` (pure) count what waits for a
  planner's yes, by kind: availability answers, time off and hours to approve (`avail.to_approve`; in words
  `avail.label` / `avail.phrase`), drafts to publish from today on, and shifts someone can't make. A
  program manager's count covers My programs (their staff, and events in those programs or staffed by
  them); with none picked, everyone on the staff list. Home's Waiting for your yes (the last line of Needs you
  today, "1 time off · 2 drafts", `home_rail.waiting_short`; Review opens Team availability's To approve, or
  Assignments' Drafts when only drafts wait), Team availability's note and Assignments' link all show this one
  number, and the menu none (only a button decides). Approve and Decline
  show only for people in My programs ("Not in My programs" otherwise; anyone when none are picked), and the
  store refuses a program manager's Approve or Decline for anyone else (`store.decides_for`, `NOT_IN_PROGRAMS`;
  the pages pass `team=avail.team(...)`); so does every other availability write: a program manager's time off for
  someone outside My programs is asked for ("Ask for time off", then waits), and weekly hours and My availability say
  who changes them. An answer sent again replaces the one waiting (`store._replace_waiting`), and time off asked for
  twice is asked once (`assign.already_off`). "Publish the N drafts" on Assignments publishes
  only the drafts that count; the rest are under "Other drafts", each with its own Publish. Leadership
  approves too (Dec 21, 2026): its count is every program's, Approve and Decline show for anyone, and what it
  approves counts at once. Each row on To approve says the person's week in one line
  (`team_availability.week_words` on `assistant.week_line`) and has Approve, Decline and Decide later (the row goes to
  the end for the session, still counted and out of "Approve the N that are clear", `team_availability.LATER`).
  Approving a week sent in has Undo (it goes back to waiting and what it ended or replaced comes back; refused once a
  newer answer replaced it, `store.NOTHING_LEFT`, and for anyone outside My programs). Tests:
  `tests/test_approvals_count.py`.
- **Find**: `roundup/search.py` (pure: `Finder`, `search`, `examples`, `parse`, `has_initials`) and the
  page `views/search.py` at `/find`, in every role's Today menu right after Home, with Help beside its
  title. One box finds a person, a booking, a horse, a room, a vehicle, equipment or a day, words in any
  order. A day ("Saturday", "12/19", "December 19, 2026", "last Saturday") or a week ("this week", "next
  week", "the weekend") narrows it; a date beats a weekday. A staff member or volunteer finds only
  themselves, their own bookings and any horse, room, vehicle or day (as `View.scope`). Volunteers are
  never results and no booking is found by a volunteer's name; a volunteer finds only themselves, as "Sam
  R.". Whom a lesson or a ski-sheet session ("SOAR · J.S.") is for, initials, notes and tags are never
  searched, and time off is never a result. Picking a booking opens Details, a person My schedule, a
  horse, room or vehicle its bookings (`details.many`, each row leading with its day), and a day Home. "free",
  "available" or "cover" (`search.FREE_WORDS`) asks
  who is free: the first result is "Who's free Saturday in Recreation", Open needs' Who's free on that day and the
  program the words name, else the first of My programs (`Finder.free_result`); never for a volunteer. Results read
  in words (`words.title`: "Archery · Morning Group", "Bus 05"), and a code typed (B05, AR) still finds its thing.
  A twin whose times differ is one result, "Times differ: the calendar says 10:00 AM, Salesforce 10:30 AM"
  (`search.times_differ`, `Finder(twins=)`); your own results don't end with your name; staff and volunteers never
  see "Check the spelling" or See who's free; the box's focus ring goes round the whole box. Tests:
  `tests/test_search.py`, `tests/test_ski_find_w22.py`.
- **Icons, never emoji**: `roundup/icons.py` gives Material Symbols (the font Streamlit loads) as HTML
  (`icons.icon`) or `:material/name:` (`icons.md`). A new name goes in `tests/test_icons.py`'s `CHECKED`
  only after checking it shows in a browser. `tests/test_icons.py` fails on any emoji in the app.
- **Sales page**: sums in `roundup/sales.py`, page in `views/sales.py`, settings `SALES_*` in
  `config.py` (TO CONFIRM). Open spots and classes to push come from Salesforce offerings; follow-ups
  from group booking stages. "Invite back" reads `group_history.csv` (past `aa.group_exp` rows:
  organization, date, program, group size; never revenue, contacts or participants); sample mode has
  invented history. Four tabs (`views/sales.TABS`: Follow-ups, Open spots, Invite back, Open times for groups, each
  count in its name; Group reservations opens on Follow-ups, everyone else on Open spots; only the open one is worked
  out). Every open spot says whether it is staffed, in selling words; a Salesforce ski lesson offering takes the ski
  sheet's lessons that half day (`skisync.half_day_lessons`, the sheet worked out once a page, `ui.Context.ski_half_days`),
  and so does its status on every page (`ui.Context._ski_offerings`: Ready, or No instructor with nothing to put on
  the offering). Open times for groups shows Booking's grid in Booking's words ("Block full", `rule_words`) and
  names programs as Booking does (`availability._choice_label`). Open spots, follow-ups and Open times for groups count
  from now (`availability._now`), so what has started isn't for sale. Tests: `tests/test_sales.py`,
  `tests/test_sales_tabs.py`.
- **Booking** (`views/availability.py`): it opens on Find a time, on My programs (Indoor Climbing when it's one of
  them, or none are picked), and searches one program, all of a department's or any program (a Program column;
  programs out of season named once, "Left out: ..."). Find a time is a grid (`availability.grid_html`, `GRID_CSS`):
  the days down the side, the time blocks across, each cell a mark and a word (`cell_words`: "✓ Open · 3 staff free",
  "Full", "Closed: Christmas Day", "Out of season", "? By request"); a click gives its reason in full and the staff
  left (`rule_words`, `staff_line`: "Staff: 6 working · 4 in use · 2 free") and Use this time, a card with Copy for
  Salesforce, Print for the group and Plan a group day (nothing is booked or saved, owner question 5); with lists on or
  on a phone, one row per open time. Tests: `tests/test_booking_grid.py`. A closed day (Closed is closed, above) is
  never offered, and says why ("Closed: Fri Dec 25 (Christmas Day)."). A group schedule leaves out an activity that
  runs on none of its days and says when it runs ("Left out: Challenge Course runs in Spring, Summer and Fall only."),
  so one preset works all year; Find a time gives the same reason (`rules.out_of_season`, outside the rule digest), as
  one line when the program runs on none of the days picked (`_out_of_season`), as Sales' Open times for groups
  does. Find a time, a group schedule and Sales' Open times for groups work on the page's own schedule
  (`ctx.snap`: published plans, drafts too for a role that publishes) through `availability._schedule(ctx)`,
  whose key (`ctx.plans_key`) stands for the unhashed `_snap` and `_plans`; without a store they read
  `ui._load` with today's key, never a copy of their own. Time off approved in Roundup counts as a whole day
  off (`_with_time_off`). They count from `availability._now` (`todo.now_for`: Utah's clock, in sample mode too
  while the sample shows today), so a block that has started is never offered (a group schedule's cutoff is
  rounded up to the quarter hour), and dates gone by say so. Wave 22: support levels "I · independent", "II · some
  support", "III · one-to-one" (`_SUPPORT_SHORT`), so the form is one row at 1366 px; cells say "Open · N staff
  free" and "By request" with icons.py's available and waiting, never ✓ or ?; Copy for Salesforce ends with one
  "Copied:" line (`copied_words`; headless browsers refuse the clipboard, so check it in a real one); with large text
  the grid is a card a day. Booking, Sales and Vehicles & rooms put their dates or day on the title row, and on a
  phone their filters in one "Filters (N on)" pop-over. Tests: `tests/test_booking.py`,
  `tests/test_booking_plans.py`, `tests/test_ops_w22.py`.
- **Vehicles & rooms** (`views/resources.py` on `roundup/places.py`; it leads Lodge & operations' Fix menu): To fix
  this week (N), the items of Lodge's Fix first from today to Sunday, each with its clash drawn and "Find another
  vehicle" or "Find another room" (Fill this booking, or Lodge's "Another room or vehicle") and "Change this booking"
  for a role that may; Is it free? (a vehicle or room by name, or "Any 12-seat van", a day, From and To, answered in
  one sentence, `places.free_sentence`); the day by hour (`resday.lanes`, drawn as Lodge's Home draws it); Lodge
  turnovers over the limit (ⓘ); then folded, every booking, shared equipment and every vehicle and room. No chart.
  Two holds on one place are "ⓘ Two holds", a check, never double-booked (`split_hits` counts conflicts only). Lodge
  & operations' Fix first takes the lodge turnover and two-holds checks after its conflicts, numbered with them
  (`fixfirst.CHECK`, `CHECK_RULES`, `lodge_checks`). Tests: `tests/test_vehicles_rooms.py`.
- **Accessibility and phones**: `roundup/access.py` (settings, the `rb_access` cookie, phone guess,
  CSS per setting and `RESPONSIVE_CSS` for screens under 640px); the panel is `ui.access_panel`, behind
  the sidebar button. Pages ask `ui.use_lists()` (show a list or table instead of a
  timeline or chart), `ui.is_phone()`, `ui.text_scale()` (size charts and fixed widths by it) and
  `ui.pal()` (colors, high-contrast aware); style Altair charts with `ui.style_chart` and give each an
  `alt=`. Every page has one h1 (`help.title`, `ui.page_title`/`ui.show_title`, or `st.title(..., anchor=False)`),
  `ui.section` for h2s and `ui.subsection` for h3s; never markdown `###`. An icon-only
  `st.button("", key=...)` needs a spoken name in `ui.BUTTON_NAMES`. Don't add `role="status"`/`alert`
  to things that redraw on every rerun (screen readers repeat them). Side lists (programs, "My
  calendars") are rows at least 2.5rem tall that react to a click anywhere on the row; in "My
  calendars" a master row per group (`ui._master_row`) says in words how many are on. Nothing about
  an event is a dead end: bookings on the HTML boards in `programs.py` are buttons (pass `ids=` to
  `_cell`; `ui.board_clicks(PAGE)` hands the click on, once per page), a table of events is `ui.event_table`
  (tick a row to open it), and a page that opens Details ends with `ui.board_clicks(PAGE)` then
  `ui.show_details(ctx, PAGE)` (a person's day in the Assign pop-up opens Details through it;
  `tests/test_day_panel.py` checks every page but a staff member's and a volunteer's own Home). A short table
  whose words must all show is HTML (`ui.table_html`), never a canvas table that cuts them. The "Skip to
  the page" link is added in `ui._theme_marker`. The page and its scroller keep the top bar's height as scroll
  padding (`ui._frame_css`), so a control the keyboard brings into view stops under the bar, never behind it (WCAG
  2.2). Everything clickable is at least 24 by 24 px or has room around it (Streamlit's 16 px help mark beside a label
  gets a 24 px target that keeps its place, and a radio's stacked choices are 24 px tall: `ui.inject_css`), and the
  toolbar's Today is 44 px tall like its arrows on a phone; tests/layout_check.py checks both on every page (below).
  Tests: `tests/test_access.py`.
- **Polish (owner, Dec 18, 2026)**: no text spills past, overlaps or is cut off by its card, tile, chip,
  cell or button, at any width or setting; no word breaks mid-word; no label sits on content; cards grow
  to fit their text and tiles in a row line up. Hovering never shows the red "not allowed" cursor (owner, Dec 22):
  a greyed-out button, anything marked data-disabled and a widget whose input is greyed out (`ui.GREYED_WIDGETS`)
  show the plain arrow (`ui._frame_css`). A highlight or a hand only where a click opens something: a program
  board's row lights up only with a button, link or `data-rb-open` in it (`tr:has(...)`), and the Calendar shows
  the hand on a day only in Month. A select box's choices wrap between words (a list of more than 25, drawn a
  screen at a time in fixed rows, keeps Streamlit's one line), but the picked one is drawn in a box that can't wrap,
  so a narrow picker's choices are short: Booking's support levels ("Level II", their meaning in its help), View
  as's people by name alone with larger text; Open needs' Volunteers picks the day, then a booking that day from
  choices that wrap (`views/needs._spot_pick`). A row of pickers whose choices must show whole is `ui.field_row`
  with `ui.field_width` (each as wide as its words at the text size, the row wrapping where it is narrow, a group
  such as From and To together: Vehicles & rooms' Is it free?, Sales' Open times for groups). A text box's hint can't
  wrap either: a long one goes through `ui.hint(full, phone, larger)`, shorter on a phone and shortest there with
  larger text (Find, the Calendar's search, Equipment, the review and rule notes). A line of names or times wraps
  after a slash between names and never inside "8:30 AM": `ui.soft_breaks` (`<wbr>`, or `ui.ZWSP` in a plain
  label). A click is one run: its work is done in a callback (`on_click`, `on_select`; `ui.event_table`), not before
  an `st.rerun` (only a pop-up that closes on Save needs one), and what it did is one quiet line where it was
  done (`assign.note` / `show_done`, `answer.say`), never a toast or a spinner that only flashes. Streamlit matches a run's elements to the screen by place, not
  key, so a part whose number of elements varies is one keyed container (`rb_strip_box`, Home's To do
  rows), and boxes keyed `rb_hold_` and an answered To do row keep their height while drawn again
  (`ui._theme_marker`); a count drawn as a tile is keyed by its place (`rb_kpi_<i>`), its tone a rule for that
  place (`ui.tile_tones_css`), so a new tone never makes a new tile. A segmented control is one track that grows
  a row, never a bar torn in two, and one with a single choice is `required=True`. The page keeps its scroll
  bar's room from the start (`scrollbar-gutter: stable` in `ui._frame_css`; the TV board takes it back), so a
  bar that arrives while a page is drawn never narrows it and rewraps a row; the attention strip's size is
  there too, and a placeholder as tall as a link holds its links' row while they load. A page link in a
  pop-up wraps between words (`[data-testid="stDialog"] [data-testid="stPageLink"] p`). Tests:
  `tests/test_polish_*.py`; `tests/layout_check.py` (below) opens every page as every role at 375, 768,
  1366 and 1920 px with each Accessibility & display setting, and its pointer step (`--no-cursor` skips it) fails
  on the red sign and lists a highlight or hand over something that opens nothing (`tests/test_polish_cursor.py`).
- **Words on screen**: plain ones. "Salesforce", not "Portal"; a vehicle or room with two bookings at
  once is "double-booked", not a "collision"; a lesson "needs an instructor". Write real plurals
  ("1 day off", "2 days off"), never "day(s)". A time, a date, a name or hours ("16.8 h") never splits across two
  lines and no line starts with "·": rule messages, booking lines, dates and program board cells (`programs._cell`)
  go through `ui.keep_together` (no-break spaces) before they are escaped; where a lone number would end a line, a
  count keeps its words too (`ui.keep_counts`: To do's titles, To approve's kinds, "1 booking" in Open needs' day
  headings). The people on an event are
  "Teaching" a lesson, program or training, "Attending" a meeting, "Away" on time off, otherwise "On it"
  (`people.teach_word`). Vehicles & rooms' list of every vehicle and room is Name, Type and Location
  (`resources.known_table`): the ID only beside a name it differs from ("Bus 05 (B05)"), never where each was
  found. `roundup/words.py` (pure, Wave 16) names every code: `words.title` (a program, "AR - Morning Group" as
  "Archery · Morning Group"; a vehicle, "Bus 05"; "Group facilitator shift"; "Manager on duty"; initials untouched),
  `words.resort` ("Deer Valley"), `words.offsite`, `words.vehicle`, `words.kind`, `words.program`; `ui.title_words`
  reads it with the snapshot's resources. Home's pictures and rows, Details, To do, Find, the TV boards and Ski
  lessons say a booking's program by name, never its code, and so do the rule words that quote a booking (Conflicts'
  pane and its clash strip, Fill this booking, Change this booking, a draft's line: `details.named_words`,
  `named_frame`; rules.py keeps its own words for the rule digest). Wave 22: `words.no_code` drops a code Roundup
  doesn't know (short capital words, one at most 3 letters, then a dash: "PC ALL - Winter Club" reads "Winter Club";
  the TV boards' `tv.no_code` is it); `words.CODE_WORDS` (empty, TO CONFIRM) names one instead; `words.NEVER_DROP`
  keeps TBD, PTO and the like, and vehicle ids, program codes and department tags always stay ("REC SUPPORT" reads
  "Recreation · Support"); a closure reads "MPR2 · Closed: floor refinishing" (`words.closure`). A conflict's
  headline names its people and bookings everywhere it is drawn (Conflicts, Details, Home's hover, Fix first, the
  Calendar's drag, My schedule, Vehicles & rooms: `clash.headline` with `clash.staff_names`, a volunteer "Someone").
  `tests/test_words.py` fails on "demo" in any
  string a person could read under
  `roundup/` (Python and TOML) or in app.py; identifiers, comments, docstrings and `ROUNDUP_DEMO_*` names are
  left alone. It also runs every page as every role (and Ski lessons, both TV boards and the Calendar's card data)
  and fails on a program, department or resort code alone (`ui.program_words` names programs in full, without their
  codes) or a setting's name, file or folder outside About the data's administrator box (the roles that plan also see
  the data's folder beside its mode), and on Streamlit's own "Choose options" / "Choose an option" in a picker;
  `NOT_YET` lists what is still to fix (the Calendar's card data until Wave 17). A new check of the words on screen
  goes in that file. Tests: `tests/test_words_names.py` too.
- **Branding**: navy `#003C69` primary, Duct Tape Grey `#5F6063`, Moab Orange `#C75B12` as a sparing
  accent only (never a tint or text background), and it means "needs people" only: a conflict has its own look
  (`theme.CONFLICT`, dashed where it is a box), and today, the page you're on, something due and "✎ Changed in
  Roundup" (`theme.CHANGED`) are navy (`--rb-heading`); `tests/test_branding.py` reads every rule of the page's
  CSS for orange. Splore Green `#718F40`. WCAG AA contrast; never signal by color alone (status icons, labels
  and borders too). Notes in `docs/BRANDING.md`; tests in `tests/test_branding.py`. The top bar
  (`roundup/brand.py`) holds NAC's logo,
  Roundup's mark (a calendar in a cowboy hat on a bucking bronco, swinging a lasso; the drawing alone, no tile,
  nearly the bar's height, cropped to `brand.ART_BOX`; the tab icon is the SVG drawn at 192px) and the word, then a live corner
  (`brand.now_html`, `now_script`): the date and time on Utah's clock, and Park City's temperature with an
  icon from the National Weather Service's hourly forecast (`brand.WEATHER_URL`, no key). Each browser asks
  for the weather itself and keeps it `brand.WEATHER_MINUTES` in its own storage, so Roundup's server still
  reads only files; it hides when no reading is under three hours old. Under 1100px only the time and
  temperature show; on a phone, none. Under 400px both logos and the word get smaller in two steps
  (`ui.LOCKUP_NARROW`, `html:root`); NAC's logo is never left out. While a page loads, the barn cat
  (`brand.BARN_CAT_SVG`: a black cat in a tan cowboy hat, four pixel-art steps, 51 x 27 px at `BARN_CAT_PX` 1.5,
  its steps and bob whole screen pixels) runs along the orange line behind
  the logos, drawing it out from the window's left edge (`ui._frame_css`, the bar's own pseudo-elements only); with
  less motion (the device's own, or the Less motion setting, whose styles and the TV board's carry `ui.CALM`) and on
  paper it is the thin still line.
- **Barn cat easter eggs**: `roundup/barncat.py`: five still drawings of the barn cat, each always in the same spot
  (`SPOTS`: Home's To do all-clear, Find's "Nothing matches", a page closed to the role, a page that couldn't load,
  the end of About the data). Decorative and silent (`alt=""`, aria-hidden); at most one a page (app.py calls
  `barncat.start` with the page's key right after `ui.header`; Find's spot is `ON_DEMAND`); `ROUNDUP_BARN_CAT_EGGS=0`
  turns them off (`config.BARN_CAT_EGGS`, shown in About the data's administrator box). Never on the TV boards, the
  sign-in refusals, Prepare files (`NEVER_ON`), exports or import files. Never write the barn cat's name. Notes in
  `docs/BRANDING.md`; tests in `tests/test_barncat.py`.

## Refresh procedure

1. In Claude Code run `/refresh-data` (procedure in `.claude/commands/refresh-data.md`). It pulls
   Outlook shared calendars (Microsoft 365 connector) and Metabase tables (`aa.portal_offering`,
   `aa.lodge_reservations`, `aa.group_exp` future estimates, and `aa.group_exp` past group bookings two
   years back: organizations only, no revenue) into `data/raw/staging/`. If the user
   gives the ski sheet or the Equestrian session sheet as an Excel file, it imports that too, so both
   sides of each comparison are fresh (and the ski check-offs, lesson coverage sheet and daily log, when given).
2. It then runs `.\.venv\Scripts\python.exe -m roundup.refresh --start YYYY-MM-DD --end YYYY-MM-DD`,
   which cleans again, writes `data/raw/*.csv` and `refreshed_at.txt`, deletes staging, then works the
   rules out once into `data/raw/rule_results.json` (skipped with live Salesforce; a failure never fails
   the refresh).
3. The running app picks up the new files automatically.
4. Report new rooms, vehicles or calendars found so they can be added to `roundup/config.py`.

The Ski & Snowboard calendar (`nac.skiboard@`) is commented out in `OUTLOOK_CALENDARS` until this
account has shared access. HandsOn Connect isn't in Metabase: volunteer shifts come in as a manual
drop in `data/raw/manual/`.

## The live copy

The sample-data version runs at https://nac-roundup-demo.streamlit.app (Streamlit Community Cloud,
Python 3.12, secret `DATA_MODE = "sample"`). It follows the `main` branch on GitHub: Streamlit Cloud
pulls each push within a minute or two, and `app.py` loads the new code on the next page load
(`roundup/code_reload.py`; Streamlit itself only notices changed files while someone has the app open,
so before Dec 16, 2026 a push could sit unseen until a reboot). If the live copy still shows old pages
five minutes after a push, the owner reboots it: share.streamlit.io, ⋮ beside the app, **Reboot app**.
Work on a branch; push to `main` only what is tested
and safe for anyone to see, and only when the owner asks for the live copy to be updated. (Dec 16,
2026: `main` is still the demo branch and the owner asked for finished, tested work to go to `main`
as soon as it is done, after the name scan.)

## Before you finish a change

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Never edit a file under `roundup/` (or merge into the worktree) while pytest runs there: app.py's
`code_reload` then reloads Roundup's modules inside the test process, so monkeypatches land on old modules,
tests fail that pass alone, and `tests/test_perf.py` may rewrite `data/sample/rule_results.json`.

Then start the app headless and confirm every page loads in both modes:

```powershell
$env:DATA_MODE = "sample"; .\.venv\Scripts\streamlit.exe run app.py --server.headless true
```

```powershell
$env:DATA_MODE = "real"; .\.venv\Scripts\streamlit.exe run app.py --server.headless true
```

For a change to layout or styling, also run the layout check (sample data, its own server and headless
browser; it lists text that overlaps, spills, is cut off (an input's words too) or breaks mid-word, a bar torn in
two, a control under 24 by 24 px with another within reach (WCAG 2.2 target size; Streamlit's own parts inside a
select box or an input are left out), tabbing through each page on a computer, a focused control hidden under the
top bar (`--no-targets` and `--no-focus` skip those steps), and Home's day starting lower at 1366x768 than this build
reaches (`FIRST_FAILS`: 240 px, 350 on the ski and Equestrian boards; the design's 132 and 230), and fails if it finds
any:

```powershell
.\.venv\Scripts\python.exe tests\layout_check.py --quick
```

and the full run (`--full --servers 3 --workers 9`, about 12 minutes) before a push to `main`. Look at
it in the browser too, at phone size (375x812) and with the Accessibility & display settings on
(extra-large text, high contrast, dark mode).

If sample data shapes change, regenerate with `.\.venv\Scripts\python.exe -m roundup.sample_data`
and keep the planted rule violations that `tests/test_rules.py` expects. After changing a rule, the
catalog, a constant the checks read, the sample or the seed, run
`.\.venv\Scripts\python.exe -m roundup.sample_data --rule-results` (a full `sample_data` run does it too);
`tests/test_perf.py::test_the_sample_rule_results_are_up_to_date` says when.

Git isn't on PATH in Claude Code shells on this machine; prefix with
`$env:Path = "$env:LOCALAPPDATA\Programs\Git\cmd;$env:Path"`.
