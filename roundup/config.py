"""Central settings for NAC Roundup.

Everything a non-developer might want to change lives here: the app name,
brand colors, departments and how sources map to them, locations, time
blocks, program codes and the NAC scheduling rules. Values marked
"TO CONFIRM" are placeholders that NAC staff still need to check.

The numbers each rule checks against live in roundup/rules_catalog.toml (with the
document each comes from and who may approve an exception); this file reads them
from there, so change them in the catalog.

No real people belong in this file: it is committed and the sample version of
the app is public. Per-person settings (roles, hour limits) for real data go
in data/raw/staff_overrides.csv, which is never committed.
"""
from __future__ import annotations

import os
from datetime import date, time
from pathlib import Path

from .catalog import default_setting as _rule_setting  # NAC's defaults; Conflicts > Rules can change them
from .catalog import full_lodge_days as _full_lodge_days, red_days as _red_days

# ---------------------------------------------------------------------------
# App identity
# ---------------------------------------------------------------------------
APP_NAME = "NAC Roundup"
ORG_NAME = "National Ability Center"
TAGLINE = "Every NAC schedule in one place"
FOOTER_LINE = "Empowering individuals with disabilities for over 40 years."
TIMEZONE = "America/Denver"
# From nationalabilitycenter.org (Dec 8, 2026): the site's white logo, rendered
# to PNG at three times display size. The browser tab shows Roundup's own mark
# (assets/roundup-mark.svg drawn at 192 pixels; roundup/brand.py).
LOGO_ON_DARK_PATH = "assets/nac-logo-white.png"  # in the navy top bar (every mode)
ICON_PATH = "assets/roundup-icon.png"
LOGO_ALT = "National Ability Center logo"

# ---------------------------------------------------------------------------
# Data mode
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
# The real snapshot (and Roundup's own store, roundup.db) live in data/raw/, which git ignores. A host
# can move it with ROUNDUP_DATA_DIR, e.g. an Azure Files share mounted at /mnt/roundup-data on NAC's
# Azure copy (docs/AZURE_DEPLOY.md). A relative path is taken from this folder. Unset = data/raw/.
_DATA_DIR_SETTING = os.environ.get("ROUNDUP_DATA_DIR", "").strip()
if _DATA_DIR_SETTING:
    RAW_DIR = Path(_DATA_DIR_SETTING).expanduser()
    RAW_DIR = RAW_DIR if RAW_DIR.is_absolute() else ROOT / RAW_DIR
else:
    RAW_DIR = ROOT / "data" / "raw"      # real snapshot, never committed
SAMPLE_DIR = ROOT / "data" / "sample"    # generated fake snapshot, committed
MANUAL_DIR = RAW_DIR / "manual"          # optional manual drops (CSV/XLSX)

# "real" reads data/raw/, "sample" reads data/sample/. "auto" (default) uses
# real when data/raw/outlook_events.csv exists, otherwise sample.
DATA_MODE = os.environ.get("DATA_MODE", "auto").strip().lower()

# Refresh window for /refresh-data.
REFRESH_DAYS_BACK = 7
REFRESH_DAYS_AHEAD = 28
# Sales looks months ahead (Wave 23), so the refresh pulls Salesforce offerings and group bookings this far.
REFRESH_SALES_DAYS_AHEAD = 183  # TO CONFIRM: about six months, Sales' longest horizon

# Individual lesson subjects often contain the participant's name
# ("IC - First Last"). When True the app shows initials instead.
MASK_PARTICIPANT_NAMES = True
# Subjects on these calendars name COACH's supported volunteers ("Barn Chores - Name", "Name OFF",
# "Name on Campus", "Name Out of Town", "... with Name"). With MASK_PARTICIPANT_NAMES on, those
# first names become initials unless they belong to an NAC person invited to the event.
MASK_NAME_CALENDARS = ("coachinterns", "equestrian")
# Confirmed volunteers by first name and last initial in Day and Agenda views and the details pop-up
# (approved Dec 16, 2026: Roundup is an inward-facing tool). Sample mode always shows its invented
# names; real data shows names only when this is on. Off by default. Never on the TV board, in
# exports or in screenshots. Set ROUNDUP_SHOW_VOLUNTEER_NAMES=1 to turn it on.
SHOW_VOLUNTEER_NAMES = os.environ.get("ROUNDUP_SHOW_VOLUNTEER_NAMES", "").strip().lower() in ("1", "true", "yes", "on")
# The demo's own data (sample mode): "shared" = one copy for everyone testing on this server, so a
# change one tester makes is there for the next (and on the TV board); "private" = a copy per browser.
DEMO_STORE = "private" if os.environ.get("ROUNDUP_DEMO_STORE", "").strip().lower() == "private" else "shared"
# The barn cat easter eggs (roundup/barncat.py): five still drawings of the barn cat, one in each of five places.
# On for every role, in both modes; ROUNDUP_BARN_CAT_EGGS=0 turns them off.
BARN_CAT_EGGS = os.environ.get("ROUNDUP_BARN_CAT_EGGS", "").strip().lower() not in ("0", "false", "no", "off")

# Salesforce Lightning base URL for "open in Salesforce" links, e.g.
# "https://<your-domain>.lightning.force.com". Blank = no link (always blank in sample mode).
SALESFORCE_BASE_URL = os.environ.get("SALESFORCE_BASE_URL", "")
# "Open the sheet" links for the sheets Roundup imports. Set them on the machine that runs Roundup
# (never in a committed file: the sheets hold names). Blank = no link.
SHEET_LINKS = {"ski": os.environ.get("ROUNDUP_SKI_SHEET_URL", "").strip(),
               "equestrian": os.environ.get("ROUNDUP_EQ_SHEET_URL", "").strip()}

# ---------------------------------------------------------------------------
# Salesforce reader (roundup/salesforce/; CLAUDE.md rule 9)
# ---------------------------------------------------------------------------
# "sample" (invented Salesforce-shaped records), "snapshot" (the Metabase copy /refresh-data pulls)
# or "live" (read-only REST, only on a host NAC approves). Blank = follow DATA_MODE: sample mode reads
# sample records, real mode reads the snapshot. Live is never the default.
SF_MODE = os.environ.get("SF_MODE", "").strip().lower()
# "integration": one API-only user whose sensitive fields are hidden by field-level security.
# "as_user": each signed-in scheduler's own Salesforce permissions (needs Entra sign-in; not built yet).
SF_AUTH = os.environ.get("SF_AUTH", "integration").strip().lower()
SF_API_VERSION = "v64.0"  # TO CONFIRM with the Salesforce admin
SF_MAPPING_EXAMPLE = ROOT / "roundup" / "salesforce" / "mapping.example.toml"
SF_MAPPING_PRIVATE = ROOT / "data_private" / "salesforce" / "mapping.toml"  # NAC's real mapping, never committed
SF_SAMPLE_DIR = SAMPLE_DIR / "salesforce"
SF_CACHE_DIR = RAW_DIR / "salesforce"  # live mode's last good copy of each object (allowlisted fields only)
# NAC's daily API allowance is shared with every other integration. Slow down past the first share
# of it and stop (keeping the last good copy) past the second. TO CONFIRM with the Salesforce admin.
SF_LIMIT_SLOW_AT = 0.70
SF_LIMIT_STOP_AT = 0.85
SF_FULL_SYNC_HOURS = 24        # between incremental syncs (by SystemModstamp), re-read everything
SF_LIVE_REFRESH_SECONDS = 300  # how often live mode looks again
# How old a source may be before Roundup marks it stale (⚠︎ on its "as of"), in hours. TO CONFIRM.
STALE_AFTER_HOURS = 30
# Exports (Phase 5) refuse to build from a source older than this, in hours (catalog: export_stale).
EXPORT_MAX_AGE_HOURS = int(_rule_setting("export_stale", "max_age_hours", 24))
# A prepared file should be uploaded, then deleted, within this many hours (its manifest says when). TO CONFIRM.
EXPORT_EXPIRES_HOURS = 24
# GoMeddo schedule import: "a" = GoMeddo's own schedule CSV (preferred; columns TO CONFIRM), "b" = a raw
# B25__Reservation__c import.
GOMEDDO_IMPORT_FORMAT = "a"
# Equestrian lesson kind (session sheet) -> the HandsOn Connect opportunity its volunteers sign up on.
# These are the sample's opportunities; NAC's own go in data_private/salesforce/hoc_opportunities.json
# (same shape, never committed). TO CONFIRM with the volunteer team.
HOC_OPPORTUNITIES = {"private": "Equestrian private lesson volunteers",
                     "group lesson": "Equestrian group lesson volunteers",
                     "group": "Equestrian group lesson volunteers",
                     "eal": "Equine assisted learning volunteers"}
