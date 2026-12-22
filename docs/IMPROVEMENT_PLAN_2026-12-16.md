# Roundup improvement plan (December 16, 2026)

This plan pools what five sources found into one ranked list and one build order:

- a benchmark of more than 40 scheduling products (`docs/BENCHMARK_2026-12-16.md`; marked `benchmark#` below);
- the functional review of every flow (`docs/FUNCTIONAL_REVIEW_2026-12-16.md`; `functional#`);
- the 8-task walkthrough, which timed a program manager's everyday questions (`docs/UX_TASKS.md`; `ux#`);
- the owner's own requests (`asks#`);
- the scheduling rules found in NAC's Outlook calendars, such as room closures, red days and lodge turnovers (also `asks#`).

Reviewers then checked every finding against the code. They dropped what was already done, corrected changes that would have gone wrong, and ordered the work so that no two packages in the same wave change the same file. On December 17 the lead session added four packages of its own (W4-A to W4-D). They are in this plan too.

Every item is judged by one goal: **A program manager gets their answer from Roundup faster than from their spreadsheet or Outlook, with no training.**

### Words used here

- A **branch** is a separate copy of the code where one piece of work is built. It **lands** when it joins `roundup-v2-ui-ski`, the working branch. The public demo runs `main`, which the lead session updates after its checks.
- A **package** is one piece of work for one developer or agent. Its name (W2-B, for example) is also its branch's name, so a package keeps its name even when it moves to another wave.
- A **wave** is a set of packages that are built, or land, side by side. No two packages in a wave change the same file. A wave starts when the one before it has landed.
- **Effort**: S is a small change on one page. M is a new view, or a flow across two or three pages. L needs new data or new infrastructure. In the table, effort is what is still left to do.

### Where things stand (December 17, 11:05 AM)

- The tip of `roundup-v2-ui-ski` is commit `cd4d1e2`. The public demo runs the same code.
- Both paused branches landed late on December 16. See "Paused work".
- Fifteen branches are open. Most of the work in waves 1 to 4 is already written:
  - committed and waiting to land: W1-B, W1-C, W1-D, W1-E, W2-B, W2-D, W3-C, W3-D, W4-A, W4-B, and part of W1-A and W2-C;
  - still being written: the rest of W1-A (offered shifts), W2-E (approvals), W4-C (admin) and W4-D (Find).
- Waves 5 and 6 are new work. Nobody has started them.
- Some branches started from briefs written before the review. Their entries below say what to change before they land. For example, W2-C stops at what it has built, and W3-D's error page must not promise that work was saved.
- The lead session plans to land everything in flight, run the checks, update the public demo, and then start waves 5 and 6.
- This file is new and not committed. The lead session commits it.

## In one minute

1. **Time off shows up.** A lesson whose instructor is away reads "No instructor, on time off" on every page, and Home counts "Staffing unknown" (rank 1).
2. **One session, one row.** A Salesforce booking and its Outlook or sheet entry show once, as "6 of 8" beside the instructor (rank 2).
3. **"Someone called out."** Pick the person and the day. Roundup lists every lesson they leave and who could cover each, with a reason and one click to assign (rank 3).
4. **One approvals number.** To do, Team availability, Assignments and the menu give the same count, for the manager's own programs only (rank 4).
5. **One line per program.** "Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off" at the top of Home (rank 5).

## Ranked list

Status is what the code does at `cd4d1e2`, plus work waiting on open branches. "Next" names the packages that finish the item. The name in backticks is the item's id, which the packages below use.

