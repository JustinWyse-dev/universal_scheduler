"""Home's "To do" list: what each person has to do, worked out from what's already loaded (pure; no
Streamlit, nothing written).

Each role gets the few things that are theirs, most urgent first:

- **Staff member, Volunteer**: an open shift a manager offered them (near the top: "Pick it up", then
  confirm; roundup/offers.py), send availability they've been asked for (or send it again when it was
  sent back), confirm the shifts in the next two weeks or say they can't make one, cover a shift they
  were asked to take over, and for their information: time off they asked for that's still waiting, and
  an offered shift someone else took first.
- **Program manager** (their programs; every program when none are picked): availability answers, time
  off and hours to approve, drafts to publish, someone who can't make a shift (find someone else); all
  three counted by avail.waiting, as Team availability, Assignments and the page menu count them. Then
  lessons with nobody to teach them in the next 7 days, people who haven't answered an availability
  request that's nearly due, from noon the staff who haven't confirmed tomorrow's bookings ("2 haven't confirmed
  tomorrow: Pat E., Sky L.", never a volunteer; Roundup sends nothing), and this week's conflicts that are theirs to decide (rulesettings.yours, as
  Conflicts counts them); volunteer spots still open in the next 3 days are for their information (the
  volunteer team fills them). A conflict they decide on an Equestrian session-sheet lesson in the next 14 days is
  a row of its own, "Settle Tue Dec 29: Bramble is on two lessons at once", since the volunteer file (Prepare files)
  is built from those lessons and waits on it (file_waits; counted there, not again in "Decide N conflicts").
- **Leadership** (every program; it assigns, publishes and approves as a program manager does): availability
  answers, time off and hours to approve, drafts to publish, someone who can't make a shift (find someone
  else), staff who haven't confirmed tomorrow (from noon, every program), conflicts only Leadership can approve as
  an exception, the rest of this week's conflicts it decides, and lessons with no instructor today and tomorrow
  (find someone).
- **Volunteer team**: volunteer spots open in the next 3 days, a volunteer who can't make a shift (never
  named), volunteers who haven't sent availability, and the HandsOn Connect file when the Equestrian
  sheet changed since the last one.
- **Lodge & operations, Group reservations**: double-booked vehicles and rooms this week (Lodge & operations
  decides those), lodge turnover days, and bookings on hold or requested.

Every item says what to do in a few words, when it's due ("due today", "due Fri Jan 8", "2 days late"),
and where to do it: a page, the Assign pop-up for one event, or Confirm and Can't make it right on Home
(store.Store.confirm_shift writes the answer). Each fact is said once: the day in "when", the hours and
place in the detail. The list puts today's and late ones first, then by kind (KIND_ORDER: someone who can't
make a shift and a lesson with no instructor come before approvals, drafts and conflicts).

Under the list, a program manager and Leadership read one line per program for the day (program_lines,
roundup/overview.py): "Recreation today: 8 lessons · 1 needs an instructor · 6 ready · 1 staffing unknown".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import avail, catalog, counts, groupsplan, offers, overview, people, planning, readiness, rules, rulesettings
from . import skisync, words
from . import away as away_mod
from . import config as C
from . import needs as needs_mod
from .store import HELP_OPEN, OFFER_FILLED, OFFER_GONE, OFFER_OPEN

SHIFT_DAYS = C.MY_SCHEDULE_DAYS   # shifts to confirm: the next two weeks, as My schedule shows
NO_INSTRUCTOR_DAYS = 7            # a program manager's lessons with nobody to teach them
FOLLOW_UP_DAYS = 7                # follow up on availability from a week before it's due
HOLD_DAYS = 14                    # bookings on hold or requested, coming up
FILE_DAYS = 14                    # conflicts on Equestrian sheet lessons the volunteer file waits on
SHOWN = 5                         # rows Home shows before "Show all"
PERSONAL = ("Staff member", "Volunteer")
PLANNERS = ("Leadership", "Program manager", "Volunteer team", "Lodge & operations", "Group reservations")
# What an instructor teaches: "no instructor" means one of these with nobody to teach it. A duty or shift with
# nobody on it needs someone too, but it isn't a lesson (Home counts it with what needs people).
TEACH_TYPES = counts.TEACH_TYPES  # (*C.PROGRAM_EVENT_TYPES, "training")
HOLD_STATUSES = ("hold", "request")
ALL_DAYS = "all-"  # the key of "Confirm all N days at once": a shortcut for the day rows, not a thing of its own


@dataclass
class Todo:
    """One thing to do. `action` says how Home offers it:

    - "offer": an open shift offered to the person (offer_id): "Pick it up", then Confirm or Not now
    - "confirm": Confirm and Can't make it for one shift (event_ids[0], for staff_id)
    - "confirm_all": Confirm all for a few shifts, and a link to see them (page)
    - "assign": the Assign pop-up for one event (page "assign" with ?event=)
    - "details": open the events in the Details pop-up
    - "page": a button to a page (page, params)
    """
    key: str
    title: str                     # short and imperative: "Send your availability for January"
    detail: str = ""               # one line under it
    due: date | datetime | None = None
    when: str = ""                 # the due date in words: "due today", "2 days late", "tomorrow, 8:30 AM"
    urgency: int = 2               # 0 today or late, 1 this week, 2 later
    count: int = 1
    icon: str = "info"             # an icons.ICONS name
    action: str = "page"
    page: str = ""                 # a key of ui.PAGES
    label: str = ""                # the button's words
    params: dict = field(default_factory=dict)
    event_ids: tuple = ()
    staff_id: str = ""
    info: bool = False             # for information only: listed last, not counted as a thing to do
    offer_id: int = 0              # the shift_offers row ("offer")
    # The line under it once it's answered (Home shows the answer in the row's place): its time and place,
    # without what it needed, which picking it up settles. Empty: `detail` as it is.
    settled: str = ""


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _short_date(d: date) -> str:
    """'Mon Dec 21', as every other page writes a day (cp3a #22: the volunteer's Home mixed "Sat, Jan 9" with
    "Sat Jan 2")."""
    return f"{d:%a %b} {d.day}"


def day_words(d: date, today: date) -> str:
    """'today', 'tomorrow' or 'Mon Dec 21'."""
    days = (d - today).days
    return "today" if days == 0 else ("tomorrow" if days == 1 else _short_date(d))


def due_words(due: date, today: date) -> str:
    """'due today', 'due tomorrow', 'due Fri Jan 8' or '2 days late'."""
    days = (due - today).days
    if days < 0:
        return f"{plural(-days, 'day')} late"
    return "due today" if days == 0 else ("due tomorrow" if days == 1 else f"due {_short_date(due)}")


def urgency(due: date | None, today: date) -> int:
    if due is None:
        return 2
    days = (due - today).days
    return 0 if days <= 0 else (1 if days <= 6 else 2)


def _date(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return pd.Timestamp(x).date()


def at_words(ev, today: date) -> str:
    """'tomorrow, 8:30 AM', 'Mon Dec 21, 3:45 PM' or 'today, all day'."""
    start = pd.Timestamp(ev["start"])
    return f"{day_words(start.date(), today)}, " + ("all day" if ev.get("all_day") else rules.fmt_time(start))


def _first(n: int, words: str) -> str:
    """'today' for one thing, 'first one today' for several."""
    return f"first one {words}" if n > 1 else words


def _named(ev) -> str:
    """A booking's title with its codes said in words, never a code ("AR - Morning Group" -> "Archery · Morning
    Group", "PC ALL - Winter Club gear check" -> "Winter Club gear check", "GF - ..." -> "Group facilitator shift ·
    ...": words.title), as Home's pictures say it, and the ski sheet's supervisor halves said ("Supervisor, morning
    and afternoon", words.supervisor), as a staff member's Home says them."""
    return words.supervisor(words.title(ev))


def _event_line(ev) -> str:
    """'8:30 AM–4:00 PM · Main Lodge'."""
    bits = ["all day" if ev.get("all_day") else rules.fmt_range(ev["start"], ev["end"])]
    where = ", ".join(x for x in [ev.get("location") or "", *(ev.get("rooms") or [])] if x)
    return " · ".join([*bits, where] if where else bits)


def _first_titles(evs: list[dict], today: date, limit: int = 2) -> str:
    """'IC - Winter Session 1; Fri Dec 18 · Barn chores and 3 more': the first one without its day, which the
    row's `when` already says ("first one Thu Dec 17, 3:45 PM"; each fact once), the next ones with theirs."""
    bits = [_named(e) if i == 0 else f"{day_words(pd.Timestamp(e['start']).date(), today)} · {_named(e)}"
            for i, e in enumerate(evs[:limit])]
    more = f" and {len(evs) - limit} more" if len(evs) > limit else ""
    return "; ".join(bits) + more


