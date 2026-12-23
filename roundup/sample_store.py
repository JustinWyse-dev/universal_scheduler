"""The sample store's starting point (`data/sample/store_seed.json`), built from the sample schedule.

Run by `python -m roundup.sample_data`. Everything is invented and fits the sample snapshot:

- Weekly hours for everyone who works, taken from when they actually work in the sample, so the
  baseline raises nothing.
- Published duties for the week (barn chores, opening, administrivia) and a published assignment that
  staffs a lesson that needed someone.
- **Planted, so the sample has something to show:** one instructor scheduled on approved time off (the
  lesson they teach alone that day has no instructor, on time off, on every page), a horse
  booked while it's with the vet or farrier, a draft that double-books a van, a draft duty nobody has
  yet, a draft horse for a lesson short a horse, a proposed time off and a proposed change of hours
  waiting for a manager, two change requests (a capacity drop and a staff swap) to send, availability
  requests, a confirmed shift, and an instructor who can't make a group (Home's To do).
- **Planted on the ski sheet** (sample_data.SKI_SEED, in the planted week): a ski instructor who can't make
  their lesson (Who could cover then has someone in each of its three lists), and a checked-off instructor
  free then put on a lesson with no instructor, published, and another as a draft only.
- **When:** the shift answers and the published plans are stamped on the Sunday before today's week (`said_on`),
  before the sample's clock, never in the week ahead; an assignment's audit line names it (`record_id`), so a
  published one's "Changed in Roundup" mark says when it was published.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from . import config as C
from . import needs, rules
from .store import SEED_FILE

WEEK = C.SAMPLE_ANCHOR_DATE + timedelta(days=7)   # the week after the anchor (Mon Dec 14 in the sample)
MGR = "Program manager"


def _hm(t: time) -> str:
    return f"{t.hour:02d}:{t.minute:02d}"


def _floor(ts) -> time:
    return time(ts.hour, 0 if ts.minute < 30 else 30)


def _ceil(ts) -> time:
    m = ts.hour * 60 + ts.minute
    m = min(((m + 29) // 30) * 30, 23 * 60 + 30)
    return time(m // 60, m % 60)


def said_on(week: date) -> date:
    """The day the seed's shift answers and published plans are stamped: the Sunday eight days before `week`. A world
    plants in the week after today's (sampleshift.seed_file), so that Sunday is before its "as of" (midnight today)
    whatever today is, and a published plan's "Changed in Roundup" mark (C.CHANGED_MARK_DAYS) shows from Monday to
    Sunday afternoon.
    Never in the week ahead: nobody answers or publishes after the sample's clock."""
    return week - timedelta(days=8)


def _work(events: pd.DataFrame) -> pd.DataFrame:
    w = rules.explode_staff(events)
    return w[~w["all_day"].astype(bool) & (w["event_type"] != "time off")]


