"""Central settings for NAC Roundup.

Everything a non-developer might want to change lives here: the app name,
brand colors, departments and how sources map to them, locations, time
blocks, program codes and the NAC scheduling rules. Values marked
"TO CONFIRM" are placeholders that NAC staff still need to check.

No real people belong in this file: it is committed and the sample version of
the app is public. Per-person settings (roles, hour limits) for real data go
in data/raw/staff_overrides.csv, which is never committed.
"""
from __future__ import annotations

import os
from datetime import date, time
from pathlib import Path

# ---------------------------------------------------------------------------
# App identity
# ---------------------------------------------------------------------------
APP_NAME = "NAC Roundup"
ORG_NAME = "National Ability Center"
TAGLINE = "Every NAC schedule in one place"
FOOTER_LINE = "Empowering individuals with disabilities for over 40 years."
TIMEZONE = "America/Denver"
LOGO_PATH = "assets/nac_logo.png"
LOGO_ALT = "National Ability Center logo"

# ---------------------------------------------------------------------------
# Data mode
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"          # real snapshot, never committed
SAMPLE_DIR = ROOT / "data" / "sample"    # generated fake snapshot, committed
MANUAL_DIR = RAW_DIR / "manual"          # optional manual drops (CSV/XLSX)

# "real" reads data/raw/, "sample" reads data/sample/. "auto" (default) uses
# real when data/raw/outlook_events.csv exists, otherwise sample.
DATA_MODE = os.environ.get("DATA_MODE", "auto").strip().lower()

# Refresh window for /refresh-data.
REFRESH_DAYS_BACK = 7
REFRESH_DAYS_AHEAD = 28

# Individual lesson subjects often contain the participant's name
# ("IC - First Last"). When True the app shows initials instead.
MASK_PARTICIPANT_NAMES = True

# Salesforce Lightning base URL for "open in Salesforce" links, e.g.
# "https://<your-domain>.lightning.force.com". Blank = no link.
SALESFORCE_BASE_URL = os.environ.get("SALESFORCE_BASE_URL", "")

# Sample data is generated around this date. When today falls outside the
# loaded data, pages open on this date instead.
SAMPLE_ANCHOR_DATE = date(2026, 12, 7)
SAMPLE_SEED = 2026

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
STATUSES: dict[str, dict[str, str]] = {
    "confirmed": {"label": "Confirmed", "icon": "✔", "border": "solid"},
    "hold": {"label": "Hold", "icon": "◐", "border": "dashed"},
    "request": {"label": "Request", "icon": "?", "border": "dashed"},
    "draft": {"label": "Draft", "icon": "✎", "border": "dotted"},
    "estimate": {"label": "Estimate", "icon": "≈", "border": "dotted"},
    "cancelled": {"label": "Cancelled", "icon": "✖", "border": "solid"},
}
PENDING_STATUSES = ("hold", "request", "draft", "estimate")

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
# attendees that aren't listed here show on the Data health page.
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
# Shared mailboxes that appear as attendees but are neither people, rooms nor vehicles.
SHARED_MAILBOXES = {"volunteer", "groupreservations", "equestrian", "coachinterns", "hr"}
# Attendees outside these domains (partners, schools, guests) are dropped at refresh and load:
# they aren't NAC staff, and their names and addresses are contact details this hub doesn't keep.
# example.org is the invented domain the sample data uses.
STAFF_DOMAINS = ("nationalabilitycenter.org", "discovernac.org", "example.org")
# Buildings and open areas several programs share at once (never "double-booked").
SHARED_AREAS = ("The Hub", "Equestrian Center", "Lodge", "Challenge Course", "Archery Range",
                "McGrath Mountain Center", "Moab", "Offsite")
# Programs here don't follow the campus time blocks (e.g. climbing at The Front, rafting in Moab).
OFFSITE_LOCATIONS = ("Offsite", "Moab")

# Vehicle attendee mailboxes look like B05, V12, TR03, C02 (bus, van, trailer, car).
VEHICLE_PATTERN = r"^(B|V|TR|C)\d{1,3}$"
VEHICLE_KINDS = {"B": "Bus", "V": "Van", "TR": "Trailer", "C": "Car"}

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
}
# Mailboxes that are calendars, not people (never counted as staff).
CALENDAR_MAILBOXES = set(OUTLOOK_CALENDARS) | {"nac.skiboard", "skischedule", "nacskisnowboard"}