def _period_name(req: dict) -> str:
    """'January' for a request covering one month, otherwise 'Jan 4 – Mar 28'."""
    a, b = planning._d(req["first_day"]), planning._d(req["last_day"])
    return f"{a:%B}" if (a.year, a.month) == (b.year, b.month) else avail.period_text(req)


def _blank(x) -> bool:
    return x is None or (isinstance(x, float) and pd.isna(x)) or not str(x).strip()


def _stamp(text) -> pd.Timestamp | None:
    """A time from a file or the store, without its time zone (None when there isn't one)."""
    if _blank(text):
        return None
    try:
        t = pd.Timestamp(str(text))
    except (ValueError, TypeError):
        return None
    return t.tz_convert(None) if t.tzinfo is not None else t


# ---------------------------------------------------------------------------
# Shared lookups
# ---------------------------------------------------------------------------
def now_for(snap_mode: str, today: date) -> datetime:
    """The time the list counts from: Utah's clock, or the start of the sample's own "today" when the
    sample is showing a day other than the real one."""
    from .data import mountain_now
    real = mountain_now()
    return real if snap_mode == "real" or real.date() == today else datetime.combine(today, time(0, 0))


def _volunteers(ctx) -> set[str]:
    found = getattr(ctx, "volunteer_ids", None)
    if found is not None:
        return set(found)
    staff = ctx.snap.staff
    return set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if not staff.empty else set()


def _names(ctx) -> dict[str, str]:
    staff = ctx.snap.staff
    return dict(zip(staff["staff_id"], staff["name"])) if not staff.empty else {}


def _who(ctx, staff_id: str, vols: set[str], start: bool = True) -> str:
    """'Pat E.'; 'A volunteer' (volunteers are never named to others); 'Someone' for a person not on the staff
    list (no longer on the shared calendars, say), as ui.name_or_someone says it: never a raw id. Inside a
    sentence (start=False): 'a volunteer', 'someone'."""
    name = _names(ctx).get(staff_id) if staff_id not in vols else None
    if isinstance(name, str) and name.strip():
        return people.short_name(name)
    who = "A volunteer" if staff_id in vols else "Someone"
    return who if start else who[:1].lower() + who[1:]


def _upcoming(events: pd.DataFrame, now: datetime, days: int) -> pd.DataFrame:
    """Active events that start from now to the end of the `days`-th day."""
    if events.empty:
        return events
    last = now.date() + timedelta(days=days - 1)
    act = rules.active(events)
    return act[(act["start"] >= pd.Timestamp(now)) & (act["start"].dt.date <= last)]


