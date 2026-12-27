"""One readiness status per event, the same on every page (Calendar, Home, the needs strip, the program
boards and the TV board).

The highest status wins:

1. **No instructor** (red): a lesson or program with nobody to teach it (`needs.needs_of`: the ski or
   Equestrian sheet has no instructor, the Outlook "Not Staffed" category, a Roundup duty with nobody on
   it, or fewer staff than Salesforce expects), or one whose instructors are all on time off.
2. **Needs people** (orange): volunteers still needed ("Needs 2 volunteers"), a horse short, or staff
   short because someone on it is on time off ("Needs 1 more staff").
3. **Ready** (green, quiet): only when the data proves it: an instructor is on it and nothing is missing.
4. **Staffing unknown** (neutral): the source can't tell us the staffing (a Salesforce ski offering, a
   group estimate, an Outlook program with nobody invited).

**Cancelled** events need nothing, so they are grey and struck through whatever they lack.
Events that aren't staffed programs (shifts, time off, vehicles, rooms, lodge stays, meetings) get
`applies=False`: no staffing chip at all.

Who is away: each lesson is marked with who on it is on time off as it loads (roundup/away.py: time off in
Outlook, on the ski sheet and approved in Roundup; a part day only where it overlaps), and `status_of` reads
that mark, so every page shows the same status. `status_of` and `statuses` also take an optional
`away(staff_id, day) -> bool` test (`planning.time_off` has that shape), counted as well. Only staffed
programs count anyone away. The reason is never shown, nor who: only "on time off".

Conflicts (rules.py) are separate: a badge on a card of any status.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from . import away as away_mod
from . import config as C
from . import needs as needs_mod
from . import people
from .theme import CANCELLED, KEYS, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN

ICONS = {NO_INSTRUCTOR: "✕", NEEDS: "!", READY: "✓", UNKNOWN: "?", CANCELLED: "–"}
WORDS = {NO_INSTRUCTOR: "No instructor", NEEDS: "Needs people", READY: "Ready", UNKNOWN: "Staffing unknown",
         CANCELLED: "Cancelled"}
RANK = {k: i for i, k in enumerate(KEYS)}  # problems first when sorting
# Rule ids for needs (conflicts have theirs in rules.py), with the plain words the detail panel shows.
NEED_RULES = {
    "need_instructor": "A lesson or program needs an instructor",
    "need_staff": "A program has fewer staff than it needs",
    "need_volunteers": "A lesson or program still needs volunteers",
    "need_horse": "An Equestrian lesson has more riders than horses",
    "need_publish": "A lesson's only instructor is in a Roundup draft that isn't published yet",
}
STAFFED_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")
# A lesson whose only instructor is in a Roundup draft, for the roles that see drafts (counts.draft_only): no
# instructor until the draft is published. Its own rule id, so nothing offers to find a second instructor for it.
DRAFT_RULE = "need_publish"
DRAFT_ONLY = "Its only instructor is in a Roundup draft: publish it on Assignments to put them on it."
_RESORT_AT_RE = re.compile(r"\bAt (" + "|".join(re.escape(v) for v in C.SKI_RESORTS.values()) + r")\b")
RESORT_CODES = {v: k for k, v in C.SKI_RESORTS.items()}
# Is this person away (on time off) on this day? planning.time_off(plans, staff_id, day) has this shape.
Away = Callable[[str, date], bool]


@dataclass(frozen=True)
class Status:
    key: str
    label: str           # "No instructor", "Needs 2 volunteers", "Ready", "Staffing unknown", "Cancelled"
    detail: str = ""     # why, in plain words
    rule_id: str = ""    # need_instructor, need_volunteers… ("" for ready, unknown and cancelled)
    count: int = 0       # how many are missing
    applies: bool = True  # False: not a staffed program, so no chip is shown

    @property
    def icon(self) -> str:
        return ICONS[self.key]

    @property
    def problem(self) -> bool:
        return self.key in (NO_INSTRUCTOR, NEEDS)

    @property
    def chip(self) -> str:
        """'✕ No instructor', '! Needs 2 volunteers', '✓ Ready' (icon and words: never color alone)."""
        return f"{self.icon} {self.label}" if self.applies else ""


def _roles(ev) -> list[str]:
    roles = ev.get("staff_roles")
    return list(roles) if isinstance(roles, (list, tuple)) else []


def instructors(ev, volunteer_ids=frozenset()) -> list[str]:
    """Everyone on it who isn't a volunteer (instructors, staff members and leads), in order."""
    staff = ev.get("staff") if isinstance(ev.get("staff"), (list, tuple)) else []
    roles = _roles(ev)
    return [sid for i, sid in enumerate(staff)
            if (roles[i] if i < len(roles) else "") != "volunteer" and sid not in volunteer_ids]