SOURCES = {
    "outlook": "Outlook shared calendars",
    "portal": "Salesforce portal offerings (Metabase)",
    "lodge": "Booker25 lodge reservations (Metabase)",
    "group_estimates": "Salesforce group estimates (Metabase)",
    "manual": "Manual drops",
}

# Default department per Outlook calendar.
CALENDAR_DEPARTMENTS = {
    "adventureschedule": "Recreation",
    "customschedule": "Groups & Military",
    "vehicleschedule": "Equipment",
    "camps": "Camps/Community/Education",
    "internschedule": "Recreation",
    "nac.skiboard": "Ski & Snowboard",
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
    "*ski*schedule*": {
        "title": "Lesson", "date": "Date", "start_time": "Start", "end_time": "End",
        "department": "Ski & Snowboard", "event_type": "individual lesson", "status": "confirmed",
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
    "staff shift", "GF shift", "MOD", "time off", "vehicle", "room booking",
    "lodge stay", "training", "meeting",
]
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
    {"label": "9:00–10:15", "start": time(9, 0), "end": time(10, 15), "kind": "program"},
    {"label": "10:30–11:45", "start": time(10, 30), "end": time(11, 45), "kind": "program"},
    {"label": "12:00–12:30 Lunch", "start": time(12, 0), "end": time(12, 30), "kind": "lunch"},
    {"label": "12:45–2:00", "start": time(12, 45), "end": time(14, 0), "kind": "program"},
    {"label": "2:15–3:30", "start": time(14, 15), "end": time(15, 30), "kind": "program"},
    {"label": "3:45–5:00", "start": time(15, 45), "end": time(17, 0), "kind": "program"},
    {"label": "5:15–6:30", "start": time(17, 15), "end": time(18, 30), "kind": "program"},
    {"label": "6:45–8:00", "start": time(18, 45), "end": time(20, 0), "kind": "overnight_only"},
    {"label": "8:15–9:30", "start": time(20, 15), "end": time(21, 30), "kind": "overnight_by_request"},
]
CC_BLOCKS = [
    {"label": "9:00–12:00", "start": time(9, 0), "end": time(12, 0), "kind": "program"},
    {"label": "1:00–4:00", "start": time(13, 0), "end": time(16, 0), "kind": "program"},
]
SKI_BLOCKS = [
    {"label": "9:00–11:30", "start": time(9, 0), "end": time(11, 30), "kind": "program"},
    {"label": "12:30–3:00", "start": time(12, 30), "end": time(15, 0), "kind": "program"},
]
EAL_BLOCKS = [
    {"label": "1:00–2:15", "start": time(13, 0), "end": time(14, 15), "kind": "program"},
    {"label": "6:00–7:15", "start": time(18, 0), "end": time(19, 15), "kind": "program"},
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
MAX_PROGRAMS_PER_BLOCK = {"Summer": 6, "Fall": 6, "Winter": 2, "Spring": 2}
SKI_SEASON = (date(2026, 11, 25), date(2027, 4, 15))

# ---------------------------------------------------------------------------
# Programs
# ---------------------------------------------------------------------------
# before / after: staff buffer minutes. blocks: block set to use.
# days: allowed weekdays (Mon=0 … Sun=6). no_double_book: never two at once.
# seasons: when offered (demo assumption, TO CONFIRM). room/location/equipment:
# defaults for Find availability.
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
BIKE_SHARING_CODES = ("CY", "MTB")
# Programs whose day limit is a hard rule (others' day limits are the usual schedule only).
WEEKDAYS_ONLY_CODES = ("PS", "WS")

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
HOURLY_MAX_WEEKLY_HOURS = 41
MIN_DAYS_OFF_PER_WEEK = 2
SPECIALIST_HOURS_RANGE = (30, 40)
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

# Booking types offered on the Find availability page.
BOOKING_TYPES = ["day group", "overnight group", "camp", "individual lesson", "session"]

# ---------------------------------------------------------------------------
# "View as" (simulated roles, not real permissions)
# ---------------------------------------------------------------------------
VIEW_ROLES = ["Leadership", "Program manager", "Staff member", "Group reservations"]