| Rank | Change | Who it helps | Effort | Sources | Status |
|---|---|---|---|---|---|
| 1 | Home's morning check counts what is really uncovered: time off, staffing unknown, the next day (`home-morning-check`) | Program manager, Leadership | M | ux#2, ux#3, ux#6, ux#35, ux#36, asks#3, asks#26, benchmark#7, functional#2 | Readiness knows who is away (W1-D, not landed). Time off reaches no status yet. Home has no Staffing unknown tile, and Tomorrow shows only calendar chips. Next: W2-G, W2-A |
| 2 | Each session once on every page, with "6 of 8" on the row that names the instructor (`one-row-per-booking`) | Program manager | M | ux#4, asks#2 | `twins.py` built (W1-E): 80 of 846 sample rows fold. The TV board uses it (W2-D). Other pages still fold ski copies only. Next: W2-F, W3-F, W3-E |
| 3 | Someone called out: one flow from the person to every lesson they leave, and who can cover each (`callout-flow`) | Program manager | M | asks#1, ux#1, ux#15, ux#26, benchmark#2, benchmark#3 | Pieces exist: "Can't make it", ready-made fixes, Assign and publish, and (not landed) Assign from Who's free (W2-B). No single flow. Next: W3-A, W4-E, W2-A |
| 4 | One approvals count, by kind, for my programs, the same everywhere (`one-approvals-count`) | Program manager | M | functional#2, functional#11, functional#29, benchmark#8, asks#19, ux#17, ux#36 | Being written (W2-E). Today To do and Assignments say 3 while Home says 1, and Assignments ignores My programs. The store's own program check: built (W3-G, landed in wave 6). Next: W2-E, W2-A |
| 5 | One line per program for today and the next day; Leadership's whole day on one screen (`per-program-line`) | Program manager, Leadership | M | ux#5, ux#12, asks#21 | `overview.py` built (W1-E), not on Home yet. Conflicts and To do match hits to programs in different ways. Next: W2-F, W2-A |
| 6 | One list of every short volunteer spot, ski included, with This week and Next week (`open-needs-volunteers`) | Volunteer team, Program manager | S | ux#7, ux#20, asks#22 | Built (W2-B, not landed). Home, To do and the TV band don't use it yet. Next: W3-F, W2-A |
| 7 | Who could cover: my program first, a reason beside each name, one click to assign (`who-could-cover`) | Program manager | M | benchmark#3, ux#13, ux#14, ux#34 | Partly built (W2-B, not landed): my program first, its own time blocks, an Assign button. No reasons for the people left out. Next: W3-A |
| 8 | Find: one search box for a person, a booking, a horse, a room or a day (`find-search`) | Program manager | M | lead session, Dec 17 | Started (W4-D) |
| 9 | Say where each source's data stops (`where-data-stops`) | Program manager | S | ux#8, asks#31 | Mostly built (W1-B, W2-B; not landed). The header and the Data page don't show it. Next: W2-F, W2-A, W3-B |
| 10 | Remember View as and My programs between visits (`remember-role-programs`) | Every planning role | M | ux#9, asks#33 | Program pages and Who's free open on my program (W1-B, W2-B; not landed). Nothing is remembered between visits. Next: W2-F, W3-B |
| 11 | Faster first views and a faster Booking page (`speed`) | Everyone, program managers most | M | asks#8, ux#10 | Small start (W2-C). Pages take about 5 seconds the first time and about 3 seconds after a change. Next: W2-H, W2-F, W3-E |
| 12 | Help on every page, and errors that say what to do (`navigation-and-help`) | Program manager, Program lead, Leadership | S | asks#10, asks#27, asks#28, asks#30 | Built (W3-D, not landed). The error page isn't switched on yet and promises too much. Next: W3-D, W4-D |
| 13 | Forecast instructor shortages for each half day of the next 14 days (`shortage-forecast`) | Program manager | S | benchmark#4 | Built (W3-C, not landed). Next: W3-C, W2-F |
| 14 | Ready-to-send asks for IT, the Salesforce admin and HandsOn Connect; one decisions list (`asks-and-decisions`) | Owner, Leadership | S | functional#3, functional#20, functional#30, functional#31, benchmark#36, benchmark#37 | Built (W1-C). Two old copies to replace with links |
| 15 | Read Outlook and the sheets on a schedule, not by a manual refresh (`live-data`) | Program manager | L | functional#7, functional#9, asks#9 | Not done for Outlook and the sheets. Salesforce can already read live (read only, off). Waits on IT and the owner |
| 16 | Stand Roundup up on Azure with sign-in (`azure-standup`) | Program manager, Leadership | L | functional#6, asks#11 | Planned in AZURE_DEPLOY, not stood up |
| 17 | Board cells take their status from this session, never another (`programs-session-bug`) | Program manager | S | ux#24 | Fixed with tests (W1-B, not landed). Home's grid: W2-A |
| 18 | Staff and volunteers see only their own schedule; exports hold no names (`privacy-own-schedule-and-exports`) | Staff member, Volunteer | S | functional#26, functional#27, functional#28, asks#20 | Own schedule done (W1-A, not landed). The reminder list still holds IDs made from names: W2-E |
| 19 | No real names in committed files (`names-out-of-public-files`) | Owner | S | asks#39 | Fixed in the two known files (W1-B). The name scan runs before every push |
| 20 | Public demo: a reset that needs a code, honest notes, docs that match (`demo-guardrails`) | Owner, testers | S | functional#13, functional#14, functional#32, asks#15 | Done (W1-A, W1-C; not landed). The owner adds the secret |
| 21 | The demo's invented week follows today (`sample-follows-today`) | Owner, testers | S | lead session, Dec 17 | Built (W4-A, not landed). Without it the demo is empty after January 4 |
| 22 | Conflicts: a changed hit counts again; decisions stay within my programs (`conflicts-follow-ups`) | Program manager | S | Conflicts review, Dec 16 | Built (W4-B, not landed). The store column: built (W3-G, wave 6) |
| 23 | Closures and red days: a closed room is closed, not double-booked (`closures-and-red-days`) | Program manager, Lodge & operations | M | asks#24, asks#46, asks#47, asks#50, asks#51 | Done (Wave 7c, closed-is-closed): closures, rule `room_closed`, red days and full-lodge days (TO CONFIRM) |
| 24 | Booking opens on Find a time and finds days that are really open (`booking`) | Program manager, Group reservations | M | asks#40, ux#21, ux#22, ux#23, ux#27, ux#37 | Done (Wave 7c): opens on Find a time, on My programs, any program, closed days with their reason. Sundays aren't closed unless a closure says so (owner to decide) |
| 25 | Plain words: no codes or config names on screen (`plain-words`) | Program manager, Program lead | M | asks#29, ux#11, benchmark#35 | Partly done (W1-D, W3-D; not landed). Next: W4-E, W3-B |
| 26 | Add the Program lead role (`program-lead-role`) | Program lead | M | asks#12 | Not done. Later |
| 27 | Program schedules keep your place and open on the right program (`program-schedules-keep-place`) | Program manager, Lodge & operations, Group reservations | S | ux#19, ux#28, ux#29, ux#30, asks#10 | Built with tests (W1-B, not landed) |
| 28 | Calendar cards that read without color, with counts under each day (`calendar-cards`) | Program manager | M | asks#18, benchmark#6, benchmark#23 to #30, benchmark#34 | The Outlook-style calendar landed. Cards and counts: W3-E |
| 29 | Phone: headings fit and NAC's logo stays (`phone-fixes`) | Program manager on the move | S | ux#25, asks#26, asks#38 | Partly done. Next: W3-E, W4-E |
| 30 | Orange means "needs people" only; conflicts look like conflicts (`colors-signal`) | Program manager | S | asks#25, ux#16 | Partly done: the yellow is gone. Next: W4-E |
| 31 | TV board: the same bookings as Roundup, horses only, ski gaps (`tv-board-remainder`) | Display, and the staff and volunteers who walk past it | S | asks#17, functional#30, benchmark#21 | Mostly done and live. Same bookings and horses only: W2-D (not landed). Ski gaps: W3-F |
| 32 | Under sign-in: an admin who can view as anyone, and a record of who did what (`azure-roles-audit`) | Owner, Leadership | M | functional#15, functional#16, asks#13 | Admin mode being written (W4-C). Audit column: built (W3-G, wave 6). A Tester role: later |
| 33 | Undo by status, never by delete; withdraw a published assignment (`undo-by-status`) | Program manager | M | functional#12 | Not done. Later |
| 34 | Timeline bars show problems; labels aren't cut (`timeline-labels`) | Program manager | S | ux#18 | Not done. Later |
| 35 | Lodge turnovers: flag days over the rooms-per-window limit (`lodge-turnover-rule`) | Lodge & operations | S | asks#45 | Done (Wave 7c): 25 rooms in the 6 hours before check-in (TO CONFIRM), set on Conflicts > Rules; the Lodge board and the Big Picture count against the same number |
| 36 | Staff needed from booked counts and each program's ratio (`staff-ratio`) | Program manager | M | benchmark#12 | Not done. Later |
| 37 | Equestrian: horse load, a session view, arena and volunteer rules (`equestrian-load-and-rules`) | Equestrian program manager | M | benchmark#11, benchmark#16, asks#41, asks#42 | Not done. Later |
| 38 | Printable day sheets per program, instructor or horse (`print-day-sheets`) | Program manager, Program lead | M | benchmark#13, asks#32 | Not done. Later |
| 39 | A 10-minute demo script with a reset step (`demo-script`) | Owner | S | asks#36, functional#32 | Built (W1-C) |
| 40 | Re-check only what a change touched (`speed-incremental`) | Everyone | L | asks#8, ux#10 | Not done. Later, behind a test that the answers don't change |
| 41 | Pilot kit: pilot mode, a feedback button, pilot tasks, a results page (`pilot-kit`) | Owner, testers | L | functional#14, functional#17, functional#18, functional#19, functional#34, asks#14 | Not done. Later |
| 42 | More sources: the Salesforce reader on, room mailboxes, GoMeddo, HandsOn Connect (`more-live-sources`) | Program manager | L | functional#8, functional#21, functional#22, functional#23 | The Salesforce reader exists but is off. Waits on access |
| 43 | People keyed by Entra ID, not display names (`people-table`) | Leadership, IT | L | functional#4 | Not done. Later |
| 44 | A daily digest by Teams or email (`digest`) | Program manager | L | functional#5 | Not done. Needs IT's yes |
| 45 | Qualifications with expiry dates (`qualifications`) | Program manager | L | benchmark#5, asks#48 | Not done. No data source yet |
| 46 | Rules that need more data: bookings open Dec 1, school days, shifts against session dates (`data-dependent-rules`) | Program manager | L | asks#43, asks#44, asks#49 | Not done. Data to confirm |
| 47 | Staff padding before and after lessons (`staff-padding-rule`) | Program manager | S | asks#52 | Not done. Later |
| 48 | Sharper availability requests: targets, "prefer", a lock, reminders (`availability-requests-sharper`) | Program manager | M | benchmark#17, benchmark#18 | Partly done. Later |
| 49 | A user guide per role, and the UX "After" times (`docs-guides`) | Owner | M | asks#34, asks#35 | Not done. After wave 6 |
| 50 | Small fixes: group estimates, the calendar count wording, the Staff & hours week, Home's date box (`low-ux-polish`) | Leadership, Program manager | S | ux#31, ux#32, ux#33, ux#38 | Not done. Later |
| 51 | Later calendar and board features (`power-features-later`) | Power users | L | benchmark#1, 14, 15, 19, 20, 22, 31, 32, 33 | Not done. Later |
| 52 | Later decisions that would change "read only" (`later-decisions`) | Owner, Leadership | L | functional#24, functional#25, functional#38, functional#39, asks#16 | Written up in DECISIONS (W1-C). No code until approved |
| 53 | Blocked: the real ski volunteer, CE and Big Picture exports (`blocked-on-files`) | Program manager | L | functional#35, functional#36, functional#37 | Asked for in ASKS (W1-C). Waits on the files |

