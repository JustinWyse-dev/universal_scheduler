"""Home's "To do" list: what each person has to do, worked out from what's already loaded (pure; no
Streamlit, nothing written).

Each role gets the few things that are theirs, most urgent first:

- **Staff member, Volunteer**: an open shift a manager offered them (near the top: "Pick it up", then
  confirm; roundup/offers.py), send availability they've been asked for (or send it again when it was
  sent back), confirm the shifts in the next two weeks or say they can't make one, cover a shift they
  were asked to take over, and for their information: time off they asked for that's still waiting, and
  an offered shift someone else took first.
- **Program manager** (their programs; every program when none are picked): availability answers to
  approve, drafts to publish, someone who can't make a shift (find someone else), lessons with nobody to
  teach them in the next 7 days, volunteer spots still open in the next 3 days, people who haven't
  answered an availability request that's nearly due, and conflicts this week.
- **Leadership**: conflicts only Leadership can approve as an exception, the rest of this week's
  conflicts, and lessons with no instructor today and tomorrow.
- **Volunteer team**: volunteer spots open in the next 3 days, a volunteer who can't make a shift (never
  named), volunteers who haven't sent availability, and the HandsOn Connect file when the Equestrian
  sheet changed since the last one.
- **Lodge & operations, Group reservations**: double-booked vehicles and rooms this week, lodge turnover
  days, and bookings on hold or requested.

Every item says what to do in a few words, when it's due ("due today", "due Fri, Jan 8", "2 days late"),
and where to do it: a page, the Assign pop-up for one event, or Confirm and Can't make it right on Home
(store.Store.confirm_shift writes the answer).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import avail, catalog, groupsplan, offers, people, planning, readiness, rules, skisync
from . import config as C
from . import needs as needs_mod
from .store import OFFER_GONE, OFFER_OPEN

SHIFT_DAYS = C.MY_SCHEDULE_DAYS   # shifts to confirm: the next two weeks, as My schedule shows
NO_INSTRUCTOR_DAYS = 7            # a program manager's lessons with nobody to teach them
VOLUNTEER_DAYS = 3                # volunteer spots still open soon
FOLLOW_UP_DAYS = 7                # follow up on availability from a week before it's due
HOLD_DAYS = 14                    # bookings on hold or requested, coming up
SHOWN = 5                         # rows Home shows before "Show all"
PERSONAL = ("Staff member", "Volunteer")
PLANNERS = ("Leadership", "Program manager", "Volunteer team", "Lodge & operations", "Group reservations")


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


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _short_date(d: date) -> str:
    return f"{d:%a}, {d:%b} {d.day}"


def day_words(d: date, today: date) -> str:
    """'today', 'tomorrow' or 'Mon, Dec 21'."""
    days = (d - today).days
    return "today" if days == 0 else ("tomorrow" if days == 1 else _short_date(d))


def due_words(due: date, today: date) -> str:
    """'due today', 'due tomorrow', 'due Fri, Jan 8' or '2 days late'."""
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
    """'tomorrow, 8:30 AM', 'Mon, Dec 21, 3:45 PM' or 'today, all day'."""
    start = pd.Timestamp(ev["start"])
    return f"{day_words(start.date(), today)}, " + ("all day" if ev.get("all_day") else rules.fmt_time(start))


def _first(n: int, words: str) -> str:
    """'today' for one thing, 'first one today' for several."""
    return f"first one {words}" if n > 1 else words


def _event_line(ev) -> str:
    """'8:30 AM–4:00 PM · Main Lodge'."""
    bits = ["all day" if ev.get("all_day") else rules.fmt_range(ev["start"], ev["end"])]
    where = ", ".join(x for x in [ev.get("location") or "", *(ev.get("rooms") or [])] if x)
    return " · ".join([*bits, where] if where else bits)


def _first_titles(evs: list[dict], today: date, limit: int = 2) -> str:
    """'Thu, Dec 17 · IC - Winter Session 1; Fri, Dec 18 · Barn chores and 3 more'."""
    bits = [f"{day_words(pd.Timestamp(e['start']).date(), today)} · {e['title']}" for e in evs[:limit]]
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


def _who(ctx, staff_id: str, vols: set[str]) -> str:
    """'Pat E.', or 'A volunteer' (volunteers are never named to others)."""
    if staff_id in vols:
        return "A volunteer"
    return people.short_name(_names(ctx).get(staff_id, staff_id))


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
    """Each ski lesson once (the sheet's row, not its Salesforce copy)."""
    dup = getattr(ctx, "ski_duplicates", None)
    if dup is None:
        dup = skisync.duplicate_ids(ctx.snap.events)
    return events[~events["event_id"].isin(dup)] if dup and not events.empty else events


def _this_week(v: pd.DataFrame, today: date) -> pd.DataFrame:
    """Hits from today to a week from now. A rule that judges a whole week is dated on its Monday: this
    week's still counts."""
    if v.empty:
        return v
    last = today + timedelta(days=6)
    days = v["date"].apply(_date)
    weekly = v["rule_id"].isin(rules.WEEKLY_RULES)
    soon = (days >= today) & (days <= last)
    this = weekly & (days >= rules.week_start(today)) & (days <= last)
    return v[soon | this]


def _open_conflicts(v: pd.DataFrame, dismissed) -> pd.DataFrame:
    if v is None or v.empty:
        return pd.DataFrame(columns=rules.VIOLATION_COLUMNS)
    return v[(v["severity"] == "conflict") & ~v["key"].isin(set(dismissed))]


def _rule_counts(v: pd.DataFrame, limit: int = 3) -> str:
    """'Room double-booked (3) · Weekly hours (1)'."""
    counts = v["rule"].value_counts()
    bits = [f"{name} ({n})" for name, n in counts.head(limit).items()]
    more = f" · {plural(len(counts) - limit, 'more kind')}" if len(counts) > limit else ""
    return " · ".join(bits) + more


def _first_due(v: pd.DataFrame, today: date) -> date:
    return max(min(v["date"].apply(_date)), today)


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
        out.append(Todo(
            key=f"avail-{req['id']}", icon="requests", page="my-availability",
            title=f"Send your availability {'again ' if again else ''}for {_period_name(req)}",
            detail=f"{req['title']} · {avail.period_text(req)}" + (" · the last one was sent back" if again else ""),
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


def to_confirm(ctx, staff_id: str, now: datetime) -> pd.DataFrame:
    """The person's shifts, lessons and duties in the next two weeks that haven't started and that they
    haven't answered yet, soonest first."""
    events = ctx.snap.events
    if events.empty or not staff_id:
        return events.iloc[0:0]
    mine = _upcoming(events, now, SHIFT_DAYS)
    mine = mine[mine["staff"].apply(lambda s: staff_id in s).astype(bool)
                & mine["event_type"].isin(planning.CONFIRM_TYPES)
                & ~mine["status"].isin(["estimate", "draft"])
                & ~mine["tags"].apply(lambda t: planning.DRAFT_TAG in t).astype(bool)]
    answered = planning.answers(ctx.plans)
    mine = mine[mine["event_id"].map(lambda e: (str(e), staff_id) not in answered).astype(bool)]
    return mine.sort_values(["start", "title"])


def _shift(ev: dict, staff_id: str, today: date) -> Todo:
    d = pd.Timestamp(ev["start"]).date()
    return Todo(key=f"shift-{ev['event_id']}-{staff_id}", title=f"Confirm {ev['title']}", detail=_event_line(ev),
                due=pd.Timestamp(ev["start"]).to_pydatetime(), when=at_words(ev, today), urgency=urgency(d, today),
                icon="date", action="confirm", event_ids=(ev["event_id"],), staff_id=staff_id)


def _shifts(ctx, staff_id: str, now: datetime) -> list[Todo]:
    """Today's and tomorrow's one by one; later ones a week at a time ("Confirm 3 shifts next week")."""
    today = now.date()
    vols = _volunteers(ctx)
    subs = _subs(ctx.plans, staff_id)
    out: list[Todo] = []
    weeks: dict[date, list[dict]] = {}
    for ev in to_confirm(ctx, staff_id, now).to_dict("records"):
        d = ev["start"].date()
        instead = subs.get(str(ev["event_id"]))
        if instead:
            item = _shift(ev, staff_id, today)
            item.key = f"cover-{ev['event_id']}-{staff_id}"
            item.icon = "people"
            item.title = f"Cover {d:%a %b} {d.day}, {at_words(ev, today).split(', ')[-1]} {ev['title']} for {_who(ctx, instead, vols)}"
            item.detail = f"{_event_line(ev)} · you're taking it over"
            out.append(item)
        elif d <= today + timedelta(days=1):
            out.append(_shift(ev, staff_id, today))
        else:
            weeks.setdefault(rules.week_start(d), []).append(ev)
    this_week = rules.week_start(today)
    for week, evs in sorted(weeks.items()):
        if len(evs) == 1:
            out.append(_shift(evs[0], staff_id, today))
            continue
        span = ("later this week" if week == this_week else "next week" if week == this_week + timedelta(days=7)
                else f"the week of {week:%b} {week.day}")
        first = evs[0]["start"]
        out.append(Todo(
            key=f"shifts-{staff_id}-{week}", title=f"Confirm {len(evs)} shifts {span}",
            detail=_first_titles(evs, today), due=pd.Timestamp(first).to_pydatetime(),
            when=f"first one {at_words(evs[0], today)}", urgency=urgency(first.date(), today), count=len(evs),
            icon="date", action="confirm_all", page="my", label="See them",
            event_ids=tuple(e["event_id"] for e in evs), staff_id=staff_id))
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
    """Open shifts a manager offered this person ("Pick it up"). One someone else took first (or that was
    filled another way) stays, for their information, until it starts."""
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
        if staff_id in (ev.get("staff") or []):
            continue  # already on it
        d = pd.Timestamp(ev["start"]).date()
        line = f"{_short_date(d)}, {_event_line(ev)}"
        due = pd.Timestamp(ev["start"]).to_pydatetime()
        if r["status"] == OFFER_OPEN and offers.still_needed(ev, r["kind"]):
            out.append(Todo(key=f"offer-{r['id']}", title=f"Pick up {ev['title']}",
                            detail=f"{line} · {offers.NEED_WORDS.get(r['kind'], 'needs someone')}", due=due,
                            when=at_words(ev, today), urgency=urgency(d, today), icon="add", action="offer",
                            event_ids=(ev["event_id"],), staff_id=staff_id, offer_id=int(r["id"])))
        elif r["status"] in (OFFER_OPEN, OFFER_GONE):
            out.append(Todo(key=f"offer-gone-{r['id']}", title=f"Taken: {ev['title']}",
                            detail=f"{line} · someone else picked it up first", due=due, icon="block", info=True,
                            action="details", label="Details", event_ids=(ev["event_id"],), staff_id=staff_id))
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


def _team(ctx) -> set[str]:
    """A program manager's people (everyone when no programs are picked)."""
    staff = ctx.snap.staff
    progs = list(ctx.view.programs)
    return set(staff.loc[staff["department"].isin(progs), "staff_id"]) if progs else set(staff["staff_id"])


def _waiting_approval(ctx, team: set[str]) -> Todo | None:
    """Weeks sent in, and hours or time off asked for one at a time, waiting for a program manager."""
    plans = ctx.plans
    sent: list[str] = []
    r = plans.availability_responses
    if r is not None and not r.empty:
        r = r[(r["status"] == "proposed") & r["staff_id"].isin(team)]
        sent += [str(x) for x in r.get("created_at", pd.Series(dtype=str)).fillna("")]
    for table in ("availability_patterns", "availability_exceptions"):
        df = getattr(plans, table)
        if df is None or df.empty:
            continue
        lone = df["submission_id"].fillna("").astype(str) == "" if "submission_id" in df.columns else True
        df = df[(df["status"] == "proposed") & lone & df["staff_id"].isin(team)]
        sent += [str(x) for x in df.get("created_at", pd.Series(dtype=str)).fillna("")]
    if not sent:
        return None
    oldest = min((s for s in sent if s), default="")
    since = f"waiting since {_short_date(pd.Timestamp(oldest).date())}" if oldest else ""
    return Todo(key="approve", title=f"Approve {plural(len(sent), 'availability answer')}",
                detail="Weeks and time off your team sent in", when=since, urgency=1, count=len(sent),
                icon="approve", page="team", params={"tab": "approve"}, label="Approve")


def _drafts(ctx, scoped: pd.DataFrame, today: date) -> Todo | None:
    plans = ctx.plans
    ids = set(scoped["event_id"]) if not scoped.empty else set()
    starts = dict(zip(ctx.snap.events["event_id"], ctx.snap.events["start"])) if not ctx.snap.events.empty else {}
    found: list[pd.Timestamp] = []
    a = plans.assignments
    if a is not None and not a.empty:
        for r in a[a["status"] == "draft"].to_dict("records"):
            if r["event_id"] in ids and r["event_id"] in starts:
                found.append(starts[r["event_id"]])
    d = plans.duties
    if d is not None and not d.empty:
        for r in d[d["status"] == "draft"].to_dict("records"):
            eid = f"duty-{int(r['id'])}"
            if eid in ids and eid in starts:
                found.append(starts[eid])
    found = [s for s in found if pd.Timestamp(s).date() >= today]
    if not found:
        return None
    first = min(found).date()
    return Todo(key="drafts", title=f"Publish {plural(len(found), 'draft')}",
                detail="Only people who plan see a draft until it's published.", due=first,
                when=_first(len(found), day_words(first, today)), urgency=urgency(first, today), count=len(found),
                icon="promote", page="assign", params={"tab": "drafts"}, label="Review drafts")


def _declined(ctx, scoped_ids: set[str], team: set[str], now: datetime, volunteers: bool) -> list[Todo]:
    """Someone who can't make a shift: find someone else. Resolved once someone else is put on it after
    (or the person says they can make it after all). `volunteers`: the volunteer team's (never named)."""
    plans = ctx.plans
    today = now.date()
    vols = _volunteers(ctx)
    by_id = {e["event_id"]: e for e in ctx.snap.events.to_dict("records")} if not ctx.snap.events.empty else {}
    a = plans.assignments
    out = []
    for r in planning.declines(plans).to_dict("records"):
        eid, sid = str(r["event_id"]), str(r["staff_id"])
        ev = by_id.get(eid)
        if ev is None or pd.Timestamp(ev["start"]) < pd.Timestamp(now) or (sid in vols) != volunteers:
            continue
        if not volunteers and eid not in scoped_ids and sid not in team:
            continue
        if a is not None and not a.empty:
            later = a[(a["event_id"] == eid) & (a["kind"] == "staff") & (a["value"] != sid)
                      & a["status"].isin(["draft", "published"])
                      & (a["created_at"].astype(str) >= str(r.get("created_at") or ""))]
            if not later.empty:
                continue
        d = pd.Timestamp(ev["start"]).date()
        # The note is for planners only (the "confirmations" right); the volunteer team never sees it.
        note = ("" if _blank(r.get("note")) or not ctx.can("confirmations")
                else f" · note: “{str(r['note']).strip()}”")
        who = "A volunteer" if volunteers else _who(ctx, sid, vols)
        item = Todo(key=f"declined-{eid}-{sid}", title=f"Find {'another volunteer' if volunteers else 'someone else'} "
                                                       f"for {ev['title']}",
                    detail=f"{who} can't make it{note}", due=pd.Timestamp(ev["start"]).to_pydatetime(),
                    when=at_words(ev, today), urgency=urgency(d, today), icon="needs", event_ids=(eid,))
        if volunteers:
            item.action, item.page, item.params, item.label = "page", "needs", {"tab": "volunteers"}, "Open needs"
        else:
            item.action, item.page, item.params, item.label = "assign", "assign", {"event": eid}, "Find someone"
        out.append(item)
    return out


def _not_over(events: pd.DataFrame, now: datetime, days: int) -> pd.DataFrame:
    """Active events not over yet that start by the end of the `days`-th day (one under way still counts)."""
    if events.empty:
        return events
    last = now.date() + timedelta(days=days - 1)
    act = rules.active(events)
    return act[(act["end"] > pd.Timestamp(now)) & (act["start"].dt.date <= last)]


def _no_instructor(ctx, events: pd.DataFrame, now: datetime, days: int, skip: set[str], *,
                   manager: bool) -> list[Todo]:
    """Lessons and programs with nobody to teach them, and duties or shifts with nobody on them. A program
    manager finds someone; Leadership looks (Open needs)."""
    today = now.date()
    win = _fold_ski(ctx, _not_over(events, now, days))
    if win.empty:
        return []
    sts = readiness.statuses(win, _volunteers(ctx))
    hits = [e for e in win.sort_values("start").to_dict("records")
            if sts[e["event_id"]].key == readiness.NO_INSTRUCTOR and e["event_id"] not in skip]
    teach_types = (*C.PROGRAM_EVENT_TYPES, "training")
    lessons = [e for e in hits if e["event_type"] in teach_types]
    others = [e for e in hits if e["event_type"] not in teach_types]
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
                    when=f"first one {at_words(group[0], today)}" if len(group) > 1 else at_words(group[0], today))
        if manager:
            item.title = (f"Find {who} for {group[0]['title']}" if len(group) == 1
                          else f"Find {who} for {plural(len(group), noun, nouns)}")
        else:
            item.title = (f"Check {group[0]['title']}: {lack} yet" if len(group) == 1 else
                          f"Check {plural(len(group), noun, nouns)} with {'no instructor' if lessons is group else 'nobody on them'} {span}")
        if manager and len(group) == 1:
            item.action, item.page, item.params, item.label = ("assign", "assign",
                                                               {"event": group[0]["event_id"]}, "Find someone")
        elif manager:
            item.page, item.label = "assign", "Find someone"
        else:
            item.page, item.label = "needs", "Open needs"
        out.append(item)
    return out


def _volunteer_spots(ctx, events: pd.DataFrame, now: datetime, *, team: bool) -> Todo | None:
    today = now.date()
    found = needs_mod.open_needs(_fold_ski(ctx, _not_over(events, now, VOLUNTEER_DAYS)))
    found = found[found["kind"] == "volunteers"] if not found.empty else found
    if found.empty:
        return None
    spots = int(found["count"].sum())
    first = found.iloc[0]["date"]
    evs = [{"start": r["start"], "title": f"{r['title']} ({r['count']})"} for r in found.to_dict("records")]
    title = (f"Fill {plural(spots, 'volunteer spot')} in the next {VOLUNTEER_DAYS} days" if team
             else f"Check {plural(spots, 'open volunteer spot')} in the next {VOLUNTEER_DAYS} days")
    return Todo(key="vol-spots", title=title, detail=_first_titles(evs, today)
                + ("" if team else " · the volunteer team fills them in HandsOn Connect"),
                due=first, when=_first(found["event_id"].nunique(), day_words(first, today)),
                urgency=urgency(first, today), count=spots,
                icon="volunteer", page="needs", params={"tab": "volunteers"}, label="Open needs",
                event_ids=tuple(dict.fromkeys(found["event_id"])))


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
            detail = f"{req['title']} · {p['sent']} of {p['total']} sent · a list of their HandsOn Connect IDs is on Team availability"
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
    if v.empty:
        return None
    first = _first_due(v, today)
    return Todo(key=key, title=title, detail=detail or _rule_counts(v), due=first,
                when=f"first one {day_words(first, today)}" if len(v) > 1 else day_words(first, today),
                urgency=urgency(first, today), count=len(v), icon="warning", page="conflicts", label="Review",
                event_ids=tuple(dict.fromkeys(i for ids in v["event_ids"] for i in ids)))


def _manager(ctx, now: datetime, dismissed) -> list[Todo]:
    today = now.date()
    scoped = _scoped(ctx)
    team = _team(ctx)
    ids = set(scoped["event_id"]) if not scoped.empty else set()
    out = [t for t in (_waiting_approval(ctx, team), _drafts(ctx, scoped, today)) if t is not None]
    found = _declined(ctx, ids, team, now, volunteers=False)
    out += found
    skip = {i for t in found for i in t.event_ids}
    out += _no_instructor(ctx, scoped, now, NO_INSTRUCTOR_DAYS, skip, manager=True)
    spots = _volunteer_spots(ctx, scoped, now, team=False)
    out += [spots] if spots else []
    out += _follow_up(ctx, "instructors", team if ctx.view.programs else None, today)
    v = _this_week(_open_conflicts(ctx.view.scope_violations(ctx.violations, scoped, ctx.snap.staff), dismissed), today)
    found_c = _conflicts(v, today, "conflicts", f"Review {plural(len(v), 'conflict')} this week")
    out += [found_c] if found_c else []
    return out


def _leadership(ctx, now: datetime, dismissed) -> list[Todo]:
    today = now.date()
    v = _this_week(_open_conflicts(ctx.violations, dismissed), today)
    out = []
    if not v.empty:
        mine = v["rule_id"].map(lambda r: getattr(catalog.rule(r), "exception_approver", "") == "Leadership")
        ask, rest = v[mine.astype(bool)], v[~mine.astype(bool)]
        found = _conflicts(ask, today, "lead-approve",
                           f"Decide on {plural(len(ask), 'exception')} only Leadership can approve")
        out += [found] if found else []
        depts = dict(zip(ctx.snap.events["event_id"], ctx.snap.events["department"]))
        by_dept = rest["event_ids"].map(lambda e: depts.get(e[0], "") if len(e) else "").replace("", "Other")
        counts = by_dept.value_counts()
        detail = " · ".join(f"{d} {n}" for d, n in counts.head(4).items()) + (
            f" · {plural(len(counts) - 4, 'more program')}" if len(counts) > 4 else "")
        found = _conflicts(rest, today, "conflicts", f"Review {plural(len(rest), 'conflict')} this week", detail)
        out += [found] if found else []
    out += _no_instructor(ctx, ctx.snap.events, now, 2, set(), manager=False)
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
    scoped = _scoped(ctx)
    out = []
    spots = _volunteer_spots(ctx, scoped, now, team=True)
    out += [spots] if spots else []
    out += _declined(ctx, set(), set(), now, volunteers=True)
    # (Nothing to approve: a volunteer's availability is an offer and needs no approval, store.SELF_APPROVED.)
    out += _follow_up(ctx, "volunteers", None, today)
    hoc = _hoc_file(ctx, ctx.snap.events, today)
    out += [hoc] if hoc else []
    return out


def _operations(ctx, now: datetime, dismissed) -> list[Todo]:
    """Lodge & operations and Group reservations."""
    today = now.date()
    scoped = _scoped(ctx)
    v = _this_week(_open_conflicts(ctx.view.scope_violations(ctx.violations, scoped, ctx.snap.staff), dismissed),
                   today)
    out = []
    for rule_id, noun, icon in (("vehicle_double_booked", "vehicle", "vehicle"), ("room_double_booked", "room", "room")):
        hits = v[v["rule_id"] == rule_id] if not v.empty else v
        if hits.empty:
            continue
        what = hits["subject"].value_counts()
        found = _conflicts(hits, today, f"double-{noun}", f"Fix {plural(len(what), f'double-booked {noun}')} this week",
                           " · ".join(s if n == 1 else f"{s} ({n} times)" for s, n in what.head(3).items())
                           + (f" and {len(what) - 3} more" if len(what) > 3 else ""))
        found.icon = icon
        out.append(found)
    turns = groupsplan.turnovers(ctx.snap.events, today, today + timedelta(days=6))
    busy = turns[(turns["out"] + turns["in"]) > 0] if not turns.empty else turns
    if not busy.empty:
        first = busy.iloc[0]["day"]
        over = int(busy["over"].sum())
        detail = " · ".join(f"{_short_date(r['day'])}: {r['out']} out, {r['in']} in" for r in busy.head(3).to_dict("records"))
        out.append(Todo(key="turnovers", title=f"Plan {plural(len(busy), 'lodge turnover day')} this week",
                        detail=detail + (f" · {plural(over, 'day')} over housekeeping's limit" if over else ""),
                        due=first, when=_first(len(busy), day_words(first, today)), urgency=urgency(first, today),
                        count=len(busy), icon="lodge", page="programs", params={"cal": "lodge"}, label="Turnovers",
                        event_ids=tuple(dict.fromkeys(i for ids in busy["event_ids"] for i in ids))))
    holds = _on_days(scoped, today, today + timedelta(days=HOLD_DAYS - 1))
    holds = holds[holds["status"].isin(["hold", "request"])].sort_values("start") if not holds.empty else holds
    if not holds.empty:
        evs = holds.to_dict("records")
        first = evs[0]["start"].date()
        out.append(Todo(key="holds", title=f"Follow up on {plural(len(evs), 'booking')} on hold or requested",
                        detail=_first_titles(evs, today), due=first, when=_first(len(evs), day_words(first, today)),
                        urgency=urgency(first, today), count=len(evs), icon="waiting", action="details",
                        label="See them", event_ids=tuple(e["event_id"] for e in evs)))
    return out


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------
def _sort_key(t: Todo):
    """Most urgent first (today's and late ones), then the rest; within each, a shift offered to the person
    comes first (first come, first served), then by how soon. Information last."""
    due = pd.Timestamp(t.due) if t.due is not None else pd.Timestamp.max
    return (t.info, t.urgency > 0, t.action != "offer", t.urgency, due, t.title)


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


def headline(todos: list[Todo]) -> str:
    """'You have 4 things to do. First: send your availability for January, due Fri, Dec 18.'"""
    work = [t for t in todos if not t.info]
    if not work:
        return "Nothing to do. You're all set."
    first = work[0]
    title = first.title[:1].lower() + first.title[1:]  # every title starts with a verb: "Send …", "Confirm …"
    when = f", {first.when}" if first.when else ""
    return f"You have {plural(len(work), 'thing')} to do. First: {title}{when}."


def next_up(ctx, now: datetime | None = None) -> str:
    """For the empty list: the next thing on a person's own schedule ('' for the people who plan)."""
    if ctx.view.role not in PERSONAL or not ctx.view.staff_id:
        return ""
    now = now or now_for(ctx.snap.mode, ctx.default_day)
    events = ctx.snap.events
    if events.empty:
        return ""
    mine = rules.active(events)
    mine = mine[(mine["start"] >= pd.Timestamp(now)) & mine["staff"].apply(lambda s: ctx.view.staff_id in s).astype(bool)
                & (mine["event_type"] != "time off")].sort_values("start")
    if mine.empty:
        return "Nothing else on your schedule in the dates loaded."
    ev = mine.iloc[0]
    return f"Next on your schedule: {ev['title']}, {at_words(ev, now.date())}."
