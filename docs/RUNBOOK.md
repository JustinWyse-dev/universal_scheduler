# Running Roundup: the runbook

How to start Roundup, keep its data fresh, change a rule, and fix the usual problems, so it isn't a
one-person tool. Every command is for Windows PowerShell, run from the repository folder. How the
pieces fit is in [ARCHITECTURE.md](ARCHITECTURE.md); connecting Salesforce live is in
[SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md).

## Start and stop

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

Open http://localhost:8501. Stop it with Ctrl+C in that window. First time on a computer, set it up
first (README, "Run it locally").

Which data it shows is `DATA_MODE`: `real` (the snapshot in `data/raw/`), `sample` (invented data)
or `auto` (real when there is a snapshot). To force sample mode for a demo:

```powershell
$env:DATA_MODE = "sample"; .\.venv\Scripts\streamlit.exe run app.py
```

## Keep the data fresh (daily)

| What | How | Where it lands |
|---|---|---|
| Outlook calendars and Metabase (offerings, lodge, group estimates and history) | In Claude Code, run `/refresh-data`. It pulls into `data/raw/staging/`, then cleans and writes the snapshot | `data/raw/*.csv`, `refreshed_at.txt` |
| The ski sheet | Download the Google Sheet as Excel, then `.\.venv\Scripts\python.exe -m roundup.import_schedule ski "<file>.xlsx"` | `data/raw/ski_schedule.csv` |
| The Equestrian session sheet | Same, with `equestrian` | `data/raw/equestrian_schedule.csv` |
| Ski volunteer shifts, CE trainings | Same, with `ski-volunteers` or `ski-ce` (counts only) | `data/raw/ski_volunteers.csv`, `ski_ce_trainings.csv` |
| The ski check-offs and lesson coverage sheet | Same, with `ski-checkoffs` or `ski-coverage`, after the refresh (names matched to the staff list; counts only) | `data/raw/ski_checkoffs.csv`, `ski_coverage.csv` |
| Salesforce's ski daily log | Same, with `ski-bookings`, only where lesson-by-lesson matching is on (`ROUNDUP_SKI_AUDIT_PARTICIPANTS=1` and the host's `ROUNDUP_MATCH_KEY`) | `data/raw/ski_bookings.csv`, with dated copies in `data/raw/snapshots/` |
| The Big Picture plan | Same, with `bigpicture` (group names, days, head counts, rooms) | `data/raw/big_picture.csv` |
| HandsOn Connect shifts | Drop the export in `data/raw/manual/` | read as it is |

If `/refresh-data` can't run, the refresh can be finished by hand from staging files:

```powershell
.\.venv\Scripts\python.exe -m roundup.refresh --start 2026-12-08 --end 2027-01-12
```

The running app picks up new files by itself. Every page's header shows **Data as of**; **About the
data** shows each source's own time, and ⚠ marks one older than 30 hours.

## What lives where

| Folder or file | What it holds | In git? |
|---|---|---|
| `data/raw/` | The real snapshot, Roundup's own store (`roundup.db`), import files made (`exports/`) | **Never** (git-ignored) |
| `data/sample/` | Invented data for the public demo and the tests | Yes |
| `data_private/` | Private notes and NAC's real Salesforce mapping | **Never** |
| `roundup/rules_catalog.toml` | Every rule: its name, numbers, source, approver, status | Yes |
| `roundup/config.py` | Calendars, departments, rooms, vehicles, time blocks, seasons | Yes |

Check that real data can't be committed (it must print `data/raw/x`):

```powershell
git check-ignore data/raw/x
```

**Back up** `data/raw/roundup.db` (assignments, availability, duties, levels, approvals and the change
log) wherever NAC keeps backups. Everything else in `data/raw/` can be pulled again.

## Change a rule's number

1. Open `roundup/rules_catalog.toml` and find the rule by its name.
2. Change the number under its `[rule.settings]`, and set `status = "confirmed"` once NAC has signed off.
3. Run the tests (below). `tests/test_catalog.py` checks the catalog is sound.
4. Restart the app. **About the data → Rules Roundup checks** shows the new number.

Who may approve an exception to a rule is its `exception_approver` (a "View as" role).

## A new room, vehicle or calendar

`/refresh-data` reports new rooms, vehicles and calendars it found. Add each to `roundup/config.py`
(`CALENDARS` for a calendar, with one of the existing color families), run the tests, restart.

## Before any change goes in

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Then open every page in both modes (the headless commands in `CLAUDE.md`). For a layout change, also
look at phone size and with Accessibility & display on (extra-large text, high contrast, dark mode).

## The public demo

The sample-data copy at the Streamlit Community Cloud address in the README follows the `main` branch.
Streamlit Cloud pulls each push within a minute or two and the app loads the new code on the next page
load (`roundup/code_reload.py`). If it still shows the old pages five minutes after a push, reboot it:
sign in at share.streamlit.io, click ⋮ beside the app and choose **Reboot app**. Push to `main` only
what is tested and safe for anyone to see. It only ever shows sample data: live Salesforce mode refuses to run there.

Everyone using the demo shares one invented schedule, so one tester's changes reach the next. It starts
over each night and whenever it loads new code. To start it over by hand, open **Sample data** in the
sidebar and choose **Start the sample data over**; on the live copy it may ask for the reset code the owner
holds (ask 9 in [ASKS.md](ASKS.md)). After some hours without a visitor it goes to sleep, and the first
visitor wakes it.

## When something goes wrong

| What you see | What to do |
|---|---|
| A **Sample data** banner when you expected real data | `data/raw/` has no snapshot. Run `/refresh-data`, or check `DATA_MODE` isn't `sample` |
| **⚠ Some data may be out of date** | A source is older than 30 hours. Refresh it (table above); About the data says which |
| A program's tab says **No … yet** | That sheet hasn't been imported. The message says who has it and the command |
| A page shows a red error box | Note the page and the "View as" role, run the tests, and open an issue. Switching the sidebar's **Data source** to **Sample data** shows whether it's the data or the code |
| **Unparsed events** on About the data | A subject Roundup can't read. Fix the subject in Outlook to follow the conventions, or add the pattern in `roundup/sources/outlook.py` with a test |
| An import file is refused on **Prepare files** | It says why: a source over a day old (refresh it), a conflict in its rows (fix it first), or a row that doesn't fit the template |
| Live Salesforce is "off" on About the data | It says why (sample mode, the public copy, or a missing setting). Roundup reads the snapshot meanwhile; see SALESFORCE_CONNECT.md |
| Roundup's own store looks wrong | Its change log (Assignments → Change log) lists every change, who made it (by role) and when. Restore `roundup.db` from the backup if needed |
| The demo shows someone else's changes | Everyone using the demo shares it. Start it over (**Sample data** → **Start the sample data over** in the sidebar; on the live copy it may ask for the owner's reset code), or wait: it starts over each night |

## Who to ask (by role)

| About | Ask |
|---|---|
| A program's schedule, sheet or rule | That program's manager |
| Salesforce objects, fields, the integration user | The Salesforce admin |
| Microsoft 365 access, the host, secrets | The IT Lead |
| HandsOn Connect and volunteer exports | The volunteer team |
| Priorities, and whether a change goes live | The associate program director who owns Roundup |
