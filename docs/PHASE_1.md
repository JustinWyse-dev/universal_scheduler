# NAC Roundup: the demo and the plan

> **Parked, December 2026.** This plan to rebuild Roundup inside Salesforce is on hold. NAC's
> leadership asked on December 15 to configure Salesforce rather than customize it, and a custom app
> inside Salesforce is customization.
>
> **What's proposed instead** (not yet agreed in writing):
> - Roundup stays the Streamlit app.
> - It reads Salesforce read-only, through an integration user that NAC's Salesforce admin creates
>   and controls.
> - Changes reach Salesforce only as files a person reviews and uploads.
> - No AI tool holds Salesforce credentials or writes to Salesforce.
>
> The permissions list and technical notes below are kept for reference. Some still apply, such as
> the Microsoft 365 app registration (B1, B2). The current design is in [ARCHITECTURE.md](ARCHITECTURE.md).
> What Roundup needs from NAC IT, the Salesforce admin and others now, ready to send, is in
> [ASKS.md](ASKS.md); the decisions still open are in [DECISIONS.md](DECISIONS.md).

Roundup puts every NAC schedule in one place and flags problems before they happen: a person, van,
room or horse booked twice, a program outside its time block, a lesson that needs an instructor. This
page goes with the demo. It covers:

- what the demo shows today
- the plan to rebuild it inside NAC's Salesforce, kept current on its own
- **every permission the work needs**, who grants each one and when
- the steps in each phase, and the decisions leaders need to make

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
  live, with each person's own Salesforce permissions. Outlook calendars, and later HandsOn Connect,
  are copied in automatically every 15 minutes.
- **Safe to save in.** Drafts and published schedules are kept in Salesforce, with NAC's existing
  permissions, history and backups.
- **The demo stays as it is.** It remains the public showcase on invented data, and the design the
  Salesforce version copies, screen by screen.

## Keeping it current: API or BigQuery?

The access Roundup needs depends on where each kind of information lives. The B numbers point to the
permissions list below.

| Information | Where it lives | Today | Built in Salesforce | Permissions |
|---|---|---|---|---|
| Salesforce bookings: offerings, lodge stays, group estimates | Salesforce | Copied to BigQuery, pulled by hand through Metabase | Read directly, always current | None extra: each person sees what their Salesforce login allows |
| Shared Outlook calendars: programs, vehicles, rooms, staff | Microsoft 365 | Pulled by hand | Copied every 15 minutes through Microsoft's API | B1, B2, B4, B5 |
| Staff directory: name, job title, department | Microsoft 365 and Salesforce | Not in the demo | Salesforce users, plus the Microsoft 365 directory | B3 |
| Ski instructor sheet | Google Sheets | Downloaded and imported by hand | Read through Google's API until phase 3 replaces the sheet | B6 (optional) |
| Volunteer shifts | HandsOn Connect | A file dropped in by hand | Copied in on a schedule | B7, or B8 if it goes through BigQuery |
| School district term | A hand-kept file | Imported by hand | Entered once a term in a Roundup form | None |

**In short:** once Roundup is in Salesforce, it needs **API access** to Microsoft 365, Google Sheets and
HandsOn Connect. It doesn't need BigQuery, unless HandsOn Connect can only be reached that way.

## Phases

The ask is a go-ahead on the set-up and all four phases now, so the work can be planned from start to
finish. Phase 0 comes first: without it, nothing can be built. Phases 1 and 2 overlap, because
building in a test copy of Salesforce can start while the live connections are set up. Each phase ends
with a small pilot (a few program managers and one leader) before everyone uses it.

| Phase | What it delivers | Permissions it needs |
|---|---|---|
| 0. Set up to build | The project owner can write and test the Salesforce version safely | A1–A11 |
| 1. Live data connections | Every source connected and tested in the sandbox, read-only | A12, B1, B2, B4, B6 |
| 2. Roundup in Salesforce | Today's demo rebuilt in Salesforce on live data, still read-only | B5, C1, C2, C4 |
| 3. Building schedules | Drafts, shifts and assignments, conflict checks while building, publishing | C3 |
| 4. Volunteers, directories, everyone | HandsOn Connect shifts; staff, volunteer and participant directories; every program on board | B3, B7 (or B8), C5 |

## Permissions: the complete list

Four lists:

- **A:** what the project owner needs, to build
- **B:** what Roundup itself needs, granted to the app and not to a person
- **C:** what staff who use Roundup get
- **D:** what nobody on this project needs

Items marked *to confirm* depend on NAC's plans and setup.

### A. The project owner, to build

Everything in Salesforce here is in a **test copy** with no records in it. Nothing gives the project
owner new access to NAC's live records.