HOC_OPPORTUNITIES_PRIVATE = ROOT / "data_private" / "salesforce" / "hoc_opportunities.json"
# GoMeddo resource types that are lodge rooms: lodge stays are GoMeddo reservations on these (TO CONFIRM).
GOMEDDO_LODGE_RESOURCE_TYPES = ("Lodge Room",)
# GoMeddo resource types the Equestrian pilot books (arenas and tracks), TO CONFIRM.
GOMEDDO_EQ_RESOURCE_TYPES = ("Arena", "Track")

# Sample data is generated around this date. When today falls outside the
# loaded data, pages open on this date instead.
SAMPLE_ANCHOR_DATE = date(2026, 12, 7)
SAMPLE_SEED = 2026
# The sample follows today: sample mode reads the sample's two weeks from the anchor (Dec 7-13 and Dec 14-20,
# 2026) taking turns, week after week, around today (roundup/sampleshift.py), so every date keeps its bookings
# and ids as the weeks go by. Rows outside those two weeks are left out (sampleshift.py lists them).
# ROUNDUP_SAMPLE_FOLLOWS_TODAY=0 shows the sample on its own dates. Weekdays stay as they were. While it follows
# today, seasonal settings (SKI_SEASON, SEASONS) judge each day on its template day (sampleshift.seasons), so the
# sample is the same winter all year.
SAMPLE_FOLLOWS_TODAY = os.environ.get("ROUNDUP_SAMPLE_FOLLOWS_TODAY", "").strip().lower() not in (
    "0", "false", "no", "off")
# The weeks sample mode shows around today's: this many before it and after it (close to /refresh-data's
# REFRESH_DAYS_BACK and REFRESH_DAYS_AHEAD).
SAMPLE_WEEKS_BACK = 1
SAMPLE_WEEKS_AHEAD = 3

# ---------------------------------------------------------------------------
# Brand (NAC Brand Style Guide)
# ---------------------------------------------------------------------------
NAVY = "#003C69"          # primary
GREY = "#5F6063"          # Duct Tape Grey, secondary
ORANGE = "#C75B12"        # Moab Orange, accent only, never as a tint
GREEN = "#718F40"         # Splore Green, secondary (suits Adventure)
WHITE = "#FFFFFF"
INK = "#111111"           # near-black body text
NAVY_TINT_10 = "#E6ECF0"  # navy at 10%
GREY_TINT_10 = "#EFEFEF"  # grey at 10%

HEADING_FONT_STACK = "'Futura PT', 'Futura', 'Jost', 'Century Gothic', sans-serif"
BODY_FONT_STACK = "'Gandhi Sans', 'Lato', 'Helvetica Neue', Arial, sans-serif"
GOOGLE_FONTS_URL = (
    "https://fonts.googleapis.com/css2?family=Jost:wght@500;700"
    "&family=Lato:wght@400;700&display=swap"
)

UNASSIGNED = "Unassigned"
# Department colors come only from navy, grey, Splore Green and tints of navy
# and grey. "text" is the label color on that background; every pair is
# checked for WCAG AA (4.5:1) in tests/test_branding.py. Each department also
# has a short text tag so color is never the only signal.
DEPARTMENTS: dict[str, dict[str, str]] = {
    "Recreation": {"tag": "REC", "bg": NAVY, "text": WHITE},
    "Adventure": {"tag": "ADV", "bg": GREEN, "text": INK},
    "Ski & Snowboard": {"tag": "SKI", "bg": "#336387", "text": WHITE},   # navy 80%
    "Equestrian": {"tag": "EQU", "bg": GREY, "text": WHITE},
    "Groups & Military": {"tag": "GRP", "bg": "#7394AD", "text": INK},   # navy 55%
    "Camps/Community/Education": {"tag": "CCE", "bg": "#B3C5D2", "text": NAVY},  # navy 30%
    "Moab Rafting": {"tag": "MOAB", "bg": "#9FA0A1", "text": INK},      # grey 60%
    "Competition": {"tag": "COMP", "bg": "#CFCFD0", "text": INK},       # grey 30%
    "Equipment": {"tag": "EQP", "bg": "#D9E2E9", "text": NAVY},         # navy 15%
    "Lodge": {"tag": "LDG", "bg": "#E7E7E8", "text": INK},              # grey 15%
    "Volunteers": {"tag": "VOL", "bg": "#7F8082", "text": INK},         # grey 80%
    UNASSIGNED: {"tag": "???", "bg": WHITE, "text": INK},
}

# Requests, holds, drafts and estimates differ from confirmed events by
# outline style and a text label, not just color.
# A booking's own status, each with a mark that is its alone (Wave 22): dashed is a conflict's, "?" is Staffing
# unknown's, ✕ is No instructor's, so a hold is ◐ striped with a solid edge, a request an hourglass ("⧗" in plain
# text, icons.icon("waiting") in a badge, ui.status_badge) and "Requested", and cancelled a grey "– Cancelled".
STATUSES: dict[str, dict[str, str]] = {
    "confirmed": {"label": "Confirmed", "icon": "✔︎", "border": "solid"},
    "hold": {"label": "Hold", "icon": "◐", "border": "solid"},
    "request": {"label": "Requested", "icon": "⧗", "border": "solid"},
    "draft": {"label": "Draft", "icon": "✎", "border": "dotted"},
    "estimate": {"label": "Estimate", "icon": "≈", "border": "dotted"},
    "cancelled": {"label": "Cancelled", "icon": "–", "border": "solid"},
}
PENDING_STATUSES = ("hold", "request", "draft", "estimate")
# A booking a published Roundup plan changed (someone swapped in or added, a van, a room or a horse put on it, a new
# time) says "✎ Changed in Roundup" on the Calendar, Home's timeline, My schedule and the program boards for this many
# days after the change took effect (planning.changes_on). A draft never says it: it keeps its dotted look. TO CONFIRM.
CHANGED_MARK_DAYS = 7

# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------
LOCATIONS: dict[str, list[str]] = {
    "The Ranch": [
        "The Hub", "Hub Conference Room", "Conference Room 1", "Conference Room 2",
        "Conference Room 3", "Board Room", "MPR2", "MPR3", "Equestrian Center",
        "Lodge", "Challenge Course", "Archery Range", "Observation Room",
    ],
    "McGrath Mountain Center": ["McGrath Mountain Center", "Mountain Center Training Room"],
    "Moab": ["Moab"],
    "Offsite": ["Offsite"],
}
# Raw location text (Outlook location, Portal location_name) -> NAC location.
LOCATION_MAP = {
    "national ability center": "The Ranch",
    "the ranch": "The Ranch",
    "park city mountain village": "McGrath Mountain Center",  # TO CONFIRM
    "park city mountain": "McGrath Mountain Center",
    "mountain center": "McGrath Mountain Center",
    "mcgrath": "McGrath Mountain Center",
    "moab": "Moab",
    "round valley": "Offsite",
    "the front": "Offsite",
}

