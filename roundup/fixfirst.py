"""Fix first: the day's problems that are this role's to fix, numbered, most urgent first (the Dec 22 Home benchmark,
refinement 1: To do becomes "Fix first" and "To approve" beside the day).

One list for the day shown, nothing that has ended, each booking once (its first kind wins), in this order, then by
start:

1. a shift someone can't make that still needs cover (avail.waiting_for's "cover");
2. a lesson with no instructor (an open "instructor" need, needs.open_needs);
3. a conflict that is this role's to decide (rulesettings.yours, as Conflicts' Fix first counts them; for Lodge &
   operations only the lodge rules' hits, ui.LODGE_RULES);
4. staff still short;
5. a horse;
6. volunteers still short.

Each item is numbered from 1 (`n`): the same number goes on its bar in the picture (pins). `order` does the ordering
and is pure; `items` gathers its inputs from a ui.Context. Drawn by views/home_rail.fix_first. Volunteers are counted,
never named; why someone can't make a shift is never asked or kept. Tests: tests/test_fix_first.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from . import avail, readiness, rules, todo
from . import needs as needs_mod

PROGRAM, LODGE = "program", "lodge"  # whose problems: a program's (or the role's own), or Lodge & operations'
COVER, INSTRUCTOR, CONFLICT, STAFF, HORSE, VOLUNTEERS = "cover", "instructor", "conflict", "staff", "horse", "volunteers"
ORDER = (COVER, INSTRUCTOR, CONFLICT, STAFF, HORSE, VOLUNTEERS)
# Each kind's mark, as every card says it (roundup/readiness.py): red "✕" for nobody to teach it, orange "!" for
# people still short, the conflict's own "⚠︎".
CONFLICT_MARK = "\u26a0\ufe0e"
MARKS = {COVER: readiness.ICONS[readiness.NO_INSTRUCTOR], INSTRUCTOR: readiness.ICONS[readiness.NO_INSTRUCTOR],
         CONFLICT: CONFLICT_MARK, STAFF: readiness.ICONS[readiness.NEEDS], HORSE: readiness.ICONS[readiness.NEEDS],
         VOLUNTEERS: readiness.ICONS[readiness.NEEDS]}
# The look each mark is drawn in (ui.py's .rb-st-<look>).
LOOKS = {COVER: "no_instructor", INSTRUCTOR: "no_instructor", CONFLICT: "conflict", STAFF: "needs", HORSE: "needs",
         VOLUNTEERS: "needs"}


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
    """The booking's title as Home's pictures name it (readiness.named_title: "Archery · Morning Group")."""
    return str(readiness.named_title(ev) or ev.get("title") or "")


def head_words(ev: dict) -> str:
    """'Cycling, 2:15 PM'; an all-day booking 'Cycling, all day'."""
    all_day = ev.get("all_day")
    if all_day is not None and not pd.isna(all_day) and bool(all_day):
        return f"{_title(ev)}, all day"
    return f"{_title(ev)}, {rules.fmt_time(pd.Timestamp(ev['start']))}"


def headline(h: dict, by_id: dict) -> str:
    """What to do about a conflict, its bookings named in words, never a code: clash.headline (the Conflicts page's
    own words, "Rowan D. is on Archery and Cycling at 10:30 AM") when there is one, else rules.headline with each
    booking's title said as Home's pictures say it (readiness.named_title)."""
    try:
        from . import clash  # the conflicts package's (Wave 16); rules.headline until it lands
        fn = getattr(clash, "headline", None)
    except ImportError:
        fn = None
    if fn is not None:
        try:
            return str(fn(h, by_id))
        except Exception:  # noqa: BLE001 - a hit clash can't read: the rules' own words
            pass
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


def order(cover: list[dict], needs: list[dict], hits: list[dict], events, day: date, now=None) -> list[Item]:
    """The day's things to fix, numbered from 1 (pure).

    - cover: shifts someone can't make, each {"event_id", "staff_id", "who"} ("Pat E.", "Someone"; never a reason).
    - needs: open needs (needs.open_needs rows as dicts: event_id, kind, count).
    - hits: this role's conflicts (violation rows as dicts: key, rule_id, event_ids, date, ...).
    - events: event_id -> the booking (dict), or a frame of them.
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
        evs = sorted((by_id[str(i)] for i in (h.get("event_ids") or ()) if str(i) in by_id),
                     key=lambda e: pd.Timestamp(e["start"]))
        live = [e for e in evs if _live(e, day, now)]
        if not live:
            continue
        ids = tuple(dict.fromkeys([str(live[0]["event_id"]), *(str(e["event_id"]) for e in live[1:])]))
        found.append((ORDER.index(CONFLICT), pd.Timestamp(live[0]["start"]),
                      Item(0, CONFLICT, ids, head_words(live[0]), _stop(headline(h, by_id)), MARKS[CONFLICT],
                           hit=dict(h), start=pd.Timestamp(live[0]["start"]))))
    found.sort(key=lambda x: (x[0], x[1], x[2].head))
    out: list[Item] = []
    seen: set[str] = set()
    for _, _, item in found:
        # Each booking once: a conflict whose bookings all show already, or a booking already listed, drops out.
        fresh_ids = [i for i in item.event_ids if i not in seen]
        if item.kind == CONFLICT:
            if not fresh_ids:
                continue
            item.event_ids = (fresh_ids[0], *[i for i in item.event_ids if i != fresh_ids[0]])
            ev = by_id.get(fresh_ids[0])
            if ev is not None:
                item.head, item.start = head_words(ev), pd.Timestamp(ev["start"])
            seen.add(fresh_ids[0])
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
    from . import rulesettings, ui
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
        # The program's hits as Conflicts and the menu count them (counts.open_conflicts, when it has landed), else
        # matched to the program as Conflicts matches them (rulesettings.hit_departments).
        counter = _counter()
        if counter is not None:
            try:
                found = counter(v, ctx.by_id, ctx.snap.staff, first=day, last=day, programs=[program])
                keys = set(found["key"]) if hasattr(found, "columns") else {str(h.get("key")) for h in found}
                return [r for r in v.to_dict("records") if r["key"] in keys]
            except (TypeError, KeyError, ValueError):
                pass
        rows = v.to_dict("records")
        return [r for r in rows if program in rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff)]
    return v.to_dict("records") if not v.empty else []


def _counter():
    """counts.open_conflicts (the counts package, Wave 16), or None until it lands."""
    try:
        from . import counts
    except ImportError:
        return None
    return getattr(counts, "open_conflicts", None)


def items(ctx, day: date, *, scope: str = PROGRAM, program: str | None = None, now=None,
          events: pd.DataFrame | None = None) -> list[Item]:
    """The day's Fix first for this role: one program's (`program`), the role's own, or Lodge & operations'
    (`scope` LODGE: its rules' hits only). `events`: the bookings the page reads (one program's, by default)."""
    from . import ui
    now = now or todo.now_for(ctx.snap.mode, ctx.default_day)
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
        return order([], [], hits, by_id, day, now)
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
    return order(cover, needs, hits, by_id, day, now)
