"""Every code Roundup shows, said in words: programs, booking titles, ski resorts, vehicles, kinds of booking,
support levels and staff roles. Nobody has to know a code.

Pure: no Streamlit. It reads config at the top and readiness only inside its functions (readiness may import this
module). Each function takes a code or a row and gives words; '' only when it knows nothing better, so the caller
shows what it had. It never gives a bare code back when a name is known.

    program("AR")                    -> "Archery"
    title({"title": "AR - Morning Group", "program_code": "AR"}) -> "Archery · Morning Group"
    title({"title": "PC ALL - Winter Club"})                    -> "Winter Club" (a code it doesn't know: no_code)
    title({"title": "CLOSED - Building maintenance", "event_type": "closure"}) -> "Closed: building maintenance"
    resort("DV")                     -> "Deer Valley"
    offsite("CY")                    -> "Offsite at Canyons"
    vehicle("B05")                   -> "Bus 05"
    kind("GF shift")                 -> "Group facilitator shift"
    support("I")                     -> "Level I · mostly independent"
    role("group facilitator")        -> "Group facilitator"
"""
from __future__ import annotations

import re

import pandas as pd

from roundup import config as C


def _text(value) -> str:
    """A cell as text: '' for None or a missing value (NaN)."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):  # a list or an array: not one missing value
        pass
    return str(value).strip()


def _get(row, key: str):
    """A field of a dict or a pandas row; None when it has none."""
    try:
        return row.get(key)
    except AttributeError:
        return None


# ---------------------------------------------------------------------------
# Programs and booking titles
# ---------------------------------------------------------------------------
def program(code) -> str:
    """The program a code names, in words: "AR" -> "Archery", "SSH" -> "Snowshoeing", "NS/SSH" -> "Nordic Skiing
    and Snowshoeing". '' for a code Roundup doesn't know (readiness.programs_said, readiness.program_name)."""
    from roundup import readiness
    return readiness.programs_said(code) or readiness.program_name(code)


# A title that starts with a code of its own kind: a vehicle's id ("B05- Sample School pickup") or the code of its
# kind of booking ("GF - Sample Veterans Retreat", "MOD: Dakota"), then " - ", "- ", ": " or nothing else.
_LEAD_RE = re.compile(r"^(?P<code>[A-Z]{1,4}\d{0,3})(?:\s*[-–]\s+|:\s+|\s*$)(?P<rest>.*)$")
# The codes NAC's titles start with for a kind of booking -> that kind (event types).
_KIND_CODES = {"GF": "GF shift", "MOD": "MOD"}
# Titles that lead with a team's or a kind's own words rather than a program code (cp3a #26, #39, #56): (pattern, the
# event type it must be, or '' for any but a vehicle trip, the words it reads as, or '' when title() says it another
# way). "Comp team - Sample Para Alpine Gate Training" -> "Competition team · Sample Para Alpine Gate Training"; a
# closure reads as closure() says it ("MPR2 · Closed: floor refinishing"); "PC ALL - Winter Club" drops the code it
# doesn't know (no_code: "Winter Club").
_LEAD_WORDS = ((re.compile(r"^CLOSED\s*[-–]\s*(?P<rest>\S.*)$", re.I), "closure", ""),
               (re.compile(r"^Comp team\s*[-–]\s*(?P<rest>\S.*)$", re.I), "", "Competition team"),
               (re.compile(r"^PC ALL\s*[-–]\s*(?P<rest>\S.*)$"), "", ""))


def leads_with_words(ev) -> bool:
    """Does the title lead with a team's or a kind's own words (_LEAD_WORDS: "Comp team - ", "PC ALL - ", "CLOSED - ")
    rather than a program code? Then what follows says what it is ("Winter Club gear check"), never a group taking
    part, so Details has no Participating row repeating it (cp3a #38)."""
    raw, etype = _text(_get(ev, "title")), _text(_get(ev, "event_type"))
    return any(p.match(raw) and (etype == wanted if wanted else etype != "vehicle") for p, wanted, _ in _LEAD_WORDS)


