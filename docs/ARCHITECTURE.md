# How Roundup fits together

Roundup puts every NAC schedule in one place so staff can plan, see what's broken and fix it in the
system that owns the record. This page says who it's for, where its data comes from, what it may
write, and how it moves from snapshot files to a live, read-only Salesforce connection.

## Who it's for

The chief programming officer asked in December: what are the goals of this system, and who is it
for? These people, in this order:

| Who | Their question | Main screen | What they can change in the demo |
|---|---|---|---|
| Program managers and schedulers | Is my day covered, and what's broken? | Their program view, Conflicts, Booking | Assignments, availability, duties, volunteer needs, change requests, exports, open shifts to offer; on Conflicts, the hits and rules for their own programs |
| Leadership (the chief programming officer and the associate program directors) | The whole picture of the day and week | Home, the time-block overlay | What a program manager changes, for every program, taking effect at once: assignments (published as they're made), duties, availability and time off to approve, open shifts to offer; on Conflicts, clear any hit, decide a program manager's hits and exceptions, and the hours, days-off and specialist-hours rules. Not the import files, instructor levels or availability requests |
| Instructors, specialists and interns (many without Salesforce, some without Outlook) | Where am I, when, and with what? | My schedule, `.ics`, the TV board | Their own availability (proposed; a manager approves), and their shifts: confirm one, say they can't make it, or pick up one offered to them |
| Volunteer team | What volunteer needs are there, and are they covered? | Volunteer needs | Volunteer needs and volunteer spots to offer, availability requests to volunteers, the HandsOn Connect export; on Conflicts, volunteers still needed |
| Lodge and operations | Rooms, turnovers, vans | Lodge by night, Vehicles & rooms | On Conflicts only: the hits and rules about vehicles, rooms and lodge turnovers |
| Shared screens | What's happening now? | The TV board | Nothing; display role only |

The sidebar's **View as** picks one of these roles. There's no sign-in yet, so the roles only show
what each person would see and change; they don't protect anything. The Conflicts rights are the
owner's decision of Dec 16, 2026: Leadership, Lodge and operations and the Volunteer team review and
edit for what they answer for, and Group reservations, which runs no rule of its own, reviews only (it
may say "I'm on it" on a check). Details are under "Who may act on Conflicts" in
[DECISIONS.md](DECISIONS.md#who-may-act-on-conflicts). On Dec 21, 2026 the owner added that Leadership
assigns and fixes as a program manager does, for every program, and that its yes is final
([DECISIONS.md](DECISIONS.md#leadership-assigns-and-fixes-and-its-yes-is-final)).

## Three doors, one record

This is a **proposal**, not yet agreed in writing:

- **Participants** book through GoMeddo's portal.
- **Volunteers** sign up through HandsOn Connect's portal.
- **Staff** plan and see everything in Roundup.
- **Salesforce** is the one record behind all three.

GoMeddo stays. Roundup never takes public bookings, payments, scholarships, participant paperwork
or incident reports. Its own store holds only the staff-side planning that lives in Outlook and
spreadsheets today: availability, non-lesson duties, assignments, volunteer needs and proposed
changes.

```
Sources (read only)                 Roundup                           Out (a person carries it)
---------------------               ------------------------------    ---------------------------
Salesforce reader --+               events, staff, resources,         HandsOn Connect import CSV
  sample | snapshot |-> adapters -> assignments, availability,  ---->  GoMeddo schedule CSV
  | live            |               duties, volunteer needs,          change requests CSV
Outlook (snapshot)  |               change requests                   .ics per person
Ski / EQ sheets ----+               rules + rules catalog             TV board (screen only)
Manual drops                        Roundup's own store
```

## What Roundup may write

Writes to Salesforce are earned in this order:

1. **Read-only.** Done: snapshot files today, a live read-only reader ready to switch on.
2. **Import files a person reviews and uploads.** Roundup builds the file; a person checks it and
   uploads it with the system's own import tool.
3. **Change requests to a staging object**, which a Flow the Salesforce admin owns checks and
   applies. Roundup only produces files shaped like that object; it writes nothing.
4. Each new kind of write, approved on its own.

Roundup itself writes to two places only: its own store (`data/raw/roundup.db`; in sample mode one
shared in-memory copy that starts over each night) and export files under `data/raw/exports/`.

**Roundup reads Salesforce; Claude never writes to it.** No AI tool holds Salesforce credentials.
Live mode is ordinary code that runs on a host NAC approves, with secrets kept on that host.

## The Salesforce reader

All Salesforce access goes through `roundup/salesforce/`. One interface, three backends that all
return records shaped like Salesforce's own REST answers:

| `SF_MODE` | Reads | When |
|---|---|---|
| `sample` | Invented records in `data/sample/salesforce/` | The public demo; tests |
| `snapshot` | Today's Metabase copy (`aa.portal_offering`, `aa.lodge_reservations`, `aa.group_exp`), renamed to Salesforce names through the mapping | Real mode today |
| `live` | Salesforce's REST API: GET only, plus the one POST that asks for a sign-in token | Only on an approved host, once the mapping and integration user exist |

Live mode refuses to start in sample mode, on the public Streamlit copy, or without its secrets,
and the page says why. It reads only fields on the mapping's allowlist (never `FIELDS(ALL)`, never a
field whose name or label looks sensitive), asks only for what changed since last time, slows down
as NAC's shared daily API allowance fills, and keeps each object's last good copy (marked ⚠) when
one read fails.

Moving to live takes four things and no rewrite:

1. a filled-in mapping file (`data_private/salesforce/mapping.toml`, checked offline with
   `python -m roundup.salesforce.check_mapping`)
2. an integration user the Salesforce admin creates and controls
3. secrets on an approved host
4. one setting: `SF_MODE=live`

Step by step, for the Salesforce admin and the IT Lead: [SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md),
which ends with the go / no-go checklist.

## Rules, and who may approve an exception

Every rule is a `check_*` function in `roundup/rules.py`, and every rule has an entry in
`roundup/rules_catalog.toml`: its name, what it checks, the programs it covers, whether a hit is a
**conflict** or something **to check**, the document it comes from, the role that may approve an
exception, its numbers, and whether NAC has confirmed them (`TO CONFIRM` until then). The catalog also
lists overlaps that are always allowed (a group facilitator's whole day with a group, helping with a
program during it), shared equipment pools (adaptive and fat tire bikes) and departments piloting
Roundup. About the data lists all of it.

An exception is approved on Conflicts by the role the catalog names. It stays listed, marked
**Approved**, stops counting as a conflict, and can be withdrawn; the change log keeps who approved it
(by role) and when. A new rule without a catalog entry fails `tests/test_catalog.py`.

## Roundup's own store

`roundup/store.py` keeps the planning that lives in Outlook and spreadsheets today, in tables shaped
like the Salesforce objects they could become (`Roundup_Assignment__c`, `Roundup_Availability__c`,
`Roundup_Exception_Approval__c`, `Roundup_Staff_Level__c`, …): assignments and duties (drafts until
published), weekly hours and time off (never a reason), horses and their time out, change requests,
approved exceptions, instructor levels, the import files made, and a change log. Who may change what
follows the table in "Who it's for" (`store.RIGHTS`, narrowed rule by rule in `roundup/rulesettings.py`).
In real mode it's one SQLite file, `data/raw/roundup.db` (back it up). In sample mode everyone using the
demo shares one in-memory copy of the sample's store seed, so what one tester sends reaches the next. The
sample's calendar follows today (`roundup/sampleshift.py`): its two template weeks take turns from the week
before today's to three weeks after it, and the seed is built from that calendar, its planted examples in the
week after today's (`data/sample/store_seed.json` when the sample is shown on its own dates). The store
starts over each night, whenever the app restarts or loads new code, and when someone starts it over from
**Sample data** in the sidebar (on the public demo, with the owner's reset code). With
`ROUNDUP_DEMO_STORE=private`, each browser tab gets a copy of its own instead (decision 3 in
[DECISIONS.md](DECISIONS.md)).

## Department views

| Department | Its view | Built from |
|---|---|---|
| Recreation | Home's time blocks, Open needs, Conflicts (equipment pools, allowed overlaps), Salesforce vs calendar | Outlook, Salesforce offerings |
| Adventure; Groups & Military | Groups & Military: the week, the Big Picture plan against what's reserved (by group and by night) | The Big Picture workbook, Custom Schedule, group estimates, GoMeddo lodge stays |
| Camps, Community & Education | Camp and intern weeks as banners over the day; the Interns board (shifts and duties, hours against each limit); the school term | Outlook (camps, intern and COACH calendars), the school CSV |
| Equestrian | The session sheet by day with GoMeddo's readiness, horses, volunteer spots, the sheet against Outlook and against GoMeddo | The session sheet, Outlook, GoMeddo |
| Ski & Snowboard | The Audit (Salesforce's ski bookings against the sheet, lesson by lesson, and what changed), today, the week, the season, volunteer shifts, CE, Lesson coverage, Who could cover from the check-offs, the ski-only TV board, Ski lessons on a phone | The ski sheet, Salesforce offerings and its ski daily log, the check-offs and the lesson coverage sheet, the volunteer and CE sheets |
| Volunteers | Open needs → Volunteers (the volunteer team's first tab), and the HandsOn Connect file on Prepare files | Every program source; HandsOn Connect counts |
| Lodge and operations | Lodge: rooms by night, turnovers against housekeeping, the plan by night; Vehicles & rooms with shared equipment | GoMeddo lodge stays, Outlook |

## Running it

Day to day (start, refresh, change a rule, fix the usual problems): [RUNBOOK.md](RUNBOOK.md).
