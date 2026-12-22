"""Seeded fake data shaped exactly like the real snapshot.

    .\\.venv\\Scripts\\python.exe -m roundup.sample_data
    .\\.venv\\Scripts\\python.exe -m roundup.sample_data --rule-results   (only rule_results.json)

Writes data/sample/: outlook_events.csv, portal_offerings.csv, lodge.csv,
group_estimates.csv, group_history.csv, staff_overrides.csv, ski_schedule.csv,
equestrian_schedule.csv, school_district.csv and refreshed_at.txt, with the same
columns and conventions /refresh-data produces (calendar times include staff
buffers, "Lesson Time" in notes, HOLD/REQUEST/GF/MOD subjects, vehicle and
room mailboxes as attendees), then the sample store's seed and the rule results
(rule_results.json, so the sample's first page only reads them). Every name is
invented and every group is "Sample ..."; addresses use example.org. A handful
of rule violations are planted on purpose so the Conflicts page has something
to show.
"""
from __future__ import annotations

import json
import re
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import config as C
from . import skisync
from .salesforce.mapping import load_mapping
from .salesforce.sample import write_fixtures
from .sources import bigpicture, equestrian, metabase, outlook, school, ski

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
# Invented horses for the Equestrian session sheet.
SAMPLE_HORSES = ["Biscuit", "Comet", "Pepper", "Dusty", "Clover", "Bramble", "Nugget", "Sparrow"]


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
    def portal(self, ski_rows: pd.DataFrame) -> pd.DataFrame:
        """Salesforce offerings (bookable lesson types with their sign-ups).

        Ski lesson types are sized from the ski sheet, so the two line up the way the real ones do: most
        half days match and a few are off by one. Planted: the sample's first afternoon has one more
        booked than the sheet shows and the first Saturday afternoon two more (both "to check"), one
        offering is overbooked, a few carry a cancelled booking (the offering still runs) and one
        class is renamed "CXL …" (shown as cancelled). Days past the sheet only have Salesforce.
        """
        rng = random.Random(C.SAMPLE_SEED + 11)
        lessons = ski_rows[(ski_rows["kind"] == "lesson") & (ski_rows["status"] != "cancelled")]
        on_sheet: dict[tuple[str, str], int] = defaultdict(int)
        for r in lessons.to_dict("records"):
            on_sheet[(r["date"], r["half"])] += skisync.people_in(r["title"])
        sheet_days = set(ski_rows["date"])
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
        ]):
            rows.append({
                "name": f"R-S{i + 1:05d}", "b_25_start_date_c": f"{self.anchor + timedelta(days=s)}T00:00:00Z",
                "b_25_end_date_c": f"{self.anchor + timedelta(days=e)}T00:00:00Z", "reservation_type": "Lodge Room",
                "reservation_status": status, "resource_name": f"{room} (Lodge, National Ability Center)",
                "number_of_rooms": 1, "number_of_guests_c": guests, "type_c": kind,
                "last_modified_date": f"{self.anchor - timedelta(days=3)}T12:00:00Z",
            })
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

    # ----- ski & snowboard daily schedule (the Excel import's cleaned rows) --
    def ski_schedule(self) -> pd.DataFrame:
        """Two weeks of the ski sheet: shifts, lessons (initials only), teams, trainings, time off,
        flex (on call) instructors, request notes and team roster counts.

        Planted: one lesson with no instructor each weekend day, one cancelled
        lesson, one lesson two people share, and one instructor listed on two
        lessons at once (a conflict).
        """
        rng = random.Random(C.SAMPLE_SEED + 7)
        instructors = [f"{f} {l}" for f, l in zip(SKI_FIRST, SKI_LAST)]
        volunteers = [f"{f} {l}" for f, l in zip(VOL_FIRST, VOL_LAST)]
        letters = "ABCDEFGHJKLMNPRSTW"
        rows = []

        def row(day, half, kind, title="", instructor="", vols=(), location=C.SKI_DEFAULT_LOCATION,
                status="confirmed", notes="", booked=""):
            rows.append({"date": day.isoformat(), "half": half, "kind": kind, "title": title,
                         "instructor": instructor, "volunteers": "; ".join(vols), "location": location,
                         "status": status, "notes": notes, "booked": str(booked)})

        for offset in range(12):
            day = self.anchor + timedelta(days=offset)
            weekend = day.weekday() >= 5
            # Five days on, two off, staggered so every day is covered.
            working = [p for i, p in enumerate(instructors) if (day.weekday() + i) % 7 not in (0, 1)]
            resting = [p for p in instructors if p not in working]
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
                row(day, "AM", "program", "Team Flyers", crew[1], booked=8)
                row(day, "PM", "program", "Howlers", crew[0], [volunteers[1]], booked=6)
                crew = crew[2:]
                for p in SKI_FLEX:
                    row(day, "DAY", "flex", "Flex (on call)", p, notes=ski.ON_CALL_NOTE)
            if day.weekday() == 3:
                for half in ("AM", "PM"):
                    row(day, half, "program", "New Hire Ski Training Day 1", crew[-1])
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
                        location="Offsite" if offsite else C.SKI_DEFAULT_LOCATION, notes="; ".join(notes))
                if weekend:
                    row(day, half, "lesson", f"Ski lesson · {rng.choice(letters)}.{rng.choice(letters)}.",
                        notes="NOT STAFFED: needs an instructor")
                free = [p for p in crew if p not in picked]
                if offset == 4 and half == "PM" and free:  # two people sharing one lesson
                    row(day, half, "lesson", "Ski lesson · K.M. & T.R.", free[0])
            if offset == 2:
                row(day, "PM", "lesson", "Ski lesson · Q.Z.", crew[0], status="cancelled")
            if offset == 5:  # the same instructor on two lessons at once
                row(day, "AM", "lesson", "Ski lesson · X.Y.", crew[0])
                # Planted: a Recreation specialist on the ski sheet by first name only (two departments).
                row(day, "PM", "lesson", "Ski lesson · R.V.", "Rowan")
        return pd.DataFrame(rows, columns=ski.SNAPSHOT_COLUMNS)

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
        whose rider has no horse yet, and a group whose volunteer time doesn't cover it. Lessons sit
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
                    filled = len(roles) if n % 3 == 0 else (1 if n % 3 == 1 else 0)
                    title = "Private lesson · open" if open_spot else f"Private lesson · {rider()}"
                    row(day, s, e, "private", title, teach=[who], horses=[] if open_spot or no_horse else [horses[n]],
                        riders=0 if open_spot else 1, roles=roles, filled=filled)
            if wd != 5:
                n = rng.choice((2, 3))
                row(day, time(17, 0), time(18, 20), "group lesson", f"Group lesson · {n} riders", teach=[team[wd % 2]],
                    horses=horses[4:4 + n], riders=n, roles=["Leader"] * n + ["Sidewalker"], filled=n - 1)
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

