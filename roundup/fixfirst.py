"""Needs you today (it was Fix first): the day's problems that are this role's to fix, numbered, most urgent first
(the Dec 22 Home benchmark, refinement 1; Wave 23 named it for what it says).

One list for the day shown, nothing that has ended, each booking once (its first kind wins), in this order, then by
start:

1. a shift someone can't make that still needs cover (avail.waiting_for's "cover");
2. a lesson with no instructor (an open "instructor" need, needs.open_needs);
3. a conflict that is this role's to decide (rulesettings.yours, as Conflicts' Fix first counts them; for Lodge &
   operations only the lodge rules' hits, ui.LODGE_RULES), then Lodge & operations' checks (more lodge rooms turning
   over than housekeeping can turn, two holds on one room or vehicle: CHECK_RULES, marked ⓘ);
4. staff still short;
5. a horse;
6. volunteers still short.

Each item is numbered from 1 (`n`): the same number goes on its bar in the picture (pins). `order` does the ordering
and is pure; `items` gathers its inputs from a ui.Context. Drawn by views/home_rail.needs_today (needs_compact
above the ski manager's board). Volunteers are counted,
never named; why someone can't make a shift is never asked or kept. Tests: tests/test_fix_first.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from . import avail, counts, readiness, rules, todo, words
from . import needs as needs_mod

PROGRAM, LODGE = "program", "lodge"  # whose problems: a program's (or the role's own), or Lodge & operations'
COVER, INSTRUCTOR, CONFLICT, STAFF, HORSE, VOLUNTEERS = "cover", "instructor", "conflict", "staff", "horse", "volunteers"
ORDER = (COVER, INSTRUCTOR, CONFLICT, STAFF, HORSE, VOLUNTEERS)
# Lodge & operations' checks (scope LODGE only): more lodge rooms turning over than housekeeping can turn, and two
# holds or requests on one room or vehicle (rules._two_holds). Listed after the conflicts and numbered with them,
# each with the check's own mark, ⓘ, never ⚠︎ (a check is not a conflict).
CHECK = "check"
CHECK_RULES = ("lodge_turnover", "room_double_booked", "vehicle_double_booked")
CHECK_MARK = "\u24d8"
# Each kind's mark, as every card says it (roundup/readiness.py): red "✕" for nobody to teach it, orange "!" for
# people still short, the conflict's own "⚠︎".
CONFLICT_MARK = "\u26a0\ufe0e"
MARKS = {COVER: readiness.ICONS[readiness.NO_INSTRUCTOR], INSTRUCTOR: readiness.ICONS[readiness.NO_INSTRUCTOR],
         CONFLICT: CONFLICT_MARK, STAFF: readiness.ICONS[readiness.NEEDS], HORSE: readiness.ICONS[readiness.NEEDS],
         VOLUNTEERS: readiness.ICONS[readiness.NEEDS], CHECK: CHECK_MARK}
# The look each mark is drawn in (ui.py's .rb-st-<look>).
LOOKS = {COVER: "no_instructor", INSTRUCTOR: "no_instructor", CONFLICT: "conflict", STAFF: "needs", HORSE: "needs",
         VOLUNTEERS: "needs", CHECK: "check"}


@dataclass
class Item:
    """One thing to fix: its number, kind, bookings (the first is the one it's about), the words ("Cycling, 2:15 PM",
    "No instructor."), its mark, and the hit or the open need behind it."""
    n: int
    kind: str
    event_ids: tuple[str, ...]
    head: str
    what: str
    mark: str
    hit: dict | None = None
    need: dict | None = None
    start: pd.Timestamp | None = None
    staff_id: str = ""  # a shift someone can't make: who (never shown as an id)
    count: int = 1
    extra: dict = field(default_factory=dict)

    @property
    def event_id(self) -> str:
        return self.event_ids[0] if self.event_ids else ""

    @property
    def look(self) -> str:
        return LOOKS.get(self.kind, "needs")


def _title(ev: dict) -> str:
    """The booking's title as Home's pictures name it (words.title: "Archery · Morning Group", "Bus 05 · ..."; a code
    Roundup doesn't know is dropped, "PC ALL - Winter Club" -> "Winter Club", as the headline under it says it)."""
    return str(words.title(ev) or ev.get("title") or "")


def head_words(ev: dict) -> str:
    """'Cycling, 2:15 PM'; an all-day booking 'Cycling, all day'."""
    all_day = ev.get("all_day")
    if all_day is not None and not pd.isna(all_day) and bool(all_day):
        return f"{_title(ev)}, all day"
    return f"{_title(ev)}, {rules.fmt_time(pd.Timestamp(ev['start']))}"


def headline(h: dict, by_id: dict, *, names: dict | None = None, resources=None) -> str:
    """What to do about a conflict, its bookings named in words, never a code: clash.headline (the Conflicts page's
    own words: rules.headline, a block over its limit by its last booking), with each booking's title said as Home's
    pictures say it (readiness.named_title: 'Find cover for “Archery · Morning Group”: ...'). `names` (clash.staff_names)
    names a person by first name and initial, a volunteer "Someone"; `resources` a vehicle by its name ("Bus 05")."""
    from . import clash
    try:
        text = str(clash.headline(h, by_id, names=names, resources=resources))
    except Exception:  # noqa: BLE001 - a hit clash can't read: the rules' own words
        text = str(rules.headline(h, by_id))
    for i in h.get("event_ids") or ():
        ev = by_id.get(str(i))
        raw = str((ev or {}).get("title") or "")
        named = _title(ev) if ev is not None else ""
        if raw and named and named != raw:
            text = text.replace(raw, named)
    return text


def _stop(text: str) -> str:
    text = str(text).strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


def need_words(kind: str, n: int) -> str:
    """'Needs 1 more staff.', 'Needs a horse.', 'Needs 2 horses.', 'Needs 1 volunteer.', 'No instructor.'"""
    n = max(1, int(n or 1))
    if kind == INSTRUCTOR:
        return "No instructor."
    if kind == STAFF:
        return f"Needs {n} more staff."
    if kind == HORSE:
        return "Needs a horse." if n == 1 else f"Needs {n} horses."
    return f"Needs {n} volunteer{'' if n == 1 else 's'}."


def _check_in_at(day: date) -> pd.Timestamp:
    """The day's lodge check-in (rules.turnover_limit: "4:00 PM"), by which every room out that day is turned."""
    words_ = rules.turnover_limit()[2]
    try:
        return pd.Timestamp(f"{day.isoformat()} {words_}")
    except (TypeError, ValueError):
        return pd.Timestamp(day) + pd.Timedelta(hours=16)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def turnover_rooms(h: dict, by_id: dict) -> int:
    """How many lodge rooms a turnover check turns (the stays' rooms, a stay with none listed one room, as the rule
    counts them); the number in its message when its stays aren't at hand."""
    rooms: set[str] = set()
    for i in h.get("event_ids") or ():
        ev = by_id.get(str(i))
        if ev is None:
            continue
        listed = ev.get("rooms")
        listed = list(listed) if isinstance(listed, (list, tuple)) and len(listed) else [ev.get("title") or i]
        rooms |= {str(r) for r in listed}
    if rooms:
        return len(rooms)
    import re
    said = re.search(r"\b(\d+) lodge rooms?\b", str(h.get("message") or ""))
    return int(said.group(1)) if said else 0


def check_words(h: dict, by_id: dict) -> tuple[str, str]:
    """(head, what) for one of Lodge & operations' checks, never a code: a turnover ('27 rooms turn over before 4:00
    PM check-in', '2 more than housekeeping can turn in 6 hours.'), two holds on one place ('Two holds on Board Room,
    Sat Dec 19', what to do about them)."""
    if h.get("rule_id") == "lodge_turnover":
        n = turnover_rooms(h, by_id)
        cap, hours, check_in = rules.turnover_limit()
        verb = "turns" if n == 1 else "turn"
        head = f"{_plural(n, 'room')} {verb} over before {check_in} check-in"
        extra = n - cap
        what = (f"{extra} more than housekeeping can turn in {_plural(hours, 'hour')}." if extra > 0 else
                f"Housekeeping can turn {cap} in {_plural(hours, 'hour')}.")
        return head, what
    message = str(h.get("message") or "")
    head = message.split(":", 1)[0].strip() or str(h.get("rule") or "")
    return head, _stop(str(h.get("recommendation") or "Decide which to keep."))


def _day_of(x) -> date | None:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    try:
        return pd.Timestamp(x).date()
    except (TypeError, ValueError):
        return None


def _live(ev: dict | None, day: date, now) -> bool:
    """On the day shown and not over yet."""
    if ev is None:
        return False
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    first = pd.Timestamp(day)
    if not (start < first + pd.Timedelta(days=1) and end > first):
        return False
    return now is None or end > pd.Timestamp(now)


def _closure(ev: dict | None) -> bool:
    """A closure (rules.CLOSURE): never the booking a conflict is about, nor one Fix first lists."""
    return ev is not None and str(ev.get("event_type") or "") == rules.CLOSURE


def order(cover: list[dict], needs: list[dict], hits: list[dict], events, day: date, now=None,
          checks: list[dict] | None = None, *, names: dict | None = None, resources=None) -> list[Item]:
    """The day's things to fix, numbered from 1 (pure).

    - cover: shifts someone can't make, each {"event_id", "staff_id", "who"} ("Pat E.", "Someone"; never a reason).
    - needs: open needs (needs.open_needs rows as dicts: event_id, kind, count).
    - hits: this role's conflicts (violation rows as dicts: key, rule_id, event_ids, date, ...).
    - events: event_id -> the booking (dict), or a frame of them.
    - checks: Lodge & operations' checks (CHECK_RULES hits with severity "check"): right after the conflicts,
      numbered with them, each with its own ⓘ. A turnover holds until that day's check-in; two holds while a booking
      in them hasn't ended.
    - names, resources: how a conflict's headline names people and vehicles (headline, clash.staff_names).
    Only the day shown and nothing that has ended (`now`); each booking once, under its first kind; kinds in ORDER,
    then by start."""
    by_id = events if isinstance(events, dict) else (
        {e["event_id"]: e for e in events.to_dict("records")} if events is not None and not events.empty else {})
    found: list[tuple[int, pd.Timestamp, Item]] = []
    for c in cover:
        ev = by_id.get(str(c["event_id"]))
        if _live(ev, day, now):
            found.append((ORDER.index(COVER), pd.Timestamp(ev["start"]),
                          Item(0, COVER, (str(c["event_id"]),), head_words(ev), _stop(f"{c.get('who') or 'Someone'} "
                                                                                       "can't make it"),
                               MARKS[COVER], start=pd.Timestamp(ev["start"]), staff_id=str(c.get("staff_id") or ""))))
    for nd in needs:
        kind = str(nd.get("kind"))
        if kind not in ORDER:
            continue
        ev = by_id.get(str(nd["event_id"]))
        if _live(ev, day, now):
            n = int(nd.get("count") or 1)
            found.append((ORDER.index(kind), pd.Timestamp(ev["start"]),
                          Item(0, kind, (str(nd["event_id"]),), head_words(ev), need_words(kind, n), MARKS[kind],
                               need=dict(nd), start=pd.Timestamp(ev["start"]), count=n)))
    for h in hits:
        if _day_of(h.get("date")) != day:
            continue
        # A closure is never what a hit is about (closed is closed): the booking in the closed room leads, its pin
        # goes on that booking's bar, and its words name it (cp3a #22: "Unavailable: MPR2, MPR3, all day").
        evs = sorted((by_id[str(i)] for i in (h.get("event_ids") or ()) if str(i) in by_id),
                     key=lambda e: (_closure(e), pd.Timestamp(e["start"])))
        live = [e for e in evs if _live(e, day, now)]
        if not live:
            continue
        ids = tuple(dict.fromkeys([str(live[0]["event_id"]), *(str(e["event_id"]) for e in live[1:])]))
        found.append((ORDER.index(CONFLICT), pd.Timestamp(live[0]["start"]),
                      Item(0, CONFLICT, ids, head_words(live[0]),
                           _stop(headline(h, by_id, names=names, resources=resources)), MARKS[CONFLICT],
                           hit=dict(h), start=pd.Timestamp(live[0]["start"]))))
    for h in checks or ():
        if _day_of(h.get("date")) != day or h.get("rule_id") not in CHECK_RULES:
            continue
        evs = sorted((by_id[str(i)] for i in (h.get("event_ids") or ()) if str(i) in by_id),
                     key=lambda e: pd.Timestamp(e["start"]))
        if h.get("rule_id") == "lodge_turnover":
            at = _check_in_at(day)
            if now is not None and pd.Timestamp(now) >= at:
                continue  # every room is turned by check-in, or it's too late to change
        else:
            evs = [e for e in evs if _live(e, day, now)]
            if not evs:
                continue
            at = pd.Timestamp(evs[0]["start"])
        ids = tuple(dict.fromkeys(str(e["event_id"]) for e in evs)) or tuple(str(i) for i in h.get("event_ids") or ())
        head, what = check_words(h, by_id)
        # Sorted after every conflict and before staff still short (the conflicts' rank and a half).
        found.append((ORDER.index(CONFLICT) + 0.5, at,
                      Item(0, CHECK, ids, head, what, MARKS[CHECK], hit=dict(h), start=at)))
    found.sort(key=lambda x: (x[0], x[1], x[2].head))
    out: list[Item] = []
    seen: set[str] = set()
    for _, _, item in found:
        # Each booking once: a conflict whose bookings all show already, or a booking already listed, drops out.
        fresh_ids = [i for i in item.event_ids if i not in seen and not _closure(by_id.get(i))]
        if item.kind == CONFLICT:
            if not fresh_ids:
                continue
            item.event_ids = (fresh_ids[0], *[i for i in item.event_ids if i != fresh_ids[0]])
            ev = by_id.get(fresh_ids[0])
            if ev is not None:
                item.head, item.start = head_words(ev), pd.Timestamp(ev["start"])
            seen.add(fresh_ids[0])
        elif item.kind == CHECK:
            pass  # about a day's rooms (or two holds on one place): listed whatever else names its bookings
        else:
            if item.event_id in seen:
                continue
            seen.add(item.event_id)
        item.n = len(out) + 1
        out.append(item)
    return out


def pins(items: list[Item]) -> dict[str, int]:
    """event_id -> its number in Fix first, for the badge on its bar (the booking each item is about)."""
    out: dict[str, int] = {}
    for it in items:
        if it.event_id and it.event_id not in out:
            out[it.event_id] = it.n
    return out


# ---------------------------------------------------------------------------
# Gathering (reads a ui.Context; no drawing)
# ---------------------------------------------------------------------------
def _scope_events(ctx, program: str | None) -> pd.DataFrame:
    """The bookings a Home reads: one program's and its staff's (as its own program manager sees them), or the
    role's own (ctx.events)."""
    from . import ui
    if program and program != "Whole center":
        return ui.View(role="Program manager", departments=[program]).scope(ctx.snap.events, ctx.snap.staff)
    return ctx.events


def _hits(ctx, day: date, scope: str, program: str | None) -> list[dict]:
    """This role's open conflicts dated `day` (todo._open_conflicts: not in hand, not waiting; todo._yours), about the
    program when one is given (rulesettings.hit_departments); Lodge's only for its own rules."""
    from . import ui
    v = ctx.violations
    if v is None or v.empty:
        return []
    v = todo._open_conflicts(v, ui.dismissed())
    if v.empty:
        return []
    v = v[v["date"].apply(_day_of) == day]
    if scope == LODGE:
        v = v[v["rule_id"].isin(ui.LODGE_RULES)]
    v = todo._yours(ctx, v) if not v.empty else v
    if program and program != "Whole center" and not v.empty:
        # The program's hits as Conflicts and the menu count them (counts.open_conflicts: matched to the program as
        # Conflicts matches them, rulesettings.hit_departments).
        found = counts.open_conflicts(v, ctx.by_id, ctx.snap.staff, first=day, last=day, programs=[program],
                                      whole_week=False)
        keys = set(found["key"])
        return [r for r in v.to_dict("records") if r["key"] in keys]
    return v.to_dict("records") if not v.empty else []


def lodge_checks(ctx, day: date, *, yours: bool = True) -> list[dict]:
    """Lodge & operations' open checks dated `day` (CHECK_RULES with severity "check": a turnover over the limit,
    two holds on one room or vehicle), none dismissed, in hand or waiting, as todo._open_conflicts leaves conflicts;
    only this role's to deal with (todo._yours) unless `yours` is False."""
    from . import ui
    from .fixes import WAITING
    v = ctx.violations
    if v is None or v.empty or "severity" not in v.columns:
        return []
    state = v["review_state"].fillna("") if "review_state" in v.columns else pd.Series("", index=v.index)
    v = v[(v["severity"] == "check") & v["rule_id"].isin(CHECK_RULES) & ~state.isin(["in_hand", WAITING])
          & ~v["key"].isin(set(ui.dismissed()))]
    if v.empty:
        return []
    v = v[v["date"].apply(_day_of) == day]
    if yours and not v.empty:
        v = todo._yours(ctx, v)
    return v.to_dict("records") if not v.empty else []


def items(ctx, day: date, *, scope: str = PROGRAM, program: str | None = None, now=None,
          events: pd.DataFrame | None = None) -> list[Item]:
    """The day's Fix first for this role: one program's (`program`), the role's own, or Lodge & operations'
    (`scope` LODGE: its rules' hits only). `events`: the bookings the page reads (one program's, by default)."""
    from . import clash, ui
    now = now or todo.now_for(ctx.snap.mode, ctx.default_day)
    said = {"names": clash.staff_names(ctx.snap.staff), "resources": ctx.snap.resources}  # how headlines name them
    events = _scope_events(ctx, program) if events is None else events
    day_live = rules.active(ctx.fold_ski(ui.on_day(events, day)))
    by_id = {e["event_id"]: e for e in day_live.to_dict("records")} if not day_live.empty else {}
    hits = _hits(ctx, day, scope, program)
    # A hit's bookings may be outside the page's own (another program's room, a hidden twin): its words need them.
    for h in hits:
        for i in h.get("event_ids") or ():
            i = ctx.twin_of.get(i, i)
            if i not in by_id and i in ctx.by_id:
                by_id[i] = ctx.by_id[i]
        h["event_ids"] = tuple(ctx.kept_ids(h.get("event_ids") or ()))
    if scope == LODGE:
        checks = lodge_checks(ctx, day)
        for h in checks:
            for i in h.get("event_ids") or ():
                if i not in by_id and i in ctx.by_id:
                    by_id[i] = ctx.by_id[i]
        return order([], [], hits, by_id, day, now, checks=checks, **said)
    found = needs_mod.open_needs(day_live, day, day, needs_for=ctx.needs_of) if not day_live.empty else pd.DataFrame()
    needs = found.to_dict("records") if not found.empty else []
    cover = []
    if ctx.can("assignments") or ctx.can("approve"):
        vols = set(ctx.volunteer_ids)
        for r, ev in avail.waiting_for(ctx, now).get("cover", []):
            eid = str(r["event_id"])
            if eid in by_id:
                cover.append({"event_id": eid, "staff_id": str(r["staff_id"]),
                              "who": todo._who(ctx, str(r["staff_id"]), vols)})
    return order(cover, needs, hits, by_id, day, now, **said)
