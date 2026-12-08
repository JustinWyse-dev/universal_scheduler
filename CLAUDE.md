# CLAUDE.md: NAC Roundup

A Streamlit scheduling hub for the National Ability Center. Python 3.11+, entry point `app.py`,
dependencies in `requirements.txt` (`requirements-dev.txt` adds pytest). The owner works on Windows:
every command in docs must work in PowerShell, using `.\.venv\Scripts\python.exe`.

## Ground rules (never break these)

1. **Real data stays on this machine.** Write real data only to `data/raw/`. `data/raw/` is in
   `.gitignore`; check with `git check-ignore data/raw/x` before writing. Never commit real data,
   exports, tokens or secrets. The GitHub repository is public: anyone can read every commit.
2. **Two modes.** `DATA_MODE` (env var or `roundup/config.py`) is `real` (reads `data/raw/`), `sample`
   (reads `data/sample/`, invented names) or `auto`. If `data/raw/` has no snapshot the app falls
   back to sample mode and shows a "Sample data" banner. Sample mode is the only version that may be
   deployed publicly (Streamlit Community Cloud).
3. **Read-only.** Never create, edit, accept, decline or delete anything in Outlook, Metabase or
   Salesforce. Connector calls happen only inside `/refresh-data`; the Python app only reads files and
   never calls a connector.
4. **Data minimization.** This hub needs schedules, not participant records (list below).
5. **Metabase tables.** Don't use `aa.experiences` (participant-level and sensitive). Never use
   `aa.month_totals` or `aa.month_totals_v2`.
6. **No login in this draft.** The sidebar "View as" selector simulates roles.
7. The header always shows **Data as of <time>**.
8. Tests use only invented data. No real names, addresses or events in `tests/`, `data/sample/`,
   `roundup/config.py` or any other committed file.

## Data minimization: never pull or store

- Disability, diagnosis, health, medical or support-need details
- Height, weight, age or date of birth
- Contact details: phone numbers, email addresses in text, home addresses, emergency contacts
- Partner and guest attendees (anyone outside `@nationalabilitycenter.org` / `@discovernac.org`)
- Scholarship, payment, price, revenue or billing fields
- Teams/Zoom/Meet join links, meeting IDs, passcodes, dial-in numbers
- Full event bodies (only the whitelisted note lines: Lesson Time, Staff, Interns/Volunteer,
  Scheduled By, Date Scheduled)
- Medical or personal reasons for time off (shown as "Time off")
- Participant names in individual-lesson subjects are masked to initials
  (`MASK_PARTICIPANT_NAMES` in `roundup/config.py`)

Cleaning happens twice: while `/refresh-data` pulls, and again in `roundup/refresh.py` and the
source readers (`roundup/sources/common.py`). Metabase readers keep only whitelisted columns
(`roundup/sources/metabase.py`).

## Where things live

- **Rules**: `roundup/rules.py`. Each rule is its own `check_*` function returning `Violation`s
  (severity `"conflict"` or `"check"`, the event ids involved, a message and a recommendation).
  `run_all_checks()` runs them all; `find_availability()` reuses the same checks on candidate blocks.
  Tests: `tests/test_rules.py`.
- **Rule settings**: `roundup/config.py` (time blocks, seasons, per-block limits, bike sharing,
  weekdays-only programs, hour limits, days off, support ratios, booking priority). Values marked
  `TO CONFIRM` still need NAC sign-off.
- **Parsing**: `roundup/sources/outlook.py` (subject conventions such as `HOLD -`, `GF -`, `B05 -`,
  program codes), `metabase.py`, `manual.py`; shared cleaning in `common.py`. Tests:
  `tests/test_parsers.py`.
- **Loading**: `roundup/data.py` is the only module pages call for data.
- **Calendars**: `CALENDARS` in `roundup/config.py` (label, group, color family, tailored view);
  placement rules in `roundup/calendars.py`. Colors come from seven families (`CALENDAR_FAMILIES`):
  give a new calendar an existing family. Families must pass `tests/test_branding.py` in light and
  dark (contrast, color-blind separation, never mistaken for Moab Orange); see `docs/BRANDING.md`.