def build_seed(events: pd.DataFrame, staff: pd.DataFrame, window: tuple[str, str], week: date | None = None) -> dict:
    """The seed for the sample whose planted week starts on `week` (default WEEK, the committed sample's)."""
    week = week or WEEK
    seed: dict[str, list[dict]] = {k: [] for k in ("availability_patterns", "availability_exceptions", "duties",
                                                   "assignments", "horses", "horse_unavailable",
                                                   "change_requests", "volunteer_needs", "staff_levels",
                                                   "audit_log")}
    log = seed["audit_log"]
    names = dict(zip(staff["staff_id"], staff["name"]))
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    days = [week + timedelta(days=i) for i in range(5)]
    work = _work(events)
    busy = {(r["staff_id"], r["start"].date()): [] for r in work.to_dict("records")}
    for r in work.to_dict("records"):
        busy[(r["staff_id"], r["start"].date())].append((r["start"], r["end"]))

    def free(sid: str, d: date, a: time, b: time) -> bool:
        s, e = pd.Timestamp.combine(d, a), pd.Timestamp.combine(d, b)
        return all(e <= x or s >= y for x, y in busy.get((sid, d), []))

    def at(d: date, hh: int, mm: int = 0) -> str:
        return datetime.combine(d, time(hh, mm)).isoformat()

    # -- duties (published) ----------------------------------------------------
    def team(dept: str, roles=("instructor", "program specialist", "intern", "manager")) -> list[str]:
        t = staff[(staff["department"] == dept) & staff["role"].isin(roles)]
        return sorted(t["staff_id"])

    duty_rows = []
    eq = team("Equestrian")
    for i, d in enumerate(days):
        for sid in eq[i % max(len(eq), 1):] + eq[:i % max(len(eq), 1)]:
            if free(sid, d, time(7, 30), time(8, 30)):
                duty_rows.append({"title": "Barn chores", "kind": "barn", "department": "Equestrian", "day": d,
                                  "start_time": "07:30", "end_time": "08:30", "staff_id": sid,
                                  "location": "Equestrian Center", "status": "published"})
                break
    rec = team("Recreation", ("manager", "program specialist"))
    for d in days[::2]:
        for sid in rec:
            if free(sid, d, time(7, 45), time(8, 15)):
                duty_rows.append({"title": "Open the building", "kind": "opening", "department": "Recreation",
                                  "day": d, "start_time": "07:45", "end_time": "08:15", "staff_id": sid,
                                  "location": "The Ranch", "status": "published"})
                break
    interns = sorted(staff.loc[staff["role"] == "intern", "staff_id"])
    for sid in interns[:1]:
        d = days[4]
        if free(sid, d, time(15, 0), time(16, 0)):
            dept = staff.loc[staff["staff_id"] == sid, "department"].iloc[0]
            duty_rows.append({"title": "Intern administrivia", "kind": "admin", "department": dept, "day": d,
                              "start_time": "15:00", "end_time": "16:00", "staff_id": sid, "location": "The Hub",
                              "status": "published"})
    # Planted: a draft duty nobody has yet (an open need until someone takes it).
    duty_rows.append({"title": "Horse schooling", "kind": "schooling", "department": "Equestrian", "day": days[3],
                      "start_time": "09:00", "end_time": "10:00", "staff_id": "", "location": "Indoor arena",
                      "status": "draft"})
    for r in duty_rows:
        r["day"] = r["day"].isoformat()
        r["created_by_role"] = MGR
    seed["duties"] = duty_rows
    log.append({"at": at(week - timedelta(days=3), 16), "role": MGR, "action": "added", "table_name": "duties",
                "summary": f"Added {len(duty_rows) - 1} duties for the week of {week:%b} {week.day}"})

    # -- assignments: a published one that staffs a lesson that needed someone ------
    act = rules.active(events)
    week_ev = act[(act["start"].dt.date >= week) & (act["start"].dt.date <= days[-1]) & ~act["all_day"]]
    open_ = needs.open_needs(events, week, days[-1])
    assigned: list[dict] = []
    # Published: staff a lesson that needed someone.
    two_weeks = needs.open_needs(events, week, week + timedelta(days=13))
    staffing = two_weeks[two_weeks["kind"].isin(["staff", "instructor"])] if not two_weeks.empty else two_weeks
    for n in staffing.to_dict("records"):
        ev = act[act["event_id"] == n["event_id"]]
        if ev.empty or ev.iloc[0]["source"] != "outlook":
            continue
        ev = ev.iloc[0]
        cands = needs.who_is_free(events, staff, ev["start"], ev["end"], ev["program_code"])
        cands = cands[cands["status"].isin([needs.AT_WORK, needs.BETWEEN])] if not cands.empty else cands
        if cands.empty:
            continue
        sid = cands.iloc[0]["staff_id"]
        seed["assignments"].append({"event_id": ev["event_id"], "kind": "staff", "value": sid,
                                    "status": "published", "created_by_role": MGR})
        assigned.append({"staff_id": sid, "start": ev["start"], "end": ev["end"]})
        log.append({"at": at(said_on(week), 15), "role": MGR, "action": "published",
                    "table_name": "assignments", "record_id": len(seed["assignments"]),
                    "summary": f"Put {names.get(sid, sid)} on {ev['title']}"})
        break

    # -- weekly hours: from when each person really works (duties and assignments included) -----
    timed = work[~work["staff_id"].isin(vols)]
    extra = pd.DataFrame([{"staff_id": r["staff_id"], "start": pd.Timestamp(f"{r['day']} {r['start_time']}"),
                           "end": pd.Timestamp(f"{r['day']} {r['end_time']}")} for r in duty_rows if r["staff_id"]]
                         + assigned)
    spans = pd.concat([timed[["staff_id", "start", "end"]], extra], ignore_index=True)
    spans["weekday"] = spans["start"].dt.weekday
    start = window[0] or str(events["start"].min().date())
    for (sid, wd), g in spans.groupby(["staff_id", "weekday"]):
        seed["availability_patterns"].append({
            "staff_id": sid, "weekday": int(wd), "start_time": _hm(_floor(g["start"].dt.time.min())),
            "end_time": _hm(_ceil(g["end"].dt.time.max())), "effective_from": start[:10], "effective_to": None,
            "status": "approved", "proposed_by_role": MGR})
    log.append({"at": at(date.fromisoformat(start[:10]), 9), "role": MGR, "action": "added",
                "table_name": "availability_patterns",
                "summary": f"Entered weekly hours for {spans['staff_id'].nunique()} people"})

    # -- planted: someone scheduled on approved time off ------------------------
    # A Recreation lesson one instructor teaches alone on the Wednesday, their only work that day: their day
    # off leaves it with no instructor ("No instructor", on time off, on Home, the Calendar, Open needs, the TV
    # board and To do; roundup/away.py), and they stay on it, so the time-off conflict shows too. With no such
    # lesson, the first Recreation person at work that day.
    wed = days[2]
    on_wed = timed[(timed["start"].dt.date == wed)]
    jobs = on_wed.groupby("staff_id")["event_id"].nunique().to_dict()
    on_wed = on_wed[on_wed["department"] == "Recreation"].sort_values(["start", "staff_id"])
    by_id = {e["event_id"]: e for e in events.to_dict("records")}

    def taught_alone(r: dict) -> bool:
        ev = by_id[r["event_id"]]
        return (ev["event_type"] in C.PROGRAM_EVENT_TYPES and jobs.get(r["staff_id"]) == 1
                and [s for s in ev["staff"] if s not in vols] == [r["staff_id"]]
                and not any(k in ("instructor", "staff") for k, _, _ in needs.needs_of(ev, time_off=False)))

    alone = on_wed[[taught_alone(r) for r in on_wed.to_dict("records")]] if not on_wed.empty else on_wed
    on_wed = alone if not alone.empty else on_wed
    if not on_wed.empty:
        sid = on_wed.iloc[0]["staff_id"]
        seed["availability_exceptions"].append({"staff_id": sid, "day": wed.isoformat(), "start_time": None,
                                                "end_time": None, "kind": "off", "status": "approved",
                                                "proposed_by_role": "Staff member"})
        log.append({"at": at(week - timedelta(days=2), 10), "role": MGR, "action": "approved",
                    "table_name": "availability_exceptions",
                    "summary": f"Approved time off for {names.get(sid, sid)} on {wed:%a %b} {wed.day}"})
    # -- waiting for a manager: a proposed day off and a proposed change of hours -------
    people = sorted(set(spans["staff_id"]))
    if len(people) > 3:
        later = week + timedelta(days=7)
        seed["availability_exceptions"].append({"staff_id": people[1], "day": later.isoformat(), "start_time": None,
                                                "end_time": None, "kind": "off", "status": "proposed",
                                                "proposed_by_role": "Staff member"})
        seed["availability_patterns"].append({"staff_id": people[2], "weekday": 1, "start_time": "10:00",
                                              "end_time": "18:00", "effective_from": (week + timedelta(days=21)).isoformat(),
                                              "effective_to": None, "status": "proposed",
                                              "proposed_by_role": "Staff member"})
        log.append({"at": at(week, 8, 5), "role": "Staff member", "action": "proposed",
                    "table_name": "availability_exceptions",
                    "summary": f"{names.get(people[1], people[1])} asked for time off on {later:%a %b} {later.day}"})
        log.append({"at": at(week, 8, 20), "role": "Staff member", "action": "proposed",
                    "table_name": "availability_patterns",
                    "summary": f"{names.get(people[2], people[2])} proposed new Tuesday hours from "
                               f"{week + timedelta(days=21):%b} {(week + timedelta(days=21)).day}"})

    # -- more assignments ---------------------------------------------------------
    # Planted draft: a van that is already out, put on a second trip at the same time.
    vans = week_ev[week_ev["vehicles"].apply(len) > 0]
    for v in vans.to_dict("records"):
        clash = week_ev[(week_ev["start"] < v["end"]) & (week_ev["end"] > v["start"])
                        & (week_ev["vehicles"].apply(len) == 0) & (week_ev["source"] == "outlook")
                        & week_ev["event_type"].isin([*C.GROUP_EVENT_TYPES, "day group", "session"])]
        # Never the van's own trip: the rules don't count a vehicle and the group it carries as double-booked
        # (rules.same_trip; every invented organization is "Sample ...", so two of them can share a word).
        clash = clash[[not rules.same_trip(v, r) for r in clash.to_dict("records")]] if not clash.empty else clash
        if not clash.empty:
            target = clash.sort_values("start").iloc[0]
            seed["assignments"].append({"event_id": target["event_id"], "kind": "vehicle", "value": v["vehicles"][0],
                                        "status": "draft", "created_by_role": MGR})
            log.append({"at": at(week, 11), "role": MGR, "action": "added", "table_name": "assignments",
                        "record_id": len(seed["assignments"]),
                        "summary": f"Draft: {v['vehicles'][0]} on {target['title']}"})
            break
    # Draft: a horse for a lesson short a horse.
    later_needs = needs.open_needs(events, week, week + timedelta(days=13))
    horse_need = later_needs[later_needs["kind"] == "horse"] if not later_needs.empty else later_needs
    sheet_horses = sorted({h for hs in events.loc[events["source"] == "equestrian_schedule", "equipment"] for h in hs})
    for n in horse_need.to_dict("records"):
        ev = act[act["event_id"] == n["event_id"]].iloc[0]
        same = act[(act["start"] < ev["end"]) & (act["end"] > ev["start"])]
        used = {h for hs in same["equipment"] for h in hs}
        spare = [h for h in sheet_horses if h not in used]
        if spare:
            seed["assignments"].append({"event_id": ev["event_id"], "kind": "horse", "value": spare[0],
                                        "status": "draft", "created_by_role": MGR})
            log.append({"at": at(week, 11, 30), "role": MGR, "action": "added", "table_name": "assignments",
                        "record_id": len(seed["assignments"]), "summary": f"Draft: {spare[0]} for {ev['title']}"})
            break

    # -- horses -------------------------------------------------------------------
    seed["horses"].append({"name": "Juniper", "status": "active", "daily_limit": None, "weekly_limit": None})
    if sheet_horses:
        seed["horses"].append({"name": sheet_horses[-1], "status": "active", "daily_limit": 2, "weekly_limit": 8})
    log.append({"at": at(week - timedelta(days=4), 14), "role": MGR, "action": "added", "table_name": "horses",
                "summary": "Added Juniper to the horse roster"})
    eq_week = week_ev[(week_ev["source"] == "equestrian_schedule") & (week_ev["equipment"].apply(len) > 0)]
    if not eq_week.empty:
        # The week's first day with a lesson on a horse, and a horse that works only one lesson that day, so the
        # vet's visit is one conflict to fix. By start, then title: lessons that start together come in no set
        # order (the loaded events are sorted by start alone), and the pick must not follow it.
        d = eq_week["start"].min().date()
        that_day = eq_week[eq_week["start"].dt.date == d]
        uses = Counter(h for hs in that_day["equipment"] for h in hs)
        picks = sorted((ev["start"], ev["title"], h) for ev in that_day.to_dict("records")
                       for h in ev["equipment"] if uses[h] == 1)
        horse = picks[0][2] if picks else min(uses)
        seed["horse_unavailable"].append({"horse": horse, "first_day": d.isoformat(), "last_day": d.isoformat(),
                                          "reason": "Vet or farrier", "created_by_role": MGR})
        log.append({"at": at(d - timedelta(days=1), 17), "role": MGR, "action": "added",
                    "table_name": "horse_unavailable",
                    "summary": f"{horse} out on {d:%a %b} {d.day} (vet or farrier)"})

    # -- change requests waiting to go to Salesforce: a capacity drop and a staff swap on offerings --------
    offers = week_ev[(week_ev["source"] == "portal") & week_ev["capacity"].notna()
                     & (week_ev["status"] != "cancelled")].sort_values("start")
    if not offers.empty:
        booked_of = offers["booked"].fillna(0).astype(int)
        # Drop a class that still has room for everyone already booked.
        roomy = offers[(offers["capacity"] >= 4) & (offers["capacity"].astype(int) - booked_of >= 2)]
        drop = (roomy if not roomy.empty else offers).iloc[0]
        swap = offers[offers["event_id"] != drop["event_id"]].iloc[min(3, len(offers) - 2)] if len(offers) > 1 \
            else drop
        cap, booked = int(drop["capacity"]), int(drop["booked"]) if pd.notna(drop["booked"]) else 0
        teachers = sorted(staff.loc[staff["role"] != "volunteer", "name"])
        initials = "".join(f"{p[0].upper()}." for p in (teachers[0] if teachers else "A B").split())
        asks = [("Capacity drop", drop, "Capacity__c", str(cap), str(max(booked, cap - 2)), "Weather"),
                ("Staff swap", swap, "Instructor__c", "", initials, "Staffing")]
        for kind, ev, field, cur, new_value, reason in asks:
            seed["change_requests"].append({
                "type": kind, "target_object": "Offering", "target_record_id": ev["source_id"], "field": field,
                "current_value": cur, "proposed_value": new_value, "reason": reason,
                "requested_by_role": "Program manager", "requested_at": at(week - timedelta(days=1), 9),
                "status": "Proposed", "source_as_of": f"{week - timedelta(days=7)}T07:00"})
            log.append({"at": at(week - timedelta(days=1), 9), "role": "Program manager", "action": "added",
                        "table_name": "change_requests",
                        "summary": f"Asked for a {kind.lower()} on {ev['title']} ({ev['start']:%a %b} {ev['start'].day})"})
    # -- instructor levels: a few per program team, so pick lists show them (the rest are "Not set") ----------
    teach = staff[staff["role"].isin(["instructor", "program specialist"])].sort_values(["department", "name"])
    for dept, grp in teach.groupby("department"):
        for i, sid in enumerate(list(grp["staff_id"])[:3]):
            level = C.INSTRUCTOR_LEVELS[(i + 2) % len(C.INSTRUCTOR_LEVELS)]
            seed["staff_levels"].append({"staff_id": sid, "department": dept, "level": level,
                                         "set_by_role": "Program manager"})
    log.append({"at": at(week - timedelta(days=3), 8), "role": "Program manager", "action": "added",
                "table_name": "staff_levels", "summary": f"Set levels for {len(seed['staff_levels'])} instructors"})
    _seed_availability_requests(seed, staff, at, week)
    _seed_answers(seed, events, staff, at, week)
    _seed_ski(seed, events, staff, at, week)
    log.sort(key=lambda r: r["at"])
    return seed