# Room mailboxes (local part of the address) -> room name. Rooms found in
# attendees that aren't listed here show on the About the data page.
ROOM_MAILBOXES = {
    "thehub": "The Hub",
    "thehubconferenceroom": "Hub Conference Room",
    "conferenceroom1": "Conference Room 1",
    "conferenceroom2": "Conference Room 2",
    "conferenceroom3": "Conference Room 3",
    "nacboardroom": "Board Room",
    "mpr2": "MPR2",
    "mpr3": "MPR3",
    "mountaincentertrainingroom": "Mountain Center Training Room",
    "mmctrainingroom": "Mountain Center Training Room",
}
# Rooms as people write them out (lower case) -> the room name used everywhere else, so a closure
# written "Multi-Purpose Room 2" blocks the same room as a booking of MPR2.
ROOM_ALIASES = {"multi-purpose room 2": "MPR2", "multi-purpose room 3": "MPR3",
                "multipurpose room 2": "MPR2", "multipurpose room 3": "MPR3",
                "mpr 2": "MPR2", "mpr 3": "MPR3"}
# Shared mailboxes that appear as attendees but are neither people, rooms nor vehicles.
SHARED_MAILBOXES = {"volunteer", "groupreservations", "equestrian", "coachinterns", "hr", "lodging",
                    "reservations", "program.office", "programoffice", "nacftemployees", "recreationschedule",
                    "outreach"}
# Attendees outside these domains (partners, schools, guests) are dropped at refresh and load:
# they aren't NAC staff, and their names and addresses are contact details this hub doesn't keep.
# example.org is the invented domain the sample data uses.
STAFF_DOMAINS = ("nationalabilitycenter.org", "discovernac.org", "example.org")
# Buildings and open areas several programs share at once (never "double-booked").
SHARED_AREAS = ("The Hub", "Equestrian Center", "Lodge", "Challenge Course", "Archery Range",
                "McGrath Mountain Center", "Moab", "Offsite")
# Programs here don't follow the campus time blocks (e.g. climbing at The Front, rafting in Moab).
OFFSITE_LOCATIONS = ("Offsite", "Moab")

# Vehicle attendee mailboxes look like B05, V12, TR03, C02, S02 (bus, van, trailer, car, Suburban).
VEHICLE_PATTERN = r"^(B|V|TR|C|S)\d{1,3}$"
VEHICLE_KINDS = {"B": "Bus", "V": "Van", "TR": "Trailer", "C": "Car", "S": "Suburban"}
# Seats by a vehicle's kind (the words of VEHICLE_KINDS), for the order Vehicles & rooms, Fill this booking and the
# Assign form offer vehicles in (roundup/places.py). TO CONFIRM with Lodge & operations: no source lists a vehicle's
# seats, so these are placeholders. A trailer carries no one.
VEHICLE_SEATS = {"Van": 12, "Bus": 24, "Suburban": 7, "Car": 4, "Trailer": 0}

# Placeholders until real data exists for them.
PLACEHOLDER_RESOURCES = [
    {"resource_id": "BIKE-ADAPT", "name": "Adaptive bike fleet", "resource_type": "bike fleet", "location": "The Ranch"},
    {"resource_id": "BIKE-FAT", "name": "Fat tire bike fleet", "resource_type": "bike fleet", "location": "The Ranch"},
    *[{"resource_id": f"HORSE-{i:02d}", "name": f"Horse {i}", "resource_type": "horse", "location": "The Ranch"}
      for i in range(1, 9)],
]

# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
# Outlook calendars pulled by /refresh-data (mailbox local part -> label).
OUTLOOK_DOMAIN = "nationalabilitycenter.org"
OUTLOOK_CALENDARS = {
    "adventureschedule": "Adventure Schedule",
    "customschedule": "Custom Schedule",
    "vehicleschedule": "Vehicle Schedule",
    "camps": "Camps",
    "internschedule": "Intern Schedule",
    # "nac.skiboard": "Ski & Snowboard",  # "NAC Ski&Board": seen as an attendee, but the
    # connector returns 404 for it (no shared access yet). Uncomment once access is granted.
    "equestrian": "NAC Equestrian",
    # These two mostly hold copies of programs that are on a calendar above. They come last:
    # when copies merge, the first calendar in this list decides the type and department.
    "volunteer": "NAC Volunteer",
    "coachinterns": "COACH Interns",
}
# Other spellings of the same mailboxes, seen as attendees. They are the same calendar:
# never pull one twice under two names.
CALENDAR_ALIASES = {"intern.schedule": "internschedule", "coach.interns": "coachinterns"}
# Mailboxes that are calendars, not people (never counted as staff).
CALENDAR_MAILBOXES = (set(OUTLOOK_CALENDARS) | set(CALENDAR_ALIASES)
                      | {"nac.skiboard", "skischedule", "nacskisnowboard"})
# Staff shifts on these calendars are intern shifts and land on Interns.
INTERN_CALENDARS = ("internschedule", "coachinterns")
# Staff shifts on these calendars also give the people on them the intern role. Not COACH:
# there the NAC people invited are coordinators and leads, and the interns are named in the
# subject (TO CONFIRM; list interns in staff_overrides.csv meanwhile).
INTERN_ROLE_CALENDARS = ("internschedule",)
# On COACH, a timed event with more NAC people than this is a gathering (an intern lunch, an
# all-staff breakfast), typed as a meeting, not a shift (TO CONFIRM).
COACH_SHIFT_MAX_PEOPLE = 3
# Those gatherings are optional: someone on a program while invited to one is a check, not a
# conflict, since they'll likely skip it (agreed Dec 8, 2026). Only meetings whose type was set
# by one of these calendars count.
GATHERING_CALENDARS = ("coachinterns",)
# Everything on these Outlook calendars also shows on this app calendar, including programs
# whose own copy is on another calendar (keys of OUTLOOK_CALENDARS -> keys of CALENDARS).
OUTLOOK_ALSO_ON = {"volunteer": "volunteers", "internschedule": "interns", "coachinterns": "interns"}

SOURCES = {
    "outlook": "Outlook shared calendars",
    "portal": "Salesforce offerings (Metabase)",
    "lodge": "Booker25 lodge reservations (Metabase)",
    "group_estimates": "Salesforce group estimates (Metabase)",
    "manual": "Manual drops",
    "ski_schedule": "Ski & Snowboard sheet (imported file)",
    "school_district": "SLC School District schedule",
    "equestrian_schedule": "Equestrian session sheet (imported file)",
    "ski_coverage": "Ski lesson coverage sheet (imported file)",  # its approved time off (data._coverage_time_off)
    "roundup": "Planned in Roundup (duties)",
}

# ---------------------------------------------------------------------------
# Ski & Snowboard daily schedule (Excel workbook, one sheet per day)
# ---------------------------------------------------------------------------
# Imported with:  python -m roundup.import_schedule ski "<path to .xlsx>"
# Only the schedule shape is kept: instructors, volunteers, AM/PM assignments,
# flex (on call) instructors, request markers as plain notes and roster head
# counts. Participant names become initials (and, with SKI_AUDIT_PARTICIPANTS on,
# a keyed hash: roundup/skikey.py); equipment and support notes (bi-ski, mono,
# VI, …) are dropped, or kept as a generic term only with SKI_AUDIT_DISCIPLINE
# on; roster names are counted, never stored. Columns: roundup/skischema.py.
SKI_SCHEDULE_FILE = "ski_schedule.csv"
# Lesson times per half day (TO CONFIRM) and the instructor shift around them.
SKI_HALF_DAYS = {"AM": (time(9, 0), time(11, 30)), "PM": (time(12, 30), time(15, 0))}
SKI_SHIFT_HALVES = {"AM": (time(8, 30), time(12, 0)), "PM": (time(12, 0), time(15, 30))}
SKI_DEFAULT_LOCATION = "McGrath Mountain Center"
# Resort codes from the workbook key; lessons there are off campus. PCM is TO CONFIRM.
SKI_RESORTS = {"DV": "Deer Valley", "CY": "Canyons", "BR": "Brighton", "PCM": "Park City Mountain"}
# The team's other sheets, as counts only (roundup/sources/ski_extra.py), imported with
#   python -m roundup.import_schedule ski-volunteers "<file>"   and   ... ski-ce "<file>"
# Their exact columns are TO CONFIRM once the real exports are in hand.
SKI_VOLUNTEERS_FILE = "ski_volunteers.csv"
SKI_CE_FILE = "ski_ce_trainings.csv"
# The NAC SKI&SB Outlook calendar isn't shared with this account yet (OUTLOOK_CALENDARS).
SKI_CALENDAR_SHARED = False