def has_instructor(ev, volunteer_ids=frozenset()) -> bool:
    """Someone who isn't a volunteer is on it (an instructor, staff member or lead)."""
    return bool(instructors(ev, volunteer_ids))


def _days(ev) -> list[date]:
    """The days an event covers (an all-day event's end is the next midnight, so it isn't one of them)."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    last = (end - pd.Timedelta(microseconds=1)).date() if end > start else start.date()
    return [start.date() + timedelta(days=i) for i in range(min((last - start.date()).days, 31) + 1)]


def _on_time_off(ev, people_on_it: list[str], away: Away | None) -> list[str]:
    """Who on the list is away: marked so as it loaded (away.py), or by the `away` test on any day of the event.
    Nobody, for anything but a staffed program."""
    if not people_on_it or not applies(ev):
        return []
    marked = set(away_mod.who(ev))
    days = _days(ev) if away is not None else []
    return [sid for sid in people_on_it if sid in marked or any(away(sid, d) for d in days)]


def applies(ev) -> bool:
    """Staffing matters for lessons, sessions, groups, camps, offerings and trainings, not for shifts,
    time off, vehicles, rooms, lodge stays, meetings or day banners."""
    return ev.get("event_type") in STAFFED_TYPES and not (ev.get("all_day") and ev.get("event_type") == "banner")


def status_of(ev, volunteer_ids=frozenset(), away: Away | None = None, *, drafts: bool = True) -> Status:
    """The one status for an event (a dict or a row). See the module docstring for the order.

    An event whose instructors are all on time off (its mark, away.py, or the `away` test) has no instructor,
    and one left short of the staff it needs needs more staff; both say "on time off". Unmarked and with
    away=None, nobody is away. A duty or shift with nobody on it needs staff (orange), never an instructor. A lesson
    whose only instructor is in a Roundup draft has no instructor (DRAFT_ONLY) unless `drafts` is False
    (skidays.needs_instructor asks without, to tell 'draft' from 'none')."""
    if ev.get("status") == "cancelled":
        return Status(CANCELLED, WORDS[CANCELLED], "Cancelled: it needs nothing.", applies=applies(ev))
    on_it = instructors(ev, volunteer_ids)
    gone = _on_time_off(ev, on_it, away)
    here = len(on_it) - len(gone)
    # What it needs as its source has it, with the ones on time off missing too (away.fold, as needs.needs_of).
    found = {kind: (n, detail) for kind, n, detail in
             away_mod.fold(needs_mod.needs_of(ev, time_off=False), len(gone), len(on_it),
                           away_mod.need_of(ev, len(on_it)))}
    from . import counts as counts_mod  # imports readiness' neighbours lazily; this module has a counts() of its own
    for kind in ("instructor", "staff"):
        if kind in found:
            n, detail = found[kind]
            if kind == "staff" and here:
                # Someone is teaching; it is short, not uncovered: orange, like a volunteer gap.
                return Status(NEEDS, f"Needs {n} more staff", detail, "need_staff", n)
            if kind == "staff" and counts_mod.duty_needs_staff(ev, NO_INSTRUCTOR, kind):
                # A duty or a shift with nobody on it needs staff, not an instructor: orange, as Open needs says it.
                return Status(NEEDS, f"Needs {n} staff", detail, "need_staff", n)
            return Status(NO_INSTRUCTOR, "No instructor", detail, f"need_{kind}", n)
    if drafts and here and applies(ev) and counts_mod.draft_only(ev, volunteer_ids):
        # Its only instructor is in a Roundup draft (only planners' bookings carry drafts): it still needs one until
        # the draft is published, as the ski board and Home's program lines count it ("1 with a draft").
        return Status(NO_INSTRUCTOR, "No instructor", DRAFT_ONLY, DRAFT_RULE, 1)
    if "volunteers" in found:
        n, detail = found["volunteers"]
        return Status(NEEDS, f"Needs {n} volunteer{'s' if n != 1 else ''}", detail, "need_volunteers", n)
    if "horse" in found:
        n, detail = found["horse"]
        return Status(NEEDS, f"Needs {n} horse{'s' if n != 1 else ''}", detail, "need_horse", n)
    if not applies(ev):
        return Status(UNKNOWN, "", "Staffing isn't tracked for this kind of event.", applies=False)
    if has_instructor(ev, volunteer_ids):
        return Status(READY, WORDS[READY], "An instructor is on it and nothing is missing.")
    if ev.get("source") == "portal" and ev.get("program_code") == "SKI":
        why = "Salesforce never lists ski instructors: the ski sheet says who teaches."
    elif ev.get("source") == "metabase":
        why = "A group estimate: no staff are assigned yet."
    else:
        why = "Nobody is listed on it, and the source doesn't say whether it needs someone."
    return Status(UNKNOWN, WORDS[UNKNOWN], why)


def statuses(events: pd.DataFrame, volunteer_ids=frozenset(), away: Away | None = None) -> dict[str, Status]:
    """event_id -> Status for a frame of events (`away` as in status_of)."""
    if events is None or events.empty:
        return {}
    return {ev["event_id"]: status_of(ev, volunteer_ids, away) for ev in events.to_dict("records")}


def counts(st_by_id: dict[str, Status]) -> dict[str, int]:
    out = {k: 0 for k in KEYS}
    for s in st_by_id.values():
        if s.applies:
            out[s.key] += 1
    return out


# ---------------------------------------------------------------------------
# What a card says, in the order the program managers asked for:
# time · program · status · instructor · participants · volunteers · place
# ---------------------------------------------------------------------------
def place(ev) -> str:
    """The location, with a ski resort named in words: 'Offsite · Deer Valley' (words.resort), never its code."""
    from . import words
    found = _RESORT_AT_RE.search(str(ev.get("notes") or ""))
    if found:
        return f"Offsite · {words.resort(RESORT_CODES[found.group(1)])}"
    return str(ev.get("location") or "")


# What joins a lesson's initials to its title or to each other: "Ski lesson · K.M. & T.R.", "PB - Q.M., J.S."
_JOINED = r"\s*(?:[·\-–—&,/+]|\band\b)\s*"


def _program_codes(code) -> list[str]:
    """A booking's program codes as Roundup knows them: "IC/TB" -> ["IC", "TB"], "SSH" -> ["SS"]."""
    parts = [p.strip() for p in str(code or "").split("/")]
    return [C.PROGRAM_CODE_ALIASES.get(p, p) for p in parts if p]


