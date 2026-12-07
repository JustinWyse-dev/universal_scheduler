# NAC Roundup

Every National Ability Center schedule in one place: Outlook shared calendars, Salesforce Portal
offerings, Booker25 lodge stays and Salesforce group estimates, merged into one read-only hub that
flags scheduling-rule conflicts before they happen.

This is a **first draft**. It reads snapshot files only. It never creates, edits or deletes anything
in Outlook, Metabase or Salesforce, and it has no login yet (a "View as" selector simulates roles).

## Pages

| Page | What it's for |
|---|---|
| Today | One day at a glance: programs, groups, who's working, vehicles and rooms, manager on duty, today's conflicts |
| Calendar | Week/month/day calendar of everything, filterable by department, location, program, status and person |
| Find availability | Open time blocks for a program, group size and support level, with the reason each closed block is closed |
| Conflicts | Every rule hit with its evidence and source links; dismiss false positives for the session; pending holds and requests; a meeting agenda |
| Staff & hours | Weekly hours scheduled on the shared calendars, days off, flags against the staffing rules |
| Resources | Vehicles, bookable rooms and lodge rooms on a timeline, with collisions |
| Data health | What was loaded, what couldn't be read, and what still needs confirming |

Every event detail shows **Who needs to know** and a link back to the source. Every filtered view can
be downloaded as CSV or `.ics`.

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

It pulls the shared Outlook calendars and three Metabase tables (Portal offerings, Booker25 lodge
stays, Salesforce group estimates) into `data/raw/staging/`, then builds the snapshot with:

```powershell
.\.venv\Scripts\python.exe -m roundup.refresh --start 2026-11-30 --end 2027-01-04
```

The app notices new files and reloads on its own; the header shows **Data as of** the refresh time.
The full procedure, including exactly which fields are kept, is in `.claude/commands/refresh-data.md`.

Sources that aren't in Metabase (HandsOn Connect volunteer shifts, a Ski & Snowboard export, a
Groups & Military spreadsheet) can be dropped as CSV into `data/raw/manual/`. File-name patterns and
column mappings are in `MANUAL_SOURCES` in `roundup/config.py`. Excel files also work after
`.\.venv\Scripts\python.exe -m pip install openpyxl`.

Per-person settings for real staff (role, department, hourly or salaried, weekly hour limit) go in
`data/raw/staff_overrides.csv`, which is never committed. `data/sample/staff_overrides.csv` shows the
columns.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use only invented data (`tests/conftest.py` and `data/sample/`).

## Deploy sample mode to Streamlit Community Cloud

`data/raw/` is git-ignored, so the repository only ever contains sample data, and a deployed copy
falls back to sample mode on its own.

1. Push the repository to GitHub (it can stay private; Community Cloud can deploy private repos you
   own).
2. Go to https://share.streamlit.io, choose **Create app**, pick the repository and branch, and set
   the main file to `app.py`.
3. Under **Advanced settings**, choose Python 3.12 and add this secret so the mode is explicit:

   ```toml
   DATA_MODE = "sample"
   ```

4. Deploy. The app shows the **Sample data** banner on every page.

Before pushing, check that no real data is staged:

```powershell
git status --short; git check-ignore data/raw/x
```

The second command must print `data/raw/x`.

## Moving to live connections later

The pages only ever call `roundup/data.py`, which reads through the source modules in
`roundup/sources/`. To go live, replace a snapshot reader with a live one there; the pages and rules
don't change.

- **Outlook calendars**: Microsoft Graph `calendarView` on each shared mailbox with an Entra ID app
  registration (`Calendars.Read`). A stub with the details is `load_live_graph()` in
  `roundup/sources/outlook.py`.
- **Portal offerings, lodge stays, group estimates**: query BigQuery (dataset `aa`) directly with a
  read-only service account, or a saved Metabase question through its API. Keep the same column
  whitelists as `roundup/sources/metabase.py`.
- **Sign-in**: replace the "View as" selector with Entra ID sign-in and map each person to a role.
- **Secrets**: keep keys in `.streamlit/secrets.toml` locally (git-ignored) or in the hosting
  platform's secrets, never in the repository.

## Where things live

| Path | What |
|---|---|
| `app.py` | Entry point: page navigation, header, footer |
| `roundup/config.py` | Everything you might want to change: brand, departments, locations, time blocks, program codes, rule limits |
| `roundup/rules.py` | Every scheduling rule, each its own function, plus Find availability |
| `roundup/data.py` | Loads the snapshot for the current mode |
| `roundup/sources/` | One reader per source, plus shared cleaning |
| `roundup/refresh.py` | Builds `data/raw/` from `/refresh-data` staging files |
| `roundup/sample_data.py` | Generates `data/sample/` |
| `roundup/views/` | One file per page |
| `roundup/ui.py` | Shared layout, branding, event details and downloads |
| `docs/BRANDING.md` | Brand notes taken from the NAC website |
| `tests/` | pytest suite |

## Still to confirm with NAC staff

Values marked **TO CONFIRM** in `roundup/config.py`: season boundaries, which programs run in which
season, support-level staffing ratios, whether individual lessons count toward the per-block program
limit, and whether "Park City Mountain Village" means McGrath Mountain Center. The logo file
`assets/nac_logo.png` isn't in the repository yet; until it is, the header shows the name in navy text.
