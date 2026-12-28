"""Who is on an event, at a glance: who teaches, who volunteers and who takes part.

Every page uses the same three marks, and words always sit close by (the legend, the Details
pop-up, a list's text), so nothing depends on the picture alone. Participants are never named: a
group's name, a count, or the initials the masking already left in a lesson's title.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from . import config as C

# The three marks are icons (roundup/icons.py), never emoji. In plain text (a calendar box, a chart's
# tooltip) the volunteers get a short word instead and instructors and participants need none.
MARKS = {"teach": "teach", "vol": "volunteer", "part": "group"}
WORDS = {"teach": "Teaching", "vol": "Volunteering", "part": "Participating"}
TEXT_PREFIX = {"teach": "", "vol": "Vol: ", "part": ""}
LEGEND = "teaching · volunteering · participating"
# The legend in Streamlit markdown (captions): each word after its icon.
LEGEND_MD = ":material/co_present: teaching · :material/volunteer_activism: volunteering · :material/groups: participating"

# Events with participants. Staff shifts, meetings, time off, vans and rooms have none.
PARTICIPANT_TYPES = ("individual lesson", "session", "offering", "day group", "overnight group", "camp", "GF shift")

_INITIALS_RE = re.compile(r"(?<![A-Za-z])(?:[A-Z]\.){1,3}(?![A-Za-z])")
_NEEDED_RE = re.compile(r"(\d+)\s*(?:more\s+)?(?:volunteers?|interns?|people)?\s*needed", re.I)
_COUNT_NEEDED_RE = re.compile(r"\d+ needed")  # what who() makes of a note line asking for people
_COUNTED_RE = re.compile(r"\d+ volunteers?\b")  # counted(): says what it counts, so no "Vol: " before it
_HELPERS_HEAD_RE = re.compile(r"^(?:interns?\s*/\s*volunteers?|volunteers?|interns?)$", re.I)
_HEAD_COUNT_RE = re.compile(r"(?:about )?(?P<n>\d+) (?:booked|people)")  # participants' counts
_SPLIT_RE = re.compile(r"\s*(?:,|&|\band\b|;)\s*")
# A person as short_name writes them ("Glen G."), with the " (intern)" who() may put after it.
_SHORT_NAME_RE = re.compile(r"(?P<first>[^\W\d_][\w'’.-]*)\s+(?P<initial>[^\W\d_])\.(?:\s+\(intern\))?")


@dataclass
class Roster:
    """What the staff list says about each person: their name and their role."""
    names: dict[str, str] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)
    intern_first_names: set[str] = field(default_factory=set)

    @classmethod
    def from_staff(cls, staff: pd.DataFrame) -> "Roster":
        if staff is None or staff.empty:
            return cls()
        names = dict(zip(staff["staff_id"], staff["name"]))
        roles = dict(zip(staff["staff_id"], staff["role"]))
        firsts = [str(n).split()[0].lower() for n, r in zip(staff["name"], staff["role"]) if r == "intern" and str(n).split()]
        # A first name two interns share can't tell them apart, so it isn't used.
        return cls(names, roles, {f for f in firsts if firsts.count(f) == 1})


def teach_word(event_type: str | None) -> str:
    """What the people on an event are doing, where the event is known: "Teaching" a lesson, program or
    training, "Attending" a meeting, "Away" on time off, otherwise "On it" (a shift, a duty, a vehicle). The
    legend keeps WORDS, since it explains the mark for every kind of event."""
    if event_type in C.PROGRAM_EVENT_TYPES or event_type == "training":
        return WORDS["teach"]
    return {"meeting": "Attending", "time off": "Away"}.get(str(event_type or ""), "On it")


def short_name(name: str) -> str:
    """"Sawyer Tamarack" -> "Sawyer T." (room for more names in a small box)."""
    parts = str(name).split()
    return f"{parts[0]} {parts[-1][0]}." if len(parts) > 1 and parts[-1][0].isalpha() else str(name)


def note_value(notes: str, head_re: re.Pattern | str) -> str:
    """The text after "Head:" in the kept note lines ("Staff: Rowan, Sage | Lesson Time: …")."""
    pattern = re.compile(rf"^{head_re}$", re.I) if isinstance(head_re, str) else head_re
    for part in str(notes or "").split(" | "):
        head, sep, value = part.partition(":")
        if sep and pattern.match(head.strip()):
            return value.strip()
    return ""


def _list(value: str) -> list[str]:
    return [x for x in _SPLIT_RE.split(value) if x]


def _first(name: str) -> str:
    return name.split()[0].lower() if name.split() else ""


def helper_names(notes: str) -> list[str]:
    """The people the "Interns/Volunteer:" note line names, its "1 needed" left out ("Wren, 1 needed": Wren)."""
    return [n for n in _list(note_value(notes or "", _HELPERS_HEAD_RE)) if not _NEEDED_RE.search(n)]


def helpers_line(notes: str, names_ok: bool) -> str:
    """The "Interns/Volunteer:" note line's text as a page may show it: whole where volunteers may be named
    (ui.Context.volunteer_names_ok), otherwise only what it asks for ("1 needed"), never a name."""
    value = note_value(notes or "", _HELPERS_HEAD_RE)
    return value if names_ok else ", ".join(n for n in _list(value) if _NEEDED_RE.search(n))


def shown_notes(ev, roster: Roster, names_ok: bool, plans=None) -> str:
    """The kept note lines as Details shows them, " · " between them. Like who(), the "Staff:" line leaves out
    anyone who said in Roundup they can't make it, and the "Interns/Volunteer:" line names volunteers only where
    they may be named (helpers_line). A line left with nothing is dropped; anything else is shown as written.

    Given Roundup's `plans`, the lines tell the truth about what was changed in Roundup since the source wrote
    them: someone a published swap took off reads "Rowan (replaced by Wren G. in Roundup)", and a moved booking's
    "Lesson Time:" gives its time now and what its source still says ("1:00 PM–1:30 PM (was 12:00 PM–12:30 PM in
    Outlook)"; a draft move, seen by planners only: "… in Outlook (a draft moves it to …)")."""
    gone = _gone(ev, roster)
    swapped = _swapped(ev, roster, names_ok, plans)
    out = []
    for part in str(ev.get("notes") or "").split(" | "):
        head, sep, value = part.partition(":")
        if sep and head.strip().lower() == "staff" and (gone or swapped):
            kept = [f"{n} (replaced by {swapped[_first(n)]} in Roundup)" if _first(n) in swapped else n
                    for n in _list(value.strip()) if _first(n) in swapped or _first(n) not in gone]
            part = f"{head.strip()}: {', '.join(kept)}" if kept else ""
        elif sep and head.strip().lower() == "lesson time" and plans is not None:
            part = f"{head.strip()}: {_lesson_time(ev, value.strip(), plans)}"
        elif sep and _HELPERS_HEAD_RE.match(head.strip()) and not names_ok:
            asks = helpers_line(part, False)
            part = f"{head.strip()}: {asks}" if asks else ""
        if part.strip():
            out.append(part)
    return " · ".join(out)