## Work packages

Rules for every package:

- Change only your package's files. If you need another file, leave an exact note (file, function, what to change) for the lead session.
- CLAUDE.md, README.md and `docs/` belong to the lead session once W1-C has landed. Put the lines they need in your landing commit message, under "CLAUDE.md:" or "Docs:".
- Real data stays on this machine. Roundup writes only to its own store and to export files. No reason for time off, anywhere. Volunteers are counts, never names, on the TV board and in exports.
- Plain words and real plurals. Never signal by color alone. Icons, never emoji.
- Before landing: the full test suite passes, and every page opens in sample and in real mode. For a change to layout, also check a phone-sized screen and the Accessibility & display settings.
- The lead session lands each branch after it has merged the tip, and pushes to `main` after the name scan. Nobody force-pushes.

### Wave 1: land what is built

Starts: now.

**W1-A. Nothing personal for someone Roundup can't match; the demo's reset code; offered shifts that close when filled**
- Status: committed in `w1a-rest` (324f0d3). The offered-shift changes are still being written.
- Items: `privacy-own-schedule-and-exports`, `demo-guardrails`, `tv-board-remainder` (Display caption), `one-approvals-count` (Home's tile), `callout-flow` (offers).
- Left: finish the offered-shift work. An offer closes as "Filled another way" when its shift is filled by other means. The person asked sees "Pick it up" and "No thanks".
- Done when: someone unmatched sees one sentence and never a staff picker; the demo reset needs the code; an offer filled another way disappears for everyone asked (tests).
- Files: `roundup/ui.py`, `roundup/views/home.py`, `roundup/views/my_availability.py`, `roundup/views/my_schedule.py`, `roundup/views/offer.py`, `roundup/views/answer.py`, `roundup/offers.py`, `tests/test_pages.py`, `tests/test_offers.py`.

**W1-B. Program schedules keep your place, open on the right program, and say where data stops**
- Status: committed with tests in `w1b-programs` (2 commits).
- Items: `programs-session-bug`, `program-schedules-keep-place`, `where-data-stops`, `names-out-of-public-files`, `remember-role-programs`.
- Left: merge the tip, run the name scan (it prints file and line only), and land.
- Files: `roundup/views/programs.py`, `roundup/data.py`, `roundup/theme.py`, `roundup/sources/manual.py`, `tests/test_programs_board.py`, `tests/test_equestrian.py`, `tests/test_source_times.py` (new, only if the data changes lack a test).

**W1-C. Asks for IT and others, and the owner's decisions, each in one place**
- Status: committed in `w1c-asks-docs` (8 commits).
- Items: `asks-and-decisions`, `demo-script`, `demo-guardrails`, `later-decisions`, `blocked-on-files`.
- Left:
  - Replace the second copies in `NEXT_PHASE.md` and `RUNBOOK.md` with links.
  - Say which track each ask serves.
  - Add four decisions: Leadership approving availability; My programs for every role; a QR code library for the TV board; and "Can't make it" takes fixed notes only (already decided).
- Files: `README.md`, and in `docs/`: ASKS, DECISIONS, NEXT_PHASE, RUNBOOK, PHASE_1, AZURE_READINESS, AZURE_DEPLOY, SALESFORCE_CONNECT, ARCHITECTURE, DEMO_SCRIPT, FUNCTIONAL_REVIEW and BENCHMARK.

**W1-D. Readiness knows who is away**
- Status: committed in `w1d-calendar` (2 commits). The calendar half of the old W1-D moved to W3-E.
- Items: `home-morning-check` (the logic), `plain-words` (volunteers in full words).
- Left: merge the tip and land.
- Files: `roundup/readiness.py`, `tests/test_readiness.py`.

**W1-E. Twins and program lines, as pure modules**
- Status: committed in `w1e-twins-overview` (8 commits).
- Items: `one-row-per-booking`, `per-program-line`.
- Left: merge the tip and land, before W2-D, so the TV board uses it.
- Files: `roundup/twins.py`, `roundup/overview.py`, `tests/test_twins.py`, `tests/test_overview.py`.

**W2-B. Open needs: every short volunteer spot in one list; assign from Who's free**
- Status: committed in `w2b-needs` (4d091e7).
- Items: `open-needs-volunteers`, `who-could-cover`, `where-data-stops`, `remember-role-programs`.
- Left: check three things, then land: Equestrian spots aren't counted twice, every short ski spot appears once, and no volunteer is named.
- Files: `roundup/needs.py`, `roundup/views/needs.py`, `roundup/planning.py`, `tests/test_needs.py`.

**W2-D. The TV board agrees with every page**
- Status: committed in `w2d-tv` (2 commits).
- Items: `tv-board-remainder`, `one-row-per-booking`.
- Left: land after W1-E. Ski gaps, and removing the board's stand-in fold, are W3-F.
- Files: `roundup/tv.py`, `roundup/views/tv.py`, `roundup/config.py` (TV settings only), `tests/test_tv.py`.

**W3-C. Shortage forecast**
- Status: committed in `w3c-forecast` (3 commits).
- Items: `shortage-forecast`.
- Left: add one test, then land. The test: a moment the staffable-capacity check flags always falls in a half day the forecast marks short.
- Files: `roundup/forecast.py`, `roundup/views/team_availability.py`, `tests/test_forecast.py`.

### Wave 2: land the next three

Starts: when wave 1 has landed.

**W2-E. One approvals count, for my programs**
- Status: being written in `w2e-approvals`. Nothing committed yet.
- Items: `one-approvals-count`, `privacy-own-schedule-and-exports` (reminder list), `who-could-cover` (Coverage names), `one-row-per-booking` (To do).
- Left:
  - One count by kind (answers, time off, hours), for My programs, on To do, Team availability, Assignments and the menu.
  - Drafts, cover requests and picked-up shifts stay out of that number.
  - The reminder list holds no IDs made from names.
  - The store's own program check: built (W6), on once the pages pass team (they do).
- Done when: the same role and programs give the same number on every page (test).
- Files: `app.py`, `roundup/avail.py`, `roundup/todo.py`, `roundup/views/team_availability.py`, `roundup/views/assign.py`, `tests/test_approvals_count.py` (new), `tests/test_todo.py`, `tests/test_availability_requests.py`, `tests/test_exports.py`, `tests/test_pages.py`.

**W3-D. Help beside every title; each role's menu grouped by task; a plain page when something fails**
- Status: committed in `w3d-help` (2 commits).
- Items: `navigation-and-help`, `plain-words`.
- Left:
  - The error page must not say "Your work is saved": nothing guarantees it.
  - Tests must still catch a broken page.
  - W4-D switches the error page on in `app.py`.
- Files: `roundup/help.py`, `roundup/ui.py` (menu only), `roundup/views/conflicts.py` (one line), `roundup/views/health.py`, `roundup/views/prepare.py`, `roundup/views/resources.py`, `roundup/views/sales.py`, `roundup/views/staff.py`, `tests/test_help.py`.

**W4-A. The demo's invented week follows today**
- Status: committed in `w4a-sample-today` (3 commits).
- Items: `sample-follows-today`.
- What it does: the demo's sample moves forward by whole weeks, so it always shows the current week. Without it, the demo would be empty after January 4.
- Left: merge the tip (W1-B also changed `data.py`), check that real mode is unchanged, and land.
- Files: `roundup/sampleshift.py` (new), `roundup/config.py`, `roundup/data.py`, `roundup/sample_store.py`, `roundup/store.py`, `roundup/salesforce/golden.py`, `roundup/salesforce/settings.py`, `tests/conftest.py`, `tests/test_sampleshift.py` (new), `tests/test_conflict_controls.py`.

### Wave 3: land, after wave 2

**W4-B. Conflicts follow-ups**
- Status: committed in `w4b-conflicts` (2 commits).
- Items: `conflicts-follow-ups`.
- What it does:
  - A hit someone marked "not a problem" counts again when it changes.
  - A program manager decides only on their own programs.
  - A move still waiting in another system counts as in hand.
  - Tiles say what they count.
- Left: fix one out-of-date comment (`_span`), merge the tip, and land.
- Files: `roundup/views/conflicts.py`, `roundup/rulesettings.py`, `roundup/fixes.py`, `roundup/ui.py` (two small edits), `tests/test_conflict_controls.py`.

**W2-C. Speed, part 1**
- Status: committed in `w2c-speed` (8406658). The store now works out its fingerprint only after a write, and a timing script measures Home.
- Items: `speed`.
- Left: stop here and land. The bigger savings the review measured are in W2-H and W2-F.
- Files: `roundup/store.py`, `tests/test_perf.py`, `tests/time_pages.py`.

**W4-D. Find: one search box**
- Status: started in `w4d-search`.
- Items: `find-search`, `navigation-and-help` (switching on the error page).
- What: one box that finds a person, a booking, a horse, a room, a vehicle or a day. Results open the same Details as other pages. Also switch on W3-D's error page in `app.py`.
- Files: `roundup/search.py` (new), `roundup/views/search.py` (new), `app.py`, `tests/test_search.py` (new).

### Wave 4: land the admin mode

**W4-C. An admin may view as anyone under sign-in**
- Status: being written in `w4c-admin`.
- Items: `azure-roles-audit`, `find-search` (menu).
- What: on NAC's Azure copy, the owner (Entra app role `Roundup.Admin`) can still view as any role or person, while testers get their own sign-ins. A change is saved as the role viewed, and the audit log marks it "(admin)". A setting turns admin mode off.
- Left: finish, add Find to each role's menu, and land.
- Files: `roundup/auth.py`, `roundup/config.py`, `roundup/ui.py`, `tests/test_auth.py`.

### Wave 5: one truth underneath every page

Starts: when wave 4 has landed. All new work.

**W2-F. One row per booking on every page, and a remembered view**
- Items: `one-row-per-booking`, `per-program-line`, `speed`, `where-data-stops`, `remember-role-programs`, `shortage-forecast`.
- What:
  - The shared page context folds each Salesforce copy into its Outlook or sheet row, once, for every page, and keeps the more cautious status.
  - A click or a conflict mark on a hidden copy goes to the row that stays.
  - The time-block grid pairs bookings the same way. Today it can put one session's sign-ups on another group.
  - Conflicts and Home match hits to programs one way.
  - The first view stops running a rule check it throws away (about 2 seconds).
  - The header says where each source's data stops.
  - Roundup remembers View as and My programs between visits.
- Done when: no booking shows twice on any page (test), and the rule results don't change.
- Files: `roundup/ui.py`, `roundup/twins.py`, `roundup/overview.py`, `roundup/overlay.py`, `roundup/forecast.py`, `roundup/prefs.py` (new), `roundup/views/conflicts.py`, `roundup/views/programs.py`, `tests/test_twins.py`, `tests/test_overview.py`, `tests/test_overlay.py` (new), `tests/test_pages.py`, `tests/test_my_programs.py`.

**W2-G. Time off reaches every page**
- Items: `home-morning-check` (the data part).
- What:
  - Each lesson is marked with who on it is away. Sources: time off in Outlook and on the ski sheet, and time off approved in Roundup. A part day counts only where it overlaps.
  - A lesson whose instructors are all away reads "No instructor, on time off" on Home, Calendar, Open needs, the TV board and To do.
  - The person stays on the lesson, so the time-off conflict still shows.
  - The demo gets one such lesson.
- Done when: the demo lesson reads the same on all five pages, and no reason for time off appears anywhere.
- Files: `roundup/away.py` (new), `roundup/data.py`, `roundup/planning.py`, `roundup/readiness.py`, `roundup/needs.py`, `roundup/sample_store.py`, `data/sample/store_seed.json`, `tests/test_away.py` (new), `tests/test_readiness.py`, `tests/test_needs.py`, `tests/test_store.py`, `tests/test_sampleshift.py`.

**W2-H. Speed, part 2: Booking, heavy libraries, picking up a shift**
- Status: landed Dec 21, 2026. Booking and Sales work on the page's own schedule, with Roundup's plans in it,
  and picking up a shift loads the schedule before it takes the store's lock (wave 5). The chart library and
  the open tab landed with W2-C.
- Items: `speed`, `booking`.
- What:
  - Booking shares the main cache instead of loading everything a second time (about 3 seconds), and builds only the tab that is open.
  - The chart library loads only when a chart is drawn (about 1 second after a restart).
  - Picking up a shift no longer reloads the schedule while it holds the store's lock.
- Done when: the rule results don't change, and the timing script shows the gain.
- Files: `roundup/views/availability.py`, `roundup/views/staff.py`, `roundup/views/resources.py`, `roundup/views/offer.py`, `tests/test_perf.py`.

**W3-A. Someone called out**
- Items: `callout-flow`, `who-could-cover` (reasons).
- What:
  - A new page, reached from Open needs. Pick the person and the days, and Roundup lists every shift they leave.
  - "Mark them out" records one "can't make it" per shift, with no reason, in one step. Time off for those days is optional.
  - Each shift shows who could cover, with a reason, and Assign and publish.
  - Everyone left out has a plain reason, such as "on time off" or "would go over 41 hours this week".
  - It builds on the existing "can't make it" and ready-made fixes, not a new copy.
- Done when: marking someone out lists every shift they leave, and assigning one updates Home.
- Files: `roundup/views/callout.py` (new), `roundup/views/needs.py`, `roundup/fixes.py`, `roundup/rules.py`, `roundup/store.py`, `roundup/views/assign.py`, `app.py`, `tests/test_callout.py` (new).

**W3-E. Calendar cards and phone fixes** (the calendar half of the old W1-D)
- Items: `calendar-cards`, `phone-fixes`, `one-row-per-booking` (the Calendar's switch), `speed` (the calendar library).
- What:
  - Cards keep "Ready" with its icon, and each day gets a count line.
  - Legend chips count and filter what is on screen. A choice of time scale.
  - The Salesforce switch says how many copies it hides.
  - On a phone the toolbar fits on one line and headings wrap.
  - The calendar library loads only when the calendar is drawn.
- Files: `roundup/views/calendar_view.py`, `roundup/access.py`, `tests/test_calendar_view.py` (new), `tests/test_access.py`, `tests/test_branding.py`.

**W3-F. The TV band lists ski volunteer gaps**
- Items: `tv-board-remainder`, `open-needs-volunteers`, `one-row-per-booking`.
- What: the band takes volunteer spots from the same list as Open needs, ski included, as counts. The board's stand-in fold goes. A QR code only if the owner approves a small library.
- Files: `roundup/tv.py`, `roundup/views/tv.py`, `tests/test_tv.py`.

### Wave 6: the pages people use every morning

Starts: when wave 5 has landed.

**W2-A. Home tells the truth**
- Status: landed Dec 21, 2026 (wave 5), except the fit: at 1920x1080 Leadership's grid still needs about
  290 px of scroll, and fitting it means folding To do (the owner decides).
- Items: `home-morning-check`, `per-program-line`, `one-approvals-count`, `programs-session-bug`, `where-data-stops`, `open-needs-volunteers`, `callout-flow`, `one-row-per-booking`.
- What:
  - Tiles: Staffing unknown, and "N on time off" under No instructor (never a separate tile: it would count the same lessons twice).
  - A Next day tab with the same counts.
  - One line per program under To do. Leadership gets every program, and a grid with no scroll inside the page.
  - On duty for My programs. Real plurals everywhere. A calmer layout.
  - Links to Who's free and to "Someone called out".
- Done when: every count on Home equals the list it opens (test), and Leadership's day fits one 1080p screen.
- Files: `roundup/views/home.py`, `roundup/overview.py`, `roundup/todo.py`, `tests/test_home.py` (new), `tests/test_overview.py`, `tests/test_todo.py`.

**W3-B. Closed is closed, and Booking finds real open days**
- Items: `closures-and-red-days`, `booking`, `lodge-turnover-rule`, `where-data-stops`, `plain-words`, `remember-role-programs`.
- What:
  - A room closure is its own kind of entry, never one side of a double-booking.
  - Red days and full-lodge days come from settings, marked TO CONFIRM.
  - The lodge turnover limit becomes rooms per turnover window.
  - Booking opens on Find a time, searches any program, starts on My programs, and shows closed days with the reason.
- Files: `roundup/rules.py`, `roundup/catalog.py`, `roundup/rulesettings.py`, `roundup/rules_catalog.toml`, `roundup/config.py`, `roundup/booking.py`, `roundup/sources/outlook.py`, `roundup/views/availability.py`, `roundup/sample_data.py`, `roundup/sample_store.py`, `data/sample/`, `tests/test_rules.py`, `tests/test_booking.py`, `tests/test_catalog.py`, `tests/test_parsers.py`, `tests/test_sampleshift.py`.

**W3-G. Store follow-ups**
- Status: built Dec 22, 2026 (wave 6, `w6-store-follow-ups`); the pages pass their team to the store.
- Items: `one-approvals-count`, `conflicts-follow-ups`, `azure-roles-audit`.
- What:
  - The store itself refuses an approval outside the manager's programs.
  - Reviews of conflicts get a proper column for what the reviewer saw.
  - The audit log gets a column that marks a change an admin made.
  - Older store files keep working.
- Files: `roundup/store.py`, `tests/test_store_rights.py` (new).

**W4-E. Colors, NAC's logo on phones, no codes on screen, "Mark out"**
- Items: `colors-signal`, `phone-fixes`, `plain-words`, `callout-flow`, `navigation-and-help`.
- What:
  - Orange means "needs people" only. A conflict has its own look.
  - NAC's logo stays on a 380-pixel screen.
  - A test scans every page for codes and settings names.
  - Details gets a "Mark out" button that opens "Someone called out", and that page joins the planning roles' menus.
- Files: `roundup/ui.py`, `roundup/theme.py`, `roundup/access.py`, `tests/test_branding.py`, `tests/test_access.py`, `tests/test_plain_words.py` (new).

### Not in a package yet

Ranks 15, 16, 26, 33, 34, 36 to 38, and 40 to 51 wait for one of these:

- an owner decision;
- access from IT or a vendor;
- new data;
- a later plan.

## Paused work

Two agents were paused on December 16 with unfinished branches. Both were resumed and landed late that afternoon. Neither branch has anything left that isn't already on `roundup-v2-ui-ski`.

| Branch | Decision | Why |
|---|---|---|
| `conflicts-bluf`: the Conflicts control center | Treat as merged. Don't resume the agent. | Landed as 50315a1, then a77c53d (only a rule's own team or Leadership clears its hits; no notes about people's time) and 25a35da (the menu badge counts what the page counts). The owner's decision on who may act is in CLAUDE.md. What is left, including one out-of-date comment, is W4-B. |
| `home-todo`: Home's To do and shift offers | Treat as merged. Don't resume the agent. | Landed as aba0429, with 5905696 and ef6945a. A volunteer who picks up a spot is never named or listed as staff. Someone who said no is never offered that shift again. "Can't make it" takes only a fixed note. What is left: offers that close when filled another way (W1-A), To do's own ski fold (W2-E), the reload under the store's lock (W2-H), and Leadership's count per program (W2-A). |

Their worktrees (`.claude/worktrees/agent-a1098b5605273e025` and `.claude/worktrees/agent-aadb9d11c25b5bd25`) can be removed when the owner agrees.

## Not doing now

- **Finish the Conflicts control center** (asks#4, asks#5, asks#23). Done: it landed. Follow-ups are W4-B.
- **Finish Home's To do and shift offers** (asks#6, asks#7, benchmark#9, benchmark#10). Done: it landed. Follow-ups are in W1-A, W2-E, W2-H and W2-A.
- **Two browsers share the demo** (functional#1, run B). Done, and a test covers it.
- **Turn runs B, D, E and J into tests, as an item of its own** (functional#33). Done in W1-A. Run J's reminder-list check stays marked "expected to fail" until W2-E.
- **Accessibility: keyboard, focus, contrast, large text** (asks#37). Done. The Ready mark on calendar cards is in W3-E.
- **"Changes here are private" on Assignments** (functional#10). Done, with a test.
- **"The TV board reloads every 5 minutes"** (benchmark#38). Not accurate: it reloads every 15 seconds. W1-B fixes the help text and W1-C the benchmark doc.
- **Key a cache on the store's version number alone** (speed). A demo reset, or the next day's shared demo, starts again at version 0, so such a cache would show old answers. W2-C keeps the answer inside each store, which is safe.
- **Save rule results with each refresh** (speed). The results depend on today's date and on the rule settings, and sample mode has no refresh step. W2-F removes most of the cost another way.
- **A new module just for "who could cover"** (who-could-cover). It would be a fifth copy of the same list. W3-A builds on the ready-made fixes.
- **Count drafts, cover requests and picked-up shifts as approvals** (one-approvals-count). They are actions with their own words. A picked-up shift never waits for anyone. Mixing them made the number mean nothing.
- **Leadership approves availability** (one-approvals-count). Leadership has no approve right today. It is an owner decision, listed in DECISIONS.
- **One menu for every role** (navigation-and-help). Each role keeps its own pages; W3-D only names the groups by task.
- **Questions in place of page titles** (navigation-and-help). The page name stays the title, which the tests rely on. The question sits under it.
- **A separate "Instructor on time off" tile** (home-morning-check). It would count the same lessons as No instructor a second time. W2-A shows a line under that tile instead.