def _seed_answers(seed: dict, events: pd.DataFrame, staff: pd.DataFrame, at, week: date = WEEK) -> None:
    """Planted shift answers, so Home's To do and My schedule have something to show. The first staff member
    on the "View as" list has confirmed their last shift of the week (the rest still wait for an answer), and
    a Recreation instructor can't make a group next week, so a program manager has someone to find."""
    seed["confirmations"] = []
    names = dict(zip(staff["staff_id"], staff["name"]))
    act = rules.active(events)
    team = staff[staff["role"] != "volunteer"].sort_values("name")
    if not team.empty:
        sid = team.iloc[0]["staff_id"]
        mine = act[act["staff"].apply(lambda s: sid in s) & act["event_type"].isin(["staff shift", *C.PROGRAM_EVENT_TYPES])
                   & (act["start"].dt.date >= week) & (act["start"].dt.date <= week + timedelta(days=6))]
        if not mine.empty:
            last = mine.sort_values("start").iloc[-1]
            seed["confirmations"].append({"event_id": last["event_id"], "staff_id": sid, "state": "confirmed",
                                          "note": None, "by_role": "Staff member", "status": "active",
                                          "created_at": at(said_on(week), 19, 40)})
            seed["audit_log"].append({"at": at(said_on(week), 19, 40), "role": "Staff member", "action": "added",
                                      "table_name": "confirmations",
                                      "summary": f"Confirmed: {last['title']} ({last['start']:%a %b} {last['start'].day})"})
    # Can't make it: a group next week that one Recreation instructor teaches alone, in no room (so it is in no
    # room double-booking), and that no rule flags.
    rec = set(staff.loc[(staff["department"] == "Recreation") & (staff["role"] == "instructor"), "staff_id"])
    groups = act[(act["department"] == "Recreation") & (act["source"] == "outlook")
                 & act["event_type"].isin(["day group", "session", "individual lesson"])
                 & (act["start"].dt.date >= week + timedelta(days=3)) & (act["start"].dt.date <= week + timedelta(days=8))
                 & (act["rooms"].apply(len) == 0)
                 & act["staff"].apply(lambda s: len(s) == 1 and s[0] in rec)]
    if not groups.empty:
        ev = groups.sort_values(["start", "event_id"]).iloc[0]
        sid = ev["staff"][0]
        seed["confirmations"].append({"event_id": ev["event_id"], "staff_id": sid, "state": "declined",
                                      "note": "I could take another shift that week", "by_role": "Staff member",
                                      "status": "active", "created_at": at(said_on(week), 18)})
        seed["audit_log"].append({"at": at(said_on(week), 18), "role": "Staff member", "action": "added",
                                  "table_name": "confirmations",
                                  "summary": f"{names.get(sid, sid)} can't make it: {ev['title']} "
                                             f"({ev['start']:%a %b} {ev['start'].day})"})