# What a booking's source is called where a note line says what it still has ("was 12:00 PM–12:30 PM in Outlook").
SOURCE_WORDS = {"outlook": "Outlook", "portal": "Salesforce"}


def _swapped(ev, roster: Roster, names_ok: bool, plans) -> dict[str, str]:
    """First names (lower case) of the people published Roundup swaps took off this booking -> who is on it in
    their place now ("Wren G."; "a volunteer" where volunteers may not be named, "someone" for an id no longer on
    the staff list). A swap of a swap ends with the last one. {} without plans."""
    if plans is None:
        return {}
    from . import planning  # imported here, not at the top: planning imports this module
    took: dict[str, str] = {}
    for a in planning.applied(ev, plans):
        if str(a.get("kind") or "") == "staff" and not planning.blank(a.get("replaces")):
            took[str(a["replaces"])] = str(a.get("value") or "")

    def now_on(sid: str) -> str:
        seen = {sid}
        while sid in took and took[sid] not in seen:  # Rowan -> Wren -> Emery: Emery is on it
            sid = took[sid]
            seen.add(sid)
        return sid

    def said(sid: str) -> str:
        if sid not in roster.names:
            return "someone"
        if roster.roles.get(sid) == "volunteer" and not names_ok:
            return "a volunteer"
        return short_name(roster.names[sid])
    return {_first(str(roster.names.get(old, old))): said(now_on(new)) for old, new in took.items()
            if old not in set(took.values())}