# The Ski & Snowboard handoff: the Audit and What changed, the ski TV board's bands, Who could cover for a ski
# lesson, Lesson coverage and the Ski lessons page. Their column lists are in roundup/skischema.py.
# Deer Valley's code: changing the instructor on a lesson there means a call to the resort (SKI_DV_CHANGE_HOURS).
SKI_DV_CODE = "DV"
# Resort names as Salesforce and the team's other sheets write them -> SKI_RESORTS' codes ("" is the home mountain,
# SKI_DEFAULT_LOCATION). TO CONFIRM against the real exports. Park City Mountain Village is the home mountain, as in
# LOCATION_MAP (McGrath Mountain Center is there); "Park City Mountain" alone still reads as PCM, another resort,
# while LOCATION_MAP puts it at McGrath: TO CONFIRM (About the data lists it).
SKI_RESORT_ALIASES = {"Deer Valley": "DV", "Canyons": "CY", "Canyons Village": "CY", "Park City Mountain": "PCM",
                      "Park City Mountain Village": "", "National Ability Center": ""}
# The ski sheet's section headings: a row whose first filled cell is one of them starts that section. TO CONFIRM.
SKI_SECTIONS = ("Equipment", "Priority Booking", "Single", "Session")
# A sheet lesson's type, the most the TV board and the Ski lessons page say about it (every equipment lesson is
# "Equipment"; never a discipline). TO CONFIRM.
SKI_LESSON_TYPES = ("Ski", "Snowboard", "Equipment", "Session")
# A lesson cell's fill on the ski sheet (exact ARGB, as openpyxl reads it) -> what it marks; any other fill reads
# "other". TO CONFIRM from the profile of the real sheet.
SKI_FILLS = {"FFFF0000": "no_instructor", "FFFFFF00": "needs_volunteer", "FFF4CCCC": "offered",
             "FFCFE2F3": "session"}
# Fills that mark a request approved on the lesson coverage sheet (exact ARGB). TO CONFIRM.
SKI_COVERAGE_APPROVED_FILLS = ("FFD9EAD3", "FFB6D7A8", "FF00FF00")
# Front-desk check-in on the ski Day board (roundup/checkin.py). The check-ins are for the day's work, not an attendance
# record.
CHECKIN_KEEP_DAYS = 2  # TO CONFIRM: today and yesterday; older rows are deleted
CHECKIN_REFRESH_SECONDS = 30  # TO CONFIRM: how often a board with check-in reads the other desks' taps
# The live ski board (Wave 23): a cell turns amber this many minutes before its start while nobody is checked in, and red
# at the start.
CHECKIN_SOON_MINUTES = 5  # TO CONFIRM with the ski team
# TO CONFIRM: the fill(s) (ARGB, as SKI_FILLS) the front desk highlights arrivals with on the sheet; read as no fill.
SKI_DESK_FILLS: tuple[str, ...] = ()
# The check-offs, the lesson coverage sheet and Salesforce's ski bookings (the daily log report), imported with
#   python -m roundup.import_schedule ski-checkoffs "<file>"   ... ski-coverage "<file>"   ... ski-bookings "<file>"
SKI_CHECKOFFS_FILE = "ski_checkoffs.csv"
SKI_COVERAGE_FILE = "ski_coverage.csv"
SKI_BOOKINGS_FILE = "ski_bookings.csv"
# The posted ski schedule runs this many days, today included (the days that need an instructor).
SKI_POSTED_DAYS = 14
# The ski TV board (?board=ski-tv), with the TV_* settings below.
SKI_TV_WAITLIST_DAYS = True        # a quieter line under the band: the days with lessons requested
SKI_TV_ROLLOVER = False            # on: once Utah's clock passes SKI_TV_ROLLOVER_AT, show the next day with lessons
SKI_TV_ROLLOVER_AT = time(15, 30)  # TO CONFIRM
SKI_TV_RED_LINES = 3               # days that need an instructor: at most this many, then "+ N more days"
SKI_TV_WAITLIST_SHOWN = 3          # days with lessons requested: at most this many, then "+ N more days"
SKI_TV_MIN_ROWS = 4                # lesson rows each page keeps, however many band lines there are
SKI_TV_BAND_LINE_ROWS = 0.5        # a band line weighs half a lesson row (TO CONFIRM on the 1920x1080 board)
# Snapshots of the ski sheet and the ski bookings (What changed) are kept this many days.
SNAPSHOT_KEEP_DAYS = 30
# The Audit says it may be out of date when the ski sheet or the ski bookings are older than this, in hours.
# TO CONFIRM.
SKI_AUDIT_STALE_HOURS = STALE_AFTER_HOURS
# What changed: a change to a lesson more than this many days out reads "No one was alerted".
SKI_UNALERTED_DAYS = 7
# Real data only, each off until the owner says yes (sample mode uses its invented values either way):
# lesson-by-lesson matching of the ski bookings to the sheet (ROUNDUP_SKI_AUDIT_PARTICIPANTS=1; it also needs the
# secret ROUNDUP_MATCH_KEY, set only in the host's environment, never in a file) and the disciplines beside
# initials on the managers' Audit tab (ROUNDUP_SKI_AUDIT_DISCIPLINE=1).
SKI_AUDIT_PARTICIPANTS = os.environ.get("ROUNDUP_SKI_AUDIT_PARTICIPANTS", "").strip().lower() in (
    "1", "true", "yes", "on")
SKI_AUDIT_DISCIPLINE = os.environ.get("ROUNDUP_SKI_AUDIT_DISCIPLINE", "").strip().lower() in (
    "1", "true", "yes", "on")
# The Ski lessons page (read-only, for instructors) with real data: off until ROUNDUP_SKI_INSTRUCTOR_VIEW=1.
SKI_INSTRUCTOR_VIEW_REAL = os.environ.get("ROUNDUP_SKI_INSTRUCTOR_VIEW", "").strip().lower() in (
    "1", "true", "yes", "on")
# Whether an "Alternative Lesson" registration belongs on the schedule. TO CONFIRM.
SKI_ALTERNATIVE_LESSON_BELONGS = False
# NAC's defaults, from the catalog (Conflicts > Rules can change them; code reads catalog.setting(rule, key, <this>)
# when it runs, so a change there applies at once). All TO CONFIRM.
# Changing the instructor on a Deer Valley lesson within this many hours of its start means a call to the resort.
SKI_DV_CHANGE_HOURS = int(_rule_setting("ski_dv_change", "hours", 48))
# SKI-PREF-01: a participant should have at most this many instructors (a check, never a conflict).
SKI_MAX_INSTRUCTORS_PER_VISITOR = int(_rule_setting("ski_pref_01", "max_instructors", 3))
# SKI-PREF-03: an instructor with more equipment lessons in a week than this is a check; 0 (None here) = no flag.
SKI_WORKLOAD_THRESHOLD = int(_rule_setting("ski_pref_03", "weekly_equipment_max", 0)) or None
# A lesson coverage request asked for fewer than this many days ahead is short notice.
SKI_REQUEST_NOTICE_DAYS = int(_rule_setting("ski_request_notice", "days", 14))
# "Open the sheet" for the lesson coverage sheet, set on the machine that runs Roundup like the other SHEET_LINKS
# (never in a committed file: the sheet holds names). Blank = no link.
SHEET_LINKS["ski_coverage"] = os.environ.get("ROUNDUP_SKI_COVERAGE_URL", "").strip()
# A link to one tab of the ski sheet, with {tab} where the tab's name goes. A downloaded workbook carries no tab
# ids, so blank = link the whole sheet and name the tab in words.
SKI_SHEET_TAB_URL = os.environ.get("ROUNDUP_SKI_SHEET_TAB_URL", "").strip()
# A Salesforce ski booking's record page, with {id} for its record Id; blank without SALESFORCE_BASE_URL. TO CONFIRM.
SKI_SF_RECORD_URL = (SALESFORCE_BASE_URL.strip().rstrip("/") + "/lightning/r/{id}/view"
                     if SALESFORCE_BASE_URL.strip() else "")

