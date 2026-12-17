# Functional review, Dec 16, 2026

For the associate program director who owns Roundup, the Salesforce admin and the IT lead. Each flow
was run end to end in sample mode (invented data) with Streamlit's AppTest, or traced in the code.
Files and tests are named so each claim can be checked.

## The short answers

- **Is it functional?** As a one-person demo, yes: every flow works inside one browser tab. As a tool
  several people share, not yet. Five things stopped it on Dec 16 (below); the first is fixed since.
- **If staff fill out their availability, will it go to a manager?** On the public demo, yes, since this
  review: everyone using it now shares one demo store, so a staff member's answer reaches the manager
  testing next to them. That store starts over each night, and whenever the live copy restarts or loads
  new code. (On Dec 16 each browser tab kept its own copy, gone on reload.) Nobody is notified: the
  manager sees it on Home or Team availability.
- **Is it time for Entra ID sign-in and a "god mode"?** Yes. Half is built and tested
  (`roundup/auth.py`). Build the other half now, on Azure with sample data: an Admin role that can view
  as anyone, the signed-in person in every change-log row, and one shared store for testers.
- **Feedback in sections:** a task list per section and a Give feedback button on every page, kept in
  Roundup and exported as a CSV. About a week of building.
- **Salesforce:** turn on the read-only reader first (built, off). Make the first write narrow: Roundup
  writes only to its own new objects, through one integration user, in one program, with an off switch
  the Salesforce admin controls.

## 1. Does each flow work?

"Works": it ran end to end. "Partly": it works, with gaps that matter for real use. "Broken": wrong
result. Runs A to J are listed at the end.

| Flow | Grade | Evidence |
|---|---|---|
| Staff sends a weekly availability, a manager approves it, it changes who is free | Works, one tab | Run A: a week with 1 date off waited; once approved, that date had no hours and the person dropped out of "Who could cover" for it. `tests/test_availability_requests.py` |
| The same, with staff and manager in two browsers | Broken on the demo on Dec 16; works since | Run B: the manager's session had none of the staff member's answer, because `ui.open_store` kept one store per session in sample mode. Fixed after this review: the demo shares one store (`DEMO_STORE = "shared"`; `tests/test_pages.py`, `test_the_demo_is_shared_so_a_published_plan_reaches_the_board`) |
| Time off asked, then approved | Partly | Works (`tests/test_pages.py`), but the manager's Home tile doesn't count time-off asks (run D; `views/home.py`, `_waiting_answers`) |
| A manager asks for availability, staff answer | Works, one tab | Run C: a request to Equestrian instructors showed on their My availability and Home. Nobody is told: "Roundup doesn't send email" (`views/team_availability.py`) |
| Volunteer availability | Works, one tab | Saved at once, no approval (`store.SELF_APPROVED`). The reminder list marked "IDs only" holds IDs made from volunteers' names (run J) |
| A volunteer's My schedule | Broken | Run E: a volunteer gets a "Whose schedule" picker of 38 staff and sees another person's next two weeks. `views/my_schedule.py`: `_person` only knows "Staff member" |
| Assignment draft, publish, staff sees it on My schedule | Works | Run F: a draft from Needs someone, published from Drafts, showed on that person's My schedule. A draft that double-books a van waits for "Publish anyway" |
| Open needs, Who could cover, assign | Works | Run G: free people listed, people already at work first, with the assign form |
| Approve an exception on Conflicts | Works | `tests/test_pages.py`, exception test. Only the role the rules catalog names sees the button |
| Change requests file | Works | Run H; `tests/test_exports.py`. A person uploads it |
| HandsOn Connect and GoMeddo files | Partly | Made in sample mode (run H). On real data both stop: the Metabase copy has no HandsOn Connect occurrences or GoMeddo resources (`salesforce/snapshot.py`) |
| TV board | Works | `tests/test_tv.py`. On Azure the TV needs its own sign-in |
| Data refresh | Partly | By hand: `/refresh-data` in Claude Code on the owner's PC, then each sheet imported. The Ski & Snowboard calendar isn't shared yet |
| Sign-in (`ROUNDUP_AUTH=azure`) | Partly | Role from Entra; "View as" and `?as=` off (`tests/test_auth.py`). Gaps in section 2 |