def generate(anchor: date | None = None, seed: int | None = None, folder=None) -> dict[str, int]:
    gen = Generator(anchor or C.SAMPLE_ANCHOR_DATE, C.SAMPLE_SEED if seed is None else seed)
    gen.build()
    folder = folder or C.SAMPLE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    outlook_df = pd.DataFrame(gen.rows, columns=outlook.SNAPSHOT_COLUMNS).sort_values("start")
    ski_rows = gen.ski_schedule()
    files = {
        outlook.SNAPSHOT_FILE: outlook_df,
        metabase.PORTAL_FILE: gen.portal(ski_rows),
        metabase.LODGE_FILE: gen.lodge(),
        metabase.GROUP_FILE: gen.group_estimates(),
        metabase.GROUP_HISTORY_FILE: gen.group_history(),
        "staff_overrides.csv": gen.staff_overrides(),
        C.SKI_SCHEDULE_FILE: ski_rows,
        C.EQUESTRIAN_SCHEDULE_FILE: gen.equestrian_schedule(),
        C.SCHOOL_DISTRICT_FILE: gen.school_district(),
        C.SKI_VOLUNTEERS_FILE: gen.ski_volunteers(),
        C.SKI_CE_FILE: gen.ski_ce(),
    }
    files[C.BIG_PICTURE_FILE] = gen.big_picture(files[metabase.GROUP_FILE])
    for name, df in files.items():
        df.to_csv(folder / name, index=False, encoding="utf-8")
    (folder / "refreshed_at.txt").write_text(
        f"refreshed_at={gen.anchor}T07:00-07:00\nwindow_start={gen.start}\nwindow_end={gen.end}\n", encoding="utf-8")
    counts = {name: len(df) for name, df in files.items()}
    # The same bookings as Salesforce-shaped records (sample mode reads these), plus invented GoMeddo
    # Equestrian bookings and HandsOn Connect shifts.
    counts.update(write_fixtures(folder, folder / "salesforce", load_mapping(prefer_private=False),
                                 f"{gen.anchor}T07:00-07:00"))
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