# The TV boards: these settings drive both of them (?board=ski-tv, Ski & Snowboard's upstairs; ?board=tv, every
# program in the lobby) and "View as: Display (TV board)". Built for 1920x1080, read from 4-5 m away. TO CONFIRM
# with the Ski & Snowboard team: the TV's browser and resolution, and how long each page should stay up.
TV_PAGE_SECONDS = 12        # each page of the day stays up this long
TV_MAX_PAGES = 3            # at most this many pages; the last one's last line sums up the rest (TO CONFIRM on the
                            # lobby screen): "This afternoon: 13 more lessons"
TV_ROWS_PER_PAGE = 9        # plain lessons per page at 32px+ text on a 1080-pixel-tall screen (tv.weight: a lesson
                            # with more lines counts for more; each band above or below the lessons takes one off)
TV_REFRESH_SECONDS = 15     # reload the schedule (and Roundup's published plans) every 15 seconds
TV_UPDATED_MINUTES = 3      # a lesson or shift changed in Roundup says "Just updated" (or "Just filled") this long
TV_STALE_MINUTES = 90       # older data gets a "may be out of date" banner (real data only)
TV_NEXT_MINUTES = 75        # lessons starting within this many minutes are highlighted
TV_LOOK_AHEAD_DAYS = 7      # once today's last lesson is over, the board shows the next day with lessons this far ahead
TV_SHIFT_DAYS = 7           # "Shifts to pick up" along the bottom looks this many days ahead (today included)
TV_SHIFTS_SHOWN = 4         # and lists this many, soonest first, then "+ 3 more"
# The short address the band gives for Roundup's Home ("roundup.example.org/home") when it shows a shift offered
# in Roundup, to type into a phone. Blank: the address the board is open at, plus /home (none when that is this
# computer's own, localhost).
TV_HOME_ADDRESS = os.environ.get("ROUNDUP_TV_HOME_ADDRESS", "").strip()

# ---------------------------------------------------------------------------
# Roundup's own store (roundup/store.py): availability, duties, assignments, horses
# ---------------------------------------------------------------------------
MY_SCHEDULE_DAYS = 14        # "My schedule" looks this far ahead (staff asked for 2+ weeks)

# Availability that instructors and volunteers send in (My availability), by part of the day. A part they
# tick becomes those hours on that weekday. TO CONFIRM: the hours, and whether ski uses its own AM / PM.
AVAILABILITY_PARTS = {"Morning": ("08:00", "12:00"), "Afternoon": ("12:00", "17:00"), "Evening": ("17:00", "20:00")}
# Who an availability request can go to: staff roles in a program, or every volunteer.
REQUEST_AUDIENCES = {"instructors": ("instructor", "program specialist", "intern", "group facilitator"),
                     "volunteers": ("volunteer",)}
AVAILABILITY_REMIND_DAYS = 3  # a request due this soon shows as "due soon" on Home and in the list
# Lessons a horse may work in a day and in a week (catalog: horse_work_limit), TO CONFIRM with Equestrian.
HORSE_DAILY_LIMIT = int(_rule_setting("horse_work_limit", "daily", 3))
HORSE_WEEKLY_LIMIT = int(_rule_setting("horse_work_limit", "weekly", 12))

# ---------------------------------------------------------------------------
# Equestrian session sheet (one tab per week, downloaded from Google Sheets)
# ---------------------------------------------------------------------------
# Imported with:  python -m roundup.import_schedule equestrian "<path to .xlsx>"
# Kept: dates, times, lesson type, instructor first names, horses, group names,
# volunteer roles and how many are filled, the manager on duty. Riders become
# initials (groups are counted); volunteer names and numbers, both notes columns
# and support notes in the staff column are dropped. The sheet sets its own
# times, so its lessons carry no program code and skip the time-block rules.
EQUESTRIAN_SCHEDULE_FILE = "equestrian_schedule.csv"

# ---------------------------------------------------------------------------
# SLC School District standing schedule
# ---------------------------------------------------------------------------
# A CSV (data/raw/school_district.csv) with one row per school visit or room
# closure; see README. The district sets its own times, so these events skip
# the time-block rules (TO CONFIRM).
SCHOOL_DISTRICT_FILE = "school_district.csv"
SCHOOL_DISTRICT_LABEL = "SLC School District"

# ---------------------------------------------------------------------------
# Big Picture (Groups & Military and Adventure's planning workbook): groups, days, people and lodge
# rooms only (roundup/sources/bigpicture.py). Its exact layout is TO CONFIRM.
# ---------------------------------------------------------------------------
BIG_PICTURE_FILE = "big_picture.csv"
# Instructor levels, shown next to names when choosing staff (TO CONFIRM: each department's own words).
INSTRUCTOR_LEVELS = ["In training", "Level 1", "Level 2", "Level 3", "Lead"]
# Codes used in school schedules that aren't NAC program codes (TO CONFIRM).
PROGRAM_CODE_ALIASES = {"SSH": "SS", "EQ": "EAL"}
# Sources whose events set their own times (skip the time-block rules).
TIME_BLOCK_EXEMPT_SOURCES = ("school_district", "equestrian_schedule")