### What breaks a real multi-person test

1. **Fixed since this review.** On Dec 16 each browser tab had its own throwaway plans on the demo, so
   answers, requests and approvals never crossed between people. Now everyone using the public demo
   shares one demo store (`ui.open_store`, `store.shared_demo_store`): it starts over each night,
   whenever the live copy restarts or loads new code, and when someone chooses **Start the demo over**
   under **Demo data** (on the public demo, with the owner's reset code). The page says so
   (`views/assign.py`, `mode_note`).
2. **No sign-in, so anyone can be anyone,** and the change log can't tell testers apart: it keeps the
   "View as" role, never the person (`store._audit`).
3. **Nobody is notified.** Requests, answers and approvals wait until someone opens Roundup.
4. **The only shared store for real data is a file on the owner's PC** (`data/raw/roundup.db`). Nothing
   is on Azure yet.
5. **People have no stable identity.** IDs are made from display names (`sources/common.py`,
   `staff_id_for`) and the staff list from calendar attendees (`data.build_staff`). In the sample, 13 of
   38 staff, all from the ski and Equestrian sheets, have no email, so sign-in can't match them (run I).
   A ski-sheet first name becomes a second person beside the same person's Outlook name; Conflicts only
   flags likely pairs (`rules.check_two_departments`). Volunteers have no NAC Microsoft accounts.

### Smaller fixes found

- A volunteer's My schedule: treat "Volunteer" like "Staff member" in `_person`.
- Count time-off asks in the manager's Home tile, and fix "1 availability answers to approve".
- The volunteer reminder list: until HandsOn Connect IDs are read, show a count, not IDs made from names.
- With sign-in on, an unmatched instructor sees a picker of all 44 people's availability, volunteers
  included (run I). Show nothing until they're matched.
- Any program manager can approve anyone's availability: the store checks the role, not the program
  (`store.decide_submission`). Limit approvals to the manager's programs once people are known.

## 2. Sign-in and "god mode"

**What's built.** `roundup/auth.py` reads the headers that App Service Authentication ("Easy Auth")
adds and maps 8 Entra app roles (`Roundup.ProgramManager`, `Roundup.Staff`, `Roundup.Display` and so
on) to Roundup's roles; the highest wins. It is off unless `ROUNDUP_AUTH=azure`. With it on, "View
as" goes away, `?as=` is ignored, someone with no role sees only a notice, and staff are matched to
their schedule by sign-in email (`ui._signed_in_view`). The deploy workflow fails if the site answers
without sign-in (`.github/workflows/azure-deploy.yml`). `docs/AZURE_DEPLOY.md` has every IT step.

**What's missing.** An Admin role, and any way to view as someone else once sign-in is on. The
person's name and permanent Entra ID in the change log (App Service sends the ID as
`X-MS-CLIENT-PRINCIPAL-ID`; Roundup doesn't read it). Matching for people who aren't on Outlook
calendars. A store that testers share on Azure (the public demo has shared one since this review).
Anything created in Azure.

**Design.**

1. **Host: Azure App Service**, a Linux container, one instance, as `docs/AZURE_DEPLOY.md` sets out.
   Streamlit Community Cloud stays the public sample demo: it can't sit behind App Service
   Authentication, NAC IT can't manage it, and the ground rules allow only sample data there.
2. **One Entra app registration**, "NAC Roundup sign-in", with "Assignment required" on. Keep the 8
   roles and add two. `Roundup.Admin` (the owner and one backup) may view as any role and any person.
   `Roundup.Tester` may play any role, in pilot mode only. Assign roles to groups if NAC has Entra ID
   P1, otherwise person by person.
3. **Pilot mode** (`ROUNDUP_PILOT=on`): sample data only; it refuses to start with real data. Everyone
   signed in may play a role and an invented person, as "View as" does today. All testers share one
   store: a SQLite file on the Azure share, seeded from `store_seed.json`, with a "Reset the pilot"
   button for the Admin.
4. **Real mode, later.** The role comes from Entra. Only an Admin sees "View as", and it only looks; to
   change something for someone, the Admin ticks "Act for this person". A navy banner always says
   "Viewing as … · signed in as …".
5. **Every change-log row names the person:** who is signed in (name and Entra ID), their own role, and
   the role and person they were playing. `store._audit` gains those columns; `_add_new_columns`
   already upgrades older stores.
6. **People keyed by Entra ID, not by name.** A People table in the store: Entra ID, email, programs,
   role, and the names each person goes by on the sheets. The Admin links sheet names to people once.
   Sign-in matches on Entra ID, then email. Approvals follow the manager's programs.
7. **Volunteers stay out of sign-in for now.** They have no NAC accounts, and their shifts stay in
   HandsOn Connect. In the pilot, the volunteer team plays the Volunteer role.
8. **The TV** signs in once with a display account that holds only `Roundup.Display`. IT decides how
   long that session lasts.

## 3. The feedback pilot

**Assignments in sections.** Sections follow the menu: a program manager's Today, Plan and Check; a
staff member's Me and Schedules; the volunteer team; lodge and operations; groups; leadership. Each
tester gets one or two sections, each with 4 to 6 tasks kept in a file in the repository
(`roundup/pilot_tasks.toml`, invented data only). For example: "As a program manager, ask Recreation
instructors for January availability, due Friday. Then play one of them: did the request show up?"

**In the app.**

- **My pilot tasks** on Home: the tester's tasks, each with Start (sets the role, the person and the
  page in one click), Done and Stuck.