def _lesson_time(ev, value: str, plans) -> str:
    """A "Lesson Time:" note line's words for a booking Roundup moved (planning.moved_from, published; a draft
    move's new time from its tag): its time now and what its source still says. As written otherwise."""
    from . import planning  # imported here, not at the top: planning imports this module
    from .rules import fmt_range
    where = SOURCE_WORDS.get(str(ev.get("source") or ""), "")
    where = f" in {where}" if where else ""

    def span(s, e, ref=None) -> str:
        """"1:00 PM–1:30 PM", with its day first ("Thu Dec 31, …") unless it is `ref`'s."""
        s, e = pd.Timestamp(s), pd.Timestamp(e)
        same = ref is not None and s.date() == pd.Timestamp(ref).date()
        return fmt_range(s, e) if same else f"{s:%a %b} {s.day}, {fmt_range(s, e)}"
    was = planning.moved_from(ev)
    moves = [m for m in (planning.span_of(a.get("value")) for a in planning.applied(ev, plans)
                         if a.get("kind") == planning.MOVE) if m is not None]
    drafts = planning.draft_moves(ev)
    if was is not None and moves:
        new = moves[-1]
        then = f"was {span(*was, ref=new[0])}{where}"
        if drafts:
            then += f"; a draft moves it to {span(*drafts[-1], ref=new[0])}"
        return f"{span(*new, ref=new[0])} ({then})"
    if drafts:
        return f"{value}{where} (a draft moves it to {span(*drafts[-1])})"
    return value


def on_helpers_line(notes: str, name: str) -> bool:
    """Does the "Interns/Volunteer:" note line name this person? By first name, as `who` reads the line: a
    coordinator who copies a spot picked up in Roundup into Outlook writes "Interns/Volunteer: Wren"."""
    first = _first(str(name or ""))
    return bool(first) and first in {_first(n) for n in helper_names(notes)}


def participants(ev) -> list[str]:
    """Who takes part, without naming anyone: a lesson's initials, a group's name, a count."""
    if ev.get("event_type") not in PARTICIPANT_TYPES:
        return []
    if ev.get("event_type") == "individual lesson":
        if ev.get("booked") == 0:  # an open lesson on the Equestrian sheet: no rider yet
            return ["nobody booked yet"]
        return _INITIALS_RE.findall(str(ev.get("title", "")))[:3] or ["1 participant"]
    out = []
    group = str(ev.get("group_name") or "").strip()
    if group and group.lower() != str(ev.get("title") or "").strip().lower():  # never the title said again (cp3a #39)
        out.append(group)
    booked, cap, wait = ev.get("booked"), ev.get("capacity"), ev.get("waitlisted")
    if pd.notna(booked) and pd.notna(cap) and cap:
        text = f"{int(booked)} of {int(cap)}"
        if pd.notna(wait) and wait > 0:
            text += f" +{int(wait)} waitlist"
        out.append(text)
    elif pd.notna(booked) and booked:
        # A count says what it counts: "8 booked", or for a group estimate "about 8 people".
        out.append(f"about {int(booked)} people" if ev.get("status") == "estimate" else f"{int(booked)} booked")
    return out