# ---------------------------------------------------------------------------
# Calendars (the "My calendars" list, like Outlook)
# ---------------------------------------------------------------------------
# Every event belongs to one calendar and can also show on others (a program
# that uses a bus also shows on Vehicles). Rules for which calendar an event
# lands on live in roundup/calendars.py. "view" picks the tailored page on
# Program schedules (see roundup/views/programs.py); "week" is the general
# calendar. Add a program by adding an entry here and giving it a family.
#
# Colors come in seven families: the color says what kind of thing an event is
# and the name says which calendar. People can tell about six or seven colors
# apart at a glance, so related calendars share one (Ski & Snowboard and
# Competition are both "snow"). Each family has its own light- and dark-mode
# color, picked so every two families look different with full color vision and
# with red- or green-blindness, none looks like Moab Orange (kept for alerts),
# stripes pass 3:1 against the page and event text passes 4.5:1 on the tint
# behind it. Snow is navy one step lighter and Adventure is Splore Green one
# step lighter. Check tests/test_branding.py and docs/BRANDING.md before
# changing one.
CALENDAR_FAMILIES: dict[str, dict[str, str]] = {
    "snow": {"label": "Ski, snowboard & competition", "light": "#015591", "dark": "#1E66C2"},
    "rec": {"label": "Recreation", "light": "#8E1B5C", "dark": "#A44883"},
    "adventure": {"label": "Adventure & rafting", "light": "#829E58", "dark": "#34893B"},
    "equestrian": {"label": "Equestrian", "light": "#804810", "dark": "#B19F3C"},
    "community": {"label": "Camps, community & groups", "light": "#7368D4", "dark": "#9087F6"},
    "operations": {"label": "Lodge, vehicles & people", "light": "#028A9B", "dark": "#38AAB3"},
    # Neutral grey for anything no rule places.
    "other": {"label": "Other", "light": GREY, "dark": "#9A9B9E"},
}
CALENDARS: dict[str, dict] = {
    "rec": {"label": "Recreation", "group": "Programs", "family": "rec", "view": "week"},
    "ski": {"label": "Ski & Snowboard", "group": "Programs", "family": "snow", "view": "ski", "tag": "Ski"},
    "competition": {"label": "Competition", "group": "Programs", "family": "snow", "view": "week"},
    "adventure": {"label": "Adventure", "group": "Programs", "family": "adventure", "view": "week"},
    # "seasons" (optional; SEASONS' names): when a program runs. Program schedules says "out of season" for it at
    # other times. A calendar without one runs all year. Moab Rafting's: TO CONFIRM with Adventure.
    "moab": {"label": "Moab Rafting", "group": "Programs", "family": "adventure", "view": "week", "tag": "Moab",
             "seasons": ("Spring", "Summer", "Fall")},
    "equestrian": {"label": "Equestrian", "group": "Programs", "family": "equestrian", "view": "equestrian"},
    "camps": {"label": "Camps", "group": "Programs", "family": "community", "view": "week"},
    "community": {"label": "Community", "group": "Community & groups", "family": "community", "view": "week"},
    "slcsd": {"label": SCHOOL_DISTRICT_LABEL, "group": "Community & groups", "family": "community",
              "view": "school", "tag": "School district"},
    "groups": {"label": "Groups & Military", "group": "Community & groups", "family": "community",
               "view": "groups", "tag": "Groups"},
    # Off by default: estimated future group days, not bookings.
    "estimates": {"label": "Group estimates (not booked)", "group": "Community & groups",
                  "family": "community", "view": "week", "default": False, "tag": "Group estimate"},
    "lodge": {"label": "Lodge", "group": "Operations", "family": "operations", "view": "lodge"},
    "vehicles": {"label": "Vehicles", "group": "Operations", "family": "operations", "view": "vehicles"},
    "volunteers": {"label": "Volunteers", "group": "Operations", "family": "operations", "view": "volunteers"},
    "interns": {"label": "Interns", "group": "Operations", "family": "operations", "view": "interns"},
    # Off by default: people's time off and duty, not programs (Home lists them under "On duty").
    "staff": {"label": "On duty & time off", "group": "Operations", "family": "operations", "view": "week",
              "default": False, "tag": "Staff"},
    "other": {"label": "Other", "group": "Operations", "family": "other", "view": "week"},
}
# Department -> calendar, for events no more specific rule places.
DEPARTMENT_CALENDARS = {
    "Recreation": "rec", "Adventure": "adventure", "Ski & Snowboard": "ski", "Equestrian": "equestrian",
    "Groups & Military": "groups", "Competition": "competition", "Moab Rafting": "moab",
    "Volunteers": "volunteers", "Lodge": "lodge", "Equipment": "vehicles",
    "Camps/Community/Education": "community",
}
# Title or group words that put an event on a calendar (lowercase substrings).
CALENDAR_KEYWORDS = {"slcsd": ("slcsd", "school district")}
# Shown on the calendar only when "Show staff shifts" is on (they're the
# working window around programs, not appointments).
# "flex" marks a ski flex instructor for the day (they work only what's assigned).
SHIFT_LIKE_TYPES = ("staff shift", "GF shift", "flex")

# Default department per Outlook calendar.
CALENDAR_DEPARTMENTS = {
    "adventureschedule": "Recreation",
    "customschedule": "Groups & Military",
    "vehicleschedule": "Equipment",
    "camps": "Camps/Community/Education",
    "internschedule": "Recreation",
    "nac.skiboard": "Ski & Snowboard",
    "equestrian": "Equestrian",
    "volunteer": "Volunteers",
    "coachinterns": "Camps/Community/Education",
}
# Outlook category -> department (checked before the calendar default).
CATEGORY_DEPARTMENTS = {
    "sessions": "Recreation",
    "training": "Recreation",
    "mod": "Recreation",
    "non-programming": "Recreation",
    "groups/yoga": "Groups & Military",
    "groups": "Groups & Military",
    "military": "Groups & Military",
    "equestrian": "Equestrian",
    "ski": "Ski & Snowboard",
    "camps": "Camps/Community/Education",
}
# Words in a subject that point to a department (used when nothing else does).
SUBJECT_DEPARTMENT_KEYWORDS = {
    "comp team": "Competition",
    "comp": "Competition",
    "ski": "Ski & Snowboard",
    "snowboard": "Ski & Snowboard",
    "pc all": "Camps/Community/Education",
    "camp": "Camps/Community/Education",
    "military": "Groups & Military",
    "slva": "Groups & Military",
    "equine": "Equestrian",
    "horse": "Equestrian",
    "lodge": "Lodge",
    "volunteer": "Volunteers",
    "raft": "Moab Rafting",
    "moab": "Moab Rafting",
}
# Program names (Outlook categories, Portal program_c, group product_program_c)
# -> program code. Lowercase keys; matched as substrings, longest first.
PROGRAM_NAME_CODES = {
    "archery": "AR",
    "cycling": "CY",
    "mountain biking": "MTB",
    "mountain/ fat tire biking": "MTB",
    "climbing - indoor": "IC",
    "indoor climbing": "IC",
    "climbing - outdoor": "OC",
    "outdoor climbing": "OC",
    "challenge course": "CC",
    "paddle": "PS",
    "water sports": "WS",
    "pickleball": "PB",
    "team building": "TB",
    "teambuilding": "TB",
    "nordic": "NS",
    "snowshoe": "SS",
    "fat tire": "FTB",
    "sled hockey": "SH",
    "ski & snowboard": "SKI",
    "equine assisted": "EAL",
}
# Program code -> owning department (when the source doesn't say).
PROGRAM_DEPARTMENTS = {
    "AR": "Recreation", "CY": "Recreation", "IC": "Recreation", "PB": "Recreation",
    "TB": "Recreation", "SH": "Recreation", "NS": "Recreation", "SS": "Recreation",
    "MTB": "Adventure", "OC": "Adventure", "CC": "Adventure", "PS": "Adventure",
    "WS": "Adventure", "FTB": "Adventure", "SKI": "Ski & Snowboard", "EAL": "Equestrian",
}
# Portal program_c -> department.
PORTAL_PROGRAM_DEPARTMENTS = {
    "ski & snowboard": "Ski & Snowboard",
    "competition": "Competition",
    "community": "Camps/Community/Education",
    "camps": "Camps/Community/Education",
    "equestrian": "Equestrian",
    "recreation": "Recreation",
    "adventure": "Adventure",
    "rafting": "Moab Rafting",
}
# Group estimate program_bucket -> department.
BUCKET_DEPARTMENTS = {
    "REC": "Recreation", "ADV": "Adventure", "EQ": "Equestrian", "SKISNB": "Ski & Snowboard",
    "CAMP": "Camps/Community/Education", "EDU": "Camps/Community/Education",
    "COMP": "Competition", "RAFT": "Moab Rafting", "TRANSPORT": "Equipment",
    "LODGE": "Lodge",
}
LODGE_STATUS = {"confirmed": "confirmed", "hold": "hold", "tentative": "hold",
                "cancelled": "cancelled", "canceled": "cancelled", "request": "request"}
# Group estimate opp_stage values that mean the booking is off.
GROUP_CANCELLED_STAGES = ("cancelled", "canceled", "closed lost", "lost")

# Manual drops in data/raw/manual/: filename glob -> column mapping to events.
# Every mapped file becomes events with source "manual". Columns not listed
# are ignored. Example entries; adjust to the real exports.
MANUAL_SOURCES = {
    "*groups*military*": {
        "title": "Group", "date": "Date", "start_time": "Start", "end_time": "End",
        "department": "Groups & Military", "event_type": "overnight group", "status": "draft",
    },
    "*handson*": {
        "title": "Opportunity", "date": "Date", "start_time": "Start Time", "end_time": "End Time",
        "department": "Volunteers", "event_type": "staff shift", "status": "confirmed",
    },
}