def _ski_lessons(events: pd.DataFrame, day: date, half: str) -> list[dict]:
    """The ski sheet's lessons (not cancelled) on `day` in that half day, in start and id order."""
    act = rules.active(events)
    found = act[(act["source"] == "ski_schedule") & (act["event_type"] == "individual lesson")
                & (act["start"].dt.date == day) & ~act["all_day"].astype(bool)]
    found = found[(found["start"].dt.hour < 12) == (half == "AM")]
    return found.sort_values(["start", "event_id"]).to_dict("records")


def _teacher(ev: dict, vols: set[str]) -> str:
    """The lesson's instructor's staff id: the first on it who isn't a volunteer ("" with none)."""
    return next((sid for sid in ev.get("staff") or [] if sid not in vols), "")


def _seed_ski(seed: dict, events: pd.DataFrame, staff: pd.DataFrame, at, week: date = WEEK) -> None:
    """Planted on the ski sheet's lessons in the week from `week`, each found by sample_data.SKI_SEED's weekday, half
    day and instructor (the generator plants the lessons they need in both template weeks, so every world has them):
    - callout: that instructor can't make their lesson then (no reason, no note), so it needs an instructor and Who
      could cover lists someone at the same resort, someone with a resort change and someone on the call list;
    - published: a published Roundup assignment puts that instructor, checked off and free then, on the lesson with
      no instructor that half day;
    - draft: the same, as a draft only."""
    from .sample_data import SKI_SEED
    names = dict(zip(staff["staff_id"], staff["name"]))
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    seed.setdefault("confirmations", [])

    def when(plant: dict) -> tuple[date, str, str]:
        return week + timedelta(days=plant["weekday"]), plant["half"], plant["instructor"]

    day, half, sid = when(SKI_SEED["callout"])
    lesson = next((ev for ev in _ski_lessons(events, day, half) if _teacher(ev, vols) == sid), None)
    if lesson is not None:
        said = at(said_on(week), 17, 15)  # before the sample's clock, never in the week ahead
        seed["confirmations"].append({"event_id": lesson["event_id"], "staff_id": sid, "state": "declined",
                                      "note": None, "by_role": "Staff member", "status": "active",
                                      "created_at": said})
        seed["audit_log"].append({"at": said, "role": "Staff member", "action": "added", "table_name": "confirmations",
                                  "summary": f"{names.get(sid, sid)} can't make it: {lesson['title']} "
                                             f"({lesson['start']:%a %b} {lesson['start'].day})"})
    for kind, status, said, verb in (("published", "published", at(said_on(week), 15, 30), "Put"),
                                     ("draft", "draft", at(week, 11, 45), "Draft:")):
        day, half, sid = when(SKI_SEED[kind])
        lesson = next((ev for ev in _ski_lessons(events, day, half) if not _teacher(ev, vols)), None)
        if lesson is None:
            continue
        seed["assignments"].append({"event_id": lesson["event_id"], "kind": "staff", "value": sid,
                                    "status": status, "created_by_role": MGR})
        # The store gives the seed's rows ids in order from 1, so the line names its assignment: a published one's
        # "Changed in Roundup" mark says when it was published (ui.Context.published_at).
        seed["audit_log"].append({"at": said, "role": MGR, "action": status if status == "published" else "added",
                                  "table_name": "assignments", "record_id": len(seed["assignments"]),
                                  "summary": f"{verb} {names.get(sid, sid)} on {lesson['title']}"})