- **Give feedback**, a button on every page: Worked, Confusing, Broken or Idea, and up to 500
  characters. Roundup adds the page, the role and person played, the day shown, the data mode, the
  app version, the tester and the time. Under the box: no participant names or health details.
- **Pilot results**, for the Admin: tasks done and stuck by section, every comment with filters, and a
  CSV for the weekly triage. Feedback stays in Roundup's store on the Azure share, never in Git.

**The smallest build.**

| Piece | Size |
|---|---|
| Shared pilot store on the Azure share, with Reset | S |
| Admin and Tester roles, View as for them, the banner | S |
| The person in every change-log row | S |
| Give feedback: a store table and a dialog on every page | S |
| The tasks file and My pilot tasks on Home | S |
| Pilot results with a CSV download | S |

About one to two weeks with tests, plus IT's Azure setup. S is up to 2 days, M 1 to 2 weeks, L more.

## 4. Getting every schedule in

| Schedule | Today | Gap | Needed | Size |
|---|---|---|---|---|
| 8 shared Outlook calendars (Adventure, Custom, Vehicle, Camps, Intern, Equestrian, Volunteer, COACH Interns) | `/refresh-data` by hand through Claude Code | Manual, one PC | A calendar-reader app (section 5, IT ask 5); finish `load_live_graph()` (a stub), reading changes every 15 minutes | M |
| Ski & Snowboard Outlook calendar | Not read | No access | Its owner shares it, or it joins the reader's scope | S |
| Bookings made straight on a room's calendar | Not read: rooms come from events on the shared calendars | Missed bookings | Room mailboxes in the reader's scope | S |
| Salesforce offerings, lodge stays, group estimates | Metabase copy, by hand | As old as the last refresh | The read-only reader (built, off): integration user, mapping, two-week parallel run | S build, M admin |
| Equestrian lessons and resources in GoMeddo | Not in the Metabase copy | On real data the sheet-vs-GoMeddo check is empty and the GoMeddo file can't be made | Add both to the read-only permission set and mapping | S |
| HandsOn Connect shifts and sign-up counts | A file dropped by hand | Manual; the volunteer file can't be made on real data | A read-only user in HandsOn Connect (`SF_HANDSON_*` settings), or a scheduled report export | M |
| Ski sheet, Equestrian session sheet | Excel download, then an import command | Manual; instructors are names only | A Google service account with Viewer on each sheet; a scheduled import; names linked to people | M |
| Ski volunteer and CE sheets | Import commands, layout TO CONFIRM | No real export seen yet (`sources/ski_extra.py`) | Real exports, then the same service account | S |
| Big Picture workbook | Import command, layout TO CONFIRM | Nobody has sent a copy yet (`sources/bigpicture.py`) | Confirm the layout; read it from where the team keeps it | S |
| School district visits | A hand-kept CSV | Fine once a term | A small form, if wanted | S |
| Staff list | Calendar attendees plus `staff_overrides.csv` | No stable ID; sheet-only staff unmatched | The People table, filled from Microsoft 365 (section 5, IT ask 6) | M |
| Roundup's own plans | SQLite on the owner's PC | Not shared | The Azure share now; Salesforce objects later | M |
| Paid leave, participant records | Not read | By design | Keep out | None |