| # | System | Permission | What it's for | Who grants it | When |
|---|---|---|---|---|---|
| A1 | Claude | A seat that includes **Claude Code** (on most plans, a premium seat; *to confirm*) | Claude Code writes and tests the Salesforce version | NAC's Claude organization owner | Phase 0 |
| A2 | Claude | **Extra usage** turned on for that seat, with a monthly spending cap | A rebuild this size goes past a seat's standard usage limits | NAC's Claude organization owner; leaders set the cap | Phase 0 |
| A3 | Claude | **Connectors allowed:** Microsoft 365 and Metabase (both in use today, read-only); Google Drive (optional, for the ski sheet) | Looking up calendars, the BigQuery copies of Salesforce data and the ski sheet while building | NAC's Claude organization owner | Phase 0 |
| A4 | NAC policy | A written OK under NAC's AI policy to use Claude on NAC's Salesforce setup and with the connectors in A3 | Making the use official | The owner of NAC's AI policy | Phase 0 |
| A5 | Salesforce | A **Developer sandbox** of NAC's Salesforce | A test copy of NAC's setup, with no records, to build in | Salesforce admin (needs `Manage Sandboxes` in live Salesforce) | Phase 0 |
| A6 | Salesforce sandbox | The **`System Administrator` profile** for the project owner's user in that sandbox only. If the admin prefers a permission set, it needs at least `API Enabled`, `Author Apex`, `Customize Application`, `Modify Metadata Through Metadata API Functions`, `View Setup and Configuration`, `Manage Profiles and Permission Sets` and `Assign Permission Sets` | Creating Roundup's records, code, screens, settings, permission sets and stored credentials, and running tests | Salesforce admin | Phase 0 |
| A7 | Salesforce sandbox | The **Salesforce CLI allowed to sign in.** If NAC blocks uninstalled connected apps, the admin installs the CLI's connected app or grants `Approve Uninstalled Connected Apps` in the sandbox (*to confirm*) | Claude Code sends code to the sandbox and runs its tests through the CLI | Salesforce admin | Phase 0 |
| A8 | Outlook | **`Can view all details`** on every shared calendar Roundup reads, including Ski & Snowboard, which isn't shared with this account yet | Building against real calendar layouts, and the pilot comparison | Each calendar's owner, or NAC IT | Phase 0 |
| A9 | Google Sheets | **`Viewer`** on the ski sheet | Reading its layout while building the import | The sheet's owner | Phase 0 |
| A10 | GitHub | **`Write`** on a private repository in a NAC-owned GitHub organization | Keeping the Salesforce code, its history and its reviews private. NAC's settings can't go in the demo's public repository | NAC's GitHub organization owner, or NAC IT if NAC has no organization yet | Phase 0 |
| A11 | Windows | **Rights to install** Node.js LTS, the Salesforce CLI (`sf`), VS Code with the Salesforce Extension Pack, a Java JDK (17 or later) and npm packages | The Salesforce developer tools | NAC IT | Phase 0 |
| A12 | HandsOn Connect | A **read-only reporting login**, and HandsOn Connect's API documentation | Seeing how shifts and volunteers are stored, to plan B7 | NAC's HandsOn Connect admin | Phase 1 |

**No change needed:** today's live Salesforce login and today's read-only Metabase access stay as they
are.

### B. Roundup itself (granted to the app, not to a person)