def _seed_availability_requests(seed: dict, staff: pd.DataFrame, at, week: date = WEEK) -> None:
    """Planted: requests for availability, so the tracking has something to show. Recreation's instructors
    are asked for the winter session (some sent, one waiting for approval, the rest not yet); every volunteer
    is asked for January (a few sent: those need no approval); Ski & Snowboard's instructors are asked for
    January and nobody has answered yet."""
    from . import avail
    winter = (week + timedelta(days=21), week + timedelta(days=104))      # Jan 4 – Mar 28 in the sample
    january = (week + timedelta(days=21), week + timedelta(days=48))     # Jan 4 – Jan 31
    # Named from their first day, so a seed planted for a later week asks for that week's season and month.
    season, month = rules.season_for(winter[0]), f"{january[0]:%B}"
    seed["availability_requests"] = [
        {"title": f"{season} session availability", "audience": "instructors", "department": "Recreation",
         "first_day": winter[0].isoformat(), "last_day": winter[1].isoformat(),
         "due_day": (week + timedelta(days=4)).isoformat(), "status": "open", "created_by_role": MGR},
        {"title": f"{month} volunteer availability", "audience": "volunteers", "department": "",
         "first_day": january[0].isoformat(), "last_day": january[1].isoformat(),
         "due_day": (week + timedelta(days=9)).isoformat(), "status": "open", "created_by_role": "Volunteer team"},
        {"title": f"{month} ski availability", "audience": "instructors", "department": "Ski & Snowboard",
         "first_day": january[0].isoformat(), "last_day": january[1].isoformat(),
         "due_day": (week + timedelta(days=5)).isoformat(), "status": "open", "created_by_role": MGR},
    ]
    seed["availability_responses"] = []
    weeks = [{0: {"Morning", "Afternoon"}, 2: {"Morning", "Afternoon"}, 4: {"Morning"}},
             {1: {"Afternoon", "Evening"}, 3: {"Afternoon", "Evening"}, 5: set(C.AVAILABILITY_PARTS)},
             {0: {"Evening"}, 1: {"Evening"}, 2: {"Evening"}, 3: {"Evening"}}]

    def answer(n: int, sid: str, req_id: int, period: tuple, status: str, role: str) -> None:
        grid = weeks[n % len(weeks)]
        sub = f"sample-{req_id}-{n}"
        seed["availability_responses"].append({
            "submission_id": sub, "staff_id": sid, "request_id": req_id, "kind": "week",
            "effective_from": period[0].isoformat(), "effective_to": period[1].isoformat(),
            "details": avail.summary(grid), "status": status, "proposed_by_role": role,
            "created_at": at(week - timedelta(days=2 - n % 2), 9 + n)})
        for wd, start, end in avail.grid_to_spans(grid):
            seed["availability_patterns"].append({
                "staff_id": sid, "weekday": wd, "start_time": start, "end_time": end,
                "effective_from": period[0].isoformat(), "effective_to": period[1].isoformat(),
                "status": status, "proposed_by_role": role, "submission_id": sub})

    rec = avail.audience(staff, {"audience": "instructors", "department": "Recreation"})
    for n, sid in enumerate(list(rec["staff_id"])[:3]):
        answer(n, sid, 1, winter, "proposed" if n == 2 else "approved", "Staff member")
    vols = avail.audience(staff, {"audience": "volunteers", "department": ""})
    for n, sid in enumerate(list(vols["staff_id"])[:3]):
        answer(n, sid, 2, january, "approved", "Volunteer")
    seed["audit_log"].append({"at": at(week - timedelta(days=4), 10), "role": MGR, "action": "added",
                              "table_name": "availability_requests",
                              "summary": f"Asked Recreation instructors for their {season.lower()} session availability"})
    seed["audit_log"].append({"at": at(week - timedelta(days=1), 10), "role": MGR, "action": "added",
                              "table_name": "availability_requests",
                              "summary": f"Asked Ski & Snowboard instructors for their {month} availability"})


def write_seed(folder: Path | None = None) -> dict[str, int]:
    """Build the seed from the sample snapshot in data/sample/ and write store_seed.json."""
    from . import data
    folder = Path(folder or C.SAMPLE_DIR)
    snap = data.load_snapshot("sample", folder=folder)  # the sample on its own dates
    seed = build_seed(snap.events, snap.staff, snap.window)
    (folder / SEED_FILE).write_text(json.dumps(seed, indent=1, default=str) + "\n", encoding="utf-8")
    return {SEED_FILE: sum(len(v) for v in seed.values())}
