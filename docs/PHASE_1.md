# NAC Roundup: the demo and the plan

Roundup puts every NAC schedule in one place and flags problems before they happen: a person, van,
room or horse booked twice, a program outside its time block, a lesson that needs an instructor. This
page goes with the demo. It covers four things:

- what the demo shows today
- what it takes to make Roundup NAC's everyday tool, built inside Salesforce and kept current on its
  own
- the steps in each phase
- the decisions needed to get there

The demo runs on **invented data**: names, groups and bookings shaped like NAC's, but none of them
real.

## What the demo shows today

- **Every schedule together.** The shared Outlook calendars, Salesforce bookings, lodge stays, group
  estimates and the ski team's sheet, merged into one view.
- **Home.** One day at a glance: what needs attention first, each item with a suggested fix, then who
  is on duty, vehicles and rooms, and every program's day.
- **Calendar.** Looks and works like Outlook (day, week, month, agenda), with every NAC calendar
  switched on or off from one list.
- **Program schedules.** Each program laid out the way its team works. For Ski & Snowboard that's the
  daily instructor board, with what Salesforce has booked beside it. There are also the school district
  term, lodge rooms by night, and vehicles and volunteers by day. Click any lesson for its details.
- **Conflicts.** More than a dozen rules: double bookings, time blocks and their limits, weekly hours
  and days off, weekday-only programs. Each hit comes with its evidence and a suggested fix.
- **Find a time.** Open time blocks for a program and group size, with the reason each closed block is
  closed.
- **Staff hours, vehicles and rooms**, each on its own page.
- **Built for everyone.** Larger text, high contrast, an easier-to-read font, bigger buttons, lists in
  place of charts, screen-reader support, and layouts that work on a phone.
- **Privacy built in.** Roundup reads schedules only. It keeps no health, disability or support-need
  details and no contact details, and it shows participants as initials.

**What the demo can't do yet:**

- Someone refreshes its data by hand.
- It runs outside NAC's own systems.
- Nothing can be created or edited in it.

## Where it's going: inside NAC's Salesforce

Roundup gets rebuilt as an internal app inside NAC's own Salesforce. It isn't sold or listed anywhere.

- **One login.** Staff open it the way they open Salesforce today, on a computer or in the Salesforce
  phone app. There's no new website to host, sign in to or keep secure.
- **Always current.** Salesforce bookings (offerings, lodge stays, group estimates) are read where they
  live. Outlook calendars, and later HandsOn Connect, are copied in automatically every 15 minutes.
- **Safe to save in.** Drafts and published schedules are kept in Salesforce, with NAC's existing
  permissions, history and backups.
- **The demo stays as it is.** It remains the public showcase on invented data, and the design the
  Salesforce version copies, screen by screen.

## Keeping it current: API or BigQuery?

The access Roundup needs depends on where each kind of information lives.

| Information | Where it lives | Today | Built in Salesforce | Access to set up |
|---|---|---|---|---|
| Salesforce bookings: offerings, lodge stays, group estimates | Salesforce | Copied to BigQuery, pulled by hand through Metabase | Read directly, always current | None outside Salesforce. The admin names the records and fields, and Roundup may read only those |
| Shared Outlook calendars: programs, vehicles, rooms, staff | Microsoft 365 | Pulled by hand | Copied every 15 minutes through Microsoft's API | NAC IT: a Roundup app in Microsoft 365 that can read only the shared calendars |
| Staff directory: name, job title, department | Microsoft 365 and Salesforce | Not in the demo | Salesforce users, plus the Microsoft 365 directory for staff without a Salesforce login | NAC IT: the same Microsoft 365 app, allowed to read the directory |
| Ski instructor sheet | Google Sheets | Downloaded and imported by hand | Read through Google's API until phase 3 replaces the sheet | The sheet shared view-only with a NAC Google service account |
| Volunteer shifts | HandsOn Connect | A file dropped in by hand | Copied in on a schedule | HandsOn Connect: API access or a scheduled export (to confirm). It runs on Salesforce, but in its own org, separate from NAC's |
| School district term | A hand-kept file | Imported by hand | Entered once a term in a Roundup form | None |

**In short:** once Roundup is in Salesforce, it needs **API access** to Microsoft 365, Google Sheets and
HandsOn Connect. It doesn't need BigQuery. BigQuery stays NAC's reporting database, and a fallback for
anything only the data team can reach.

## Phases