# ---------------------------------------------------------------------------
# Event types
# ---------------------------------------------------------------------------
EVENT_TYPES = [
    "session", "individual lesson", "offering", "day group", "overnight group", "camp",
    "staff shift", "GF shift", "flex", "MOD", "on call", "time off", "vehicle", "room booking",
    "lodge stay", "training", "meeting", "banner", "closure",
]
# A closure ("CLOSED - MPR2: floor refinishing", "Room closed"): the rooms it names are closed then (rule
# room_closed), never one side of a double-booking; one that names no place closes the center (Booking skips it).
# Week-long all-day entries on these calendars ("Winter Internship Week 4", "President's Day Camp")
# are banners: containers over the days under them, shown above the day, never counted as work.
BANNER_CALENDARS = ("camps", "internschedule", "coachinterns")
BANNER_MIN_DAYS = 3
# Programs (count toward rules about program blocks).
PROGRAM_EVENT_TYPES = ("session", "individual lesson", "offering", "day group", "overnight group", "camp")
GROUP_EVENT_TYPES = ("day group", "overnight group", "camp")
# Shift-like events: the window someone is working, so programs inside it
# don't double-book them.
SHIFT_EVENT_TYPES = ("staff shift", "GF shift")

# ---------------------------------------------------------------------------
# Time blocks
# ---------------------------------------------------------------------------
# kind: program | lunch (no programming) | overnight_only | overnight_by_request
REC_BLOCKS = [
    {"label": "9:00–10:15 AM", "start": time(9, 0), "end": time(10, 15), "kind": "program"},
    {"label": "10:30–11:45 AM", "start": time(10, 30), "end": time(11, 45), "kind": "program"},
    {"label": "12:00–12:30 PM Lunch", "start": time(12, 0), "end": time(12, 30), "kind": "lunch"},
    {"label": "12:45–2:00 PM", "start": time(12, 45), "end": time(14, 0), "kind": "program"},
    {"label": "2:15–3:30 PM", "start": time(14, 15), "end": time(15, 30), "kind": "program"},
    {"label": "3:45–5:00 PM", "start": time(15, 45), "end": time(17, 0), "kind": "program"},
    {"label": "5:15–6:30 PM", "start": time(17, 15), "end": time(18, 30), "kind": "program"},
    {"label": "6:45–8:00 PM", "start": time(18, 45), "end": time(20, 0), "kind": "overnight_only"},
    {"label": "8:15–9:30 PM", "start": time(20, 15), "end": time(21, 30), "kind": "overnight_by_request"},
]
CC_BLOCKS = [
    {"label": "9:00 AM–12:00 PM", "start": time(9, 0), "end": time(12, 0), "kind": "program"},
    {"label": "1:00–4:00 PM", "start": time(13, 0), "end": time(16, 0), "kind": "program"},
]
SKI_BLOCKS = [
    {"label": "9:00–11:30 AM", "start": time(9, 0), "end": time(11, 30), "kind": "program"},
    {"label": "12:30–3:00 PM", "start": time(12, 30), "end": time(15, 0), "kind": "program"},
]
EAL_BLOCKS = [
    {"label": "1:00–2:15 PM", "start": time(13, 0), "end": time(14, 15), "kind": "program"},
    {"label": "6:00–7:15 PM", "start": time(18, 0), "end": time(19, 15), "kind": "program"},
]
BLOCK_SETS = {"rec": REC_BLOCKS, "cc": CC_BLOCKS, "ski": SKI_BLOCKS, "eal": EAL_BLOCKS}

# ---------------------------------------------------------------------------
# Seasons (TO CONFIRM: NAC to confirm the boundaries)
# ---------------------------------------------------------------------------
# (name, (start month, start day), (end month, end day)); Winter wraps the new year.
SEASONS = [
    ("Winter", (11, 25), (4, 15)),
    ("Spring", (4, 16), (5, 31)),
    ("Summer", (6, 1), (8, 31)),
    ("Fall", (9, 1), (11, 24)),
]
MAX_PROGRAMS_PER_BLOCK = dict(_rule_setting("block_capacity", "max_per_block",
                                            {"Summer": 6, "Fall": 6, "Winter": 2, "Spring": 2}))
SKI_SEASON = (date(2026, 11, 25), date(2027, 4, 15))

# Closed days (TO CONFIRM: generic holidays until NAC confirms its own list), from the catalog's [[red_day]] and
# [[full_lodge_day]] tables: "MM-DD" (every year) or "YYYY-MM-DD" -> what the day is. A red day closes the center;
# a full-lodge day closes the lodge to overnight groups. Booking skips both and says why (rules.closed_days),
# always by the real date, never a sample template's.
RED_DAYS = _red_days()
FULL_LODGE_DAYS = _full_lodge_days()

# ---------------------------------------------------------------------------
# Programs
# ---------------------------------------------------------------------------
# before / after: staff buffer minutes. blocks: block set to use.
# days: allowed weekdays (Mon=0 … Sun=6). no_double_book: never two at once.
# seasons: when offered (demo assumption, TO CONFIRM). room/location/equipment:
# defaults for Find a time.
ALL_DAYS = (0, 1, 2, 3, 4, 5, 6)
WEEKDAYS = (0, 1, 2, 3, 4)
ALL_SEASONS = ("Winter", "Spring", "Summer", "Fall")


def _p(name, before, after, blocks="rec", days=ALL_DAYS, no_double_book=False, seasons=ALL_SEASONS,
       location="The Ranch", room="", equipment="", **extra):
    return {"name": name, "before": before, "after": after, "blocks": blocks, "days": days,
            "no_double_book": no_double_book, "seasons": seasons, "location": location,
            "room": room, "equipment": equipment, **extra}


PROGRAMS: dict[str, dict] = {
    "AR": _p("Archery", 15, 15, no_double_book=True, room="MPR2"),
    # Real December data includes on-site cycling and Round Valley biking, so no season limit.
    "CY": _p("Cycling", 15, 15, equipment="BIKE-ADAPT"),
    "MTB": _p("Mountain Biking", 15, 15, equipment="BIKE-ADAPT"),
    "IC": _p("Indoor Climbing", 15, 15, room="The Hub"),
    "OC": _p("Outdoor Climbing", 60, 60, no_double_book=True, seasons=("Spring", "Summer", "Fall"),
             location="Offsite", groups_by_request=True),
    "CC": _p("Challenge Course", 60, 60, blocks="cc", no_double_book=True,
             seasons=("Spring", "Summer", "Fall"), room="Challenge Course"),
    "PS": _p("Paddle Sports", 30, 30, days=WEEKDAYS, no_double_book=True, seasons=("Summer",), location="Offsite"),
    "WS": _p("Water Sports", 60, 60, days=WEEKDAYS, no_double_book=True, seasons=("Summer",), location="Offsite"),
    "PB": _p("Pickleball", 15, 15, no_double_book=True, room="MPR3"),
    "TB": _p("Teambuilding", 15, 15, room="Hub Conference Room"),
    "NS": _p("Nordic Skiing", 15, 15, seasons=("Winter",)),
    "SS": _p("Snowshoeing", 15, 15, seasons=("Winter",)),
    "FTB": _p("Fat Tire Biking", 15, 15, seasons=("Winter",), equipment="BIKE-FAT"),
    "SH": _p("Sled Hockey", 45, 15, no_double_book=True, seasons=("Winter",), location="Offsite"),
    # The two codes below are invented for this app (not NAC program codes).
    "SKI": _p("Ski & Snowboard Lesson", 0, 0, blocks="ski", seasons=("Winter",),
              location="McGrath Mountain Center", ski_season_only=True),
    "EAL": _p("Equine Assisted Learning", 15, 15, blocks="eal", days=(1, 2, 3), room="Equestrian Center"),
}
# Programs counted against "max programs per time block" (the Recreation /
# Adventure schedule). TO CONFIRM: whether individual lessons count.
BLOCK_CAP_CODES = ("AR", "CY", "MTB", "IC", "OC", "CC", "PS", "WS", "PB", "TB", "NS", "SS", "FTB", "SH")
BIKE_SHARING_CODES = tuple(_rule_setting("bike_sharing", "codes", ["CY", "MTB"]))
# Programs whose day limit is a hard rule (others' day limits are the usual schedule only).
WEEKDAYS_ONLY_CODES = tuple(_rule_setting("weekdays_only", "codes", ["PS", "WS"]))

