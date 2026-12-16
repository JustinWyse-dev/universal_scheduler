# Next phase: live data and building schedules in Roundup

> Both this plan and [PHASE_1.md](PHASE_1.md) are parked. The current proposal keeps Roundup as the
> Streamlit app, reading Salesforce read-only: see [ARCHITECTURE.md](ARCHITECTURE.md).

A plan, not a build. Nothing here is decided until the questions at the end are answered.

## What's being asked for

- Everything refreshes by itself, consistently, without someone running `/refresh-data`.
- Program managers build their schedules in full in Roundup: sessions, shifts, who works them,
  rooms and vehicles, with drafts they can save and come back to.
- Directories of staff, volunteers and participants, read from BigQuery (through the same tables
  Metabase uses).
- Volunteer shifts from HandsOn Connect, where volunteers keep signing up directly.

## What this changes in today's ground rules

These rules are in `CLAUDE.md`. Each change needs an explicit yes before any code is written.

| Today | Next phase |
|---|---|
| Read-only: the app writes nothing anywhere | Roundup keeps its own store for what managers write (drafts, shifts). It still never writes into Outlook, Salesforce or HandsOn Connect |
| Snapshot files, pulled by Claude with `/refresh-data` | The app reads BigQuery and Outlook itself, refreshing every few minutes, with a "Refresh now" button |
| No login; "View as" pretends to be a role | Sign-in with NAC Microsoft accounts; what you see and can edit follows your role and program |
| The only hosted copy is the public sample one | The real-data copy runs on a private host behind sign-in. The public copy stays sample data only |
| No participant records | A participant directory is participant-level data, so it needs its own decision (below) |

What doesn't change: the repository stays free of real data, names and secrets; no disability,
health or support-need details; no `aa.month_totals` tables.

## How it would work

**Sign-in and hosting.** Streamlit has sign-in built in (`st.login`), and it works with Microsoft
Entra ID, so staff sign in with their NAC account. The real-data app moves to a private host: Google
Cloud Run sits next to BigQuery and needs no stored keys; Azure App Service sits next to Microsoft 365.
NAC IT would pick one and own the app registration.

**Live reads.** Each reader in `roundup/sources/` gets a live version; the pages and rules don't
change (they only call `roundup/data.py`).

- BigQuery: a read-only service account that can see only the views Roundup needs, keeping the same
  column whitelists as today (`roundup/sources/metabase.py`).
- Outlook: Microsoft Graph, reading the shared calendars only (`Calendars.Read`, limited to those
  mailboxes by IT). The stub is `load_live_graph()` in `roundup/sources/outlook.py`.
- Each source keeps its own "as of" time in the header, so a slow source is visible, not hidden.

**HandsOn Connect.** It isn't in Metabase today (volunteer shifts come in as a manual file). HandsOn
Connect runs on Salesforce, so the data team may be able to copy its shift and sign-up tables into
BigQuery the way the Salesforce bookings arrive now. That is a question for the data team. Until then
the manual drop keeps working.

**Building schedules.** What managers write goes into Roundup's own small database: schedules
(program, week or season, draft or published), the sessions and shifts in them, who is assigned, and
a history of who changed what and when.

- A draft shows on Calendar and Program schedules marked "✎ Draft" (the status and its dotted style
  already exist) and runs through the same rules as everything else, so a manager sees a
  double-booked van or a missing instructor *before* publishing.
- A program manager edits their own program; leadership sees everything; staff see their own shifts.
- Recommended store: a small Postgres database (Cloud SQL). It handles many small edits and history
  well, and BigQuery can query it directly, so Metabase reports can include Roundup's schedules. A
  separate BigQuery dataset would also work for a pilot, but edits are slower there.

**Directories.**

- Staff: needs a source of record (HR system, Microsoft 365 directory or a Salesforce table). Today
  Roundup only knows staff who appear on calendars, plus `data/raw/staff_overrides.csv`.
- Volunteers: from the HandsOn Connect copy in BigQuery, once it exists.
- Participants: name, program and upcoming sessions at most, visible only to the program that serves
  them. Contact details, ages, health and support needs stay out. This needs sign-off from whoever
  owns participant privacy at NAC.

## Phases

1. **Private host and live reads.** Sign-in, BigQuery and Outlook read live, staff directory. Nothing
   written yet. Replaces `/refresh-data`.
2. **Building schedules.** Drafts, sessions and shifts, assigning staff, rooms and vehicles, conflict
   checks while you edit, publish, history.
3. **Volunteers and participants.** HandsOn Connect shifts once they're in BigQuery; participant
   directory after privacy sign-off.
4. **Optional: send published schedules to Outlook.** Writing into Outlook needs a bigger permission
   (`Calendars.ReadWrite`), so it is its own decision.

## Decisions needed

1. Private host with NAC sign-in for the real-data app: yes? Which host (Google Cloud or Azure), and
   who at NAC IT owns it?
2. Where drafts and shifts are stored: Postgres (recommended) or BigQuery?
3. Once a schedule is published in Roundup, is that the schedule of record, or do managers still
   enter it in Salesforce or Outlook?
4. Participant directory: which fields, who sees them, and who signs off?
5. HandsOn Connect into BigQuery: who asks the data team?
6. The staff directory's source of record.
7. Updating the ground rules in `CLAUDE.md` to match the answers above.