# A title led by a code Roundup doesn't know: one to three short capital words, one of them at most three letters,
# then a dash ("PC ALL - Winter Club", "RD - MC Full Day"; the TV boards read it too, tv.no_code). "SOAR - Day 2" and
# "HOLD - Sample School" (four letters each) and "SOAR · J.S." (no dash) never match.
_CODE_LEAD = re.compile(r"^(?P<code>[A-Z][A-Z0-9]{0,3}(?:\s+[A-Z][A-Z0-9]{0,3}){0,2})\s*[-–]\s+(?P<rest>\S.*)$")
# What a code is, in NAC's own words, once the owner names it: read before a code is dropped, so
# {"PC ALL": "Park City camps"} reads "Park City camps · Winter Club". Empty until the owner says (TO CONFIRM); never
# guess what a code means.
CODE_WORDS: dict[str, str] = {}
# Short capital words that say something, so a title they lead keeps them: the codes for a kind of booking other code
# reads (_KIND_CODES: "GF - Sample Retreat" on a meeting), a time or a person still to be named ("TBD - Archery"),
# time off and working from home (sources/outlook.py's subject words), a group's own name ("VA") and a half day.
# A vehicle's id (C.VEHICLE_PATTERN), a program's or a department's code Roundup knows stay too.
NEVER_DROP = frozenset({*_KIND_CODES, "TBD", "TBA", "PTO", "OOO", "WFH", "VA", "AM", "PM"})


def _known(token: str) -> bool:
    """A word Roundup reads or a code it knows: never dropped from the front of a title."""
    return (token in NEVER_DROP or bool(re.fullmatch(C.VEHICLE_PATTERN, token)) or token in C.PROGRAMS
            or token in C.PROGRAM_CODE_ALIASES or any(d.get("tag") == token for d in C.DEPARTMENTS.values()))


def no_code(text) -> str:
    """A title without a code Roundup doesn't know leading it: "PC ALL - Winter Club" -> "Winter Club", "RD - MC Full
    Day" -> "MC Full Day" (the second code stays until the owner names it). A code the owner named in CODE_WORDS
    reads as its words ("Park City camps · Winter Club"). A title with no such code, or led by a word that says
    something (NEVER_DROP, a vehicle's id, a program's code), stays exactly as it is; initials are never touched."""
    raw = _text(text)
    found = _CODE_LEAD.match(raw)
    if not found:
        return raw
    code, rest = " ".join(found.group("code").split()), found.group("rest").strip()
    if code in CODE_WORDS:
        return f"{CODE_WORDS[code]} · {rest}"
    tokens = code.split()
    if not any(len(t) <= 3 for t in tokens) or any(_known(t) for t in tokens):
        return raw
    return rest


# A title led by a department's tag ("REC SUPPORT", the Custom Schedule's shifts; "ADV - Gear day"): that department in
# words ("Recreation · Support"). A tag that is also a program's code (SKI) is the program's, said above.
_DEPT_LEAD = re.compile(r"^(?P<tag>[A-Z]{3,4})(?:\s*[-–]\s+|\s+)(?P<rest>\S.*)$")


def _department_lead(raw: str) -> str:
    """'Recreation · Support' for 'REC SUPPORT'; '' when the title isn't led by a department's tag."""
    found = _DEPT_LEAD.match(raw)
    if not found or found.group("tag") in C.PROGRAMS:
        return ""
    name = next((d for d, v in C.DEPARTMENTS.items() if v.get("tag") == found.group("tag")), "")
    if not name:
        return ""
    rest = found.group("rest").strip()
    if rest.isupper():  # "SUPPORT" as a word, not shouted ("Support"); a short one ("TBD") stays as it is
        rest = " ".join(w if len(w) <= 3 else w.lower() for w in rest.split())
        rest = rest[:1].upper() + rest[1:]
    return f"{name} · {rest}"


