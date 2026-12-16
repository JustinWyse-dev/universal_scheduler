# How Roundup fits together

Roundup puts every NAC schedule in one place so staff can plan, see what's broken and fix it in the
system that owns the record. This page says who it's for, where its data comes from, what it may
write, and how it moves from snapshot files to a live, read-only Salesforce connection.

## Who it's for

The chief programming officer asked in December: what are the goals of this system, and who is it
for? These people, in this order:

| Who | Their question | Main screen | What they can change in the demo |
|---|---|---|---|
| Program managers and schedulers | Is my day covered, and what's broken? | Their program view, Conflicts, Booking | Assignments, availability, duties, volunteer needs, change requests, exports |
| Leadership (the chief programming officer and the associate program directors) | The whole picture of the day and week | Home, the time-block overlay | Nothing (view only) |
| Instructors, specialists and interns (many without Salesforce, some without Outlook) | Where am I, when, and with what? | My schedule, `.ics`, the TV board | Their own availability (proposed; a manager approves) |
| Volunteer team | What volunteer needs are there, and are they covered? | Volunteer needs | Volunteer needs, the HandsOn Connect export |
| Lodge and operations | Rooms, turnovers, vans | Lodge by night, Vehicles & rooms | Nothing (view only) |
| Shared screens | What's happening now? | The TV board | Nothing; display role only |

The sidebar's **View as** picks one of these roles. There's no sign-in yet, so the roles only show
what each person would see and change; they don't protect anything.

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

Roundup itself writes to two places only: its own store (`data/raw/roundup.db`; in sample mode a
throwaway in-memory copy) and export files under `data/raw/exports/`.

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