# ---------------------------------------------------------------------------
# Booking priority (1 = highest)
# ---------------------------------------------------------------------------
PRIORITY_BY_TYPE = {"session": 1, "camp": 2, "overnight group": 2, "day group": 3,
                    "individual lesson": 4, "offering": 4}
# Day groups from these departments are "community / adventure groups" (priority 2).
PRIORITY_2_DAY_GROUP_DEPARTMENTS = ("Adventure", "Camps/Community/Education")
PRIORITY_LABELS = {
    1: "Sessions",
    2: "Camps, community, overnight and adventure groups",
    3: "Day groups",
    4: "Individual lessons",
}

# ---------------------------------------------------------------------------
# Staff rules
# ---------------------------------------------------------------------------
STAFF_ROLES = ["instructor", "group facilitator", "program specialist", "manager", "intern", "volunteer"]
# The three below come from the rules catalog (weekly_hours, days_off, specialist_hours).
HOURLY_MAX_WEEKLY_HOURS = int(_rule_setting("weekly_hours", "hourly_max", 41))
MIN_DAYS_OFF_PER_WEEK = int(_rule_setting("days_off", "min_per_week", 2))
SPECIALIST_HOURS_RANGE = tuple(_rule_setting("specialist_hours", "range", [30, 40]))
OPEN_HOURS_THRESHOLD = 6  # "has open hours another department could use"
# Roles assumed salaried (no hourly cap) unless staff_overrides.csv says otherwise.
SALARIED_ROLES = ("manager",)
# Roles the days-off rule doesn't apply to.
NO_DAYS_OFF_RULE_ROLES = ("volunteer",)

# Participants one staff member can support, by support level.
# Demo assumption, TO CONFIRM with program managers.
SUPPORT_RATIO = {"I": 6, "II": 3, "III": 1}
SUPPORT_LEVELS = ["I", "II", "III"]

# Who can staff each program: (roles, home departments).
_REC_POOL = (("instructor", "program specialist", "intern"), ("Recreation", "Adventure"))
STAFF_POOLS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {code: _REC_POOL for code in BLOCK_CAP_CODES}
STAFF_POOLS["SKI"] = (("instructor", "program specialist", "volunteer", "intern"), ("Ski & Snowboard",))
STAFF_POOLS["EAL"] = (("instructor", "program specialist"), ("Equestrian",))
OVERNIGHT_EXTRA_POOL = (("group facilitator",), ("Groups & Military",))

# Booking types offered on the Find a time page.
BOOKING_TYPES = ["day group", "overnight group", "camp", "individual lesson", "session"]

# Group schedules (Booking page): types a whole group's schedule can be built for, and the presets
# that fill in what it needs. Each need is (program code, how many times over the dates, part of
# the day: "any", "morning", "afternoon" or "evening"). A program out of season is skipped with a
# note, so one preset works all year. Demo presets, TO CONFIRM with program managers.
GROUP_BOOKING_TYPES = ["camp", "day group", "overnight group"]
DAY_PARTS = {"any": "Any time", "morning": "Morning", "afternoon": "Afternoon", "evening": "Evening"}
BOOKING_PRESETS: dict[str, dict] = {
    "day-camp-week": {
        "label": "Day camp week", "booking_type": "camp", "days": 5, "weekdays_only": True, "per_day": 2,
        "size": 12, "support": "II",
        "needs": [("IC", 2, "any"), ("AR", 1, "any"), ("PB", 1, "any"), ("TB", 1, "morning"),
                  ("CY", 1, "afternoon"), ("SS", 1, "any"), ("CC", 1, "morning"), ("PS", 1, "afternoon")],
    },
    "school-day-trip": {
        "label": "School day trip", "booking_type": "day group", "days": 1, "weekdays_only": True, "per_day": 2,
        "size": 20, "support": "I",
        "needs": [("IC", 1, "morning"), ("AR", 1, "afternoon")],
    },
    "overnight-retreat": {
        "label": "Overnight retreat (3 days)", "booking_type": "overnight group", "days": 3, "weekdays_only": False,
        "per_day": 3, "size": 10, "support": "II",
        "needs": [("TB", 2, "any"), ("IC", 1, "any"), ("AR", 1, "any"), ("CY", 1, "any"), ("EAL", 1, "any"),
                  ("PB", 1, "evening")],
    },
    "winter-club": {
        "label": "Winter club day", "booking_type": "day group", "days": 1, "weekdays_only": False, "per_day": 3,
        "size": 8, "support": "II",
        "needs": [("SS", 1, "morning"), ("IC", 1, "afternoon"), ("FTB", 1, "any")],
    },
}

# ---------------------------------------------------------------------------
# Sales page (TO CONFIRM with the group reservations and marketing teams)
# ---------------------------------------------------------------------------
SALES_LOOK_AHEAD_DAYS = (7, 14, 28)
SALES_LAST_MINUTE_DAYS = 3      # open spots this close are "last-minute": worth a quick push
SALES_PUSH_BELOW = 0.5          # a class less than half full, with spots left, is one to push
SALES_PUSH_MIN_SPOTS = 4        # ...as long as it has at least this many spots left in the period
# Salesforce opportunity stage (lowercase) -> the next step for a group booked ahead. Stages not
# listed (Confirmed, cancelled ones) need nothing from sales.
SALES_STAGE_STEPS = {
    "prospecting": "Make first contact and offer dates",
    "qualification": "Find out the group's size, needs and dates",
    "proposal": "Follow up on the proposal",
    "negotiation": "Agree the dates and send the quote",
    "deposit due": "Confirm the dates and chase the deposit",
    "final payment due": "Confirm numbers and chase the final payment",
}
# A past group is a lead when it hasn't booked again. "Around this time last year" means a visit
# from two weeks before to this many days after today's date, one year ago.
SALES_LEAD_SEASON_DAYS = 60
SALES_LEAD_YEARS = 2            # how far back past group bookings go
# Wave 23: Sales looks 1, 3 or 6 months ahead and opens on 3; class seats keep a short window of their own, "Soon"
# within SALES_SOON_DAYS.
SALES_HORIZON_MONTHS = (1, 3, 6)  # TO CONFIRM with the group reservations and marketing teams
SALES_DEFAULT_MONTHS = 3  # TO CONFIRM
SALES_CLASS_SEAT_DAYS = 28  # TO CONFIRM: scheduled classes fill close to the date
SALES_SOON_DAYS = 7  # TO CONFIRM

# ---------------------------------------------------------------------------
# "View as" (simulated roles, not real permissions)
# ---------------------------------------------------------------------------
# With sign-in on (NAC's Azure copy, roundup/auth.py) only an admin (Entra app role Roundup.Admin) may still pick
# any role or person here; what they change is saved as that role and marked "(admin)" in the audit log. Set
# ROUNDUP_ADMIN_VIEW_AS=off to lock admins to their own role too. On unless set to anything but on, 1, true, yes.
ADMIN_VIEW_AS = os.environ.get("ROUNDUP_ADMIN_VIEW_AS", "").strip().lower() in ("", "on", "1", "true", "yes")
VIEW_ROLES = ["Leadership", "Program manager", "Staff member", "Volunteer", "Volunteer team", "Lodge & operations",
              "Group reservations", "Display (TV board)"]
# "Volunteer" is one volunteer looking at their own shifts and sending their availability ("Volunteer team"
# is the coordinators). Volunteers are shown to others as counts, never by name.
# The display role sees only the TV board: no menus, nothing to click.
DISPLAY_ROLE = "Display (TV board)"