def program_name(code) -> str:
    """The program a code names, in words: "AR" -> "Archery", "SSH" -> "Snowshoeing", "IC/TB" -> "Indoor Climbing"
    (a code with a slash: its first part). '' for a code Roundup doesn't know."""
    codes = _program_codes(code)
    return str(C.PROGRAMS[codes[0]]["name"]) if codes and codes[0] in C.PROGRAMS else ""


def programs_said(code) -> str:
    """Every program a code names, in words: "AR" -> "Archery", "NS/SSH" -> "Nordic Skiing and Snowshoeing"; ''
    when Roundup doesn't know one of them."""
    codes = _program_codes(code)
    names = [str(C.PROGRAMS[c]["name"]) for c in codes if c in C.PROGRAMS]
    if not codes or len(names) != len(codes):
        return ""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


# A title that starts with its program code: the code (letters, or codes joined by "/"), then " - ", " – ", " · ",
# ": " or nothing else ("AR - Morning Group", "PB - Q.M.", "NS/SSH - Ridge Middle", "AR").
_CODE_TITLE_RE = re.compile(r"^(?P<code>[A-Z]{2,4}(?:/[A-Z]{2,4})*)(?:(?:\s+[-–·]\s+|:\s+)(?P<rest>\S.*)|\s*)$")