def _gone(ev, roster: Roster) -> set[str]:
    """First names (lower case) of the people who said in Roundup they can't make this event. The schedule
    took them off it (planning._apply_declines), so a note line written before must not name them back on."""
    tags = ev.get("tags")
    if not isinstance(tags, (list, tuple)) or not tags:
        return set()
    from . import planning  # imported here, not at the top: planning imports this module
    return {_first(str(roster.names.get(sid, sid))) for sid in planning.declined_by({"tags": list(tags)})}


def _picked_up(ev, roster: Roster) -> set[str]:
    """First names (lower case) of the volunteers who picked up one of its spots in Roundup and are still on it
    (planning.volunteers_added). Roundup counts them from its own record (readiness.volunteer_counts,
    ui.volunteering_words, the TV board), so a note line that names them too (the coordinator copied the pick-up
    into Outlook) mustn't count them a second time."""
    tags = ev.get("tags")
    if not isinstance(tags, (list, tuple)) or not tags:
        return set()
    from . import planning  # imported here, not at the top: planning imports this module
    return {_first(str(roster.names.get(sid, sid))) for sid in planning.volunteers_added(ev)}


def who(ev, roster: Roster, short: bool = True) -> dict[str, list[str]]:
    """{"teach": [...], "vol": [...], "part": [...]} for one event.

    Teaching: staff invited to it (interns marked), or the "Staff:" note line when nobody is invited.
    Volunteering: volunteers invited to it, and the "Interns/Volunteer:" note line ("2 needed" when it
    asks for people instead of naming them). Neither note line names someone who said in Roundup they
    can't make it: like the TV board and My schedule, every list of who is on it leaves them out. Nor does
    the volunteer line name someone who picked up a spot in Roundup: they're never in its staff, so they
    aren't listed here at all, and the pages that count them (readiness.volunteer_counts,
    ui.volunteering_words, the TV board) count them once, from Roundup's own record."""
    fmt = short_name if short else str
    teach, vol = [], []
    for sid in ev.get("staff") if isinstance(ev.get("staff"), list) else []:
        role = roster.roles.get(sid, "staff")
        name = fmt(roster.names.get(sid, sid))
        if role == "volunteer":
            vol.append(name)
        else:
            teach.append(name + (" (intern)" if role == "intern" else ""))
    notes = ev.get("notes") or ""
    gone = _gone(ev, roster)
    if not teach:
        teach = [n for n in _list(note_value(notes, "staff")) if _first(n) not in gone]
    seen = {_first(n) for n in teach + vol} | gone | _picked_up(ev, roster)
    helpers = note_value(notes, _HELPERS_HEAD_RE)
    needed = _NEEDED_RE.search(helpers)
    if needed:
        vol.append(f"{needed.group(1)} needed")
    else:
        for name in _list(helpers):
            if _first(name) in seen:
                continue
            seen.add(_first(name))
            if _first(name) in roster.intern_first_names:
                teach.append(f"{name} (intern)")
            else:
                vol.append(name)
    return {"teach": teach, "vol": vol, "part": participants(ev)}


def counted(vol: list[str]) -> list[str]:
    """Volunteers where they may not be named (ui.Context.volunteer_names_ok): how many, and "2 needed" as it
    is. ["Remy A.", "Sam R."] -> ["2 volunteers"]."""
    needed = [x for x in vol if _COUNT_NEEDED_RE.fullmatch(x)]
    n = len(vol) - len(needed)
    return ([f"{n} volunteer" + ("" if n == 1 else "s")] if n else []) + needed


KINDS = ("teach", "vol", "part")


def named_in(who: str, title: str) -> bool:
    """Does the title already name them? A lesson's initials ("W.D." in "Ski lesson · W.D."), a group ("Sample
    Charter Academy" in "AR - Sample Charter Academy"), a head count ("2" in "Group lesson · 2 riders") or a person
    ("Glen G." in "Glen Glissade OFF": the whole first name, then a word starting with the initial), whole and in
    any case: "2" isn't named by "12 riders", "12 of 15" by a title that doesn't say it, nor "Sam R." by "Sam's
    birthday", whose first name alone may be someone else's."""
    who, title = str(who or "").strip(), str(title or "")
    if not who:
        return False
    counted = _HEAD_COUNT_RE.fullmatch(who)  # participants' "8 booked" or "about 8 people": the number is the count
    who = counted["n"] if counted else who
    if re.search(rf"(?<!\w){re.escape(who)}(?!\w)", title, re.I):
        return True
    short = _SHORT_NAME_RE.fullmatch(who)
    return short is not None and re.search(
        rf"(?<!\w){re.escape(short['first'])}\s+{re.escape(short['initial'])}", title, re.I) is not None