- **Program schedule files**: `roundup/sources/ski.py` (the ski sheet, a Google Sheet downloaded as
  Excel and imported with `.\.venv\Scripts\python.exe -m roundup.import_schedule ski "<xlsx>"`) and
  `roundup/sources/school.py` (`data/raw/school_district.csv`). Tests: `tests/test_schedules.py`.
- **Ski sheet and Salesforce**: `roundup/skisync.py`. Salesforce knows what is booked and never lists an
  instructor; the ski sheet knows who teaches. They are matched by day and half day and compared as
  totals, never booking by booking (that would take participant records). Never add instructors to a
  Salesforce offering's `staff`: the same person would then look double-booked. Home and Calendar show
  each lesson once (`ui.Context.fold_ski`). Tests: `tests/test_skisync.py`.
- **Pages**: `roundup/views/` (one file per page; tailored program views in `programs.py`); shared UI,
  branding, the shared day (`?day=`) and the event pop-up in `roundup/ui.py`.
- **Words on screen**: plain ones. "Salesforce", not "Portal"; a vehicle or room with two bookings at
  once is "double-booked", not a "collision"; a lesson "needs an instructor". Write real plurals
  ("1 day off", "2 days off"), never "day(s)".
- **Branding**: navy `#003C69` primary, Duct Tape Grey `#5F6063`, Moab Orange `#C75B12` as a sparing
  accent only (never a tint or text background), Splore Green `#718F40`. WCAG AA contrast; never
  signal by color alone (status icons, labels and borders too). Notes in `docs/BRANDING.md`; tests in
  `tests/test_branding.py`.

## Refresh procedure

1. In Claude Code run `/refresh-data` (procedure in `.claude/commands/refresh-data.md`). It pulls
   Outlook shared calendars (Microsoft 365 connector) and Metabase tables (`aa.portal_offering`,
   `aa.lodge_reservations`, `aa.group_exp` future estimates) into `data/raw/staging/`. If the user
   gives the ski sheet as an Excel file, it imports that too, so both sides of the ski comparison
   are fresh.
2. It then runs `.\.venv\Scripts\python.exe -m roundup.refresh --start YYYY-MM-DD --end YYYY-MM-DD`,
   which cleans again, writes `data/raw/*.csv` and `refreshed_at.txt`, and deletes staging.
3. The running app picks up the new files automatically.
4. Report new rooms, vehicles or calendars found so they can be added to `roundup/config.py`.

The Ski & Snowboard calendar (`nac.skiboard@`) is commented out in `OUTLOOK_CALENDARS` until this
account has shared access. HandsOn Connect isn't in Metabase: volunteer shifts come in as a manual
drop in `data/raw/manual/`.

## The live copy

The sample-data version runs at https://nac-roundup-demo.streamlit.app (Streamlit Community Cloud,
Python 3.12, secret `DATA_MODE = "sample"`). It follows the `main` branch on GitHub and redeploys by
itself a minute or two after `main` changes. Work on a branch; push to `main` only what is tested
and safe for anyone to see, and only when the owner asks for the live copy to be updated.

## Before you finish a change

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Then start the app headless and confirm every page loads in both modes:

```powershell
$env:DATA_MODE = "sample"; .\.venv\Scripts\streamlit.exe run app.py --server.headless true
```

```powershell
$env:DATA_MODE = "real"; .\.venv\Scripts\streamlit.exe run app.py --server.headless true
```

If sample data shapes change, regenerate with `.\.venv\Scripts\python.exe -m roundup.sample_data`
and keep the planted rule violations that `tests/test_rules.py` expects.

Git isn't on PATH in Claude Code shells on this machine; prefix with
`$env:Path = "$env:LOCALAPPDATA\Programs\Git\cmd;$env:Path"`.