def named_title(ev) -> str:
    """The booking's title with its program code said in words, for Home's pictures: "AR - Morning Group" ->
    "Archery · Morning Group", "PB - Q.M." -> "Pickleball · Q.M.", "AR" -> "Archery"; codes joined by "/" name
    each program ("Nordic Skiing and Snowshoeing · Ridge Middle"); a title that only names its program says it once
    ("CY - Cycling" -> "Cycling"). Only a title that starts with the booking's own program code (ev['program_code'],
    an alias such as SSH for SS too) changes: one that already names its program, starts with another code ("SOAR ·
    J.S."), has no code or a code Roundup doesn't know stays exactly as it is. Initials are never touched. Takes a
    dict or a row."""
    title = str(ev.get("title") or "")
    own = _program_codes(ev.get("program_code"))
    found = _CODE_TITLE_RE.match(title.strip())
    if not own or not found or _program_codes(found.group("code")) != own:
        return title
    name = programs_said(ev.get("program_code"))
    if not name:
        return title
    rest = (found.group("rest") or "").strip()
    return f"{name} · {rest}" if rest and rest.casefold() != name.casefold() else name


def program_and_people(ev, w: dict[str, list[str]]) -> tuple[str, list[str]]:
    """The title without the lesson's initials it names ("Ski lesson" for "Ski lesson · K.M. & T.R."), and the
    participants to show after the instructor (initials, a head count): each once, so never one the title still
    names (people.named_in), such as a group in its title or initials it can't take out."""
    title = str(ev.get("title") or "")
    part = [p for p in (w.get("part") or []) if p]
    shown = []
    for p in part:
        if people._INITIALS_RE.fullmatch(p) and people.named_in(p, title):
            title = re.sub(_JOINED + re.escape(p) + r"(?![A-Za-z])", "", title, count=1).strip() or title
        if not people.named_in(p, title):
            shown.append(p)
    return title, shown


def volunteers_on(w: dict[str, list[str]]) -> list[str]:
    """The volunteers named on it (not the "2 needed" a note may ask for)."""
    return [v for v in (w.get("vol") or []) if not v.endswith("needed")]


def volunteers_needed(ev) -> int:
    """How many more volunteers the event asks for (needs.needs_of), whatever status wins: a lesson with no
    instructor, or short of staff, can be short of volunteers too. 0 once it is cancelled: it needs nothing."""
    if ev.get("status") == "cancelled":
        return 0
    return next((n for kind, n, _ in needs_mod.needs_of(ev) if kind == "volunteers"), 0)


def volunteer_counts(w: dict[str, list[str]], st: Status, ev=None) -> tuple[int, int]:
    """(volunteers on it, volunteers still needed). Give the event: its need then counts whatever status
    wins, and a volunteer who picked up one of its spots in Roundup counts as on it, once (they're never in its
    staff, and people.who leaves them off the note line that may name them too, so the names in `w` never
    include them). Without it only a status about volunteers carries the number, so a red card's need is
    missed."""
    from .planning import volunteers_added  # planning never imports this module; kept light here as in needs
    if ev is None:
        return len(volunteers_on(w)), (st.count if st.rule_id == "need_volunteers" else 0)
    return len(volunteers_on(w)) + len(volunteers_added(ev)), volunteers_needed(ev)