## 5. Source of truth and Salesforce write-back

**Who owns what.** Bookings stay in Salesforce and GoMeddo; volunteer shifts in HandsOn Connect; staff
calendars, rooms and vehicles in Outlook, which Roundup reads. Availability, duties and who teaches
what live in Outlook notes and spreadsheets today: Roundup becomes their home, with a lasting copy in
its own Salesforce objects. Paid leave stays in HR. The "portal" is Roundup itself: many instructors
have no Salesforce login (`docs/PHASE_1.md`, C1), and Roundup reaches them without a license each.

| Step | Roundup writes | Risk |
|---|---|---|
| 0. Files a person uploads (today) | Nothing | Low. Manual; files sit on a PC until deleted |
| 1. Live reading | Nothing | Low. Allowlisted fields only; slows at 70% of NAC's daily API allowance, stops at 85% |
| 2. Roundup's own objects | New `Roundup_*__c` records only | Low. Can't touch bookings; needs a person key |
| 3. Change requests through a staging object | Requests; a Flow the Salesforce admin owns applies them | Medium. The admin's Flow makes the change |
| 4. Direct changes to bookings | GoMeddo reservations, offerings | High: double bookings, messages to participants, GoMeddo automation. Not now |

**The recommended narrow first step:** steps 1 and 2, in a sandbox first, then in one program.