The ask is a go-ahead on the set-up and all four phases now, so the work can be planned from start to
finish. Phase 0 comes first: without it, nothing can be built. Phases 1 and 2 overlap, because
building in a test copy of Salesforce can start while the live connections are set up. Each phase ends
with a small pilot (a few program managers and one leader) before everyone uses it.

| Phase | What it delivers | Who's needed |
|---|---|---|
| 0. Set up to build | The project owner can write, test and share the Salesforce version safely | NAC's Claude admin, Salesforce admin, NAC IT |
| 1. Live data connections | Every source connected and tested, read-only | NAC IT, Salesforce admin, HandsOn Connect, the ski team |
| 2. Roundup in Salesforce | Today's demo rebuilt in Salesforce on live data, still read-only | The project owner builds it; the Salesforce admin reviews it and moves it live |
| 3. Building schedules | Drafts, shifts and assignments, conflict checks while building, publishing | Program managers to try it; leaders to decide the schedule of record |
| 4. Volunteers, directories, everyone | HandsOn Connect shifts; staff, volunteer and participant directories; every program on board | HandsOn Connect, privacy sign-off |

### Phase 0: Set up to build

What the project owner needs before any of the Salesforce version can be built. Everything below
gives access to a **test copy** of Salesforce, never to NAC's live records.

| What | Why | Who grants it |
|---|---|---|
| **Claude with Claude Code and higher usage limits.** A premium seat, or extra usage turned on for the account | Claude Code writes and tests the Salesforce code. A rebuild this size uses far more than the standard limits | NAC's Claude admin, with a monthly budget |
| **Claude connectors allowed.** Microsoft 365 (read-only, in use today), Metabase (in use today), Salesforce (test copy only), Google Drive (the ski sheet), GitHub | Claude can look up calendars, fields and the ski sheet while building, without copying anything by hand | NAC's Claude admin |
| **Confirmation it fits NAC's AI policy** | Claude works on NAC's Salesforce setup. Its connectors only read | Whoever owns NAC's AI policy |
| **A Salesforce Developer sandbox** | A test copy of NAC's Salesforce setup with no real records in it, so building and testing never touch real people's data | Salesforce admin |
| **Admin rights in that sandbox**, with Apex coding and API access turned on | Needed to add Roundup's records, code and screens | Salesforce admin |
| **The Salesforce developer tools allowed to connect to the sandbox** | Claude Code uses them to send code to the sandbox and run its tests | Salesforce admin |
| **A private code repository owned by NAC** | The Salesforce version will hold NAC's settings, so it can't sit in the demo's public repository | Whoever manages NAC's GitHub (or NAC IT) |
| **Install rights on the project owner's computer** | For the Salesforce developer tools and the programs they need | NAC IT |
| **Read access to every shared calendar**, including Ski & Snowboard, which this account still can't see | So the build and the pilot comparison cover every calendar | NAC IT or the calendar's owner |
| **A look inside HandsOn Connect**: report or admin access and its API documentation | To see what volunteer data exists and how Roundup could read it | HandsOn Connect's admin at NAC |
| **Protected time** | A rebuild alongside other work needs set hours each week | Leaders |

Done when the project owner can sign in to the sandbox from Claude Code, send it a test screen, and
run its tests.

### Phase 1: Live data connections

1. **The Salesforce admin** names the records and fields behind the offerings, lodge stays and group
   estimates Roundup reads today from BigQuery copies.
2. **NAC IT** registers a Roundup app in Microsoft 365. It can read the shared calendars only, not
   anyone's personal mailbox, plus the staff directory. Its secret is kept in Salesforce's own
   credential store, never in code.
3. **The ski team** shares their sheet view-only with a NAC Google service account. This step can be
   skipped if the ski team moves to Roundup early in phase 3.
4. **HandsOn Connect:** agree what access they allow (an API login or a scheduled export) and how often.
5. **The data team** is needed only if HandsOn Connect can be reached only through BigQuery.
6. Each connection is tested in the sandbox: it reads what Roundup needs and nothing more.

Done when every source is read automatically in the sandbox and nothing is refreshed by hand.

### Phase 2: Roundup in Salesforce (read-only)

1. A Roundup app inside Salesforce, built in the sandbox, with its code in the private repository.
2. Roundup's own records in Salesforce:
   - a cleaned copy of Outlook events
   - the list of calendars and their colors
   - the rule settings (time blocks, limits, hours, days off), which an admin can change without code