def volunteers_text(have: int, need: int) -> str:
    """'1 of 3 volunteers' when some are still needed, else '2 volunteers' ('' for none)."""
    if need:
        return f"{have} of {have + need} volunteer{'s' if have + need != 1 else ''}"
    return f"{have} volunteer{'s' if have != 1 else ''}" if have else ""


def volunteer_bits(w: dict[str, list[str]], st: Status, names: bool, ev=None,
                   roster: people.Roster | None = None, title: str = "") -> str:
    """'1 of 3 volunteers', '2 volunteers', or with names '2 of 3 volunteers: Sam R., Lee K.' (Day,
    Agenda and details only). Written in full: '2/3' reads like a date. `ev` as in volunteer_counts. Given the
    `roster` too, the names include anyone who picked up a spot in Roundup (by first name and initial, as
    ui.volunteering_words names them in Details): they're counted, so they're named where names are. Given the
    card's `title`, nobody it names is named again (people.named_in), though everyone is still counted."""
    listed = [people.short_name(v) for v in volunteers_on(w)]
    if names and ev is not None and roster is not None:
        from .planning import volunteers_added
        listed += [people.short_name(roster.names[sid]) for sid in volunteers_added(ev) if sid in roster.names]
    listed = [v for v in dict.fromkeys(listed) if not people.named_in(v, title)]
    text = volunteers_text(*volunteer_counts(w, st, ev))
    if text and names and listed:
        text += ": " + ", ".join(listed[:4]) + (" …" if len(listed) > 4 else "")
    return text


def _not_away(teach: list[str], ev, roster: people.Roster | None) -> list[str]:
    """The names a card lists as teaching, less the ones on time off (away.py's mark; people.who's spelling).
    Without the roster their names can't be told, so all stay."""
    if roster is None:
        return teach
    left = list(teach)
    for sid in away_mod.who(ev):
        name = people.short_name(roster.names.get(sid, sid))
        name += " (intern)" if roster.roles.get(sid) == "intern" else ""
        if name in left:
            left.remove(name)
    return left


def card_bits(ev, w: dict[str, list[str]], st: Status, *, vol_names: bool = False, when: str = "",
              teach_limit: int = 2, roster: people.Roster | None = None, named: bool = False) -> list[str]:
    """The pieces of a card, in order. `when` is the time text ('' when the calendar shows its own).
    `roster`: so the volunteers named (`vol_names`) include anyone who picked up a spot in Roundup, and an
    instructor on time off isn't listed as teaching: the card counts them instead ("1 instructor on time
    off"), never naming them or giving a reason. Nobody the title names is named again after it
    (people.named_in: "Glen Glissade OFF", never "… · Glen G."). `named`: the title with its codes said in words
    (words.title: its program, a vehicle trip's vehicle, a kind's code; Home's pictures and rows); the Calendar and
    the boards keep the booking's own title."""
    from . import words
    title, part = program_and_people({**dict(ev), "title": words.title(ev)} if named else ev, w)
    gone = len(away_mod.who(ev)) if st.applies else 0
    teach = [t for t in (w.get("teach") or []) if t]
    teach = _not_away(teach, ev, roster) if gone else teach
    shown = [t for t in teach if not people.named_in(t, title)]
    bits = [when] if when else []
    bits.append(title)
    if st.applies:
        # Nobody teaching: the red status and the empty instructor slot say it once, loudly. Someone the title
        # names is still teaching, so the whole list decides it, not only the names shown after the title.
        bits.append(f"{st.icon} NO INSTRUCTOR" if st.key == NO_INSTRUCTOR and not teach else st.chip)
    if shown:
        bits.append(", ".join(shown[:teach_limit]) + (f" +{len(shown) - teach_limit}" if len(shown) > teach_limit else ""))
    if gone:
        bits.append(away_mod.short_words(gone))
    if part:
        bits.append(", ".join(part[:3]))
    vols = volunteer_bits(w, st, vol_names, ev, roster, title=title)
    if vols:
        bits.append(vols)
    where = place(ev)
    if where:
        bits.append(where)
    return [b for b in bits if b]
