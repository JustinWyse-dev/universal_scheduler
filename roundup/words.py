"""Every code Roundup shows, said in words: programs, booking titles, ski resorts, vehicles, kinds of booking,
support levels and staff roles. Nobody has to know a code.

Pure: no Streamlit. It reads config at the top and readiness only inside its functions (readiness may import this
module). Each function takes a code or a row and gives words; '' only when it knows nothing better, so the caller
shows what it had. It never gives a bare code back when a name is known.

    program("AR")                    -> "Archery"
    title({"title": "AR - Morning Group", "program_code": "AR"}) -> "Archery · Morning Group"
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


def title(ev, resources=None) -> str:
    """A booking's title with its codes said in words: its program ("AR - Morning Group" -> "Archery · Morning
    Group", readiness.named_title), a vehicle trip's vehicle ("B05- Sample School pickup" -> "Bus 05 · Sample School
    pickup") and the code for its kind ("GF - Sample Veterans Retreat" -> "Group facilitator shift · Sample Veterans
    Retreat", "MOD: Dakota" -> "Manager on duty · Dakota"), and a program code leading the title of a booking with no
    program code of its own ("EAL · Sample Elementary School" on the session sheet). Only a title that starts with
    the booking's own code changes; any other title ("SOAR · J.S.", "PC ALL - Winter Club") stays exactly as it
    is, and initials are never touched. Takes a dict or a row; `resources` (the resources frame) names a vehicle by
    its own name."""
    from roundup import readiness
    raw = _text(_get(ev, "title"))
    named = readiness.named_title(ev)
    if named != raw:
        return named
    # A booking with no program code of its own whose title starts with one Roundup knows (the Equestrian session
    # sheet's "EAL · Sample Elementary School"): that program, in words.
    lead = readiness._CODE_TITLE_RE.match(raw)
    if lead and not _text(_get(ev, "program_code")) and readiness.programs_said(lead.group("code")):
        return readiness.named_title({"title": raw, "program_code": lead.group("code")})
    found = _LEAD_RE.match(raw)
    if not found:
        return raw
    code, rest = found.group("code"), found.group("rest").strip()
    etype = _text(_get(ev, "event_type"))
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
        return raw
    if name == code:
        return raw
    return f"{name} · {rest}" if rest else name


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
