"""Seeded fake data shaped exactly like the real snapshot.

    .\\.venv\\Scripts\\python.exe -m roundup.sample_data
    .\\.venv\\Scripts\\python.exe -m roundup.sample_data --rule-results   (only rule_results.json)

Writes data/sample/: outlook_events.csv, portal_offerings.csv, lodge.csv,
group_estimates.csv, group_history.csv, staff_overrides.csv, ski_schedule.csv,
ski_checkoffs.csv, ski_coverage.csv, equestrian_schedule.csv, school_district.csv
and refreshed_at.txt, with the same columns and conventions /refresh-data produces
(calendar times include staff buffers, "Lesson Time" in notes, HOLD/REQUEST/GF/MOD
subjects, vehicle and room mailboxes as attendees), the Salesforce-shaped fixtures
in salesforce/ (ski_bookings.json among them) and the ski sheet's and ski bookings'
two copies in snapshots/ (sampleshift.ski_snapshots), then the sample store's seed
and the rule results (rule_results.json, so the sample's first page only reads
them). Every name is invented and every group is "Sample ..."; addresses use
example.org. A handful of rule violations are planted on purpose so the Conflicts
page has something to show, and every ski audit issue in both template weeks
(_SkiPlanter).
"""
from __future__ import annotations

import hashlib
import json
import re
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import config as C
from . import sampleshift, skischema, skisync
from .salesforce.mapping import load_mapping
from .salesforce.sample import anchor_as_of, write_fixtures, write_ski_bookings
from .sources import bigpicture, equestrian, metabase, outlook, school, ski
from .sources.common import staff_id_for

DOMAIN = "example.org"
B = {b["label"].split(" ")[0]: b for b in C.REC_BLOCKS}  # "9:00–10:15" -> block
B1, B2, B4, B5, B6, B7, EVE = (B["9:00–10:15"], B["10:30–11:45"], B["12:45–2:00"], B["2:15–3:30"],
                               B["3:45–5:00"], B["5:15–6:30"], B["6:45–8:00"])
LUNCH = B["12:00–12:30"]
ROOM_MAILBOX = {v: k for k, v in C.ROOM_MAILBOXES.items()}
CATEGORY = {"AR": "Archery", "CY": "Cycling", "MTB": "Mountain Biking", "IC": "Indoor Climbing",
            "PB": "Pickleball", "TB": "Challenge Course/TB", "NS": "Nordic Skiing", "SS": "Snowshoeing",
            "FTB": "Fat Tire Biking", "SH": "Sled Hockey", "OC": "Outdoor Climbing", "PS": "Paddle Sports",
            "CC": "Challenge Course/TB", "EAL": "Equestrian"}

FIRST = ["Avery", "Blake", "Casey", "Dakota", "Emery", "Finley", "Harper", "Indy", "Jordan", "Kai",
         "Logan", "Marlo", "Noel", "Oakley", "Parker", "Quinn", "Reese", "Sawyer", "Tatum", "Wren",
         "Rowan", "Sage", "Remy", "Ellis", "Arden", "Bryce", "Corin", "Darby", "Hollis", "Lane",
         "Morgan", "Peyton", "Shiloh", "Teagan"]
LAST = ["Aspen", "Birch", "Cedar", "Juniper", "Willow", "Talus", "Mesa", "Quarry", "Ridgeway",
        "Summit", "Larkspur", "Kestrel", "Bristlecone", "Canyon", "Granite", "Alder", "Basin",
        "Cottonwood", "Drift", "Flint", "Glade", "Heron", "Lupine", "Marten", "Pinyon", "Sorrel",
        "Tamarack", "Yarrow", "Shale", "Moraine", "Arroyo", "Butte", "Cirque", "Dunes"]
GROUPS = ["Sample Elementary School", "Sample High School", "Sample Rehab Partners", "Sample Youth League",
          "Sample Recovery Center", "Sample Transition Program", "Sample Scout Troop", "Sample Adult Day Program",
          "Sample Charter Academy", "Sample Therapy Group", "Sample Community Club", "Sample School District"]
OVERNIGHT = ["Sample Veterans Retreat", "Sample Adaptive Ski Week", "Sample Military Family Camp"]
# Groups that came in the past and have nothing booked now (Sales page leads).
PAST_ONLY = ["Sample Middle School", "Sample Service Club", "Sample Hospital Rec Therapy", "Sample Veterans Outreach",
             "Sample University Club", "Sample Homeschool Co-op"]
# Ski schedule people: invented, and kept apart from the Outlook sample staff.
SKI_FIRST = ["Alpine", "Banks", "Carver", "Dune", "Edge", "Fern", "Glen", "Haven", "Isle"]
SKI_LAST = ["Powder", "Corduroy", "Mogul", "Gondola", "Traverse", "Cornice", "Glissade", "Telemark", "Sitzmark"]
SKI_FLEX = ["Bluebird Hardpack", "Flurry Sastrugi"]  # part-timers listed under FLEX on weekends
VOL_FIRST = ["Lark", "Moss", "Nova", "Onyx", "Pike", "Rain"]
VOL_LAST = ["Snowfield", "Icefall", "Hoarfrost", "Rime", "Graupel", "Firn"]
# The ski plants roundup/sample_store.py makes in the week it is given, each found by its weekday (Monday 0), half
# day and invented instructor (a staff id). The generator plants the lessons they need in both template weeks.
# - callout: that instructor can't make their lesson that half day. Who could cover then fills all three lists:
#   same resort, resort change and the call list (checked off for the lesson and free then).
# - published: a published Roundup assignment puts them on that half day's lesson with no instructor.
# - draft: the same as a draft only.
SKI_SEED = {
    "callout": {"weekday": 2, "half": "AM", "instructor": "banks-corduroy"},
    "published": {"weekday": 4, "half": "AM", "instructor": "isle-sitzmark"},
    "draft": {"weekday": 4, "half": "PM", "instructor": "haven-telemark"},
}
# The ski sheet's sections, and the start time each one's group of lessons has under its heading, by half day.
SKI_STARTS = {"AM": {"Equipment": "09:00", "Session": "09:00", "Priority Booking": "09:30", "Single": "09:30"},
              "PM": {"Equipment": "12:30", "Session": "12:30", "Priority Booking": "13:00", "Single": "13:00"}}
# Generic discipline terms (sources/ski.py's): these four are taught on adaptive equipment. The rules catalog maps
# no check-off to "slider" on purpose ([[ski_checkoff]]), so its lessons can't be checked: "Can't check: no mapping."
SKI_EQUIPMENT = ("bi-ski", "mono-ski", "ski bike", "slider")
SKI_UNMAPPED = "slider"
# The check-off document's own labels for each discipline (the catalog's [[ski_checkoff]] tables map them).
SKI_CHECKOFF_LABELS = {"two-track": "Two Track", "snowboard": "Snowboard", "bi-ski": "Bi-Ski", "mono-ski": "Mono-Ski",
                       "ski bike": "Ski Bike", "slider": "Slider", "VI": "VI"}
# Who is checked off for what (invented). Glen has the most check-offs and teaches the most equipment lessons; Isle,
# this season's new hire, is checked off for one; Fern isn't checked off for the mono-ski lesson the sheet gives her.
SKI_CHECKOFFS = {
    "Alpine Powder": ("two-track", "snowboard", "bi-ski", "mono-ski", "ski bike", "VI"),
    "Banks Corduroy": ("two-track", "snowboard", "bi-ski", "VI"),
    "Carver Mogul": ("two-track", "snowboard", "bi-ski", "slider"),
    "Dune Gondola": ("two-track", "snowboard", "bi-ski", "VI"),
    "Edge Traverse": ("two-track", "snowboard", "bi-ski", "ski bike"),
    "Fern Cornice": ("two-track", "snowboard", "bi-ski"),
    "Glen Glissade": ("two-track", "snowboard", "bi-ski", "mono-ski", "ski bike", "slider", "VI"),
    "Haven Telemark": ("two-track", "snowboard", "bi-ski", "mono-ski", "VI"),
    "Isle Sitzmark": ("two-track",),
    "Bluebird Hardpack": ("two-track", "bi-ski"),
    "Flurry Sastrugi": ("two-track", "snowboard", "mono-ski"),
}
SKI_NEW_HIRES = ("Isle Sitzmark",)
NOT_STAFFED = "NOT STAFFED: needs an instructor"
DECLINED_OFFER = "Waitlist/Request \u2013 Cancelled"  # skischema.NOT_BELONG_STATUSES' declined offer (an en dash)
# Invented horses for the Equestrian session sheet.
SAMPLE_HORSES = ["Biscuit", "Comet", "Pepper", "Dusty", "Clover", "Bramble", "Nugget", "Sparrow"]
# Filling the template weeks (Generator._fill_template_weeks, then the rows after it): a busy, mostly-ready week.
# Every row here comes after every earlier one and draws no random numbers, so nothing made before moves.
# Recreation and Adventure programs a day (Mon 0 … Sat 5), counting the ones already there, and the codes tried.
FILL_TARGET = {0: 7, 1: 8, 2: 8, 3: 8, 4: 8, 5: 7}
FILL_CODES = {0: ("SS", "IC", "PB", "NS", "AR", "TB"), 1: ("IC", "NS", "FTB", "TB", "SS", "AR"),
              2: ("NS", "IC", "SS", "CY", "TB", "FTB"), 3: ("SS", "TB", "PB", "NS", "IC", "AR"),
              4: ("IC", "FTB", "PB", "NS", "TB", "AR"), 5: ("NS", "SS", "IC", "AR", "MTB", "TB")}
FILL_HOURS = 41 - 4  # an instructor's weekly limit (staff_overrides), less a margin
# Day groups the fill rows name in turn (invented, none sharing a word with another group), and individual lessons'
# participants (invented, none in FIRST or LAST; shown as initials, MASK_PARTICIPANT_NAMES).
MORE_GROUPS = ["Sample Senior Center", "Sample Public Library Teens", "Sample Parks Department Adults",
               "Sample Peer Mentor Program", "Sample Caregiver Resource Network", "Sample Inclusive PE Class",
               "Sample Neighborhood Health Collaborative", "Sample Newcomers Society"]
LESSON_PEOPLE = ["Bay Thornbury", "Cleo Ashgrove", "Dell Fairbank", "Ezra Millbrook", "Gray Stonefield",
                 "Ivy Larchmont", "Jude Elmhurst", "Lux Fernwood"]
# The second template week's overnight group (OVERNIGHT stays as it is: editing it would move everything after it).
WEEK_B_GROUP = "Sample Hometown Heroes Getaway"
# Ski volunteers on the weekend Team Flyers rows (the ski sheet only, never staff_overrides.csv): Saturday's four,
# then Sunday's, in both template weeks. Their first names sort after VOL_FIRST's.
MORE_VOLUNTEERS = ["Reed Sleet", "Rio Windcrust", "Sable Frostline", "Sol Driftway", "Tavi Snowmelt", "Uma Icicle",
                   "Wynn Whiteout", "Zara Spindrift"]
# Lodge stays added after every other (room, first night and checkout as days from the anchor, status, kind, guests):
# rooms most nights of both template weeks, none crossing from one week into the next, and the week-B group's six.
MORE_STAYS = [("Room 301 - Queen", 0, 2, "Confirmed", "Non-Program", 1),
              ("Room 302 - Queen", 1, 3, "Confirmed", "Non-Program", 2),
              ("Room 205 - Queen", 7, 9, "Confirmed", "Non-Program", 2),
              ("Room 206 - Queen", 8, 11, "Confirmed", "Non-Program", 1),
              ("Room 303 - Queen", 9, 12, "Hold", "Non-Program", 2),
              ("Room 207 - Queen", 11, 13, "Confirmed", "Non-Program", 2),
              *[(room, 10, 13, "Confirmed", "Program", 2) for room in (
                  "Room 101 - 2 Twin", "Room 102 - 2 Twin (Roll-in)", "Room 103 - Queen", "Room 106 - Queen",
                  "Room 107 - Queen", "Room 108 - Queen")]]


@dataclass
class Person:
    first: str
    last: str
    dept: str
    role: str

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def email(self) -> str:
        return f"{self.first.lower()}.{self.last.lower()}@{DOMAIN}"


def _clock(t: time) -> str:
    h = t.hour % 12 or 12
    return f"{h}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


# The ski offerings' kinds, in the order Generator.portal makes them: single lessons, equipment lessons, and (on
# weekends) priority booking. Each takes the sheet's lessons of its kind (SkiSample.people).
SKI_OFFERING_KINDS = ("Single", "Equipment", "Priority")


def _size(offering: dict, booked: int, cap: int) -> None:
    """An offering with `booked` sign-ups of `cap` spots (full at cap, so people can wait)."""
    offering.update({"total_spots_available_c": cap, "spots_remaining": cap - booked,
                     "capacity_booked": round(booked / cap, 3) if cap else "",
                     "is_waitlist": "true" if booked >= cap else "false"})


def _plant_waitlists(rows: list[dict], monday: date, single: str, days: int = 2) -> None:
    """People waiting on `days` weekdays of the week from `monday` (template B; A's come from the draws): its
    weekdays' morning single lessons in order, each full (spots as booked) with 1, then 2, waiting. A week that
    already has them is left as it is. Draws no random numbers."""
    week = {(monday + timedelta(days=i)).isoformat() for i in range(7)}
    waiting = {r["start_date_c"][:10] for r in rows if r["start_date_c"][:10] in week and r["waitlisted_c"]}
    for r in rows:
        day = r["start_date_c"][:10]
        if len(waiting) >= days:
            return
        booked = r["total_spots_available_c"] - r["spots_remaining"]
        if (day in week and day not in waiting and date.fromisoformat(day).weekday() < 5 and r["am_pm"] == "AM"
                and r["class_name"] == single and booked >= 2 and not r["cancelled_c"]):
            _size(r, booked, booked)
            r["waitlisted_c"] = len(waiting) + 1
            waiting.add(day)