- Two new objects, both already laid out in `roundup/store.py` (`TABLES`): `Roundup_Assignment__c`
  (who or what is on a lesson) and `Roundup_Availability__c` (a person's approved weekly hours). Time
  off stays in Roundup for now.
- Configuration only: objects, fields, permission sets, a validation rule. No Apex code, in line with
  leadership's ask to configure Salesforce rather than customize it.
- No participant data, not even initials. A lesson is its Salesforce ID; a person is their Salesforce
  user or Entra ID. No emails or phone numbers.
- One integration user, API only, signing in only from the Azure app's addresses. Its permission set
  allows create, read and edit on those two objects; no delete; nothing else beyond the read-only list.
- Every write is logged twice: in Roundup's change log (who, what, and the Salesforce ID returned) and
  in Salesforce's field history. Roundup never deletes: undo sets Status to Withdrawn. Each write
  carries Roundup's own ID, so sending it again updates instead of duplicating.
- Three off switches: a Roundup setting, off by default; a checkbox the Salesforce admin controls,
  which a validation rule checks; and deactivating the user, which stops everything.
- A pilot in one program for 4 to 6 weeks, looking at every write together each week.

**Asks for the Salesforce admin.**

1. Build the two objects in a sandbox from Roundup's field list, with field history on Status.
2. Two permission sets: "Roundup Read Only" (`docs/SALESFORCE_CONNECT.md`, step 2, adding Equestrian
   GoMeddo reservations and GoMeddo resources) and "Roundup Writer", as above.
3. One integration user: the Salesforce Integration license, API only, login IP ranges set to Azure's
   outbound addresses.
4. An External Client App with the client credentials flow and the `api` scope only.
5. A "Roundup writes allowed" checkbox in a custom setting, and a validation rule on both objects that
   blocks saves while it's off.
6. The pilot program, and 30 minutes a week to review the writes.
7. Whether HandsOn Connect is its own org, and who can give a read-only user there.

**Asks for IT.**

1. In Azure: a resource group, a Linux App Service plan with one instance, a container registry, and a
   storage account with a file share and daily backup (`docs/AZURE_DEPLOY.md`, A1 to A4).
2. In Entra: the "NAC Roundup sign-in" app registration with Require authentication, the 10 app roles,
   Assignment required on, and the pilot testers assigned (A6, plus the two new roles).
3. A deploy identity for GitHub that stores no password (A5), or IT deploys by hand.
4. A Key Vault for the Salesforce secret, read by the app.
5. Later, for live calendars: a separate calendar-reader app with Exchange's Application Calendars.Read,
   scoped to the shared calendar mailboxes only, Ski & Snowboard included. Never tenant-wide.
6. Later, for the People table: reading users' names, emails and departments, with admin consent.
7. Later, for notices: Exchange's Application Mail.Send scoped to one Roundup mailbox, or a Teams
   workflow.
8. The app's outbound IP addresses, for the Salesforce admin.

## 6. Phased plan

| When | Build | Size | What you can demo |
|---|---|---|---|
| Week 1 | The smaller fixes; the pilot tasks; send the asks to IT and the Salesforce admin | S | A volunteer sees their own schedule |
| Weeks 1 to 3 | Pilot mode: shared sample store, Admin and Tester roles with View as, the person in the change log, feedback and tasks. IT sets up Azure with sign-in and sample data | M | Two people on two laptops: an instructor sends a week, a manager approves it a minute later, and the change log names both |
| Weeks 4 to 7 | The pilot, in sections, 10 to 20 testers, triage weekly. Add the People table, approvals by program, and a daily digest by Teams or email | M | Feedback by section and page; managers get a morning list of answers waiting |
| Weeks 6 to 10 | Live reads: Salesforce (with a two-week parallel run), Outlook, and the ski and Equestrian sheets, on a schedule. Real data on Azure after IT's review | M to L | "Data as of 15 minutes ago", with nobody running a refresh |
| Weeks 10 to 16 | The Salesforce write pilot in one program: two weeks in a sandbox, then four to six in production | M | A manager publishes a week in Roundup; the Salesforce admin's report shows the same assignments; one switch pauses writes |
| After week 16 | Change requests through a staging object and the admin's Flow; Roundup's board in place of the ski sheet; writing to Outlook. Each is its own decision | L | One at a time |

IT and Salesforce setup usually takes longer than the code: send the asks in week 1.

## How this was checked

- AppTest runs in sample mode, with the data folder pointed at an empty folder so nothing real could be
  read: A, an availability round trip; B, two browser sessions; C, a request; D, time off; E, a
  volunteer; F, an assignment (the draft added with the same store call the dialog makes: AppTest
  can't choose from a picker that starts empty); G, cover; H, the three files; I, sign-in with invented
  accounts; J, the volunteer reminder list. Turn B, D, E and J into tests when fixing them.
- 114 targeted tests pass: availability, the store, sign-in, files, the TV board, the live reader's
  read-only guard, and six page flows.
- Nothing was run against real data, Salesforce, Outlook or Azure. This page is the only file added.