3. **Automatic refresh.** Every 15 minutes the shared calendars are copied, cleaned by the same rules
   as today: no meeting links, no full event text, participants as initials, NAC attendees only.
   There's a Refresh now button, and the top of the page shows each source's time.
4. The conflict rules move over one by one, each with tests on invented data.
5. The screens, in this order: Home, Conflicts, Calendar, Program schedules, Find a time, Staff &
   hours, Vehicles & rooms.
6. The display settings come over too (text size, high contrast, lists in place of timelines). Each
   screen is checked with a screen reader, by keyboard and in the Salesforce phone app.
7. Who sees what is set with Salesforce permissions for program managers, leaders and everyone else.
   That replaces the demo's "View as".
8. **Pilot:** a few program managers use it for two weeks next to today's hand refresh, and the two are
   compared.
9. The Salesforce admin moves it from the sandbox to NAC's live Salesforce.

Done when the pilot group uses Roundup in Salesforce every day and the hand refresh stops.

### Phase 3: Building schedules

1. New records:
   - a schedule (a program's week or season, marked Draft or Published)
   - sessions and shifts
   - who or what is assigned: staff, volunteers, rooms, vehicles, horses
2. **Building on the board:** add sessions, copy last week, assign people and vehicles. Conflicts are
   checked while the schedule is built, using the same rules.
3. Drafts can be saved and come back to, then published when ready. Salesforce keeps a history of who
   changed what.
4. **Ski & Snowboard goes first.** The instructor board replaces the Google Sheet. Then the other
   programs follow, one at a time.
5. Leaders decide what publishing means (see "Schedule of record" below). Two things would mean
   writing to another system, so each is a separate decision, outside this phase unless approved:
   - putting shifts on people's Outlook calendars
   - creating offerings in Salesforce

Done when a program builds and publishes a whole week in Roundup instead of a sheet.

### Phase 4: Volunteers, directories and everyone

1. **Volunteer shifts:** HandsOn Connect shifts are copied in on a schedule, shown next to staff shifts
   and checked by the same rules. Volunteers keep signing up in HandsOn Connect.
2. **Staff directory:** name, job title, department and program, from Salesforce and Microsoft 365.
3. **Volunteer directory:** from HandsOn Connect.
4. **Participant directory:** links to each participant's existing Salesforce record, so NAC's
   existing permissions decide who sees what. Roundup copies nothing. It needs privacy sign-off first.
5. **Everyone on board:** every program joins and gets short training. The hand refresh and the old
   sheets are retired.

Done when every program schedules in Roundup.

## Decisions for leaders

1. **Go-ahead on the set-up and all four phases**, built inside NAC's Salesforce, in the order above.
   A phase begins once the one before it has been piloted and works (phases 1 and 2 overlap).
2. **Access and time for the build** (phase 0):
   - the Claude seat, its limits and its monthly budget
   - the sandbox
   - the connectors
   - protected hours each week
3. **Owners:** a Salesforce admin (sandbox, reviews, moving changes live) and someone at NAC IT (the
   Microsoft 365 app and calendar access).
4. **Salesforce logins:** everyone who uses Roundup needs one. Leaders need to know:
   - how many staff already have one
   - who would need one
   - what the new ones cost
5. **HandsOn Connect:** who asks them for access, and whether the data team helps.
6. **Schedule of record:** once a program manager publishes a schedule in Roundup, is that the
   schedule? Or do they still enter it in Salesforce or Outlook?
7. **Participant directory:** what it shows, who can see it, and who signs off on privacy.
8. **Pilot group:** which program managers try each phase first.

## What stays true in every phase

- No health, disability or support-need details, ever. No contact details on screen.
- Roundup only reads Outlook, Salesforce bookings and HandsOn Connect. It writes only its own records
  (drafts and schedules), unless writing elsewhere is decided separately.
- Salesforce permissions limit Roundup to the fields it needs.
- Claude and the project owner build in a test copy with no real records. Only the Salesforce admin
  moves changes live.
- The public demo only ever holds invented data.

---

## Appendix: technical notes

These notes are for the Salesforce admin, NAC IT and the data team. The earlier plan, for a hosted
version outside Salesforce, is [NEXT_PHASE.md](NEXT_PHASE.md).

### Today's demo, piece by piece, in Salesforce

| Demo (Streamlit, Python) | In Salesforce |
|---|---|
| Pages in `roundup/views/` | Lightning Web Components on Lightning app pages. Boards and timelines become custom components; the demo's HTML boards carry over closely |
| Rules in `roundup/rules.py` (14 checks) | Apex, one class per check, with the same messages and suggested fixes. Find a time reuses them |
| Settings in `roundup/config.py` | Custom metadata types: time blocks, seasons, limits, hour limits, days off, calendars and color families |
| Cleaning in `roundup/sources/common.py` and `roundup/refresh.py` | Apex, run during each sync before anything is saved |
| Outlook reader and `/refresh-data` | Scheduled Apex calling Microsoft Graph |
| Salesforce copies read from BigQuery (`roundup/sources/metabase.py`) | SOQL on the source objects, limited to the same fields (`PORTAL_COLUMNS`, `LODGE_COLUMNS`, `GROUP_COLUMNS`) |
| Ski sheet import and matching (`roundup/sources/ski.py`, `roundup/skisync.py`) | A Google Sheets API callout until phase 3. The matching by day and half day stays |
| Display settings (`roundup/access.py`) | A settings component, saved per user |
| "View as" | Permission sets |
| pytest with invented data | Apex tests (75% coverage is required to deploy) and Jest for components, invented data only |

### Data feeds

- **Microsoft Graph**
  - An Entra app registration with `Calendars.Read` (application permission).
  - Limited to the shared calendar mailboxes with Exchange RBAC for Applications.
  - `Calendars.ReadBasic` isn't enough: it leaves out attendees and the event preview.
  - Stored as a Named Credential with an External Credential (OAuth client credentials).
  - Reads only the fields `/refresh-data` keeps today, and uses calendar delta queries so each run
    fetches only changes.
- **Timing**
  - Scheduled Apex runs at most once an hour per job, so four jobs run 15 minutes apart.
  - Each job queues one job per calendar, to stay within callout and memory limits.
  - The window is about 14 days back and 60 ahead; events outside it are deleted.
  - A calendar whose sync fails keeps its last good copy, shown with ⚠ and its time.
- **Salesforce data**
  - Offerings with capacity above zero.
  - Lodge stays that overlap the window.
  - Group estimates from future opportunities (group size × days, as `aa.group_exp` works them out
    today).
- **Google**
  - A service account in a NAC Google Cloud project, with view-only access to the sheet.
  - Reached through a Named Credential (JWT bearer flow).
- **HandsOn Connect**
  - To confirm with them: an API user in their org, or a scheduled export.
  - Copied into a Roundup volunteer-shift object with the shift, role, place, time and the
    volunteer's name, and nothing else.
- **BigQuery**
  - Not needed for the Salesforce version.
  - Only if the data team lands HandsOn Connect there: a view with only Roundup's columns, read from
    Apex through the BigQuery API and a service account.

### Tools for the build (phase 0)

- **Salesforce side**
  - Salesforce CLI (`sf`) and Node.js LTS on the project owner's computer.
  - VS Code with the Salesforce Extension Pack is optional (Java 11 or later for its Apex features).
  - LWC Jest for component tests.
  - Git is already installed.
- **Claude Code**
  - Runs the CLI against the sandbox only.
  - Salesforce's own developer MCP server is an option, if the admin allows it.
- **Sandbox**
  - A Developer sandbox copies setup only, not records.
  - A Partial Copy or Full sandbox, if NAC has one, is for the pilot comparison only, never for
    building with Claude.
- **Moving changes live**
  - The admin deploys from the private repository after review (change sets or `sf project deploy`).
  - The project owner has no deploy rights in production.

### If a hosted version is wanted first

The earlier plan ([NEXT_PHASE.md](NEXT_PHASE.md)) ran today's demo privately on a hosted server:

- It read BigQuery views and Microsoft Graph, with Microsoft sign-in.
- It would give live data sooner. Only the Microsoft 365 app carries over to Salesforce; the host,
  the sign-in and the BigQuery views would be thrown away.

### Ground rules in CLAUDE.md that would change (proposed, not applied)

- **Rule 1:** real data lives in NAC's Salesforce, not on a laptop. The public repository keeps only
  the demo; the Salesforce version lives in the private one.
- **Rule 3:** reading only still holds for Outlook, Salesforce bookings and HandsOn Connect. From phase
  3, Roundup writes its own records.
- **Rule 6:** sign-in is Salesforce's own.
- **Rule 7:** the top of the page shows each source's time.