class Generator:
    def __init__(self, anchor: date, seed: int):
        self.rng = random.Random(seed)
        self.anchor = anchor
        self.start = anchor - timedelta(days=C.REFRESH_DAYS_BACK)
        self.end = anchor + timedelta(days=C.REFRESH_DAYS_AHEAD)
        self.rows: list[dict] = []
        self.busy: dict[str, list[tuple]] = defaultdict(list)
        self.block_use: dict[tuple, list[str]] = defaultdict(list)
        self.n = 0
        self._ski: SkiSample | None = None  # the ski sheet and what is planted with it, made once (ski_sample)
        self.late = 0  # Outlook rows added last, since W3 (_outlook_frame puts them in without moving the others)
        # What filling the template weeks adds (tests/test_sample_shape.py finds them by these): the fill rows' and
        # the other new Outlook rows' event ids, and the lodge stays' and offerings' names and ids.
        self.fill_ids: list[str] = []
        self.more_ids: list[str] = []
        self.more_stays: list[str] = []
        self.more_offerings: list[str] = []
        self._visits: list[dict] | None = None  # the school district's visits, read once by the fill
        self._make_people()

    # ----- people -------------------------------------------------------
    def _make_people(self):
        names = [(f, l) for f, l in zip(self.rng.sample(FIRST, len(FIRST)), self.rng.sample(LAST, len(LAST)))]
        it = iter(names)

        def make(n, dept, role):
            return [Person(*next(it), dept, role) for _ in range(n)]

        self.rec = make(6, "Recreation", "instructor") + make(3, "Adventure", "instructor")
        self.specialists = make(2, "Recreation", "program specialist")
        self.equestrian = make(2, "Equestrian", "instructor")
        self.gfs = make(3, "Groups & Military", "group facilitator")
        self.managers = make(3, "Recreation", "manager")
        self.interns = make(3, "Recreation", "intern")
        self.camps_staff = make(2, "Camps/Community/Education", "instructor")
        self.ski = make(2, "Ski & Snowboard", "instructor")
        self.everyone = (self.rec + self.specialists + self.equestrian + self.gfs + self.managers
                         + self.interns + self.camps_staff + self.ski)
        # Names no one above has (taking them draws no random numbers).
        self.spare_names = list(it)
        # Two Competition coaches, last on the staff list ([0] is sample_data's COACH coordinator).
        self.coaches = [Person(*self.spare_names[i], "Competition", "instructor") for i in (1, 2)]
        self.everyone = self.everyone + self.coaches
        # Each instructor works four fixed weekdays (Mon=0 … Sat=5).
        self.workdays = {p.email: {(i + k) % 6 for k in range(4)} for i, p in enumerate(self.rec)}

    # ----- rows ---------------------------------------------------------
    def add(self, cal, subject, start, end, *, all_day=False, people=(), rooms=(), vehicles=(),
            categories=(), notes="", location="", show_as="busy", cancelled=False):
        self.n += 1
        attendees = [[p.name, p.email] for p in people]
        for r in rooms:
            if r in ROOM_MAILBOX:
                attendees.append([r, f"{ROOM_MAILBOX[r]}@{DOMAIN}"])
        for v in vehicles:
            kind = C.VEHICLE_KINDS.get(v.rstrip("0123456789"), "Vehicle")
            attendees.append([f"{kind} {v[-2:]}", f"{v}@{DOMAIN}"])
        loc = location or "; ".join(r for r in rooms)
        self.rows.append({
            "calendar": cal, "event_id": f"SAMPLE{self.n:05d}", "subject": subject,
            "start": start.strftime("%Y-%m-%dT%H:%M:%S"), "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "all_day": all_day, "location": loc, "attendees": json.dumps(attendees),
            "categories": json.dumps(list(categories)), "show_as": "free" if all_day else show_as,
            "cancelled": cancelled, "notes": notes,
        })
        if not all_day:
            for p in people:
                self.busy[p.email].append((start, end))

    def free(self, person: Person, start, end) -> bool:
        return all(not (start < e and s < end) for s, e in self.busy[person.email])

    def pick(self, pool, day, start, end, n=1, exclude=()):
        options = [p for p in pool if p not in exclude and self.free(p, start, end)
                   and (p.email not in self.workdays or day.weekday() in self.workdays[p.email])]
        self.rng.shuffle(options)
        return options[:n]

    def program(self, cal, code, day, block, rest, *, kind="group", prefix="", people=None, n_staff=1,
                pool=None, categories=(), check=True, lesson_time=True, vehicles=()):
        prog = C.PROGRAMS[code]
        ps, pe = datetime.combine(day, block["start"]), datetime.combine(day, block["end"])
        cs, ce = ps - timedelta(minutes=prog["before"]), pe + timedelta(minutes=prog["after"])
        key = (day, block["label"])
        if check and (len(self.block_use[key]) >= C.MAX_PROGRAMS_PER_BLOCK["Winter"]
                      or (prog["no_double_book"] and code in self.block_use[key])):
            return None
        if people is None:
            people = self.pick(pool or (self.rec + self.specialists), day, cs, ce, n_staff)
            if not people:
                return None
        self.block_use[key].append(code)
        rooms = [prog["room"]] if prog["room"] else []
        notes = []
        if lesson_time:
            notes.append(f"Lesson Time: {_clock(block['start'])} – {_clock(block['end'])}")
        notes.append("Staff: " + ", ".join(p.first for p in people))
        cats = [CATEGORY.get(code, prog["name"]), *categories]
        subject = f"{prefix}{code} - {rest}" if rest else f"{prefix}{code}"
        self.add(cal, subject, cs, ce, people=people, rooms=rooms, categories=cats,
                 notes=" | ".join(notes), vehicles=vehicles)
        return people

    # ----- schedule -----------------------------------------------------
    def build(self):
        rng = self.rng
        d = self.start
        session = {0: ("IC", B6), 1: ("AR", B6), 2: ("PB", B6), 3: ("IC", B6), 4: ("SS", B6)}
        day_codes = ["SS", "NS", "IC", "AR", "TB", "FTB", "PB", "CY"]
        # Season markers and recurring all-day items.
        self.add("adventureschedule", "Winter Session 1 (6 Weeks)", datetime.combine(self.start, time()),
                 datetime.combine(self.end, time()), all_day=True, categories=["Sessions"])
        for wk in range(6):
            monday = self.start - timedelta(days=self.start.weekday()) + timedelta(weeks=wk)
            mod = self.managers[wk % len(self.managers)]
            self.add("adventureschedule", f"MOD: {mod.first}", datetime.combine(monday, time()),
                     datetime.combine(monday + timedelta(days=5), time()), all_day=True, people=[mod],
                     categories=["MOD"])
        while d <= self.end:
            wd = d.weekday()
            if d in (date(2026, 12, 25), date(2027, 1, 1)):
                d += timedelta(days=1)
                continue
            if wd < 6:
                # Sessions first (priority 1).
                if wd in session:
                    code, blk = session[wd]
                    self.program("adventureschedule", code, d, blk, "Winter Session 1", n_staff=2,
                                 categories=["Sessions"])
                if wd == 5:
                    self.program("adventureschedule", "SH", d, B1, "Winter Session 1", n_staff=2,
                                 categories=["Sessions"], vehicles=["B05"])
                    self.add("vehicleschedule", "B05- SH Winter Session 1 transport",
                             datetime.combine(d, time(8, 0)), datetime.combine(d, time(10, 45)), vehicles=["B05"])
                # Day groups (priority 3) and individual lessons (priority 4).
                for blk in (B1, B2, B4):
                    if rng.random() < 0.7:
                        code = rng.choice(day_codes)
                        cats = ["Not Staffed"] if rng.random() < 0.05 else []
                        status = "HOLD - " if rng.random() < 0.08 else ""
                        self.program("adventureschedule", code, d, blk, rng.choice(GROUPS), prefix=status,
                                     n_staff=2, categories=cats, lesson_time=rng.random() < 0.5)
                for blk in (B2, B5, B7):
                    if rng.random() < 0.6:
                        code = rng.choice(["IC", "PB", "AR"])
                        p = Person(rng.choice(FIRST), rng.choice(LAST), "", "")
                        self.program("adventureschedule", code, d, blk, p.name, n_staff=1)
                # Prep and meetings.
                if wd == 0:
                    self.add("adventureschedule", "Weekly Scheduling Meeting", datetime.combine(d, time(13, 0)),
                             datetime.combine(d, time(14, 0)), people=self.managers + self.specialists[:1],
                             rooms=["Board Room"], categories=["Non-Programming"])
                # Equestrian (EAL Tue–Thu).
                if wd in (1, 2, 3):
                    eal = C.EAL_BLOCKS[0]
                    self.add("adventureschedule", f"EAL - {rng.choice(GROUPS)}",
                             datetime.combine(d, eal["start"]) - timedelta(minutes=15),
                             datetime.combine(d, eal["end"]) + timedelta(minutes=15),
                             people=self.equestrian, rooms=["Equestrian Center"], categories=["Equestrian"],
                             notes=f"Lesson Time: {_clock(eal['start'])} – {_clock(eal['end'])}")
                # Specialists: admin / rec support blocks on the Custom Schedule.
                for i, sp in enumerate(self.specialists):
                    if wd < 5 and not (i == 1 and d >= self.anchor + timedelta(days=7) and wd >= 2
                                       and d < self.anchor + timedelta(days=14)):
                        self.add("customschedule", "REC SUPPORT" if wd % 2 else "Admin",
                                 datetime.combine(d, time(8, 0)), datetime.combine(d, time(8, 30)) + timedelta(hours=6),
                                 people=[sp], categories=[sp.first])
                # Interns.
                for i, it in enumerate(self.interns[:2]):
                    if (wd + i) % 6 < 4:
                        self.add("internschedule", "Intern Support Shift", datetime.combine(d, time(12, 30)),
                                 datetime.combine(d, time(16, 30)), people=[it])
                # Camps / community.
                if wd in (0, 2):
                    self.add("camps", "PC ALL - Winter Club", datetime.combine(d, time(15, 30)),
                             datetime.combine(d, time(17, 0)), people=self.camps_staff, rooms=["MPR3"])
            d += timedelta(days=1)
        self._overnight_groups()
        self._time_off_and_misc()
        self._banners_and_admin()
        self._plant_violations()
        self._volunteer_and_coach()
        self._equestrian_calendar()
        self._ski_team_elsewhere()
        self._closures()
        self._week_b_group()
        self._competition_training()
        self._teen_night()
        self._more_trips()
        self._fill_template_weeks()

    # ----- filling the template weeks: every row after every earlier one (`late`), no random numbers -----
    def _late(self, cal, subject, start, end, **kw) -> None:
        """An Outlook row added after every earlier one (`late`), its id kept in more_ids."""
        self.add(cal, subject, start, end, **kw)
        self.late += 1
        self.more_ids.append(f"SAMPLE{self.n:05d}")

    def _week_b_group(self):
        """The second template week's overnight group, Thursday to Sunday morning, as _overnight_groups writes the
        first one's: its stay, a group facilitator on each morning and evening, an evening program each night and
        the bus there. Its lodge rooms (MORE_STAYS) and its Big Picture row match (six rooms both sides)."""
        first = self.anchor + timedelta(days=10)
        last = first + timedelta(days=2)
        self._late("customschedule", WEEK_B_GROUP, datetime.combine(first, time()),
                   datetime.combine(last + timedelta(days=1), time()), all_day=True, categories=["Groups"])
        day = first
        while day <= last:
            am, pm = self.gfs[0], self.gfs[1 + (day.toordinal() % 2)]
            self._late("customschedule", f"GF - {WEEK_B_GROUP}", datetime.combine(day, time(7, 30)),
                       datetime.combine(day, time(15, 30)), people=[am], categories=[am.first])
            self._late("customschedule", f"GF - {WEEK_B_GROUP}", datetime.combine(day, time(13, 0)),
                       datetime.combine(day, time(21, 0)), people=[pm], categories=[pm.first])
            if self.program("customschedule", "IC" if day == first else "AR", day, EVE, WEEK_B_GROUP, people=[pm]):
                self.late += 1
                self.more_ids.append(f"SAMPLE{self.n:05d}")
            day += timedelta(days=1)
        self._late("vehicleschedule", f"B05- Groups transport {WEEK_B_GROUP}", datetime.combine(first, time(9, 0)),
                   datetime.combine(first, time(12, 0)), vehicles=["B05"])

    def _competition_training(self):
        """The Competition coaches' para alpine gate training, Monday, Wednesday and Friday mornings at the
        mountain in both template weeks (on the Adventure Schedule; "Comp team" in the subject says whose)."""
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            if day.weekday() in (0, 2, 4):
                self._late("adventureschedule", "Comp team - Sample Para Alpine Gate Training",
                           datetime.combine(day, time(8, 30)), datetime.combine(day, time(12, 0)),
                           people=self.coaches, location="Park City Mountain Village")

    def _teen_night(self):
        """Camps' Friday Teen Night, both camps staff, in both template weeks."""
        for week in range(2):
            fri = self._weekday(7 * week, 4)
            self._late("camps", "PC ALL - Friday Teen Night", datetime.combine(fri, time(17, 30)),
                       datetime.combine(fri, time(19, 30)), people=self.camps_staff)

    def _more_trips(self):
        """An early Round Valley shuttle (Tuesday and Thursday) and a Friday day-program pickup, both template weeks.
        Each ends by 9:00 AM, before the morning groups: the store seed's van draft puts the week's first trip that
        overlaps a group on that group (sample_store), and it must stay where it is (V12 in the committed seed, none
        in a seed planted on an A week)."""
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            if day.weekday() in (1, 3):
                self._late("vehicleschedule", "V07- Round Valley shuttle", datetime.combine(day, time(7, 15)),
                           datetime.combine(day, time(8, 45)), vehicles=["V07"])
            if day.weekday() == 4:
                self._late("vehicleschedule", "B02- Sample Adult Day Program pickup", datetime.combine(day, time(8, 0)),
                           datetime.combine(day, time(9, 0)), vehicles=["B02"])

    @staticmethod
    def _code_of(subject: str) -> str:
        """'HOLD - AR - Sample Group' -> 'AR' (the program code a subject leads with, if any)."""
        for part in subject.split(" - "):
            if part.strip() in C.PROGRAMS:
                return part.strip()
        return ""

    def _rec_programs(self, day: date) -> int:
        """Recreation and Adventure programs on the Adventure Schedule that day."""
        found = 0
        for r in self.rows:
            if (r["calendar"] == "adventureschedule" and not r["all_day"] and not r["cancelled"]
                    and r["start"][:10] == day.isoformat()
                    and C.PROGRAM_DEPARTMENTS.get(self._code_of(r["subject"])) in ("Recreation", "Adventure")):
                found += 1
        return found

    def _others_in(self, day: date, block: dict) -> list[str]:
        """Programs in a block that aren't Outlook program rows, each one program (its codes): the school district's
        visits that day (not cancelled) and the Salesforce class with no calendar entry (portal's extra Pickleball)."""
        out = []
        bs, be = datetime.combine(day, block["start"]), datetime.combine(day, block["end"])
        if self._visits is None:
            self._visits = self.school_district().to_dict("records")
        for v in self._visits:
            if v["date"] != day.isoformat() or v["status"] == "cancelled" or not v["start"]:
                continue
            vs, ve = (datetime.combine(day, datetime.strptime(v[k], "%I:%M%p").time()) for k in ("start", "end"))
            codes = [c for c in school.codes_for(v["programs"]) if c in C.BLOCK_CAP_CODES]
            if codes and vs < be and bs < ve:
                out.append("/".join(codes))
        if day == self.anchor + timedelta(days=2) and block is B2:
            out.append("PB")
        return out

    def _room_free(self, room: str, start: datetime, end: datetime) -> bool:
        for r in self.rows:
            if r["all_day"] or r["cancelled"] or room not in r["location"].split("; "):
                continue
            s, e = (datetime.strptime(r[k], "%Y-%m-%dT%H:%M:%S") for k in ("start", "end"))
            if s < end and start < e:
                return False
        return True

    def _week_hours(self, person: Person, day: date) -> float:
        """Hours `person` is booked the week of `day` (Monday to Sunday), overlaps counted once."""
        monday = datetime.combine(day - timedelta(days=day.weekday()), time())
        spans = sorted((max(s, monday), min(e, monday + timedelta(days=7))) for s, e in self.busy[person.email]
                       if s < monday + timedelta(days=7) and monday < e)
        total, cur_s, cur_e = 0.0, None, None
        for s, e in spans:
            if cur_e is None or s > cur_e:
                if cur_e is not None:
                    total += (cur_e - cur_s).total_seconds()
                cur_s, cur_e = s, e
            else:
                cur_e = max(cur_e, e)
        if cur_e is not None:
            total += (cur_e - cur_s).total_seconds()
        return total / 3600

    def _seed_lone(self, person: Person, day: date) -> bool:
        """On the second Wednesday, someone whose only row that day is one they work alone: the store seed gives the
        first such Recreation instructor time off that day (sample_store), so the fill leaves them as they are."""
        if day != self.anchor + timedelta(days=9):
            return False
        theirs = [r for r in self.rows if not r["all_day"] and r["start"][:10] == day.isoformat()
                  and person.email in r["attendees"]]
        return len(theirs) == 1 and len(json.loads(theirs[0]["attendees"])) == 1

    def _fill_staff(self, day: date, start: datetime, end: datetime, n: int) -> list[Person]:
        """`n` Recreation and Adventure instructors for a fill row: on one of their workdays, free for all of it with
        setup, fewer than three rows that day and under FILL_HOURS that week with it; fewest hours first, then name."""
        hours = (end - start).total_seconds() / 3600
        options = []
        for p in self.rec:
            if self._seed_lone(p, day):
                continue
            rows_today = sum(1 for s, _ in self.busy[p.email] if s.date() == day)
            week = self._week_hours(p, day)
            if (day.weekday() in self.workdays[p.email] and self.free(p, start, end) and rows_today < 3
                    and week + hours <= FILL_HOURS):
                options.append((week, p.name, p))
        options.sort(key=lambda o: o[:2])
        return [p for _, _, p in options[:n]] if len(options) >= n else []

    def _fill_one(self, day: date, block: dict, code: str, ftb_days: set) -> bool:
        """One fill row in `block` with `code`, if it breaks no rule (see _fill_template_weeks)."""
        key = (day, block["label"])
        others = self._others_in(day, block)
        here = set(self.block_use[key]) | {c for o in others for c in o.split("/")}
        if len(self.block_use[key]) + len(others) >= C.MAX_PROGRAMS_PER_BLOCK["Winter"] or code in here:
            return False
        offset = (day - self.anchor).days
        if (code == "AR" and offset == 3) or (code in ("AR", "PB") and offset == 9):
            return False  # the planted room closures: MPR2 the first Thursday, MPR2 and MPR3 the second Wednesday
        if {code} | here >= {"CY", "MTB"}:
            return False  # the bikes are shared (bike_sharing)
        if code == "FTB" and day in ftb_days:
            return False  # one fat-bike group a day (the pool of six)
        prog = C.PROGRAMS[code]
        start = datetime.combine(day, block["start"]) - timedelta(minutes=prog["before"])
        end = datetime.combine(day, block["end"]) + timedelta(minutes=prog["after"])
        if prog["room"] and not self._room_free(prog["room"], start, end):
            return False
        lesson = block in (B5, B7)
        if lesson and code == "TB":
            return False  # team building is for groups, never a lesson for one
        staff = self._fill_staff(day, start, end, 1 if lesson else 2)
        if not staff:
            return False
        if lesson:
            rest = LESSON_PEOPLE[self._fill_lessons % len(LESSON_PEOPLE)]
            self._fill_lessons += 1
        else:
            rest = MORE_GROUPS[self._fill_groups % len(MORE_GROUPS)]
            self._fill_groups += 1
        if not self.program("adventureschedule", code, day, block, rest, people=staff, check=True):
            return False
        self.late += 1
        self.fill_ids.append(f"SAMPLE{self.n:05d}")
        if code == "FTB":
            ftb_days.add(day)
        return True

    def _fill_template_weeks(self):
        """Recreation and Adventure on every day of both template weeks but Sunday, to FILL_TARGET programs a day
        (those already there counted): each pass tries that weekday's FILL_CODES in order, each in the first block
        it fits (B1, B2, B4, then lessons in B5 and B7), until the day has its programs or nothing more fits.

        A row fits when it raises no rule: the block holds fewer than its winter limit (the school district's visits
        and the Salesforce class with no calendar entry counted), its program isn't there yet (nor its session), its
        room is free, the planted room closures and the shared bikes are left alone, one fat-bike group a day, and
        instructors free for all of it (FILL_HOURS, _fill_staff). Day groups name MORE_GROUPS in turn with two
        instructors, lessons LESSON_PEOPLE with one (never team building). On Saturdays the morning blocks are left alone: the Saturday
        bus to sled hockey (8:00 to 10:45) would otherwise overlap a group, and the store seed's van draft would land
        on it. The second Wednesday keeps the store seed's plants where they are: its 9:00 group carries the van
        draft, and whoever teaches a lesson alone as their only work that day may be the one given time off
        (_seed_lone). Draws no random numbers; each row is added last (`late`) and kept in fill_ids."""
        self._fill_groups = self._fill_lessons = 0
        ftb_days = {date.fromisoformat(r["start"][:10]) for r in self.rows
                    if self._code_of(r["subject"]) == "FTB" and not r["all_day"]}
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            wd = day.weekday()
            if wd == 6:
                continue
            blocks = (B4, B5, B7) if wd == 5 else (B1, B2, B4, B5, B7)
            if day == self.anchor + timedelta(days=9):
                blocks = blocks[1:]  # the seed's van draft goes on the 9:00 group that day (sample_store)
            added = True
            while added and self._rec_programs(day) < FILL_TARGET[wd]:
                added = False
                for code in FILL_CODES[wd]:
                    if self._rec_programs(day) >= FILL_TARGET[wd]:
                        break
                    if any(self._fill_one(day, block, code, ftb_days) for block in blocks):
                        added = True

    def _closures(self):
        """Planted for closed-is-closed: MPR2 closed all day on the first Thursday (floor refinishing), so the
        Archery lesson there that day is a room_closed hit, never one side of a double-booking; and the whole center
        closed on the second Sunday (it names no place), which Booking skips and says why. Added last (`late`), so
        no other row moves; draws no random numbers."""
        thu, sun = self._weekday(0, 3), self._weekday(7, 6)
        self.add("adventureschedule", "CLOSED - MPR2: floor refinishing", datetime.combine(thu, time()),
                 datetime.combine(thu + timedelta(days=1), time()), all_day=True, rooms=["MPR2"])
        self.add("adventureschedule", "CLOSED - Building maintenance", datetime.combine(sun, time()),
                 datetime.combine(sun + timedelta(days=1), time()), all_day=True)
        self.late += 2

    def _ski_team_elsewhere(self):
        """Planted for Who could cover a ski lesson: Wednesday's ski supervisor (on the ski sheet's grid that day)
        also helps at the Winter Club's gear check, another department's booking, after the ski day ends. Both
        template weeks; no room, so nothing is double-booked. Draws no random numbers."""
        supervisor = Person(SKI_FIRST[0], SKI_LAST[0], "Ski & Snowboard", "instructor")
        for week in range(2):
            wed = self._weekday(7 * week, 2)
            self.add("camps", "PC ALL - Winter Club gear check", datetime.combine(wed, time(16, 15)),
                     datetime.combine(wed, time(17, 0)), people=[supervisor])
            self.late += 1

    def _copy_to(self, cal: str, subject: str, *, people=(), notes="", categories=()) -> None:
        """Put a copy of the first program called `subject` (on or after the anchor day) on another
        calendar, the way Outlook shows one meeting on every calendar it was sent to. The app merges
        copies with the same subject, start and end back into one event."""
        first = self.anchor.isoformat()
        src = next((r for r in self.rows if r["subject"] == subject and r["start"][:10] >= first
                    and r["calendar"] != cal), None)
        if src is None:
            return
        start, end = (datetime.strptime(src[k], "%Y-%m-%dT%H:%M:%S") for k in ("start", "end"))
        self.add(cal, subject, start, end, people=people, notes=notes, categories=categories)

    def _volunteer_and_coach(self):
        """The NAC Volunteer and COACH Interns calendars. Most of what they hold are copies of
        programs on a program calendar; a few items are their own. Draws no random numbers, so
        everything generated before stays the same."""
        a = self.anchor
        first, last = self.spare_names[0]
        coach = Person(first, last, "Camps/Community/Education", "intern")  # a COACH coordinator
        # Copies: the Saturday sled hockey session asks for volunteers; a COACH intern helps
        # at the Winter Club. Volunteers outside NAC aren't attendees (their addresses are dropped).
        self._copy_to("volunteer", "SH - Winter Session 1", notes="Interns/Volunteer: 4 volunteers needed")
        self._copy_to("coachinterns", "PC ALL - Winter Club", people=[coach])
        # The Volunteer calendar's own item: an evening orientation.
        thu = self._weekday(3, 3)
        self.add("volunteer", "Volunteer Orientation", datetime.combine(thu, time(17, 30)),
                 datetime.combine(thu, time(19, 0)), location="The Hub", categories=["Training"])
        # COACH intern shifts, Tuesdays and Thursdays mornings.
        d = self.start
        while d <= self.end:
            if d.weekday() in (1, 3) and d not in (date(2026, 12, 25), date(2027, 1, 1)):
                self.add("coachinterns", "COACH Intern Shift", datetime.combine(d, time(9, 0)),
                         datetime.combine(d, time(13, 0)), people=[coach])
            d += timedelta(days=1)

    def _equestrian_calendar(self):
        """The NAC Equestrian calendar: a copy of an EAL program and the team's own Monday meeting.
        Draws no random numbers."""
        first = self.anchor.isoformat()
        eal = next((r for r in self.rows if r["subject"].startswith("EAL - ") and r["start"][:10] >= first), None)
        if eal is not None:
            self._copy_to("equestrian", eal["subject"])
        d = self.start
        while d <= self.end:
            if d.weekday() == 0:
                self.add("equestrian", "Barn Team Huddle", datetime.combine(d, time(9, 0)),
                         datetime.combine(d, time(10, 0)), people=self.equestrian, rooms=["Equestrian Center"])
            d += timedelta(days=1)
        # A visit on the Outlook calendar that the session sheet doesn't have yet (no staff invited).
        sat = self._weekday(7, 5)
        self.add("equestrian", "Sample Youth League barn visit", datetime.combine(sat, time(13, 0)),
                 datetime.combine(sat, time(14, 0)), rooms=["Equestrian Center"])

    def _overnight_groups(self):
        starts = [self.anchor + timedelta(days=2), self.anchor + timedelta(days=16)]
        for name, first_day in zip(OVERNIGHT, starts):
            last_day = first_day + timedelta(days=2)
            self.add("customschedule", name, datetime.combine(first_day, time()),
                     datetime.combine(last_day + timedelta(days=1), time()), all_day=True,
                     categories=["Groups"])
            day = first_day
            while day <= last_day:
                am, pm = self.gfs[0], self.gfs[1 + (day.toordinal() % 2)]
                self.add("customschedule", f"GF - {name}", datetime.combine(day, time(7, 30)),
                         datetime.combine(day, time(15, 30)), people=[am], categories=[am.first])
                self.add("customschedule", f"GF - {name}", datetime.combine(day, time(13, 0)),
                         datetime.combine(day, time(21, 0)), people=[pm], categories=[pm.first])
                self.program("customschedule", "TB" if day == first_day else "PB", day, EVE, name,
                             people=[pm], check=True, lesson_time=True)
                if day == first_day and name == OVERNIGHT[0]:
                    # Planted: the morning facilitator also helps a climbing group (on the allowed list).
                    for blk in (B2, B1, B4):
                        if self.program("adventureschedule", "IC", day, blk, "Sample Scout Troop", people=[am]):
                            break
                day += timedelta(days=1)
            self.add("vehicleschedule", f"B05- Groups transport {name}", datetime.combine(first_day, time(9, 0)),
                     datetime.combine(first_day, time(12, 0)), vehicles=["B05"])

    def _time_off_and_misc(self):
        a = self.anchor
        self.add("customschedule", f"{self.gfs[0].first} PTO", datetime.combine(a + timedelta(days=5), time()),
                 datetime.combine(a + timedelta(days=7), time()), all_day=True, people=[self.gfs[0]],
                 categories=[self.gfs[0].first])
        self.add("camps", f"{self.camps_staff[0].first} OOO", datetime.combine(a + timedelta(days=3), time()),
                 datetime.combine(a + timedelta(days=4), time()), all_day=True, people=[self.camps_staff[0]])
        self.add("camps", "schedule guidelines", datetime.combine(a, time()),
                 datetime.combine(a + timedelta(days=1), time()), all_day=True)
        self.add("camps", f"{self.camps_staff[1].first} on Campus", datetime.combine(a + timedelta(days=1), time()),
                 datetime.combine(a + timedelta(days=2), time()), all_day=True)
        self.add("adventureschedule", "New Hire Ski Training", datetime.combine(a - timedelta(days=1), time()),
                 datetime.combine(a + timedelta(days=1), time()), all_day=True, categories=["Training"])
        self.add("vehicleschedule", "V03- Comp team to race series", datetime.combine(a + timedelta(days=3), time()),
                 datetime.combine(a + timedelta(days=6), time()), all_day=True, vehicles=["V03", "TR03"])
        # Its title names no group: a trip sharing a word with a group's name is taken to carry that group
        # (rules.same_trip), and the store seed's draft puts this van on a group at the same time (planted).
        self.add("vehicleschedule", "REQUEST V12- School field trip", datetime.combine(a + timedelta(days=9), time(8)),
                 datetime.combine(a + timedelta(days=9), time(15)), vehicles=["V12"])
        # Approved bike sharing (should NOT be flagged).
        d = a + timedelta(days=10)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        self.program("adventureschedule", "CY", d, B5, "Sample Community Club", n_staff=1,
                     categories=["Manager Approved"], check=False)
        self.program("adventureschedule", "MTB", d, B5, "Sample Youth League", n_staff=1,
                     categories=["Manager Approved"], check=False)
        # Summer 2027 requests and drafts.
        self.add("camps", "REQUEST PS - Sample Summer Camp", datetime(2027, 6, 12, 9, 45),
                 datetime(2027, 6, 12, 12, 15), categories=["Paddle Sports"],
                 notes="Lesson Time: 10:30am – 11:45am")
        self.add("adventureschedule", "OC - Sample Scout Troop", datetime(2027, 6, 15, 8, 0),
                 datetime(2027, 6, 15, 12, 45), categories=["Outdoor Climbing"],
                 notes="Lesson Time: 9:00am – 11:45am")
        self.add("adventureschedule", "HOLD - CC - Sample School District", datetime(2027, 6, 16, 8, 0),
                 datetime(2027, 6, 16, 13, 0), categories=["Challenge Course/TB"],
                 notes="Lesson Time: 9:00am – 12:00pm")

    def _banners_and_admin(self):
        """Week-long all-day banners on the camps and intern calendars (containers, not events), and the
        interns' weekly administrivia hour."""
        monday = self.anchor - timedelta(days=self.anchor.weekday())
        for wk in range(4):
            first = monday + timedelta(weeks=wk)
            self.add("internschedule", f"Winter Internship Week {wk + 1}", datetime.combine(first, time()),
                     datetime.combine(first + timedelta(days=7), time()), all_day=True)
        camp = monday + timedelta(weeks=2)
        self.add("camps", "Winter Break Camp Week", datetime.combine(camp, time()),
                 datetime.combine(camp + timedelta(days=5), time()), all_day=True, categories=["Camps"])
        d = self.start
        while d <= self.end:
            if d.weekday() == 2 and d not in (date(2026, 12, 25), date(2027, 1, 1)):
                for p in self.interns[:2]:
                    self.add("internschedule", "Administrivia", datetime.combine(d, time(16, 30)),
                             datetime.combine(d, time(17, 15)), people=[p])
            d += timedelta(days=1)

    def _weekday(self, offset: int, want: int) -> date:
        d = self.anchor + timedelta(days=offset)
        while d.weekday() != want:
            d += timedelta(days=1)
        return d

    def _plant_violations(self):
        rec = self.rec
        tue, wed, thu, fri, sat = (self._weekday(0, 1), self._weekday(0, 2), self._weekday(0, 3),
                                   self._weekday(0, 4), self._weekday(0, 5))
        # 1. AR double-booked (one is a hold).
        self.program("adventureschedule", "AR", wed, B4, "Sample Charter Academy", people=[rec[0]], check=False)
        self.program("adventureschedule", "AR", wed, B4, "Sample Therapy Group", prefix="HOLD - ",
                     people=[rec[1]], check=False)
        # 2. CY and MTB at the same time, no approval.
        self.program("adventureschedule", "CY", thu, B1, "Sample Rehab Partners", people=[rec[2]], check=False)
        self.program("adventureschedule", "MTB", thu, B1, "Sample Youth League", people=[rec[3]], check=False)
        # 3. Group in the same block as its session (IC session runs Thu 3:45).
        self.program("adventureschedule", "IC", thu, B6, "Sample Scout Troop", people=[rec[4]], check=False)
        # 4. Three programs in one winter block.
        for code, grp, p in (("NS", "Sample High School", rec[5]), ("TB", "Sample Transition Program", rec[6]),
                             ("SS", "Sample Community Club", rec[7])):
            self.program("adventureschedule", code, fri, B2, grp, people=[p], check=False)
        # 5. Lesson in the lunch block.
        self.program("adventureschedule", "PB", tue, LUNCH, "Quinn Mesa", people=[rec[8]], check=False)
        # 6. One instructor on two programs at once.
        self.program("adventureschedule", "IC", sat, B4, "Sample Elementary School", people=[rec[0]], check=False)
        self.program("adventureschedule", "FTB", sat, B4, "Sample Adult Day Program", people=[rec[0]], check=False)
        # 7. Over 41 hours: a specialist-level rec support week.
        mon = self._weekday(0, 0)
        for i in range(5):
            day = mon + timedelta(days=i)
            self.add("customschedule", "REC SUPPORT", datetime.combine(day, time(7, 30)),
                     datetime.combine(day, time(16, 15)), people=[self.gfs[2]], categories=[self.gfs[2].first])
        # 8. Fewer than 2 days off: an intern on six days.
        for i in range(6):
            day = mon + timedelta(days=i)
            self.add("internschedule", "Intern Front Desk", datetime.combine(day, time(8, 0)),
                     datetime.combine(day, time(11, 0)), people=[self.interns[2]])
        # 9. Specialist under 30 h: specialists[1] works only Mon–Tue next week (see build()).
        # 10. Vehicle double-booked.
        self.add("vehicleschedule", "B05- Sample School pickup", datetime.combine(sat, time(9, 30)),
                 datetime.combine(sat, time(11, 0)), vehicles=["B05"])
        # 11. Room double-booked (Board Room).
        nxt_mon = self._weekday(7, 0)
        self.add("adventureschedule", "HOLD - Partner meeting", datetime.combine(nxt_mon, time(13, 30)),
                 datetime.combine(nxt_mon, time(14, 30)), people=[self.managers[1]], rooms=["Board Room"],
                 categories=["Non-Programming"])
        # 12. Day group in the overnight-only evening block.
        self.program("adventureschedule", "PB", self._weekday(9, 2), EVE, "Sample Community Club",
                     people=[rec[1]], check=False)
        # 13. An event nobody can parse (shows on About the data).
        self.add("camps", "RD - MC Full Day", datetime.combine(fri, time()),
                 datetime.combine(fri + timedelta(days=1), time()), all_day=True)
        # 14. Checks, not conflicts: a school group with custom times across lunch (no
        # Lesson Time note), straight after the same instructor's 10:30 program, so
        # their setup/takedown buffers overlap (tight turnaround).
        day = self._weekday(14, 1)
        self.program("adventureschedule", "IC", day, B2, "Sample Recovery Center", people=[rec[-1]], check=False)
        self.add("adventureschedule", "AR - Sample School District", datetime.combine(day, time(11, 45)),
                 datetime.combine(day, time(13, 30)), people=[rec[-1]], categories=["Archery"])

    # ----- other sources --------------------------------------------------
    def portal(self) -> pd.DataFrame:
        """Salesforce offerings (bookable lesson types with their sign-ups).

        Ski lesson types are sized from the ski sheet, so the two line up the way the real ones do: most
        half days match and a few are off by one. Planted: the sample's first afternoon has one more
        booked than the sheet shows and the first Saturday afternoon two more (both "to check"), one
        offering is overbooked, a few carry a cancelled booking (the offering still runs) and one
        class is renamed "CXL …" (shown as cancelled). Days past the sheet only have Salesforce.

        The random numbers are drawn as they were for W3's twelve days of the sheet (W3's own lessons size them),
        so every offering keeps its numbers; then each W3 day's offerings take the lessons planted since (booked
        and spots alike) and the sheet's last two days are sized from the sheet itself. Waitlists: on two days of
        each template week (the TV board's line for days with lessons requested).
        """
        rng = random.Random(C.SAMPLE_SEED + 11)
        ski_sample = self.ski_sample()
        on_sheet = ski_sample.w3_people
        sheet_days = ski_sample.w3_days
        saturday = next(self.anchor + timedelta(days=i) for i in range(7)
                        if (self.anchor + timedelta(days=i)).weekday() == 5)
        extra = {(self.anchor.isoformat(), "PM"): 1, (saturday.isoformat(), "PM"): 2,
                 ((self.anchor + timedelta(days=1)).isoformat(), "AM"): -1,
                 ((self.anchor + timedelta(days=3)).isoformat(), "PM"): -1,
                 ((self.anchor + timedelta(days=9)).isoformat(), "AM"): -1}
        types = [("Ski & Snowboard Single Lesson", "Non-Equipment", C.ORG_NAME, 6),
                 ("Monoski/Biski/Ski Bike/Slider - Single Lesson", "Equipment", "Park City Mountain Village", 3)]
        priority = ("Priority Booking Ski & Snowboard Single Lesson", "Non-Equipment", C.ORG_NAME, 2)
        rows, n = [], 0

        def offering(d, clock, ampm, cls, ltype, place, program, cap, booked, minutes=150, waitlisted=0,
                     cancelled=0):
            nonlocal n
            n += 1
            rows.append({
                "id": f"a1WS{n:014d}", "name": f"Appt-9{n:05d}", "start_date_c": f"{d}T00:00:00Z",
                "start_time_c": clock, "am_pm": ampm, "duration_mins_c": minutes, "program_c": program,
                "location_name": place, "lesson_type": ltype, "class_name": cls, "custom_type_c": "Indv/Session",
                "total_spots_available_c": cap, "spots_remaining": cap - booked,
                "capacity_booked": round(booked / cap, 3) if cap else "", "waitlisted_c": waitlisted,
                "expected_staff_c": "", "staff_c": 0, "schedule_status_c": "", "is_request": "false",
                "is_waitlist": "true" if booked >= cap else "false", "cancelled_c": cancelled,
            })

        d = self.start
        while d <= self.end:
            weekend = d.weekday() >= 5
            if C.SKI_SEASON[0] <= d <= C.SKI_SEASON[1] and d != date(2026, 12, 25):
                for clock, ampm in (("09:00:00.000Z", "AM"), ("12:30:00.000Z", "PM")):
                    key = (d.isoformat(), ampm)
                    if d.isoformat() in sheet_days:
                        people = max(0, on_sheet.get(key, 0) + extra.get(key, 0))
                    else:
                        people = rng.randint(3, 9) if weekend else rng.randint(1, 5)
                    kinds = types + [priority] if weekend else types
                    split = [0] * len(kinds)
                    for _ in range(people):
                        split[rng.choices(range(len(kinds)), weights=[k[3] for k in kinds])[0]] += 1
                    for (cls, ltype, place, _), booked in zip(kinds, split):
                        cap = max(2, booked + rng.choice([0, 1, 1, 2, 3]))
                        if key == (saturday.isoformat(), "AM") and cls == types[0][0] and booked >= 2:
                            cap = booked - 1  # planted overbooking
                        full = booked >= cap
                        offering(d, clock, ampm, cls, ltype, place, "Ski & Snowboard", cap, booked,
                                 waitlisted=rng.choice([1, 2]) if full and rng.random() < 0.5 else 0,
                                 cancelled=1 if booked and rng.random() < 0.15 else 0)
                    # The draws are made; now the sheet's later lessons (each offering kind by its lessons).
                    for made, kind in zip(rows[len(rows) - len(kinds):], SKI_OFFERING_KINDS):
                        booked, cap = made["total_spots_available_c"] - made["spots_remaining"], \
                            made["total_spots_available_c"]
                        if d.isoformat() in sheet_days:  # W3's day: the lessons planted since, booked and spots
                            more = ski_sample.planted.get((d.isoformat(), ampm, kind), 0)
                            _size(made, booked + more, cap + more)
                        elif d.isoformat() in ski_sample.days:  # a day only the longer sheet has: sized from it
                            booked = ski_sample.people.get((d.isoformat(), ampm, kind), 0)
                            _size(made, booked, max(2, booked + 1))
                            made.update(waitlisted_c=0, cancelled_c=0)
                if d.weekday() == 5:
                    offering(d, "09:00:00.000Z", "AM", "Sample Snow Social Club", "Non-Equipment",
                             "Park City Mountain Village", "Ski & Snowboard", 10, rng.randint(2, 6))
                if d.weekday() in (1, 3, 5):
                    offering(d, "09:00:00.000Z", "AM", "Sample Alpine Team Training", "Non-Equipment",
                             "Park City Mountain Village", "Competition", 12, rng.randint(4, 10), minutes=420)
                if d.weekday() == 2:
                    offering(d, "09:00:00.000Z", "AM", "CXL Sample Alpine Team Clinic", "Non-Equipment",
                             "Park City Mountain Village", "Competition", 12, 0, minutes=420)
            d += timedelta(days=1)
        _plant_waitlists(rows, self.anchor + timedelta(days=7), types[0][0])
        # Camps and Rec classes sold in Salesforce, on their own random numbers so the ski offerings
        # above stay the same: one camp with room to sell, one full with a waitlist, a quiet class.
        crng = random.Random(C.SAMPLE_SEED + 13)
        for offset in range(14, 17):
            offering(self.anchor + timedelta(days=offset), "09:00:00.000Z", "AM", "Sample Winter Break Camp",
                     "Non-Equipment", C.ORG_NAME, "Camps", 12, crng.randint(3, 5), minutes=360)
        for offset in range(21, 24):
            offering(self.anchor + timedelta(days=offset), "09:00:00.000Z", "AM", "Sample Teen Ski Camp",
                     "Non-Equipment", "Park City Mountain Village", "Camps", 8, 8, minutes=360,
                     waitlisted=crng.choice([1, 2]))
        for offset in range(2, C.REFRESH_DAYS_AHEAD, 7):
            offering(self.anchor + timedelta(days=offset), "17:30:00.000Z", "PM", "Sample Climbing Night",
                     "Non-Equipment", C.ORG_NAME, "Recreation", 10, crng.randint(1, 4), minutes=90)
        # Recreation's Winter Session 1 classes, sold in Salesforce and staffed on the Adventure
        # Schedule (reconcile.py compares the two). Planted: the first session after the anchor day
        # is on the calendar with no offering, and a Pickleball class two days after the anchor has
        # sign-ups but nothing on the calendar.
        srng = random.Random(C.SAMPLE_SEED + 17)
        skipped = False
        for r in sorted(self.rows, key=lambda x: x["start"]):
            m = re.match(r"^([A-Z]+) - Winter Session 1$", r["subject"])
            if r["calendar"] != "adventureschedule" or not m or r["all_day"]:
                continue
            prog = C.PROGRAMS[m.group(1)]
            start = datetime.fromisoformat(r["start"]) + timedelta(minutes=prog["before"])
            end = datetime.fromisoformat(r["end"]) - timedelta(minutes=prog["after"])
            if not skipped and start.date() > self.anchor:
                skipped = True
                continue
            offering(start.date().isoformat(), f"{start:%H:%M}:00.000Z", "AM" if start.hour < 12 else "PM",
                     f"{prog['name']} - Winter Session 1", "Non-Equipment", C.ORG_NAME, "Recreation", 8,
                     srng.randint(3, 8), minutes=int((end - start).total_seconds() // 60))
        extra_day = self.anchor + timedelta(days=2)
        offering(extra_day.isoformat(), "10:30:00.000Z", "AM", "Pickleball - Winter Session 1", "Non-Equipment",
                 C.ORG_NAME, "Recreation", 8, 4, minutes=75)
        # Added after every other (no random numbers): Community classes and the Competition race team's training in
        # both template weeks, each with a booked count worked out from its day. No name holds a program's name.
        self.more_offerings = []
        more = [("Sample Adaptive Yoga", (1, 3), "17:30", 60, 12, 6, 11, C.ORG_NAME, "Community"),
                ("Sample Family Winter Morning", (5,), "10:00", 120, 16, 9, 15, C.ORG_NAME, "Community"),
                ("Sample XC Race Team Training", (0, 2), "15:30", 120, 10, 5, 9, "Round Valley", "Competition")]
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            for name, days, clock, minutes, cap, low, high, place, program in more:
                if day.weekday() in days:
                    booked = min(high, max(low, cap - 1 - day.day % (cap // 2)))
                    offering(day.isoformat(), f"{clock}:00.000Z", "AM" if clock < "12" else "PM", name,
                             "Non-Equipment", place, program, cap, booked, minutes=minutes)
                    self.more_offerings.append(rows[-1]["id"])
        return pd.DataFrame(rows, columns=metabase.PORTAL_COLUMNS)

    def lodge(self) -> pd.DataFrame:
        rows = []
        for i, (room, s, e, status, kind, guests) in enumerate([
            ("Room 101 - 2 Twin", 2, 5, "Confirmed", "Program", 2),
            ("Room 102 - 2 Twin (Roll-in)", 2, 5, "Confirmed", "Program", 2),
            ("Room 103 - Queen", 2, 5, "Confirmed", "Program", 1),
            ("Room 104 - 2 Twin (Roll-in)", 16, 19, "Hold", "Program", 2),
            ("Room 201 - 2 Twin", -5, 40, "Confirmed", "Resident", 1),
            ("Room 202 - Queen", 6, 9, "Hold", "Non-Program", 2),
            ("Room 202 - Queen", 8, 10, "Confirmed", "Non-Program", 1),   # planted overlap
            ("Room 105 - 2 Twin", 20, 23, "Confirmed", "Program", 2),
            # Planted: two more rooms for the first overnight group, so five rooms turn the day it leaves.
            ("Room 203 - Queen", 2, 5, "Confirmed", "Program", 2),
            ("Room 204 - 2 Twin", 2, 5, "Confirmed", "Program", 2),
            # Planted: a full house the night before it leaves (Non-Program, so the Big Picture's plan still matches
            # GoMeddo), so 26 rooms turn that day: more than housekeeping's 25 before check-in (lodge_turnover).
            *[(f"Room {n} - Queen", 4, 5, "Confirmed", "Non-Program", 2)
              for n in (*range(106, 111), *range(205, 211), *range(301, 311))],
            # Last (so every earlier stay keeps its name): stays most nights, and the week-B group's rooms.
            *MORE_STAYS,
        ]):
            rows.append({
                "name": f"R-S{i + 1:05d}", "b_25_start_date_c": f"{self.anchor + timedelta(days=s)}T00:00:00Z",
                "b_25_end_date_c": f"{self.anchor + timedelta(days=e)}T00:00:00Z", "reservation_type": "Lodge Room",
                "reservation_status": status, "resource_name": f"{room} (Lodge, National Ability Center)",
                "number_of_rooms": 1, "number_of_guests_c": guests, "type_c": kind,
                "last_modified_date": f"{self.anchor - timedelta(days=3)}T12:00:00Z",
            })
        self.more_stays = [r["name"] for r in rows[len(rows) - len(MORE_STAYS):]]
        return pd.DataFrame(rows, columns=metabase.LODGE_COLUMNS)

    def group_estimates(self) -> pd.DataFrame:
        rows = []
        products = [("Climbing - Indoor: 05-10", "Climbing - Indoor", "REC"), ("Archery: 11-15", "Archery", "REC"),
                    ("Snowshoe - Round Valley: 11-15", "Snowshoeing", "REC"), ("Team Building: 05-20", "Team Building", "REC"),
                    ("Equine Assisted Partnership - Group (90 Min)", "Equine Assisted Learning", "EQ"),
                    ("Adaptive Ski Group Lesson", "Ski & Snowboard", "SKISNB")]
        for i in range(24):
            day = self.anchor + timedelta(days=self.rng.randint(0, C.REFRESH_DAYS_AHEAD))
            product, program, bucket = self.rng.choice(products)
            stage = self.rng.choice(["Confirmed", "Deposit Due", "Deposit Due", "Proposal", "Cancelled Pre-Signing"])
            people = self.rng.choice([6, 8, 10, 12, 13])
            rows.append({
                "id": f"00ksample{i:05d}", "service_date": f"{day}T00:00:00Z", "group_name": self.rng.choice(GROUPS),
                "opp_stage": stage, "opp_type": self.rng.choice(["Group", "Military", "VA-Grant"]),
                "product_name": product, "product_program_c": program, "program_bucket": bucket,
                "exp_people": people, "experiences": people, "opp_days": 1,
                "last_modified_date": f"{self.anchor - timedelta(days=self.rng.randint(1, 30))}T12:00:00Z",
            })
        return pd.DataFrame(rows, columns=metabase.GROUP_COLUMNS)

    def big_picture(self, estimates: pd.DataFrame) -> pd.DataFrame:
        """The Big Picture plan, cleaned as the importer writes it: groups, days, people, lodge rooms.

        Planted for "plan vs reserved": the first overnight group matches GoMeddo (five rooms), the second
        needs three more rooms than GoMeddo holds, a third isn't booked anywhere yet, a day group is
        booked on the calendar, and another's head count differs from its Salesforce estimate."""
        a = self.anchor
        rows = [(a + timedelta(days=2), a + timedelta(days=5), OVERNIGHT[0], 10, 5, "Groups"),
                (a + timedelta(days=16), a + timedelta(days=19), OVERNIGHT[1], 8, 4, "Groups"),
                (a + timedelta(days=26), a + timedelta(days=28), OVERNIGHT[2], 14, 3, "Groups"),
                (a + timedelta(days=2), a + timedelta(days=2), "Sample Scout Troop", 8, None, "Day groups")]
        est = estimates[~estimates["opp_stage"].str.startswith("Cancelled")].copy()
        est["day"] = pd.to_datetime(est["service_date"]).dt.date
        est = est[est["day"] >= a + timedelta(days=5)].sort_values("day")
        if not est.empty:
            e = est.iloc[0]
            rows.append((e["day"], e["day"], e["group_name"], int(e["exp_people"]) + 4, None, "Day groups"))
        # The second template week's overnight group, after the rows above (so each keeps its row): it matches.
        rows.append((a + timedelta(days=10), a + timedelta(days=13), WEEK_B_GROUP, 12, 6, "Groups"))
        out = [{"first_day": f.isoformat(), "last_day": l.isoformat(), "group": g,
                "kind": "overnight" if l > f or rooms else "day", "people": str(n), "lodge_rooms": str(rooms or ""),
                "sheet": sheet, "row": i + 2} for i, (f, l, g, n, rooms, sheet) in enumerate(rows)]
        return pd.DataFrame(out, columns=bigpicture.COLUMNS)

    def group_history(self) -> pd.DataFrame:
        """Past group bookings over two years, for the Sales page's leads. Every group is invented.

        Most of GROUPS come back (some are booked again in group_estimates); the PAST_ONLY groups
        aren't booked now, and the first three came around this time last year: the top leads."""
        rng = random.Random(C.SAMPLE_SEED + 17)
        products = [("Climbing - Indoor", "REC"), ("Archery", "REC"), ("Snowshoeing", "REC"),
                    ("Team Building", "REC"), ("Equine Assisted Learning", "EQ"), ("Ski & Snowboard", "SKISNB"),
                    ("Paddle Sports", "ADV"), ("Challenge Course", "ADV")]
        rows = []

        def visit(group, day, product=None, people=None, stage="Final Payment Received"):
            program, bucket = product or rng.choice(products)
            rows.append({"service_date": f"{day}T00:00:00Z", "group_name": group, "opp_stage": stage,
                         "opp_type": rng.choice(["Group", "Military", "VA-Grant"]), "product_program_c": program,
                         "program_bucket": bucket, "exp_people": people or rng.choice([6, 8, 10, 12, 15]),
                         "opp_days": 1})

        for group in GROUPS + PAST_ONLY:
            favorite = rng.choice(products)
            for _ in range(rng.randint(1, 4)):
                visit(group, self.anchor - timedelta(days=rng.randint(20, 700)),
                      favorite if rng.random() < 0.7 else None)
        for i, group in enumerate(PAST_ONLY[:3]):  # same season last year
            visit(group, self.anchor - timedelta(days=365 - 5 - 9 * i), people=10 + 2 * i)
        visit(PAST_ONLY[3], self.anchor - timedelta(days=200), stage="Cancelled Pre-Signing")
        rows.sort(key=lambda r: r["service_date"])
        for i, r in enumerate(rows):
            r["id"] = f"a0Hhist{i:05d}"
        return pd.DataFrame(rows, columns=metabase.GROUP_HISTORY_COLUMNS)

    def staff_overrides(self) -> pd.DataFrame:
        rows = []
        for p in self.everyone:
            max_h = 41 if p.role not in ("manager",) else ""
            if p.role == "program specialist":
                max_h = 40
            if p.role == "intern":
                max_h = 29
            rows.append({"staff_id": "", "email": p.email, "name": p.name, "role": p.role,
                         "department": p.dept, "hourly": str(p.role != "manager").lower(),
                         "max_weekly_hours": max_h})
        return pd.DataFrame(rows)

    # ----- ski & snowboard: the sheet (the Excel import's cleaned rows) and what is planted with it ------
    def ski_schedule(self) -> pd.DataFrame:
        """Two weeks of the ski sheet (skischema.SHEET_COLUMNS): shifts, lessons (initials only), teams, trainings,
        time off, flex and on-call instructors, request notes and team roster counts. See ski_sample."""
        return self.ski_sample().rows

    def ski_sample(self) -> SkiSample:
        """The ski sheet's two template weeks, Salesforce's ski bookings for its lessons, the check-offs and lesson
        coverage, made once (_SkiPlanter has what is planted, and where).

        W3's plants stay: one lesson with no instructor each weekend half day, one cancelled lesson, one lesson
        two people share, and one instructor listed on two lessons at once (a conflict)."""
        if self._ski is None:
            self._ski = _SkiPlanter(self).make()
        return self._ski

    # ----- equestrian session sheet (the Excel import's cleaned rows) -------
    def ski_volunteers(self) -> pd.DataFrame:
        """Ski volunteer shifts as counts: front of house two weeks out, back of house for the window.
        Planted: the first Saturday's afternoon fitting shift is short two people."""
        rng = random.Random(C.SAMPLE_SEED + 19)
        rows = []
        foh = [("Check-in desk", 2), ("Equipment fitting", 3), ("Lift assist", 2)]
        boh = [("Equipment tuning", 2), ("Lodge set-up", 1)]
        d = self.start
        while d <= self.end:
            if C.SKI_SEASON[0] <= d <= C.SKI_SEASON[1] and d != date(2026, 12, 25):
                weekend = d.weekday() >= 5
                if self.anchor <= d < self.anchor + timedelta(days=14):
                    for shift in ("AM", "PM"):
                        for role, n in foh:
                            need = n + (1 if weekend else 0)
                            filled = max(0, need - rng.choice([0, 0, 0, 1]))
                            if weekend and shift == "PM" and role == "Equipment fitting" and d.weekday() == 5 \
                                    and d < self.anchor + timedelta(days=7):
                                filled = need - 2
                            rows.append({"date": d.isoformat(), "area": "front of house", "shift": shift, "role": role,
                                         "needed": need, "filled": filled})
                if d.weekday() in (0, 3):
                    for role, n in boh:
                        rows.append({"date": d.isoformat(), "area": "back of house", "shift": "Day", "role": role,
                                     "needed": n, "filled": max(0, n - rng.choice([0, 0, 1]))})
            d += timedelta(days=1)
        return pd.DataFrame(rows, columns=["date", "area", "shift", "role", "needed", "filled"])

    def ski_ce(self) -> pd.DataFrame:
        """Continuing-education trainings for ski instructors and volunteers: counts only."""
        rng = random.Random(C.SAMPLE_SEED + 23)
        titles = [("Teaching Progressions Clinic", "17:30", "19:30", 16), ("Sit-ski Refresher", "08:00", "09:00", 10),
                  ("Lift Evacuation Practice", "15:30", "16:30", 20), ("New Volunteer Orientation", "18:00", "20:00", 24)]
        rows = []
        for i, offset in enumerate(range(-4, 30, 5)):
            title, start, end, cap = titles[i % len(titles)]
            d = self.anchor + timedelta(days=offset)
            rows.append({"date": d.isoformat(), "start": start, "end": end, "title": title, "capacity": cap,
                         "signed_up": min(cap, rng.randint(cap // 3, cap))})
        return pd.DataFrame(rows, columns=["date", "start", "end", "title", "capacity", "signed_up"])

    def equestrian_schedule(self) -> pd.DataFrame:
        """Two weeks of the Equestrian session sheet: private and group riding lessons with horses and
        volunteer roles (counts only), the manager on duty, and three groups to compare with Outlook:
        the EAL group also on the NAC Equestrian calendar (the sheet starts it 15 minutes later), a group
        only on the sheet, and an Outlook visit missing from the sheet (added in
        _equestrian_calendar).

        Planted for the Equestrian page: a private with volunteers asked for but no rider yet, a lesson
        whose rider has no horse yet, and a group whose volunteer time doesn't cover it. Most lessons have their
        volunteers: short are one private on days 1, 3, 5, 9 and 11, the Wednesday and Friday group lessons, the EAL
        group and the Recovery Center group. Lessons sit
        after the EAL block, Tuesday to Friday for the Equestrian team (Saturdays are a third
        instructor's), so the team keeps two days off and no rule flags anything new.
        """
        rng = random.Random(C.SAMPLE_SEED + 11)
        team = [p.first for p in self.equestrian]
        third = "Juno"  # on the sheet only, not in Outlook: shows as a first name
        letters = "ABCDEFGHJKLMNPRSTW"
        rows = []

        def hm(t: time) -> str:
            return t.strftime("%H:%M")

        def row(day, start, end, kind, title, *, group="", teach=(), horses=(), riders="", roles=(), filled=0,
                vol=None, status="confirmed"):
            # Volunteers come 15 minutes early and stay 10 minutes after, unless the line says otherwise.
            vs, ve = vol or ((datetime.combine(day, start) - timedelta(minutes=15)).time(),
                             (datetime.combine(day, end) + timedelta(minutes=10)).time())
            rows.append({"date": day.isoformat(), "start": hm(start), "end": hm(end), "kind": kind, "title": title,
                         "group_name": group, "instructors": "; ".join(teach), "horses": "; ".join(horses),
                         "riders": riders, "volunteer_roles": "; ".join(roles),
                         "volunteers_filled": filled if roles else "",
                         "volunteer_start": hm(vs) if roles else "", "volunteer_end": hm(ve) if roles else "",
                         "status": status, "sheet": f"Week of {day - timedelta(days=day.weekday()):%b %d}",
                         "row": len(rows) + 2})

        def rider() -> str:
            return f"{rng.choice(letters)}.{rng.choice(letters)}."

        copy = next((r for r in self.rows if r["calendar"] == "equestrian" and r["subject"].startswith("EAL - ")), None)
        copy_day = date.fromisoformat(copy["start"][:10]) if copy else None
        stable = list(SAMPLE_HORSES)
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            wd = day.weekday()
            if wd not in (1, 2, 3, 4, 5) or day in (date(2026, 12, 25), date(2027, 1, 1)):
                continue
            teachers = [third] if wd == 5 else team
            if wd in (1, 2, 3):
                rows.append({**{c: "" for c in equestrian.SNAPSHOT_COLUMNS}, "date": day.isoformat(), "kind": "mod",
                             "title": f"MOD: {team[wd % 2]}", "instructors": team[wd % 2], "status": "confirmed",
                             "sheet": f"Week of {day - timedelta(days=wd):%b %d}", "row": len(rows) + 2})
            horses = stable[offset % 3:] + stable[:offset % 3]
            # Privates at 3, 4 and (Saturdays) 11; a group lesson at 5.
            slots = [(time(15, 0), time(15, 50)), (time(16, 0), time(16, 50))]
            if wd == 5:
                slots = [(time(10, 0), time(10, 50)), (time(11, 0), time(11, 50))]
            for i, (s, e) in enumerate(slots):
                for j, who in enumerate(teachers):
                    n = i * len(teachers) + j
                    open_spot = offset == 2 and n == 0
                    no_horse = offset == 3 and n == 1
                    roles = ["Leader"] + (["Sidewalker"] if n % 2 else [])
                    # Most have their volunteers; one a day is a volunteer short on days 1, 3, 5, 9 and 11.
                    filled = len(roles) - 1 if n % 2 and n == offset % 4 else len(roles)
                    title = "Private lesson · open" if open_spot else f"Private lesson · {rider()}"
                    row(day, s, e, "private", title, teach=[who], horses=[] if open_spot or no_horse else [horses[n]],
                        riders=0 if open_spot else 1, roles=roles, filled=filled)
            if wd != 5:
                n = rng.choice((2, 3))
                row(day, time(17, 0), time(18, 20), "group lesson", f"Group lesson · {n} riders", teach=[team[wd % 2]],
                    horses=horses[4:4 + n], riders=n, roles=["Leader"] * n + ["Sidewalker"],
                    filled=n - 1 if wd in (2, 4) else n + 1)  # short on Wednesdays and Fridays
            if offset == 8:
                # Planted: a busy 5 PM. A second group lesson and a private booked with nobody to teach it:
                # more horses than the indoor arena holds, and more lessons than instructors.
                row(day, time(17, 0), time(18, 20), "group lesson", "Group lesson · 3 riders",
                    teach=[team[(wd + 1) % 2]], horses=horses[1:4], riders=3, roles=["Leader"] * 3, filled=3)
                row(day, time(17, 0), time(17, 50), "private", f"Private lesson · {rider()}", horses=[horses[7]],
                    riders=1, roles=["Leader"], filled=1)
            if day == copy_day:
                # The same EAL group Outlook has, starting 15 minutes later on the sheet.
                grp = copy["subject"].split(" - ", 1)[1]
                row(day, time(13, 15), C.EAL_BLOCKS[0]["end"], "eal", f"EAL · {grp}", group=grp,
                    teach=team, roles=["EAL assist", "EAL assist"], filled=1)
            if wd == 4 and offset < 7:
                row(day, time(10, 30), time(12, 0), "group", "Sample Recovery Center", group="Sample Recovery Center",
                    teach=team, horses=horses[:3], roles=["Leader"] * 3 + ["Sidewalker"] * 3, filled=2,
                    vol=(time(8, 45), time(10, 15)))
        return pd.DataFrame(rows, columns=equestrian.SNAPSHOT_COLUMNS)

    # ----- school district standing schedule ------------------------------
    def school_district(self) -> pd.DataFrame:
        """Weekly school visits (Tue elementary, Wed middle, Thu high) up to the winter break."""
        rows = []
        visits = {
            1: [("10:30am", "11:45am", "Maple Elementary (sample)", "Elementary", "IC/TB"),
                ("12:15pm", "1:30pm", "Juniper Elementary (sample)", "Elementary", "SSH")],
            2: [("10:30am", "11:45am", "Ridge Middle (sample)", "Middle", "NS/SSH"),
                ("12:15pm", "1:15pm", "Ridge Middle (sample)", "Middle", "TB")],
            3: [("10:30am", "11:45am", "Valley High (sample)", "High", "IC/TB"),
                ("12:00pm", "12:45pm", "Valley High (sample)", "High", "EQ")],
        }
        d = self.anchor
        while d <= min(self.end, date(d.year, 12, 18)):
            for start, end, place, level, programs in visits.get(d.weekday(), []):
                cancelled = d == self.anchor + timedelta(days=2) and programs == "NS/SSH"
                rows.append({"date": d.isoformat(), "start": start, "end": end, "school": place, "level": level,
                             "programs": programs, "status": "cancelled" if cancelled else "confirmed",
                             "rooms": "", "note": "Cancelled this date; make-up next week" if cancelled else ""})
            d += timedelta(days=1)
        closure = self.anchor + timedelta(days=9)
        rows.append({"date": closure.isoformat(), "start": "", "end": "", "school": "", "level": "", "programs": "",
                     "status": "confirmed", "rooms": "Multi-Purpose Room 2; Multi-Purpose Room 3",
                     "note": "TBD: staging for an event (sample)"})
        return pd.DataFrame(rows, columns=school.COLUMNS)

# ---------------------------------------------------------------------------
# The ski sheet and what is planted with it (Wave 4)
# ---------------------------------------------------------------------------
@dataclass
class SkiSample:
    """The ski sheet and what is planted with it (Generator.ski_sample)."""
    rows: pd.DataFrame       # the ski sheet's rows (skischema.SHEET_COLUMNS)
    bookings: pd.DataFrame   # Salesforce's ski bookings (skischema.BOOKING_COLUMNS; the writer makes record_id the Id)
    checkoffs: pd.DataFrame  # skischema.CHECKOFF_COLUMNS
    coverage: pd.DataFrame   # skischema.COVERAGE_COLUMNS
    days: frozenset          # every day the sheet has (ISO dates)
    w3_days: frozenset       # the days W3's sheet had: the offerings' random numbers are drawn from their lessons
    w3_people: dict          # (date, half) -> people on W3's own lessons those days
    planted: dict            # (date, half, offering kind) -> people on the lessons planted since, on W3's days
    people: dict             # (date, half, offering kind) -> people on every lesson that half day (SKI_OFFERING_KINDS)


_SKI = {first: f"{first} {last}" for first, last in zip(SKI_FIRST, SKI_LAST)}
BLUEBIRD, FLURRY = SKI_FLEX


def _who(title: str) -> list[str]:
    """'Ski lesson · K.M. & T.R.' -> ['K.M.', 'T.R.']: the initials a lesson's title names."""
    who = title.split(" · ", 1)[1] if " · " in title else ""
    return [p.strip() for p in who.split(" & ") if p.strip()]


class _SkiPlanter:
    """W3's ski sheet, now fourteen days (W3's own random numbers, so each lesson it had keeps its instructor,
    initials and id), then the Wave 4 plants in both template weeks on the same weekday and half day, by rule (no
    random numbers), and the Salesforce bookings, check-offs and lesson coverage that go with them.

    Every lesson has a start, a section (Equipment, Session, Priority Booking or Single, each group with its start,
    SKI_STARTS), a lesson type, a generic discipline (one, slider, left unmapped on purpose), initials and a
    participant key; resorts are home, DV, CY and PCM; a few cells held a HandsOn Connect number (hoc "1", never the
    number). Each week, by day (A's and B's instructors):
    - Mon: a Session lesson; a lesson Bluebird teaches with no shift (off that day's grid, AUD-09); two lessons
      short only of volunteers (yellow); a booking in the other half day (AUD-05); a booking with no row (AUD-01);
      Glen approved for a sub while the sheet still has him.
    - Tue: a CY and a DV lesson with an instructor (the snapshots swap them: AUD-12 for the DV one); three lessons
      with no instructor, one at DV ("AM 2, PM 1 · DV 1", AUD-10); two rows below the grid under a cancelled
      heading (one with no instructor), both cancelled in Salesforce too (nothing to fix); Bluebird on call; a
      booking that starts at another time (AUD-05).
    - Wed: SKI_SEED's call-out (Banks's morning snowboard lesson), with someone on the grid free then at home, one
      teaching at CY that afternoon and Flurry on the call list; the supervisor has another department's booking
      (sample_data's gear check); a row whose booking is cancelled and a row with no booking (AUD-02); a row with
      two bookings ("Possible match: check.").
    - Thu: one instructor at DV in the morning and CY in the afternoon (SKI-PREF-02; the DV lesson is past the 48
      hours); two lessons with no instructor, one at CY, one booked this morning (a new booking in What changed);
      the same initials on the sheet and in Salesforce under two keys ("Possible match: check."); Flurry flexing
      with a lesson; a pale-pink row whose booking is Waitlist Registered (AUD-03); a booking at DV with no row
      (AUD-01, for ?cover=); Haven approved for time off with no sub while teaching (AUD-09).
    - Fri: a DV lesson Salesforce has at CY (AUD-06); SKI_SEED's lessons with no instructor (published and draft);
      a group with no participants in Salesforce (AUD-11; K.M. & T.R. have theirs); a declined offer still on the
      grid (AUD-04); a pink row still Waitlist Scheduled (nothing); a booking whose row is below the grid (AUD-01).
    - Sat and Sun: Fern on two lessons at once (AUD-09); open and pending coverage requests; a lesson at PCM.
    - All week: one participant with 7 lessons and 4 instructors (SKI-PREF-01), one with 3 lessons and 3; Glen
      teaches the most equipment lessons, one with another discipline in Salesforce and one that isn't an
      equipment lesson there (AUD-07); Fern's mono-ski lesson (she isn't checked off for it, AUD-08); slider
      lessons (no mapping); bookings in every status skischema names, mostly Registered.
    """

    LETTERS = "ABCDEFGHJKLMNPRSTW"
    HALF = {"AM": 0, "PM": 1, "DAY": 2}

    def __init__(self, gen: Generator):
        self.gen = gen
        self.anchor = gen.anchor
        self.instructors = list(_SKI.values())
        self.rows: list[dict] = []
        self.days: dict[date, dict] = {}
        self.extra: list[dict] = []      # bookings with no lesson on the sheet
        self.coverage: list[dict] = []
        self.used: dict[int, set[str]] = {0: set(), 1: set()}  # initials taken, by template week
        self.tagged: dict[tuple[int, str], str] = {}           # (week, participant tag) -> their initials

    # -- making it -------------------------------------------------------------------------------
    def make(self) -> SkiSample:
        self._w3()
        for r in self.rows:
            if r["kind"] == "lesson":
                self.used[self._week(r["_day"])].update(_who(r["title"]))
        for week in (0, 1):
            self._w3_columns(week)
            self._plant(week)
        self._columns()
        self._keys()
        bookings = self._bookings()
        rows = sorted(self.rows, key=lambda r: (r["date"], r["below_grid"] == "1", r["_n"]))
        sheet = pd.DataFrame([{c: r.get(c, "") for c in skischema.SHEET_COLUMNS} for r in rows],
                             columns=list(skischema.SHEET_COLUMNS))
        w3_days = frozenset((self.anchor + timedelta(days=i)).isoformat() for i in range(12))
        w3_people: dict = defaultdict(int)
        planted: dict = defaultdict(int)
        people: dict = defaultdict(int)
        for r in self.rows:
            if r["kind"] != "lesson" or r["status"] == "cancelled":
                continue
            n = skisync.people_in(r["title"])
            kind = ("Equipment" if r["lesson_type"] == "Equipment" else
                    "Priority" if r["section"] == "Priority Booking" else "Single")
            people[(r["date"], r["half"], kind)] += n
            if r["date"] in w3_days:
                if r["_w3"]:
                    w3_people[(r["date"], r["half"])] += n
                else:
                    planted[(r["date"], r["half"], kind)] += n
        return SkiSample(sheet, bookings, self._checkoffs(), self._coverage(),
                         frozenset(r["date"] for r in self.rows), w3_days, dict(w3_people), dict(planted), dict(people))

    def _week(self, day: date) -> int:
        return (day - self.anchor).days // 7

    def _row(self, day: date, half: str, kind: str, title="", instructor="", vols=(),
             location=C.SKI_DEFAULT_LOCATION, status="confirmed", notes="", booked="", **extra) -> dict:
        r = {"date": day.isoformat(), "half": half, "kind": kind, "title": title, "instructor": instructor,
             "volunteers": "; ".join(vols), "location": location, "status": status, "notes": notes,
             "booked": str(booked), "_day": day, "_w3": True, "_n": len(self.rows), **extra}
        self.rows.append(r)
        return r

    # -- W3's sheet ------------------------------------------------------------------------------
    def _w3(self) -> None:
        """W3's sheet, drawn as it always was and run on to fourteen days: its two planted lessons (two people on
        one lesson, one instructor on two at once) now come in both weeks. The second week Lark helps both teams, so
        Moss has nothing booked that week (a volunteer's empty week, as My schedule's and Home's tests need)."""
        rng = random.Random(C.SAMPLE_SEED + 7)
        volunteers = [f"{f} {l}" for f, l in zip(VOL_FIRST, VOL_LAST)]
        letters = self.LETTERS
        row = self._row
        for offset in range(14):
            day = self.anchor + timedelta(days=offset)
            weekend = day.weekday() >= 5
            # Five days on, two off, staggered so every day is covered.
            working = [p for i, p in enumerate(self.instructors) if (day.weekday() + i) % 7 not in (0, 1)]
            resting = [p for p in self.instructors if p not in working]
            busy = {"AM": set(), "PM": set()}
            self.days[day] = {"working": working, "supervisor": working[0], "busy": busy}
            for p in resting[:2]:
                row(day, "AM", "off", instructor=p)
                row(day, "PM", "off", instructor=p)
            supervisor = working[0]
            for p in working:
                for half in ("AM", "PM"):
                    row(day, half, "shift", "Supervisor" if p == supervisor else "", p)
            crew = working[1:]
            if weekend:
                row(day, "DAY", "banner", "Session 1")
                row(day, "AM", "program", "Team Flyers", crew[0], [volunteers[0]], booked=8)
                # MORE_VOLUNTEERS help here (Saturday's four, Sunday's four), never drawn from `volunteers`.
                row(day, "AM", "program", "Team Flyers", crew[1], MORE_VOLUNTEERS[4 * (day.weekday() - 5):][:4],
                    booked=8)
                row(day, "PM", "program", "Howlers", crew[0], [volunteers[1 if offset < 7 else 0]], booked=6)
                busy["AM"] |= {crew[0], crew[1]}
                busy["PM"].add(crew[0])
                crew = crew[2:]
                for p in SKI_FLEX:
                    row(day, "DAY", "flex", "Flex (on call)", p, notes=ski.ON_CALL_NOTE)
            if day.weekday() == 3:
                for half in ("AM", "PM"):
                    row(day, half, "program", "New Hire Ski Training Day 1", crew[-1])
                    busy[half].add(crew[-1])
                crew = crew[:-1]
            for half in ("AM", "PM"):
                n = min(len(crew), 5 if weekend else 3)
                helpers_free = rng.sample(volunteers[2:], len(volunteers) - 2)
                picked = rng.sample(crew, n)
                for i, p in enumerate(picked):
                    initials = f"{rng.choice(letters)}.{rng.choice(letters)}."
                    kind = "Snowboard lesson" if i == 1 else "Ski lesson"
                    helpers = [helpers_free.pop()] if i % 2 == 0 and helpers_free else []
                    offsite = weekend and i == 2 and half == "PM"
                    notes = [f"At {C.SKI_RESORTS['CY']}"] if offsite else []
                    if i == 0 and half == "AM":
                        notes.append(ski.REQUESTED_NOTE)
                    if i == 1 and half == "PM" and offset % 3 == 0:
                        notes.append(ski.PREFERENCE_NOTE)
                    row(day, half, "lesson", f"{kind} · {initials}", p, helpers,
                        location="Offsite" if offsite else C.SKI_DEFAULT_LOCATION, notes="; ".join(notes),
                        _i=i, resort="CY" if offsite else "")
                    busy[half].add(p)
                if weekend:
                    row(day, half, "lesson", f"Ski lesson · {rng.choice(letters)}.{rng.choice(letters)}.",
                        notes=NOT_STAFFED, fill="no_instructor")
                free = [p for p in crew if p not in picked]
                if offset in (4, 11) and half == "PM" and free:  # two people sharing one lesson
                    row(day, half, "lesson", "Ski lesson · K.M. & T.R.", free[0], _w3=offset == 4)
                    busy[half].add(free[0])
            if offset == 2:
                row(day, "PM", "lesson", "Ski lesson · Q.Z.", crew[0], status="cancelled")
            if offset in (5, 12):  # the same instructor on two lessons at once
                row(day, "AM", "lesson", "Ski lesson · X.Y.", crew[0], _w3=offset == 5)
            if offset == 5:
                # Planted: a Recreation specialist on the ski sheet by first name only (two departments).
                row(day, "PM", "lesson", "Ski lesson · R.V.", "Rowan")

    def _w3_columns(self, week: int) -> None:
        """W3's lessons in a week get a discipline and a section: Glen's ski lessons run through the equipment ones
        (slider among them), the others' first ski lesson of the week is on a bi-ski (Fern's on a mono-ski, which
        she isn't checked off for), Isle (new) teaches two-track only; weekend lessons a priority booking took."""
        first = self.anchor + timedelta(days=7 * week)
        mine = sorted((r for r in self.rows if r["kind"] == "lesson" and r["_w3"]
                       and first <= r["_day"] < first + timedelta(days=7)),
                      key=lambda r: (r["_day"], self.HALF[r["half"]], r["_n"]))
        glen, firsts = [], {}
        for r in mine:
            if r["title"].startswith("Snowboard"):
                r["discipline"] = "snowboard"
                continue
            r["discipline"] = "two-track"
            if r["status"] == "cancelled" or len(_who(r["title"])) > 1 or "_i" not in r:
                continue
            if r["instructor"] == _SKI["Glen"]:
                glen.append(r)
            elif r["instructor"] not in (_SKI["Isle"], *firsts) and r["instructor"] in self.instructors:
                firsts[r["instructor"]] = r
        for i, r in enumerate(glen):
            r["discipline"] = SKI_EQUIPMENT[i % len(SKI_EQUIPMENT)]
        for name, r in firsts.items():
            r["discipline"] = "mono-ski" if name == _SKI["Fern"] else "bi-ski"
        for r in mine:
            r["section"] = ("Equipment" if r["discipline"] in SKI_EQUIPMENT else
                            "Priority Booking" if r["_day"].weekday() >= 5 and r.get("_i") == 0 else "Single")

    # -- the plants --------------------------------------------------------------------------------
    def _free(self, day: date, half: str, exclude=()) -> list[str]:
        """Who is on the grid that half day (a shift, not the supervisor) with no lesson or program yet."""
        info = self.days[day]
        return [p for p in info["working"] if p != info["supervisor"] and p not in info["busy"][half]
                and p not in exclude]

    def _take(self, day: date, half: str, *, exclude=(), both: bool = False) -> str:
        """The first instructor free that half day (and the other half too, with `both`), now busy then."""
        free = self._free(day, half, exclude)
        if both:
            other = self._free(day, "PM" if half == "AM" else "AM", exclude)
            free = [p for p in free if p in other]
        if not free:
            raise ValueError(f"No instructor free for a ski plant on {day} {half}.")
        self.days[day]["busy"][half].add(free[0])
        return free[0]

    def _initials(self, week: int) -> str:
        """Initials no lesson or booking that week has yet."""
        for a in self.LETTERS:
            for b in reversed(self.LETTERS):
                found = f"{a}.{b}."
                if found not in self.used[week]:
                    self.used[week].add(found)
                    return found
        raise ValueError("No initials left for the ski sample.")

    def _lesson(self, day: date, half: str, instructor: str = "", *, kind: str = "Ski lesson",
                section: str = "Single", discipline: str = "two-track", resort: str = "", fill: str = "",
                tag: str = "", initials: str = "", below: bool = False, booking: dict | None = None, **extra) -> dict:
        """A lesson planted on the sheet, as the sheet's own import writes one (a resort's in its notes, an empty
        one "NOT STAFFED" and red, one below the grid cancelled). `tag` names a participant with several lessons
        that week; `booking` what its Salesforce booking says differently."""
        week = self._week(day)
        if tag and (week, tag) not in self.tagged:
            self.tagged[(week, tag)] = self._initials(week)
        initials = initials or (self.tagged[(week, tag)] if tag else self._initials(week))
        notes = [f"At {C.SKI_RESORTS[resort]}"] if resort else []
        if not instructor and not below:
            notes.insert(0, NOT_STAFFED)
            fill = fill or "no_instructor"
        return self._row(day, half, "lesson", f"{kind} · {initials}", instructor,
                         location="Offsite" if resort else C.SKI_DEFAULT_LOCATION,
                         status="cancelled" if below else "confirmed", notes="; ".join(notes), _w3=False,
                         _tag=tag, _booking=dict(booking or {}), discipline=discipline,
                         section="" if below else section, resort=resort, fill=fill,
                         below_grid="1" if below else "", **extra)

    def _only_booking(self, day: date, half: str, status: str = "Registered", *, resort: str = "",
                      initials: str = "") -> None:
        """A booking with no lesson on the sheet."""
        self.extra.append({"date": day.isoformat(), "half": half, "start": SKI_STARTS[half]["Single"],
                           "section": "Single", "equipment": "0", "discipline": "two-track", "resort": resort,
                           "status": status, "group": "", "participants": "",
                           "initials": initials or self._initials(self._week(day)), "pkey": "", "created": "",
                           "_day": day})

    def _picked(self, day: date, half: str) -> list[dict]:
        """W3's lessons with an instructor that half day, in the order W3 picked them."""
        return sorted((r for r in self.rows if r["_day"] == day and r["half"] == half and r["kind"] == "lesson"
                       and "_i" in r), key=lambda r: r["_i"])

    def _not_glen(self, day: date, half: str) -> dict:
        return next(r for r in self._picked(day, half) if r["instructor"] != _SKI["Glen"])

    def _cover(self, name: str, day: date, half: str, *, asked: int, state: str, sub: str = "") -> None:
        """A request on the lesson coverage sheet, `asked` days ahead (never a reason)."""
        theirs = [r for r in self.rows if r["kind"] == "lesson" and r["_day"] == day and r["instructor"] == name
                  and (not half or r["half"] == half) and r.get("below_grid") != "1"]
        lesson = theirs[0] if theirs else {}
        self.coverage.append({"staff_id": staff_id_for(name), "day": day.isoformat(), "half": half,
                              "resort": lesson.get("resort", ""), "section": lesson.get("section", ""),
                              "requested_on": (day - timedelta(days=asked)).isoformat(), "state": state,
                              "sub_staff_id": staff_id_for(sub) if sub else ""})

    def _plant(self, week: int) -> None:
        mon = self.anchor + timedelta(days=7 * week)
        tue, wed, thu, fri, sat, sun = (mon + timedelta(days=i) for i in range(1, 7))
        lesson, take, only = self._lesson, self._take, self._only_booking
        isle, glen, haven, edge, fern = _SKI["Isle"], _SKI["Glen"], _SKI["Haven"], _SKI["Edge"], _SKI["Fern"]

        # Monday
        lesson(mon, "AM", take(mon, "AM"), kind="Session lesson", section="Session", fill="session", tag="P3")
        lesson(mon, "PM", take(mon, "PM"), tag="P7")
        lesson(mon, "PM", BLUEBIRD)  # no shift that day: off the day's grid
        am, pm = self._picked(mon, "AM"), self._picked(mon, "PM")
        am[1]["fill"] = pm[0]["fill"] = "needs_volunteer"  # the day is short only of volunteers
        am[0].setdefault("_booking", {})["status"] = "Make-up Registered"
        moved = [r for r in pm if r["instructor"] != glen][-1]
        moved.setdefault("_booking", {}).update(half="AM", start=SKI_STARTS["AM"]["Single"])  # another half day
        only(mon, "PM")
        only(mon, "AM", "Waitlist")
        self._cover(glen, mon, "AM", asked=15, state="approved", sub=FLURRY)

        # Tuesday
        lesson(tue, "AM", take(tue, "AM", exclude=[isle]), resort="CY")
        lesson(tue, "PM", take(tue, "PM", exclude=[isle]), resort="DV")
        lesson(tue, "AM", discipline="bi-ski", section="Equipment", resort="DV")
        lesson(tue, "AM")
        lesson(tue, "PM", discipline="VI")
        lesson(tue, "AM", self._picked(tue, "AM")[1]["instructor"], below=True, start="09:30",
               booking={"status": "Cancelled"})
        lesson(tue, "PM", below=True, booking={"status": "Cancelled"})
        lesson(tue, "PM", take(tue, "PM"), tag="P7")
        self._row(tue, "DAY", "flex", "Flex (on call)", BLUEBIRD, notes=ski.ON_CALL_NOTE, _w3=False)
        self._picked(tue, "AM")[2].setdefault("_booking", {})["start"] = "10:00"  # another start time
        self._picked(tue, "PM")[0].setdefault("_booking", {})["status"] = "Scheduled"
        only(tue, "AM", "Online Cart")
        only(tue, "PM", "Waitlist")

        # Wednesday: SKI_SEED's call-out is Banks's morning snowboard lesson
        lesson(wed, "PM", take(wed, "PM", both=True), resort="CY")  # free in the morning: a resort change
        lesson(wed, "PM", take(wed, "PM"), tag="P7")
        lesson(wed, "PM", take(wed, "PM"), tag="P3")
        pm = self._picked(wed, "PM")
        pm[0].setdefault("_booking", {})["twice"] = True        # two bookings for one lesson
        pm[1].setdefault("_booking", {})["status"] = "Cancelled"
        pm[2]["_nobooking"] = True
        self._picked(wed, "AM")[2].setdefault("_booking", {})["status"] = "Waitlist Registered"
        only(wed, "PM", "Requested")
        only(wed, "AM", "Cancelled")

        # Thursday
        both = take(thu, "AM", both=True)
        self.days[thu]["busy"]["PM"].add(both)
        lesson(thu, "AM", both, resort="DV")
        lesson(thu, "PM", both, resort="CY")
        lesson(thu, "AM", booking={"created": f"{mon.isoformat()}T04:00"})  # booked this morning
        lesson(thu, "PM", kind="Snowboard lesson", discipline="snowboard", resort="CY")
        near = lesson(thu, "AM", take(thu, "AM"), _nobooking=True)
        only(thu, "AM", initials=_who(near["title"])[0])  # the same initials under another key
        lesson(thu, "PM", take(thu, "PM"), tag="P7")
        self._row(thu, "DAY", "flex", "Flex", FLURRY, notes=ski.FLEX_NOTE, _w3=False)
        lesson(thu, "PM", FLURRY, tag="P3")
        offered = self._not_glen(thu, "PM")
        offered["fill"] = "offered"
        offered.setdefault("_booking", {})["status"] = "Waitlist Registered"
        only(thu, "PM", resort="DV")
        only(thu, "AM", "Waitlist")
        only(thu, "PM", "Waitlist/Request Cart")
        self._cover(haven, thu, "PM", asked=18, state="approved")

        # Friday: SKI_SEED's lessons with no instructor, Isle free that morning and Haven that afternoon
        lesson(fri, "AM", take(fri, "AM", exclude=[isle]), resort="DV", booking={"resort": "CY"})
        lesson(fri, "AM")
        lesson(fri, "PM", discipline="VI")
        lesson(fri, "AM", take(fri, "AM", exclude=[isle]), tag="P7")
        if isle not in self._free(fri, "PM", exclude=[haven]):
            raise ValueError(f"The ski sample's group lesson needs {isle} free on {fri}.")
        self.days[fri]["busy"]["PM"].add(isle)
        pair = f"{self._initials(week)} & {self._initials(week)}"
        lesson(fri, "PM", isle, initials=pair, booking={"group": "1", "participants": "0", "initials": ""})
        declined = self._not_glen(fri, "AM")
        declined["fill"] = "offered"
        declined.setdefault("_booking", {})["status"] = DECLINED_OFFER
        waiting = self._not_glen(fri, "PM")
        waiting["fill"] = "offered"
        waiting.setdefault("_booking", {})["status"] = "Waitlist Scheduled"
        lesson(fri, "PM", self._picked(fri, "PM")[0]["instructor"], below=True)  # booked: Salesforce still has it
        only(fri, "AM", "Requested")
        only(fri, "PM", skischema.ALTERNATIVE_STATUS)

        # Saturday and Sunday
        lesson(sat, "PM", take(sat, "PM"), tag="P7")
        self._cover(fern, sat, "AM", asked=10, state="open")
        only(sat, "AM", "Waitlist")
        only(sat, "PM", DECLINED_OFFER)
        lesson(sun, "PM", take(sun, "PM"), tag="P7", resort="PCM")
        self._cover(edge, sun, "", asked=20, state="pending", sub=BLUEBIRD)
        offered = self._not_glen(sun, "PM")
        offered["fill"] = "offered"
        offered.setdefault("_booking", {})["status"] = "Waitlist Scheduled"
        only(sun, "PM", "Requested")

        # Glen's equipment lessons: one with another discipline in Salesforce, one that isn't equipment there.
        first = mon
        eq = sorted((r for r in self.rows if r["_w3"] and r["instructor"] == glen and r["kind"] == "lesson"
                     and first <= r["_day"] < first + timedelta(days=7) and r.get("discipline") in SKI_EQUIPMENT),
                    key=lambda r: (r["_day"], self.HALF[r["half"]], r["_n"]))
        eq[1].setdefault("_booking", {})["discipline"] = "bi-ski"
        eq[-1].setdefault("_booking", {})["equipment"] = "0"

    # -- the columns, keys, bookings, check-offs and coverage ------------------------------------
    def _columns(self) -> None:
        for r in self.rows:
            day = r["_day"]
            r["tab"] = f"{day:%a} {day.isoformat()}"
            for c in ("start", "section", "lesson_type", "fill", "below_grid", "resort", "hoc", "initials", "pkey",
                      "discipline"):
                r.setdefault(c, "")
            if r["kind"] != "lesson":
                continue
            r["discipline"] = r["discipline"] or "two-track"
            if r["below_grid"] != "1":
                r["section"] = r["section"] or ("Equipment" if r["discipline"] in SKI_EQUIPMENT else "Single")
                r["start"] = r["start"] or SKI_STARTS[r["half"]][r["section"]]
            r["lesson_type"] = ("Snowboard" if r["discipline"] == "snowboard" else
                                "Equipment" if r["discipline"] in SKI_EQUIPMENT else
                                "Session" if r["section"] == "Session" else "Ski")
            r["initials"] = " & ".join(_who(r["title"]))
            if r["volunteers"] and day.weekday() in (0, 2, 4, 5):
                r["hoc"] = "1"  # the cell held a HandsOn Connect number: only that there was one

    def _keys(self) -> None:
        """Participant keys, "s-0001" on: one per participant (a participant tagged in a week keeps one; a group
        lesson joins its participants' keys, sorted, with "+"), then the bookings with no lesson."""
        n = 0

        def new() -> str:
            nonlocal n
            n += 1
            return f"s-{n:04d}"

        tags: dict[tuple[int, str], str] = {}
        for r in sorted((r for r in self.rows if r["kind"] == "lesson"),
                        key=lambda r: (r["_day"], self.HALF[r["half"]], r["_n"])):
            if r.get("_tag"):
                key = (self._week(r["_day"]), r["_tag"])
                tags.setdefault(key, new())
                r["pkey"] = tags[key]
            else:
                r["pkey"] = "+".join(sorted(new() for _ in _who(r["title"]) or [""]))
        for b in sorted(self.extra, key=lambda b: (b["date"], self.HALF[b["half"]], b["initials"])):
            b["pkey"] = new()

    def _bookings(self) -> pd.DataFrame:
        """One booking per lesson on the sheet (below the grid too, as Salesforce still has them), with what each
        plant says differently, and the bookings with no lesson; keyed "skb-0001" on in date order."""
        out = []
        for r in self.rows:
            if r["kind"] != "lesson" or r.get("_nobooking"):
                continue
            n = len(_who(r["title"]))
            b = {"date": r["date"], "half": r["half"], "start": r["start"] or SKI_STARTS[r["half"]]["Single"],
                 "section": r["section"] or "Single", "equipment": "1" if r["lesson_type"] == "Equipment" else "0",
                 "discipline": r["discipline"], "resort": r["resort"],
                 "status": "Cancelled" if r["status"] == "cancelled" and r["below_grid"] != "1" else "Registered",
                 "group": "1" if n > 1 else "", "participants": str(n) if n > 1 else "", "initials": r["initials"],
                 "pkey": r["pkey"], "created": "", "_day": r["_day"]}
            changes = dict(r.get("_booking") or {})
            twice = changes.pop("twice", False)
            b.update(changes)
            out.append(b)
            if twice:  # registered twice: "Possible match: check."
                out.append(dict(b))
        out += self.extra
        out.sort(key=lambda b: (b["date"], self.HALF[b["half"]], b["start"], b["initials"], b["pkey"]))
        for n, b in enumerate(out, 1):
            b["booking_key"] = f"skb-{n:04d}"
            if not b["created"]:
                made = b["_day"] - timedelta(days=14 + n % 22)
                b["created"] = f"{made.isoformat()}T{9 + n % 8:02d}:{(n * 7) % 60:02d}"
        return pd.DataFrame([{c: b.get(c, "") for c in skischema.BOOKING_COLUMNS} for b in out],
                            columns=list(skischema.BOOKING_COLUMNS))

    def _checkoffs(self) -> pd.DataFrame:
        """SKI_CHECKOFFS in the check-off document's labels, one row per person and check-off, and an intern on the
        Recreation team checked off for two-track."""
        people = {**SKI_CHECKOFFS, self.gen.interns[-1].name: ("two-track",)}
        rows = [{"staff_id": staff_id_for(name), "checkoff": SKI_CHECKOFF_LABELS[term],
                 "new_hire": "1" if name in SKI_NEW_HIRES else ""}
                for name, terms in people.items() for term in terms]
        return pd.DataFrame(rows, columns=list(skischema.CHECKOFF_COLUMNS))

    def _coverage(self) -> pd.DataFrame:
        """The lesson coverage sheet's requests (never a reason), each with the id the reader gives it."""
        rows = []
        for r in sorted(self.coverage, key=lambda r: (r["day"], r["half"], r["staff_id"])):
            text = "|".join(r[k] for k in ("staff_id", "day", "half", "requested_on"))
            rows.append({"request_id": "cov-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12], **r})
        return pd.DataFrame(rows, columns=list(skischema.COVERAGE_COLUMNS))


def _outlook_frame(rows: list[dict], late: int) -> pd.DataFrame:
    """The Outlook rows by start, the earlier ones sorted as they always were (so the file keeps its order), and the
    last `late` rows each put in after every row that starts no later."""
    keep = len(rows) - late
    frame = pd.DataFrame(rows[:keep], columns=outlook.SNAPSHOT_COLUMNS).sort_values("start")
    for row in rows[keep:]:
        at = int(frame["start"].searchsorted(row["start"], side="right"))
        frame = pd.concat([frame.iloc[:at], pd.DataFrame([row], columns=outlook.SNAPSHOT_COLUMNS), frame.iloc[at:]],
                          ignore_index=True)
    return frame


def generate(anchor: date | None = None, seed: int | None = None, folder=None) -> dict[str, int]:
    gen = Generator(anchor or C.SAMPLE_ANCHOR_DATE, C.SAMPLE_SEED if seed is None else seed)
    gen.build()
    folder = folder or C.SAMPLE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    outlook_df = _outlook_frame(gen.rows, gen.late)
    ski_sample = gen.ski_sample()
    files = {
        outlook.SNAPSHOT_FILE: outlook_df,
        metabase.PORTAL_FILE: gen.portal(),
        metabase.LODGE_FILE: gen.lodge(),
        metabase.GROUP_FILE: gen.group_estimates(),
        metabase.GROUP_HISTORY_FILE: gen.group_history(),
        "staff_overrides.csv": gen.staff_overrides(),
        C.SKI_SCHEDULE_FILE: ski_sample.rows,
        C.SKI_CHECKOFFS_FILE: ski_sample.checkoffs,
        C.SKI_COVERAGE_FILE: ski_sample.coverage,
        C.EQUESTRIAN_SCHEDULE_FILE: gen.equestrian_schedule(),
        C.SCHOOL_DISTRICT_FILE: gen.school_district(),
        C.SKI_VOLUNTEERS_FILE: gen.ski_volunteers(),
        C.SKI_CE_FILE: gen.ski_ce(),
    }
    files[C.BIG_PICTURE_FILE] = gen.big_picture(files[metabase.GROUP_FILE])
    for name, df in files.items():
        df.to_csv(folder / name, index=False, encoding="utf-8")
    as_of = anchor_as_of(gen.anchor)  # 7:00 AM on the anchor day, Utah's clock: "2026-12-07T07:00-07:00"
    (folder / "refreshed_at.txt").write_text(
        f"refreshed_at={as_of}\nwindow_start={gen.start}\nwindow_end={gen.end}\n", encoding="utf-8")
    counts = {name: len(df) for name, df in files.items()}
    # The same bookings as Salesforce-shaped records (sample mode reads these), plus invented GoMeddo
    # Equestrian bookings and HandsOn Connect shifts, and the ski bookings that go with the ski sheet.
    counts.update(write_fixtures(folder, folder / "salesforce", load_mapping(prefer_private=False), as_of))
    counts.update(write_ski_bookings(folder / "salesforce", ski_sample.bookings, as_of))
    # Two copies of the ski sheet and of the ski bookings, six hours apart, with changes planted in the second
    # (What changed, the 48-hour rule): every sample world makes its own the same way, from its own files.
    counts.update(sampleshift.ski_snapshots(folder, as_of))
    if folder == C.SAMPLE_DIR:
        # Roundup's own store for the sample (availability, duties, drafts), built from the files above.
        from .sample_store import write_seed
        counts.update(write_seed(folder))
        counts[rulecache_file()] = save_rule_results()
    return counts


def rulecache_file() -> str:
    from .rulecache import RESULTS_FILE
    return RESULTS_FILE


def save_rule_results() -> int:
    """The sample's rule results (roundup/rulecache.py), so a first page on the sample's own dates only reads
    them. Made from data/sample/ and its committed store seed, named outright, never left to sample mode's
    defaults: those follow today with a world tiled from the sample's two template weeks (roundup/sampleshift.py),
    and results made from it would match neither the tests nor any later week. Rerun after changing a rule, the
    rules catalog or the sample files:
    .\\.venv\\Scripts\\python.exe -m roundup.sample_data --rule-results"""
    from . import data, rulecache
    from .store import SEED_FILE, Store
    snap = data.load_snapshot("sample", folder=C.SAMPLE_DIR)
    return rulecache.save(snap, Store.open("sample", seed=C.SAMPLE_DIR / SEED_FILE), C.SAMPLE_DIR)


if __name__ == "__main__":
    if "--rule-results" in sys.argv[1:]:  # only the rule results, from the sample files as they are
        print(f"  {rulecache_file()}: {save_rule_results()} parts")
    else:
        for name, count in generate().items():
            print(f"  {name}: {count} rows")