def _glance_bits(w: dict[str, list[str]], title: str, limit: int, vol_names: bool = True,
                 kinds: tuple[str, ...] = KINDS) -> list[tuple[str, str]]:
    bits = []
    for kind in kinds:
        items = list(w.get(kind) or [])
        if kind == "vol" and not vol_names:
            items = counted(items)
        if title:
            # Whoever the title already names isn't named again after it: a lesson's initials ("Ski lesson · W.D. ·
            # Sawyer T.", never "… · W.D." a second time), a group, a person ("Glen Glissade OFF", never "… · Glen
            # G."). What the title doesn't say (a count, "1 participant") still shows.
            items = [x for x in items if not named_in(x, title)]
        if not items:
            continue
        more = len(items) - limit
        bits.append((kind, ", ".join(items[:limit]) + (f" +{more}" if more > 0 else "")))
    return bits


def _words(event_type: str | None) -> dict[str, str]:
    """WORDS, with the first one fitted to the event when its type is known (teach_word)."""
    return WORDS if event_type is None else {**WORDS, "teach": teach_word(event_type)}


def glance(w: dict[str, list[str]], title: str = "", limit: int = 2, style: str = "text",
           event_type: str | None = None, vol_names: bool = True, kinds: tuple[str, ...] = KINDS) -> str:
    """Who, short enough for a calendar box. Nobody the title already names (a lesson's initials, a group, a
    person) is named again (named_in). Volunteers are named (first name and initial) only with `vol_names`
    (ui.Context.volunteer_names_ok); otherwise counted: "Sawyer T. · 2 volunteers". `kinds` keeps only some
    of them (("teach",): who teaches, for a label with room for little).

    style "text": "Sawyer T. · Vol: 2 needed · 12 of 15" (calendar boxes, chart tooltips);
    "md": the same with Streamlit's :material/…: icons (button labels, captions);
    "html": icons hidden from screen readers, with the words spoken instead ("Attending: " for people at a
    meeting, when `event_type` says it is one)."""
    from . import icons
    bits = _glance_bits(w, title, limit, vol_names, kinds)
    if style == "md":
        return " · ".join(f"{icons.md(MARKS[k])} {v}" for k, v in bits)
    if style == "html":
        import html as _html
        words = _words(event_type)
        said = {k: f"<span class='rb-sr'>{words[k]}: </span>" for k in words}
        return " · ".join(f"<span class='rb-who'>{icons.icon(MARKS[k])}{'' if _says_itself(k, v) else said[k]}"
                          f"{_html.escape(v)}</span>" for k, v in bits)
    return " · ".join(f"{'' if _says_itself(k, v) else TEXT_PREFIX[k]}{v}" for k, v in bits)


def _says_itself(kind: str, value: str) -> bool:
    """"2 volunteers" (counted) needs no "Vol: " or "Volunteering: " before it; "Vol: 2 needed" does."""
    return kind == "vol" and bool(_COUNTED_RE.match(value))


def worded(w: dict[str, list[str]], event_type: str | None = None) -> list[tuple[str, str]]:
    """The same, in words: [("Teaching", "Sawyer Tamarack, Indy Talus"), …], for Details and lists. With the
    event's type, the first word fits it: "Attending" a meeting, "On it" for a shift (teach_word)."""
    words = _words(event_type)
    return [(words[k], ", ".join(w[k])) for k in ("teach", "vol", "part") if w.get(k)]