def _places(rooms) -> str:
    """"MPR2", "MPR2 and MPR3", "MPR2, MPR3 and Board Room": the places a closure names, as it carries them."""
    if rooms is None or isinstance(rooms, (str, float)):
        rooms = [rooms] if isinstance(rooms, str) and rooms.strip() else []
    names = list(dict.fromkeys(_text(r) for r in rooms if _text(r)))
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def closure(ev) -> str:
    """A closure in words: the places it names, then why ("MPR2 · Closed: floor refinishing", "MPR2 and MPR3 ·
    Closed"); one that names no place, "Closed: building maintenance" (resday.closed_words), or "Closed". A closure
    that carries no rooms keeps the place its title names before the colon ("CLOSED - MPR2: floor refinishing")."""
    from roundup import resday
    title = _text(_get(ev, "title"))
    said = resday.closed_words({"title": title, "rooms": _get(ev, "rooms")})
    where = _places(_get(ev, "rooms"))
    if not where:
        named = re.match(r"^CLOSED\s*[-–]\s*(?P<place>[^:]+?)\s*:", title, re.I)
        where = named.group("place").strip() if named else ""
    return f"{where} · {said}" if where else said


def _is_closure(ev, raw: str) -> bool:
    return _text(_get(ev, "event_type")) == "closure" or bool(re.match(r"^CLOSED\s*[-–]", raw, re.I))


def title(ev, resources=None) -> str:
    """A booking's title with its codes said in words: its program ("AR - Morning Group" -> "Archery · Morning
    Group", readiness.named_title), a vehicle trip's vehicle ("B05- Sample School pickup" -> "Bus 05 · Sample School
    pickup") and the code for its kind ("GF - Sample Veterans Retreat" -> "Group facilitator shift · Sample Veterans
    Retreat", "MOD: Dakota" -> "Manager on duty · Dakota"), and a program code leading the title of a booking with no
    program code of its own ("EAL · Sample Elementary School" on the session sheet). A closure reads the places it
    names and why ("MPR2 · Closed: floor refinishing", "Closed: building maintenance"; closure). A team's own words
    read in full ("Comp team - ..." -> "Competition team · ...", _LEAD_WORDS). Last, a code it doesn't know is
    dropped ("PC ALL - Winter Club" -> "Winter Club"; no_code, CODE_WORDS), and a department's tag reads as the
    department ("REC SUPPORT" -> "Recreation · Support"). Any other title ("SOAR · J.S.", "HOLD - Sample School", "GF -
    Sample Retreat" on a meeting) stays exactly as it is, and initials are never touched. Takes a dict or a row;
    `resources` (the resources frame) names a vehicle by its own name."""
    from roundup import readiness
    raw = _text(_get(ev, "title"))
    if raw and _is_closure(ev, raw):
        return closure(ev)
    named = readiness.named_title(ev)
    if named != raw:
        return named
    # A booking with no program code of its own whose title starts with one Roundup knows (the Equestrian session
    # sheet's "EAL · Sample Elementary School"): that program, in words.
    lead = readiness._CODE_TITLE_RE.match(raw)
    if lead and not _text(_get(ev, "program_code")) and readiness.programs_said(lead.group("code")):
        return readiness.named_title({"title": raw, "program_code": lead.group("code")})
    etype = _text(_get(ev, "event_type"))
    for pattern, wanted, name in _LEAD_WORDS:
        lead_words = pattern.match(raw)
        if name and lead_words and (etype == wanted if wanted else etype != "vehicle"):
            return f"{name} · {lead_words.group('rest').strip()}"
    dept = _department_lead(raw)
    if dept:
        return dept
    found = _LEAD_RE.match(raw)
    if not found:
        return no_code(raw)
    code, rest = found.group("code"), found.group("rest").strip()
    if etype == "vehicle" and re.fullmatch(C.VEHICLE_PATTERN, code):
        name = vehicle(code, resources)
        # The trip's words may lead with the program it carries ("B05- SH Winter Session 1 transport"): that
        # program in words too ("Bus 05 · Sled Hockey · Winter Session 1 transport"). Initials stay as they are.
        carried = re.match(r"^(?P<code>[A-Z]{2,4}(?:/[A-Z]{2,4})*)\s+(?P<more>\S.*)$", rest)
        if carried and readiness.programs_said(carried.group("code")):
            rest = readiness.named_title({"title": f"{carried.group('code')} - {carried.group('more')}",
                                          "program_code": carried.group("code")})
        elif re.fullmatch(r"[A-Z]{2,4}(?:/[A-Z]{2,4})*", rest) and readiness.programs_said(rest):
            rest = readiness.programs_said(rest)  # "B05- AR": "Bus 05 · Archery"
    elif _KIND_CODES.get(code) == etype:
        name = kind(etype)
    else:
        return no_code(raw)
    if name == code:
        return raw
    return f"{name} · {rest}" if rest else name


