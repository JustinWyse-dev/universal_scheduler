# NAC Roundup

Every National Ability Center schedule in one place: Outlook shared calendars, Salesforce
offerings, Booker25 lodge stays, Salesforce group estimates and the Ski & Snowboard sheet, merged into
one hub that flags scheduling-rule conflicts before they happen, and a place to plan the few things
Roundup keeps itself (who's assigned, duties, weekly hours and time off, the horse roster).

This is a **demo**. It never creates, edits or deletes anything in Outlook, Salesforce, GoMeddo,
HandsOn Connect, Google or Metabase, and it has no login yet (a "View as" selector simulates roles).
Its own plans live in one file on this computer (`data/raw/roundup.db`). In sample mode they live in
one shared copy in memory instead: everyone using the demo sees the same changes, and it starts over each
night and whenever the app restarts or loads new code.
Who it's for, and how it will read Salesforce live, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Running it day to day (start, refresh, change a rule, fix the usual problems) is in
[docs/RUNBOOK.md](docs/RUNBOOK.md); connecting Salesforce, with the go / no-go checklist, is in
[docs/SALESFORCE_CONNECT.md](docs/SALESFORCE_CONNECT.md). A 10-minute demo of four everyday tasks on the
sample data is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md). Putting NAC's internal copy on
Microsoft Azure (a container, a data share and Microsoft sign-in with roles) is in
[docs/AZURE_DEPLOY.md](docs/AZURE_DEPLOY.md). What Roundup still needs from NAC IT, the Salesforce admin
and others, ready for the owner to send, is in [docs/ASKS.md](docs/ASKS.md); the decisions the owner
still has to make, each with what Roundup does until then, are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Pages

The menu is in the sidebar, beside the page on a computer and behind the menu button on a phone. Each role
sees its own pages first, grouped by task under **Today**, **Fix**, **Plan** and **People** (a program
manager has all four; a staff member **Today** and **Plan**), and every other page under **More pages**.
A page a staff member or volunteer never needs (Assignments, Staff & hours and the like) isn't in their menu,
and its address shows only who the page is for, with a link to Home.
Every page has **Help** beside its title: what the page answers, what to do there, where its data comes
from, and what the colors and marks mean.