def _on_days(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    if events.empty:
        return events
    act = rules.active(events)
    return act[(act["start"].dt.date >= first) & (act["start"].dt.date <= last)]


def _fold_ski(ctx, events: pd.DataFrame) -> pd.DataFrame:
    """Each booking once, as every page shows it (ui.Context.fold_ski: a hidden Salesforce twin isn't a lesson of
    its own to find an instructor for); each ski lesson once (the sheet's row, not its Salesforce copy) for a
    context without it."""
    if hasattr(ctx, "fold_ski"):
        return ctx.fold_ski(events)
    dup = getattr(ctx, "ski_duplicates", None)
    if dup is None:
        dup = skisync.duplicate_ids(ctx.snap.events)
    return events[~events["event_id"].isin(dup)] if dup and not events.empty else events


def _this_week(v: pd.DataFrame, today: date) -> pd.DataFrame:
    """Hits this week (counts.this_week: today to the coming Sunday). A rule that judges a whole week is dated on its
    Monday: this week's still counts."""
    if v.empty:
        return v
    first, last = counts.this_week(today)
    return counts.open_conflicts(v, None, None, first=first, last=last)


def week_over(v: dict, events: pd.DataFrame, staff: pd.DataFrame, now: datetime) -> bool:
    """A weekly rule's hit (rules.WEEKLY_RULES: hours, days off) that nothing can change any more, by Utah's `now`: its
    Sunday has gone by, or, for too many hours or days, the person has no booking left that week that hasn't started
    (too few hours can still be made up on any day of the week, Sunday included). Every other hit: False."""
    if v.get("rule_id") not in rules.WEEKLY_RULES:
        return False
    day = pd.Timestamp(v.get("date")).date()
    sunday = rules.week_start(day) + timedelta(days=6)
    if now.date() > sunday:
        return True
    if str(v.get("recommendation") or "").startswith("Add"):
        return False
    name = str(v.get("subject") or "")
    ids = set(staff.loc[staff["name"] == name, "staff_id"].astype(str)) if staff is not None and not staff.empty \
        else set()
    if not ids or events is None or events.empty:
        return False
    end = pd.Timestamp(datetime.combine(sunday + timedelta(days=1), time(0, 0)))
    left = events[(pd.to_datetime(events["start"]) > pd.Timestamp(now)) & (pd.to_datetime(events["start"]) < end)
                  & (events["event_type"] != "time off") & (events["status"] != "cancelled")
                  & ~events["all_day"].fillna(False).astype(bool)]
    return not any(ids & {str(s) for s in (staff_ or ())} for staff_ in left["staff"])


def weeks_still_open(v: pd.DataFrame, events: pd.DataFrame, staff: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """`v` without the weekly hits nothing can change any more (week_over): nobody is asked to decide those."""
    if v is None or v.empty:
        return v
    keep = [not week_over(h, events, staff, now) for h in v.to_dict("records")]
    return v[keep]


def week_conflicts(ctx, violations: pd.DataFrame, today: date, dismissed=frozenset()) -> pd.DataFrame:
    """This week's conflicts still to decide that are the viewer's (counts.open_conflicts over counts.this_week, to
    decide, rulesettings.yours): the number To do's "Decide N conflicts this week" says, and Conflicts' bottom line
    says for the same week."""
    first, last = counts.this_week(today)
    return counts.open_conflicts(violations, _by_id(ctx), ctx.snap.staff, first=first, last=last, to_decide=True,
                                 skip=dismissed, yours=(ctx.view.role, ctx.view.programs))


def _by_id(ctx) -> dict:
    by_id = getattr(ctx, "by_id", None)
    if by_id is None:
        evs = ctx.snap.events
        by_id = {e["event_id"]: e for e in evs.to_dict("records")} if not evs.empty else {}
    return by_id


def _open_conflicts(v: pd.DataFrame, dismissed) -> pd.DataFrame:
    """Conflicts still to decide, as Conflicts' "To review" has them (and ui.decisions_due counts them): not one
    someone said they're on (in hand), nor one a published move settles once another system catches up."""
    if v is None or v.empty:
        return pd.DataFrame(columns=rules.VIOLATION_COLUMNS)
    from .fixes import WAITING
    state = v["review_state"].fillna("") if "review_state" in v.columns else pd.Series("", index=v.index)
    return v[(v["severity"] == "conflict") & ~state.isin(["in_hand", WAITING]) & ~v["key"].isin(set(dismissed))]


def _rule_counts(v: pd.DataFrame, limit: int = 3) -> str:
    """'Room double-booked (3) · Weekly hours (1)'."""
    counts = v["rule"].value_counts()
    bits = [f"{name} ({n})" for name, n in counts.head(limit).items()]
    more = f" · {plural(len(counts) - limit, 'more kind')}" if len(counts) > limit else ""
    return " · ".join(bits) + more


def _first_due(v: pd.DataFrame, today: date) -> date:
    return max(min(v["date"].apply(_date)), today)


def _yours(ctx, v: pd.DataFrame) -> pd.DataFrame:
    """Only the hits that are the viewer's to decide (rulesettings.yours: the role that answers for the rule, a
    program manager on its own programs), as Conflicts' bottom line and the menu's count say. A hit another
    team decides waits on them, not on this To do."""
    if v.empty:
        return v
    by_id = _by_id(ctx)
    role, mine = ctx.view.role, ctx.view.programs
    keep = [rulesettings.yours(role, r, rulesettings.hit_departments(r, by_id, ctx.snap.staff), mine)
            for r in v.to_dict("records")]
    return v[pd.Series(keep, index=v.index, dtype=bool)]


# ---------------------------------------------------------------------------
# A staff member's or volunteer's own things
# ---------------------------------------------------------------------------
def _availability(plans: planning.Plans, person: dict, today: date) -> list[Todo]:
    out = []
    for req in avail.requests_for(plans, person, today):
        resp = avail.latest_response(plans, person["staff_id"], int(req["id"]))
        status = resp["status"] if resp else "missing"
        if status in ("approved", "proposed", "replaced"):
            continue  # sent (one waiting for approval shows on My availability)
        due = planning._d(req["due_day"])
        again = status == "declined"
        # Each fact once: the dates go in the detail only when the title names the month instead.
        period = _period_name(req)
        dates = avail.period_text(req)
        bits = [str(req["title"])] if str(req["title"]).strip() != period else []
        bits += [dates] if period != dates else []
        bits += ["the last one was sent back"] if again else []
        out.append(Todo(
            key=f"avail-{req['id']}", icon="requests", page="my-availability",
            title=f"Send your availability {'again ' if again else ''}for {period}",
            detail=" · ".join(bits),
            due=due, when=due_words(due, today), urgency=urgency(due, today),
            label="Send it again" if again else "Send availability"))
    return out


def _subs(plans: planning.Plans, staff_id: str) -> dict[str, str]:
    """event_id -> whose place the person was put in (published assignments with `replaces`)."""
    a = plans.assignments
    if a is None or a.empty or "replaces" not in a.columns:
        return {}
    mine = a[(a["kind"] == "staff") & (a["value"] == staff_id) & (a["status"] == "published")]
    return {str(r["event_id"]): str(r["replaces"]) for r in mine.to_dict("records") if not _blank(r.get("replaces"))}


def _time_off_spans(plans: planning.Plans, staff_id: str) -> dict[date, list[tuple]]:
    """The person's time off kept in Roundup, asked for ("proposed") or approved, by day: [(start, end)], both None
    for all day (as My schedule's time_off_spans reads it). Never a reason."""
    out: dict[date, list[tuple]] = {}
    exc = getattr(plans, "availability_exceptions", None)
    if exc is None or exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    for r in exc.to_dict("records"):
        d = planning._d(r["day"])
        if d is None:
            continue
        start = planning._t(r.get("start_time"))
        out.setdefault(d, []).append((start, planning._t(r.get("end_time")) or time.max) if start else (None, None))
    return out


def on_time_off(ev, staff_id: str, spans: dict[date, list[tuple]]) -> bool:
    """Is the person on time off during this booking: its away mark (away.py: time off from every source, Roundup's
    approved time off too), or time off asked for or approved in Roundup (`spans`, _time_off_spans) on its day, all
    day or hours that overlap it."""
    if str(staff_id) in away_mod.who(ev):
        return True
    begin, finish = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    d = begin.date()
    for start, end in spans.get(d, ()):
        if start is None or ev.get("all_day") or (pd.Timestamp(datetime.combine(d, start)) < finish
                                                  and begin < pd.Timestamp(datetime.combine(d, end))):
            return True
    return False


def to_confirm(ctx, staff_id: str, now: datetime) -> pd.DataFrame:
    """The person's shifts, lessons and duties in the next two weeks that haven't started and that they
    haven't answered yet, soonest first. A booking during their time off, asked for or approved (on_time_off), is
    never asked about: a program manager finds cover for it, as My schedule says."""
    events = ctx.snap.events
    if events.empty or not staff_id:
        return events.iloc[0:0]
    mine = _upcoming(events, now, SHIFT_DAYS)
    mine = mine[planning.on_mask(mine, staff_id)
                & mine["event_type"].isin(planning.CONFIRM_TYPES)
                & ~mine["status"].isin(["estimate", "draft"])
                & ~mine["tags"].apply(lambda t: planning.DRAFT_TAG in t).astype(bool)]
    answered = planning.answers(ctx.plans)
    mine = mine[mine["event_id"].map(lambda e: (str(e), staff_id) not in answered).astype(bool)]
    if not mine.empty:
        spans = _time_off_spans(ctx.plans, staff_id)
        mine = mine[~mine.apply(lambda e: on_time_off(e, staff_id, spans), axis=1).astype(bool)]
    return mine.sort_values(["start", "title"])


def _shift(ev: dict, staff_id: str, today: date) -> Todo:
    """One booking to confirm. Each fact once: the day goes in `when` ("today"), the hours and place in the
    detail ("9:00 AM–11:00 AM · The Ranch")."""
    d = pd.Timestamp(ev["start"]).date()
    return Todo(key=f"shift-{ev['event_id']}-{staff_id}", title=f"Confirm {_named(ev)}", detail=_event_line(ev),
                due=pd.Timestamp(ev["start"]).to_pydatetime(), when=day_words(d, today), urgency=urgency(d, today),
                icon="date", action="confirm", event_ids=(ev["event_id"],), staff_id=staff_id)


def _day_label(d: date, today: date) -> str:
    """'today', 'tomorrow' or 'Thu Dec 24' (the day a To do row asks about)."""
    days = (d - today).days
    return "today" if days == 0 else ("tomorrow" if days == 1 else f"{d:%a %b} {d.day}")


def _day_row(evs: list[dict], staff_id: str, today: date) -> Todo:
    """One day's bookings in one ask (owner question 2, Dec 23, 2026: staff confirm the day): "Confirm Thu Dec 24:
    your shift and 3 lessons" (counts.day_groups: a shift and the bookings inside its time are one ask), with Confirm
    all for them; the first one's time in `when`, their names in the detail."""
    d = pd.Timestamp(evs[0]["start"]).date()
    frame = pd.DataFrame(evs)
    groups = counts.day_groups(frame, "", d)
    by_id = {str(e["event_id"]): e for e in evs}
    ids = tuple(i for g in groups for i in g["ids"])
    first = min(evs, key=lambda e: pd.Timestamp(e["start"]))
    when = "all day" if first.get("all_day") else f"first one {rules.fmt_time(pd.Timestamp(first['start']))}"
    leads = [_named(by_id[g["lead"]]) for g in groups if g["lead"] in by_id]
    detail = "; ".join(leads[:2]) + (f" and {len(leads) - 2} more" if len(leads) > 2 else "")
    return Todo(key=f"day-{staff_id}-{d.isoformat()}",
                title=f"Confirm {_day_label(d, today)}: {counts.day_words(groups)}", detail=detail,
                due=pd.Timestamp(first["start"]).to_pydatetime(), when=when, urgency=urgency(d, today),
                count=len(ids), icon="date", action="confirm_all", page="my", label="See them",
                params={"day": d.isoformat()}, event_ids=ids, staff_id=staff_id)


def _shifts(ctx, staff_id: str, now: datetime) -> list[Todo]:
    """One row a day (owner question 2, Dec 23, 2026: staff confirm the day): a day with one booking asks about it
    ("Confirm Archery · Morning Group", Confirm and Can't make it), a day with several asks about them together
    ("Confirm Thu Dec 24: your shift and 3 lessons", Confirm all). Two days or more add one "Confirm all" row for
    every one of them. A booking they cover for someone else asks on its own ("Cover … for Pat E.")."""
    today = now.date()
    vols = _volunteers(ctx)
    subs = _subs(ctx.plans, staff_id)
    out: list[Todo] = []
    days: dict[date, list[dict]] = {}
    for ev in to_confirm(ctx, staff_id, now).to_dict("records"):
        instead = subs.get(str(ev["event_id"]))
        if instead:
            item = _shift(ev, staff_id, today)
            item.key = f"cover-{ev['event_id']}-{staff_id}"
            item.icon = "people"
            # The day is in `when` and the hours in the detail, as for any shift: the title says whose it is.
            item.title = f"Cover {_named(ev)} for {_who(ctx, instead, vols, start=False)}"
            item.detail = f"{_event_line(ev)} · you're taking it over"
            out.append(item)
            continue
        days.setdefault(pd.Timestamp(ev["start"]).date(), []).append(ev)
    rows = [_shift(evs[0], staff_id, today) if len(evs) == 1 else _day_row(evs, staff_id, today)
            for _d, evs in sorted(days.items())]
    out += rows
    if len(rows) >= 2:
        ids = tuple(i for r in rows for i in r.event_ids)
        first, last = min(days), max(days)
        out.append(Todo(
            key=f"{ALL_DAYS}{staff_id}", title=f"Confirm all {plural(len(rows), 'day')} at once",
            detail=f"{plural(len(ids), 'booking')}, {_day_label(first, today)} to {_day_label(last, today)}",
            # Right after the first day's row (a second after it), so the shortcut is near the top.
            due=rows[0].due + timedelta(seconds=1) if isinstance(rows[0].due, datetime) else rows[0].due,
            when="", urgency=rows[0].urgency, count=len(ids), icon="date", action="confirm_all", page="my",
            label="See them", event_ids=ids, staff_id=staff_id))
    return out


def _time_off_waiting(plans: planning.Plans, staff_id: str, today: date) -> list[Todo]:
    exc = plans.availability_exceptions
    if exc is None or exc.empty:
        return []
    rows = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & (exc["status"] == "proposed")]
    days = sorted(d for d in (planning._d(x) for x in rows["day"]) if d >= today)
    if not days:
        return []
    title = (f"Time off on {_short_date(days[0])} is waiting for approval" if len(days) == 1
             else f"{plural(len(days), 'day off', 'days off')} waiting for approval")
    return [Todo(key=f"off-{staff_id}", title=title, detail="A program manager approves it on Team availability.",
                 due=days[0], when=f"first one {day_words(days[0], today)}" if len(days) > 1 else "",
                 icon="waiting", page="my", label="My schedule", info=True, count=len(days))]


def _offers(ctx, staff_id: str, now: datetime) -> list[Todo]:
    """Open shifts a manager offered this person ("Pick it up"). One someone else took first ("Taken: …") or
    that was filled another way ("Filled: …") stays, for their information, until it starts."""
    mine = offers.for_person(ctx.plans, staff_id)
    events = ctx.snap.events
    if mine.empty or events.empty:
        return []
    today = now.date()
    by_id = {e["event_id"]: e for e in events[events["event_id"].isin(set(mine["event_id"]))].to_dict("records")}
    out: list[Todo] = []
    seen: set[tuple[str, str]] = set()
    for r in mine.to_dict("records"):
        ev = by_id.get(str(r["event_id"]))
        if ev is None or pd.Timestamp(ev["start"]) <= pd.Timestamp(now) or (r["event_id"], r["kind"]) in seen:
            continue
        seen.add((r["event_id"], r["kind"]))
        if planning.on_it(ev, staff_id):
            continue  # already on it
        d = pd.Timestamp(ev["start"]).date()
        line = f"{_short_date(d)}, {_event_line(ev)}"
        due = pd.Timestamp(ev["start"]).to_pydatetime()
        if r["status"] == OFFER_OPEN and offers.still_needed(ev, r["kind"]):
            out.append(Todo(key=f"offer-{r['id']}", title=f"Pick up {_named(ev)}",
                            # The day in `when`, the hours and place in the detail (each fact once).
                            detail=f"{_event_line(ev)} · {offers.NEED_WORDS.get(r['kind'], 'needs someone')}",
                            due=due, when=day_words(d, today), urgency=urgency(d, today), icon="add", action="offer",
                            event_ids=(ev["event_id"],), staff_id=staff_id, offer_id=int(r["id"]),
                            settled=_event_line(ev)))
        elif r["status"] == OFFER_GONE:
            out.append(Todo(key=f"offer-gone-{r['id']}", title=f"Taken: {_named(ev)}",
                            detail=f"{line} · someone else picked it up first", due=due, icon="block", info=True,
                            action="details", label="Details", event_ids=(ev["event_id"],), staff_id=staff_id))
        elif r["status"] in (OFFER_OPEN, OFFER_FILLED):
            # Still open but filled another way since (a published assignment, say), or closed as filled: nobody
            # picked it up, so it isn't "Taken".
            out.append(Todo(key=f"offer-filled-{r['id']}", title=f"Filled: {_named(ev)}",
                            detail=f"{line} · filled another way, so it doesn't need anyone now", due=due,
                            icon="block", info=True, action="details", label="Details",
                            event_ids=(ev["event_id"],), staff_id=staff_id))
    return out


def _personal(ctx, now: datetime) -> list[Todo]:
    sid = ctx.view.staff_id
    if not sid:
        return []
    today = now.date()
    staff = ctx.snap.staff
    person = staff[staff["staff_id"] == sid]
    out = _offers(ctx, sid, now)
    out += _availability(ctx.plans, person.iloc[0].to_dict(), today) if not person.empty else []
    out += _shifts(ctx, sid, now)
    out += _time_off_waiting(ctx.plans, sid, today)
    return out


# ---------------------------------------------------------------------------
# For the people who plan
# ---------------------------------------------------------------------------
def _scoped(ctx) -> pd.DataFrame:
    """The events this role looks at (a program manager's programs, the volunteer team's, lodge's…)."""
    return ctx.view.scope(ctx.snap.events, ctx.snap.staff) if not ctx.snap.events.empty else ctx.snap.events


def _approvals(ctx, found: dict) -> Todo | None:
    """Weeks sent in, and hours or time off asked for one at a time, waiting for the planner's yes: the
    number Team availability, Assignments and the page menu show too (avail.to_approve)."""
    n = avail.to_approve(found)
    if not n:
        return None
    sent = [str(row.get("created_at") or "") for kind in avail.APPROVALS for _, row in found[kind]]
    oldest = min((s for s in sent if s), default="")
    since = f"waiting since {_short_date(pd.Timestamp(oldest).date())}" if oldest else ""
    return Todo(key="approve", title=f"Approve {avail.phrase(found)}",
                detail="Sent in by your team" if ctx.view.programs else "Sent in by people in every program",
                when=since, urgency=1, count=n, icon="approve", page="team", params={"tab": "approve"},
                label="Review and approve")  # a link to the page that decides, never a button that seems to


def _drafts(found: dict, today: date) -> Todo | None:
    """Drafts to publish in the planner's programs, from today on (avail.waiting; Assignments counts the same)."""
    items = found.get("drafts") or []
    if not items:
        return None
    n = len(items)
    first = pd.Timestamp(items[0][1]["start"]).date()
    return Todo(key="drafts", title=f"Publish {plural(n, 'draft')}",
                detail="Only people who plan see a draft until it's published.", due=first,
                when=_first(n, day_words(first, today)), urgency=urgency(first, today), count=n,
                icon="promote", page="assign", params={"tab": "drafts"}, label="Review drafts")


UNCONFIRMED_FROM = time(12, 0)  # the day-before row shows from noon (owner question 3, Wave 22)
UNCONFIRMED_NAMED = 3  # names in its title before "and N more"


def unconfirmed(ctx, now: datetime, team: set[str] | None) -> list[tuple[str, dict]]:
    """(staff id, their first such booking) for each staff member (`team`: My programs' people, None: anyone; never
    a volunteer, nor anyone not on the staff list) with a booking tomorrow they haven't answered yet (planning.answers),
    soonest first, then by name. As to_confirm asks: shifts, lessons and duties (planning.CONFIRM_TYPES), not a draft,
    an estimate or anything cancelled, never one during their time off."""
    tomorrow = now.date() + timedelta(days=1)
    events = _on_days(ctx.snap.events, tomorrow, tomorrow)
    if events.empty:
        return []
    events = events[events["event_type"].isin(planning.CONFIRM_TYPES)
                    & ~events["status"].isin(["estimate", "draft"])
                    & ~events["tags"].apply(lambda t: planning.DRAFT_TAG in t).astype(bool)]
    names, vols = _names(ctx), _volunteers(ctx)
    answered = planning.answers(ctx.plans)
    first: dict[str, dict] = {}
    spans: dict[str, dict] = {}
    for ev in events.sort_values("start").to_dict("records"):
        for sid in dict.fromkeys(str(x) for x in (ev.get("staff") or [])):
            if (sid in first or sid in vols or sid not in names or (team is not None and sid not in team)
                    or (str(ev["event_id"]), sid) in answered):
                continue
            if sid not in spans:
                spans[sid] = _time_off_spans(ctx.plans, sid)
            if on_time_off(ev, sid, spans[sid]):
                continue
            first[sid] = ev
    return sorted(first.items(), key=lambda kv: (pd.Timestamp(kv[1]["start"]), names.get(kv[0], "")))


def _unconfirmed(ctx, now: datetime, team: set[str] | None) -> Todo | None:
    """"2 haven't confirmed tomorrow: Pat E., Sky L.": from noon the day before (UNCONFIRMED_FROM), so silence close to
    the day becomes something to follow up. Opens Someone's schedule for the first of them on tomorrow. Roundup sends
    nothing: the planner asks them the way they usually do."""
    if now.time() < UNCONFIRMED_FROM:
        return None
    found = unconfirmed(ctx, now, team)
    if not found:
        return None
    vols = _volunteers(ctx)
    who = [_who(ctx, sid, vols) for sid, _ in found]
    tomorrow = now.date() + timedelta(days=1)
    named = ", ".join(who[:UNCONFIRMED_NAMED]) + (f" and {len(who) - UNCONFIRMED_NAMED} more"
                                                  if len(who) > UNCONFIRMED_NAMED else "")
    title = (f"{who[0]} hasn't confirmed tomorrow" if len(who) == 1
             else f"{len(who)} haven't confirmed tomorrow: {named}")
    sid = found[0][0]
    return Todo(key=f"unconfirmed-{tomorrow.isoformat()}", title=title,
                detail="Their bookings tomorrow still wait for an answer. Roundup sends nothing: ask them the way you "
                       "usually do.",
                due=pd.Timestamp(found[0][1]["start"]).to_pydatetime(),
                when=("first one " if len(who) > 1 else "") + at_words(found[0][1], now.date()),
                urgency=urgency(tomorrow, now.date()), count=len(who), icon="people", page="my",
                params={"person": sid, "day": tomorrow.isoformat()}, label=f"{who[0]}'s schedule",
                staff_id=sid)


def _declined(ctx, found: list[tuple[dict, dict]], now: datetime, volunteers: bool) -> list[Todo]:
    """Someone who can't make a shift (avail.cover): find someone else. Resolved once someone else is put on
    it after (or the person says they can make it after all). `volunteers`: the volunteer team's (never
    named)."""
    today = now.date()
    vols = _volunteers(ctx)
    out = []
    for r, ev in found:
        eid, sid = str(r["event_id"]), str(r["staff_id"])
        d = pd.Timestamp(ev["start"]).date()
        # The note is for planners only (the "confirmations" right); the volunteer team never sees it.
        note = ("" if _blank(r.get("note")) or not ctx.can("confirmations")
                else f" · note: “{str(r['note']).strip()}”")
        who = "A volunteer" if volunteers else _who(ctx, sid, vols)
        item = Todo(key=f"declined-{eid}-{sid}", title=f"Find {'another volunteer' if volunteers else 'someone else'} "
                                                       f"for {_named(ev)}",
                    detail=f"{who} can't make it{note}", due=pd.Timestamp(ev["start"]).to_pydatetime(),
                    when=at_words(ev, today), urgency=urgency(d, today), icon="needs", event_ids=(eid,))
        if volunteers:
            item.action, item.page, item.params, item.label = "page", "needs", {"tab": "volunteers"}, "Open needs"
        else:
            item.action, item.page, item.params, item.label = "assign", "assign", {"event": eid}, "Find someone"
        out.append(item)
    return out


HANDS_DAYS = 14  # hands up for bookings this far ahead ("I can take this", "I can help")


def _hands(ctx, events: pd.DataFrame, now: datetime, *, volunteers: bool) -> list[Todo]:
    """Someone said "I can take this" (or a volunteer "I can help", views/callout.hand_up) on a booking that
    still needs that and hasn't started: one row per booking, to put them on it. A volunteer is counted, never
    named. Gone once the need is filled (by them or anyone), the booking starts, they're put on it, say they
    can't make it, or take it back."""
    db = getattr(ctx, "store", None)
    if db is None or events is None or events.empty:
        return []
    up = db.rows("help_offers", status=HELP_OPEN)
    kinds = ("volunteers",) if volunteers else ("instructor", "staff")
    up = up[up["kind"].isin(kinds)] if not up.empty else up
    if up.empty:
        return []
    today = now.date()
    soon = _not_over(events, now, HANDS_DAYS)
    by_id = {str(e["event_id"]): e for e in soon[soon["start"] > pd.Timestamp(now)].to_dict("records")}
    vols = _volunteers(ctx)
    out = []
    for eid, grp in up.groupby("event_id", sort=False):
        ev = by_id.get(str(eid))
        if ev is None or not any(k in kinds for k, _, _ in needs_mod.needs_of(ev)):
            continue
        said_no = set(planning.declined_by(ev))
        ids = [s for s in dict.fromkeys(grp["staff_id"].astype(str))
               if s not in said_no and not planning.on_it(ev, s)]
        if not ids:
            continue
        d = pd.Timestamp(ev["start"]).date()
        item = Todo(key=f"hands-{eid}", title="", detail=_event_line(ev), when=day_words(d, today),
                    due=pd.Timestamp(ev["start"]).to_pydatetime(), urgency=urgency(d, today), count=len(ids),
                    event_ids=(str(eid),))
        if volunteers:
            them = "the volunteer" if len(ids) == 1 else f"the {len(ids)} volunteers"
            item.title = f"Offer {_named(ev)} to {them} who can help"
            item.icon, item.page, item.params = "volunteer", "needs", {"offer": str(eid)}
            item.label = "Offer it to them"
        else:
            if len(ids) == 1:
                item.title = f"Assign {_who(ctx, ids[0], vols, start=False)} to {_named(ev)}"
                said = f"{_who(ctx, ids[0], vols)} says they can take it"
            else:
                item.title = f"Pick who takes {_named(ev)}"
                said = f"{plural(len(ids), 'person', 'people')} say they can take it"
            item.detail = f"{said} · {item.detail}"
            item.icon, item.action, item.page, item.params, item.label = ("teach", "assign", "assign",
                                                                          {"event": str(eid)}, "Assign")
        out.append(item)
    return out


def _with_hands(declined: list[Todo], hands: list[Todo]) -> list[Todo]:
    """A shift someone can't make that someone else says they can take is one row, the hand's, saying both
    ("Pat E. can't make it · Sky L. says they can take it · 9:00 AM–11:00 AM · The Ranch")."""
    taken = {t.event_ids[0] for t in hands}
    left = {}
    for t in declined:
        if t.event_ids and t.event_ids[0] in taken:
            left.setdefault(t.event_ids[0], []).append(t.detail)
    for h in hands:
        if h.event_ids[0] in left:
            h.detail = " · ".join([*left[h.event_ids[0]], h.detail])
    return [t for t in declined if not (t.event_ids and t.event_ids[0] in taken)] + hands


def _not_over(events: pd.DataFrame, now: datetime, days: int) -> pd.DataFrame:
    """Active events not over yet that start by the end of the `days`-th day (one under way still counts)."""
    if events.empty:
        return events
    last = now.date() + timedelta(days=days - 1)
    act = rules.active(events)
    return act[(act["end"] > pd.Timestamp(now)) & (act["start"].dt.date <= last)]


def _nobody_on(ev, st) -> bool:
    """Nobody to teach it or nobody on it: "No instructor", or a duty or shift with nobody on it, which reads "Needs 1
    staff" (counts.duty_needs_staff: orange, never "No instructor"); one short of more staff ("Needs 1 more staff") has
    someone on it. A lesson whose only instructor is in a draft (readiness.DRAFT_RULE) has someone: its row is the
    drafts' "Publish"."""
    if st.key == readiness.NO_INSTRUCTOR:
        return st.rule_id != readiness.DRAFT_RULE
    return (st.rule_id == "need_staff" and "more staff" not in st.label
            and counts.duty_needs_staff(ev, st.key, st.rule_id))


def _no_instructor(ctx, events: pd.DataFrame, now: datetime, days: int, skip: set[str], *,
                   manager: bool) -> list[Todo]:
    """Lessons and programs with nobody to teach them, and duties or shifts with nobody on them. A role that
    assigns (`manager`: a program manager, Leadership) finds someone; one that can't looks (Open needs)."""
    today = now.date()
    win = _fold_ski(ctx, _not_over(events, now, days))
    if win.empty:
        return []
    # The status each card shows (ui.Context.status: a row that folds a Salesforce twin in has the more cautious
    # of the two), so this agrees with Home's red tile.
    status = getattr(ctx, "status", None)
    sts = ({e["event_id"]: status(e) for e in win.to_dict("records")} if callable(status)
           else readiness.statuses(win, _volunteers(ctx)))
    hits = [e for e in win.sort_values("start").to_dict("records")
            if _nobody_on(e, sts[e["event_id"]]) and e["event_id"] not in skip]
    lessons = [e for e in hits if e["event_type"] in TEACH_TYPES]
    others = [e for e in hits if e["event_type"] not in TEACH_TYPES]
    one = "lesson" if lessons and all(e["event_type"] == "individual lesson" for e in lessons) else "program"
    span = "today or tomorrow" if days == 2 else f"in the next {days} days"
    out = []
    for group, (noun, nouns), who, lack in ((lessons, (one, one + "s"), "an instructor", "no instructor"),
                                            (others, ("duty or shift", "duties or shifts"), "someone", "nobody on it")):
        if not group:
            continue
        d = group[0]["start"].date()
        item = Todo(key=f"noinst-{nouns}", title="", due=group[0]["start"].to_pydatetime(), urgency=urgency(d, today),
                    icon="teach" if lessons is group else "staff", count=len(group),
                    event_ids=tuple(e["event_id"] for e in group),
                    detail=_first_titles(group, today) if len(group) > 1 else _event_line(group[0]),
                    # One: the day here and its hours in the detail (each fact once).
                    when=f"first one {at_words(group[0], today)}" if len(group) > 1 else day_words(d, today))
        if manager:
            item.title = (f"Find {who} for {_named(group[0])}" if len(group) == 1
                          else f"Find {who} for {plural(len(group), noun, nouns)}")
        else:
            item.title = (f"Check {_named(group[0])}: {lack} yet" if len(group) == 1 else
                          f"Check {plural(len(group), noun, nouns)} with {'no instructor' if lessons is group else 'nobody on them'} {span}")
        if manager and len(group) == 1:
            item.action, item.page, item.params, item.label = ("assign", "assign",
                                                               {"event": group[0]["event_id"]}, "Find someone")
        elif manager:  # Open needs opens on these very bookings, each with its best fit (?ids=, needs.from_todo)
            item.page, item.label = "needs", "Find someone"
            item.params = {"ids": ",".join(str(e["event_id"]) for e in group)}
        else:
            item.page, item.label = "needs", "Open needs"
        out.append(item)
    return out


def _volunteer_spots(ctx, events: pd.DataFrame, now: datetime, *, team: bool) -> Todo | None:
    """Volunteer spots still open soon, counted as Open needs counts them "within N days" (needs.spots_soon:
    the same days, bookings and the ski team's shifts, nothing already over), and opening it on today. The
    volunteer team fills every program's spots; a program manager sees their programs' for their information
    only (listed last, not counted as a thing to do)."""
    today = now.date()
    ski = getattr(ctx.snap, "ski_volunteers", None)
    if not team and ctx.view.programs and C.PROGRAM_DEPARTMENTS["SKI"] not in ctx.view.programs:
        ski = None  # the ski team's own front- and back-of-house shifts
    found = needs_mod.spots_soon(_fold_ski(ctx, events), ski, today, now=now)
    if found.empty:
        return None
    spots, n, days = int(found["spots"].sum()), len(found), needs_mod.soon_days()
    first = found.iloc[0]["date"]
    evs = [{"start": r["start"], "title": f"{r['what']} ({r['spots']})"} for r in found.to_dict("records")]
    title = (f"Fill {plural(spots, 'volunteer spot')} within {plural(days, 'day')}" if team
             else f"{plural(spots, 'volunteer spot')} still open within {plural(days, 'day')}")
    # One booking: its day is already in `when`, so the detail is its title alone (each fact once).
    what = _named(evs[0]) if n == 1 else _first_titles(evs, today)
    return Todo(key="vol-spots", title=title, detail=what
                + ("" if team else " · the volunteer team fills them in HandsOn Connect or offers the urgent ones "
                   "on Home"),
                due=first, when=_first(n, day_words(first, today)),
                urgency=urgency(first, today), count=spots,
                icon="volunteer", page="needs", params={"tab": "volunteers", "day": today.isoformat()},
                label="Open needs", event_ids=tuple(dict.fromkeys(e for e in found["event_id"] if e)),
                info=not team)


def _follow_up(ctx, audience: str, team: set[str] | None, today: date) -> list[Todo]:
    """People who haven't answered an availability request that's due within a week (or late)."""
    reqs = ctx.plans.availability_requests
    if reqs is None or reqs.empty:
        return []
    progs = list(ctx.view.programs)
    out = []
    for req in reqs[(reqs["status"] == "open") & (reqs["audience"] == audience)].to_dict("records"):
        dept = str(req.get("department") or "").strip()
        if progs and dept and dept not in progs:
            continue
        due = planning._d(req["due_day"])
        if (due - today).days > FOLLOW_UP_DAYS or planning._d(req["last_day"]) < today:
            continue
        volunteers = audience == "volunteers"
        table = avail.status_table(ctx.plans, ctx.snap.staff, req, names=not volunteers)
        if team is not None and not table.empty:
            table = table[table["staff_id"].isin(team)]
        p = avail.progress(table)
        if not p["missing"]:
            continue
        missing = table[table["status"].isin(["missing", "declined"])]
        if volunteers:
            title = f"Remind {plural(p['missing'], 'volunteer')} to send availability"
            detail = f"{req['title']} · {p['sent']} of {p['total']} sent · send the reminder from HandsOn Connect"
        else:
            title = f"Follow up with {plural(p['missing'], 'person', 'people')} about {req['title']}"
            names = [people.short_name(n) for n in missing["Person"]]
            detail = (f"{p['sent']} of {p['total']} sent · not yet: {', '.join(names[:3])}"
                      + (f" and {len(names) - 3} more" if len(names) > 3 else ""))
        out.append(Todo(key=f"follow-{req['id']}", title=title, detail=detail, due=due, when=due_words(due, today),
                        urgency=urgency(due, today), count=p["missing"], icon="requests", page="team",
                        label="See who" if not volunteers else "Team availability"))
    return out


def _conflicts(v: pd.DataFrame, today: date, key: str, title: str, detail: str = "") -> Todo | None:
    """This week's conflicts in one row. Review opens Conflicts on the same week (counts.this_week: today to Sunday),
    to review, every rule (?range=week&mine=1; from and to too, for a Conflicts page that reads those,
    conflicts._from_address), where its bottom line counts the ones yours to decide."""
    if v.empty:
        return None
    first = _first_due(v, today)
    week_first, sunday = counts.this_week(today)
    return Todo(key=key, title=title, detail=detail or _rule_counts(v), due=first,
                when=f"first one {day_words(first, today)}" if len(v) > 1 else day_words(first, today),
                urgency=urgency(first, today), count=len(v), icon="warning", page="conflicts", label="Review",
                params={"range": "week", "mine": "1", "from": week_first.isoformat(), "to": sunday.isoformat()},
                event_ids=tuple(dict.fromkeys(i for ids in v["event_ids"] for i in ids)))


def file_waits(ctx, violations: pd.DataFrame, now: datetime, dismissed=frozenset()) -> tuple[list[Todo], set[str]]:
    """The conflicts this role decides (rulesettings.yours, as _yours) on an Equestrian session-sheet lesson (source
    equestrian_schedule) from today through the next FILE_DAYS days: the volunteer file (Prepare files, built from
    those lessons) waits on each. One row per hit, "Settle Tue Dec 29: Bramble is on two lessons at once", that opens
    Conflicts on its day, yours to decide (as _conflicts links); and the hits' keys, which "Decide N conflicts this
    week" then leaves out, so each hit counts once. Worked out from the hits: nothing is stored."""
    from .exports import common as files
    today = now.date()
    if violations is None or violations.empty or ctx.snap.events.empty:
        return [], set()
    sheet = set(ctx.snap.events.loc[ctx.snap.events["source"] == "equestrian_schedule", "event_id"])
    if not sheet:
        return [], set()
    by_id = _by_id(ctx)
    v = counts.open_conflicts(violations, by_id, ctx.snap.staff, first=today,
                              last=today + timedelta(days=FILE_DAYS - 1), to_decide=True, skip=dismissed,
                              yours=(ctx.view.role, ctx.view.programs))
    if v.empty:
        return [], set()
    v = v[v["event_ids"].apply(lambda e: bool(sheet & set(e)))]
    out = []
    for r in v.sort_values("date").to_dict("records"):
        on = sorted(pd.Timestamp(by_id[i]["start"]).date() for i in r["event_ids"] if i in sheet and i in by_id)
        day = on[0] if on else _date(r["date"])
        if day is None or day < today:
            continue
        what = files.hit_words(r, by_id, ctx.snap.staff)
        out.append(Todo(key=f"conflicts-file-{r['key']}", title=f"Settle {files.day_words(day)}: {what}",
                        detail="The volunteer file waits on it.", due=day, when="",  # the day is in the title
                        urgency=urgency(day, today), icon="warning", page="conflicts", label="Review",
                        params={"mine": "1", "from": day.isoformat(), "to": day.isoformat()},
                        event_ids=tuple(r["event_ids"])))
    return out, {t.key.removeprefix("conflicts-file-") for t in out}


def _manager(ctx, now: datetime, dismissed) -> list[Todo]:
    today = now.date()
    scoped = _scoped(ctx)
    waiting = avail.waiting_for(ctx, now)
    out = [t for t in (_approvals(ctx, waiting) if ctx.can("approve") else None, _drafts(waiting, today))
           if t is not None]
    found = _with_hands(_declined(ctx, waiting["cover"], now, volunteers=False),
                        _hands(ctx, scoped, now, volunteers=False))
    out += found
    skip = {i for t in found for i in t.event_ids}
    out += _no_instructor(ctx, scoped, now, NO_INSTRUCTOR_DAYS, skip, manager=True)
    spots = _volunteer_spots(ctx, scoped, now, team=False)
    out += [spots] if spots else []
    out += _follow_up(ctx, "instructors", avail.team(ctx.snap.staff, ctx.view.programs), today)
    late = _unconfirmed(ctx, now, avail.team(ctx.snap.staff, ctx.view.programs))
    out += [late] if late else []
    seen = ctx.view.scope_violations(ctx.violations, scoped, ctx.snap.staff)
    waits, waited = file_waits(ctx, seen, now, dismissed)
    out += waits
    v = week_conflicts(ctx, seen, today, dismissed)
    v = v[~v["key"].isin(waited)] if waited and not v.empty else v  # each hit once: its own row says it
    found_c = _conflicts(v, today, "conflicts", f"Decide {plural(len(v), 'conflict')} this week")
    out += [found_c] if found_c else []
    return out


def _leadership(ctx, now: datetime, dismissed) -> list[Todo]:
    """What a program manager is asked, for every program (Leadership assigns, publishes and approves as one does,
    store.RIGHTS, Dec 21, 2026): what waits for its yes, drafts to publish and a shift someone can't make. Then
    the exceptions only Leadership can approve and the rest of this week's conflicts it decides (a program
    manager's rules, every program; a vehicle, a room or a volunteer spot waits on its own team), and lessons
    with nobody to teach them, only today and tomorrow: every program's whole week would bury the rest."""
    today = now.date()
    waits, waited = file_waits(ctx, ctx.violations, now, dismissed)
    v = week_conflicts(ctx, ctx.violations, today, dismissed)
    v = v[~v["key"].isin(waited)] if waited and not v.empty else v  # each hit once: its own row says it
    waiting = avail.waiting_for(ctx, now)  # every program: Leadership has no My programs
    out = [t for t in (_approvals(ctx, waiting) if ctx.can("approve") else None,
                       _drafts(waiting, today) if ctx.can("publish") else None) if t is not None]
    plans = ctx.can("assignments")
    covered = (_with_hands(_declined(ctx, waiting["cover"], now, volunteers=False),
                           _hands(ctx, ctx.snap.events, now, volunteers=False)) if plans else [])
    out += covered
    late = _unconfirmed(ctx, now, None) if plans else None  # every program: Leadership has no My programs
    out += [late] if late else []
    out += waits
    if not v.empty:
        mine = v["rule_id"].map(lambda r: getattr(catalog.rule(r), "exception_approver", "") == "Leadership")
        ask, rest = v[mine.astype(bool)], v[~mine.astype(bool)]
        ask = weeks_still_open(ask, ctx.snap.events, ctx.snap.staff, now)  # a week that's over can't change
        found = _conflicts(ask, today, "lead-approve",
                           f"Decide on {plural(len(ask), 'exception')} only Leadership can approve")
        out += [found] if found else []
        depts = dict(zip(ctx.snap.events["event_id"], ctx.snap.events["department"]))
        by_dept = rest["event_ids"].map(lambda e: depts.get(e[0], "") if len(e) else "").replace("", "Other")
        per = by_dept.value_counts()
        # Each program kept with its count by a no-break space: "Ski & Snowboard 3" never leaves its 3 alone.
        detail = " · ".join(d + "\u00a0" + str(n) for d, n in per.head(4).items()) + (
            f" · {plural(len(per) - 4, 'more program')}" if len(per) > 4 else "")
        found = _conflicts(rest, today, "conflicts", f"Decide {plural(len(rest), 'conflict')} this week", detail)
        out += [found] if found else []
    out += _no_instructor(ctx, ctx.snap.events, now, 2, {i for t in covered for i in t.event_ids}, manager=plans)
    return out


def _hoc_file(ctx, events: pd.DataFrame, today: date) -> Todo | None:
    """The HandsOn Connect file, when the Equestrian sheet changed since the last one was made (or none
    has been made) and the sheet's lessons need volunteers this week."""
    eq = _on_days(events, today, today + timedelta(days=6))
    eq = eq[eq["source"] == "equestrian_schedule"] if not eq.empty else eq
    found = needs_mod.open_needs(eq) if not eq.empty else eq
    if found.empty or not (found["kind"] == "volunteers").any():
        return None
    made = ctx.store.rows("export_batches") if getattr(ctx, "store", None) is not None else pd.DataFrame()
    made = made[made["kind"] == "hoc"] if not made.empty else made
    sheet = _stamp(getattr(ctx.snap, "eq_imported_at", "") or getattr(ctx.snap, "refreshed_at", ""))
    if not made.empty:
        last = _stamp(made["built_at"].max())
        if sheet is None or last is None or last >= sheet:
            return None
        detail = f"The Equestrian sheet changed since the last file ({_short_date(last.date())})."
    else:
        detail = "No file made yet for this week's Equestrian volunteer spots."
    return Todo(key="hoc", title="Make the HandsOn Connect file", detail=detail, urgency=1, icon="volunteer",
                page="prepare", label="Prepare files")


def _volunteer_team(ctx, now: datetime) -> list[Todo]:
    today = now.date()
    out = []
    # Every program's spots, as Open needs lists them: the volunteer team fills them all.
    spots = _volunteer_spots(ctx, ctx.snap.events, now, team=True)
    out += [spots] if spots else []
    out += _with_hands(_declined(ctx, avail.cover(ctx.plans, ctx.snap.events, now, volunteer_ids=_volunteers(ctx),
                                                  volunteers=True), now, volunteers=True),
                       _hands(ctx, ctx.snap.events, now, volunteers=True))
    # (Nothing to approve: a volunteer's availability is an offer and needs no approval, store.SELF_APPROVED.)
    out += _follow_up(ctx, "volunteers", None, today)
    hoc = _hoc_file(ctx, ctx.snap.events, today)
    out += [hoc] if hoc else []
    return out


def on_hold(events: pd.DataFrame, first: date) -> pd.DataFrame:
    """Bookings on hold or requested that start from `first` through the next HOLD_DAYS days, soonest first:
    what To do asks Lodge & operations and Group reservations to follow up on, and what Home's tile counts."""
    found = _on_days(events, first, first + timedelta(days=HOLD_DAYS - 1))
    return found[found["status"].isin(HOLD_STATUSES)].sort_values("start") if not found.empty else found


def turnover_words(days: list[dict]) -> str:
    """A lodge turnover row's detail: '1 check-in', '2 check-outs, 1 check-in' for one day (its day is the row's
    `when`; each fact once), each day first with several: 'Sun Dec 27: 1 check-in · Mon Dec 28: 2 check-outs'.
    Never '0 out, 1 in' (cp3a #22)."""
    def one(r: dict) -> str:
        bits = [plural(int(r[k]), word) for k, word in (("out", "check-out"), ("in", "check-in")) if int(r[k] or 0)]
        return ", ".join(bits)
    if len(days) == 1:
        return one(days[0])
    return " · ".join(f"{_short_date(r['day'])}: {one(r)}" for r in days)


def _operations(ctx, now: datetime, dismissed) -> list[Todo]:
    """Lodge & operations and Group reservations. A double-booked vehicle or room, or a booking in a closed room, is
    Lodge & operations' to decide (rulesettings.yours): Group reservations runs no rule of its own."""
    today = now.date()
    scoped = _scoped(ctx)
    v = week_conflicts(ctx, ctx.view.scope_violations(ctx.violations, scoped, ctx.snap.staff), today, dismissed)
    out = []
    for rule_id, noun, icon in (("vehicle_double_booked", "vehicle", "vehicle"), ("room_double_booked", "room", "room"),
                                ("room_closed", "closed", "room")):
        hits = v[v["rule_id"] == rule_id] if not v.empty else v
        if hits.empty:
            continue
        what = hits["subject"].value_counts()
        # Closed is closed: a booking in a closed room is moved, as a double-booked room is fixed (one per booking).
        title = (f"Move {plural(len(hits), 'booking')} out of {'a closed room' if len(what) == 1 else 'closed rooms'} "
                 "this week" if rule_id == "room_closed"
                 else f"Fix {plural(len(what), f'double-booked {noun}')} this week")
        found = _conflicts(hits, today, f"double-{noun}", title,
                           " · ".join(s if n == 1 else f"{s} ({n} times)" for s, n in what.head(3).items())
                           + (f" and {len(what) - 3} more" if len(what) > 3 else ""))
        found.icon = icon
        out.append(found)
    turns = groupsplan.turnovers(ctx.snap.events, *counts.this_week(today))  # "this week": today to Sunday
    busy = turns[(turns["out"] + turns["in"]) > 0] if not turns.empty else turns
    if not busy.empty:
        first = busy.iloc[0]["day"]
        over = int(busy["over"].sum())
        detail = turnover_words(busy.head(3).to_dict("records"))
        out.append(Todo(key="turnovers", title=f"Plan {plural(len(busy), 'lodge turnover day')} this week",
                        detail=detail + (f" · {plural(over, 'day')} over housekeeping's limit" if over else ""),
                        due=first, when=_first(len(busy), day_words(first, today)), urgency=urgency(first, today),
                        count=len(busy), icon="lodge", page="programs", params={"cal": "lodge"}, label="Turnovers",
                        event_ids=tuple(dict.fromkeys(i for ids in busy["event_ids"] for i in ids))))
    holds = on_hold(scoped, today)
    if not holds.empty:
        evs = holds.to_dict("records")
        first = evs[0]["start"].date()
        # One booking: its day is already in `when`, so the detail is its title alone (each fact once).
        out.append(Todo(key="holds", title=f"Follow up on {plural(len(evs), 'booking')} on hold or requested",
                        detail=_named(evs[0]) if len(evs) == 1 else _first_titles(evs, today), due=first,
                        when=_first(len(evs), day_words(first, today)),
                        urgency=urgency(first, today), count=len(evs), icon="waiting", action="details",
                        label="See them", event_ids=tuple(e["event_id"] for e in evs)))
    return out


# ---------------------------------------------------------------------------
# One line per program for a day, under To do on Home (roundup/overview.py)
# ---------------------------------------------------------------------------
LINE_ROLES = ("Program manager", "Leadership")  # the roles that run programs: the others' tiles say their day


def program_lines(ctx, day: date, violations: pd.DataFrame | None = None, *, whole: bool = False) -> list[dict]:
    """The lines Home shows under To do, one per program (overview.program_lines): a program manager's My
    programs, each even with no lessons ("Equestrian today: no lessons"); with "Whole center" on (`whole`) or none
    picked, and for Leadership, every program with lessons that day. Other roles get none: their days are rooms,
    groups and volunteer spots, which their tiles count.

    Each booking once, as every page shows it (twins.fold), counted under the status its card shows
    (ctx.statuses, which reads who is on time off), a lesson whose only instructor is in a draft under no instructor
    ("(1 with a draft)"); Ski & Snowboard's need people counts the ski team's short shifts too (ski_shifts).
    `violations` are the open conflicts this role looks at (as Home lists them), any day: each line counts its
    day's."""
    role = ctx.view.role
    if role not in LINE_ROLES:
        return []
    mine = list(ctx.view.programs) if role == "Program manager" and not whole else []
    # A lesson over before it was staffed is no longer one to fix (overview.ENDED), as Fix first leaves it out.
    return overview.program_lines(ctx.snap.events, ctx.statuses, violations, day, mine or None,
                                  volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff, spots=ski_shifts(ctx, day),
                                  now=now_for(ctx.snap.mode, ctx.default_day))


def ski_shifts(ctx, first: date, last: date | None = None) -> pd.DataFrame | None:
    """The ski team's front- and back-of-house shifts short from `first` to `last` (one day when None), as
    needs.volunteer_spots lists them (Open needs' Volunteers tab, the ski board's Short line): what Ski & Snowboard's
    "need people" adds (overview.program_lines' `spots`). None with no volunteer shifts loaded."""
    vols = getattr(ctx.snap, "ski_volunteers", None)
    if vols is None or vols.empty:
        return None
    return needs_mod.volunteer_spots(None, vols, first, last or first)


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------
# What comes first among a planner's things to do, by the start of the item's key: a shift someone can't make,
# then a lesson with no instructor, then approvals, drafts, conflicts (and double-bookings), lodge turnovers and
# holds, follow-ups (and the HandsOn Connect file), and volunteer spots. Anything else (a person's own shifts
# and availability) after them.
KIND_ORDER = (("declined-", 0), ("hands-", 0), ("noinst-", 1), ("approve", 2), ("drafts", 3), ("unconfirmed-", 3),
              ("conflicts", 4),
              ("lead-approve", 4), ("double-", 4), ("turnovers", 5), ("holds", 5), ("follow-", 6), ("hoc", 6),
              ("vol-spots", 7))
OTHER_KINDS = 8


def _kind_rank(t: Todo) -> int:
    return next((rank for prefix, rank in KIND_ORDER if t.key.startswith(prefix)), OTHER_KINDS)


def _due_at(t: Todo) -> pd.Timestamp:
    """When it's due, to sort by: a day with no time counts as the end of that day, so a lesson at 2:15 PM
    today comes before something due "today"."""
    if t.due is None:
        return pd.Timestamp.max
    if isinstance(t.due, datetime):
        return pd.Timestamp(t.due)
    if isinstance(t.due, date):
        return pd.Timestamp(datetime.combine(t.due, time.max))
    return pd.Timestamp(t.due)


def _sort_key(t: Todo):
    """Most urgent first (today's and late ones), then the rest; within each, a shift offered to the person
    comes first (first come, first served), then by kind (KIND_ORDER: a shift someone can't make or a lesson
    with no instructor before anyone else's job), then by how soon. Information last."""
    return (t.info, t.urgency > 0, t.action != "offer", _kind_rank(t), t.urgency, _due_at(t), t.title)


def items(ctx, now: datetime | None = None, dismissed=frozenset()) -> list[Todo]:
    """Everything the current "View as" role has to do, most urgent first (information last).

    `ctx` is a ui.Context (or anything with snap, violations, view, plans and default_day); `dismissed`
    holds the keys of rule hits dismissed in this browser session."""
    role = ctx.view.role
    now = now or now_for(ctx.snap.mode, ctx.default_day)
    if role in PERSONAL:
        found = _personal(ctx, now)
    elif role == "Program manager":
        found = _manager(ctx, now, dismissed)
    elif role == "Leadership":
        found = _leadership(ctx, now, dismissed)
    elif role == "Volunteer team":
        found = _volunteer_team(ctx, now)
    elif role in ("Lodge & operations", "Group reservations"):
        found = _operations(ctx, now, dismissed)
    else:
        found = []
    return sorted(found, key=_sort_key)


def work(todos: list[Todo]) -> list[Todo]:
    """The things to do the headline counts, and so To do's "Show all N" (cp3a #48): never a row for information,
    never "Confirm all N days at once", a shortcut for rows already counted."""
    return [t for t in todos if not t.info and not t.key.startswith(ALL_DAYS)]


def headline(todos: list[Todo]) -> str:
    """'You have 4 things to do. First: send your availability for January, due Fri Dec 18.'"""
    work_ = work(todos)
    if not work_:
        return "Nothing to do. You're all set."
    first = work_[0]
    title = first.title[:1].lower() + first.title[1:]  # every title starts with a verb: "Send …", "Confirm …"
    when = f", {first.when}" if first.when else ""
    return f"You have {plural(len(work_), 'thing')} to do. First: {title}{when}."


def _last_loaded(ctx) -> date | None:
    """The last day the loaded schedule covers (the snapshot's window, else its last booking)."""
    window = getattr(ctx.snap, "window", None) or (None, None)
    last = window[1] if len(window) > 1 else None
    try:
        if last:
            return pd.Timestamp(last).date()
    except (ValueError, TypeError):
        pass
    events = ctx.snap.events
    return None if events.empty else pd.Timestamp(events["end"].max()).date()


def next_event(ctx, now: datetime | None = None) -> dict | None:
    """The next booking on a person's own schedule that hasn't started (never time off), or None. A spot a
    volunteer picked up counts (planning.on_mask), as everywhere else."""
    if ctx.view.role not in PERSONAL or not ctx.view.staff_id or ctx.snap.events.empty:
        return None
    now = now or now_for(ctx.snap.mode, ctx.default_day)
    mine = rules.active(ctx.snap.events)
    mine = mine[(mine["start"] >= pd.Timestamp(now)) & planning.on_mask(mine, ctx.view.staff_id)
                & (mine["event_type"] != "time off")].sort_values("start")
    return None if mine.empty else mine.iloc[0].to_dict()


def next_up(ctx, now: datetime | None = None) -> str:
    """For the empty list: the next thing on a person's own schedule (next_event; '' for the people who plan)."""
    if ctx.view.role not in PERSONAL or not ctx.view.staff_id or ctx.snap.events.empty:
        return ""
    now = now or now_for(ctx.snap.mode, ctx.default_day)
    ev = next_event(ctx, now)
    if ev is None:
        last = _last_loaded(ctx)
        return f"Nothing else booked through {last:%a %b} {last.day}." if last else "Nothing else booked."
    return f"Next on your schedule: {_named(ev)}, {at_words(ev, now.date())}."