# The ski sheet's supervisor halves ("Ski & Snowboard shift · supervisor AM/PM"), said in words.
_SUPERVISOR = re.compile(r"\bsupervisor (AM/PM|AM|PM)(?=$|\s·)")
_HALVES = {"AM/PM": "morning and afternoon", "AM": "morning", "PM": "afternoon"}


def supervisor(text) -> str:
    """The ski sheet's supervisor halves said, wherever a person's own row or To do names them: "supervisor AM/PM"
    reads "Supervisor, morning and afternoon" (My schedule, a staff member's Home, To do). Anything else stays."""
    return _SUPERVISOR.sub(lambda m: f"Supervisor, {_HALVES[m.group(1)]}", str(text))


# ---------------------------------------------------------------------------
# Ski resorts
# ---------------------------------------------------------------------------
def resort(code) -> str:
    """A ski resort's name: "DV" -> "Deer Valley", "CY" -> "Canyons", "PCM" -> "Park City Mountain" (C.SKI_RESORTS).
    '' for the home mountain (no code); a name already in words stays; an unknown code stays as it is."""
    code = _text(code)
    return C.SKI_RESORTS.get(code, code)


def offsite(code) -> str:
    """"Offsite at Deer Valley" for a lesson or a request at another resort; '' at the home mountain."""
    name = resort(code)
    return f"Offsite at {name}" if name else ""


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------
_VEHICLE_RE = re.compile(r"^(?P<kind>[A-Z]+)(?P<number>\d{1,3})$")


def vehicle(rid, resources=None) -> str:
    """A vehicle by name: the resource's own name when the resources frame has one that differs from its id
    ("Accessible van"), else its kind and number ("B05" -> "Bus 05", "TR1" -> "Trailer 1", "V03" -> "Van 03",
    C.VEHICLE_KINDS by the longest matching letters), else the id."""
    rid = _text(rid)
    if not rid:
        return ""
    if resources is not None and not getattr(resources, "empty", True) and "resource_id" in resources:
        hit = resources.loc[resources["resource_id"].astype(str) == rid]
        if not hit.empty:
            name = _text(hit.iloc[0].get("name"))
            if name and name != rid:
                return name
    found = _VEHICLE_RE.match(rid)  # all its letters, so "TR1" is a trailer and never a "T" anything
    if found and found.group("kind") in C.VEHICLE_KINDS:
        return f"{C.VEHICLE_KINDS[found.group('kind')]} {found.group('number')}"
    return rid


# ---------------------------------------------------------------------------
# Kinds of booking, support levels and roles
# ---------------------------------------------------------------------------
KINDS = {"GF shift": "Group facilitator shift", "MOD": "Manager on duty", "offering": "Bookable offering",
         "on call": "On call", "flex": "Flex instructor", "vehicle": "Vehicle booking"}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:] if text else ""


def kind(event_type) -> str:
    """A kind of booking in words: "GF shift" -> "Group facilitator shift", "MOD" -> "Manager on duty", "offering" ->
    "Bookable offering"; anything else is its own words with a capital ("day group" -> "Day group")."""
    etype = _text(event_type)
    return KINDS.get(etype) or _capital(etype)


def support(level) -> str:
    """A support level in words: "I" -> "Level I · mostly independent" (Booking's own words, views/availability.py);
    a level it doesn't know stays as it is."""
    from roundup.views.availability import _SUPPORT_HELP
    level = _text(level)
    return _SUPPORT_HELP.get(level, level)


def role(r) -> str:
    """A staff role (C.STAFF_ROLES) with a capital: "group facilitator" -> "Group facilitator"."""
    return _capital(_text(r))