| # | System | Permission | What it's for | Who grants it | When |
|---|---|---|---|---|---|
| B1 | Microsoft Entra | A **Roundup app registration** with a client secret, renewed before it expires | Roundup's own identity in Microsoft 365 | NAC IT (`Application Administrator` or `Cloud Application Administrator`) | Phase 1 |
| B2 | Exchange Online | The **`Application Calendars.Read`** role, assigned to the Roundup app through RBAC for Applications, with a management scope covering only the shared calendar mailboxes. Not a tenant-wide `Calendars.Read` grant in Entra, because that would open every mailbox | Copying the shared calendars every 15 minutes, read-only | NAC IT (`Exchange Administrator`) | Phase 1 |
| B3 | Microsoft Graph | **`User.Read.All`** (application permission), with admin consent. Roundup keeps only name, job title and department | The staff directory | NAC IT (`Global Administrator` or `Privileged Role Administrator`) | Phase 4 |
| B4 | Salesforce | B1's secret stored in an **External Credential and Named Credential**, first in the sandbox, then in live Salesforce | Keeping Roundup's Microsoft login out of the code and away from people. The project owner never sees it | NAC IT hands it to the Salesforce admin, who enters it | Phase 1 |
| B5 | Salesforce | A **dedicated user** the sync jobs run as, with a **`Roundup Sync`** permission set: create, edit and delete Roundup's own event records, nothing else | The sync keeps running whoever is on staff | Salesforce admin | Phase 2 |
| B6 | Google Cloud (optional) | A **service account** in NAC's Google Cloud project, with the Google Sheets API turned on, a public key uploaded from Salesforce, and `Viewer` on the ski sheet | Reading the ski sheet until phase 3 replaces it | Google Cloud project owner (`Service Account Admin`, `Service Account Key Admin`; the organization policy must allow key upload), and the sheet's owner | Phase 1 |
| B7 | HandsOn Connect | A **read-only API user**, or a scheduled export (*to confirm* with HandsOn Connect) | Copying volunteer shifts | NAC's HandsOn Connect admin, with HandsOn Connect | Phase 4 |
| B8 | BigQuery (only if B7 isn't possible) | A service account with **`BigQuery Data Viewer`** on the one dataset holding Roundup's view, and **`BigQuery Job User`** on the project | Reading volunteer shifts the data team copies into BigQuery | Data team | Phase 4 |

### C. Staff who use Roundup

The project owner builds these permission sets in the sandbox; the Salesforce admin assigns them in
live Salesforce.

| # | Who | Permission | What it allows | When |
|---|---|---|---|---|
| C1 | Everyone who uses Roundup | A **Salesforce login**. Staff on a Salesforce Platform login can't see opportunities, which group estimates come from, so they need another way to see them (*to confirm*) | Opening Salesforce | Phase 2 |
| C2 | Everyone who uses Roundup | **`Roundup Viewer`** | Every Roundup page, read-only | Phase 2 |
| C3 | Program managers | **`Roundup Scheduler`** | Building schedules, saving drafts, publishing | Phase 3 |
| C4 | A few leads | **`Roundup Settings`** | Changing time blocks, limits, hours and days off | Phase 2 |
| C5 | Decided at privacy sign-off | **Participant directory** access | Seeing the participant directory | Phase 4 |

### D. Not needed by anyone on this project

- Admin or deploy rights in NAC's live Salesforce for the project owner. Only the Salesforce admin
  moves changes live.
- Any admin role in Microsoft 365 or Entra for the project owner.
- Access to anyone's personal mailbox, or permission to change any calendar.
- Participant-level data: not `aa.experiences`, and no participant records in the sandbox.
- Write access to BigQuery, Metabase or HandsOn Connect.
- Claude connected to live Salesforce.

## Steps in each phase

### Phase 0: Set up to build

1. Leaders approve the Claude spending cap (A2) and protected hours each week for the build.
2. NAC's Claude organization owner sets up A1–A3, and the AI policy owner confirms A4.
3. The Salesforce admin creates the sandbox and grants A5–A7.
4. NAC IT allows the installs (A11). Calendar owners share their calendars (A8), Ski & Snowboard
   included.
5. The ski sheet's owner grants A9. The private repository is created (A10).

Done when the project owner can do all four:

- sign in to the sandbox from Claude Code
- send it a test screen
- run its tests
- see every shared calendar

### Phase 1: Live data connections

1. The Salesforce admin names the records and fields behind the offerings, lodge stays and group
   estimates that Roundup reads today from BigQuery copies.
2. NAC IT creates the Roundup app and its calendar access (B1, B2). The secret goes straight to the
   Salesforce admin (B4).
3. Optional: the Google service account (B6). This can be skipped if the ski team moves to Roundup early
   in phase 3.
4. With a HandsOn Connect login (A12), find out what access HandsOn Connect allows (B7) and how often.
5. Each connection is tested in the sandbox: it reads what Roundup needs and nothing more.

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
7. The permission sets `Roundup Viewer` and `Roundup Settings` (C2, C4) replace the demo's "View as".
8. **Pilot:** a few program managers use it for two weeks next to today's hand refresh, and the two are
   compared.
9. The Salesforce admin moves it to live Salesforce, sets up the sync user (B5) and assigns the
   permission sets.

Done when the pilot group uses Roundup in Salesforce every day and the hand refresh stops.

### Phase 3: Building schedules

1. New records:
   - a schedule (a program's week or season, marked Draft or Published)
   - sessions and shifts
   - who or what is assigned: staff, volunteers, rooms, vehicles, horses
2. **Building on the board:** add sessions, copy last week, assign people and vehicles. Conflicts are
   checked while the schedule is built, using the same rules.
3. Drafts can be saved and come back to, then published when ready. Salesforce keeps a history of who
   changed what. Program managers get `Roundup Scheduler` (C3).
4. **Ski & Snowboard goes first.** The instructor board replaces the Google Sheet. Then the other
   programs follow, one at a time.
5. Leaders decide what publishing means (see "Schedule of record" below). Two things would mean
   writing to another system, so each would need new permissions and its own decision:
   - putting shifts on people's Outlook calendars
   - creating offerings in Salesforce

Done when a program builds and publishes a whole week in Roundup instead of a sheet.

### Phase 4: Volunteers, directories and everyone

1. **Volunteer shifts:** HandsOn Connect shifts are copied in on a schedule (B7, or B8), shown next to
   staff shifts and checked by the same rules. Volunteers keep signing up in HandsOn Connect.
2. **Staff directory:** name, job title, department and program, from Salesforce and Microsoft 365
   (B3).
3. **Volunteer directory:** from HandsOn Connect.
4. **Participant directory:** links to each participant's existing Salesforce record, so NAC's
   existing permissions decide who sees what. Roundup copies nothing. Access (C5) is set after the
   privacy sign-off.
5. **Everyone on board:** every program joins and gets short training. The hand refresh and the old
   sheets are retired.

Done when every program schedules in Roundup.

## Decisions for leaders

1. **Go-ahead on the set-up and all four phases**, built inside NAC's Salesforce, in the order above.
   A phase begins once the one before it has been piloted and works (phases 1 and 2 overlap).
2. **Permissions:** approve lists A and B above, and name who grants each one.
3. **Budget and time:** the Claude spending cap (A2), and protected hours each week for the build.
4. **Salesforce logins (C1):** everyone who uses Roundup needs one. Leaders need to know:
   - how many staff already have one
   - who would need one
   - what the new ones cost
5. **HandsOn Connect:** who asks them for access (B7), and whether the data team helps (B8).
6. **Schedule of record:** once a program manager publishes a schedule in Roundup, is that the
   schedule? Or do they still enter it in Salesforce or Outlook?
7. **Participant directory:** what it shows, who can see it (C5), and who signs off on privacy.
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
| Salesforce copies read from BigQuery (`roundup/sources/metabase.py`) | SOQL in user mode on the source objects, limited to the same fields (`PORTAL_COLUMNS`, `LODGE_COLUMNS`, `GROUP_COLUMNS`) |
| Ski sheet import and matching (`roundup/sources/ski.py`, `roundup/skisync.py`) | A Google Sheets API callout until phase 3. The matching by day and half day stays |
| Display settings (`roundup/access.py`) | A settings component, saved per user |
| "View as" | Permission sets (C2–C4) |
| pytest with invented data | Apex tests (75% coverage is required to deploy) and Jest for components, invented data only |

### Data feeds

- **Microsoft Graph**
  - Reads only the fields `/refresh-data` keeps today, through the app in B1–B2.
  - Uses calendar delta queries, so each run fetches only changes.
  - `Calendars.ReadBasic` isn't enough: it leaves out attendees and the event preview.
  - If NAC IT prefers the older way to limit B2, it's a tenant `Calendars.Read` grant plus an
    application access policy restricted to a group of those mailboxes.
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
  - The JWT bearer flow through a Named Credential.
  - The key pair is made in Salesforce, and only the public key goes to Google (B6).
- **HandsOn Connect**
  - It runs on Salesforce, in its own org separate from NAC's.
  - Copied into a Roundup volunteer-shift object with the shift, role, place, time and the
    volunteer's name, and nothing else.

### Build and release

- **Sandboxes**
  - A Developer sandbox copies setup only, not records, and is refreshed when NAC's setup changes.
  - A Partial Copy or Full sandbox, if NAC has one, is for the pilot comparison only, never for
    building with Claude.
- **Moving changes live**
  - The Salesforce admin deploys from the private repository after review (change sets or
    `sf project deploy`).
  - The project owner has no deploy rights in live Salesforce.

### If a hosted version is wanted first

The earlier plan ([NEXT_PHASE.md](NEXT_PHASE.md)) ran today's demo privately on a hosted server:

- It read BigQuery views and Microsoft Graph, with Microsoft sign-in.
- It would give live data sooner. Only the Microsoft 365 app (B1, B2) carries over to Salesforce; the
  host, the sign-in and the BigQuery views would be thrown away.

### Ground rules in CLAUDE.md that would change (proposed, not applied)

- **Rule 1:** real data lives in NAC's Salesforce, not on a laptop. The public repository keeps only
  the demo; the Salesforce version lives in the private one.
- **Rule 3:** reading only still holds for Outlook, Salesforce bookings and HandsOn Connect. From phase
  3, Roundup writes its own records.
- **Rule 6:** sign-in is Salesforce's own.
- **Rule 7:** the top of the page shows each source's time.