| Page | What it's for |
|---|---|
| Home | The day at a glance. Every role starts with **To do**: what's waiting on them, most urgent first, each with the button that does it (a shift to confirm, an open shift offered to them with **Pick it up**, this week's conflicts that are theirs to decide, answers to approve); whoever offered shifts then sees **Shifts you offered**, with where each one stands. A program manager and Leadership then read one line per program ("Recreation today: 8 lessons · ✕ 1 needs an instructor · ✓ 6 ready · …"), each count opening what it counts. A row of numbers for the day, chosen per role (for a program manager and Leadership: no instructor, with how many of those are on time off under it, what needs people, conflicts, staffing unknown and answers to approve; lodge, groups and the volunteer team their own), each opening as many as it says. Filters: calendars, **Timeline** / **Time blocks** / **List**, **Only what needs attention**, and **Whole center** for a program manager (who starts on their own program). Beside the schedule (under it for Leadership, whose day takes the page's width), the three things that most need attention (each with a suggested fix), who's on duty (with **Who's free** and **Someone called out** for the roles that assign) and how availability requests are going. **Tomorrow** (the next day's numbers, counted as today's are), **Who's working** and **Vehicles & rooms** are tabs under it. A staff member or volunteer gets **My day** instead: their To do first, then their day and the next 7 days |
| Calendar | Outlook-style Day, Work week, Week (default), Month and Agenda, with "My calendars" down the side (click anywhere on a row to switch that calendar on or off; "All calendars" and each group's own row, such as "Programs · 5 of 9 on", switch a whole group at once), a small month (conflict days underlined), search and more filters. Several events at the same time on one calendar (a morning of ski lessons, a night of lodge rooms) show as one counted block; click it to list them |
| Program schedules | Each program laid out the way its team works, picked from the list of programs down the side (a drop-down on a phone): the Ski & Snowboard section (for a program manager and Leadership first the **Audit**: Salesforce's ski bookings checked against the ski sheet lesson by lesson, each problem with how to fix it and where, then what changed since a time you pick; then the Day board with what Salesforce has booked beside it, a Tomorrow button and the day's flex and offsite lessons, the Week, the Season by week, volunteer shifts, CE trainings, the team's calendar and, for the managers, **Lesson coverage**: the coverage sheet's requests), the Equestrian session sheet (each day as the sheet lays it out with GoMeddo's readiness, horses, volunteer spots, and the sheet against Outlook and against GoMeddo), the SLC School District term, Groups & Military (the Big Picture plan against what's reserved, by group and by night), the Lodge (rooms by night, the day's turnovers against what housekeeping can turn, the plan by night), Interns (each intern's shifts and duties by day, with hours against their limit), vehicles and volunteers by day, and a week of cards for every other program. Click (or tab to and press Enter on) any lesson or booking on a board for its details |
| Ski lessons | For ski instructors, on a phone (`/ski-instructor`, or `?view=ski-instructor`): the days that need an instructor, shifts to pick up on the lesson coverage sheet, and each day's lessons, or **My days** for your own. Read-only: nothing on it changes anything. In a staff member's Today menu; not for volunteers |
| My schedule | One person's next two weeks, day by day (lessons, groups, shifts, duties, time off), each a tap from its details, with **Confirm** or **Can't make it** on each shift (no reason asked; "Can't make it" takes them off it, so it needs someone again), or **Confirm all** for the lot; a booking during time off says a program manager will find cover instead; their week's hours, Monday to Sunday, and the hours they're usually available; **Ask for time off** for one day or several (never asks why) for a program manager to approve; and a calendar file (`.ics`) to add to Outlook or a phone. A staff member sees their own; other roles pick a person (the picker starts empty; a program manager's own programs first) |
| My availability | Where an instructor or volunteer sends their availability: what they've been asked for (each with its dates, due date and status), a week of **Morning / Afternoon / Evening** boxes to tick for those dates or for their regular week, dates they can't make it, and **Nothing has changed** in one click. Only what you change is sent: a day you leave keeps its exact hours, a booking the new hours would leave out is listed first, and an answer with no hours at all is sent only after a yes. An instructor's answer waits for their program manager; a volunteer's counts straight away. Beside it: their regular week on file and what they've sent |
| Team availability | For program managers and the volunteer team: **Requests** (ask instructors or volunteers for a set of dates with a due date, then follow each request's progress: sent, waiting for approval, not yet; instructors by name, volunteers as a count of who hasn't answered: the volunteer team reminds them from HandsOn Connect, as Roundup has no HandsOn Connect IDs and no list to download), **To approve**, **Coverage** (first, the half days of the next 14 days with more lessons booked than instructors free, worst first, each opening its lessons; then how many are free each morning, afternoon and evening, gaps marked, starting today or on the first day asked for, and saying so when nobody has answered yet) and **Weekly hours** (hours on file, time off coming up, instructor levels) |
| Open needs | Everything that still needs an instructor, staff, volunteers or a horse, by day, with **Who could cover** for each staffing need (people already at work and free first, then people who would add hours, those within their weekly hours first; volunteers are counted, never named), and **Who's free** for any time block and program (with each person's instructor level; a staff member sees names only). A program manager can assign someone from there, or **Offer this shift**: it shows at the top of each person's Home with **Pick it up**, and the first to confirm gets it, once Roundup has checked they're still free. Volunteer spots are offered to the volunteers free then, counted, never named. **Volunteers** (the volunteer team's first tab): every lesson and program that still needs volunteers in the next two weeks, how many spots and how soon, with a link to make the HandsOn Connect file; a program manager sees and offers their own programs' spots |
| Someone called out | For program managers and Leadership, when a staff member can't come in: pick them and the days, and Roundup lists every shift they leave. **Mark them out** takes them off each one at once (no reason asked), with time off for those days if you tick it; each shift then lists who could cover it, with **Assign**, and why each other person can't (time off, another booking then, their weekly hours or days off). Open needs links here. A staff member free for an open shift can say **I can take this** on Open needs, and a volunteer **I can help** in a spot's details; the managers see it on Home's To do |
| Assignments | Planning, for program managers: **Needs someone** (assign a person or horse, picking from who's free), **Duties** (barn chores, opening, schooling, trainings; once or repeating; a manager's own programs), **Horses** (the roster, lesson limits, a horse out for rest or the vet; with Equestrian in their programs), **Drafts** (each with the conflicts it would cause; publish, or discard) and the **Change log**. Every choice shows what it would break before it's added. Other roles see published plans, read-only |
| Prepare files | Import files a person checks and uploads; Roundup never sends anything itself. **Volunteer occurrences** (a pilot: HandsOn Connect occurrences for Equestrian lessons that need volunteers, in the volunteer team's own import template), **GoMeddo schedule** (set up a season of blocks, or clone a week, with blackout days) and **Change requests** (capacity drops, staff and horse swaps, attendance, for the Salesforce admin to apply). Each file is previewed, then checked (sources under a day old, no conflicts in its rows, every row fits the template), then made as a CSV with a manifest (SHA-256, sources, an upload-by time). IDs and initials only; delete each after upload, never email it. **Files made** lists them |
| Booking | Opens on **Find a time** (open time blocks for a program, all of a department's programs or any program, group size and support level, open ones first, with the reason each closed block is closed; it starts on My programs) and has **Build a group schedule** (a draft day for a group, checked against every rule; an activity that doesn't run on its dates is left out, with when it runs). Both count what's published in Roundup (drafts too, for a role that publishes them) and time off approved there, never offer a block that has already started, and never offer a closed day (a holiday such as Christmas Day, or a closure on the calendars), saying why |
| Sales | Open spots and classes to push from Salesforce offerings, group follow-ups by stage, organizations to invite back, and open times for groups (Booking's own answer); all counted from now, so nothing that has started is for sale |
| Conflicts | First, how many conflicts are yours to decide and whom the rest wait on; then every rule hit with its evidence, a suggested fix and who decides it, with the rule's source once NAC has confirmed it. Show conflicts, checks or **approved exceptions** (the role the rules catalog names can approve an exception: it stays listed, marked Approved, and can be withdrawn); dismiss false positives for the session; pending holds and requests; **Salesforce vs calendar** (Recreation classes sold in Salesforce with no Adventure Schedule entry, sign-ups first, and calendar sessions with no Salesforce offering); a meeting agenda |
| Staff & hours | Weekly hours scheduled on the shared calendars, each person's instructor level, days off, flags against the staffing rules; tick a person in the table to see their week, day by day. Staff only: volunteers are counted, never listed |
| Vehicles & rooms | Vehicles, bookable rooms and lodge rooms on a timeline, with anything double-booked marked and a Details button for each booking involved. A closed room ("CLOSED - MPR2: floor refinishing") is a grey "Closed" bar, never a double-booking, and a booking in it is marked "In a closed room" |
| About the data | When each source was last read ("Out of date" when it's old or a read failed), what was loaded, what couldn't be read, and what still needs confirming, in plain words; setting names, files and commands are in a closed box for the Roundup administrator |

Click any event for its details: when, where, staff and volunteers, roster or sign-up counts, any
conflicts with a suggested fix, **Who needs to know**, and links to the source and to the program's own
schedule. Tables of events work the same way: tick a row to open it. Every filtered view can be
downloaded as CSV or `.ics`.

**Finding your way around**

- **Needs attention** runs under the header on the planning pages (Calendar, Program schedules,
  Assignments, Staff & hours, Vehicles & rooms) for the roles that plan: conflicts and open needs on the
  day you're looking at, with a link to each. Home has its own.

- **View as** (sidebar) shows what each role looks at first and may change. A program manager picks
  their program, and Program schedules opens on it. A link can pick the role: add `?as=manager` (or
  `staff`, `volunteer`, `volunteers`, `lodge`, `groups`, `leadership`, `display`) to the address. On
  NAC's Azure copy there is no "View as": each person signs in with their NAC Microsoft account and
  their role comes from Microsoft Entra ([docs/AZURE_DEPLOY.md](docs/AZURE_DEPLOY.md)). This browser
  remembers the role and My programs for next time (cookie `rb_view`: those two only, never a name); a link
  that picks a role still wins, and the TV board's Display role is never remembered.
- **Drafts and publishing.** A plan made on Assignments starts as a draft (✎) that only program managers
  see, with its conflicts shown on Assignments and Conflicts. Publishing shows it to everyone in Roundup:
  Home, Calendar, My schedule and the TV board. It never changes Outlook or Salesforce.
- Home, Calendar and Program schedules share one day. It's kept in the address bar (`?day=2026-12-12`),
  so Back, refresh and a copied link all return to the same day.
- Home is the app's own address (`/`). `/home` opens it too, for typed links and old bookmarks.
- Colors group related calendars into seven families (Ski & Snowboard and Competition are both navy;
  camps, community, school district and groups are all violet). The calendar name is on every event, and
  the checkboxes under "My calendars" double as the color key. See `docs/BRANDING.md`.
- **Accessibility & display** (a button in the sidebar on every page) holds every
  display setting; see below. The data source switch is tucked under **Data source** in the sidebar.

**Accessibility & display**

| Setting | What it does |
|---|---|
| Text size | Default, Large (125%) or Extra large (150%): every page, the calendar and the charts |
| Show schedules as | Charts or Lists. Automatic shows lists on phones and at extra-large text, timelines and charts otherwise. Lists read well with a screen reader |
| Layout | Phone or Computer. Automatic guesses from the device; tablets get the computer layout |
| Calendar spacing | Roomy (default): in Week and Work week each day keeps room to read and one event shows per time, with "+N" listing the rest (the calendar scrolls sideways if the screen is narrow); Day shows up to four side by side. Compact fits the whole week on screen |
| Dark mode | Light text on a dark background (the page reloads to switch) |
| High contrast | Black and white text, 2px borders, underlined links. On by itself when the device asks for more contrast |
| Easier-to-read font and spacing | Atkinson Hyperlegible, more space between letters, words and lines, no all-capitals |
| Bigger buttons and links | Everything you can tap at least 44px tall. Always on for touch screens |
| Reduce motion | No animations. On by itself when the device asks for less motion |

The settings are saved in a cookie in this browser (`rb_access`, settings only, nothing else) and are
never sent anywhere. Windows contrast themes, the browser's zoom and screen readers work as well:
the first press of Tab offers **Skip to the page**, every page has one heading at the top level and
headings for each part that never skip a level, icon-only buttons have spoken names, charts have a
text description and the same numbers in a table, labels wrap instead of being cut off, and the
program boards are labeled tables you can reach with the keyboard.

**On a phone** the sidebar folds away, the header and filters stack, rows of numbers sit two to a line,
Home shows the day as a list, Calendar opens as a list with its search and filters in a fold-out, and
the program boards scroll sideways with the first column kept in view.

## Run it locally (Windows PowerShell)

You need Python 3.11 or newer. From the repository folder:

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

Then open http://localhost:8501. Stop the app with Ctrl+C in that window.

If a `.venv` folder already exists, skip the first command.

## Data modes

The app has two modes, set by the `DATA_MODE` environment variable (or `DATA_MODE` in
`roundup/config.py`):

| Mode | Reads | Notes |
|---|---|---|
| `real` | `data/raw/` | Real NAC snapshot. Stays on this machine; `data/raw/` is git-ignored. |
| `sample` | `data/sample/` | Invented names and bookings shaped exactly like the real snapshot. Safe to share. |
| `auto` (default) | `data/raw/` if it has a snapshot, otherwise `data/sample/` | |

If `data/raw/` is missing, the app falls back to sample mode automatically and shows a
**Sample data** banner. When real data exists, the sidebar also has a **Data** switch between the two.

Force sample mode for one session:

```powershell
$env:DATA_MODE = "sample"; .\.venv\Scripts\streamlit.exe run app.py
```

Go back to automatic:

```powershell
Remove-Item Env:DATA_MODE
```

Regenerate the sample data (it is seeded, so the result is the same every time unless you change
`SAMPLE_SEED` or `SAMPLE_ANCHOR_DATE` in `roundup/config.py`):

```powershell
.\.venv\Scripts\python.exe -m roundup.sample_data
```

## Refresh the real data (/refresh-data)

Real data is pulled by Claude Code, not by the app. In Claude Code, in this folder, with the
Microsoft 365 and Metabase connectors connected, run:

```text
/refresh-data
```

or with a custom window (days back, days ahead):

```text
/refresh-data 7 56
```

It pulls the shared Outlook calendars and three Metabase tables (Salesforce offerings, Booker25 lodge
stays, Salesforce group estimates) into `data/raw/staging/`, then builds the snapshot with:

```powershell
.\.venv\Scripts\python.exe -m roundup.refresh --start 2026-11-30 --end 2027-01-04
```

The app notices new files and reloads on its own; the header shows **Data as of** the refresh time.
The full procedure, including exactly which fields are kept, is in `.claude/commands/refresh-data.md`.

Sources that aren't in Metabase (HandsOn Connect volunteer shifts, a Groups & Military spreadsheet)
can be dropped as CSV or Excel into `data/raw/manual/`. File-name patterns and column mappings are in
`MANUAL_SOURCES` in `roundup/config.py`.

### Program schedule files

**Ski & Snowboard sheet** (one tab per day). The team keeps it as a Google Sheet. Download it as
Excel (File > Download > Microsoft Excel) and import it with:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski "C:\path\to\26-27 SCHEDULE.xlsx"
```

Only cleaned rows are written, to `data/raw/ski_schedule.csv`; the workbook itself is not copied. The
import ends with a line on how the sheet lines up with Salesforce. **Import again whenever the sheet
changes:** instructors come from the sheet, and the app only knows what the last import held (the ski
board shows when that was). What is kept, and what isn't:

| On the sheet | In the app |
|---|---|
| Participant names in lessons | Initials only (`Ski lesson · J.S.`) |
| Equipment and support notes (bi-ski, mono, slider, VI…), volunteer numbers | Dropped |
| (r) | "Requested this instructor" (★ on the board) |
| (m), (f), (c) | "Instructor preference on file: check the ski sheet before reassigning" (◆); which preference, and why, is not kept |
| Resort codes DV, CY, BR | Lesson marked offsite "At Deer Valley" etc. |
| M/U, CXL, Sess, SB | Make-up note, cancelled, session lesson, snowboard lesson |
| Team or group rosters in the side columns | A head count on that program ("10 on the roster"); names are never stored, and unlabeled or "… STAFF" lists are skipped |
| FLEX rows | Flex instructors get their own section on the board; one with nothing assigned is **on call** |
| Rows with no instructor | "Needs an instructor" row at the top of the board, and an item on Home |

**Ski volunteer shifts and CE trainings** (counts only). Download the front-of-house tab, the
back-of-house sheets and the CE training sign-up sheet as Excel, and import each:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-volunteers "C:\path\to\front of house.xlsx"
```

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-ce "C:\path\to\CE sign-ups.xlsx"
```

Each keeps only the date, shift, role and how many spots are needed and filled (or a training's seats
and sign-ups). A sheet that lists one name per row is counted, and the names are dropped before
anything is written. A volunteer import replaces only the days and areas it covers, so front and back
of house can come in separately. Until a file is imported, its tab says what's needed. The exact
columns are TO CONFIRM once the real exports are in hand.

**Ski check-offs, lesson coverage and Salesforce's ski daily log** (for the Audit and Who could cover).
Import the check-off document and the lesson coverage sheet after a refresh (both match names to the staff
list; a name that matches nobody is only counted, and the coverage sheet's reasons are never read):

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-checkoffs "C:\path\to\check-offs.xlsx"
```

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-coverage "C:\path\to\lesson coverage.xlsx"
```

Salesforce's "Ski and Snowboard daily log" comes in only where lesson-by-lesson matching is on (see "How ski
lessons line up with Salesforce" below); elsewhere it says matching is off and imports nothing. Before the
first import, `.\.venv\Scripts\python.exe -m roundup.profile_exports "<folder>"` describes the exports
without writing a name. Each import prints counts only; the ski sheet and the daily log also keep a dated copy
in `data/raw/snapshots/` (What changed), deleted after 30 days.

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-bookings "C:\path\to\daily log.xlsx"
```

#### The TV board

The screen upstairs shows today's lessons: open the app's address with `?board=ski-tv` at the end
(for example `http://localhost:8501/?board=ski-tv`); `?board=tv` is every program, for a lobby screen. It
has no menus and nothing to click, and is built for a 1920×1080 screen read from across the room: time,
lesson, instructor, rider initials or a group's head count, and where (offsite lessons marked). Lessons
starting soon are highlighted, lessons that need an instructor are pinned at the top, and flex and
on-call instructors are along the bottom.

- It always shows now: today, on Utah's clock, in both modes. A day in the address (`?day=`) never moves
  it. Once the day's last lesson is over it shows the next day with lessons within
  `TV_LOOK_AHEAD_DAYS` (7), labelled "Tomorrow" or "Next".

- It's live. It pages through the day by itself (`TV_PAGE_SECONDS`) and reloads the schedule, with
  Roundup's published plans, every 15 seconds (`TV_REFRESH_SECONDS`) without reloading the page. Under
  the clock, "Live · refreshed" gives the time of the last reload, and "Last change in Roundup" the time
  of the last change made in Roundup today. With reduce motion on (the app setting, the screen's own
  setting or `&motion=reduce` in the address) it steps from page to page instead of scrolling.
- While it is up, the board marks what changed for a few minutes (`TV_UPDATED_MINUTES`): "Just updated" on a
  lesson or shift that changed (its time or place too) or is new, and one line for what left and why
  ("Cancelled", "Moved: …, now Tomorrow 10:00 AM", "Off the schedule"; on the band "Just filled" or "No longer
  needed"), never who made the change. A change made in Roundup is on the wall at its next reload. A board
  opened fresh (or after midnight, or after the sample starts over) marks nothing.
- It stays up on its own. After Roundup is updated it switches to the new version by itself. A reload that
  fails keeps the last board on the wall, and a board that has stopped reloading (the server or the network
  is down) says "Not refreshed since 4:25 PM" in place of "Live · refreshed", and comes back by itself once
  it can. On a TV, Streamlit's own "Connection error" box never covers the board.
- Where each visitor has a sample of their own (`ROUNDUP_DEMO_STORE=private`), the TV says so under the
  clock: changes made in another browser don't reach it.
- `?board=ski-tv` is Ski & Snowboard only: the ski sheet's lessons, never the department's other bookings,
  today's with no instructor first, each with its type and, offsite, its resort. On top, a red band lists the
  days of the next two weeks that need an instructor, one line a day ("Thu Dec 31 · 3 lessons need an
  instructor · AM 2, PM 1"), then a quieter line of lessons requested (waitlisted on Salesforce's ski lesson
  offerings: offerings, not people). It has no Shifts to pick up band and no volunteer count.
- **Shifts to pick up** (`?board=tv`), under the lessons: what still needs an instructor, staff or volunteers in the
  coming days, counted, and whom to ask: the volunteer team for volunteer spots, a program manager for an
  instructor or staff. A shift a program manager offered in Roundup says "Offered on Home", never to whom,
  and leaves the list once someone takes it; only then does the band say the people asked pick it up on
  their Home page. It also counts the ski team's front- and back-of-house shifts still short of volunteers
  ("Needs 2 volunteers · Tomorrow morning"), never naming anyone. The footer counts lessons and trainings
  apart.
- It says when the ski sheet behind it is older than `TV_STALE_MINUTES` (real data only). The sample's
  "as of" (midnight today) isn't shown, so a live board never looks old.
- Only instructor names, rider initials and horse names appear: never notes, support needs, other
  equipment or contact details, and volunteers are counted, not named. A horse is named only if it is on
  the horse roster.
- Each booking shows once, as on every other page: a Salesforce offering and its Outlook or sheet entry
  are one row (the one that says who teaches), with the more cautious status of the two.
- With an offered shift on it, the band gives the short address of Roundup's Home to type into a phone:
  the address the board is open at, or `ROUNDUP_TV_HOME_ADDRESS` where a proxy hides it. On NAC's own copy
  without sign-in it shows only the setting, so a lobby screen never advertises an address that opens
  Roundup with no login.
- "View as: Display (TV board)" shows the same board inside the app, live, as the wall does.
- On NAC's own copy, with sign-in on, the board's address asks for a sign-in like every page. The screen
  signs in with the display account (the Display (TV board) role). A browser with nobody signed in, or
  someone without a Roundup role, sees only the sign-in notice.

#### How ski lessons line up with Salesforce

Two sources describe the same ski lessons, and neither has the whole picture:

| | Knows | Doesn't know |
|---|---|---|
| Salesforce (through Metabase) | What is booked: each lesson type per half day, its spots, sign-ups and waitlist | Who teaches. It never lists an instructor |
| The ski sheet | Who teaches each lesson, flex instructors, who is off | Spots and the waitlist |

Nothing this hub may read links one booking to one row on the sheet (that would take participant
records), so `roundup/skisync.py` matches them by **day and half day** and compares totals: people
booked in Salesforce against people in lessons on the sheet.

- **Ski & Snowboard schedule**: the daily board starts with a "Booked in Salesforce" row (✔ the totals
  match, ⓘ the sheet has more, ⚠ Salesforce has bookings the sheet doesn't show). The Week tab
  has both counts per day. The managers' **Audit** tab matches lesson by lesson, on a keyed code made from
  each participant (never a name), in sample mode, or once the owner turns it on
  (`ROUNDUP_SKI_AUDIT_PARTICIPANTS=1` with the host secret `ROUNDUP_MATCH_KEY`) and Salesforce's ski daily log
  is imported; until then it shows these half-day totals, with every lesson type and its spots.
- **A Salesforce lesson's pop-up** shows who the sheet has teaching that half day, instead of
  "nobody assigned".
- **Home and Calendar show each lesson once.** On days the sheet covers, they show the sheet's lessons
  (with the instructor) and leave out the Salesforce copy. On days the sheet doesn't reach yet, they show
  what is booked in Salesforce. Calendar has a "Salesforce ski sign-ups" switch to see both.
- **Needs attention** lists a half day where Salesforce has more people booked than the sheet has in
  lessons. The sheet having more is normal (make-ups and late bookings), so it is only noted.

A Salesforce offering whose name starts with `CXL` is shown as cancelled. The number of cancelled
bookings on an offering is only a note: the offering itself still runs.

**Equestrian session sheet** (one tab per week; the `MASTER` tab is the template and is skipped). The
team keeps it as a Google Sheet. Download it as Excel and import it with:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule equestrian "C:\path\to\Winter 1.xlsx"
```

Only cleaned rows are written, to `data/raw/equestrian_schedule.csv`. Import again whenever the sheet
changes. What is kept, and what isn't:

| On the sheet | In the app |
|---|---|
| Participant (a rider's name) | Initials only (`Private lesson · J.S.`); an empty one is "open". Group lessons show a rider count |
| Participant (a group's name) | Kept, with any head counts after it dropped (`EAL · Sample Rehab Partners`) |
| Staff | Instructors' first names. A note in that column (`*…`) is dropped. When exactly one person on the NAC Equestrian calendar has that first name, the lesson shows that person |
| Horse | Kept: horses are resources, with their own board and the horse double-booking check |
| Vol. Need, Vol. Time | Roles (Leader, Sidewalker, Spotter, shadows, EAL assist) and the volunteer time |
| Volunteers assigned | Counted (how many spots are filled); names and numbers are never read |
| Notes (both columns) | Dropped: they hold support, medical and personal details |
| MOD: in the time column | Manager on duty for the day |
| `Blocked …` as the participant | Time held |

Times on the sheet have no AM/PM: 8 to 11 are read as morning, 12 as noon, 1 to 7 as afternoon and
evening. The sheet sets its own times, so its lessons carry no program code and skip the time-block
rules.

The sheet and the **NAC Equestrian** Outlook calendar both hold the groups. `roundup/eqsync.py` pairs an
Outlook group with the sheet's line for it (same day, a shared name or overlapping times): the pair
shows once, as the sheet's line with the Outlook link and, when Outlook has other times, a note. The
Equestrian page's **Does it match?** tab (for the roles that plan) lists where the two differ, for the
days the Outlook pull covers, each with its next step in words; the pairs that agree fold under "Show the N
that match". Meetings, barn chores and closures on the Outlook calendar aren't compared.

The same tab lines the sheet's lessons up with GoMeddo's (same day and title): times differ, or on one
side only, with GoMeddo's readiness and a check when GoMeddo names another instructor. GoMeddo colors
lessons by readiness; Roundup says each in words with its own icon (✓ Ready,
◐ Partly ready, ⚠ Needs work, ○ Open, ■ Unavailable), so nothing depends on color.

**Big Picture plan** (Groups & Military and Adventure's planning workbook). Download it as Excel and
import it with:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule bigpicture "C:\path\to\Big Picture.xlsx"
```

Only group (organization) names, dates, head counts and lodge room counts are kept, never a person, a
contact or a note; they go to `data/raw/big_picture.csv`. The workbook's layout is TO CONFIRM, so the
reader takes either a table (Group, Arrive, Depart, People, Rooms) or a calendar grid (dates across the
top, a group's name in each day's cell). `roundup/groupsplan.py` compares it with what's reserved: each
group as booked, a Salesforce estimate only, or not booked yet (with a note when the head counts
differ), and lodge rooms each night against Program rooms reserved in GoMeddo.

**SLC School District term** is a hand-kept CSV, `data/raw/school_district.csv`, one row per visit or
room closure, with the columns `date, start, end, school, level, programs, status, rooms, note` (see
`data/sample/school_district.csv`). Dates are `YYYY-MM-DD`, times like `10:30am`; leave `school` empty
and fill `rooms` for a room closure. A closure closes its rooms then: a booking in one is a conflict
("Booked in a closed room"), never a double-booking.

To give another program its own layout, add a view function to
`roundup/views/programs.py`, list it in `VIEWS`, and set that calendar's `view` in `CALENDARS` in
`roundup/config.py`.

Per-person settings for real staff (role, department, hourly or salaried, weekly hour limit) go in
`data/raw/staff_overrides.csv`, which is never committed. `data/sample/staff_overrides.csv` shows the
columns.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use only invented data (`tests/conftest.py` and `data/sample/`).

## The live sample copy (Streamlit Community Cloud)

The sample-data version is live at https://nac-roundup-demo.streamlit.app. Every page shows the
**Sample data** banner; the names and events are invented. Everyone using it shares one copy of the
demo's plans, so one tester's changes reach the next. It starts over each night, whenever the app
restarts or loads new code, and when someone with the owner's reset code chooses **Start the sample data over**
under **Sample data** in the sidebar (the code is the `ROUNDUP_DEMO_RESET_CODE` secret, set up below; until
it is set, the live copy doesn't offer it). After some hours without a visitor the app goes to sleep; the
first visitor wakes it with the button on the page, and it starts from the beginning. Type only invented
names and text: whatever a tester types shows to every visitor, and on the TV board, until it starts over.

The sample follows today: it is made around Mon Dec 7, 2026, and its two weeks (Dec 7-13 and Dec 14-20)
take turns. Sample mode reads a calendar built from them that runs from the week before today's to three weeks
after it: every week is full, every weekday stays the same, and a date keeps its bookings as the weeks go by.
Set `ROUNDUP_SAMPLE_FOLLOWS_TODAY = "0"` (environment variable or secret) to show it on its own dates.

It runs from the `main` branch of the GitHub repository. Streamlit Cloud pulls each push within a
minute or two, and the app loads the new code on the next page load. If it still shows the old pages
five minutes after a push, sign in at share.streamlit.io, click ⋮ beside the app and choose
**Reboot app**. The repository is public, so anyone can read the code and its history.
`data/raw/` is git-ignored, so the repository only ever contains sample data, and a deployed copy
falls back to sample mode on its own.

To update the live copy, push tested commits to `main`:

```powershell
git push origin HEAD:main
```

How it was set up, in case it ever needs redoing:

1. Push the repository to GitHub.
2. Go to https://share.streamlit.io, choose **Create app**, pick the repository and the `main`
   branch, and set the main file to `app.py`.
3. Under **Advanced settings**, choose Python 3.12 and add this secret so the mode is explicit:

   ```toml
   DATA_MODE = "sample"
   ```

4. Deploy. The app shows the **Sample data** banner on every page.
5. Add the demo's reset code: click ⋮ beside the app, choose **Settings**, then **Secrets**, and add a
   line `ROUNDUP_DEMO_RESET_CODE = "<a code the owner keeps>"` under `DATA_MODE`. Only someone with the
   code can then clear everyone's changes. The code never goes in the repository, an email or a chat
   (ask 9 in [docs/ASKS.md](docs/ASKS.md)).

Before pushing, check that no real data is staged:

```powershell
git status --short; git check-ignore data/raw/x
```

The second command must print `data/raw/x`.

## Moving to live connections later

The pages only ever call `roundup/data.py`. Salesforce data comes through one reader in
`roundup/salesforce/` with three backends, picked by `SF_MODE` (blank follows `DATA_MODE`):

| `SF_MODE` | Reads |
|---|---|
| `sample` | Invented, Salesforce-shaped records in `data/sample/salesforce/` |
| `snapshot` | Today's Metabase CSVs in `data/raw/`, renamed to Salesforce names through the mapping |
| `live` | Salesforce's REST API, read-only. Off by default; see below |

**Live mode refuses to start** in sample mode, on the public Streamlit copy, or without the secrets
`SF_DOMAIN`, `SF_CLIENT_ID` and `SF_CLIENT_SECRET` (and the page says which). It sends only GET
requests plus the one POST that asks for a sign-in token, reads only the fields on the mapping's
allowlist, never a field that looks sensitive, and keeps each object's last good copy (marked ⚠) if a
read fails. It runs only on a host NAC approves, never on the public demo, and Claude never runs it.

**The mapping** says which Salesforce object and field each column comes from.
`roundup/salesforce/mapping.example.toml` is committed and holds only GoMeddo's public names and
placeholders. NAC's real one goes in `data_private/salesforce/mapping.toml` (git-ignored). Three tools
help fill it in, none of which needs a password:

```powershell
.\.venv\Scripts\python.exe -m roundup.salesforce.propose_mapping
```

proposes Salesforce names for today's Metabase columns (every guess marked unverified).

```powershell
.\.venv\Scripts\python.exe -m roundup.salesforce.check_mapping "C:\path\to\describe-files\*.json"
```

checks the mapping against describe files the Salesforce admin exports (missing fields, wrong types,
anything that looks sensitive).

```powershell
.\.venv\Scripts\python.exe -m roundup.salesforce.golden check
```

confirms the app's results haven't changed after a change to the reader (it prints counts only).

The step-by-step guide for the Salesforce admin and IT, with the go / no-go checklist, is
[docs/SALESFORCE_CONNECT.md](docs/SALESFORCE_CONNECT.md).

- **Outlook calendars**: Microsoft Graph `calendarView` on each shared mailbox with an Entra ID app
  registration and Exchange's `Application Calendars.Read` role scoped to the shared calendar
  mailboxes. A stub with the details is `load_live_graph()` in `roundup/sources/outlook.py`.
- **Sign-in**: replace the "View as" selector with Entra ID sign-in and map each person to a role.
- **Secrets**: keep keys in `.streamlit/secrets.toml` on the approved host (git-ignored) or in the
  host's own secrets store, never in the repository.

## Where things live

| Path | What |
|---|---|
| `app.py` | Entry point: page navigation, header, footer |
| `roundup/config.py` | Everything you might want to change: brand, departments, locations, time blocks, program codes, rule limits |
| `roundup/rules.py` | Every scheduling rule, each its own function, plus Find a time |
| `roundup/salesforce/` | The one way in to Salesforce: the reader, its sample, snapshot and live backends, the mapping and its tools |
| `roundup/data.py` | Loads the snapshot for the current mode |
| `roundup/sources/` | One reader per source, plus shared cleaning |
| `roundup/refresh.py` | Builds `data/raw/` from `/refresh-data` staging files |
| `roundup/sample_data.py` | Generates `data/sample/` |
| `roundup/views/` | One file per page (`programs.py` holds the tailored program schedules) |
| `roundup/calendars.py` | Which calendar each event belongs to, and calendar colors in light and dark |
| `roundup/import_schedule.py` | Imports a program's own schedule file (the ski or Equestrian sheet, ski volunteer shifts, CE trainings, the ski check-offs and lesson coverage sheet, Salesforce's ski daily log) into `data/raw/`, printing counts only |
| `roundup/skisync.py` | Lines the Salesforce ski bookings up with the ski sheet, by day and half day |
| `roundup/skischema.py` | The ski column lists (sheet rows, ski bookings, check-offs, lesson coverage), the one place every reader, the sample and the audit read them from |
| `roundup/skidays.py`, `roundup/skicover.py` | What every ski screen shares: the days that need an instructor, who could cover a ski lesson (check-offs and the day's grid), the preference checks and the lesson coverage requests |
| `roundup/skiaudit.py` | Matches Salesforce's ski bookings to the ski sheet lesson by lesson (AUD-01 to AUD-12) and says what changed between copies; `python -m roundup.skiaudit summary` prints counts only |
| `roundup/skikey.py`, `roundup/snapshots.py` | Participant keys (a keyed hash, never a name, only with lesson-by-lesson matching on) and the dated copies of the ski sheet and ski bookings |
| `roundup/profile_exports.py` | Profiles the ski exports for the audit's first step without writing a name (PROFILE.md beside them; counts and fill colors on screen) |
| `roundup/skiseason.py` | The ski season week by week, and the volunteer and CE sheets in numbers |
| `roundup/tv.py` | What the ski TV board shows (`views/tv.py` draws it) |
| `roundup/eqsync.py` | Lines the Equestrian sheet up with the NAC Equestrian Outlook calendar (groups) and with GoMeddo (lessons and their readiness) |
| `roundup/rules_catalog.toml` | Every rule's name, source, numbers, status (confirmed or TO CONFIRM) and the role that may approve an exception; plus allowed overlaps, shared equipment pools and pilots. `roundup/catalog.py` reads and checks it |
| `roundup/groupsplan.py` | The Big Picture plan against what's reserved (by group and by night), and lodge turnovers |
| `roundup/store.py` | Roundup's own store (SQLite at `data/raw/roundup.db`; in sample mode one shared copy in memory for everyone using the demo, which starts over each night): tables shaped like future Salesforce objects, who may change what (`RIGHTS`), and the change log |
| `roundup/planning.py` | Lays the store's assignments and duties over the schedule, works out weekly hours and time off, and previews what a new assignment would break |
| `roundup/sample_store.py` | Builds `data/sample/store_seed.json`, the sample's starting plans (with planted conflicts) |
| `roundup/exports/` | The import files: shared checks and manifests (`common.py`), HandsOn Connect occurrences (`hoc.py`), GoMeddo blocks (`gomeddo.py`) and change requests for Salesforce (`change_requests.py`) |
| `roundup/ui.py` | Shared layout, branding, the shared day, event details and downloads, the Accessibility & display panel |
| `roundup/access.py` | The display settings, the cookie that keeps them, phone detection, and the CSS for each setting and for small screens |
| `docs/BRANDING.md` | Brand notes taken from the NAC website |
| `tests/` | pytest suite |

## Still to confirm with NAC staff

Rules marked **TO CONFIRM** in `roundup/rules_catalog.toml` (listed on About the data as "To confirm"):
which document each HR rule comes from, the arena's horse limit, how many rooms housekeeping turns before
check-in (25 in the 6 hours before 4 PM), which days the center is closed (Christmas and New Year's for now),
whether a booking in a closed room is a conflict Lodge & operations decides, the bike
pool sizes, how many days out an unfilled volunteer spot is flagged, and the instructor level names. Values marked
**TO CONFIRM** in `roundup/config.py`: season boundaries, which programs run in which
season, support-level staffing ratios, whether individual lessons count toward the per-block program
limit, whether "Park City Mountain Village" means McGrath Mountain Center, ski lesson and shift times
per half day, and the school-schedule codes SSH (read as SS) and EQ (read as EAL). Also: that a
Salesforce offering named `CXL …` is cancelled, and that ski lessons Salesforce lists at "National
Ability Center" run at McGrath Mountain Center.

The owner's open decisions (these limits among them), each with what Roundup does until then and where
it lives in the code, are in [docs/DECISIONS.md](docs/DECISIONS.md).
