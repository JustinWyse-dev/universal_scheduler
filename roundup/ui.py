"""Shared Streamlit pieces: loading, branding, "View as", event details and downloads.

Pages in roundup/views/ call `context()` for the snapshot, rule results and the
current "View as" choice, and use the helpers here so every page looks and
behaves the same.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import cached_property

import pandas as pd
import streamlit as st

from . import config as C
from . import access, auth, away, brand, calendars, catalog, data, fixes, icons, people, planning, prefs, \
    readiness, rules, rulesettings, sampleshift, skisync, theme, twins, words
from . import counts as counts_mod  # the one count of conflicts (a page's own `counts` are other things)
from . import store as rstore
from .ics import to_ics
from .schema import events_for_csv

# ---------------------------------------------------------------------------
# Loading (cached; reloads when /refresh-data writes new files)
# ---------------------------------------------------------------------------


def _today_key() -> str:
    """Today in Utah: part of the cache key, since "volunteers still needed soon" counts from today."""
    return data.mountain_today().isoformat()


@st.cache_resource(show_spinner="Loading the schedule snapshot…", max_entries=4)
def _load(mode: str, stamp: float, today: str = ""):
    snap = data.load_snapshot(mode)
    # Shared by every session: NAC's rules as the catalog has them, seasons judged as the mode judges them (the
    # moving sample on its template days, sampleshift.seasons), whatever the run that fills the cache.
    with catalog.using({}), rules.judging_seasons_by(sampleshift.seasons(mode)):
        violations = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window,
                                          today=date.fromisoformat(today) if today else None)
    attention = rules.needs_attention(snap.events, snap.ski_sync)
    return snap, violations, attention


def has_real_data() -> bool:
    return (C.RAW_DIR / data.SNAPSHOT_FILE).exists()


def load(mode: str):
    """The snapshot, its rule results and what needs attention (cached until new files arrive)."""
    return _load(mode, data.snapshot_stamp(mode), _today_key())


def default_mode() -> str:
    """The data mode without the sidebar's choice (the TV board has no sidebar)."""
    return data.resolve_mode() if has_real_data() else "sample"


# ---------------------------------------------------------------------------
# Roundup's own store (roundup/store.py) and its plans laid over the snapshot
# ---------------------------------------------------------------------------
def open_store(mode: str) -> rstore.Store:
    """Real: the one SQLite file in data/raw. Sample: one copy of the invented seed shared by everyone
    testing on this server (C.DEMO_STORE "shared", the default), so what a staff member sends reaches the
    manager testing next to them and the TV board; it starts over each day and on every restart. With
    ROUNDUP_DEMO_STORE=private each browser session gets its own copy instead."""
    if mode == "real":
        return rstore.shared_real_store()
    key = "_rb_store_sample"
    if C.DEMO_STORE == "shared":
        st.session_state[key] = rstore.shared_demo_store(day=data.mountain_today().isoformat())
        return st.session_state[key]
    # Not a Store of this code: the app reloaded new code (roundup/code_reload.py), so start a fresh copy.
    if not isinstance(st.session_state.get(key), rstore.Store):
        st.session_state[key] = rstore.Store.open("sample")
    return st.session_state[key]


# No spinner: this runs after most saves (a new plan changes the fingerprint) and usually takes well under a
# second, so a spinner only flashed. The thin bar under the top bar says a run is going instead (inject_css).
@st.cache_resource(show_spinner=False, max_entries=24)
def _with_plans(mode: str, stamp: float, fingerprint: str, _plans: planning.Plans, today: str = ""):
    snap, _, _ = _load(mode, stamp, today)
    merged = planning.merge(snap.events, _plans, snap.staff)
    resources = planning.resources_with(snap.resources, merged, _plans)
    with rules.judging_seasons_by(sampleshift.seasons(mode)):  # as _load judges them
        violations = rules.run_all_checks(merged, snap.staff, resources, snap.window,
                                          plans=replace(_plans, reviews=pd.DataFrame()),
                                          today=date.fromisoformat(today) if today else None)
        # Reviews go on here: one of a hit that has changed since no longer applies; a hit only waiting for a
        # published move to reach another system (and gone once it has) counts as in hand.
        violations = fixes.mark_waiting(rulesettings.apply_reviews(violations, _plans.reviews), merged, _plans,
                                        snap.staff, resources, date.fromisoformat(today) if today else None)
    attention = rules.needs_attention(merged, snap.ski_sync)
    return replace(snap, events=merged, resources=resources), violations, attention


def load_planned(mode: str, role: str, db: rstore.Store | None = None):
    """The snapshot with Roundup's plans in it, as `role` sees them: drafts only for a role that can
    publish them (as in shift-scheduling tools, everyone else sees a plan once it's published).

    The plans and their fingerprint are read as one picture (Store.reading): a write landing between the two
    would otherwise keep the schedule from before it under the new fingerprint, and every page and the TV board
    would show it until the next write."""
    stamp = data.snapshot_stamp(mode)
    db = db or open_store(mode)
    with db.reading():
        fingerprint = db.fingerprint()
        plans = planning.Plans.from_store(db)
    if not rstore.can(role, "publish"):
        plans = plans.published_only()
    if plans.empty:
        return (*_load(mode, stamp, _today_key()), plans)
    return (*_with_plans(mode, stamp, plans_key(fingerprint, rstore.can(role, "publish")), plans, _today_key()),
            plans)


def plans_key(fingerprint: str, drafts: bool) -> str:
    """What a schedule with Roundup's plans in it is kept under: the store's fingerprint when its plans were read,
    and whether drafts are in (a role that publishes sees them). load_planned keeps the merged snapshot under it,
    and Booking and Sales keep what they work out on that snapshot under the same (Context.plans_key)."""
    return f"{fingerprint}-{'all' if drafts else 'pub'}"


# ---------------------------------------------------------------------------
# "View as" (simulated roles; not permissions)
# ---------------------------------------------------------------------------
@dataclass
class View:
    role: str = "Leadership"
    department: str = ""  # a program manager's first program (where Program schedules opens)
    staff_id: str = ""
    staff_name: str = ""
    # "My programs": every program a program manager picked (department names). Empty: every program.
    departments: list[str] = field(default_factory=list)
    # An admin on the Azure copy (roundup/auth.py) viewing as this role: the header says so, and what they
    # change is marked "(admin)" in the audit log (AdminStore).
    admin: bool = False
    # A volunteer picked under "View as" by number, not by name (real data with volunteer names off, see
    # volunteer_names_shown): the label says only "Volunteer", and pages don't greet them by name.
    hide_name: bool = False

    def __post_init__(self) -> None:
        if self.department and not self.departments:
            self.departments = [self.department]
        if self.departments and not self.department:
            self.department = self.departments[0]

    @property
    def programs(self) -> list[str]:
        """A program manager's programs, or [] (every program) for any other role."""
        return list(self.departments) if self.role == "Program manager" else []

    @property
    def label(self) -> str:
        if self.programs:
            return f"Program manager · {programs_phrase(self.programs)}"
        if self.role == "Staff member" and self.staff_name:
            return f"Staff member · {self.staff_name}"
        if self.role == "Volunteer" and self.staff_name and not self.hide_name:
            return f"Volunteer · {people.short_name(self.staff_name)}"
        return self.role

    @property
    def viewing_as(self) -> str:
        """The header's words: "Viewing as Program manager · Recreation", or "Admin viewing as Staff member ·
        Pat Example" for an admin, who picks whom to view as."""
        return f"{'Admin viewing' if self.admin else 'Viewing'} as {self.label}"

    def scope(self, events: pd.DataFrame, staff: pd.DataFrame) -> pd.DataFrame:
        """The events this role would look at first."""
        if self.programs:
            team = set(staff.loc[staff["department"].isin(self.programs), "staff_id"])
            mask = events["department"].isin(self.programs) | events["staff"].apply(lambda s: bool(team & set(s)))
            return events[mask]
        if self.role == "Staff member":
            # Someone Roundup can't match (signed in, address not on the shared calendars) sees nothing, as a
            # volunteer does: never the whole center (my_schedule.UNMATCHED says what happens next).
            if not self.staff_id or events.empty:
                return events.iloc[0:0]
            return events[planning.on_mask(events, self.staff_id) | (events["event_type"] == "MOD")]
        if self.role == "Volunteer":
            if not self.staff_id or events.empty:
                return events.iloc[0:0]
            return events[planning.on_mask(events, self.staff_id)]  # a spot they picked up in Roundup too
        if self.role == "Group reservations":
            mask = (events["event_type"].isin([*C.GROUP_EVENT_TYPES, "lodge stay", "vehicle", "room booking"])
                    | events["source"].isin(["group_estimates", "lodge"])
                    | (events["department"] == "Groups & Military"))
            return events[mask]
        if self.role == "Volunteer team":
            vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if not staff.empty else set()
            cals = events["cals"] if "cals" in events.columns else events.get("cal", pd.Series("", index=events.index))
            mask = (cals.apply(lambda c: bool({"volunteers", "equestrian"} & set(c if isinstance(c, list) else [c])))
                    | events["staff"].apply(lambda s: bool(vols & set(s)))
                    | events["source"].isin(["equestrian_schedule"]))
            return events[mask]
        if self.role == "Lodge & operations":
            mask = (events["event_type"].isin(["lodge stay", "vehicle", "room booking", "overnight group"])
                    | events["source"].isin(["lodge"])
                    | events["vehicles"].apply(bool) | events["rooms"].apply(bool))
            return events[mask]
        return events

    def scope_violations(self, violations: pd.DataFrame, scoped_events: pd.DataFrame,
                         staff: pd.DataFrame) -> pd.DataFrame:
        if self.role == "Leadership" or violations.empty:
            return violations
        ids = set(scoped_events["event_id"])
        mask = violations["event_ids"].apply(lambda e: bool(ids & set(e)))
        if self.role == "Staff member":
            # Their events' program/resource conflicts, plus staff rules about them, never a colleague's. Someone
            # Roundup can't match to a name (signed in, not on the calendars) gets no staff-rule hits at all.
            own = (violations["subject"] == self.staff_name) if self.staff_name else False
            mask = (mask & ~violations["rule_id"].isin(rules.STAFF_RULES)) | own
        if self.role == "Volunteer":
            # A volunteer isn't asked to fix the schedule: only what is about them.
            mask = violations["subject"] == self.staff_name if self.staff_name else mask & False
        if self.programs:
            team = set(staff.loc[staff["department"].isin(self.programs), "name"])
            mask |= violations["subject"].isin(team)
        return violations[mask]


def programs_phrase(depts: list[str], limit: int = 2) -> str:
    """'Recreation', 'Recreation and Equestrian', or 'Recreation, Equestrian and 2 more'."""
    if len(depts) > limit:
        return f"{', '.join(depts[:limit])} and {len(depts) - limit} more"
    return depts[0] if len(depts) == 1 else ", ".join(depts[:-1]) + " and " + depts[-1] if depts else ""


def program_words(codes) -> str:
    """Program codes as a reader says them, each name in full, never its code (owner, Dec 23, 2026: names
    everywhere): ["CY", "MTB"] -> 'Cycling and Mountain Biking'; "*" -> 'Every program'; a code Roundup doesn't
    know stays as it is. For a rule's or a pool's programs (the catalog keeps codes): no code on screen
    (tests/test_words.py)."""
    codes = [C.PROGRAM_CODE_ALIASES.get(str(c).strip(), str(c).strip()) for c in codes or ()]
    if "*" in codes:
        return "Every program"
    named = list(dict.fromkeys(C.PROGRAMS[c]["name"] if c in C.PROGRAMS else c for c in codes if c))
    return named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1] if named else ""


def _twins_of(snap) -> tuple[dict[str, list[str]], dict[str, str], dict[str, dict]]:
    """(twins.pairs, hidden id -> kept id, kept id -> its twins' sign-ups) for a snapshot's events, worked out
    once per snapshot: the cached snapshot is shared by every run, and one with Roundup's plans in it is a new
    snapshot each time the store changes."""
    events = snap.events
    got = getattr(snap, "_rb_twins", None)
    if got is None or got[0] is not events:
        found = twins.pairs(events)
        hidden = {h: kept for kept, ids in found.items() for h in ids}
        rows = (events[events["event_id"].isin(hidden)].to_dict("records") if hidden else [])
        got = (events, found, hidden, twins.carried(found, {r["event_id"]: r for r in rows}))
        try:
            snap._rb_twins = got
        except (AttributeError, TypeError):  # a snapshot that takes no new attributes: work it out each time
            pass
    return got[1], got[2], got[3]


@dataclass
class Context:
    snap: data.Snapshot
    violations: pd.DataFrame
    attention: pd.DataFrame
    view: View
    default_day: date
    store: rstore.Store | None = None
    plans: planning.Plans = field(default_factory=planning.Plans)
    # The store's version these plans were read at (context(), fresh); -1: not read from a store this way.
    version: int = -1
    # The key `snap` is kept under (plans_key), read before its plans as `version` is, so it is never newer than
    # them: Booking and Sales key what they work out on `snap` by it (views/availability._schedule). "": not read.
    plans_key: str = ""

    def can(self, right: str) -> bool:
        """May the current "View as" role make this kind of change? (store.RIGHTS)"""
        return rstore.can(self.view.role, right)

    @cached_property
    def events(self) -> pd.DataFrame:
        """Events in the current view (worked out once per run)."""
        return self.view.scope(self.snap.events, self.snap.staff)

    @cached_property
    def scoped_violations(self) -> pd.DataFrame:
        return self.view.scope_violations(self.violations, self.events, self.snap.staff)

    @cached_property
    def volunteer_ids(self) -> set[str]:
        staff = self.snap.staff
        return set(staff.loc[staff["role"] == "volunteer", "staff_id"])

    @cached_property
    def levels(self) -> dict[str, str]:
        """staff_id -> instructor level (shown next to names wherever staff are chosen)."""
        return planning.levels(self.plans)

    def with_level(self, staff_id: str) -> str:
        """'Rowan Drift · Level 2' (the name alone when no level is on file)."""
        level = self.levels.get(staff_id, "")
        return f"{self.staff_name(staff_id)} · {level}" if level else self.staff_name(staff_id)

    @cached_property
    def roster(self) -> people.Roster:
        """Each person's name and role, for who is teaching, volunteering and taking part."""
        return people.Roster.from_staff(self.snap.staff)

    @cached_property
    def ski_sync(self) -> dict:
        """(day, "AM" / "PM") -> Salesforce ski bookings against the ski sheet (roundup/skisync.py)."""
        return skisync.lookup(self.snap.ski_sync)

    @cached_property
    def ski_sheet_days(self) -> set[date]:
        """Days the imported ski sheet covers."""
        return skisync.sheet_days(self.snap.events)

    @cached_property
    def ski_duplicates(self) -> set[str]:
        """Salesforce ski lesson offerings on days the ski sheet covers: the same lessons, seen twice."""
        return skisync.duplicate_ids(self.snap.events)

    @property
    def twin_pairs(self) -> dict[str, list[str]]:
        """{kept_id: [hidden ids]}: each Salesforce offering under the Outlook or sheet row for the same booking
        (twins.pairs over the whole snapshot, worked out once per snapshot)."""
        return _twins_of(self.snap)[0]

    @property
    def twin_of(self) -> dict[str, str]:
        """A hidden Salesforce twin's id -> the id of the row that stays, which a click or a conflict on the
        twin opens instead."""
        return _twins_of(self.snap)[1]

    @cached_property
    def folded_ids(self) -> set[str]:
        """The rows fold_ski leaves out: hidden Salesforce twins and the Salesforce copies of ski sheet lessons."""
        return set(self.twin_of) | self.ski_duplicates

    def kept_ids(self, ids) -> list[str]:
        """Each id as the row that shows it (a hidden Salesforce twin's is its Outlook or sheet row's), each once."""
        return list(dict.fromkeys(self.twin_of.get(i, i) for i in ids))

    def fold_ski(self, events: pd.DataFrame) -> pd.DataFrame:
        """Each booking once (roundup/twins.py): leave out a Salesforce offering whose Outlook session or sheet
        line says who teaches it, and the Salesforce copy of each lesson on a day the ski sheet covers. The row
        that stays carries its twins' sign-ups ("6 of 8"). Home, Calendar, Open needs, Conflicts and Program
        schedules use this; the rules, the ski board and the Salesforce comparisons see both."""
        return twins.fold_onto(events, self.folded_ids, _twins_of(self.snap)[2])

    def with_sign_ups(self, events: pd.DataFrame) -> pd.DataFrame:
        """The events as they are, each row that folded a Salesforce twin in with the twin's sign-ups."""
        return twins.fold_onto(events, (), _twins_of(self.snap)[2])

    def needs_of(self, ev) -> list[tuple[str, int, str]]:
        """What a booking still needs (needs.needs_of), with what its hidden Salesforce twins still need carried
        onto the row that shows it (twins.needs_of, as the TV board's band does): a staff gap only Salesforce
        knows about stays listed, counting the people teaching on the row. Open needs and Home pass it to
        needs.open_needs."""
        from . import needs as needs_mod
        hidden = self.twin_pairs.get(ev["event_id"])
        if not hidden:
            return needs_mod.needs_of(ev)
        return twins.needs_of(ev, [self.by_id[h] for h in hidden if h in self.by_id], self.volunteer_ids)

    @property
    def first_day(self) -> date:
        return pd.Timestamp(self.snap.window[0]).date() if self.snap.window[0] else self.snap.events["start"].min().date()

    @property
    def last_day(self) -> date:
        return pd.Timestamp(self.snap.window[1]).date() if self.snap.window[1] else self.snap.events["end"].max().date()

    def staff_name(self, staff_id: str) -> str:
        return self._names.get(staff_id, staff_id)

    @cached_property
    def draft_ids(self) -> set[str]:
        """Events a Roundup draft changes (only planners see drafts)."""
        return planning.draft_ids(self.snap.events)

    @cached_property
    def stale_moves(self) -> list[dict]:
        """Moves Roundup leaves out because the booking's time changed in Outlook or Salesforce after the
        move was planned (planning.stale_moves; compared with the sources' own times, not the merged ones)."""
        if self.plans is None or self.plans.assignments.empty:
            return []
        return planning.stale_moves(load(self.snap.mode)[0].events, self.plans)

    @cached_property
    def filled_offer_events(self) -> set[str]:
        """The bookings whose offers to pick up a shift were closed as filled (store.OFFER_FILLED): the people asked
        were told "Filled", and Undo couldn't open their offers again, so a person put on one has no Undo
        (_undoable). Empty with no store."""
        if self.store is None:
            return set()
        try:
            offers_ = self.store.rows("shift_offers")
        except Exception:  # a store too old or too new for this read: nothing is held back
            return set()
        if offers_.empty:
            return set()
        return set(offers_.loc[offers_["status"] == rstore.OFFER_FILLED, "event_id"].astype(str))

    @cached_property
    def volunteer_offers_filled(self) -> set[str]:
        """The bookings whose volunteer offer (or the ask for one, waiting on the volunteer team) was closed as
        filled: the volunteers asked were told "Filled" and the team reads "Filled another way". Lowering a
        booking's volunteer count (Change this booking) closes them so, and Undo couldn't open them again, so that
        change has no Undo (_undoable). Empty with no store."""
        if self.store is None:
            return set()
        out: set[str] = set()
        try:
            offers_ = self.store.rows("shift_offers")
            asks = self.store.rows("offer_asks")
        except Exception:  # a store too old or too new for this read: nothing is held back
            return out
        if not offers_.empty:
            hit = offers_[(offers_["status"] == rstore.OFFER_FILLED) & (offers_["kind"] == "volunteers")]
            out |= set(hit["event_id"].astype(str))
        if not asks.empty:
            hit = asks[(asks["state"] == rstore.ASK_FILLED) & (asks["kind"] == "volunteers")]
            out |= set(hit["event_id"].astype(str))
        return out

    @cached_property
    def published_at(self) -> dict[int, tuple[str, str]]:
        """assignment id -> (when, role) of its newest "published" line in the audit log (store.publish): a draft
        published later took effect then, not when it was saved. {} with no store."""
        if self.store is None:
            return {}
        try:
            log = self.store.rows("audit_log", table_name="assignments", action="published")
        except Exception:  # a store too old or too new for this read: fall back to when each was saved
            return {}
        return {int(r["record_id"]): (str(r["at"]), str(r["role"] or ""))
                for r in log.to_dict("records") if not pd.isna(r.get("record_id"))}

    def changes(self, ev) -> list[tuple[str, str, str]]:
        """What published Roundup plans changed on this booking in the last C.CHANGED_MARK_DAYS days, newest
        first: [(what, when, role)] (planning.changes_on). [] when nothing did: the "✎ Changed in Roundup" mark."""
        if not planning.is_changed(ev):
            return []
        return planning.changes_on(ev, self.plans, names={**self._resource_names, **self._names},
                                   now=data.mountain_now(), published=self.published_at,
                                   volunteers=self.volunteer_ids)

    def resource_name(self, resource_id: str) -> str:
        """"Van 12" for V12; a room or horse is its own name."""
        return self._resource_names.get(resource_id, resource_id)

    @cached_property
    def _resource_names(self) -> dict[str, str]:
        return dict(zip(self.snap.resources["resource_id"], self.snap.resources["name"]))

    @cached_property
    def _names(self) -> dict[str, str]:
        return dict(zip(self.snap.staff["staff_id"], self.snap.staff["name"]))

    def event(self, event_id: str):
        hit = self.snap.events[self.snap.events["event_id"] == event_id]
        return None if hit.empty else hit.iloc[0]

    @cached_property
    def by_id(self) -> dict[str, dict]:
        """event_id -> the event as a dict (fast lookups for lists of cards)."""
        return {e["event_id"]: e for e in self.snap.events.to_dict("records")} if not self.snap.events.empty else {}

    def worst(self, ids) -> tuple[readiness.Status | None, bool]:
        """The loudest status among some events (a counted block) and whether any is in a conflict. A hidden
        Salesforce twin counts as the row that shows it."""
        ids = self.kept_ids(ids)
        sts = [self.status(self.by_id[i]) for i in ids if i in self.by_id]
        sts = [x for x in sts if x.applies]
        worst = min(sts, key=lambda x: readiness.RANK[x.key]) if sts else None
        return worst, any(i in self.conflict_ids for i in ids)

    @cached_property
    def ski_half_days(self) -> tuple[dict, frozenset]:
        """The ski sheet's lessons by day and half day (skisync.half_day_table), worked out once a page: a
        Salesforce ski lesson offering's status (statuses) and Sales' staffing both read it."""
        evs = self.snap.events
        return skisync.half_day_table(evs[evs["source"] == "ski_schedule"] if not evs.empty else evs)

    def _ski_offerings(self, own: dict[str, readiness.Status]) -> dict[str, readiness.Status]:
        """A Salesforce ski lesson offering's status from the ski sheet's lessons that half day (Salesforce never
        lists a ski instructor; skisync.half_day_lessons), in place of Staffing unknown, so Details, the Calendar's
        ski sign-ups and Sales say the same: Ready when every lesson then has an instructor, No instructor when one
        has none (no rule id: the sheet says who teaches, so nothing offers to put someone on the offering).
        Staffing unknown stays when the sheet has no lessons then or doesn't reach that day."""
        evs = self.snap.events
        if evs.empty:
            return {}
        out = {}
        for ev in evs[(evs["source"] == "portal") & (evs["department"] == skisync.SKI_DEPARTMENT)].to_dict("records"):
            was = own.get(ev["event_id"])
            if was is None or was.key != readiness.UNKNOWN or not was.applies or not skisync.is_lesson_offering(ev):
                continue
            found = skisync.half_day_lessons(ev, evs, table=self.ski_half_days)
            word = skisync.staffing_of(found)
            if word == "unknown":
                continue
            why = skisync.half_day_why(found, skisync.key_for(ev)[1])
            out[ev["event_id"]] = (
                readiness.Status(readiness.READY, readiness.WORDS[readiness.READY], why) if word == "ready" else
                readiness.Status(readiness.NO_INSTRUCTOR, readiness.WORDS[readiness.NO_INSTRUCTOR], why,
                                 count=found[1]))
        return out

    @cached_property
    def statuses(self) -> dict[str, readiness.Status]:
        """event_id -> readiness status (roundup/readiness.py), the same on every page. A row that folds a
        Salesforce twin in shows the more cautious status of the two (twins.cautious); a Salesforce ski lesson
        offering, the ski sheet's lessons that half day (_ski_offerings)."""
        own = readiness.statuses(self.snap.events, self.volunteer_ids)
        own.update(self._ski_offerings(own))
        out = dict(own)
        for kept, hidden in self.twin_pairs.items():
            if kept in own:
                out[kept] = twins.cautious(own, kept, hidden, rows=self.by_id,
                                           volunteer_ids=self.volunteer_ids) or own[kept]
        return out

    def status(self, ev) -> readiness.Status:
        hit = self.statuses.get(ev["event_id"])
        return hit if hit is not None else readiness.status_of(ev, self.volunteer_ids)

    @cached_property
    def conflict_ids(self) -> set[str]:
        """Events in a conflict that is still open (the ⚠ badge on any card); a conflict on a hidden Salesforce
        twin marks the row that shows it too. Never a closure (rules.CLOSURE): closed is closed, so the booking in
        the closed room carries the mark, not the closure's own card (cp3a #26)."""
        v = active_violations(self)
        ids = {i for ids in v["event_ids"] for i in ids} if not v.empty else set()
        ids = ids | {self.twin_of[i] for i in ids if i in self.twin_of}
        return {i for i in ids if str((self.by_id.get(i) or {}).get("event_type") or "") != rules.CLOSURE}

    @property
    def volunteer_names_ok(self) -> bool:
        """Confirmed volunteers may be named (first name, last initial) in Day, Agenda and details:
        always with the invented sample names, and with real data only when SHOW_VOLUNTEER_NAMES is on
        (approved Dec 16, 2026). Never on the TV board or in exports."""
        return volunteer_names_shown(self.snap.mode)


def volunteer_names_shown(mode: str) -> bool:
    """May volunteers be named (first name, last initial) with this data? Always with the invented sample
    names; with real data only when SHOW_VOLUNTEER_NAMES is on. "View as" follows it too: with real data and
    names off, its Volunteer choices are "Volunteer 1", "Volunteer 2" and so on."""
    return mode == "sample" or bool(C.SHOW_VOLUNTEER_NAMES)


PERSONAL_ROLES = ("Staff member", "Volunteer")


def role_plans(role: str) -> bool:
    """Does this "View as" role plan the schedule (Leadership, program managers, the volunteer team, Lodge &
    operations, group reservations)? A staff member or volunteer looks at their own; the display shows a board."""
    return role not in (*PERSONAL_ROLES, C.DISPLAY_ROLE)


def plans_here(ctx: "Context") -> bool:
    """role_plans() for the role viewed as: only a planner gets Details' ways to fix a booking and who needs to
    know."""
    return role_plans(ctx.view.role)


# A role that plans opens "My schedule" and "My availability" on someone else (a picker), so its menu says so.
PLANNER_LABELS = {"my": "Someone's schedule", "my-availability": "Someone's availability"}


def menu_label(key: str, role: str) -> str | None:
    """A page's words in this role's menu (MENU_LABELS, or PLANNER_LABELS for a role that plans), or None for
    the page's own title."""
    if role_plans(role) and key in PLANNER_LABELS:
        return PLANNER_LABELS[key]
    return MENU_LABELS.get(key)


DEMO_RESET_CODE = "ROUNDUP_DEMO_RESET_CODE"
DEMO_WRONG = "That code isn't right, so nothing was cleared."


def demo_reset_code() -> str:
    """The code that starts the shared sample data over: the Streamlit secret ROUNDUP_DEMO_RESET_CODE, or else
    the environment variable of that name. Neither set: nobody can clear it from the app."""
    import os
    try:
        code = st.secrets.get(DEMO_RESET_CODE, "")
    except Exception:  # no secrets file at all
        code = ""
    return str(code or os.environ.get(DEMO_RESET_CODE, "")).strip()


def _start_demo_over() -> None:
    import hmac
    code, typed = demo_reset_code(), str(st.session_state.get("demo_reset_code") or "").strip()
    if not code or not hmac.compare_digest(typed.encode("utf-8"), code.encode("utf-8")):
        st.session_state["_rb_demo_wrong"] = True  # a wrong code changes nothing
        st.toast(DEMO_WRONG, icon=":material/error:")  # seen even if the pop-over has closed
        return
    rstore.reset_demo_store(day=data.mountain_today().isoformat())
    st.toast("The sample data is back to its starting schedule.", icon=":material/restart_alt:")


def _demo_box(mode: str) -> None:
    """Sample mode: say plainly that everyone using the sample data sees the same changes. Starting it over for
    everyone takes the reset code (demo_reset_code), and isn't offered at all when no code is set."""
    if mode != "sample" or C.DEMO_STORE != "shared":
        return
    with st.expander("Sample data", icon=":material/science:"):
        st.caption("Everyone using this sample data sees the same changes: it's one invented schedule, so what you "
                   "send (availability, an assignment, an approval) reaches the next person and the TV board. It "
                   "starts over each night and whenever Roundup is updated.")
        if not demo_reset_code():
            return
        with st.popover("Start the sample data over", icon=":material/restart_alt:", width="stretch"):
            st.markdown("This clears everyone's changes, not just yours. It takes the reset code.")
            with st.form("demo_reset_form", clear_on_submit=True, border=False):
                st.text_input("Reset code", type="password", key="demo_reset_code", autocomplete="off")
                st.form_submit_button("Clear everyone's changes", key="demo_reset", type="primary",
                                      on_click=_start_demo_over)
            if st.session_state.pop("_rb_demo_wrong", False):
                st.error(DEMO_WRONG, icon=":material/error:")


def _sidebar_mode() -> str:
    """Pick real or sample data. Without data/raw/ only sample mode exists."""
    if not has_real_data():
        return "sample"
    default = data.resolve_mode()
    with st.expander("Data source", icon=":material/database:"):
        choice = st.radio(
            "Data", ["Real snapshot", "Sample data"], index=0 if default == "real" else 1, key="data_mode",
            label_visibility="collapsed",
            help="Real = the snapshot in data/raw/ (stays on this machine). Sample = invented names, safe to share.")
    return "real" if choice == "Real snapshot" else "sample"


# "View as" in the address (?as=manager), so a link opens the app as that role: handy for a walkthrough or a
# review. It only picks the role shown; with sign-in on (ROUNDUP_AUTH=azure) the sign-in decides instead.
ROLE_SLUGS = {"leadership": "Leadership", "manager": "Program manager", "staff": "Staff member",
              "volunteer": "Volunteer", "volunteers": "Volunteer team", "lodge": "Lodge & operations", "groups": "Group reservations",
              "display": C.DISPLAY_ROLE}


def role_slug(role: str) -> str:
    return next((k for k, v in ROLE_SLUGS.items() if v == role), "")


def _role_from_address() -> None:
    asked = (st.query_params.get("as") or "").lower()
    if asked and asked != st.session_state.get("_rb_as_qp"):
        st.session_state["_rb_as_qp"] = asked
        if asked in ROLE_SLUGS:
            st.session_state["view_role"] = ROLE_SLUGS[asked]


def _role_to_address() -> None:
    slug = role_slug(st.session_state.get("view_role", ""))
    st.session_state["_rb_as_qp"] = slug
    if slug:
        st.query_params["as"] = slug


# "View as" and My programs are remembered in this browser between visits (roundup/prefs.py, a cookie like
# Accessibility & display's): a role's key and programs' keys only, never a name or a staff id.
PREFS_SAVED = "_rb_prefs_saved"  # what the cookie holds now (the browser's cookies are read once, at the start)


def _cookie(name: str) -> str:
    """A cookie this browser sent when the session started ("" when none, or no browser to ask)."""
    try:
        return str(st.context.cookies.get(name, "") or "")
    except Exception:  # noqa: BLE001 - no browser (some tests)
        return ""


def remembered() -> prefs.Remembered:
    """What this browser remembers of "View as" and My programs (prefs.py)."""
    if PREFS_SAVED in st.session_state:
        return prefs.parse(st.session_state[PREFS_SAVED])
    return prefs.parse(_cookie(prefs.COOKIE))


def _role_remembered() -> None:
    """A visit with no role in the address opens as the role this browser last viewed as (not the TV board's)."""
    if "view_role" in st.session_state or st.session_state.get("_rb_prefs_read"):
        return
    st.session_state["_rb_prefs_read"] = True
    role = ROLE_SLUGS.get(remembered().role)
    if role and role != C.DISPLAY_ROLE:
        st.session_state["view_role"] = role


def view_cookie(view: "View", old: prefs.Remembered, signed_in: bool = False) -> str:
    """What the browser keeps for this view (prefs.dump): the role's key and, for a program manager, My
    programs' keys; another role keeps the programs remembered before. Never a name or a staff id. Not the TV
    board's display role (the role before stays), and with sign-in on, no role at all: the sign-in gives it."""
    role = "" if signed_in else (old.role if view.role == C.DISPLAY_ROLE else role_slug(view.role))
    programs = [program_slug(d) for d in view.departments] if view.role == "Program manager" else old.programs
    return prefs.dump(role, programs)


def _remember_view(view: "View", box) -> None:
    """Save "View as" and My programs in this browser when they change, once (a script at the end of `box`)."""
    old, signed_in = remembered(), auth.auth_mode() == auth.AZURE
    value = view_cookie(view, old, signed_in)
    if value != prefs.dump("" if signed_in else old.role, old.programs):
        st.session_state[PREFS_SAVED] = value
        with box:
            st.html(prefs.cookie_script(value), unsafe_allow_javascript=True)


# "My programs" in the address too (?programs=rec,equestrian, the programs' calendar names): a program
# manager picks them once, every page opens filtered to them, and a bookmark or a shared link opens the
# same view. No database: the address is the memory.
PROGRAM_SLUGS = {cal: dept for dept, cal in C.DEPARTMENT_CALENDARS.items()}
MY_PROGRAMS_KEY = "view_depts"


def program_slug(dept: str) -> str:
    return C.DEPARTMENT_CALENDARS.get(dept, "")


def programs_from_slugs(text: str) -> list[str]:
    """'rec,equestrian' -> ['Recreation', 'Equestrian'] (unknown names are skipped, order kept)."""
    out = []
    for slug in (text or "").lower().replace(" ", "").split(","):
        dept = PROGRAM_SLUGS.get(slug)
        if dept and dept not in out:
            out.append(dept)
    return out


def _programs_from_address() -> None:
    asked = (st.query_params.get("programs") or "").lower()
    # Only a new address counts: leaving a page drops the address's extras, which mustn't clear the choice.
    if asked and asked != st.session_state.get("_rb_programs_qp"):
        st.session_state["_rb_programs_qp"] = asked
        depts = programs_from_slugs(asked)
        if depts:
            st.session_state[MY_PROGRAMS_KEY] = depts


def keep_view_in_address(view: View) -> None:
    """Put the role and My programs back in the address on every page, so whatever page is bookmarked or
    shared opens the same way. (Moving to another page drops them from the address.)"""
    if auth.auth_mode() == auth.AZURE:
        return  # signed in: the role comes from the sign-in, not the address
    slug = role_slug(view.role)
    if slug and st.query_params.get("as") != slug:
        st.session_state["_rb_as_qp"] = slug
        st.query_params["as"] = slug
    progs = ",".join(program_slug(d) for d in view.programs if program_slug(d))
    if progs:
        if st.query_params.get("programs") != progs:
            st.session_state["_rb_programs_qp"] = progs
            st.query_params["programs"] = progs
    elif "programs" in st.query_params:
        del st.query_params["programs"]


MY_PROGRAMS = "My programs"


def program_choice(ctx: "Context", key: str, *, label: str = "Program", every: str = "All programs",
                   help: str | None = None, width=None, disabled: bool = False, container=None) -> list[str] | None:
    """A page's program filter. It opens on the program manager's own programs (My programs), and can show
    every program or one other. Returns the programs to show, or None for every program."""
    depts = sorted(d for d in C.DEPARTMENTS if d != C.UNASSIGNED)
    mine = [d for d in ctx.view.programs if d in depts]
    if len(mine) > 1:
        options, index = [MY_PROGRAMS, every, *depts], 0
    else:
        options, index = [every, *depts], (depts.index(mine[0]) + 1 if mine else 0)
    # When My programs change, the page opens on the new choice: an older pick on this page is dropped.
    seen = f"_rb_pc_{key}"
    if st.session_state.get(seen) != mine:
        st.session_state[seen] = list(mine)
        st.session_state.pop(key, None)
    if key in st.session_state and st.session_state[key] not in options:
        st.session_state.pop(key, None)
    extra = {"width": width} if width is not None else {}
    pick = (container or st).selectbox(
        label, options, index=index, key=key, help=help, disabled=disabled,
        format_func=lambda o: f"{MY_PROGRAMS} ({programs_phrase(mine)})" if o == MY_PROGRAMS else o, **extra)
    if pick == MY_PROGRAMS:
        return mine
    if pick in (None, every):
        return None
    return [pick]


def _my_programs_box(default: list[str]) -> list[str]:
    """The sidebar's "My programs": pick once, every page follows."""
    depts = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
    _programs_from_address()
    if MY_PROGRAMS_KEY not in st.session_state:
        # Streamlit forgets a widget's value while it isn't drawn (another role), so a copy is kept. A new visit
        # opens on the programs this browser remembers (prefs.py; none kept: every program).
        kept = remembered().programs
        if "_rb_my_programs" not in st.session_state and kept is not None:
            st.session_state[MY_PROGRAMS_KEY] = programs_from_slugs(",".join(kept))
        else:
            st.session_state[MY_PROGRAMS_KEY] = (st.session_state.get("_rb_my_programs")
                                                 or [d for d in default if d in depts] or depts[:1])
    chosen = st.multiselect("My programs", depts, key=MY_PROGRAMS_KEY, placeholder="Every program",
                            help="Every page opens on these programs: Home, Calendar, Program schedules, what "
                                 "needs people, conflicts, staff. Each page can still show every program. The "
                                 "choice is kept in the address, so a bookmark or a shared link opens the same view, "
                                 "and in this browser for your next visit.")
    st.session_state["_rb_my_programs"] = list(chosen)
    return list(chosen)


# Start with (Wave 23): what a leader or a program manager opens on, picked in the side menu under View as and kept in
# this browser (prefs.START_COOKIE, rb_start). Never asked on a page: a first visit opens on the role's own default.
START_ROLES = ("Leadership", "Program manager")
START_LABEL = "Open Roundup on"  # one select (research recheck: two selects whose purpose wasn't plain)
START_HELP = "What Roundup opens on next time, in this browser."
START_WORDS = {"center": "Whole center today", "week": "This week's calendar", "decide": "Decisions waiting"}
# With larger text the side menu's select box can't hold those whole (a select box never wraps): the same choices,
# shorter, and a program by its name alone.
START_SHORT = {"center": "Whole center", "week": "This week", "decide": "Decisions"}
START_KEY = "start_with"
# Where views 3 and 4 open (app.py, on a fresh visit to Home's own address): the Calendar on Week, Conflicts on Yours to
# decide (what each opens on with nothing picked).
START_PAGES = {"week": "calendar", "decide": "conflicts"}
# What an address may hold and still open on Start with: the role and My programs. Anything else (a day, a program, a
# tab) is the address asking for Home, and the address always wins.
START_ADDRESS_OK = {"as", "programs"}


def start_programs(view: "View") -> list[str]:
    """The programs Start with offers: a program manager's My programs first, then the other programs by department
    order (not the operations calendars, Lodge, Vehicles and Volunteers, which no program manager runs a day of)."""
    every = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED and d in C.DEPARTMENT_CALENDARS]
    mine = [d for d in view.programs if d in every]
    ops = {d for d in every if C.CALENDARS.get(C.DEPARTMENT_CALENDARS[d], {}).get("group") == "Operations"}
    return mine + [d for d in every if d not in mine and d not in ops]


def start_default(view: "View") -> str:
    """The role's own Start with: Leadership the whole center, a program manager their first program (the first of My
    programs; with none picked, the whole center, as Home opens for them)."""
    if view.role == "Program manager" and view.programs:
        return f"program:{program_slug(view.programs[0])}"
    return "center"


def start_options(view: "View") -> list[str]:
    """Open Roundup on's choices, as rb_start keeps them: the whole center today, one "<program> today" for each of a
    program manager's My programs (every program for Leadership, or with none picked), this week's calendar and
    decisions waiting."""
    every = start_programs(view)
    mine = [d for d in view.programs if d in every] if view.role == "Program manager" else []
    return ["center", *(f"program:{program_slug(d)}" for d in (mine or every)), "week", "decide"]


def start_words(value: str, larger: bool = False) -> str:
    """'Whole center today', 'Recreation today', "This week's calendar", 'Decisions waiting'; with larger text
    shorter ('Whole center', 'Recreation', 'This week', 'Decisions')."""
    if value.startswith("program:"):
        name = PROGRAM_SLUGS.get(prefs.start_program(value), "")
        return name if larger else f"{name} today"
    return (START_SHORT if larger else START_WORDS).get(value, value)


def _start_picked() -> None:
    """Open Roundup on's callback: keep the pick for this session and in this browser (prefs.remember_start)."""
    prefs.remember_start(str(st.session_state.get(START_KEY) or ""))


def start_with_box(view: "View") -> None:
    """Open Roundup on (Start with) in the side menu, for Leadership and program managers: one select of what Roundup
    opens on next time (start_options), its help saying so. A pick is kept for this session and saved in this
    browser's rb_start, once (a script after it)."""
    if view.role not in START_ROLES:
        return
    options = start_options(view)
    value = prefs.start_choice() or start_default(view)
    if value not in options:  # a program no longer among My programs: the role's own default, else the whole center
        value = start_default(view) if start_default(view) in options else "center"
    if st.session_state.get(START_KEY) not in options:
        st.session_state[START_KEY] = value
    larger = text_scale() > 1
    st.selectbox(START_LABEL, options, key=START_KEY, on_change=_start_picked, help=START_HELP,
                 format_func=lambda v: start_words(v, larger))
    if prefs.START_WRITE in st.session_state:
        st.html(prefs.start_cookie_script(st.session_state.pop(prefs.START_WRITE)), unsafe_allow_javascript=True)


def start_page(view: "View", at_home: bool) -> str | None:
    """The page Roundup opens on instead of Home (a key of app.make_pages: "calendar" or "conflicts"), from Start with:
    only on a fresh visit (this session's first run) to Home's own address with nothing in it but the role and My
    programs, for Leadership and program managers. None otherwise: the address always wins, and the menu's Home always
    opens Home (a click inside the session is never a fresh visit)."""
    if not at_home or view.role not in START_ROLES or st.session_state.get(RUNS_KEY, 0) > 1:
        return None
    if set(st.query_params.keys()) - START_ADDRESS_OK:
        return None
    return START_PAGES.get(prefs.start_choice())


class NoAccess(Exception):
    """Sign-in is on and this person may not see Roundup (no sign-in, or no Roundup role)."""


def staff_for_email(staff: pd.DataFrame, email: str) -> pd.Series | None:
    """The staff row whose email list holds this sign-in address (ignoring case), or None."""
    email = (email or "").strip().lower()
    if not email or staff.empty or "email" not in staff.columns:
        return None
    hit = staff[staff["email"].fillna("").str.lower().str.split(r"\s*;\s*").apply(lambda xs: email in xs)]
    return None if hit.empty else hit.iloc[0]


def _signed_in_card(user: auth.User, line: str) -> None:
    """Who is signed in, above "View as": their name, and under it their role (or "Admin")."""
    st.markdown(f"<div class='rb-signed-in'>{icons.icon('person')}<span><strong>{html.escape(user.name or user.email)}"
                f"</strong><br><span class='rb-muted'>{html.escape(line)}</span></span></div>", unsafe_allow_html=True)


def _signed_in_view(staff: pd.DataFrame, user: auth.User) -> View:
    """With sign-in on (ROUNDUP_AUTH=azure), the role comes from the person's Entra app role and can't be
    changed here; a staff member or volunteer sees their own schedule. No role: no access."""
    role = auth.roundup_role(user)
    if role is None:
        raise NoAccess(auth.no_role_words(user))
    view = View(role=role)
    me = staff_for_email(staff, user.email)
    _signed_in_card(user, role)
    if role == "Program manager":
        own = [me["department"]] if me is not None else []
        view.departments = _my_programs_box(own)
        view.department = view.departments[0] if view.departments else ""
    elif role in ("Staff member", "Volunteer"):
        if me is None:
            st.caption("Your sign-in address isn't on the shared calendars yet, so there's no schedule to show.")
        else:
            view.staff_id, view.staff_name = me["staff_id"], me["name"]
    return view


class AdminStore(rstore.Store):
    """Roundup's store as an admin's session writes to it: the same store, not a copy. It shares the store's
    own attributes (connection, lock and anything added later), so its writes take turns with everyone
    else's. Rights are checked against the role the admin views as, as for anyone; the one difference is
    the audit log, whose summary ends "(admin)". That mark is a hint, not proof (auth.ADMIN_MARK); the log's own
    column, by_admin, is the record (BY_ADMIN, read from the class, so the shared store's own writes stay
    unmarked). Every audit line goes through Store._audit, so none escapes the mark (tests/test_auth.py checks)."""

    BY_ADMIN = True  # each audit line it writes says so in the log's own column (store.Store.BY_ADMIN)

    def _audit(self, role, action, table, record_id, summary, *args, **kwargs):
        super()._audit(role, action, table, record_id, auth.admin_summary(summary), *args, **kwargs)


def admin_store(db: rstore.Store | None) -> rstore.Store | None:
    """`db` as an admin writes to it (AdminStore). None stays None."""
    if db is None or isinstance(db, AdminStore):
        return db
    face = AdminStore.__new__(AdminStore)
    face.__dict__ = db.__dict__  # shared, not copied: one store, whatever state it keeps
    return face


def signed_in_store(db: rstore.Store | None, user: auth.User | None = None) -> rstore.Store | None:
    """`db` as the signed-in person writes to it (Store.as_person on auth.signin_key, a one-way tag, never a name):
    their changes carry the tag in the audit log, so Your changes and Undo know whose they are, two program managers
    apart. With sign-in off nobody is signed in and it is `db` itself, untouched (a store a test wraps stays wrapped).
    It composes with an admin's face (admin_store first). None stays None."""
    if db is None:
        return None
    key = auth.signin_key(auth.current_user() if user is None else user)
    return db.as_person(key) if key else db


SOON_DAYS = 7  # "View as" opens on someone with a booking from the day shown through this many days on


def on_soon(events: pd.DataFrame, first: date, days: int = SOON_DAYS) -> set[str]:
    """Everyone on a booking (not time off or a day banner) from `first` through `days` days on, in one pass
    over who is on each (planning.on_it's list; spots picked up in Roundup aren't in the snapshot)."""
    if events.empty:
        return set()
    soon = rules.active(in_range(events, first, first + timedelta(days=days)))
    soon = soon[~soon["event_type"].isin(["time off", "banner"])]
    return {str(s) for staff in soon["staff"] for s in (staff if isinstance(staff, (list, tuple)) else [])}


@st.cache_resource(show_spinner=False, max_entries=4)
def _on_soon(mode: str, stamp: float, today: str = "") -> frozenset[str]:
    """on_soon for the snapshot, from the day the app opens on: worked out once per snapshot and day."""
    snap, _, _ = _load(mode, stamp, today)
    return frozenset(on_soon(snap.events, data.app_today(snap.events, snap.mode, snap.window)))


def _first_on_soon(key: str, ids: list[str], soon) -> int:
    """Where a "View as" person picker opens: on the first (by name) with a booking soon, so their Home has
    something to show, else the first by name. Only before anyone is picked: a pick sticks."""
    if key in st.session_state:
        return 0  # Streamlit keeps the pick; a default with it would only raise a warning
    return next((i for i, sid in enumerate(ids) if sid in soon), 0)


def _sidebar_view(staff: pd.DataFrame, mode: str, soon=frozenset()) -> View:
    """"View as" in the sidebar. `mode`: the data's (real or sample), which decides whether volunteers may be
    named in the picker (volunteer_names_shown). `soon`: who is on a booking soon (on_soon), where the Staff
    member and Volunteer pickers open."""
    admin = False
    if auth.auth_mode() == auth.AZURE:
        user = auth.current_user()
        if user is None:
            # Sign-in is on but App Service sent no signed-in person: never fall back to "View as".
            raise NoAccess(auth.SIGN_IN_FIRST)
        if not auth.may_view_as_anyone(user, C.ADMIN_VIEW_AS):
            return _signed_in_view(staff, user)
        # An admin (app role Roundup.Admin, read from the signed principal on every run) picks anyone below, as
        # anyone can with sign-in off, starting as Leadership. The address is never read for a role here (?as= is
        # ignored).
        _signed_in_card(user, "Admin")
        st.caption("Pick anyone below to see Roundup as they do. What you change is saved as that role and marked "
                   "(admin) in the change log.")
        admin = True
    else:
        _role_from_address()
        _role_remembered()  # no role in the address: the one this browser last viewed as
    role = st.selectbox("View as", C.VIEW_ROLES, key="view_role", on_change=None if admin else _role_to_address,
                        help="Only admins can switch here. Everyone else sees Roundup as the role their sign-in gives "
                             "them." if admin else
                             "Shows what each role looks at first and may change. On NAC's own server your sign-in "
                             "sets this instead. "
                             "To share a role, add ?as=manager (or staff, volunteer, volunteers, lodge, groups, leadership) "
                             "to the address.")
    view = View(role=role, admin=admin)
    if role == "Program manager":
        view.departments = _my_programs_box([])
        view.department = view.departments[0] if view.departments else ""
    elif role == "Staff member":
        team = staff[staff["role"] != "volunteer"].sort_values("name")
        if team.empty:
            st.caption("No staff found on the shared calendars.")
        else:
            # Each with their role ("Pat Example · instructor"); with larger text the name alone, which the
            # sidebar's one-line box holds whole (a picked choice can't wrap).
            labels = dict(zip(team["staff_id"], team["name"] if text_scale() > 1.0 else
                              team["name"] + " · " + team["role"]))
            sid = st.selectbox("Person", list(labels), index=_first_on_soon("view_person", list(labels), soon),
                               format_func=labels.get, key="view_person")
            view.staff_id, view.staff_name = sid, dict(zip(team["staff_id"], team["name"]))[sid]
    elif role == "Volunteer":
        vols = staff[staff["role"] == "volunteer"].sort_values("name")
        if vols.empty:
            st.caption("No volunteers found on the shared calendars.")
        else:
            # Shown by first name and initial, as everywhere else a volunteer is named. Real data with volunteer
            # names off (an admin on the Azure copy, say): numbered instead, and the header says only "Volunteer".
            named = volunteer_names_shown(mode)
            labels = (dict(zip(vols["staff_id"], vols["name"].map(people.short_name))) if named else
                      {sid: f"Volunteer {n}" for n, sid in enumerate(vols["staff_id"], start=1)})
            sid = st.selectbox("Volunteer", list(labels), index=_first_on_soon("view_volunteer", list(labels), soon),
                               format_func=labels.get, key="view_volunteer")
            view.staff_id, view.staff_name = sid, dict(zip(vols["staff_id"], vols["name"]))[sid]
            view.hide_name = not named
    elif role == C.DISPLAY_ROLE:
        # The two boards as buttons that open each in a tab of its own, with their addresses to copy for the TV
        # (views/tv.chooser; it writes nothing).
        from .views import tv as tv_view
        tv_view.chooser(None)
    return view


def context() -> Context:
    """Load (cached) and render the sidebar controls. app.py calls this once per run.

    Sidebar order (under the page list): View as, Accessibility & display, then
    the data source tucked into an expander. Containers keep that order even
    though the data source has to be read first.
    """
    count_run()  # before anything reads the shared day: tells a fresh visit from a link inside the session
    view_box = st.sidebar.container()
    settings_box = st.sidebar.container()
    with settings_box:
        st.button("Accessibility & display", key="side_access", icon=":material/accessibility_new:",
                  on_click=_open_access, width="stretch",
                  help="Text size, contrast, dark mode, an easier-to-read font, bigger buttons, lists instead of "
                       "charts. Saved in this browser.")
        mode = _sidebar_mode()
        _demo_box(mode)
        themed = _apply_theme_choice()  # saves the settings too, before it reloads
        if st.session_state.pop("_rb_save_access", False) and not themed:
            st.html(access.cookie_script(settings()), unsafe_allow_javascript=True)
    base, _, _ = _load(mode, data.snapshot_stamp(mode), _today_key())
    try:
        with view_box:
            view = _sidebar_view(base.staff, base.mode, _on_soon(mode, data.snapshot_stamp(mode), _today_key()))
            start_with_box(view)
    except NoAccess as e:
        st.title(C.APP_NAME, anchor=False)
        st.error(str(e), icon=":material/lock:")
        st.stop()
    keep_view_in_address(view)
    _remember_view(view, settings_box)
    _calendars_follow_programs(view)
    db = open_store(mode)
    if view.admin:
        db = admin_store(db)  # saved as the role viewed as, marked "(admin)" in the audit log
    db = signed_in_store(db)  # with sign-in on, each change carries its person's one-way tag (Your changes, Undo)
    version = db.version()  # before the plans are read: a write in between only means reading them again (fresh)
    key = plans_key(db.fingerprint(), rstore.can(view.role, "publish"))  # likewise never newer than the plans
    snap, violations, attention, plans = load_planned(mode, view.role, db)
    # Rules as changed on Conflicts > Rules, for everything this run works out (hour limits on Staff,
    # who's free, Find availability). A context variable: this session's script thread only.
    catalog.activate(rulesettings.overrides(plans))
    # Seasons judged as this mode judges them (the moving sample on its template days) for every rule a page runs
    # itself: Find a time, a trial week, ways to fix it. Likewise a context variable.
    rules.judge_seasons_by(sampleshift.seasons(mode))
    if st.session_state.get("_rb_access_open"):
        _access_dialog()
    return Context(snap, violations, attention, view, data.app_today(base.events, base.mode, base.window), db, plans,
                   version, key)


def fresh(ctx: Context) -> Context:
    """`ctx` with Roundup's store as it is now. A pop-up (st.dialog) is a fragment: a click in it runs only the
    pop-up again, with the context of the page's last run, so after a change saved there (Assign and publish, a
    best fit in Details) it would still show the schedule from before the change. Pop-ups that save call this
    first. Read again only when the store has changed since (cached by the store's fingerprint, as every run is);
    the page behind catches up when the pop-up closes."""
    # A pop-up's own run (a fragment's) judges seasons as its page did (context()).
    rules.judge_seasons_by(sampleshift.seasons(getattr(ctx.snap, "mode", "")))
    db = ctx.store
    if db is None or ctx.version < 0:
        return ctx
    now = db.version()
    if now == ctx.version:
        return ctx
    key = plans_key(db.fingerprint(), ctx.can("publish"))  # before the plans, as in context()
    snap, violations, attention, plans = load_planned(ctx.snap.mode, ctx.view.role, db)
    catalog.activate(rulesettings.overrides(plans))
    return replace(ctx, snap=snap, violations=violations, attention=attention, plans=plans, version=now,
                   plans_key=key)


# ---------------------------------------------------------------------------
# Branding, light and dark
# ---------------------------------------------------------------------------
# Page colors are CSS variables; a tiny script marks <html data-rb-theme="dark">
# when Streamlit's dark theme is active, so the same CSS serves both modes.
# Components that render in their own frame (the calendar) and charts get
# colors from is_dark() instead.
LIGHT = {"heading": C.NAVY, "ink": C.INK, "muted": C.GREY, "card": C.WHITE, "surface": C.NAVY_TINT_10,
         "border": "#D5DCE3", "grid": "#E3E7EC", "today": "#EEF3F8", "accent": C.ORANGE, "link": C.NAVY,
         "chip_bg": C.WHITE}
DARK = {"heading": "#9CC3E6", "ink": "#F2F4F7", "muted": "#A9AFB8", "card": "#151A24", "surface": "#1A1F2B",
        "border": "#2B3240", "grid": "#262C38", "today": "#17233A", "accent": C.ORANGE, "link": "#9CC3E6",
        "chip_bg": "#151A24"}
# High contrast (the "High contrast" setting, or a device that asks for more contrast): every
# text color reaches 7:1 (WCAG AAA) and lines and borders are dark (or light) enough to see.
LIGHT_HC = {"heading": "#002A4A", "ink": "#000000", "muted": "#2E2E2E", "card": "#FFFFFF", "surface": "#F1F4F7",
            "border": "#4A4A4A", "grid": "#7A7A7A", "today": "#E3ECF5", "accent": C.ORANGE, "link": "#002A4A",
            "chip_bg": "#FFFFFF"}
DARK_HC = {"heading": "#CDE3F7", "ink": "#FFFFFF", "muted": "#DADDE2", "card": "#000000", "surface": "#0C1018",
           "border": "#B9C0CB", "grid": "#68707D", "today": "#0F2038", "accent": "#E07A2E", "link": "#CDE3F7",
           "chip_bg": "#000000"}
# "accent" (--rb-accent) is Moab Orange, and orange means "needs people" only (theme.py): today, the page you're on
# and something due are marked in "heading" (navy), a conflict in theme.CONFLICT's colors.
# The top bar on a narrow phone (inject_css): (a screen at most this many px wide, NAC's logo's height, Roundup's
# mark's height). NAC's logo always stays; the word "Roundup" is half the logo's height.
LOCKUP_NARROW = ((400, 34, 44), (340, 28, 38))


def is_dark() -> bool:
    try:
        return (st.context.theme.type or "light") == "dark"
    except Exception:  # noqa: BLE001 - no browser context (tests)
        return False


def pal() -> dict[str, str]:
    if settings().contrast:
        return DARK_HC if is_dark() else LIGHT_HC
    return DARK if is_dark() else LIGHT


def swatch(key: str) -> dict[str, str]:
    """A calendar's colors for the current theme and contrast setting."""
    return calendars.swatch(key, is_dark(), settings().contrast)


def _vars(p: dict[str, str], dark: bool, high_contrast: bool = False) -> str:
    out = [f"--rb-{k}:{v};" for k, v in p.items()]
    for key in C.CALENDARS:
        sw = calendars.swatch(key, dark, high_contrast)
        out += [f"--cal-{key}-bar:{sw['bar']};", f"--cal-{key}-fill:{sw['fill']};", f"--cal-{key}-text:{sw['text']};"]
    out.append(theme.css_vars(dark, high_contrast, p["card"], p["ink"]))
    return "".join(out)


# Buttons that show only an arrow get a spoken name here (screen readers would otherwise read
# the icon's name, "chevron_left"). Keys are widget keys; tests/test_access.py checks that every
# icon-only button in the views has one.
BUTTON_NAMES = {"home_prev": "Previous day", "home_next": "Next day", "cal_prev": "Previous", "cal_next": "Next",
                "prog_prev": "Previous week", "prog_next": "Next week", "needs_prev": "Previous day",
                "needs_next": "Next day", "asg_prev": "Previous week", "asg_next": "Next week",
                "my_prev": "Previous two weeks", "my_next": "Next two weeks"}


def _theme_marker() -> str:
    """The page script. Streamlit passes st.html through DOMPurify, which drops a script or style block whose
    text has a "<" followed by a letter, "/" or "!" (it reads it as markup), and then the script silently never
    runs: so never such a "<" in its code or its comments (tests/test_polish_followups.py checks)."""
    names = ",".join(f"'{k}':'{v}'" for k, v in BUTTON_NAMES.items())
    return ("""
<script>
(function () {
  if (window.__rbThemeMarker) return;
  window.__rbThemeMarker = true;
  var names = {%s};
  var logoAlt = %s;
  function apply() {
    // st.logo calls every logo "Logo"; say whose it is.
    document.querySelectorAll('[data-testid="stHeaderLogo"], [data-testid="stSidebarLogo"]').forEach(function (i) {
      if (i.alt !== logoAlt) i.alt = logoAlt;
    });
    var app = document.querySelector('.stApp') || document.body;
    var m = (getComputedStyle(app).backgroundColor || '').match(/\\d+/g);
    if (m) {
      var lum = 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2];
      var mode = lum < 128 ? 'dark' : 'light';
      if (document.documentElement.dataset.rbTheme !== mode) document.documentElement.dataset.rbTheme = mode;
    }
    var more = document.getElementById('rb-btn-names');
    var all = Object.assign({}, names, more ? JSON.parse(more.dataset.names || '{}') : {});
    Object.keys(all).forEach(function (k) {
      document.querySelectorAll('.st-key-' + k + ' button').forEach(function (b) {
        if (b.getAttribute('aria-label') !== all[k]) b.setAttribute('aria-label', all[k]);
      });
    });
    // "Skip to the page": the first stop for the Tab key, past the menu and sidebar to the page's heading.
    if (!document.getElementById('rb-skip')) {
      var a = document.createElement('a');
      a.id = 'rb-skip'; a.href = '#'; a.className = 'rb-skip'; a.textContent = 'Skip to the page';
      a.addEventListener('click', function (e) {
        e.preventDefault();
        var main = document.querySelector('[data-testid="stMain"]');
        var h = main && (main.querySelector('h1') || main);
        if (!h) return;
        if (!h.hasAttribute('tabindex')) h.setAttribute('tabindex', '-1');
        h.focus();
        h.scrollIntoView({block: 'start'});
      });
      document.body.insertBefore(a, document.body.firstChild);
    }
  }
  /*RB_BAR*/
  // On a phone the menu covers the page: picking a page from it folds it away, as an app's menu does.
  document.addEventListener('click', function (e) {
    var link = e.target.closest && e.target.closest('[data-testid="stSidebar"] [data-testid="stPageLink"] a');
    if (!link || window.innerWidth >= 768) return;
    setTimeout(function () {
      var close = document.querySelector('[data-testid="stSidebarCollapseButton"] button');
      if (close) close.click();
    }, 50);
  }, true);
  // The Calendar fills the window below the header: measure where its frame starts, and let CSS size it
  // (--rb-cal-top). The time grid scrolls inside the calendar; the page itself doesn't. It measures the calendar's
  // own box, which stays while a new frame loads: a frame not yet laid out measured 0, and the calendar ran far
  // past the window until the next measure.
  function fit() {
    var f = document.querySelector('.st-key-cal_frame');
    if (!f) return;
    var r = f.getBoundingClientRect();
    if (!r.width && !r.height) return;
    var sc = document.querySelector('[data-testid="stMain"]');
    var top = Math.round(r.top + (sc ? sc.scrollTop : 0) + window.scrollY);
    var cur = document.documentElement.style.getPropertyValue('--rb-cal-top');
    if (cur !== top + 'px') document.documentElement.style.setProperty('--rb-cal-top', top + 'px');
  }
  window.addEventListener('resize', fit);
  // Home's Time blocks grid when its blocks don't all fit: "Earlier" and "Later" under it (shown by the page's CSS)
  // move it one block at a time, and each is greyed out at its end.
  function ovNav(f) {
    var nav = f.nextElementSibling;
    if (!nav || !nav.classList.contains('rb-ov-nav')) return;
    var atStart = f.scrollLeft <= 2, atEnd = f.scrollLeft + f.clientWidth >= f.scrollWidth - 2;
    nav.querySelectorAll('button[data-dir]').forEach(function (b) {
      var off = b.getAttribute('data-dir') === '-1' ? atStart : atEnd;
      if (b.disabled !== off) b.disabled = off;
    });
  }
  function ovAll() { document.querySelectorAll('.rb-overlay').forEach(ovNav); }
  document.addEventListener('scroll', function (e) {
    var t = e.target;
    if (t && t.classList && t.classList.contains('rb-overlay')) ovNav(t);
  }, true);
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.rb-ov-nav button[data-dir]');
    var f = b && b.parentElement.previousElementSibling;
    if (!f || !f.classList.contains('rb-overlay')) return;
    var col = f.querySelector('thead th:nth-child(2)');
    var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    f.scrollBy({left: Number(b.getAttribute('data-dir')) * (col ? col.getBoundingClientRect().width : f.clientWidth / 2),
                behavior: calm ? 'auto' : 'smooth'});
  });
  // An answered To do row's receipt (st-key-rb_todo_ud_ and the row's key) takes the row's place: while it shows
  // it keeps the row's last height (CSS centres its words), so nothing under it moves up. Each row's height is
  // noted as it is drawn and whenever it changes.
  var rowHeights = {}, held = [];
  var rowWatch = window.ResizeObserver ? new ResizeObserver(function (es) {
    es.forEach(function (e) { note(e.target); });
  }) : null;
  function rowOf(box) {
    var m = /(?:^|\\s)st-key-rb_todo_u(d|\\d+i?)_([A-Za-z0-9_-]+)/.exec(box.className || '');
    return m ? {done: m[1] === 'd', key: m[2]} : null;
  }
  function note(box) {
    var r = rowOf(box);
    if (r && !r.done && box.isConnected) rowHeights[r.key] = box.getBoundingClientRect().height;
  }
  function minFor(box, h) {  // a min-height that makes the box h pixels tall, border and padding included
    var cs = getComputedStyle(box);
    if (cs.boxSizing !== 'border-box') {
      h -= parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + parseFloat(cs.borderTopWidth)
           + parseFloat(cs.borderBottomWidth);
    }
    return Math.max(0, Math.round(h)) + 'px';
  }
  // A receipt is held the moment it's drawn, before the browser paints it (holdReceipts runs straight from the
  // page's change, measuring nothing): held a frame later, it showed at its own height for that frame.
  function holdReceipts() {
    document.querySelectorAll('[class*="st-key-rb_todo_ud_"]').forEach(function (box) {
      var r = rowOf(box);
      if (r && r.done && held.indexOf(box) < 0 && rowHeights[r.key]) {
        box.style.minHeight = minFor(box, rowHeights[r.key]);
        held.push(box);
      }
    });
  }
  function holdRows() {
    held = held.filter(function (box) {
      var r = rowOf(box);
      if (box.isConnected && r && r.done) return true;
      box.style.minHeight = '';
      return false;
    });
    document.querySelectorAll('[class*="st-key-rb_todo_u"]').forEach(function (box) {
      var r = rowOf(box);
      if (!r || r.done) return;
      if (!box.rbRowSeen) { box.rbRowSeen = true; if (rowWatch) rowWatch.observe(box); }
      note(box);
    });
    holdReceipts();
  }
  window.addEventListener('resize', function () {
    held.forEach(function (box) { box.style.minHeight = ''; });
    held = [];
    rowHeights = {};
  });
  // The calendar's place and the receipts are checked again before the next frame is painted whenever the page
  // changes (a calendar drawn anew, the parts above it growing or shrinking, a row answered), so nothing shows
  // for a moment at the last place's height.
  var asked = false;
  function soon() {
    if (asked) return;
    asked = true;
    rbMeta();  // the header's words into the top bar's corner at once (brand.bar_script), before the frame is drawn
    requestAnimationFrame(function () { asked = false; fit(); holdRows(); ovAll(); });
  }
  var pageSwap = window.MutationObserver ? new MutationObserver(function () { holdReceipts(); soon(); }) : null;
  var pageWatch = window.ResizeObserver ? new ResizeObserver(soon) : null;
  function watchPage() {
    var main = document.querySelector('[data-testid="stMain"]');
    if (!main || main.rbPageWatched) return;
    main.rbPageWatched = true;
    if (pageSwap) pageSwap.observe(main, {childList: true, subtree: true, attributes: true, attributeFilter: ['class']});
    if (pageWatch) pageWatch.observe(main.querySelector('[data-testid="stMainBlockContainer"]') || main);
  }
  // A box (st-key-rb_hold_...) keeps its room while what's in it is drawn anew: a chart started afresh (a picked
  // bar starts the Timeline over, so the next pick counts) or another view of the day (Home's Timeline, Time
  // blocks, List), so what's under it never jumps up and back down. It's watched: as soon as its contents change
  // or go stale (before the browser lays the page out again) and whenever its size does, its frame holds the last
  // height until the box is drawn again. A chart's own box (rb_hold_tl_...) is drawn once its chart is; any other
  // box once the run is over (a part can arrive after the one before it has gone), nothing in it is left over from
  // the last run and every chart and chart box in it is drawn (a chart's box arrives empty, its chart a moment
  // later).
  var watch = window.ResizeObserver ? new ResizeObserver(function (es) { es.forEach(function (e) { hold(e.target); }); })
                                    : null;
  var swap = window.MutationObserver ? new MutationObserver(function (ms) {
    var seen = [];
    ms.forEach(function (m) {  // the box the change is in, then each box around it, innermost first
      var box = m.target.closest ? m.target.closest('[class*="st-key-rb_hold_"]') : null;
      while (box) {
        if (seen.indexOf(box) < 0) { seen.push(box); hold(box); }
        box = box.parentElement ? box.parentElement.closest('[class*="st-key-rb_hold_"]') : null;
      }
    });
  }) : null;
  function chartDrawn(c) { return c.getBoundingClientRect().height > 0 && !!c.querySelector('canvas, svg'); }
  function isDrawn(box) {
    var charts = box.querySelectorAll('[data-testid="stVegaLiteChart"]');
    if (/(^| )st-key-rb_hold_tl_/.test(box.className)) return Array.prototype.some.call(charts, chartDrawn);
    var app = document.querySelector('[data-testid="stApp"]');
    if (app && app.getAttribute('data-test-script-state') === 'running') return false;
    return !!box.querySelector('[data-testid="stElementContainer"]') && !box.querySelector('[data-stale="true"]')
      && Array.prototype.every.call(charts, chartDrawn)
      && Array.prototype.every.call(box.querySelectorAll('[class*="st-key-rb_hold_"]'), isDrawn);
  }
  function hold(box) {
    var frame = box.parentElement;
    if (!frame) return;
    var drawn = isDrawn(box);
    if (drawn) {
      if (frame.style.minHeight) frame.style.minHeight = '';
      box.rbHeight = box.getBoundingClientRect().height;
    } else if (box.rbHeight && !frame.style.minHeight) {
      frame.style.minHeight = box.rbHeight + 'px';
    }
  }
  // The end of a run lets the boxes go (each is looked at again when the run starts or stops).
  var runWatch = window.MutationObserver ? new MutationObserver(function () {
    document.querySelectorAll('[class*="st-key-rb_hold_"]').forEach(hold);
  }) : null;
  function holdAll() {
    var app = document.querySelector('[data-testid="stApp"]');
    if (app && runWatch && !app.rbRunWatched) {
      app.rbRunWatched = true;
      runWatch.observe(app, {attributes: true, attributeFilter: ['data-test-script-state']});
    }
    document.querySelectorAll('[class*="st-key-rb_hold_"]').forEach(function (box) {
      if (box.rbWatched) return;
      box.rbWatched = true;
      if (watch) watch.observe(box);
      if (swap) swap.observe(box, {childList: true, subtree: true, attributes: true, attributeFilter: ['data-stale']});
      hold(box);
    });
  }
  var root = document.documentElement;
  apply();
  rbBar();
  fit();
  watchPage();
  holdRows();
  holdAll();
  // The side menu glides only once the page has been drawn (CSS scopes the glide to html.rb-ready): a reload,
  // a new page or the switch to dark mode lands with everything in place.
  requestAnimationFrame(function () { requestAnimationFrame(function () {
    setTimeout(function () { root.classList.add('rb-ready'); }, 350);
  }); });
  setInterval(function () { apply(); rbBar(); fit(); watchPage(); holdAll(); }, 400);
})();
</script>""" % (names, json.dumps(C.LOGO_ALT))).replace("/*RB_BAR*/", brand.bar_script(C.LOGO_ALT))


# Home's tiles by tone: r red (no instructor), o orange (needs people, and nothing else), k a conflict, a waiting for
# your yes (navy), g nothing to fix (n, neutral, has no rule): the button's box, then the color of its number and
# words.
TILE_TONES = {
    "r": ("background:var(--st-no_instructor-fill); border:2px solid var(--st-no_instructor-border)",
          "var(--st-no_instructor-text)"),
    "o": ("background:var(--st-needs-fill); border:2px solid var(--st-needs-border)", "var(--st-needs-text)"),
    "k": ("border:2px dashed var(--st-conflict-border)", ""),
    "a": ("border:2px solid var(--rb-heading)", ""),
    "g": ("border-left:5px solid var(--st-ready-border)", ""),
}


def tile_tones_css(tones: list[str], contrast: bool = False) -> str:
    """The rules that give each of Home's tiles its tone, by its place in the row (.st-key-rb_kpi_<i>), written
    for each run. A tile's key never carries its tone: a key that changed with it (a day with a conflict after one
    without) made Streamlit keep the old tile beside the new one while the page ran, and the row fell to two
    columns and back. High contrast keeps each tone's edge over its own plain dark one."""
    out = []
    for i, tone in enumerate(tones):
        if tone not in TILE_TONES:
            continue
        box, text = TILE_TONES[tone]
        if contrast:
            box = "; ".join(f"{d} !important" if d.startswith("border") else d for d in box.split("; "))
        tile = f".st-key-rb_kpis .st-key-rb_kpi_{i}"
        out.append(f"{tile} button {{ {box}; }}")
        if text:
            out.append(f"{tile} button p, {tile} button strong, {tile} button [data-testid=\"stIconMaterial\"] "
                       f"{{ color:{text}; }}")
    return "\n".join(out)


# The barn cat's run while a page loads (_frame_css): seconds for one lap across the window and for one stride (the
# sprite's four steps). Styles that carry the class CALM keep it still: the Less motion setting's and the TV board's.
CAT_LAP_S = 2.2
CAT_STRIDE_S = .32
CALM = "rb-calm"

# A greyed-out control shows the plain arrow, never the red "not allowed" cursor (owner, Dec 22: "Hovering over items
# should never produce a red cross through"); its words already say why it's grey. These widgets are greyed out as a
# whole when their own input is (_frame_css).
GREYED_WIDGETS = ("stNumberInput", "stTextInput", "stTextArea", "stSelectbox", "stMultiSelect", "stDateInput",
                  "stTimeInput", "stCheckbox", "stRadio", "stSlider")


def _frame_css() -> str:
    """The page's frame: the top bar, the sidebar and the page's margins. Sent first, in a plain text block, and
    again in the main styles: Streamlit loads the code for each kind of block on its first use, so which of the two
    lands first varies (on a fresh load it is often the main styles), and the bar, the sidebar and the page take
    their place with whichever comes first instead of jumping when the other arrives. (Before either, for about a
    tenth of a second of a fresh load, the page shows Streamlit's own layout: no Streamlit block can style the page
    sooner.)

    The sidebar keeps one width and only slides; on a computer the page's left edge moves with the sidebar's
    right edge (Streamlit's own way squeezes the width to nothing, which runs ahead of the slide). The glide
    itself starts only once the page has been drawn (inject_css, html.rb-ready). Before the sidebar is drawn,
    the page already keeps its room on a computer (Streamlit opens it there). The bar is sized in pixels
    (--rb-bar, smaller on phones) so larger text doesn't make it eat the screen; navy in every mode, with an
    orange rule under it. The page's side margins grow with the window, from 16px on a phone to 80px.

    Calm runs live here too, since this block never changes (the main styles are swapped when a setting
    changes, and for that moment their rules are gone): what's on screen stays crisp while the page works out
    the next answer (as on the TV board; Streamlit's grey-out made every click flash), a part still loading
    keeps its room without flashing a grey placeholder, and a run that takes longer than half a second shows the
    barn cat below in place of Streamlit's running figure (both appear at the same moment).

    The barn cat (brand.BARN_CAT_SVG) runs along the bar's orange line from the window's left edge to its right,
    one lap every CAT_LAP_S seconds while the run lasts, its paws on the line and the line drawn out behind it from
    the left (the bar's own rule goes navy meanwhile); its legs and tail step through the sprite's frames, one
    stride every CAT_STRIDE_S seconds, and it bobs up one of its pixels for the stride's middle two steps. Its size,
    steps, bob and the line's end are whole screen pixels (rounded where a pixel of it isn't), so it stays crisp. When
    the run ends the cat and its trail go and the whole orange rule is back. It runs behind the logos (#rb-brand
    sits above the bar), so NAC's logo is never covered; only the bar's own pseudo-elements draw it, so nothing
    moves and a screen reader reads nothing. With less motion (the device's own setting, or the Less motion
    setting and the TV board, whose styles carry the class CALM), and on paper, there is no cat: one thin, still
    line under the bar instead.

    Nothing greyed out shows the red "not allowed" cursor, only the plain arrow: a greyed-out button (Streamlit's
    own rule, a class and two pseudo-classes, beat Roundup's on hover: Home's tiles that read 0, Publish on a draft
    with a conflict, a number box's step at its limit), anything Streamlit marks data-disabled, and every part of a
    widget whose own input is greyed out (GREYED_WIDGETS: a rule's settings Roundup won't let this role change).

    A week board's two switches, while they load, each hold a switch's size (not a button's 2.5rem), so
    the row doesn't shrink under the board when they draw; with bigger targets they are 44px (access.TARGETS_CSS).
    The page keeps its scroll bar's room from the start: when a page grew taller than the window while it was
    drawn, the bar arrived, the page lost 10px of width, and a row of program chips wrapped again, moving the
    board under it down a row. The attention strip under the header takes its size here too (its colors come with
    the main styles), and its links' row holds a link's height while the links load (a placeholder twice as tall
    stood there, and everything under the strip moved up 20px when they arrived): a link is its line of text
    (1.72rem) and 2px above and below, less the .375rem Streamlit takes back on each side, and at least 44px tall
    on a touch screen (access.TARGETS_CSS does the same for bigger targets). The bar is fixed over the page, so the
    page's scroller (stMain) and the document keep its height as scroll padding: a control the keyboard brings into
    view stops just under the bar, never under it (WCAG 2.2, focus not obscured). No comments in the CSS itself: this
    block is plain text, sent on one line."""
    run = '[data-testid="stStatusWidgetRunningIcon"]'
    cat = f'html:not(:has(.{CALM})):has({run}) header[data-testid="stHeader"]'
    w, h = brand.BARN_CAT_SIZE
    px, frames = brand.BARN_CAT_PX, len(brand.BARN_CAT_FRAMES)
    cat_w, cat_h = round(w * px), round(h * px)
    paws, bob = round(brand.BARN_CAT_PAWS * px), max(1, round(px))
    greyed = ", ".join(f'[data-testid="{t}"]' for t in GREYED_WIDGETS)
    grey_input = 'input:disabled, textarea:disabled, [role="slider"][aria-disabled="true"]'
    return f"""
:root {{ --rb-bar: 68px; --rb-logo: 48px; --rb-side: 300px; }}
.block-container {{ padding-top: calc(var(--rb-bar) + 1rem) !important; padding-left: clamp(16px, 4vw, 80px) !important;
  padding-right: clamp(16px, 4vw, 80px) !important; }}
header[data-testid="stHeader"] {{ background: {C.NAVY} !important; height: var(--rb-bar) !important;
  min-height: 0 !important; border-bottom: 3px solid {C.ORANGE}; position: fixed !important; left: 0 !important;
  right: 0 !important; width: auto !important; z-index: 999993 !important; }}
[data-testid="stHeaderLogoContainer"], [data-testid="stSidebarHeader"] {{ display: none !important; }}
[data-testid="stSidebar"] {{ position: fixed !important; top: var(--rb-bar) !important; left: 0 !important;
  bottom: 0 !important; height: auto !important; margin-top: 0 !important; min-height: 0 !important;
  width: var(--rb-side) !important; min-width: var(--rb-side) !important; max-width: var(--rb-side) !important;
  border-right: 1px solid var(--rb-border, #D5DCE3); transform: translateX(0) !important; transition: none !important; }}
[data-testid="stSidebar"][data-collapsed="true"] {{ transform: translateX(-100%) !important; box-shadow: none !important; }}
[data-testid="stSidebar"] > div, [data-testid="stSidebarContent"] {{ height: 100% !important; min-height: 0 !important; }}
[data-testid="stSidebarContent"] {{ padding-top: .85rem; scrollbar-gutter: auto !important; }}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] code {{ white-space: nowrap; }}
[data-testid="stMain"] {{ scrollbar-gutter: stable; }}
html, [data-testid="stMain"] {{ scroll-padding-top: calc(var(--rb-bar) + .5rem); }}
.st-key-rb_strip {{ padding:.3rem .6rem; margin:-.35rem 0 .5rem 0; border:1px solid transparent; border-left-width:6px; }}
.st-key-rb_strip [data-testid="stMarkdownContainer"] p {{ margin:0; }}
.st-key-rb_strip button {{ min-height:2.25rem !important; padding:.15rem .7rem !important; }}
.st-key-rb_strip_links {{ margin:-.55rem 0 .55rem 0; }}
.st-key-rb_strip_links [data-testid="stPageLink"] p {{ font-size:.86rem; }}
.st-key-rb_strip_links [data-testid="stSkeleton"] {{ height:1.22rem !important; }}
@media (pointer: coarse) {{ .st-key-rb_strip_links [data-testid="stSkeleton"] {{
  height:calc(max({access.TARGET_PX}px, 1.72rem) - .5rem) !important; }} }}
.rb-strip {{ display:flex; flex-wrap:wrap; align-items:center; gap:.35rem .5rem; padding:.4rem .7rem;
  margin:-.35rem 0 .7rem 0; border:1px solid transparent; border-left-width:6px; font-size:.9rem; line-height:1.4; }}
.rb-strip .rb-strip-item {{ display:inline-flex; gap:.3rem; align-items:baseline; white-space:nowrap; }}
@media (min-width: 768px) {{
  [data-testid="stSidebar"][data-collapsed="false"] ~ div {{ margin-left: var(--rb-side); }} }}
@media (min-width: 769px) {{
  [data-testid="stAppViewContainer"]:not(:has(> [data-testid="stSidebar"])) > div:has(> [data-testid="stMain"]) {{
    margin-left: var(--rb-side); }} }}
@media (max-width: 767px) {{ :root {{ --rb-side: min(320px, 86vw); }} }}
@media (max-width: {access.PHONE_MAX_PX}px) {{
  :root {{ --rb-bar: 60px; --rb-logo: 40px; }}
  .block-container {{ padding-left: 1rem !important; padding-right: 1rem !important;
    padding-top: calc(var(--rb-bar) + .75rem) !important; padding-bottom: 3rem !important; }} }}
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] style.rb-frame) {{ display: none !important; }}
@media (min-width: {CORNER_MIN_PX}px) {{ [data-testid="stElementContainer"]:has(#rb-meta-src) {{ display: none !important; }} }}
html:not(.rb-ready) [data-testid="stLayoutWrapper"]:has(> .st-key-rb_menu_box):not(:has([data-testid="stPageLink"])) ~ * {{
  display: none !important; }}
[data-stale="true"], .stale-element {{ opacity:1 !important; transition:none !important; }}
[data-testid="stSkeleton"] {{ visibility:hidden !important; }}
.st-key-rb_week_toggles [data-testid="stSkeleton"] {{ height:1.5rem !important; width:9.25rem !important; }}
header[data-testid="stHeader"]::after {{ content:""; position:absolute; left:0; right:0; bottom:-6px; height:3px;
  background:var(--rb-link, {C.NAVY}); opacity:0; pointer-events:none; }}
html:has({run}) header[data-testid="stHeader"]::after {{ opacity:.85; transition:opacity 200ms ease; }}
[data-testid="stStatusWidget"]:has({run}) {{ visibility:hidden; }}
button:disabled, button:disabled:hover, [data-disabled]:not([data-disabled="false"]),
:is({greyed}):has({grey_input}) * {{ cursor:default !important; }}
@media screen and (prefers-reduced-motion: no-preference) {{
  {cat} {{ border-bottom-color:{C.NAVY}; }}
  {cat}::before {{ content:""; position:absolute; right:calc(100% - {paws}px); bottom:-3px;
    width:calc(100vw + {cat_w}px); height:3px; background:{C.ORANGE}; pointer-events:none;
    animation:rb-cat-run {CAT_LAP_S}s linear infinite; }}
  {cat}::after {{ right:auto; bottom:0; width:{cat_w}px; height:{cat_h}px; opacity:1; transition:none;
    background:url("{brand.barn_cat_uri()}") 0 0 / {cat_w * frames}px {cat_h}px no-repeat;
    animation:rb-cat-run {CAT_LAP_S}s linear infinite, rb-cat-step {CAT_STRIDE_S}s steps({frames}) infinite,
      rb-cat-bob {CAT_STRIDE_S}s steps(2, jump-none) -{CAT_STRIDE_S / frames:g}s infinite; }} }}
@keyframes rb-cat-run {{ from {{ translate:-{cat_w}px 0; }} to {{ translate:100vw 0; }} }}
@keyframes rb-cat-step {{ to {{ background-position:-{cat_w * frames}px 0; }} }}
@keyframes rb-cat-bob {{ to {{ transform:translateY(-{bob}px); }} }}
"""


def inject_css() -> None:
    """The page's styles, the theme marker script and (on the Azure copy) the sign-in checks. The frame (the top
    bar, the sidebar's place, the page's margins) goes first, in a plain text block, and again at the top of the
    main styles (_frame_css says why): with whichever the browser draws first, the bar and the sidebar land in
    place."""
    st.markdown("<style class='rb-frame'>" + " ".join(_frame_css().split()) + "</style>", unsafe_allow_html=True)
    dept_rules = "\n".join(
        f".rb-dept-{i} {{ background:{d['bg']}; color:{d['text']}; }}" for i, d in enumerate(C.DEPARTMENTS.values()))
    cal_rules = "\n".join(
        f".rb-cal-{k} {{ --bar: var(--cal-{k}-bar); --fill: var(--cal-{k}-fill); --text: var(--cal-{k}-text); }}\n"
        f".st-key-calon_{k} label > span + div {{ border-color: var(--cal-{k}-bar) !important; }}\n"
        f".st-key-calon_{k} label:has(input:checked) > span + div "
        f"{{ background-color: var(--cal-{k}-bar) !important; border-color: var(--cal-{k}-bar) !important; }}\n"
        f'[class*="st-key-evb-{k}-"] button {{ background: var(--cal-{k}-fill) !important; '
        f"border:1px solid var(--cal-{k}-bar) !important; border-left:5px solid var(--cal-{k}-bar) !important; "
        f"color: var(--cal-{k}-text) !important; }}\n"
        f".st-key-calon_{k} label:has(input:checked), .st-key-prognav_{k} {{ --bar: var(--cal-{k}-bar); "
        f"--fill: var(--cal-{k}-fill); --text: var(--cal-{k}-text); }}"
        for k in C.CALENDARS)
    # The Time blocks grid gives each block column a readable width: the table knows how many blocks it has.
    overlay_cols = "\n".join(f".rb-overlay .rb-board:has(thead th:nth-child({n + 1})) {{ --rb-blocks:{n}; }}"
                             for n in range(1, 13))
    # ...and as many whole block columns as fit beside the names share the frame's inner width (2px of border;
    # each threshold keeps .2rem for it, so a column is never under 7.5rem).
    overlay_fit = "\n".join(f"@container rb-ov (min-width: {9.7 + 7.5 * n:g}rem) {{ .rb-overlay {{ "
                            f"--rb-col:calc((100cqw - 9.5rem - 2px) / {n}); }} }}" for n in range(1, 13))
    # ...and a grid of n blocks in a frame narrower than that shows the line that says more are to the side.
    overlay_nav = "\n".join(f"@container rb-ov (width < {9.7 + 7.5 * n:g}rem) {{ .rb-overlay:has(> .rb-board "
                            f"thead th:nth-child({n + 1}):last-child) + .rb-ov-nav {{ display:flex; }} }}"
                            for n in range(2, 13))
    # A board of a whole week (six columns or more) whose cells carry their column's name; a board of two half
    # days or of the parts of a day has room for its few columns and stays a grid.
    week_board = ".rb-board-wrap:has(td[data-label]):has(thead th:nth-child(6))"
    # Home's Who's working: four columns that need about 36rem at any text size (a name and its hours never break).
    working_board = ".rb-board-wrap.rb-working"
    s = settings()
    # A device that asks for more contrast gets the high-contrast colors without being asked.
    more = ("" if s.contrast else
            f"@media (prefers-contrast: more) {{ :root {{ {_vars(LIGHT_HC, False, True)} }} "
            f"html[data-rb-theme=\"dark\"] {{ {_vars(DARK_HC, True, True)} }} {access.HIGH_CONTRAST_CSS} }}")
    light, dark = (LIGHT_HC, DARK_HC) if s.contrast else (LIGHT, DARK)
    # Less motion: the settings' own styles carry CALM, so no barn cat runs under the bar while a page loads.
    calm = f" class='{CALM}'" if s.motion else ""
    # The frame goes in the main styles too: on a reload the browser often draws this block before the text block,
    # and without the bar's sizes the logo showed at its full size, white over the page, for a moment.
    st.html(f"""
<style>
@import url('{C.GOOGLE_FONTS_URL}');
:root {{ {_vars(light, False, s.contrast)} }}
html[data-rb-theme="dark"] {{ {_vars(dark, True, s.contrast)} }}
{_frame_css()}
html, body, p, li, label, input, textarea, select, td, th, .stMarkdown, [data-testid="stMetricValue"],
[data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {{ font-family: {C.BODY_FONT_STACK}; }}
h1, h2, h3, h4, h5, h6, .rb-heading {{ font-family: {C.HEADING_FONT_STACK} !important; color: var(--rb-heading);
  font-weight: 700 !important; letter-spacing: .01em; }}
h1 {{ font-size: 2.1rem !important; padding-top: .2rem !important; }}
.stButton button, .stDownloadButton button, .stLinkButton a, .stFormSubmitButton button {{
  font-family: {C.HEADING_FONT_STACK}; font-weight: 700; letter-spacing: .03em; border-radius: 8px; }}
/* Targets at least 24 px (WCAG 2.2 target size). Streamlit's help mark beside a label is a 16 px button: its target
   grows to 24 px and its margins give the room back, so the mark and the label beside it stay where they were. A
   radio's choices, one above the other, are each 24 px tall at least. */
[data-testid="stTooltipHoverTarget"] > button:not([data-testid]) {{ min-width:24px; min-height:24px; margin:-4px; }}
[data-testid="stRadio"] label:has(input[type="radio"]) {{ min-height:24px; }}
/* Icons: Material Symbols (already loaded by Streamlit), never emoji. Typographic marks draw as text too. */
html, body {{ font-variant-emoji: text; }}
.rb-ms {{ font-family:'Material Symbols Rounded'; font-weight:normal; font-style:normal; font-size:1.15em; line-height:1;
  display:inline-block; white-space:nowrap; font-feature-settings:'liga'; -webkit-font-smoothing:antialiased;
  vertical-align:-0.2em; margin-right:.25em; user-select:none; letter-spacing:normal; text-transform:none;
  word-wrap:normal; direction:ltr; }}
/* The sidebar: Roundup's name, then the menu in sections, then "View as" and the settings. */
.rb-side-brand {{ display:flex; flex-direction:column; gap:.1rem; margin:-.35rem 0 .5rem .15rem; }}
.rb-side-app {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.05rem;
  text-transform:uppercase; letter-spacing:.08em; }}
.rb-side-sub {{ color:var(--rb-muted); font-size:.8rem; }}
.rb-navhead {{ font-size:.72rem; font-weight:700; text-transform:uppercase; letter-spacing:.1em; color:var(--rb-muted);
  margin:1.15rem 0 .4rem .75rem; line-height:1.2; }}
.rb-navhead.rb-navhead-first {{ margin-top:.35rem; }}
/* The menu sets its own spacing. Streamlit's gaps and negative margins let a highlighted page touch the
   section name above it ("Assignments" ran into "PLAN"). */
.st-key-rb_menu, .st-key-rb_menu [data-testid="stVerticalBlock"] {{ gap:0 !important; }}
.st-key-rb_menu [data-testid="stElementContainer"] {{ margin:0 !important; }}
.st-key-rb_menu [data-testid="stMarkdownContainer"]:has(.rb-navhead) {{ margin-bottom:0 !important; }}
.st-key-rb_menu [data-testid="stPageLink"] a {{ min-height:2.5rem; border-radius:8px; padding:.2rem .6rem; margin:2px 0;
  border-left:3px solid transparent; }}
.st-key-rb_menu [data-testid="stPageLink"] a:hover {{ background:var(--rb-surface); }}
.st-key-rb_menu [data-testid="stPageLink"] a[aria-current="page"] {{ background:var(--rb-surface);
  border-left-color:var(--rb-heading); }}
.st-key-rb_menu [data-testid="stPageLink"] a[aria-current="page"] p,
.st-key-rb_menu [data-testid="stPageLink"] a[aria-current="page"] [data-testid="stIconMaterial"] {{
  color:var(--rb-heading) !important; font-weight:700; }}
.st-key-rb_menu [data-testid="stPageLink"] p {{ font-size:.95rem; white-space:normal !important;
  overflow:visible !important; text-overflow:clip !important; line-height:1.25; }}
.st-key-rb_menu .stExpander {{ margin-top:1.1rem; }}
.st-key-rb_menu .stExpander summary p {{ font-size:.9rem; color:var(--rb-muted); }}
.rb-signed-in {{ display:flex; gap:.4rem; align-items:flex-start; line-height:1.35; margin:.2rem 0 .6rem 0; }}
.rb-side-rule {{ border:0; border-top:1px solid var(--rb-border); margin:.9rem 0 .6rem 0; }}
/* The line above every page: sample or real data, the data's time, the role being viewed. */
.rb-meta {{ display:flex; flex-wrap:wrap; align-items:center; gap:.4rem .7rem; color:var(--rb-muted);
  font-size:.84rem; margin:-.4rem 0 .8rem 0; }}
.rb-meta strong {{ color:var(--rb-ink); font-weight:600; }}
.rb-meta-dot {{ margin:0 .45rem; }}
.rb-badge {{ display:inline-flex; align-items:center; gap:.1rem; padding:.08rem .55rem; border-radius:999px;
  border:1px solid var(--rb-heading); color:var(--rb-heading); background:var(--rb-surface); font-weight:700;
  font-size:.78rem; letter-spacing:.02em; white-space:nowrap; }}
.rb-banner-warn {{ border-left-color:var(--rb-ink); }}
/* Cards, status chips and progress (availability, Home) */
.rb-card {{ border:1px solid var(--rb-border); border-radius:10px; background:var(--rb-card); padding:.75rem .95rem;
  margin:.1rem 0 .7rem 0; color:var(--rb-ink); line-height:1.45; }}
.rb-card-alert {{ border-left:5px solid var(--rb-heading); }}
.rb-card-head {{ display:flex; flex-wrap:wrap; align-items:center; gap:.4rem .7rem; justify-content:space-between;
  font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.02rem; }}
.rb-card small, .rb-card .rb-muted {{ color:var(--rb-muted); }}
.rb-chip-status {{ display:inline-flex; align-items:center; padding:.05rem .55rem; border-radius:999px; font-size:.76rem;
  font-weight:700; border:2px solid var(--rb-muted); color:var(--rb-ink); background:var(--rb-chip_bg);
  white-space:nowrap; font-family:{C.BODY_FONT_STACK}; letter-spacing:0; }}
.rb-chip-approved {{ border-color:{C.GREEN}; }}
.rb-chip-proposed {{ border-color:var(--rb-heading); }}
.rb-chip-declined, .rb-chip-missing {{ border-color:var(--rb-ink); }}
.rb-chip-replaced {{ border-style:dotted; color:var(--rb-muted); }}
.rb-summary {{ background:var(--rb-surface); border-radius:8px; padding:.5rem .8rem; margin:.3rem 0 .7rem 0;
  color:var(--rb-ink); border:1px solid var(--rb-border); }}
.rb-note {{ display:flex; gap:.45rem; align-items:flex-start; color:var(--rb-ink); background:var(--rb-surface);
  border-radius:8px; padding:.45rem .75rem; margin:.1rem 0 .6rem 0; border:1px solid var(--rb-border); }}
.rb-progress {{ display:flex; height:.6rem; border-radius:999px; overflow:hidden; background:var(--rb-grid);
  margin:.45rem 0 .3rem 0; border:1px solid var(--rb-border); }}
.rb-progress-sent {{ background:var(--rb-heading); }}
.rb-progress-wait {{ background:repeating-linear-gradient(135deg, var(--rb-heading) 0 3px, transparent 3px 6px); }}
.rb-progress-key {{ display:flex; flex-wrap:wrap; gap:.2rem 1rem; font-size:.82rem; color:var(--rb-muted); }}
.rb-late {{ color:var(--rb-ink); font-weight:700; }}
.rb-empty-state {{ text-align:center; color:var(--rb-muted); padding:1.4rem 1rem; border:1px dashed var(--rb-border);
  border-radius:10px; margin:.3rem 0 .8rem 0; }}
.rb-empty-state .rb-ms {{ display:block; font-size:2rem; margin:0 auto .3rem auto; color:var(--rb-heading); }}
.rb-cov td {{ text-align:center !important; }}
.rb-board tr.rb-is-today .rb-name {{ box-shadow: inset 4px 0 0 var(--rb-heading); }}
.rb-cov-cell {{ display:inline-block; min-width:2.2rem; padding:.1rem .35rem; border-radius:6px; font-weight:700; }}
.rb-cov-none {{ border:2px solid var(--rb-accent); color:var(--rb-ink); }}
.rb-cov-low {{ border:2px solid var(--rb-heading); color:var(--rb-ink); }}
.rb-cov-ok {{ background:var(--rb-surface); color:var(--rb-heading); border:1px solid var(--rb-border); }}
/* KPI tiles (Home) */
.rb-kpis {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(10.5rem, 1fr)); gap:.6rem; margin:.2rem 0 .9rem 0; }}
.rb-kpi {{ border:1px solid var(--rb-border); border-radius:10px; background:var(--rb-card); padding:.6rem .85rem;
  display:flex; flex-direction:column; gap:.05rem; }}
.rb-kpi-n {{ font-family:{C.HEADING_FONT_STACK}; font-size:1.65rem; font-weight:700; color:var(--rb-heading);
  line-height:1.1; }}
.rb-kpi-label {{ color:var(--rb-muted); font-size:.84rem; line-height:1.3; }}
.rb-kpi-alert {{ border:2px dashed var(--st-conflict-border); }}
.rb-kpi-ok {{ border-left:5px solid {C.GREEN}; }}
.rb-kpi .rb-ms {{ color:var(--rb-heading); font-size:1.05rem; }}
/* The same tiles as buttons: each opens the list it counts, keyed by its place in the row (rb_kpi_0...); its
   tone (red, orange, a conflict, nothing to fix, neutral) is a rule of its own (tile_tones_css).
   As many to a row as fit with room for every label's longest word, and never one tile alone on a row: five
   tiles go 5 across, else 3 then 2, else the first across the top and 2 + 2 under it, else one to a row; four
   go 4 across, else 2 + 2. The row's width decides (a container query), so text size and the side menu count.
   Every tile in a row is as tall as the row, its words start at the top, and the numbers share one line. */
[data-testid="stLayoutWrapper"]:has(> .st-key-rb_kpis) {{ container: rb-kpis / inline-size; }}
.st-key-rb_kpis {{ display:grid !important; --rb-kpi-cols:1; --rb-kpi-n:1.65rem;
  grid-template-columns:repeat(var(--rb-kpi-cols), minmax(0, 1fr)) !important; align-items:stretch !important;
  gap:.6rem !important; margin:.2rem 0 .9rem 0; }}
@container rb-kpis (min-width: 18.6rem) {{
  .st-key-rb_kpis {{ --rb-kpi-cols:2; }}
  .st-key-rb_kpis:has(> :nth-child(5):last-child) > :first-child {{ grid-column:1 / -1; }} }}
@container rb-kpis (min-width: 28.2rem) {{
  .st-key-rb_kpis:has(> :nth-child(5):last-child) {{ --rb-kpi-cols:6; }}
  .st-key-rb_kpis:has(> :nth-child(5):last-child) > :nth-child(n) {{ grid-column:span 2; }}
  .st-key-rb_kpis:has(> :nth-child(5):last-child) > :nth-child(n+4) {{ grid-column:span 3; }} }}
@container rb-kpis (min-width: 37.8rem) {{ .st-key-rb_kpis:has(> :nth-child(4):last-child) {{ --rb-kpi-cols:4; }} }}
@container rb-kpis (min-width: 47.4rem) {{
  .st-key-rb_kpis:has(> :nth-child(5):last-child) {{ --rb-kpi-cols:5; }}
  .st-key-rb_kpis:has(> :nth-child(5):last-child) > :nth-child(n) {{ grid-column:auto; }} }}
.st-key-rb_kpis > div {{ width:100% !important; min-width:0; }}
/* The tiles arrive one at a time as a page loads: the row shows once it is whole (the next part of the page has
   arrived after it), so the tiles never jump from two across to five. */
[data-testid="stLayoutWrapper"]:has(> .st-key-rb_kpis):last-child > .st-key-rb_kpis {{ visibility:hidden; }}
/* (Streamlit draws a tile twice, with and without its hover hint, and shows one by the kind of screen: these
   rules leave which one is shown alone.) */
.st-key-rb_kpis > [data-testid="stElementContainer"], .st-key-rb_kpis [data-testid="stButton"] {{
  display:flex !important; flex-direction:column !important; min-width:0; }}
.st-key-rb_kpis [data-testid="stButton"], .st-key-rb_kpis [data-testid="stButton"] > * {{ flex:1 1 auto; }}
.st-key-rb_kpis [data-testid="stTooltipIcon"], .st-key-rb_kpis [data-testid="stTooltipHoverTarget"] {{
  height:100%; width:100%; }}
.st-key-rb_kpis button {{ border:1px solid var(--rb-border); border-radius:10px; background:var(--rb-card);
  padding:.55rem .85rem; min-height:4.4rem; height:100%; flex:1 1 auto; width:100%; justify-content:flex-start;
  text-align:left; align-items:flex-start; gap:.5rem; }}
.st-key-rb_kpis button > div, .st-key-rb_kpis button > div > span {{ justify-content:flex-start !important;
  align-items:flex-start !important; min-width:0; }}
/* The icon sits on the number's line. */
.st-key-rb_kpis button > div > span > span:first-child {{ display:flex; align-items:center; flex:none;
  height:calc(var(--rb-kpi-n) * 1.1); }}
.st-key-rb_kpis button p {{ color:var(--rb-muted); font-size:.84rem; line-height:1.3; text-align:left; margin:0; }}
.st-key-rb_kpis button * {{ white-space:normal !important; overflow:visible !important; text-overflow:clip !important;
  overflow-wrap:normal; word-break:normal; }}
.st-key-rb_kpis button strong {{ display:block; font-family:{C.HEADING_FONT_STACK}; font-size:var(--rb-kpi-n);
  font-weight:700; color:var(--rb-heading); line-height:1.1; }}
.st-key-rb_kpis button [data-testid="stIconMaterial"] {{ color:var(--rb-heading); font-size:1.25rem; }}
.st-key-rb_kpis button:disabled {{ opacity:1; cursor:default; }}
.st-key-rb_kpis button:not(:disabled):hover {{ border-color:var(--rb-heading); }}
/* (Each tile's tone comes from tile_tones_css, written for each run by the tile's place in the row.) */
@media (max-width: 640px) {{ .st-key-rb_kpis {{ gap:.45rem !important; --rb-kpi-n:1.35rem; }}
  .st-key-rb_kpis button {{ padding:.45rem .6rem; min-height:3.6rem; }} }}
@media (max-width: 640px) {{ .rb-kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap:.45rem; }}
  .rb-kpi {{ padding:.5rem .65rem; }} .rb-kpi-n {{ font-size:1.4rem; }} .rb-hide-phone {{ display:none; }}
  .rb-meta {{ gap:.25rem .6rem; }} }}
.rb-rail-head {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1rem;
  margin:.1rem 0 .35rem 0; display:flex; align-items:center; gap:.2rem; }}
/* Changed since you looked (views/changed.py): one line per change, its time then its words, each opening Details. */
ul.rb-chg-list {{ list-style:none; margin:0 0 .4rem 0; padding:0; }}
ul.rb-chg-list li {{ margin:0 0 .35rem 0; padding:0; line-height:1.45; color:var(--rb-ink); }}
ul.rb-chg-list .rb-chg-when {{ color:var(--rb-muted); font-size:.84rem; white-space:nowrap; margin-right:.35rem; }}
button.rb-chg {{ background:none; border:0; margin:0; padding:0; font:inherit; color:var(--rb-link); white-space:normal;
  text-align:left; text-decoration:underline; text-underline-offset:.15em; cursor:pointer; line-height:inherit; }}
button.rb-chg:hover {{ text-decoration-thickness:2px; }}
p.rb-chg-note {{ margin:0 0 .4rem 0; line-height:1.45; color:var(--rb-muted); }}
/* To do (Home): the bottom line, then one row per thing to do, each at least 2.5rem tall. Today's and late
   ones get an accent edge; the words ("due today", "2 days late") say it too. */
.rb-todo-sum {{ color:var(--rb-ink); font-weight:600; margin:.1rem 0 .55rem 0; line-height:1.45; }}
[class*="st-key-rb_todo_u"] {{ min-height:2.5rem; padding:.55rem .85rem !important; gap:.45rem !important; }}
[class*="st-key-rb_todo_u0"] {{ border-left:5px solid var(--rb-heading) !important; }}
/* An answered row's receipt keeps the row's height while it shows (the page script sets it): its words sit in
   the middle. */
[class*="st-key-rb_todo_ud_"] {{ justify-content:center; }}
.rb-todo {{ display:flex; gap:.6rem; align-items:flex-start; line-height:1.4; min-width:0; }}
.rb-todo > .rb-ms {{ color:var(--rb-heading); font-size:1.35rem; margin:.05rem 0 0 0; }}
.rb-todo-text {{ min-width:0; overflow-wrap:break-word; }}
/* A narrow row (a phone, large text, a narrow column): the icon sits in the first line's corner and the lines
   under it take the row's whole width, so a long name ("Camps/Community/Education") still fits whole. */
[class*="st-key-rb_todo_u"] [data-testid="stMarkdownContainer"]:has(> .rb-todo),
[data-testid="stColumn"] [data-testid="stMarkdownContainer"]:has(> .rb-todo) {{ container:rb-todo / inline-size; }}
@container rb-todo (max-width: 22rem) {{ .rb-todo {{ display:flow-root; }}
  .rb-todo > .rb-ms {{ float:left; margin:.05rem .5rem 0 0; }} }}
.rb-todo-title {{ font-weight:700; color:var(--rb-ink); }}
.rb-todo-meta {{ color:var(--rb-muted); font-size:.88rem; }}
.rb-todo-when {{ font-weight:700; color:var(--rb-ink); }}
[class*="st-key-rb_todo_act_"] {{ row-gap:.35rem; }}
[class*="st-key-rb_todo_act_"] [data-testid="stPageLink"] a {{ min-height:2.5rem; }}
/* The top bar: navy, NAC's white logo, white capitals, as on nationalabilitycenter.org. Navy in every
   mode (white on navy is about 11:1), with an orange rule under it like the page header's. Sized in
   pixels (--rb-bar, smaller on phones) so larger text doesn't make the bar eat the screen; the menu
   words still grow with the text. The sidebar's top strip matches it, so the white logo always sits
   on navy. */
/* (The bar's size, colors and place, and the sidebar's, are in _frame_css: they arrive first.) */
[data-testid="stHeader"] [data-testid="stToolbar"] {{ height: 100% !important; align-items: center; }}
[data-testid="stHeaderLogoContainer"] {{ height: auto !important; margin-right: 1.75rem; }}
[data-testid="stHeaderLogo"], [data-testid="stSidebarLogo"] {{ height: var(--rb-logo) !important; width: auto !important;
  max-width: none !important; margin: 0 !important; }}
[data-testid="stTopNavSection"] p {{ color: #FFFFFF !important; font-family: {C.HEADING_FONT_STACK} !important;
  font-weight: 700 !important; text-transform: uppercase; letter-spacing: .06em; font-size: .92rem; }}
[data-testid="stHeader"] button, [data-testid="stHeader"] [data-testid="stIconMaterial"],
[data-testid="stHeader"] [data-testid="stStatusWidget"], [data-testid="stSidebarHeader"] button,
[data-testid="stSidebarHeader"] [data-testid="stIconMaterial"] {{ color: #FFFFFF !important; }}
[data-testid="stHeader"] svg {{ color: #FFFFFF !important; fill: currentColor; }}
[data-testid="stTopNavSection"]:hover, [data-testid="stHeader"] button:hover,
[data-testid="stSidebarHeader"] button:hover {{ background: rgba(255, 255, 255, .14) !important; }}
[data-testid="stHeader"] :focus-visible, [data-testid="stSidebarHeader"] :focus-visible {{
  outline: 3px solid #FFFFFF !important; outline-offset: 2px !important; }}
/* One top bar across the whole window, above the sidebar (brand.py). At its left, always in the same
   place: the menu button and "NAC logo | Roundup". Nothing in the bar moves when the menu opens or closes:
   the sidebar glides in under the bar on the same curve as a sheet on an iPhone (fast out, soft landing),
   and the page eases over to make room. Streamlit's own logo copies and sidebar buttons stay in the page,
   out of sight: the menu button works them. */
:root {{ --rb-ease: cubic-bezier(.32, .72, 0, 1); --rb-glide: 460ms; }}
[data-testid="stExpandSidebarButton"] {{ position: absolute !important; width: 1px !important; height: 1px !important;
  overflow: hidden !important; opacity: 0 !important; pointer-events: none !important; }}
/* The sidebar keeps one width and only slides; on a computer the page's left edge moves with the sidebar's
   right edge, on the same curve and clock, so there is never a gap or a jump between them. (Streamlit's
   own way squeezes the width to nothing, which runs ahead of the slide.)
   It glides only once the page has been drawn (the page script adds html.rb-ready): a reload, a new
   page or the switch to dark mode lands with the menu already in place, and the page doesn't slide. */
html.rb-ready [data-testid="stSidebar"] {{
  transition: transform var(--rb-glide) var(--rb-ease), box-shadow var(--rb-glide) var(--rb-ease) !important; }}
[data-testid="stSidebarResizeHandle"] {{ display: none !important; }}
html.rb-ready [data-testid="stSidebar"] ~ div {{ transition: margin-left var(--rb-glide) var(--rb-ease); }}
/* Inside, the menu settles in a beat behind the panel: a soft fade and a short slide, never a bounce. */
html.rb-ready [data-testid="stSidebarUserContent"] {{ transition: opacity calc(var(--rb-glide) * .8) var(--rb-ease),
  transform var(--rb-glide) var(--rb-ease); }}
[data-testid="stSidebar"][data-collapsed="true"] [data-testid="stSidebarUserContent"] {{ opacity: 0;
  transform: translateX(-14px); }}
#rb-brand {{ position: fixed; top: 0; left: 0; z-index: 999994; height: calc(var(--rb-bar) - 3px);
  display: flex; align-items: center; gap: .55rem; padding: 0 .6rem 0 .55rem; pointer-events: none; }}
#rb-brand > * {{ pointer-events: auto; }}
#rb-menu {{ width: 44px; height: 44px; border-radius: 12px; border: 0; padding: 0; background: transparent;
  color: #FFFFFF; display: grid; place-items: center; cursor: pointer;
  transition: background-color 180ms ease, transform 180ms var(--rb-ease); }}
#rb-menu:hover {{ background: rgba(255, 255, 255, .14); }}
#rb-menu:active {{ transform: scale(.92); background: rgba(255, 255, 255, .22); }}
#rb-menu:focus-visible {{ outline: 3px solid #FFFFFF !important; outline-offset: 1px !important; }}
#rb-menu .rb-pane {{ opacity: 0; transition: opacity 300ms var(--rb-ease); }}
#rb-menu .rb-pane-lines {{ transition: opacity 300ms var(--rb-ease); }}
#rb-menu[aria-expanded="true"] .rb-pane {{ opacity: .9; }}
#rb-menu[aria-expanded="true"] .rb-pane-lines {{ opacity: 0; }}
.rb-lockup {{ display: flex; align-items: center; gap: .8rem; user-select: none; }}
.rb-lockup .rb-nac {{ height: var(--rb-logo); width: auto; display: block; }}
.rb-lockup .rb-rule {{ width: 1px; height: calc(var(--rb-logo) * .62); background: rgba(255, 255, 255, .38); }}
.rb-lockup .rb-mark {{ height: calc(var(--rb-bar) - 10px); width: calc((var(--rb-bar) - 10px) * {brand.ART_RATIO:.4f});
  display: block; flex: none; margin-right: -.1rem; }}
.rb-lockup .rb-word {{ font-family: {C.HEADING_FONT_STACK}; font-weight: 600; color: #FFFFFF; line-height: 1;
  font-size: calc(var(--rb-logo) * .5); letter-spacing: .005em; }}
/* The live corner after the logos (brand.now_html): the date and time, then Park City's weather, in pixels like
   the word "Roundup" so larger text doesn't push it out of the bar. Under 1100px only the time and the
   temperature; on a phone none of it (the phone's own status bar has the time). */
.rb-now {{ display: flex; align-items: center; gap: 14px; margin-left: 10px; color: #FFFFFF; white-space: nowrap;
  font-family: {C.HEADING_FONT_STACK}; user-select: none; }}
.rb-now .rb-rule {{ width: 1px; height: calc(var(--rb-logo) * .62); background: rgba(255, 255, 255, .38); }}
.rb-now .rb-clock, .rb-now .rb-wx-text {{ display: flex; flex-direction: column; justify-content: center; line-height: 1.15; }}
.rb-now .rb-time, .rb-now .rb-temp {{ font-size: 17px; font-weight: 700; }}
.rb-now .rb-date, .rb-now .rb-place {{ font-size: 12.5px; font-weight: 500; color: rgba(255, 255, 255, .84); }}
.rb-now .rb-wx {{ display: flex; align-items: center; gap: 6px; padding: 3px 8px 3px 4px; border-radius: 10px;
  color: #FFFFFF !important; text-decoration: none !important; }}
.rb-now .rb-wx[hidden] {{ display: none; }}
.rb-now .rb-wx .rb-ms {{ font-size: 28px; }}
.rb-now .rb-wx:hover {{ background: rgba(255, 255, 255, .14); }}
.rb-now .rb-wx:focus-visible {{ outline: 3px solid #FFFFFF !important; outline-offset: 1px !important; }}
.rb-now.rb-no-date .rb-date {{ display: none; }}
.rb-now .rb-meta-slot {{ display: flex; flex-direction: column; justify-content: center; gap: 2px; min-width: 0;
  max-width: {CORNER_PX}px; padding-left: 14px; border-left: 1px solid rgba(255, 255, 255, .38); font-size: 12.5px;
  line-height: 1.2; font-weight: 500; }}
.rb-now .rb-meta-slot:empty {{ display: none; }}
.rb-now .rb-corner-top {{ display: flex; align-items: center; gap: 6px; white-space: nowrap; }}
.rb-now .rb-corner-top strong {{ font-weight: 700; color: #FFFFFF; }}
.rb-now .rb-corner-as {{ display: block; color: rgba(255, 255, 255, .88); white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }}
.rb-now .rb-badge {{ color: #FFFFFF; background: transparent; border-color: rgba(255, 255, 255, .8); font-size: 11.5px;
  padding: 0 7px 0 5px; }}
.rb-now .rb-badge [data-testid="stIconMaterial"], .rb-now .rb-badge .rb-ms {{ color: #FFFFFF; }}
@media (max-width: {CORNER_MIN_PX - 1}px) {{ .rb-now .rb-date, .rb-now .rb-place {{ display: none; }} }}
@media (max-width: {CORNER_MIN_PX - 1}px) {{ .rb-now .rb-meta-slot {{ display: none; }} }}
@media (max-width: {access.PHONE_MAX_PX}px) {{ .rb-now {{ display: none; }} }}
@media (max-width: 767px) {{
  /* A phone: the menu is a sheet over the page (its width is in _frame_css), and the page behind it dims. */
  [data-testid="stSidebar"][data-collapsed="false"] {{ box-shadow: 0 0 0 100vmax rgba(0, 20, 40, .32),
    10px 0 30px rgba(0, 0, 0, .18); }}
  .rb-lockup {{ gap: .55rem; }}
}}
/* NAC's logo stays on every phone: a narrow one makes both logos and the word smaller (the word is sized from
   --rb-logo), never leaves NAC's out. Everything ends clear of Streamlit's menu at the bar's right end (about 60px
   from the edge): 380px and 360px phones, and a 320px one with the second step. html:root, so these win over the
   phone's size in the frame's own block (_frame_css), whichever block the browser draws first. */
@media (max-width: {LOCKUP_NARROW[0][0]}px) {{
  html:root {{ --rb-logo: {LOCKUP_NARROW[0][1]}px; }}
  #rb-brand {{ gap: .4rem; padding-left: .35rem; }}
  .rb-lockup {{ gap: .45rem; }}
  .rb-lockup .rb-mark {{ height: {LOCKUP_NARROW[0][2]}px; width: {LOCKUP_NARROW[0][2] * brand.ART_RATIO:.1f}px; }} }}
@media (max-width: {LOCKUP_NARROW[1][0]}px) {{
  html:root {{ --rb-logo: {LOCKUP_NARROW[1][1]}px; }}
  .rb-lockup {{ gap: .35rem; }}
  .rb-lockup .rb-mark {{ height: {LOCKUP_NARROW[1][2]}px; width: {LOCKUP_NARROW[1][2] * brand.ART_RATIO:.1f}px; }} }}
@media (prefers-reduced-motion: reduce) {{ [data-testid="stSidebar"], [data-testid="stSidebarUserContent"],
  [data-testid="stSidebar"] ~ div, html.rb-ready [data-testid="stSidebar"],
  html.rb-ready [data-testid="stSidebarUserContent"], html.rb-ready [data-testid="stSidebar"] ~ div {{
  transition: none !important; }} }}
@media (prefers-reduced-motion: reduce) {{ *, *::before, *::after {{ animation: none !important;
  transition: none !important; scroll-behavior: auto !important; }} }}
a:focus-visible, button:focus-visible, [role="button"]:focus-visible, input:focus-visible,
[tabindex]:focus-visible {{ outline: 3px solid var(--rb-link) !important; outline-offset: 2px !important; }}
.rb-header {{ display:flex; align-items:center; gap:1.25rem; padding:.1rem 0 .55rem 0;
  border-bottom: 1px solid var(--rb-border); margin-bottom: .75rem; flex-wrap: wrap; }}
.rb-wordmark {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.25rem;
  text-transform: uppercase; letter-spacing:.06em; line-height:1.1; }}
.rb-app {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.15rem; margin:0; }}
.rb-sub {{ color:var(--rb-muted); font-size:.88rem; }}
.rb-asof {{ margin-left:auto; text-align:right; color:var(--rb-ink); font-size:.88rem; }}
.rb-banner {{ background:var(--rb-surface); border-left:6px solid var(--rb-heading); color:var(--rb-ink);
  padding:.55rem .9rem; border-radius:6px; margin-bottom:.8rem; }}
.rb-chip {{ display:inline-block; padding:.05rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  margin-right:.3rem; white-space:normal; max-width:100%; }}
{dept_rules}
{cal_rules}
/* A calendar's chip: a pill on one line; where its box is too narrow for the name it wraps between words
   (its corners then round off at about 10px, since the radius is set in em, not as a pill's 999px), with the
   dot on the first line. */
.rb-cal {{ display:inline-flex; align-items:flex-start; gap:.3rem; padding:.02rem .45rem .02rem .35rem;
  border-radius:.85em; font-size:.78rem; font-weight:700; margin-right:.35rem; white-space:normal;
  line-height:1.3; max-width:100%; overflow-wrap:normal; word-break:normal;
  background: var(--fill); color: var(--text); border:1px solid var(--bar); }}
.rb-dot {{ width:.62rem; height:.62rem; border-radius:50%; background: var(--bar); display:inline-block; flex:none; }}
.rb-cal > .rb-dot {{ margin-top:calc(.65em - .31rem); }}
.rb-status {{ display:inline-block; padding:.02rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  border:2px solid var(--rb-heading); color:var(--rb-heading); background:var(--rb-chip_bg); margin-right:.3rem;
  white-space:normal; max-width:100%; }}
/* A hold or a request: striped, with a solid edge, as on the Calendar (dashed is a conflict's alone). */
.rb-status-hold, .rb-status-request {{ border-style:solid;
  background:repeating-linear-gradient(135deg, var(--rb-chip_bg) 0 4px, var(--rb-card) 4px 8px); }}
.rb-status-request .rb-ms {{ font-size:1em; vertical-align:-.15em; }}
.rb-status-draft, .rb-status-estimate {{ border-style:dotted; color:var(--rb-muted); border-color:var(--rb-muted); }}
.rb-status-cancelled {{ color:var(--rb-muted); border-color:var(--rb-muted); }}
.rb-line {{ padding:.15rem 0; line-height:1.55; }}
.rb-muted {{ color:var(--rb-muted); }}
.rb-alert {{ border-left:5px solid var(--st-conflict-border); padding:.15rem .7rem; margin:.25rem 0 .45rem 0; }}
/* No yellow anywhere (Dec 16): Streamlit's warning box becomes the page's card with a navy edge (orange means
   "needs people" only). */
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{ background:var(--rb-card) !important;
  border:1px solid var(--rb-border); border-left:5px solid var(--rb-heading) !important; }}
[data-testid="stAlertContentWarning"], [data-testid="stAlertContentWarning"] p {{ color:var(--rb-ink) !important; }}
.rb-check {{ border-left:5px dashed var(--rb-muted); padding:.15rem .7rem; margin:.25rem 0 .45rem 0; }}
.rb-footer {{ margin-top:2.5rem; padding-top:.6rem; border-top:1px solid var(--rb-border); color:var(--rb-muted);
  font-size:.85rem; text-align:center; }}
.rb-stats {{ display:flex; flex-wrap:wrap; gap:.5rem; margin:.1rem 0 .6rem 0; }}
.rb-stat {{ display:inline-flex; align-items:baseline; gap:.35rem; padding:.25rem .7rem; border-radius:999px;
  background:var(--rb-surface); color:var(--rb-ink); font-size:.86rem; border:1px solid var(--rb-border); }}
.rb-stat b {{ font-size:1rem; color:var(--rb-heading); }}
.rb-stat.rb-stat-alert {{ border:2px solid var(--rb-accent); }}
/* A count to check that isn't people short (two copies that differ, rooms the plan needs): a check's dashed edge, as
   .rb-check, never orange, which means "needs people" only. */
.rb-stat.rb-stat-check {{ border:2px dashed var(--rb-muted); }}
.rb-shortlist {{ margin:.1rem 0 .9rem 0; padding-left:1.2rem; }}
.rb-shortlist li {{ margin:.15rem 0; border-left:4px solid var(--rb-accent); padding-left:.5rem; list-style:none; }}
/* A board scrolls inside its frame (both ways), never the page: the frame holds what's read aloud (position), and
   is never taller than most of the window. */
.rb-board-wrap {{ position:relative; max-height:min(640px, 70vh); overflow:auto; border:1px solid var(--rb-border);
  border-radius:8px; }}
.rb-board {{ width:100%; border-collapse:separate; border-spacing:0; font-size:.92rem; }}
.rb-board thead th {{ text-align:left; font-weight:700; color:var(--rb-muted); padding:.45rem .55rem;
  border-bottom:2px solid var(--rb-border); position:sticky; top:0; background:var(--rb-card); z-index:2;
  font-size:.8rem; text-transform:uppercase; letter-spacing:.05em; }}
.rb-board td, .rb-board tbody th {{ padding:.35rem .55rem; border-bottom:1px solid var(--rb-border); vertical-align:top;
  color:var(--rb-ink); text-align:left; }}
.rb-board .rb-name {{ font-weight:700; white-space:nowrap; position:sticky; left:0; background:var(--rb-card);
  z-index:1; }}
/* A day in two halves (Ski & Snowboard's Day): AM and PM share the room evenly, so a long note in one half
   doesn't squeeze the other into three-line cells. The names keep what they need. */
.rb-halves .rb-board thead th:not(:first-child) {{ width:36%; }}
/* The Equestrian Day sheet's times may wrap after their dash ("10:00 AM–" / "10:50 AM", never inside a time), so
   in a narrow frame the lesson, the people and the horses keep the room. */
.rb-daysheet .rb-board .rb-name {{ white-space:normal; }}
/* A row lights up under the pointer only when something in it opens (a booking's button, a link): a row of counts or
   names that opens nothing stays as it is, so the highlight never promises a click that goes nowhere. */
.rb-board tbody tr:has(button, [data-rb-open], a):hover td,
.rb-board tbody tr:has(button, [data-rb-open], a):hover .rb-name {{ background: var(--rb-surface); }}
.rb-board tr.rb-section td {{ background:var(--rb-surface); color:var(--rb-muted); font-size:.75rem; font-weight:700;
  text-transform:uppercase; letter-spacing:.08em; padding:.35rem .55rem; }}
.rb-board tr.rb-total td, .rb-board tr.rb-total .rb-name {{ border-top:2px solid var(--rb-border);
  background:var(--rb-surface); }}
.rb-kv {{ display:grid; grid-template-columns: 8rem 1fr; gap:.4rem 1rem; margin:.5rem 0 .9rem 0; }}
.rb-kv dt {{ color:var(--rb-muted); font-weight:700; font-size:.78rem; text-transform:uppercase; letter-spacing:.05em;
  padding-top:.15rem; }}
.rb-kv dd {{ margin:0; color:var(--rb-ink); line-height:1.5; }}
.rb-fix {{ display:block; color:var(--rb-muted); margin-top:.15rem; }}
.rb-key {{ list-style:none; padding-left:0; margin:.2rem 0; }} .rb-key li {{ margin:.25rem 0; }}
.rb-ok {{ border-left:5px solid {C.GREEN}; padding:.25rem .7rem; margin:.1rem 0 .6rem 0; color:var(--rb-ink); }}
.rb-srcs {{ margin:.2rem 0 .6rem 0; padding-left:1.2rem; color:var(--rb-ink); }}
.rb-plans {{ border-left:4px dotted var(--rb-heading); padding:.3rem .8rem; margin:.2rem 0 .7rem 0;
  color:var(--rb-ink); }}
.rb-plans ul {{ margin:.2rem 0 0 0; padding-left:1.1rem; }}
.rb-plans li {{ margin:.15rem 0; }}
.rb-plans .rb-status {{ margin-right:.4rem; }}
/* Planned in Roundup with Undo beside each line (plan_block): the heading and its lines are one box, and its own
   left edge is the one dotted edge down all of them, unbroken between the lines and beside each Undo. */
[class*="st-key-rb_planlist_"] {{ border-left:4px dotted var(--rb-heading); padding:.3rem 0 .3rem .8rem;
  margin:.2rem 0 .3rem 0; gap:.35rem; }}
.rb-plans.rb-plan-head, .rb-plans.rb-plan-line {{ border-left:0; margin:0; padding:0; }}
.rb-plans.rb-plan-line {{ padding:.1rem 0; }}
/* Their lines end in a div, not a paragraph: without Streamlit's 1rem pull-up (below), each keeps its own height, so
   the last line ends inside the dotted edge and a line never rides up on the one before it. */
[class*="st-key-rb_planlist_"] [data-testid="stMarkdownContainer"]:has(> .rb-plans) {{ margin-bottom:0 !important; }}
/* Assignments → Your changes: a change a line, its time first, its words a button that opens the booking, what it
   changed last; the parts wrap between them, and the words between theirs. */
.rb-yc {{ display:flex; flex-wrap:wrap; align-items:baseline; gap:.1rem .6rem; padding:.3rem 0;
  border-bottom:1px solid var(--rb-border); color:var(--rb-ink); line-height:1.45; }}
.rb-yc-when {{ color:var(--rb-muted); font-size:.85rem; white-space:nowrap; }}
.rb-yc-what {{ flex:1 1 14rem; }}
button.rb-who.rb-yc-what {{ font-weight:400; }}
.rb-yc-kind {{ color:var(--rb-muted); font-size:.8rem; }}
/* A line with Undo beside it (ui.decision_row): the rule is the whole row's, under its words and its Undo alike. */
.st-key-yc_list [data-testid="stHorizontalBlock"]:has(.rb-yc) {{ border-bottom:1px solid var(--rb-border); }}
.st-key-yc_list [data-testid="stHorizontalBlock"] .rb-yc {{ border-bottom:0; }}
/* Its words keep their own height there (no 1rem pull-up), so their last line ends above the row's rule. */
.st-key-yc_list [data-testid="stHorizontalBlock"] [data-testid="stMarkdownContainer"]:has(> .rb-yc) {{
  margin-bottom:0 !important; }}
/* Something to act on: a conflict's color (a conflict, something that couldn't be done); a check is dashed grey,
   and only what still needs people (rb-attn-needs) is orange. */
.rb-attn {{ border-left:5px solid var(--st-conflict-border); background:var(--rb-card); padding:.4rem .8rem;
  margin:.1rem 0 .3rem 0; border-radius:0 6px 6px 0; color:var(--rb-ink); line-height:1.45; }}
.rb-attn.rb-attn-check {{ border-left-style:dashed; border-left-color:var(--rb-muted); }}
.rb-attn.rb-attn-needs {{ border-left-color:var(--rb-accent); }}
.rb-attn .rb-kind {{ font-weight:700; }}
.rb-cell {{ display:block; border-left:4px solid var(--bar); background:var(--fill); color:var(--text);
  border-radius:6px; padding:.2rem .45rem; margin:.05rem 0; line-height:1.3; }}
.rb-cell small {{ display:block; opacity:.85; font-size:.78rem; }}
.rb-cell.rb-off {{ border-left:4px solid var(--rb-muted); background:transparent; color:var(--rb-muted);
  font-style: italic; }}
.rb-cell.rb-open {{ border-left:4px dotted var(--rb-border); background:transparent; color:var(--rb-muted); }}
.rb-cell.rb-cancelled {{ text-decoration: line-through; opacity:.75; }}
.rb-cell.rb-unstaffed {{ border-left:4px solid var(--rb-accent); }}
.rb-cell.rb-clash {{ border-left:4px solid var(--st-conflict-border); outline:2px dashed var(--st-conflict-border);
  outline-offset:1px; }}
.rb-cell.rb-st-no_instructor {{ background:var(--st-no_instructor-fill) !important; color:var(--st-no_instructor-text) !important;
  border:2px solid var(--st-no_instructor-border) !important; border-left-width:6px !important; font-weight:600; }}
.rb-cell.rb-st-needs {{ background:var(--st-needs-fill) !important; color:var(--st-needs-text) !important;
  border:2px solid var(--st-needs-border) !important; border-left-width:6px !important; }}
.rb-cell.rb-st-ready {{ box-shadow: inset 0 0 0 1px var(--st-ready-border); }}
.rb-cell.rb-st-unknown {{ box-shadow: inset 0 0 0 1px var(--st-unknown-border); }}
.rb-cell.rb-conflict {{ outline:2px dashed var(--st-conflict-border); outline-offset:1px; }}
.rb-cell.rb-sync {{ border-left:4px solid var(--rb-muted); background:transparent; color:var(--rb-ink);
  font-weight:700; }}
.rb-cell.rb-sync small {{ font-weight:400; opacity:1; color:var(--rb-muted); }}
.rb-cell.rb-sync.rb-sync-ok {{ border-left-color:{C.GREEN}; }}
.rb-cell.rb-sync.rb-sync-alert {{ border-left-color:var(--st-conflict-border); }}
.rb-cell.rb-sync.rb-sync-alert small {{ color:var(--rb-ink); font-weight:700; }}
.rb-cell.rb-sync.rb-st-no_instructor small, .rb-cell.rb-sync.rb-st-needs small {{ color:inherit; }}
.rb-board tr.rb-summary td, .rb-board tr.rb-summary .rb-name {{ background:var(--rb-surface);
  border-bottom:2px solid var(--rb-border); }}
.rb-legend {{ display:flex; flex-wrap:wrap; gap:.35rem .2rem; align-items:center; font-size:.82rem; }}
.rb-calgroup {{ font-size:.72rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em;
  color:var(--rb-muted); margin:.6rem 0 .1rem 0; }}
.rb-calhead {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; font-size:1rem; color:var(--rb-heading);
  margin:.1rem 0 .2rem 0; }}
/* The day as a list (day_list), on today: where now is, a navy rule with the time ("Now, 10:43 AM"). */
.rb-list-now {{ display:flex; align-items:center; gap:.5rem; margin:.15rem 0 .35rem 0; color:var(--rb-heading);
  font-weight:700; font-size:.84rem; }}
.rb-list-now::after {{ content:""; flex:1 1 auto; border-top:2px solid var(--rb-heading); }}
.rb-list-now span {{ white-space:nowrap; }}
.rb-allday-row {{ display:flex; flex-wrap:wrap; align-items:center; gap:.3rem; margin:.1rem 0 .5rem 0; }}
.rb-allday-label {{ font-size:.75rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em;
  color:var(--rb-muted); margin-right:.3rem; }}
.rb-allday-line {{ color:var(--rb-muted); font-size:.88rem; line-height:1.4; }}
.rb-allday-line .rb-allday-label {{ text-transform:none; letter-spacing:0; font-size:.88rem; margin-right:.1rem; }}
.rb-allday {{ display:inline-block; border-left:4px solid var(--bar); background:var(--fill); color:var(--text);
  border-radius:6px; padding:.12rem .55rem; font-size:.84rem; line-height:1.35; max-width:100%; }}
.rb-agenda-day {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.05rem;
  border-bottom:1px solid var(--rb-border); padding:.6rem 0 .2rem 0; margin-bottom:.2rem; }}
.rb-agenda-day.rb-is-today {{ border-bottom:3px solid var(--rb-heading); }}
/* "My calendars": the whole row is the target (not just the small box), and a calendar that is on is
   filled with its color and ticked. */
[class*="st-key-calon_"] {{ width:100% !important; margin-bottom:-.8rem; }}
[class*="st-key-calon_"] [data-testid="stCheckbox"], [class*="st-key-calon_"] label {{ width:100%; }}
[class*="st-key-calon_"] label {{ display:flex !important; align-items:center; gap:.6rem; min-height:2.5rem;
  padding:.3rem .55rem; border-radius:8px; border:1px solid transparent; cursor:pointer; }}
[class*="st-key-calon_"] label:hover {{ background:var(--rb-surface); border-color:var(--rb-border); }}
[class*="st-key-calon_"] label:has(input:checked) {{ background:var(--fill); border-color:var(--bar); }}
[class*="st-key-calon_"] label:has(input:checked) p {{ color:var(--text) !important; font-weight:700; }}
[class*="st-key-calon_"] label:has(input:focus-visible) {{ outline:3px solid var(--rb-link); outline-offset:1px; }}
[class*="st-key-calon_"] label > span + div {{ border-width:2px !important; width:1.3rem !important;
  height:1.3rem !important; flex:none; }}
[class*="st-key-calon_"] label:has(input:checked) > span + div svg {{ stroke: var(--rb-card) !important;
  color: var(--rb-card) !important; }}
[class*="st-key-calon_"] label p {{ font-size:.92rem; }}
/* The master rows ("All calendars", then one per group) turn a whole group on or off. They are as large
   as a calendar row, in the heading color, and the calendars under a group sit a little indented. */
[class*="st-key-calgrp_"], .st-key-calall {{ width:100% !important; margin:.45rem 0 -.8rem 0; }}
[class*="st-key-calgrp_"] [data-testid="stCheckbox"], .st-key-calall [data-testid="stCheckbox"],
[class*="st-key-calgrp_"] label, .st-key-calall label {{ width:100%; }}
[class*="st-key-calgrp_"] label, .st-key-calall label {{ display:flex !important; align-items:center; gap:.6rem;
  min-height:2.5rem; padding:.3rem .55rem; border-radius:8px; border:1px solid transparent;
  border-bottom:1px solid var(--rb-border); cursor:pointer; }}
[class*="st-key-calgrp_"] label:hover, .st-key-calall label:hover {{ background:var(--rb-surface);
  border-color:var(--rb-border); }}
[class*="st-key-calgrp_"] label:has(input:focus-visible), .st-key-calall label:has(input:focus-visible) {{
  outline:3px solid var(--rb-link); outline-offset:1px; }}
[class*="st-key-calgrp_"] label > span + div, .st-key-calall label > span + div {{ position:relative;
  border:2px solid var(--rb-heading) !important; width:1.3rem !important; height:1.3rem !important; flex:none; }}
[class*="st-key-calgrp_"] label:has(input:checked) > span + div,
.st-key-calall label:has(input:checked) > span + div {{ background-color:var(--rb-heading) !important; }}
[class*="st-key-calgrp_"] label:has(input:checked) > span + div svg,
.st-key-calall label:has(input:checked) > span + div svg {{ stroke:var(--rb-card) !important;
  color:var(--rb-card) !important; }}
[class*="st-key-calgrp_"] label p, .st-key-calall label p {{ font-size:.92rem; font-weight:700;
  color:var(--rb-heading); }}
[class*="st-key-calon_"] {{ margin-left:.6rem; width:calc(100% - .6rem) !important; }}
/* Program schedules: the list of programs down the side, one large button each. */
[class*="st-key-prognav_"] {{ margin-bottom:-.8rem; }}
[class*="st-key-prognav_"] button {{ justify-content:flex-start !important; text-align:left; min-height:2.5rem;
  padding:.3rem .6rem !important; background:transparent !important; color:var(--rb-ink) !important;
  border:1px solid transparent !important; border-left:5px solid var(--bar) !important; border-radius:8px !important;
  font-family:{C.BODY_FONT_STACK} !important; font-weight:400 !important; letter-spacing:0 !important; }}
[class*="st-key-prognav_"] button:hover {{ background:var(--rb-surface) !important;
  border-color:var(--rb-border) !important; border-left-color:var(--bar) !important; }}
[class*="st-key-prognav_"] button > div, [class*="st-key-evb-"] button > div,
[class*="st-key-prognav_"] button > div > span {{ justify-content:flex-start !important; }}
[class*="st-key-prognav_"] button p {{ font-size:.92rem; white-space:normal; text-align:left; word-break:normal;
  overflow-wrap:normal; }}
/* The side lists (programs, "My calendars") keep a readable width; the schedule takes the rest.
   Not the calendar list's own columns in a wide fold-out (.st-key-calgrid): those share the width. */
[data-testid="stColumn"]:has([class*="st-key-prognav_"]),
[data-testid="stColumn"]:not(.st-key-calgrid *):has([class*="st-key-calon_"]) {{
  flex:0 0 14rem !important; width:14rem !important; min-width:14rem !important; }}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-prognav_"]) >
  [data-testid="stColumn"]:last-child,
[data-testid="stHorizontalBlock"]:not(.st-key-calgrid *):has(> [data-testid="stColumn"] [class*="st-key-calon_"]) >
  [data-testid="stColumn"]:last-child {{ flex:1 1 0 !important; min-width:0 !important; }}
/* Bookings on the HTML boards are buttons that open the Details pop-up. */
button.rb-cell {{ width:100%; text-align:left; font:inherit; line-height:1.3; cursor:pointer; border-top:0;
  border-right:0; border-bottom:0; min-height:2.25rem; }}
button.rb-cell:hover {{ box-shadow: inset 0 0 0 1px var(--bar); text-decoration: underline; }}
.rb-board button.rb-cell:focus-visible {{ outline-offset:-3px !important; }}
/* Home's Who's working: a list that grows with its rows (never a frame of its own to scroll), each name a button
   that opens the person's day, and the whole row reacts to a click. */
.rb-board-wrap.rb-working, .rb-board-wrap.rb-free {{ max-height:none; }}
.rb-working tbody tr[data-rb-open] {{ cursor:pointer; }}
button.rb-who {{ background:none; border:0; margin:0; padding:.1rem 0; font:inherit; font-weight:700; text-align:left;
  color:var(--rb-link); text-decoration:underline; text-underline-offset:.15em; cursor:pointer; line-height:1.4; }}
button.rb-who:hover {{ text-decoration-thickness:2px; }}
[class*="st-key-rb_board_clicks"] {{ display:none !important; }}
[class*="st-key-evb-"] {{ margin-bottom:-.55rem; }}
[class*="st-key-evb-"] button {{ justify-content:flex-start !important; text-align:left; padding:.3rem .5rem !important;
  min-height:0 !important; border-radius:6px !important; font-family:{C.BODY_FONT_STACK} !important;
  font-weight:400 !important; letter-spacing:0 !important; }}
[class*="st-key-evb-"] button p {{ font-size:.8rem !important; line-height:1.3; white-space:normal; text-align:left; }}
[class*="st-key-evb-"] button:hover {{ filter: brightness(.97); }}
/* On hold or requested: striped, with a solid edge (dashed is a conflict's alone); a draft or an estimate dotted. */
[class*="st-key-evb-"][class*="-p-"] button {{ border-style:solid !important; background-image:
  repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.14) 6px 12px) !important; }}
[class*="st-key-evb-"][class*="-d-"] button {{ border-style:dotted !important; }}
[class*="st-key-evb-"][class*="-x-"] button p {{ text-decoration: line-through; opacity:.75; }}
/* Readiness (roundup/readiness.py; colors in roundup/theme.py). Red and orange take the whole card;
   ready and unknown stay quiet on the page's card color and keep the calendar's bar on the left. */
[class*="st-key-evb-"][class*="-sr-"] button, [class*="st-key-evb-"][class*="-srk-"] button {{
  background:var(--st-no_instructor-fill) !important; color:var(--st-no_instructor-text) !important;
  border:2px solid var(--st-no_instructor-border) !important;
  border-left:6px solid var(--st-no_instructor-border) !important; }}
[class*="st-key-evb-"][class*="-sr-"] button p, [class*="st-key-evb-"][class*="-srk-"] button p {{ font-weight:600; }}
[class*="st-key-evb-"][class*="-so-"] button, [class*="st-key-evb-"][class*="-sok-"] button {{
  background:var(--st-needs-fill) !important; color:var(--st-needs-text) !important;
  border:2px solid var(--st-needs-border) !important; border-left:6px solid var(--st-needs-border) !important; }}
[class*="st-key-evb-"][class*="-sg-"] button, [class*="st-key-evb-"][class*="-sgk-"] button {{
  background:var(--rb-card) !important; color:var(--rb-ink) !important;
  border-top:1px solid var(--st-ready-border) !important; border-right:1px solid var(--st-ready-border) !important;
  border-bottom:1px solid var(--st-ready-border) !important; }}
[class*="st-key-evb-"][class*="-su-"] button, [class*="st-key-evb-"][class*="-suk-"] button {{
  background:var(--rb-card) !important; color:var(--rb-ink) !important;
  border-top:1px solid var(--st-unknown-border) !important; border-right:1px solid var(--st-unknown-border) !important;
  border-bottom:1px solid var(--st-unknown-border) !important; }}
[class*="st-key-evb-"][class*="-sx-"] button {{ background:var(--st-cancelled-fill) !important;
  color:var(--st-cancelled-text) !important; border-color:var(--st-cancelled-border) !important; }}
[class*="st-key-evb-"][class*="-srk-"] button, [class*="st-key-evb-"][class*="-sok-"] button,
[class*="st-key-evb-"][class*="-sgk-"] button, [class*="st-key-evb-"][class*="-suk-"] button,
[class*="st-key-evb-"][class*="-snk-"] button, [class*="st-key-evb-"][class*="-sxk-"] button {{
  outline:2px dashed var(--st-conflict-border); outline-offset:1px; }}
.rb-st {{ display:inline-flex; align-items:center; gap:.25rem; border-radius:.9em; padding:.05rem .5rem;
  font-size:.78rem; font-weight:700; line-height:1.4; white-space:normal; max-width:100%;
  border:1.5px solid transparent; }}
.rb-st-no_instructor {{ background:var(--st-no_instructor-fill); color:var(--st-no_instructor-text);
  border-color:var(--st-no_instructor-border); }}
.rb-st-needs {{ background:var(--st-needs-fill); color:var(--st-needs-text); border-color:var(--st-needs-border); }}
.rb-st-ready {{ background:transparent; color:var(--st-ready-mark); border-color:var(--st-ready-border);
  font-weight:600; }}
.rb-st-unknown {{ background:transparent; color:var(--rb-muted); border:1.5px solid var(--st-unknown-border); font-weight:600; }}
.rb-st-cancelled {{ background:var(--st-cancelled-fill); color:var(--st-cancelled-text);
  border-color:var(--st-cancelled-border); }}
.rb-st-conflict {{ background:var(--st-conflict-fill); color:var(--st-conflict-text);
  border-color:var(--st-conflict-border); border-style:dashed; }}
/* "What needs fixing" in Details: a box with its status's edge (not .rb-fix, the plain "Suggested fix" line). */
.rb-fixbox {{ border:1px solid var(--rb-border); border-left:6px solid var(--st-unknown-border); border-radius:8px;
  padding:.5rem .75rem; margin:.4rem 0 .6rem; display:flex; flex-direction:column; gap:.25rem; }}
.rb-fixbox.rb-fixbox-no_instructor {{ border-left-color:var(--st-no_instructor-border); }}
.rb-fixbox.rb-fixbox-needs {{ border-left-color:var(--st-needs-border); }}
.rb-fixbox.rb-fixbox-ready {{ border-left-color:var(--st-ready-border); }}
.rb-fixbox-head {{ display:flex; flex-wrap:wrap; gap:.4rem; align-items:center; }}
.rb-dayhead {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-muted); text-transform:uppercase;
  font-size:.8rem; letter-spacing:.05em; border-bottom:2px solid var(--rb-border); padding:.2rem 0 .25rem 0;
  margin-bottom:.4rem; display:flex; gap:.35rem; align-items:baseline; }}
.rb-dayhead b {{ color:var(--rb-heading); font-size:1.05rem; }}
.rb-dayhead .rb-muted {{ margin-left:auto; font-size:.75rem; }}
.rb-dayhead.rb-is-today {{ border-bottom:3px solid var(--rb-heading); }}
.rb-empty {{ font-size:.8rem; padding:.2rem 0; }}
.rb-pagehint {{ color:var(--rb-muted); margin:0 0 .35rem 0; }}
.st-key-home_links [data-testid="stPageLink"] p {{ white-space:normal; }}
/* A pop-up's links ("Offer this shift to volunteers") wrap on a phone and at large text, never cut off. */
[data-testid="stDialog"] [data-testid="stPageLink"] p {{ white-space:normal; }}
/* A select box's choices wrap between words, never cut off ("Emery Pinyon · Best fit · At work and free · …"):
   each grows to its words. Only a plain list: one of more than 25 choices is drawn a screen at a time, each row a
   fixed 40px placed by the list itself, so its rows (not the listbox's own children) keep Streamlit's one line. */
[data-testid="stSelectboxVirtualDropdown"] [role="listbox"] > [role="option"],
[data-testid="stSelectboxVirtualDropdown"] [role="listbox"] > [role="option"] * {{ white-space:normal !important;
  height:auto !important; overflow:visible !important; text-overflow:clip !important; }}
[data-testid="stSelectboxVirtualDropdown"] [role="listbox"] > [role="option"] {{ min-height:40px; }}
/* A pop-up opens below the top bar, never over its logo: Streamlit leaves only 48px above it, and the bar
   (--rb-bar) is taller. Its backdrop still covers the whole window, the bar too. */
[data-testid="stDialog"] {{ padding-top:var(--rb-bar, 68px) !important; }}
.rb-skip {{ position:fixed; left:-9999px; top:.6rem; z-index:1000001; }}
.rb-skip:focus {{ left:.75rem; background:var(--rb-card); color:var(--rb-link); padding:.6rem 1rem;
  border:3px solid var(--rb-link); border-radius:8px; font-weight:700; text-decoration:underline; }}
.rb-h3 {{ font-size:1.02rem !important; margin:.8rem 0 .25rem 0 !important; padding:0 !important; }}
/* Every button bar and small text button is at least 36px tall by default (44px with "Bigger buttons and
   links", and on touch screens). */
[data-testid^="stBaseButton-pills"], [data-testid^="stBaseButton-segmented_control"],
[data-testid="stBaseButton-tertiary"] {{ min-height:2.25rem !important; }}
[data-testid="stBaseButton-tertiary"] {{ padding:.25rem .6rem !important; }}
/* Words are never cut off with "…" or hidden in a sideways scroll: a number's label and a button bar wrap onto
   another line in a narrow window or with large text. */
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * {{ white-space:normal !important;
  overflow:visible !important; text-overflow:clip !important; }}
[data-testid="stButtonGroup"] > div {{ flex-wrap:wrap !important; row-gap:.35rem; overflow:visible !important; }}
/* A segmented control (one choice, or a few) is one rounded track with its options inside it, the chosen one a card
   on it. Where they don't all fit one row (a phone, large text) they wrap inside the same track, which grows a row:
   never a bar torn in two, with an open edge and an option alone in a box of its own. */
[data-testid="stButtonGroup"] > div:has(> button[data-variant="segmented_control"]) {{ width:fit-content;
  max-width:100%; gap:2px !important; padding:2px; border:1px solid var(--rb-border); border-radius:10px;
  background:var(--rb-surface); }}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"] {{ border:1px solid transparent !important;
  border-radius:8px !important; margin:0 !important; background:transparent !important; color:var(--rb-ink) !important;
  flex:1 1 auto; }}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:hover {{ background:var(--rb-card) !important; }}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:is([aria-checked="true"], [aria-pressed="true"]) {{
  background:var(--rb-card) !important; border-color:var(--rb-heading) !important; color:var(--rb-heading) !important;
  box-shadow:0 1px 2px rgba(0, 0, 0, .12); }}
/* A toolbar's title (the day or week shown), with Help beside it (help.title_row): the h1 only, never the Help
   button's label. Streamlit pulls a text block up 1rem under its last line; here the block is just its words,
   so the row centres the words on the buttons beside them (Today, the arrows, Help), and on a phone, where the
   title has a line of its own above Today and the arrows, they never sit on its words. */
.st-key-cal_title h1, .st-key-home_title h1, .st-key-prog_title h1, .st-key-needs_title h1,
.st-key-prog_term_title h1 {{ font-family:{C.HEADING_FONT_STACK};
  font-weight:700; font-size:1.3rem !important; color:var(--rb-heading); margin:0 !important;
  padding:0 !important; line-height:1.3 !important; letter-spacing:.01em; }}
.st-key-cal_title [data-testid="stMarkdownContainer"]:has(h1), .st-key-home_title [data-testid="stMarkdownContainer"]:has(h1),
.st-key-prog_title [data-testid="stMarkdownContainer"]:has(h1), .st-key-prog_term_title [data-testid="stMarkdownContainer"]:has(h1),
.st-key-needs_title [data-testid="stMarkdownContainer"]:has(h1) {{ margin-bottom:0 !important; }}
/* The title and Help keep their full width while a row of their own has room for them: the row wraps (the date
   box moves down) first. Only a title too long for that (extra-large text in a narrow window) wraps, between
   words. */
[data-testid="stLayoutWrapper"]:has(> .st-key-home_title), [data-testid="stLayoutWrapper"]:has(> .st-key-cal_title),
[data-testid="stLayoutWrapper"]:has(> .st-key-prog_title),
[data-testid="stLayoutWrapper"]:has(> .st-key-needs_title) {{ min-width: fit-content; }}
/* The Calendar's toolbar is one row on a computer, 1366 px wide with the menu open: Today, back, forward, the title
   with Help, the view (Download is at the end of the chips' row). Its gaps are half the usual and the view's options a
   little narrower. The title keeps its line while it is up to 21.5rem with Help (every week inside one month); a
   longer one (a week across two months, a long weekday) wraps between words beside the view first, and only where
   even that doesn't fit (a narrower window, larger text) does the view move to a row of its own. A phone keeps its
   own layout (access.RESPONSIVE_CSS). */
@media (min-width: {access.PHONE_MAX_PX + 1}px) {{
  .st-key-cal_toolbar, .st-key-cal_title {{ column-gap: .5rem !important; }}
  .st-key-cal_view_w button[data-variant="segmented_control"] {{ padding-left: .6rem !important;
    padding-right: .6rem !important; }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-cal_title) {{ min-width: min(100%, 21.5rem) !important; }}
}}
/* Any title with Help beside it (help.title, help.title_row) wraps between words, never inside one: it is never
   narrower than its longest word (Streamlit lets a heading break anywhere), and it always leaves Help its room. */
{access.TITLE_ROWS} > [data-testid="stElementContainer"]:has(h1) {{ min-width:auto !important;
  max-width:calc(100% - 7rem) !important; }}
{access.TITLE_ROWS} h1 {{ word-break:normal !important; overflow-wrap:break-word !important; }}
/* A title that takes two lines or more wraps where its lines come out most even ("Saturday," / "December 19, 2026",
   never "Saturday, December" / "19, 2026" or a day alone), and its words never part where help.title_words joins
   them (a year from its day, a "·" from the word before it). */
{access.TITLE_ROWS} h1 {{ text-wrap:balance; }}
/* A page's title row (help.title) measures its own width: where the title's longest word and Help's label don't
   both fit beside each other (large text in a narrow window, or with the side menu open), Help shows only its
   icon, as on a phone (a screen reader still hears "Help"); narrower still, the title's text gets smaller. */
{access.PAGE_TITLE_ROW} {{ container: rb-title / inline-size; }}
@container rb-title (max-width: 22rem) {{
  {access.PAGE_TITLE_ROW} [data-testid="stPopoverButton"] [data-testid="stMarkdownContainer"] {{ {access.SR_ONLY} }}
  {access.PAGE_TITLE_ROW} [data-testid="stPopoverButton"] div[aria-hidden="true"] {{ display:none !important; }}
  {access.PAGE_TITLE_ROW} > [data-testid="stElementContainer"]:has(h1) {{ max-width:calc(100% - 3.5rem) !important; }}
}}
@container rb-title (max-width: 18rem) {{ {access.PAGE_TITLE_ROW} h1 {{ font-size:1.6rem !important; }} }}
@container rb-title (max-width: 14.5rem) {{ {access.PAGE_TITLE_ROW} h1 {{ font-size:1.4rem !important; }} }}
.rb-h2 {{ font-size:1.2rem !important; margin:1.1rem 0 .35rem 0 !important; padding:0 !important; }}
.rb-board-wrap:focus-visible {{ outline: 3px solid var(--rb-link); outline-offset: 2px; }}
/* "Needs attention" under the header on every page: one line of counts for the day being looked at. */
.rb-strip {{ display:flex; flex-wrap:wrap; align-items:center; gap:.35rem .5rem; padding:.4rem .7rem;
  margin:-.35rem 0 .7rem 0; border-radius:8px; background:var(--rb-surface); border:1px solid var(--rb-border);
  border-left:6px solid var(--rb-heading); color:var(--rb-ink); font-size:.9rem; line-height:1.4; }}
.rb-strip.rb-strip-ok {{ border-left-color:{C.GREEN}; }}
.rb-strip .rb-strip-day {{ font-weight:700; color:var(--rb-heading); margin-right:.2rem; }}
.rb-strip .rb-strip-item {{ display:inline-flex; gap:.3rem; align-items:baseline; white-space:nowrap; }}
.rb-strip .rb-strip-item + .rb-strip-item::before {{ content:"·"; color:var(--rb-muted); margin-right:.2rem; }}
.rb-strip b {{ color:var(--rb-heading); }}
.st-key-rb_strip {{ padding:.3rem .6rem; margin:-.35rem 0 .5rem 0; border-radius:8px; background:var(--rb-surface);
  border:1px solid var(--rb-border); border-left:6px solid var(--rb-heading); }}
.st-key-rb_strip [data-testid="stMarkdownContainer"] p {{ margin:0; }}
.st-key-rb_strip button {{ min-height:2.25rem !important; padding:.15rem .7rem !important; border-radius:999px !important;
  font-weight:700 !important; }}
[class*="st-key-rb_strip_r_"] button {{ background:var(--st-no_instructor-fill) !important;
  color:var(--st-no_instructor-text) !important; border:2px solid var(--st-no_instructor-border) !important; }}
[class*="st-key-rb_strip_o_"] button {{ background:var(--st-needs-fill) !important; color:var(--st-needs-text) !important;
  border:2px solid var(--st-needs-border) !important; }}
.st-key-rb_strip_conflict button {{ background:var(--st-conflict-fill) !important; color:var(--st-conflict-text) !important;
  border:2px dashed var(--st-conflict-border) !important; }}
.st-key-rb_strip_links {{ margin:-.55rem 0 .55rem 0; }}
/* The Calendar page fills the window: the calendar's frame runs from where it starts to the bottom of the
   window (the page script measures --rb-cal-top), its time grid scrolls inside, and nothing below it
   makes the page scroll (the footer's box is gone too, not only its words: an empty box still took a gap below the
   calendar). Phones get the plain flowing list instead. */
@media (min-width: 768px) {{
  .st-key-cal_frame iframe {{ height: calc(100dvh - var(--rb-cal-top, 300px) - 14px) !important; min-height: 420px; }}
  body:has(.st-key-cal_frame) [data-testid="stElementContainer"]:has(.rb-footer) {{ display:none; }}
  body:has(.st-key-cal_frame) [data-testid="stMainBlockContainer"] {{ padding-bottom: 0 !important; }}
}}
/* ...and on a computer it starts high: the rows above it (the header line, the toolbar, the panel, the chips) sit
   half the usual gap apart, on this page only (its toolbar is the first thing it draws, so they are close from the
   start). Download ends the chips' row, at its right: chips that don't fit beside it wrap in their own box, and
   only a box narrower than 13rem sends Download to a line of its own (still at the right). A phone keeps its
   spacing. */
@media (min-width: {access.PHONE_MAX_PX + 1}px) {{
  body:has(.st-key-cal_toolbar) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"],
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-cal_frame) {{ row-gap: .5rem !important; }}
  .st-key-cal_legend > [data-testid="stLayoutWrapper"]:has(> .st-key-cal_chips_box) {{ min-width: min(100%, 13rem) !important; }}
  .st-key-cal_legend > [data-testid="stLayoutWrapper"]:has(> .st-key-cal_download) {{ margin-left: auto; }}
}}
.st-key-rb_strip_links [data-testid="stPageLink"] p {{ font-size:.86rem; }}
/* Each source's "as of" */
.rb-sources {{ list-style:none; margin:.2rem 0; padding:0; }}
/* The name and its time side by side; where both can't fit (a phone with extra-large text), the time goes on a
   line of its own under the name, at the right, instead of past the row's edge. */
.rb-sources li {{ display:flex; flex-wrap:wrap; gap:.15rem .6rem; justify-content:space-between; padding:.3rem 0;
  border-bottom:1px solid var(--rb-border); font-size:.88rem; }}
.rb-sources li span:first-child {{ flex:1 1 8rem; }}
.rb-sources li span:last-child {{ margin-left:auto; text-align:right; color:var(--rb-muted); }}
.rb-sources li.rb-stale span:last-child {{ color:var(--rb-ink); font-weight:700; }}
/* The time-block overlay on Home: every block of the day across, every calendar down. The calendars' column
   keeps 9.5rem (a fixed table takes its widths from the first row, the header) and each block keeps room for
   its longest word, so no word breaks in two and a calendar's name never sits over a lesson: when the blocks
   don't all fit, the grid scrolls sideways inside its frame, with the names and the corner pinned. The blocks
   share the frame's width in whole columns (--rb-col, from the frame's own width), so the frame never ends
   part-way through a lesson: the next block starts at its edge and scrolling stops on whole blocks. */
[data-testid="stMarkdownContainer"]:has(> .rb-overlay) {{ container:rb-ov / inline-size; }}
.rb-overlay {{ max-height:none; scroll-snap-type:x mandatory; scroll-padding-left:9.5rem; }}
.rb-overlay .rb-board {{ table-layout:fixed; min-width:calc(9.5rem + var(--rb-blocks, 6) * var(--rb-col, 7.5rem)); }}
.rb-overlay .rb-board thead th:not(:first-child) {{ scroll-snap-align:start; }}
{overlay_cols}
{overlay_fit}
.rb-overlay .rb-board thead th {{ white-space:normal; font-size:.72rem; }}
.rb-overlay .rb-board thead th:first-child {{ width:9.5rem; left:0; z-index:3; }}
.rb-overlay .rb-board th, .rb-overlay .rb-board td {{ overflow-wrap:normal; word-break:normal; }}
.rb-overlay .rb-board .rb-name {{ white-space:normal; }}
.rb-overlay .rb-board .rb-name .rb-cal {{ margin-right:0; }}
/* When the blocks don't all fit (the frame is narrower than the names and every block need), a line under the grid
   says so and moves it a block at a time: the later blocks were out of sight with nothing to say they were there. */
.rb-ov-nav {{ display:none; flex-wrap:wrap; align-items:center; justify-content:flex-end; gap:.35rem .5rem;
  margin:.45rem 0 0 0; color:var(--rb-muted); font-size:.86rem; line-height:1.35; }}
.rb-ov-nav > span {{ margin-right:auto; }}
.rb-ov-nav button {{ font:inherit; font-weight:700; color:var(--rb-link); background:var(--rb-card); cursor:pointer;
  border:1px solid var(--rb-border); border-radius:8px; padding:.3rem .75rem; min-height:2.25rem; white-space:nowrap; }}
.rb-ov-nav button:hover:not(:disabled) {{ border-color:var(--rb-link); }}
.rb-ov-nav button:disabled {{ color:var(--rb-muted); cursor:default; }}
{overlay_nav}
/* A phone shows every board as a card per row (RESPONSIVE_CSS): no grid width to keep there. */
@media (max-width: {access.PHONE_MAX_PX}px) {{ .rb-overlay .rb-board {{ min-width:0; table-layout:auto; }}
  .rb-ov-nav {{ display:none !important; }} }}
.rb-overlay .rb-cell {{ font-size:.82rem; }}
/* An orange edge, wider than a calendar's own, says a cell needs someone or something (in words too); a conflict
   has its dashed outline (.rb-cell.rb-conflict). */
.rb-cell.rb-needs {{ border-left:6px solid var(--rb-accent); }}
.rb-cell .rb-need-word {{ display:block; font-weight:700; font-size:.76rem; }}
/* Conflicts: the bottom line first (how many are yours to decide, what to fix first, the rest waiting on others),
   then a card per item that leads with what to do. Words and marks carry the meaning; borders use the page's own
   colors. */
/* Streamlit pulls each text block up by the 1rem gap under it, so these margins are the spacing seen. */
.st-key-rb_bluf {{ border:1px solid var(--rb-border); border-left:6px solid var(--rb-heading); border-radius:8px;
  background:var(--rb-surface); color:var(--rb-ink); padding:.6rem .95rem .65rem; margin:.1rem 0 .9rem 0; }}
.st-key-rb_bluf:has(.rb-bluf-ok) {{ border-left-color:{C.GREEN}; }}
.rb-bluf-line {{ font-weight:700; font-size:1.06rem; line-height:1.45; margin:0; }}
.st-key-rb_bluf h2.rb-h2 {{ font-size:1rem !important; margin:.55rem 0 .1rem 0 !important; padding:0 !important; }}
.rb-bluf-list {{ margin:0; padding-left:1.4rem; }}
.rb-bluf-list li {{ margin:.3rem 0; line-height:1.45; }}
.rb-bluf-list a {{ color:var(--rb-link); font-weight:700; text-decoration:underline; text-underline-offset:2px; }}
.rb-bluf-more {{ margin:.3rem 0 0 0; font-size:.88rem; }}
.rb-cc-title {{ margin:.1rem 0 .3rem 0 !important; padding:0 !important; }}
.rb-anchor {{ height:0; scroll-margin-top:calc(var(--rb-bar) + 1.25rem); }}
.rb-anchor:focus {{ outline:none; }}
/* The anchor's own block takes no room either: out of the card's flow, it doesn't spend the card's 1rem gap, so
   the title sits as far below the card's top edge as the card's sides are from its words. No width: out of the
   flow, a full-width block would reach past the page's edge from the card's left side. */
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] .rb-anchor) {{ position:absolute;
  width:0 !important; height:0; overflow:hidden; }}
.rb-cc-meta {{ display:flex; flex-wrap:wrap; gap:.15rem 1rem; color:var(--rb-muted); font-size:.9rem;
  margin:0 0 .45rem 0; }}
.rb-cc-meta b {{ color:var(--rb-ink); }}
.rb-way {{ border-left:4px solid var(--rb-border); padding:.1rem .75rem; margin:.15rem 0 .8rem 0;
  color:var(--rb-ink); line-height:1.45; }}
.rb-way.rb-way-best {{ border-left-color:{C.GREEN}; }}
.rb-way .rb-way-breaks {{ display:block; color:var(--rb-muted); font-weight:600; margin-top:.1rem; }}
.rb-standing {{ margin:.2rem 0 0 0; padding-left:1.2rem; }}
.rb-standing li {{ margin:.35rem 0; line-height:1.45; }}
/* A card's review buttons wrap their words on a phone with large text instead of cutting them off. */
[class*="st-key-ccact-"] button * {{ white-space:normal !important; overflow:visible !important;
  text-overflow:clip !important; }}
/* ---- One finished look on every page: a box grows to fit its words, words wrap only between them, and
   nothing sits on anything else. ---- */
/* Streamlit pulls every text block up by 1rem, to cancel a closing paragraph's margin. Roundup's own block
   HTML (a To do row, the lines of a box) ends in a div instead, so its last line was drawn over the card's
   bottom edge. These keep their own spacing. Not every text block: a heading's spacing and the zero-height
   anchors rely on the pull-up. */
[data-testid="stMarkdownContainer"]:has(> .rb-todo:last-child),
[class*="st-key-cc-"] > [data-testid="stElementContainer"]:last-child
  [data-testid="stMarkdownContainer"]:has(> div:last-child),
.st-key-rb_bluf > [data-testid="stElementContainer"]:last-child [data-testid="stMarkdownContainer"],
.st-key-home_more [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] >
  [data-testid="stElementContainer"]:last-child [data-testid="stMarkdownContainer"]:has(> div:last-child) {{
  margin-bottom:0 !important; }}
/* A row of numbers (st.metric in columns): where one label takes two lines, the numbers still share a line. */
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]) {{
  align-items:stretch !important; }}
[data-testid="stColumn"] > [data-testid="stVerticalBlock"] >
  [data-testid="stElementContainer"]:only-child:has(> [data-testid="stMetric"]) {{ display:flex !important;
  flex-direction:column; flex:1 1 auto; }}
[data-testid="stElementContainer"]:only-child > [data-testid="stMetric"],
[data-testid="stElementContainer"]:only-child > [data-testid="stMetric"] > div {{ display:flex; flex-direction:column;
  flex:1 1 auto; }}
[data-testid="stElementContainer"]:only-child > [data-testid="stMetric"] [data-testid="stMetricLabel"] {{
  flex:1 1 auto; align-items:start; align-content:start; }}
/* ---- Calm: a click runs the page once, and nothing flickers or jumps while it does. ---- */
/* (No grey-out while a page runs, and the thin line under the top bar instead of the running figure: in
   _frame_css, which never changes, so they hold while a new setting swaps these styles.) */
/* ---- Shared layout: tab bars, links and labels wrap; Home's rail and the boards fit the screen. ---- */
/* Every tab bar wraps onto more rows instead of hiding tabs past its edge (a phone, a tablet, large text). The
   chosen tab is underlined by a line of its own, so the mark stays under it on any row. */
[data-testid="stTabs"] [role="tablist"] {{ flex-wrap:wrap !important; height:auto !important; overflow:visible !important;
  row-gap:.1rem !important; }}
[data-testid="stTabs"] [role="tab"] {{ height:auto !important; min-height:2.5rem; max-width:100%;
  white-space:normal !important; }}
[data-testid="stTabs"] [role="tab"] p {{ white-space:normal !important; overflow-wrap:normal; word-break:normal; }}
[data-testid="stTabs"] [role="tab"] > div:empty {{ display:none !important; }}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ box-shadow:inset 0 -3px 0 var(--rb-link); }}
/* A page link's words wrap at spaces instead of being cut off. */
[data-testid="stPageLink"] a {{ max-width:100%; }}
[data-testid="stPageLink"] a > span:last-child, [data-testid="stPageLink"] a > span:last-child * {{
  white-space:normal !important; overflow:visible !important; text-overflow:clip !important; overflow-wrap:normal;
  word-break:normal; }}
/* So do the words on buttons, downloads, link buttons, pop-over buttons, checkboxes and toggles, and numbers:
   another line instead of "…", between words only. Streamlit's own break-word lets a squeezed column shrink a
   button below its longest word and split it ("Detail|s"); with word-break normal the column keeps room for
   that word, and a row of columns that no longer fits wraps instead. */
:is(.stButton button, .stDownloadButton button, .stFormSubmitButton button, [data-testid="stLinkButton"],
  [data-testid="stPopover"] button, [data-testid="stCheckbox"], [data-testid="stMetricValue"])
  :is(.stMarkdownEllipsis, .stMarkdownEllipsis p) {{ white-space:normal !important; overflow:visible !important;
  text-overflow:clip !important; word-break:normal !important; overflow-wrap:break-word !important; }}
/* A column that holds only a button, a download, a link button, a pop-over or a number keeps room for that longest
   word: Streamlit lets a column shrink to its share of the row ("Details" split in two beside a long line at 768),
   so its row wraps instead when the words don't fit. Phones stack the columns already. */
@media (min-width: {access.PHONE_MAX_PX + 1}px) {{
  [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"]:only-child >
    :is(.stButton, .stDownloadButton, .stFormSubmitButton, [data-testid="stLinkButton"], [data-testid="stPopover"],
    [data-testid="stMetric"])) {{ min-width:min-content; }} }}
/* Home's rail sits beside the schedule while it has room for its words (12rem), and under it otherwise; its
   names and values stack in a narrow rail. */
[data-testid="stLayoutWrapper"]:has(> [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] .rb-rail-head) {{
  container:rb-day / inline-size; }}
@container rb-day (max-width: 57rem) {{
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .rb-rail-head) {{ flex-wrap:wrap !important;
    row-gap:1.25rem !important; }}
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .rb-rail-head) > [data-testid="stColumn"] {{
    flex:1 1 100% !important; width:100% !important; min-width:100% !important; }} }}
[data-testid="stMarkdownContainer"]:has(> .rb-kv) {{ container:rb-kv / inline-size; }}
@container rb-kv (max-width: 18rem) {{ .rb-kv {{ grid-template-columns:minmax(0, 1fr); gap:0; }}
  .rb-kv dd {{ margin-bottom:.5rem; }} }}
/* Boards: every column on the way may shrink, so a wide board scrolls inside its frame and the page never
   scrolls sideways; the corner cell stays put over the names and the column heads. */
:is([data-testid="stColumn"], [data-testid="stHorizontalBlock"], [data-testid="stVerticalBlock"],
  [data-testid="stLayoutWrapper"], [data-testid="stElementContainer"], [data-testid="stTabPanel"]):has(.rb-board-wrap) {{
  min-width:0; }}
.rb-board:has(.rb-name) thead th:first-child {{ left:0; z-index:3; }}
/* A week board whose days don't fit its frame (large text on a tablet or a narrow window) is drawn as on a phone,
   a card per row with each cell under its day's name, instead of a grid that ends part-way through the week at
   the frame's edge. */
[data-testid="stMarkdownContainer"]:has(> .rb-board-wrap:not(.rb-overlay)) {{ container:rb-bd / inline-size; }}
@container rb-bd (max-width: 36rem) {{
  {week_board} {{ max-height:none; overflow:visible; border:none; border-radius:0; }}
  {week_board} :is(.rb-board, tbody, tr, td, tbody th) {{ display:block; width:100%; }}
  {week_board} thead {{ display:none; }}
  {week_board} tbody tr {{ border:1px solid var(--rb-border); border-radius:8px; margin:0 0 .6rem;
    background:var(--rb-card); overflow:hidden; }}
  {week_board} .rb-name {{ position:static; white-space:normal; box-shadow:none; }}
  {week_board} td {{ border-bottom:none; padding:.3rem .6rem .45rem; }}
  {week_board} td[data-label]::before {{ content:attr(data-label); display:block; font-size:.72rem;
    font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.15rem; }}
  {week_board} :is(td:empty, td:has(> .rb-muted:only-child)) {{ display:none; }}
  {week_board} tr.rb-blank::after {{ content:"None"; display:block; padding:.3rem .6rem .45rem; color:var(--rb-muted); }}
  {week_board} tr.rb-section {{ border:none; background:transparent; margin:.8rem 0 .3rem; }} }}
/* Who's working in a box narrower than its four columns (extra-large text on a tablet, or a narrow window): a card
   per person, each cell under its column's name, as on a phone, instead of a table cut at the box's edge. */
@container rb-bd (max-width: 38rem) {{
  {working_board} {{ max-height:none; overflow:visible; border:none; border-radius:0; }}
  {working_board} :is(.rb-board, tbody, tr, td, tbody th) {{ display:block; width:100%; }}
  {working_board} thead {{ display:none; }}
  {working_board} tbody tr {{ border:1px solid var(--rb-border); border-radius:8px; margin:0 0 .6rem;
    background:var(--rb-card); overflow:hidden; }}
  {working_board} .rb-name {{ position:static; box-shadow:none; }}
  {working_board} td {{ border-bottom:none; padding:.3rem .6rem .45rem; }}
  {working_board} td[data-label]::before {{ content:attr(data-label); display:block; font-size:.72rem;
    font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.15rem; }} }}
/* Program schedules in a narrow window: the list of programs sits above the board as a row of chips. */
[data-testid="stLayoutWrapper"]:has(> [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] [class*="st-key-prognav_"]) {{
  container:rb-prog / inline-size; }}
@container rb-prog (max-width: 50rem) {{
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-prognav_"]) {{
    flex-wrap:wrap !important; row-gap:.75rem !important; }}
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-prognav_"]) > [data-testid="stColumn"] {{
    flex:1 1 100% !important; width:100% !important; min-width:100% !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stVerticalBlock"] {{ flex-direction:row !important;
    flex-wrap:wrap !important; gap:.35rem !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"] {{ width:auto !important;
    margin-bottom:0 !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"]:has(.rb-calgroup),
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"]:has(.rb-pagehint) {{
    display:none !important; }} }}
{more}
{access.RESPONSIVE_CSS}
</style>
<style{calm}>
{access.css(s)}
</style>{_theme_marker()}{_admin_session_check()}""", unsafe_allow_javascript=True)


def _admin_session_check() -> str:
    """So a tab left open can't be used to view as anyone: on the Azure copy, while admin viewing is on, every
    signed-in page tells the other Roundup tabs in this browser whom it was opened for (auth.announce_script), and
    an admin's page also reloads once their App Service sign-in ends or someone else opens Roundup here
    (auth.session_check_script). Nothing otherwise: sign-in off (this computer, the public sample copy), nobody signed
    in, or admin viewing turned off."""
    user = auth.current_user()
    if user is None or not C.ADMIN_VIEW_AS:
        return ""
    key = auth.signin_key(user)
    out = auth.announce_script(key)
    if auth.may_view_as_anyone(user, C.ADMIN_VIEW_AS):
        out += auth.session_check_script(key)
    return out


# ---------------------------------------------------------------------------
# Dark mode switch
# ---------------------------------------------------------------------------
# Streamlit remembers the chosen theme per page address in localStorage; this
# sets it for every page, then reloads so the new theme applies everywhere.
PAGE_PATHS = ["/", "/calendar", "/programs", "/needs", "/my", "/my-availability", "/team", "/assign", "/prepare",
              "/availability", "/sales",
              "/conflicts", "/staff", "/resources", "/health", "/find", "/callout", "/ski-instructor"]


# Page objects by name, filled in by app.py so pages can link to each other.
PAGES: dict = {}


# ---------------------------------------------------------------------------
# Accessibility and display settings (roundup/access.py): on Home, and in a
# pop-up from the sidebar button on every page
# ---------------------------------------------------------------------------
ACCESS_KEY = "rb_access"
_PANELS = ("home", "dlg")  # where the settings can be shown; their widgets are kept in step


def settings() -> access.Settings:
    """This browser's settings: from the cookie when the app opens, then kept for the session."""
    s = st.session_state.get(ACCESS_KEY)
    if s is None:
        try:
            raw = st.context.cookies.get(access.COOKIE, "")
        except Exception:  # noqa: BLE001 - no browser (tests)
            raw = ""
        s = st.session_state[ACCESS_KEY] = access.parse(raw)
    return s


def user_agent() -> str:
    try:
        return st.context.headers.get("User-Agent", "") or ""
    except Exception:  # noqa: BLE001 - no browser (tests)
        return ""


def is_phone() -> bool:
    """Lay pages out for a phone: the setting, or a guess from the browser."""
    return access.phone_layout(settings(), user_agent())


def use_lists() -> bool:
    """Show plain lists instead of timelines and charts."""
    return access.lists_instead_of_charts(settings(), user_agent())


def text_scale() -> float:
    return settings().scale


def hint(full: str, phone: str, larger: str = "") -> str:
    """A text box's hint, as long as its box holds. A hint never wraps, so a long one is cut at the box's edge or runs
    under its "0/200": the full one on a computer, a shorter one on a phone, and on a phone with larger text the
    shortest (`larger`, else `phone`). Find, the Calendar's search, Equipment and the review and rule notes use it."""
    if not is_phone():
        return full
    return (larger or phone) if text_scale() > 1 else phone


def _wkey_for(panel: str, name: str) -> str:
    return f"{panel}_acc_{name}"


def _store(s: access.Settings) -> None:
    st.session_state[ACCESS_KEY] = s
    st.session_state["_rb_save_access"] = True  # the run this change starts saves it in the browser, once
    for panel in _PANELS:
        for name in access.NAMES:
            st.session_state[_wkey_for(panel, name)] = getattr(s, name)


def _whole_page() -> None:
    """Called last in a setting's callback: the change runs the whole page once, so it shows everywhere at once
    (without it, the pop-up would run first and then have to run the page again)."""
    st.rerun(scope="app")


def _setting_changed(panel: str, name: str) -> None:
    value = st.session_state.get(_wkey_for(panel, name))
    if value is not None:
        _store(replace(settings(), **{name: value}))
        _whole_page()


def _reset_settings() -> None:
    _store(access.Settings())
    for panel in _PANELS:
        st.session_state[_wkey_for(panel, "dark")] = False
    if is_dark():
        st.session_state["_rb_apply_theme"] = "Light"
    _whole_page()


def _dark_changed(key: str) -> None:
    st.session_state["_rb_apply_theme"] = "Dark" if st.session_state.get(key) else "Light"
    _whole_page()


def _apply_theme_choice() -> bool:
    """Streamlit remembers the chosen theme per page address in localStorage; this sets it for
    every page, then reloads so the new theme applies everywhere (other settings are in the cookie, which
    this saves first). True when it did."""
    choice = st.session_state.pop("_rb_apply_theme", None)
    if choice:
        paths = ",".join(f"'{p}'" for p in PAGE_PATHS)
        st.html(f"""<script>
(function () {{
  {access.cookie_js(settings())}  // save the other settings first: the reload starts a new session
  var v = JSON.stringify('{choice}');
  [{paths}].forEach(function (p) {{ window.localStorage.setItem('stActiveTheme-' + p + '-v2', v); }});
  window.localStorage.setItem('stActiveTheme-' + window.location.pathname + '-v2', v);
  window.location.reload();
}})();
</script>""", unsafe_allow_javascript=True)
    return bool(choice)


def access_panel(panel: str) -> None:
    """Every setting, each saved in this browser as soon as it changes."""
    s = settings()
    for name in access.NAMES:
        k = _wkey_for(panel, name)
        if k not in st.session_state:
            st.session_state[k] = getattr(s, name)
    dark_key = _wkey_for(panel, "dark")
    if dark_key not in st.session_state:
        st.session_state[dark_key] = is_dark()

    def toggle(label: str, name: str, help_text: str) -> None:
        st.toggle(label, key=_wkey_for(panel, name), on_change=_setting_changed, args=(panel, name), help=help_text)

    def choice(label: str, name: str, options: dict, help_text: str) -> None:
        labels = {k: (v[0] if isinstance(v, tuple) else v) for k, v in options.items()}
        # Radio buttons wrap onto a second line on a narrow screen at large text; a button bar would scroll.
        st.radio(label, list(options), format_func=labels.get, key=_wkey_for(panel, name), horizontal=True,
                 on_change=_setting_changed, args=(panel, name), help=help_text)

    left, right = st.columns(2, gap="large")
    with left:
        choice("Text size", "text", access.TEXT_SIZES,
               "Makes all text bigger, including the calendar and charts. Your browser's zoom (Ctrl and +, or "
               "pinch on a phone) works too.")
        choice("Show schedules as", "show", access.SHOW_AS,
               "Lists read well with a screen reader, at large text sizes and on small screens. Automatic shows "
               "lists on phones and at extra-large text, and timelines and charts otherwise.")
        choice("Layout", "layout", access.LAYOUTS,
               "Automatic guesses from your device. Phone puts the calendar's filters in a fold-out and opens "
               "it as a list.")
        choice("Calendar spacing", "calendar", access.CALENDAR_SPACING,
               "For Calendar's Day, Work week and Week. Roomy gives each day and hour more space, so events at "
               "the same time sit side by side with room to read (at most two, or four in Day; the rest are "
               "under \"+ more\"), and the calendar scrolls when it needs to. Compact fits the whole week on the "
               "screen.")
    with right:
        st.toggle("Dark mode", key=dark_key, on_change=_dark_changed, args=(dark_key,),
                  help="Light text on a dark background. The page reloads to switch.")
        toggle("High contrast", "contrast",
               "Black and white text, stronger borders and underlined links. On automatically when your device "
               "asks for more contrast.")
        toggle("Easier-to-read font and spacing", "readable",
               "Atkinson Hyperlegible, a font made for low vision, with more space between letters, words and "
               "lines, and no all-capitals.")
        toggle("Bigger buttons and links", "targets",
               "Every button, link and check box at least 44 pixels tall. Always on for touch screens.")
        toggle("Reduce motion", "motion",
               "No animations or sliding. On automatically when your device asks for less motion.")
    st.button("Reset to defaults", key=f"{panel}_acc_reset", on_click=_reset_settings,
              icon=":material/restart_alt:", disabled=s.is_default and not is_dark())
    st.caption("Saved in this browser only, so you won't need to set them again here. Nothing is sent "
               "anywhere. Screen readers, your browser's zoom and your device's own accessibility settings "
               "work with Roundup too.")


def _open_access() -> None:
    st.session_state["_rb_access_open"] = True


def _close_access() -> None:
    st.session_state.pop("_rb_access_open", None)


@st.dialog("Accessibility & display", width="large", on_dismiss=_close_access)
def _access_dialog() -> None:
    # A change runs the whole page from its callback (_whole_page), once: the new setting shows straight away.
    access_panel("dlg")


def brand_bar() -> None:
    """NAC's white logo at the left of the top bar (styled navy in inject_css), as on the website."""
    path = C.ROOT / C.LOGO_ON_DARK_PATH
    if path.exists():
        st.logo(str(path), size="large")


def fmt_stamp(text: str) -> str:
    try:
        ts = pd.Timestamp(text)
        return f"{ts:%a %b} {ts.day}, {rules.fmt_time(ts)}"
    except (ValueError, TypeError):
        return text or "unknown"


# ---------------------------------------------------------------------------
# The page menu (sidebar), tailored to each role
# ---------------------------------------------------------------------------
# Each role sees the few pages it uses most, grouped by task (MENU_GROUPS, in that order: what is on today,
# what to fix, what to plan, and people's time); every other page is one click away under "More pages".
# Keys are app.make_pages() keys. Pages a role never needs are left out of its "More". A section titled "" has no
# heading: Find, first and on its own. The menu is for going places: no link carries a count (Wave 23; each page's
# own tab or bottom line says it, with its window in words).
MENU_GROUPS = ("Today", "Fix", "Plan", "People")
MENUS: dict[str, list[tuple[str, list[str]]]] = {
    # Leadership assigns and fixes as a program manager does, in every program (store.RIGHTS, Dec 21, 2026). Pared to
    # Find and 9 links in 3 groups (Wave 23): Someone called out (it opens from Open needs and Details' "Mark Pat E.
    # out") and Someone's schedule (it opens from every name) are under More pages.
    "Leadership": [("", ["find"]),
                   ("Today", ["home", "calendar", "programs"]),
                   ("Fix", ["conflicts", "needs"]),
                   ("Plan", ["assign", "team", "staff", "sales"])],
    "Program manager": [("", ["find"]),
                        ("Today", ["home", "calendar", "programs"]),
                        ("Fix", ["conflicts", "needs"]),
                        ("Plan", ["assign", "team", "staff", "availability"])],
    "Staff member": [("Today", ["home", "find", "my", "calendar", "programs", "ski-instructor"]),
                     ("Plan", ["my-availability"])],
    "Volunteer": [("Today", ["home", "find", "my", "programs"]),
                  ("Plan", ["my-availability"])],
    "Volunteer team": [("Today", ["home", "find", "programs", "calendar"]),
                       ("Fix", ["needs"]),
                       ("Plan", ["prepare"]),
                       ("People", ["team", "my"])],
    # Vehicles & rooms leads Fix: its To fix this week is Lodge & operations' own work (Wave 20).
    "Lodge & operations": [("Today", ["home", "find", "programs", "calendar"]),
                           ("Fix", ["resources", "conflicts"])],
    "Group reservations": [("Today", ["home", "find", "programs", "calendar"]),
                           ("Plan", ["availability", "sales"])],
}
# Shorter words in the menu than the page's own title (a small change in app.py would make them the titles).
MENU_LABELS = {"programs": "Programs"}
# What "More pages" leaves out for a role (it has no use for them). app.py keeps these pages closed to that
# role, even by their address (page_closed).
MENU_HIDE = {
    "Staff member": {"assign", "prepare", "sales", "team", "staff", "availability"},
    "Volunteer": {"assign", "prepare", "sales", "team", "staff", "availability", "needs", "conflicts", "resources",
                  "calendar", "ski-instructor"},
}
MORE_ORDER = ["home", "find", "calendar", "programs", "ski-instructor", "my", "my-availability", "needs", "callout",
              "assign", "team", "availability", "sales", "conflicts", "staff", "resources", "prepare", "health"]
# Left out of a planner's menu, though its address still opens: Someone's availability is a tab of Someone's schedule
# (Wave 18; /my-availability?person= opens it there, views/my_availability.render).
PLANNER_LEAVE_OUT = {"my-availability"}


def menu_for(role: str) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """(sections, more): the role's own menu and the other pages, in a steady order."""
    sections = MENUS.get(role, MENUS["Leadership"])
    shown = {k for _, keys in sections for k in keys}
    hide = MENU_HIDE.get(role, set()) | (PLANNER_LEAVE_OUT if role_plans(role) else set())
    return sections, [k for k in MORE_ORDER if k not in shown and k not in hide]


def page_menu(box, ctx: Context, pages: dict, current: str) -> None:
    """The sidebar menu: Roundup's name, the role's sections, then "More pages" (open when the page shown is
    in it)."""
    sections, more = menu_for(ctx.view.role)
    with box:
        st.markdown(f"<div class='rb-side-brand'><span class='rb-side-app'>{html.escape(C.APP_NAME)}</span>"
                    f"<span class='rb-side-sub'>{html.escape(C.TAGLINE)}</span></div>", unsafe_allow_html=True)
        with st.container(key="rb_menu"):
            for i, (title, keys) in enumerate(sections):
                first = " rb-navhead-first" if i == 0 else ""
                if title:
                    st.markdown(f"<div class='rb-navhead{first}' role='heading' aria-level='2'>{html.escape(title)}"
                                "</div>", unsafe_allow_html=True)
                for k in keys:
                    if k in pages:
                        st.page_link(pages[k], label=menu_label(k, ctx.view.role))
            if more:
                here = any(pages[k].url_path == current for k in more if k in pages)
                with st.expander("More pages", expanded=here, key="rb_menu_more"):
                    for k in more:
                        if k in pages:
                            st.page_link(pages[k], label=menu_label(k, ctx.view.role))
        st.markdown("<hr class='rb-side-rule'>", unsafe_allow_html=True)


# On a computer (CORNER_MIN_PX wide and wider) the header's words sit in the top bar's right corner, beside the
# clock (brand.now_html's rb-meta-slot): the page draws them once, in a block it never shows that wide (#rb-meta-src,
# _frame_css), and the page script copies them into the bar (brand.now_script, rbMeta). Narrower, and on a phone,
# the same line shows under the bar. The corner gets at most CORNER_PX: "Viewing as …" is cut to fit (corner_cut),
# its full words in its title and spoken name; "Data as of" is never cut.
CORNER_MIN_PX = 1100
CORNER_PX = 360
# Pages whose h1 names the day (Home: "Whole center today · Monday, December 28"): the bar's clock leaves its date
# out there, so the date is said once. app.py reads it; a page whose h1 names the day only in some views (the
# Calendar's Day view, Program schedules' day tabs, Open needs on The day) calls day_in_title() while it shows one.
DAY_IN_TITLE = {"home"}
DAY_IN_TITLE_MARK = "rb-day-in-title"


def day_in_title() -> None:
    """Say that this page's h1 names the day (the views DAY_IN_TITLE can't know of before the page runs): the bar's
    clock leaves its date out while the page shows it. A hidden mark the page script reads; it draws nothing."""
    st.markdown(f"<span class='{DAY_IN_TITLE_MARK}' hidden></span>", unsafe_allow_html=True)


CORNER_TEXT_PX = CORNER_PX - 40  # the words' own room: the corner's divider and padding, and the bar's wider font


def corner_cut(text: str, px: int = CORNER_TEXT_PX, size: float = 12.5) -> str:
    """`text` as the bar's corner shows it: whole when it fits `px` pixels (text_px, on the generous side), else cut
    between words with "…" at its end ("Admin viewing as Program manager · Ski & …"); a single word too long is
    cut where it no longer fits."""
    if text_px(text, size) <= px:
        return text
    words, room = text.split(" "), px - text_px("…", size)
    out = ""
    for w in words:
        nxt = f"{out} {w}" if out else w
        if text_px(nxt, size) > room:
            break
        out = nxt
    if not out:  # one long word: as many letters as fit
        out = text
        while out and text_px(out, size) > room:
            out = out[:-1]
    return out.rstrip(" ·,") + "…"


def header(ctx: Context, show_date: bool = True) -> None:
    """The header's words on every page: sample or real data, when the data is from, and the role shown. On a computer
    they sit in the top bar's corner (CORNER_MIN_PX and wider): the dates covered and where a source stops early are
    Data as of's title there, and a page says them beside its own dates when the day shown is past them
    (data.where_data_stops). On a phone, and narrower than CORNER_MIN_PX, one quiet line under the bar.
    `show_date`: False on a page whose h1 names the day (DAY_IN_TITLE), so the bar's clock leaves its date out."""
    st.session_state["_rb_btn_names"] = {}  # filled by name_button() during this run
    snap = ctx.snap
    window = ""
    if snap.window[0]:
        a, b = pd.Timestamp(snap.window[0]), pd.Timestamp(snap.window[1])
        window = f"covers {a:%b} {a.day} – {b:%b} {b.day}, {b:%Y}"
    sample = ""
    if snap.mode == "sample":
        sample = (f"<span class='rb-badge' title='Invented names and bookings shaped like the real snapshot. Nothing "
                  f"here is a real person or reservation.'>{icons.icon('info')}Sample data</span>"
                  "<span class='rb-sr'>: invented names and bookings, not real people or reservations.</span>")
    times = data.source_times(snap)
    phone = is_phone()
    # Its dates and times never split across lines ("Jan 11," / "2027"): keep_together. On a phone, data from today
    # says only its time ("Data as of 12:00 AM"). The out-of-date banner shows on both.
    stamp = fmt_stamp(snap.refreshed_at)
    if phone:
        try:
            ts = pd.Timestamp(snap.refreshed_at)
            stamp = rules.fmt_time(ts) if ts.date() == data.mountain_today() else stamp
        except (ValueError, TypeError):
            pass
    covers = [window] if window else []
    early = stops_early(snap, times, ctx.view.programs) if window else ""
    if early:
        covers.append(early)
    tip = keep_together(" · ".join(covers)) if covers else ""
    tip_attr = f" title='{html.escape(tip, quote=True)}'" if tip and not phone else ""
    as_of = f"<strong{tip_attr}>Data as of {html.escape(keep_together(stamp))}</strong>"
    # "Staff member · Alpine Powder": a narrow header never starts a line with its "·".
    viewing = ctx.view.viewing_as
    line = (f"<div class='rb-meta'>{sample}<span class='rb-meta-text'>{as_of}"
            f"<span class='rb-meta-dot' aria-hidden='true'>·</span>{html.escape(keep_together(viewing))}</span></div>")
    if phone:
        st.markdown(line, unsafe_allow_html=True)
    else:
        # The corner's own words (the bar copies them in): Data as of whole, its dates in its title; Viewing as cut
        # to the room left, its full words in its title and spoken name.
        full = html.escape(keep_together(viewing), quote=True)
        corner = (f"<span class='rb-corner-top'>{sample}{as_of}</span>"
                  f"<span class='rb-corner-as' title='{full}' aria-label='{full}'>"
                  f"{html.escape(keep_together(corner_cut(viewing)))}</span>")
        st.markdown(f"<div id='rb-meta-src' data-date='{1 if show_date else 0}' "
                    f"data-corner=\"{html.escape(corner, quote=True)}\">{line}</div>", unsafe_allow_html=True)
    problems = [s for s in times if s.stale or not s.ok]
    if problems:
        names = ", ".join(s.label for s in problems[:3]) + (" and more" if len(problems) > 3 else "")
        st.markdown(f"<div class='rb-banner rb-banner-warn' role='note'>{icons.icon('warning')}<strong>Some data may "
                    f"be out of date:</strong> {html.escape(names)}. Each source's time is on About the data.</div>",
                    unsafe_allow_html=True)


def stops_early(snap, times: list | None = None, programs=None) -> str:
    """The header's short word on where the data stops: "the ski sheet ends Fri Dec 18", for the source of
    bookings whose copy stops first before the snapshot's dates end (data.stop_text's words), or "" when none
    does. `programs`: the departments shown (None: every one); a sheet of one department's bookings counts only
    when it is shown (needs.sources_for). Each page says more beside its own dates (data.where_data_stops)."""
    from . import needs as needs_mod
    if not snap.window[1]:
        return ""
    last = pd.Timestamp(snap.window[1]).date()
    keys = set(needs_mod.sources_for(needs_mod.NEEDS_SOURCES, programs or None))
    early = [s for s in (data.source_times(snap) if times is None else times)
             if s.key in keys and s.covers_to and s.covers_to < last]
    if not early:
        return ""
    text = data.stop_text(min(early, key=lambda s: s.covers_to)).split(";")[0]
    return text[:1].lower() + text[1:]


def sources_html(times: list) -> str:
    """Each source's "as of" as a list (About the data, and the header's pop-over)."""
    rows = []
    for s in times:
        if not s.as_of:
            when = s.note or "Not read yet"
        else:
            when = ("Out of date: " if (s.stale or not s.ok) else "") + fmt_stamp(s.as_of)
            if not s.ok:
                when += " (the last good copy: " + s.note + ")"
            elif s.stale:
                when += " (older than " + plural(C.STALE_AFTER_HOURS, "hour") + ")"
        cls = " class='rb-stale'" if (s.stale or not s.ok) else ""
        # A narrow column never breaks a time ("7:00 AM"), a date, or a word at its hyphen ("check-offs"). Only
        # this list joins the hyphen: SourceTime.label keeps its plain one, for text elsewhere that names it.
        label = keep_together(html.escape(s.label)).replace("-", "-\u2060")
        rows.append(f"<li{cls}><span>{label}</span><span>{keep_together(html.escape(when))}</span></li>")
    return f"<ul class='rb-sources'>{''.join(rows)}</ul>"


# ---------------------------------------------------------------------------
# What still needs people, on every page (under the header)
# ---------------------------------------------------------------------------
def day_needs(ctx: "Context", day: date) -> pd.DataFrame:
    """Open needs on one day in this view, each ski lesson once; none that has ended (Utah's clock)."""
    from . import needs as needs_mod
    from .todo import now_for
    return needs_mod.open_needs(ctx.fold_ski(on_day(ctx.events, day)), day, day,
                                now=now_for(ctx.snap.mode, today(ctx)))


# The strip is for the people who plan, on the pages where they plan; Home, the personal pages and the
# pages that are themselves lists of needs or conflicts have their own. Not the Calendar: its own chips ("✕ 2 need
# an instructor", "⚠ 1 with a conflict") and each day's "N to fix" chip already count the same problems for the
# dates on screen, each opening what it counts, so the strip only took the calendar's height (Dec 21, 2026). Not
# Program schedules either (Wave 23): it opens on the schedule, whose red cards and "to fix" chips are the picture.
STRIP_ROLES = {"Leadership", "Program manager", "Volunteer team", "Lodge & operations"}
STRIP_PAGES = {"assign", "staff", "resources"}


def attention_strip(ctx: "Context", page: str = "") -> None:
    """One line under the header: conflicts and open needs on the day being looked at, with a way to each.
    Always one block on the page (rb_strip_box), whatever it holds that day: Streamlit matches what a run
    draws to what's on screen by place, so a strip of one part on one day and two on the next would move
    everything under it into another's place, and the page would jump while it is drawn again."""
    if ctx.view.role not in STRIP_ROLES or page not in STRIP_PAGES:
        return
    with st.container(key="rb_strip_box"):
        if not _strip(ctx, page):
            # The links' place is always taken: a run that drew none left the last day's links on screen until
            # it ended, so the strip changed height twice, the page under it moving each time.
            st.empty()


def strip_conflicts(ctx: "Context", day: date) -> tuple[pd.DataFrame, str]:
    """The conflicts the strip counts on `day`, as Home's program lines count them (counts.open_conflicts, a week's
    hit on its Monday), and its scope in words: a program manager's My programs ("Recreation", "your programs"),
    every program for Leadership and the volunteer team (""). Lodge & operations' strip counts its own rules."""
    mine = [d for d in ctx.view.programs if d in C.DEPARTMENTS and d != C.UNASSIGNED]
    if ctx.view.role != "Program manager" or not mine:
        mine = []
    hits = counts_mod.open_conflicts(active_violations(ctx), ctx.by_id, ctx.snap.staff, first=day, last=day,
                                     programs=mine or None, whole_week=False)
    scope = (mine[0] if len(mine) == 1 else "your programs") if mine else ""
    return hits, scope


def _strip(ctx: "Context", page: str) -> bool:
    """Draws the strip's line and its links, if any. True when it drew links."""
    from . import needs as needs_mod

    day = current_day(ctx)
    if ctx.view.role == "Lodge & operations":
        return _lodge_strip(ctx, page, day)
    # What Open needs lists for the day when its link below opens it there: each ski lesson once, a hidden twin's
    # needs on the row that shows it (ctx.needs_of), a program manager's own programs (as ui.program_choice opens).
    mine = [d for d in ctx.view.programs if d in C.DEPARTMENTS and d != C.UNASSIGNED]
    shown = on_day(ctx.snap.events, day) if mine else on_day(ctx.events, day)
    shown = shown[shown["department"].isin(mine)] if mine else shown
    from .todo import now_for  # what has ended needs nobody any more, as Fix first and Open needs leave it out
    found = needs_mod.open_needs(ctx.fold_ski(shown), day, day, needs_for=ctx.needs_of,
                                 now=now_for(ctx.snap.mode, today(ctx)))
    counts = needs_mod.counts(found)
    hits, scope = strip_conflicts(ctx, day)
    n_conf = len(hits)
    conf_ids = list(dict.fromkeys(i for ids_ in hits["event_ids"] for i in ids_)) if n_conf else []
    # In the chips' unit too (cp3a #13: "8 conflicts" beside "7 with a conflict"): how many bookings they are on.
    # Every program's strip names the programs it counts, as a program manager's says "in Recreation".
    conf_words = counts_mod.conflict_words(n_conf, scope or _strip_programs(ctx, conf_ids), bookings=len(conf_ids))
    items = []
    if n_conf:
        items.append(f"<span class='rb-strip-item'>{icons.icon('warning')}{html.escape(conf_words)}</span>")
    for kind, n in counts.items():
        if n:
            k = needs_mod.KINDS[kind]
            items.append(f"<span class='rb-strip-item'>{icons.icon(k['icon'])}<b>{n}</b> "
                         f"{html.escape(k['one'] if n == 1 else k['many'])}</span>")
    label = f"{day:%a %b} {day.day}" + (" (today)" if day == today(ctx) else "")
    lo, hi = covered_dates(ctx)
    if not items and not lo <= day <= hi:
        # Nothing is loaded for this day, so "all clear" would be a guess.
        st.markdown(f"<div class='rb-strip' role='region' aria-label='Needs attention'>"
                    f"<span class='rb-strip-day'>{html.escape(label)}</span> {icons.icon('info')}Outside the data: "
                    f"{html.escape(covered_help(ctx))} Conflicts and open needs can't be checked for this day."
                    "</div>", unsafe_allow_html=True)
        return False
    if not items:
        # The all-clear names what it checked (cp3a #47): a program manager's My programs, else every program.
        checked = programs_phrase(mine) if mine else "Every program"
        st.markdown(f"<div class='rb-strip rb-strip-ok' role='region' aria-label='Needs attention'>"
                    f"<span class='rb-strip-day'>{html.escape(label)}</span> {icons.icon('ok')}"
                    f"{html.escape(checked)}: every booking is staffed, with no conflicts.</div>", unsafe_allow_html=True)
        return False
    # Every count is a button that opens the list of what it counts (no number is a dead end); each
    # event in the list opens with what's wrong and how to fix it.
    with st.container(key="rb_strip", horizontal=True, gap="small", vertical_alignment="center"):
        st.markdown(f"<span class='rb-strip-day'>Needs attention {html.escape(label)}:</span>", unsafe_allow_html=True)
        if n_conf:
            st.button(f"\u26a0\ufe0e {conf_words}", key="rb_strip_conflict",
                      on_click=open_details, args=(conf_ids, page, f"Conflicts · {label}"),
                      help="Open the events in a conflict on this day, each with the rule and how to fix it.")
        for kind, n in counts.items():
            if not n:
                continue
            ids = list(dict.fromkeys(found.loc[found["kind"] == kind, "event_id"]))
            # The same color as the cards: red when any of them has nobody teaching, orange when they are
            # only short (volunteers, a horse, or more staff with an instructor already on it).
            worst, _ = ctx.worst(ids)
            loud = "r" if worst is not None and worst.key == readiness.NO_INSTRUCTOR else "o"
            icon = "\u2715" if loud == "r" else "!"
            where = "" if mine else _strip_programs(ctx, ids)
            st.button(f"{icon} {needs_mod.phrase(kind, n)}" + (f" in {where}" if where else ""),
                      key=f"rb_strip_{loud}_{kind}",
                      on_click=open_details, args=(ids, page, f"{needs_mod.KINDS[kind]['head']} · {label}"),
                      help="Open the list: each one says what's missing and who could fill it.")
    links = []
    if any(counts.values()) and PAGES.get("needs") is not None and page != "needs":
        # Open needs on this day; with one booking short, its Who could cover (?offer=) open on it too.
        go = {"day": day.isoformat()}
        one = list(dict.fromkeys(found["event_id"]))
        ev = ctx.by_id.get(one[0]) if len(one) == 1 else None
        if ev is not None:
            from . import offers
            if any(rstore.can_offer(ctx.view.role, k) for k, _ in offers.offerable(ev)):
                go["offer"] = str(one[0])
        links.append((PAGES["needs"], "See open needs and who's free", ":material/person_search:", go))
    if n_conf and PAGES.get("conflicts") is not None and page != "conflicts":
        links.append((PAGES["conflicts"], "See conflicts", ":material/report:", {}))
    if links:
        with st.container(key="rb_strip_links", horizontal=True, gap="small"):
            for target, text, icon, go in links:
                st.page_link(target, label=text, icon=icon, **({"query_params": go} if go else {}))
    return bool(links)


def _strip_programs(ctx: "Context", ids: list[str]) -> str:
    """The programs a strip's count is about, for a strip that counts every program: "Ski & Snowboard", "Recreation
    and Equestrian", "Recreation, Equestrian and 2 more"; "" when its bookings name none."""
    depts = [str(d) for d in dict.fromkeys((ctx.by_id.get(i) or {}).get("department") for i in ids)
             if d and str(d) in C.DEPARTMENTS and d != C.UNASSIGNED]
    return programs_phrase(depts)


# Lodge & operations answers for vehicles, rooms (a booking in a closed room too), shared equipment and lodge
# turnovers, not for who teaches or volunteers: its strip counts only these.
LODGE_RULES = ("vehicle_double_booked", "room_double_booked", "room_closed", "equipment_pool", "lodge_turnover")


def _rooms_turning(ctx: "Context", ids: list[str]) -> int:
    """How many lodge rooms the stays in a turnover hit free up (a stay with no room listed is one room)."""
    rows = ctx.snap.events[ctx.snap.events["event_id"].isin(ids)]
    return len({r for rec in rows.to_dict("records") for r in (rec["rooms"] or [rec["title"]])})


def lodge_strip_hits(ctx: "Context", day: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(conflicts, turnovers) Lodge & operations' strip counts on `day`: its rules' conflicts as counts.open_conflicts
    counts them (rule_ids=LODGE_RULES, the ones Lodge's Home counts), and the lodge turnover checks apart."""
    v = active_violations(ctx, include_checks=True)
    conf = counts_mod.open_conflicts(v, ctx.by_id, ctx.snap.staff, first=day, last=day, rule_ids=LODGE_RULES,
                                     whole_week=False)
    if v.empty:
        return conf, v
    turn = v[(v["date"] == day) & (v["rule_id"] == "lodge_turnover") & ~v["key"].isin(set(conf["key"]))]
    return conf, turn


def _lodge_strip(ctx: "Context", page: str, day: date) -> bool:
    """Lodge & operations' line: double-booked vehicles and rooms, shared equipment and lodge turnovers on the day,
    each opening what it counts, with a way to Conflicts and to the Lodge board's Turnovers tab. True when it drew
    links (as _strip)."""
    conf, turn = lodge_strip_hits(ctx, day)
    label = f"{day:%a %b} {day.day}" + (" (today)" if day == today(ctx) else "")
    if conf.empty and turn.empty:
        lo, hi = covered_dates(ctx)
        if lo <= day <= hi:
            cls, icon, text = " rb-strip-ok", "ok", "Nothing is double-booked."
        else:  # nothing is loaded for this day, so "all clear" would be a guess
            cls, icon, text = "", "info", (f"Outside the data: {covered_help(ctx)} Double-bookings can't be checked "
                                           "for this day.")
        st.markdown(f"<div class='rb-strip{cls}' role='region' aria-label='Needs attention'>"
                    f"<span class='rb-strip-day'>{html.escape(label)}</span> {icons.icon(icon)}{html.escape(text)}"
                    "</div>", unsafe_allow_html=True)
        return False

    def ids_of(hits: pd.DataFrame) -> list[str]:
        return list(dict.fromkeys(i for ids_ in hits["event_ids"] for i in ids_))

    with st.container(key="rb_strip", horizontal=True, gap="small", vertical_alignment="center"):
        st.markdown(f"<span class='rb-strip-day'>Needs attention {html.escape(label)}:</span>", unsafe_allow_html=True)
        if len(conf):
            st.button(f"\u26a0\ufe0e {plural(len(conf), 'conflict')}", key="rb_strip_conflict", on_click=open_details,
                      args=(ids_of(conf), page, f"Conflicts · {label}"),
                      help="Open the bookings in a conflict on this day, each with the rule and how to fix it.")
        if len(turn):
            ids = ids_of(turn)
            st.button(f"ⓘ {plural(_rooms_turning(ctx, ids), 'room')} to turn over", key="rb_strip_turnover",
                      on_click=open_details, args=(ids, page, f"Lodge turnover · {label}"),
                      help="More rooms check out than housekeeping can turn before check-in. Open the stays.")
    links = []
    if len(conf) and PAGES.get("conflicts") is not None and page != "conflicts":
        links.append((PAGES["conflicts"], "See conflicts", ":material/report:", None))
    if len(turn) and PAGES.get("programs") is not None:
        links.append((PAGES["programs"], "See lodge turnovers", ":material/hotel:", {"cal": "lodge", "tab": "turnovers"}))
    if links:
        with st.container(key="rb_strip_links", horizontal=True, gap="small"):
            for target, text, icon, params in links:
                st.page_link(target, label=text, icon=icon, query_params=params)
    return bool(links)


def footer() -> None:
    names = st.session_state.get("_rb_btn_names") or {}
    if names:
        st.markdown(f'<div id="rb-btn-names" hidden data-names="{html.escape(json.dumps(names))}"></div>',
                    unsafe_allow_html=True)
    # The organization's one line. What Roundup never changes is said in Help and About the data
    # (help.NEVER_CHANGES_LINE), never under every page (Wave 23: the page doesn't explain itself).
    st.markdown(f'<div class="rb-footer">{html.escape(C.ORG_NAME)} · {html.escape(C.FOOTER_LINE)}</div>',
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Small renderers
# ---------------------------------------------------------------------------
_DEPT_INDEX = {name: i for i, name in enumerate(C.DEPARTMENTS)}


def dept_chip(dept: str) -> str:
    d = C.DEPARTMENTS.get(dept, C.DEPARTMENTS[C.UNASSIGNED])
    i = _DEPT_INDEX.get(dept, _DEPT_INDEX[C.UNASSIGNED])
    # The short tag on screen; the full name for screen readers (a hover tip can't be reached by touch or keyboard).
    return (f'<span class="rb-chip rb-dept-{i}" title="{html.escape(dept)}"><span aria-hidden="true">'
            f'{html.escape(d["tag"])}</span><span class="rb-sr">{html.escape(dept)}</span></span>')


def status_badge(status: str) -> str:
    """A booking's own status as a badge: its mark and word ("◐ Hold", "✎ Draft"); a request's mark is the
    hourglass icon (icons.icon("waiting"), as Team availability's To approve and Booking's "By request"), never "?"."""
    s = C.STATUSES.get(status, {"label": status.title(), "icon": "•"})
    mark = icons.icon("waiting") if status == "request" else html.escape(s["icon"])
    return f'<span class="rb-status rb-status-{html.escape(status)}">{mark} {html.escape(s["label"])}</span>'


def status_text(status: str) -> str:
    s = C.STATUSES.get(status, {"label": status.title(), "icon": "•"})
    return f"{s['icon']} {s['label']}"


# Plain words for event types that read as jargon.
# Old readers' kinds in words; type_label says each with words.kind, the one list of kinds in words.
TYPE_LABELS = {"offering": "bookable offering (Salesforce)", "GF shift": "group facilitator shift",
               "MOD": "manager on duty", "flex": "flex instructor", "on call": "on call (flex)",
               "vehicle": "vehicle booking"}


def type_label(ev) -> str:
    """A booking's kind in words, never a code: "Group facilitator shift", "Manager on duty", "Bookable offering",
    "Individual lesson" (words.kind)."""
    return words.kind(ev["event_type"])


def title_words(ev, ctx=None) -> str:
    """A booking's title with its codes said in words (words.title: "Archery · Morning Group", "Bus 05 · Sample
    School pickup", a vehicle by its own name from the session's resources), as Home's pictures, Details' heading and
    its lists say it (owner, Dec 23, 2026: names everywhere). Initials are never touched."""
    snap = getattr(ctx, "snap", None)
    return words.title(ev, getattr(snap, "resources", None))


def when_text(ev) -> str:
    start, end = ev["start"], ev["end"]
    if ev["all_day"]:
        last = end - pd.Timedelta(days=1)
        if last.date() <= start.date():
            return f"{start:%a %b} {start.day} · all day"
        return f"{start:%a %b} {start.day} – {last:%a %b} {last.day} · all day"
    text = f"{start:%a %b} {start.day} · {rules.fmt_range(start, end)}"
    if ev["buffer_before_min"] or ev["buffer_after_min"]:
        s2 = start - pd.Timedelta(minutes=int(ev["buffer_before_min"]))
        e2 = end + pd.Timedelta(minutes=int(ev["buffer_after_min"]))
        text += f" (staff {rules.fmt_range(s2, e2)})"
    return text


def who(ev, ctx: Context, short: bool = True) -> dict[str, list[str]]:
    """Who is teaching, volunteering and taking part (roundup/people.py)."""
    return people.who(ev, ctx.roster, short=short)


def glance(ev, ctx: Context | None, limit: int = 2, style: str = "text",
           kinds: tuple[str, ...] = people.KINDS) -> str:
    """Who teaches, volunteers and takes part ("Sawyer T. · Vol: 2 needed · 12 of 15"), or "" when nobody
    is known. Shown after the title, so nobody the title names (a lesson's initials, a group) comes again.
    style "md" and "html" put icons in front (roundup/people.py); "html" says what they're doing
    to a screen reader in the event's own word ("Teaching", "Attending" a meeting: people.teach_word).
    Volunteers are named (first name and initial) only where the rules allow it (ctx.volunteer_names_ok),
    otherwise counted ("2 volunteers"): Home's timeline, Conflicts' lines and the program week cards."""
    if ctx is None:
        return ""
    return people.glance(who(ev, ctx), str(ev["title"]), limit, style, event_type=ev.get("event_type"),
                         vol_names=ctx.volunteer_names_ok, kinds=kinds)


def who_legend() -> str:
    marks = " · ".join(f"{icons.icon(people.MARKS[k])} {people.WORDS[k].lower()}" for k in ("teach", "vol", "part"))
    return f"<span class='rb-muted'>Who: {marks}</span>"


def event_line(ev, ctx: Context | None = None, show_staff: bool = True) -> str:
    """One-line HTML summary: status, department, time, title, who."""
    time_part = "All day" if ev["all_day"] else keep_together(rules.fmt_range(ev["start"], ev["end"]))
    seen = glance(ev, ctx, limit=3, style="html") if show_staff else ""
    staff = f'{NBSP}<span class="rb-muted">· {keep_together(seen)}</span>' if seen else ""
    title = html.escape(keep_together(ev["title"]))
    if ev["status"] == "cancelled":
        title = f"<s>{title}</s>"
    badge = "" if ev["status"] == "confirmed" else status_badge(ev["status"])
    return (f'<div class="rb-line">{cal_chip(ev.get("cal", "other"))}{badge}'
            f'<strong>{html.escape(time_part)}</strong> {title}{staff}</div>')


def source_label(ev) -> str:
    return {"outlook": f"Outlook · {ev['calendar']}", "portal": "Salesforce offering (through Metabase)",
            "lodge": "Booker25 lodge reservation (through Metabase)",
            "group_estimates": "Salesforce group opportunity (through Metabase, an estimate)",
            "manual": f"Manual drop · {ev['calendar']}",
            "ski_schedule": "Ski & Snowboard sheet (imported file)",
            "equestrian_schedule": "Equestrian session sheet (imported file)"
                                   + (" and Outlook · NAC Equestrian" if " + " in str(ev["calendar"]) else ""),
            "school_district": f"{C.SCHOOL_DISTRICT_LABEL} schedule (manual import)",
            "ski_coverage": "Ski lesson coverage sheet (imported file)",
            "roundup": "Planned in Roundup (a duty)"}.get(ev["source"], ev["source"])


def source_name(source: str) -> str:
    """Where a booking is kept, mid-sentence: 'Outlook', 'Salesforce', 'the ski sheet'."""
    return {"outlook": "Outlook", "portal": "Salesforce", "group_estimates": "Salesforce", "lodge": "Booker25",
            "manual": "the manual drop", "ski_schedule": "the ski sheet",
            "equestrian_schedule": "the Equestrian session sheet", "school_district": "the school schedule",
            "ski_coverage": "the lesson coverage sheet", "roundup": "Roundup"}.get(str(source), "its source")


# A suggested next step for each kind of "needs attention" item.
ATTENTION_FIXES = (
    ("no instructor", "Assign an instructor. Anyone listed under Flex (on call) on the ski board is free to cover."),
    ("Not Staffed", "Assign staff on the program's calendar."),
    ("not on the ski sheet", "Add the lesson to the ski sheet with an instructor, or check in Salesforce whether "
                             "the booking was cancelled. If the sheet changed since it was imported, import it again."),
    ("Overbooked", "Check the roster and the limit in Salesforce."),
    ("expected staff", "Assign the remaining staff, or confirm the lower number is fine."),
    ("TBD", "Confirm the details with the program team."),
)


def attention_fix(reason: str) -> str:
    return next((fix for word, fix in ATTENTION_FIXES if word.lower() in reason.lower()),
                "Look at it at the next scheduling meeting.")


def problems_for(ctx: Context, event_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rule hits (not dismissed, not marked "Not a problem") and "needs attention" items on one event, and on
    the Salesforce twins it shows (ui.Context.twin_pairs)."""
    mine = {event_id, *ctx.twin_pairs.get(event_id, ())}
    v = ctx.violations
    if not v.empty:
        v = v[v["event_ids"].apply(lambda ids: not mine.isdisjoint(ids)) & ~v["key"].isin(dismissed())
              & (v["severity"] != "cleared")]
    a = ctx.attention
    if not a.empty:
        a = a[a["event_id"].isin(mine)]
    return v, a


def _problems_html(v: pd.DataFrame, a: pd.DataFrame, steps: bool = True) -> str:
    """Each rule hit and "needs attention" item on an event; `steps` adds the suggested fix (for those who plan)."""
    out = []
    order = {"conflict": 0, "check": 1, "approved": 2}
    for r in v.sort_values("severity", key=lambda s: s.map(order).fillna(3)).to_dict("records"):
        sev = r["severity"]
        if sev == "approved":
            kind, icon, cls = f"Allowed ({r.get('approved_by') or 'approved'})", "✔︎", "rb-attn rb-attn-check"
        else:
            kind = "Conflict" if sev == "conflict" else "Check"
            icon = "⚠︎" if sev == "conflict" else "ⓘ"
            cls = "rb-attn" if sev == "conflict" else "rb-attn rb-attn-check"
        if r.get("review_state") == "in_hand":
            kind += f" · in hand ({r.get('reviewed_by') or ''})".replace(" ()", "")
        fix = (f"<span class='rb-fix'>Suggested fix: {html.escape(keep_together(r['recommendation']))}</span>"
               if r["recommendation"] and steps else "")
        out.append(f"<div class='{cls}'><span class='rb-kind'>{icon} {html.escape(kind)}: {html.escape(r['rule'])}.</span> "
                   f"{html.escape(keep_together(r['message']))}{fix}</div>")
    for r in a.to_dict("records"):
        out.append(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>ⓘ To check:</span> "
                   f"{html.escape(r['reason'])}<span class='rb-fix'>Suggested fix: "
                   f"{html.escape(attention_fix(r['reason']))}</span></div>")
    return "".join(out)


def _kv(rows: list[tuple[str, str]]) -> str:
    return "<dl class='rb-kv'>" + "".join(f"<dt>{html.escape(k)}</dt><dd>{keep_times(html.escape(str(v)))}</dd>"
                                         for k, v in rows if v) + "</dl>"


def table_html(table: pd.DataFrame, label: str, cls: str = "") -> str:
    """A short table drawn as HTML that wraps (an rb-board, as Who's working), so every word shows: a canvas table
    cuts what doesn't fit its column at the pop-up's edge. The first column names the row; each cell keeps its
    column's name (data-label) for the phone layout, where rows become cards."""
    def cell(v) -> str:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
        return f"{v:g}" if isinstance(v, float) else str(v)
    heads = "".join(f"<th scope='col'>{html.escape(str(c))}</th>" for c in table.columns)
    rows = []
    for r in table.itertuples(index=False):
        cells = []
        for i, (c, v) in enumerate(zip(table.columns, r)):
            tag, attrs = ("th", " scope='row'") if i == 0 else ("td", "")
            cells.append(f"<{tag}{attrs} data-label='{html.escape(str(c))}'>{html.escape(keep_together(cell(v)))}"
                         f"</{tag}>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (f"<div class='rb-board-wrap {cls}' role='region' aria-label=\"{html.escape(label)}\" tabindex='0'>"
            f"<table class='rb-board'><thead><tr>{heads}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>")


def board_link(ev) -> tuple[str, str] | None:
    """(calendar key, label) of the program board this event appears on, if it has one."""
    for k in (ev.get("cals") or [ev.get("cal", "other")]):
        if C.CALENDARS.get(k, {}).get("view", "week") != "week":
            return k, f"Open the {calendars.label(k)} schedule"
    return None


def _half_total(half: dict) -> tuple[str, str]:
    """('Morning total', '9 booked in Salesforce across 6 lesson types · 10 lessons on the ski sheet. …')."""
    label = f"{skisync.HALF_WORDS[half['half']].title()} total"
    types = f"{half['offerings']} lesson type{'s' if half['offerings'] != 1 else ''}"
    if not half["on_sheet"]:
        return label, f"{skisync.booked_text(half)} in Salesforce across {types}."
    level, verdict = skisync.compare(half)
    text = f"{half['booked']} booked in Salesforce across {types} · {skisync.sheet_text(half)} on the ski sheet."
    return label, text + (f" {verdict}." if level in ("note", "alert") else " They match.")


def _not_away(ev, ctx: Context, crew: list[str]) -> tuple[list[str], int]:
    """Details' names of who is teaching, less the ones on time off (away.py's mark, in people.who's full
    spelling), and how many are away: Details counts them as a card does ("1 instructor on time off",
    readiness.card_bits), never naming them or giving a reason."""
    gone = away.who(ev)
    if not gone or not ctx.status(ev).applies:
        return crew, 0
    left = list(crew)
    for sid in gone:
        name = ctx.roster.names.get(sid, sid) + (" (intern)" if ctx.roster.roles.get(sid) == "intern" else "")
        if name in left:
            left.remove(name)
    return left, len(gone)


def _staff_rows(ev, ctx: Context, crew: list[str]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(who is on it, the half day's totals). Salesforce never lists staff on an offering, so a ski
    lesson offering shows who the ski sheet has teaching that half day. Instructors on time off are counted,
    not named (_not_away)."""
    key = skisync.key_for(ev)
    half = ctx.ski_sync.get(key) if key else None
    total = [_half_total(half)] if half is not None and half["offerings"] else []
    doing = people.teach_word(ev["event_type"])  # "Teaching" a lesson, "Attending" a meeting, "On it" for a shift
    crew, n_away = _not_away(ev, ctx, crew)
    if n_away:  # "Nobody · 1 instructor on time off", "Darby Lupine · 1 instructor on time off"
        return [(doing, keep_together(f"{', '.join(crew) or 'Nobody'} · {away.short_words(n_away)}"))], total
    if ev["source"] != "portal":
        return [(doing, ", ".join(crew) if crew else ("Nobody assigned yet" if ev["event_type"] in
                                                      C.PROGRAM_EVENT_TYPES else ""))], total
    if crew:
        return [(doing, ", ".join(crew))], total
    if half is not None:
        who = [("Instructors", skisync.staffing_text(half))]
        if half["instructors"]:
            who.append(("Teaching", ", ".join(sorted(ctx.staff_name(s) for s in half["instructors"]))))
        return who, total
    expected, assigned = ev["staff_expected"], ev["staff_assigned"]
    if pd.notna(expected) and expected > 0:
        return [("Staff", f"{int(assigned) if pd.notna(assigned) else 0} of {int(expected)} expected staff "
                          "assigned in Salesforce")], total
    return [("Staff", "Not listed in Salesforce. This program's own calendar shows who is on it.")], total


SOURCE_KEYS = {"outlook": "outlook", "ski_schedule": "ski", "equestrian_schedule": "equestrian",
               "school_district": "school", "ski_coverage": "ski_coverage"}


def source_as_of(ctx: Context, ev) -> str:
    """When Roundup last got a copy of the source this event came from, in words."""
    key = SOURCE_KEYS.get(ev["source"])
    for s in data.source_times(ctx.snap):
        if (key and s.key == key) or (not key and s.key.startswith("sf:") and ev["source"] in ("portal", "lodge",
                                                                                               "group_estimates")):
            return fmt_stamp(s.as_of) if s.as_of else "not imported yet"
    return fmt_stamp(ctx.snap.refreshed_at)


def sheet_link(ev) -> tuple[str, str]:
    """('Open the ski sheet', url) for events from an imported sheet, when its link is set on this machine."""
    key = {"ski_schedule": "ski", "equestrian_schedule": "equestrian"}.get(ev["source"])
    url = C.SHEET_LINKS.get(key, "") if key else ""
    return (f"Open the {'ski' if key == 'ski' else 'Equestrian'} sheet", url) if url else ("", "")


_NEED_NOUNS = {"individual lesson": "lesson", "session": "lesson", "offering": "lesson", "day group": "group",
               "overnight group": "group", "camp": "camp", "training": "training"}


def need_lines(ev, st_: readiness.Status) -> list[str]:
    """What a booking still needs, for someone who doesn't plan it (a staff member, a volunteer): a line each,
    with no rule, table or steps. "This lesson needs an instructor. Program managers see it on Open needs.",
    "2 volunteer spots open." Each fact once: a volunteer need the status already says ("! Needs 2 volunteers")
    gets no line of its own, and the line gives no time (the When row has the booking's; on a session sheet's
    lesson the volunteers' own shift is in Notes, and often starts earlier)."""
    from . import needs as needs_mod
    noun = _NEED_NOUNS.get(str(ev.get("event_type") or ""), "booking")
    out = []
    if st_.rule_id == "need_instructor":
        out.append(f"This {noun} needs an instructor.")
    elif st_.rule_id == "need_staff":
        out.append(f"This {noun} needs {plural(st_.count, 'more staff member')}.")
    elif st_.rule_id == "need_horse":
        out.append(f"This {noun} needs {plural(st_.count, 'more horse')}.")
    if out:
        out[0] += " Program managers see it on Open needs."
    vols = sum(n for kind, n, _ in needs_mod.needs_of(ev) if kind == "volunteers")
    if vols and st_.rule_id != "need_volunteers":
        out.append(f"{plural(vols, 'volunteer spot')} open.")
    return out


def _fit_key(key: str, ev) -> str:
    return wkey("fit", key, ev["event_id"])


def _fit_said(ctx: Context, ev, key: str) -> None:
    """What a best fit's button just did (assign.save_assignment), where the best fit was, with Undo beside it."""
    from .views import assign as assign_view
    assign_view.show_said(ctx, _fit_key(key, ev))


def _best_fit(ctx: Context, ev, key: str) -> bool:
    """How to fix, first: the best fit for a booking that needs an instructor or more staff (fixes.best_add), why,
    what putting them on it would break (planning.preview's hits, in the Assign form's words), and one click to put
    them on it right here: Assign and publish, with Save as a draft beside it (a draft only when it would break a
    conflict). When the need comes from someone on it who is on time off then (fixes.need_of), the best fit takes
    their place (a swap), so the time-off conflict settles too. The buttons under it stay as the other ways. False
    when nobody is free."""
    from .views import assign as assign_view
    from .views import fill
    evd = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    need = next((n for n in fill.needs_here(ctx, evd) if n["kind"] in ("instructor", "staff")), None)
    instead = str(need["replaces"]) if need is not None and need["replaces"] else ""
    found = fixes.best_add(evd, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans,
                           mine=ctx.view.programs, instead_of=instead)  # My programs break a tie, as below
    if found is None:
        return False
    f, new, person = found
    name = ctx.staff_name(person["staff_id"])
    why = " and ".join(w for w in (fixes.pool_words(evd), "free for the whole block") if w)
    first = fixes.first_name(name)
    who = people.short_name(name_or_someone(ctx, instead, short=False)) if instead else ""
    swap = f" {first} takes {who}'s place: {need['why']}" if instead else ""
    st.markdown(f"<strong>How to fix:</strong> {html.escape(keep_together(name))} is the best fit: {html.escape(why)}. "
                f"{html.escape(keep_together(fixes.about(person)))}.{html.escape(keep_together(swap))}",
                unsafe_allow_html=True)
    st.markdown(assign_view.problems_html(new, (f"Putting {first} in {who}'s place" if instead else f"Adding {first}")
                                          + " breaks no rule Roundup checks.", ctx), unsafe_allow_html=True)
    asg = {"event_id": str(ev["event_id"]), "kind": "staff", "value": person["staff_id"], "replaces": instead}
    what = name + (f" instead of {name_or_someone(ctx, instead, short=False)}" if instead else "")
    title = title_words(ev, ctx) or str(ev["title"])  # in words, as Your changes reads it back
    summary = f"{what} on {title} ({assign_view.when(ev)})"
    assign_view.save_buttons(ctx, asg, summary, what, title, _fit_key(key, ev), int(f.breaks_conflict))
    return True


def _volunteer_hand(ctx: Context, ev, key: str) -> None:
    """A volunteer's "I can help" in Details (views/callout.hand_up), on a booking with a volunteer spot still
    open that hasn't started, when they are free then, not on it, haven't said they can't make it and haven't
    been asked to pick it up already (that is on their Home). Only on a spot the volunteer team has offered to
    volunteers (an offer still open that didn't ask this one): volunteers see only the spots the team sends out
    (owner answer 1, Dec 22, 2026). The volunteer team sees the hand, counted, never named (todo._hands, Open
    needs' "Offer it to the volunteers who said they can help")."""
    from . import offers
    from .todo import now_for
    from .views import callout as callout_view
    sid = str(ctx.view.staff_id or "")
    if not sid or not any(k == "volunteers" for k, _, _ in ctx.needs_of(ev)):
        return
    if planning.on_it(ev, sid) or sid in planning.declined_by(ev):
        return
    if pd.Timestamp(ev["start"]) <= pd.Timestamp(now_for(ctx.snap.mode, today(ctx))):
        return  # under way or over: too late to say
    if sid in set(offers.asked(ctx.plans, str(ev["event_id"]), "volunteers")):
        return
    eid = str(ev["event_id"])
    if not any(b["event_id"] == eid and b["kind"] == "volunteers" and b["state"] in ("open", "part")
               and sid not in b["asked"] for b in offers.batches(ctx.plans)):
        return  # not sent out to volunteers: nothing for a volunteer to answer
    free = offers.free_volunteers(ctx.snap.events, ctx.snap.staff, ev["start"], ev["end"], ctx.plans,
                                  skip=offers.decliners(ev, ctx.plans))
    if sid in set(free):
        callout_view.hand_up(ctx, ev, "volunteers", f"det-{key}")


def _free_rows(ctx: Context, ev, ranked: list[dict], key: str) -> None:
    """Details' Free then, for a role that assigns on a booking still to come: one row per person (as Open needs'
    Who could cover has them, views/needs._person_row), Assign beside each opening the Assign pop-up on them with
    their day beside it, the need's "Instead of" set (views/fill.py)."""
    from .views import assign as assign_view
    from .views import fill
    from .views import needs as needs_view
    evd = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    eid = str(evd["event_id"])
    need = next((n for n in fill.needs_here(ctx, evd) if n["kind"] in ("instructor", "staff")), None)
    repl, why = (need["replaces"], need["why"]) if need is not None else ("", "")

    def on_assign(staff_id: str) -> None:
        assign_view._open_assign(eid, "staff", repl, why, pick=staff_id)
    with st.container(key=f"rb_free_rows_{wkey(key, eid)}"):
        for p in ranked:
            needs_view._person_row(p, wkey("free", key, eid), ctx.levels, on_assign, title_words(evd, ctx))


def status_panel(ev, ctx: Context, key: str = "", fit: bool = False) -> None:
    """What's wrong with an event and how to fix it: the status, the rule behind it in plain words, who and
    what is involved, who could fill a missing instructor (the same checks as Find a time), how many
    volunteers are still needed, and where the information came from and when. Someone who doesn't plan
    (plans_here) gets the status, what it still needs in a line (need_lines) and the source: never the
    planners' table, steps or advice. `fit`: a booking shown on its own in Details, so a planner who may assign
    gets its best fit first, to put on it in one click (_best_fit); a list of bookings keeps to the table."""
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    if fit:
        _fit_said(ctx, ev, key)  # what its best fit's button did, even once the booking needs no one
    from .views import ski_cover  # a ski sheet lesson: its own lists, must-rules and checks (views/ski_cover.py)
    ski = plans_here(ctx) and ski_cover.is_sheet_lesson(ctx, ev)
    ski_more = ski and (st_.rule_id in ("need_instructor", "need_staff")
                        or bool(ski_cover.problems(ctx, ev)) or bool(ski_cover.checks(ctx, ev)))
    if ski and fit and not ski_more:
        ski_cover.said(ctx, ev, key, fit)  # what the Assign form under its lists did, now it needs no one
    # A broken ski must-rule (AUD-08, AUD-09), said as "⚠︎ Conflict:" under this box (ski_cover.details), is a
    # conflict in the box's status too. Conflicts doesn't count it yet: no ski check runs in rules.run_all_checks.
    conflict = conflict or (ski and any(p.severity == "conflict" for p in ski_cover.problems(ctx, ev)))
    if not st_.applies and not conflict:
        if ski_more:
            ski_cover.details(ctx, ev, key, fit)  # a Ready lesson the ski rules still hold something against
        return
    planner = plans_here(ctx)
    # Ready's "and nothing is missing" would contradict a conflict said beside it.
    detail = "An instructor is on it." if conflict and st_.key == readiness.READY else st_.detail
    lines = [f"<div class='rb-fixbox-head'>{status_chip(st_, conflict)}"
             f"<span class='rb-muted'> {html.escape(detail)}</span></div>"]
    if st_.problem:
        said = [readiness.NEED_RULES.get(st_.rule_id, "")] if planner else need_lines(ev, st_)
        lines += [f"<div>{html.escape(t)}</div>" for t in said if t]
        lines.append(f"<div><strong>Source:</strong> {html.escape(source_label(ev))} · as of "
                     f"{html.escape(source_as_of(ctx, ev))}</div>")
    st.markdown(f"<div class='rb-fixbox rb-fixbox-{st_.key}' role='group' aria-label='What needs fixing'>"
                + "".join(lines) + "</div>", unsafe_allow_html=True)
    if st_.problem and ctx.view.role == "Volunteer":
        _volunteer_hand(ctx, ev, key)
    if planner and not ski and st_.rule_id in ("need_instructor", "need_staff"):
        from . import needs as needs_mod
        from .views import fill
        # The one order (fixes.rank_people), as the best fit above, Who could cover and the Assign form's picker
        # have it, so the first row is the same person, marked "Best fit". Never who said they can't make it. In
        # the place of someone on it on time off then, as the best fit takes it (fixes.need_of).
        evd = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
        need = next((n for n in fill.needs_here(ctx, evd) if n["kind"] in ("instructor", "staff")), None)
        ranked = fixes.rank_people(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs,
                                   instead_of=str(need["replaces"]) if need is not None else "")
        free = pd.DataFrame(ranked, columns=[*needs_mod.FREE_COLUMNS, "best"])
        if free.empty:
            st.caption("How to fix: nobody qualified is free for that whole block without breaking a staff rule "
                       "(double-booking, weekly hours, days off). Ask a flex or on-call instructor, or move the lesson.")
        else:
            best = (fit and ctx.can("assignments") and ctx.store is not None  # a booking still to come
                    and pd.Timestamp(ev["start"]) >= pd.Timestamp(today(ctx)) and _best_fit(ctx, ev, key))
            who = ("these people are free" if len(free) <= 6 else
                   f"the first 6 of the {len(free)} people free")  # the table shows 6 at most
            st.markdown(f"<strong>{'Free then' if best else 'How to fix'}:</strong> {who} for the whole block, "
                        "with no conflict (the same checks as Find a time):", unsafe_allow_html=True)
            if best:  # each with Assign: the Assign pop-up on them (views/fill.py), their day beside it
                _free_rows(ctx, ev, ranked[:6], key)
            else:
                table = free.head(6)[["name", "status", "usual", "hours_this_week", "before", "after"]].rename(
                    columns={"name": "Who", "status": "Where they are", "usual": "Weekly hours",
                             "hours_this_week": "Hours this week", "before": "Just before", "after": "Just after"})
                drawn = table_html(table, f"Free for {ev['title']}", "rb-free")
                first = f"data-label='Who'>{html.escape(keep_together(str(table.iloc[0]['Who'])))}"
                drawn = drawn.replace(first, f"{first}<span class='rb-muted'>{NBSP}· Best{NBSP}fit</span>", 1)
                st.markdown(drawn, unsafe_allow_html=True)
    elif planner and st_.rule_id == "need_volunteers":
        helpers = people.helpers_line(ev.get("notes") or "", ctx.volunteer_names_ok)
        role = "intern or volunteer" if "intern" in str(ev.get("notes") or "").lower() else "volunteer"
        role = role if st_.count == 1 else role.replace("intern", "interns").replace("volunteer", "volunteers")
        st.markdown(f"<strong>How to fix:</strong> {st_.count} more {role} needed"
                    + (f" (the entry says: {html.escape(helpers)})" if helpers else "")
                    + ". The volunteer team fills spots in HandsOn Connect (Roundup counts those once they're back "
                      "in the source), or offers the urgent ones to volunteers free then, who pick them up on Home.",
                    unsafe_allow_html=True)
    elif planner and st_.rule_id == "need_horse":
        st.markdown(f"<strong>How to fix:</strong> {st_.count} more horse{'s' if st_.count != 1 else ''} needed. "
                    "The Horses tab on the Equestrian page shows which horses are free.", unsafe_allow_html=True)
    if ski_more:
        ski_cover.details(ctx, ev, key, fit)  # its problems and checks, then Who could cover (best fit first)
    label, url = sheet_link(ev)
    if url:
        st.link_button(label, url, icon=":material/open_in_new:", key=wkey("sheet", key, ev["event_id"]))


def kind_line(ev, cals) -> str:
    """Details' line beside the calendar chips: department · kind of booking. A department the chips already
    name is left out ("Equestrian · individual lesson" beside the Equestrian chip read "Equestrian Equestrian")."""
    dept = str(ev.get("department") or "")
    named = {calendars.label(k).casefold() for k in cals}
    return " · ".join(x for x in (dept if dept.casefold() not in named else "", type_label(ev)) if x)


MARK_OUT_SKIP = ("time off", "banner", "meeting")  # nothing to cover: time off, a day's banner, a meeting


def mark_out_ids(ctx: Context, ev) -> list[str]:
    """Who Details offers "Mark … out" for, to a role that assigns: each person on staff on this booking (never a
    volunteer: the volunteer team covers their spots), while it hasn't ended. The link opens Someone called out
    (views/callout.py) on them and the day, to mark them out of every shift then at once and find who could
    cover each. Someone who said they can't make it is off the booking already (planning._apply_declines)."""
    if not ctx.can("assignments") or PAGES.get("callout") is None:
        return []
    if str(ev.get("status") or "") == "cancelled" or str(ev.get("event_type") or "") in MARK_OUT_SKIP:
        return []
    from .todo import now_for
    if pd.Timestamp(ev["end"]) <= pd.Timestamp(now_for(ctx.snap.mode, today(ctx))):
        return []  # over: there is nothing left to miss
    staff = ctx.snap.staff
    if staff is None or staff.empty:
        return []
    listed = set(staff.loc[staff["role"] != "volunteer", "staff_id"].astype(str))  # callout.people_list's people
    vols = set(ctx.volunteer_ids)
    return [s for s in dict.fromkeys(str(x) for x in (ev.get("staff") or [])) if s in listed and s not in vols]


def _mark_out_links(ctx: Context, ev, key: str) -> None:
    """ "Mark Pat E. out" for each person mark_out_ids gives, side by side, wrapping between links (one box, so a
    booking with more or fewer people never shifts what is under it)."""
    ids = mark_out_ids(ctx, ev)
    if not ids:
        return
    day = max(pd.Timestamp(ev["start"]).date(), today(ctx)).isoformat()
    with st.container(horizontal=len(ids) > 1, gap="small", key=f"rb_markout_{wkey(key, ev['event_id'])}"):
        for sid in ids:
            name = people.short_name(ctx.staff_name(sid))
            # No help= : Streamlit draws a page link with help twice (one copy 0 by 0), so a reader met it twice.
            st.page_link(PAGES["callout"], label=f"Mark {name} out", icon=":material/person_off:",
                         query_params={"person": sid, "day": day})


def _booking_actions(ev, ctx: Context, key: str) -> None:
    """Details' ways to act on a booking: for a role that assigns, a button per need a pick fills, worded by it
    ("Find an instructor", "Find someone to take Wren G.'s place", "Find another room", "Find a horse"), each
    opening the Assign pop-up on it (views/fill.py); a booking that needs nothing gets none (Wave 22: no "Assign
    someone or something"; Change this booking changes who is on it), but a lodge stay keeps "Assign a room". Never on
    time off, a closure, a banner, a meeting, an estimate or a booking over before today (fill.fillable). Then
    Offer this shift (left out when What to do already asks the volunteer team), and Mark … out. Each a callback:
    one run."""
    from .views import assign as assign_view
    from .views import fill
    if fill.fillable(ctx, ev):
        found = fill.needs_here(ctx, ev)
        eid = str(ev["event_id"])
        lodge = str(ev.get("event_type") or "") == "lodge stay"
        if found or lodge:
            with st.container(horizontal=True, gap="small", vertical_alignment="center",
                              key=f"rb_fill_btns_{wkey(key, eid)}"):
                for i, n in enumerate(found):
                    k = wkey("fill", key, eid, i)
                    st.button(fill.button_words(ctx, n), key=k, icon=fill.BUTTON_ICONS[n["kind"]],
                              on_click=assign_view._open_assign,
                              args=(eid, fixes.FORM_KIND[n["kind"]], n["replaces"], n["why"]))
                    name_button(k, f"{fill.button_words(ctx, n)}: {ev['title']}")
                if not found:  # a lodge stay with nothing missing: its room may still be picked
                    k = wkey("fill", key, eid, "any")
                    st.button("Assign a room", key=k, icon=":material/meeting_room:",
                              on_click=assign_view._open_assign, args=(eid, "room"))
                    name_button(k, f"Assign a room: {ev['title']}")
    from .views import edit
    if edit.can_change(ctx, ev):  # every field at once, with everyone's day beside it
        k = wkey("edit", key, ev["event_id"])
        st.button("Change this booking", key=k, icon=":material/edit_calendar:", on_click=edit.open_edit,
                  args=(str(ev["event_id"]),))
        name_button(k, f"Change this booking: {ev['title']}")
    from . import offers
    can_offer = [k for k, _ in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)]
    if can_offer and can_offer[0] == "volunteers":
        from .views import details
        if details.volunteer_ask_in_todo(ctx, ev):  # What to do drew the ask already: never a second copy
            can_offer = []
    if can_offer and PAGES.get("needs") is not None and pd.Timestamp(ev["start"]) >= pd.Timestamp(today(ctx)):
        # To the people who could take it, at the top of their Home (Open needs opens the offer pop-up). A volunteer
        # spot from a program manager or Leadership is asked of the volunteer team, whose yes sends it out.
        st.page_link(PAGES["needs"], label=rstore.ASK_TEAM if rstore.needs_sign_off(ctx.view.role, can_offer[0])
                     else "Offer this shift to volunteers" if can_offer[0] == "volunteers"
                     else "Offer this shift to people", icon=":material/campaign:",
                     query_params={"offer": str(ev["event_id"])})
    _mark_out_links(ctx, ev, key)


def event_detail(ev, ctx: Context, key: str = "", fit: bool = False) -> None:
    """Full details for one booking: views/details.draw, the same Details whichever page opened it (status line,
    What to do, the facts, History in Roundup, the buttons). `fit`: shown on its own, so a booking that needs someone
    gets its best fit first; False in a list of several."""
    from .views import details
    details.draw(ctx, ev, key=key, page=(st.session_state.get(details.DIALOG) or {}).get("page", ""), fit=fit)


def volunteering_words(ev, ctx: Context, listed: list[str]) -> str:
    """The Volunteering row of an event's details: the volunteers on it (first name and initial where the
    rules allow it, otherwise a count), anyone who picked up a spot in Roundup included, then how many are
    still needed, counted as Open needs counts them (needs.needs_of): a spot picked up in Roundup is filled,
    one given back is open again."""
    from . import needs as needs_mod
    on = [v for v in listed if not v.endswith("needed")]
    added = planning.volunteers_added(ev)
    still = sum(n for kind, n, _ in needs_mod.needs_of(ev) if kind == "volunteers")
    if ctx.volunteer_names_ok:
        bits = list(dict.fromkeys([people.short_name(v) for v in on] + [person_words(ctx, sid) for sid in added]))
    else:
        bits = [f"{len(on) + len(added)} confirmed"] if on or added else []
    return ", ".join(bits + ([f"{still} needed"] if still else []))


def plan_items(ev, ctx: Context) -> list[dict]:
    """What Roundup's own plans say about an event, each a dict: "status", "words", and for an assignment its row
    ("row": what Undo takes back; None for the duty itself, a change request or an answer). Assignments (drafts only
    for a role that can publish them), the duty itself, and change requests waiting on Salesforce's admin."""
    out: list[dict] = []
    plans = ctx.plans

    def add(status: str, words: str, row: dict | None = None) -> None:
        out.append({"status": status, "words": words, "row": row})
    eid = str(ev["event_id"])
    if ev["source"] == planning.SOURCE:
        status = "draft" if planning.is_draft(ev) else "published"
        add(status, "A Roundup duty" + (", not published yet" if status == "draft" else ", published")
            + ("" if ev["staff"] else " · still needs someone"))
    if not plans.assignments.empty:
        mine = plans.assignments[plans.assignments["event_id"] == eid]
        stale = {m["id"] for m in ctx.stale_moves} if (mine["kind"] == planning.MOVE).any() else set()
        for a in mine.to_dict("records"):
            tail = " (draft, not published)" if a["status"] == "draft" else " (published)"
            old = "" if planning.blank(a.get("replaces")) else str(a["replaces"])
            if a["kind"] == planning.MOVE:  # a new time, from a fix on Conflicts
                span = planning.span_of(a["value"])
                new = (f"{span[0]:%a %b} {span[0].day} · {rules.fmt_range(span[0], span[1])}" if span
                       else str(a["value"]))
                if int(a["id"]) in stale:
                    add("request", f"Not moved to {new}: its time changed in {source_name(ev['source'])} "
                                   "after the move was planned, so that time stands")
                else:
                    add(a["status"], f"Moved to {new} in Roundup" + tail, a)
                continue
            if a["kind"] == planning.VOLUNTEERS_NEEDED:  # Change this booking: how many volunteers it asks for
                n = str(a["value"])
                add(a["status"], f"{n} volunteer{'' if n == '1' else 's'} needed (was {old or 'none'}), changed in "
                                 "Roundup" + tail, a)
                continue
            if planning.taken_off(a["kind"]):  # Change this booking: taken off, nobody in their place
                base = planning.taken_off(a["kind"])
                gone = person_words(ctx, a["value"]) if base == "staff" else ctx.resource_name(a["value"])
                add(a["status"], f"{gone[:1].upper()}{gone[1:]} taken off in Roundup" + tail, a)
                continue
            if a["kind"] == planning.VOLUNTEER:  # a volunteer who picked up a spot: counted, named only where allowed
                sid = str(a["value"])
                who_ = (people.short_name(ctx.staff_name(sid)) if ctx.volunteer_names_ok and sid in ctx._names
                        else "a volunteer")
                add(a["status"], f"{who_[:1].upper()}{who_[1:]} picked up a volunteer spot" + tail)
                continue
            name = (lambda sid: person_words(ctx, sid)) if a["kind"] == "staff" else ctx.resource_name
            what = name(a["value"]) + (f" instead of {name(old)}" if old else "")
            kind = {"staff": "", "horse": "horse ", "room": "room ", "vehicle": "vehicle ",
                    "equipment": "equipment "}.get(a["kind"], "")
            line = f"{kind}{what} assigned" + tail
            add(a["status"], line[:1].upper() + line[1:], a)
    if not plans.change_requests.empty:
        cr = plans.change_requests
        hits = cr[(cr["target_record_id"].astype(str).isin([eid, str(ev["source_id"])]))
                  & ~cr["status"].isin(["Rejected", "Withdrawn", "Done"])]
        for r in hits.to_dict("records"):  # in Prepare files' words: where the request is now
            state = "waiting to go" if r["status"] == "Proposed" else "sent, waiting on Salesforce's admin"
            add("request", f"Change request: {r['type']} ({state})")
    for r in planning.answers_on(plans, eid):
        add("published", answer_line(ctx, r))
    return out


def plan_lines(ev, ctx: Context) -> list[tuple[str, str]]:
    """What Roundup's own plans say about an event, as (status, words) (plan_items without the rows)."""
    return [(it["status"], it["words"]) for it in plan_items(ev, ctx)]


def _undoable(ctx: Context, row: dict | None) -> bool:
    """May this role take back this assignment from Details (Undo)? A change a planner made (a person, a horse, a
    room, a vehicle or equipment put on it, a new time): never someone's own pick-up of an offered shift, which is
    theirs to give back, nor a volunteer's spot, nor a person put on a booking whose offers were then closed as
    filled (the people asked were told "Filled", and Undo couldn't open their offers again), nor a lower volunteer
    count on a booking whose volunteer offer or ask was then closed as filled, for the same reason. Lodge & operations
    (right "places" without "assignments") takes back only a move of a room or a vehicle that its role made."""
    if row is not None and ctx.store is not None and not ctx.can("assignments") and ctx.can("places"):
        return (row.get("kind") in rstore.PLACE_KINDS
                and rstore.can(str(row.get("created_by_role") or ""), "places")
                and not rstore.can(str(row.get("created_by_role") or ""), "assignments"))
    return (row is not None and ctx.store is not None and ctx.can("assignments")
            and row.get("kind") != planning.VOLUNTEER
            and rstore.can(str(row.get("created_by_role") or ""), "assignments")
            and not (row.get("kind") == "staff"
                     and str(row.get("event_id")) in getattr(ctx, "filled_offer_events", set()))
            and not (row.get("kind") == planning.VOLUNTEERS_NEEDED and _lowered(row)
                     and str(row.get("event_id")) in getattr(ctx, "volunteer_offers_filled", set())))


def _lowered(row: dict) -> bool:
    """Did this volunteer count go down (value below the count it replaced)? True when either can't be read."""
    try:
        return int(float(str(row.get("value")))) < int(float(str(row.get("replaces"))))
    except (TypeError, ValueError):
        return True


def undo_words(ctx: Context, row: dict, title: str) -> str:
    """What Undo did, in place: "Undone: Pat E. is back on AR - Afternoon Group, in place of Sky L.", "Undone: Sky
    L. is off AR - Afternoon Group again.", "Undone: AR - Afternoon Group is back at 12:00 PM–12:30 PM.", or for a
    draft "Undone: the draft of Van 03 on Field trip is gone."."""
    kind, value = str(row.get("kind") or ""), str(row.get("value") or "")
    old = "" if planning.blank(row.get("replaces")) else str(row["replaces"])

    def name(x: str) -> str:
        return person_words(ctx, x) if kind == "staff" else ctx.resource_name(x)
    if kind == planning.MOVE:
        was = planning.span_of(old)
        back = f" is back at {rules.fmt_range(was[0], was[1])}" if was else " is back at its own time"
        return f"Undone: {title}{back}."
    if kind == planning.VOLUNTEERS_NEEDED:
        return f"Undone: {title} asks for {old or 'no'} volunteer{'' if old == '1' else 's'} again."
    if planning.taken_off(kind):
        base = planning.taken_off(kind)
        gone = person_words(ctx, value) if base == "staff" else ctx.resource_name(value)
        return f"Undone: {gone} is back on {title}."
    if row.get("status") == rstore.DRAFT:
        return f"Undone: the draft of {name(value)} on {title} is gone."
    if old:
        return f"Undone: {name(old)} is back on {title}, in place of {name(value)}."
    return f"Undone: {name(value)} is off {title} again."


def _undo_plan(ctx: Context, row: dict, title: str, where: str) -> None:
    """Undo beside a "Planned in Roundup" line (a callback): the assignment comes off (store.remove, through
    store.RIGHTS, in the audit log). A swap puts the person it replaced back by itself (planning.merge has nothing
    to lay over the booking any more), a move puts the booking back at its own time. Only the row as it was drawn
    (store.saved_row): one changed or taken back since is left alone, and it says there's nothing to undo; the line
    that said a save made it, and its Undo, go with it (assign.forget_undone)."""
    from .views import assign as assign_view
    words = undo_words(ctx, row, title)
    try:
        gone = ctx.store.remove("assignments", int(row["id"]), ctx.view.role, words.removesuffix("."),
                                expect=rstore.saved_row(row))
    except rstore.NotAllowed as e:
        assign_view.note(str(e), where, ok=False)
        return
    if not gone:
        assign_view.note(assign_view.NOTHING_TO_UNDO, where, ok=False)
        return
    assign_view.forget_undone([int(row["id"])])
    assign_view.note(words, where)


def plan_block(ev, ctx: Context, key: str = "") -> bool:
    """"Planned in Roundup" with Undo beside each line a role that assigns may take back (_undoable), in
    the decision rows' look (ui.action_button "undo"); what Undo did is said under the list. False, drawing nothing,
    for a role that may undo none of them (event_detail then draws the plain list)."""
    from .views import assign as assign_view
    items = plan_items(ev, ctx)
    where = f"plans-{wkey(key, ev['event_id'])}"
    said = st.session_state.get(assign_view.NOTES, {}).get(where)
    if not any(_undoable(ctx, it["row"]) for it in items) and not said:
        return False
    title = str(ev["title"])
    with st.container(key=f"rb_plans_{wkey(key, ev['event_id'])}"):
        # The heading and its lines in one box (rb_planlist_), whose own left edge is the one dotted line down all
        # of them: an edge on each line would stop between them, and beside a line's Undo.
        with st.container(key=f"rb_planlist_{wkey(key, ev['event_id'])}") if items else nullcontext():
            if items:
                st.markdown("<div class='rb-plans rb-plan-head'><strong>Planned in Roundup</strong></div>",
                            unsafe_allow_html=True)
            for it in items:
                badge = status_badge(it["status"]) if it["status"] != "published" else ""
                words = f"<div class='rb-plans rb-plan-line'>{badge}{html.escape(keep_together(it['words']))}</div>"
                # One Undo per change: one a save just made has its Undo beside the line that says so (show_said,
                # Change this booking's edit.show_said).
                from .views import edit as edit_view
                said_undo = {int(u[0]) for u in st.session_state.get(assign_view.UNDO, {}).values() if u}
                said_undo |= {int(i) for u in st.session_state.get(edit_view.UNDO, {}).values() if u for i in u[0]}
                if not _undoable(ctx, it["row"]) or int(it["row"]["id"]) in said_undo:
                    st.markdown(words, unsafe_allow_html=True)
                    continue
                aid = int(it["row"]["id"])
                with decision_row(words, f"plan-{wkey(key, aid)}"):
                    action_button("undo", "Undo", wkey("plan-undo", key, aid), f"Undo: {it['words']}",
                                  on_click=_undo_plan, args=(ctx, it["row"], title, where))
        assign_view.show_done(where)
    return True


# ---------------------------------------------------------------------------
# "✎ Changed in Roundup": a booking a published Roundup plan changed lately (planning.changes_on, for
# C.CHANGED_MARK_DAYS), marked on the Calendar, Home's timeline, My schedule and the program boards
# ---------------------------------------------------------------------------
CHANGED_MARK = "✎"
CHANGED_WORDS = "Changed in Roundup"
CHANGED_LABEL = f"{CHANGED_MARK} {CHANGED_WORDS}"


def changes(ctx, ev) -> list[tuple[str, str, str]]:
    """What published Roundup plans changed on this booking lately, newest first, as (what, when, role)
    (Context.changes); [] for a booking nothing changed, or a stand-in context that has no plans (some tests'). A
    booking a draft changes too is a draft first (dotted, "✎ Draft", for the roles that see drafts): no mark."""
    if planning.is_draft(ev):
        return []
    find = getattr(ctx, "changes", None)
    return find(ev) if callable(find) else []


def change_lines(ctx, ev) -> list[str]:
    """Each change in words with when it took effect, newest first: "Emery P. in place of Wren G. · 10:45 AM",
    "Moved from 12:00 PM · Mon Dec 21, 4:10 PM". A volunteer is never named ("A volunteer picked up a spot")."""
    return [" · ".join(x for x in (what, when_) if x) for what, when_, _ in changes(ctx, ev)]


COVER_LINKS = 3  # "Find cover: …" links under an approved time off before the rest are one "Open needs"


def where_it_shows(ctx: Context, event_ids, staff_ids=(), draft: bool = False,
                   cover: bool = False) -> list[tuple[str, str, dict, str]]:
    """Where a change just made shows, as links for the line that says it was made: (label, page, query, icon).
    "See it on the Calendar (Thu Dec 31)": the Calendar on the first booking's day. "Wren G.'s week": My schedule on
    that person's week (a role that plans; never a volunteer, whom its picker doesn't list). "Open needs": a booking
    still needs someone. A draft reaches nobody yet: the Calendar (where a role that publishes sees it, dotted) and
    "Review the draft" (Assignments → Drafts). Only the pages this run has (PAGES).

    `cover` (time off just approved): each booking it leaves short of an instructor or staff, and that this role may
    offer, gets "Find cover: <title>", opening its Who could cover on Open needs (?offer=), up to COVER_LINKS of
    them; the rest are the one "Open needs" link."""
    evs = [ctx.by_id[i] for i in dict.fromkeys(str(i) for i in event_ids) if i in ctx.by_id]
    if not evs:
        return []
    day = min(pd.Timestamp(e["start"]) for e in evs).date()
    out: list[tuple[str, str, dict, str]] = []
    if PAGES.get("calendar") is not None:
        out.append((f"See it on the Calendar ({keep_together(f'{day:%a %b} {day.day}')})", "calendar",
                    {"day": day.isoformat()}, ":material/calendar_month:"))
    if draft:
        if PAGES.get("assign") is not None:
            out.append(("Review the draft", "assign", {"tab": "drafts"}, ":material/edit_note:"))
        return out
    if role_plans(ctx.view.role) and PAGES.get("my") is not None:
        for sid in dict.fromkeys(str(s) for s in staff_ids):
            if sid and sid in ctx._names and sid not in ctx.volunteer_ids:
                who_ = keep_together(people.short_name(ctx.staff_name(sid)))
                out.append((f"{who_}'s week", "my", {"person": sid, "day": day.isoformat(), "span": "week"},
                            ":material/date_range:"))
    if PAGES.get("needs") is None:
        return out
    short = [e for e in evs if ctx.needs_of(e)]
    if cover:
        from . import offers  # imported here, not at the top: offers reads needs, which reads this module's peers
        for e in [e for e in short if any(k in ("instructor", "staff") and rstore.can_offer(ctx.view.role, k)
                                          for k, _ in offers.offerable(e))][:COVER_LINKS]:
            start = pd.Timestamp(e["start"])
            out.append((keep_together(f"Find cover: {e['title']}"), "needs",
                        {"offer": str(e["event_id"]), "day": start.date().isoformat()}, ":material/person_search:"))
            short.remove(e)
    if short:
        out.append(("Open needs", "needs", {"day": day.isoformat()}, ":material/person_search:"))
    return out


def draw_links(links, key: str) -> None:
    """where_it_shows' links in a row under the line that says what was done, wrapping between links."""
    links = [x for x in links if PAGES.get(x[1]) is not None]
    if not links:
        return
    with st.container(horizontal=True, gap="small", key=f"rb_shows_{wkey(key)}"):
        for label, page, query, icon in links:
            st.page_link(PAGES[page], label=label, icon=icon, query_params=query)


def name_or_someone(ctx: Context, staff_id, short: bool = True) -> str:
    """A person's name (first name and initial when `short`), or "someone" for an id Roundup doesn't know
    (a person no longer on the shared calendars, say): a raw id is never shown."""
    sid = str(staff_id)
    if sid not in ctx._names:
        return "someone"
    return people.short_name(ctx.staff_name(sid)) if short else ctx.staff_name(sid)


def person_words(ctx: Context, staff_id) -> str:
    """A person as a shared page may name them: staff in full; a volunteer (one who picked up a spot in
    Roundup, say) by first name and initial where the rules allow it (ctx.volunteer_names_ok), otherwise
    "a volunteer"; "someone" for an id Roundup doesn't know."""
    sid = str(staff_id)
    if sid in ctx.volunteer_ids:
        return people.short_name(ctx.staff_name(sid)) if ctx.volunteer_names_ok else "a volunteer"
    return name_or_someone(ctx, sid, short=False)


def answer_line(ctx: Context, row: dict) -> str:
    """'Pat E. can't make it · note: “…”' or 'Pat E. confirmed'. A volunteer is named only where the
    rules allow it (ctx.volunteer_names_ok); an id Roundup doesn't know is "Someone". The note is for
    planners (the "confirmations" right) only: every other role sees that the person can't make it, never
    what they wrote."""
    sid = str(row["staff_id"])
    if sid in ctx.volunteer_ids and not ctx.volunteer_names_ok:
        who_ = "A volunteer"
    else:
        who_ = name_or_someone(ctx, sid)
        who_ = who_[:1].upper() + who_[1:]
    if row["state"] != "declined":
        return f"{who_} confirmed"
    note = "" if row.get("note") is None or pd.isna(row.get("note")) else str(row["note"]).strip()
    if not ctx.can("confirmations"):
        note = ""
    return f"{who_} can't make it (said so in Roundup)" + (f" · note: “{note}”" if note else "")


def wkey(*parts) -> str:
    """Short, unique widget key from any values."""
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _md(text: str) -> str:
    """Escape Markdown control characters in data shown via st.markdown."""
    return (html.escape(str(text), quote=False).replace("*", "\\*").replace("_", "\\_").replace("#", "\\#")
            .replace("[", "\\[").replace("$", "\\$"))


ZWSP = "\u200b"  # a zero-width space: a place a line may wrap, never seen or read out
_SLASH = re.compile(r"(?<=[^\W\d_]{3})/(?=[^\W\d_]{3})")
_TIME = re.compile(r"(?<=\d) (?=[AP]M\b)")


def soft_breaks(text: str, mark: str = "<wbr>") -> str:
    """Where a line of names and times may wrap: after a slash between names ("Camps/Community/Education",
    which Chrome otherwise keeps whole and splits mid-word in a narrow box), never inside a time ("8:30 AM"
    keeps its space unbroken). For HTML already escaped, a <wbr> after each such slash; for a plain label (an
    expander, a button, a tab) pass mark=ZWSP. Only between words of three letters or more: a date (12/19)
    and a short pair (AM/PM, N/A) keep their slash."""
    return _TIME.sub("\u00a0", _SLASH.sub("/" + mark, str(text)))


NBSP = "\u00a0"  # a space a line never breaks at
WJ = "\u2060"  # a word joiner: no line break on either side of it, and nothing to see
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t|tember)?"
          r"|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
_KEEP = tuple((re.compile(p), r) for p, r in (
    (r"(?<=\d) (?=[AP]M\b)", NBSP),                                    # a time and its AM or PM: 9:30 AM
    (r"(?<=[\d¼½¾]) (?=h\b)", NBSP),                                   # hours and their h: 16.8 h, 8¾ h
    (rf"\b({_MONTH}) (?=\d)", r"\1" + NBSP),                           # a month and its day: Jan 11
    (r"(?<=\d), (?=\d{4}\b)", "," + NBSP),                             # a day and its year: 11, 2027
    (rf"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?={_MONTH}\b)", r"\1" + NBSP),  # a weekday and its date: Thu Dec 17
    (r"\b([A-Z][a-z]+) (?=[A-Z]\.(?![A-Za-z]))", r"\1" + NBSP),       # a first name and its initial: Sam R.
    (r"(?<=\S) (&|&amp;) (?=\S)", NBSP + r"\1" + NBSP),                # Ski & Snowboard, escaped or not
    (r" (?=[·–](?: |$))", NBSP),                                       # a line never starts with · or –
    (r"(?:(?<=\d)|(?<=[AP]M))–(?=\d)", "–" + WJ),                      # 6:45 PM–8:00 PM never breaks at its dash
))


def keep_together(text: str) -> str:
    """What a line must never be broken inside, joined by no-break spaces: a time and its AM or PM ("9:30 AM"),
    hours and their h ("16.8 h"), a range of times ("6:45 PM–8:00 PM", a word joiner after its dash), a date ("Thu
    Dec 17", "Jan 11, 2027"), a first name and its initial ("Sam R."), "Ski & Snowboard", and the word before a "·"
    or "–" (so no line starts with one). The words still wrap between those. For plain text or HTML already escaped
    (it never touches a tag's or an entity's own characters)."""
    out = str(text)
    for pattern, repl in _KEEP:
        out = pattern.sub(repl, out)
    return out


def keep_times(text: str) -> str:
    """keep_together, but a range of times may wrap after its dash ("12:45 PM–" then "2:00 PM"), each time whole:
    for a narrow column (Details' rows on a phone with large text), where a whole range is wider than the line."""
    return keep_together(text).replace("–" + WJ, "–" + ZWSP)


_COUNTS = tuple((re.compile(p), r) for p, r in (
    (r"(?<![\d:.,/])\b(\d{1,4}) (?=[a-z])", r"\1" + NBSP),                     # a count and its noun: 2 riders
    (r"\b([A-Z][A-Za-z]{1,15}) (\d{1,3})\b(?![:.,/]?\d)", r"\1" + NBSP + r"\2"),  # a name and its number: Session 1
))


def keep_counts(text: str) -> str:
    """A board cell's words (programs._cell) with each count kept with its noun ("2 riders", "1 volunteer") and a
    name with the number that ends it ("Winter Session 1", "Van 12"), so a narrow cell never leaves a number or a
    word alone on a line. On top of keep_together."""
    out = keep_together(text)
    for pattern, repl in _COUNTS:
        out = pattern.sub(repl, out)
    return out


def page_title(name: str, visible: str = "") -> str:
    """The page's one h1: the page name (for screen readers and their list of headings, hidden on
    screen) followed by the visible title, if any. Returned as HTML for st.markdown. A visible title that
    is the page name is said once ("Assignments", not "Assignments: Assignments")."""
    hidden = f"<span class='rb-sr'>{html.escape(name)}{': ' if visible else ''}</span>"
    if not visible:
        return f"<h1 class='rb-sr'>{html.escape(name)}</h1>"
    if visible == name:
        return f"<h1>{html.escape(visible)}</h1>"
    return f"<h1>{hidden}{html.escape(visible)}</h1>"


def show_title(name: str, visible: str = "") -> None:
    st.markdown(page_title(name, visible), unsafe_allow_html=True, anchors=False)


def help_button(page: str) -> None:
    """The page's Help pop-over: what it answers, what to do, where the data comes from, the color key."""
    from . import help as page_help  # help.py imports ui, so not at the top
    page_help.button(page)


def plural(n: int, one: str, many: str | None = None) -> str:
    """'1 event', '2 events'; give `many` when adding an s isn't right ('1 person', '3 people')."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


def name_button(key: str, name: str) -> None:
    """A spoken name for a button whose visible label is short and repeated ("Details"), so a screen
    reader's list of buttons says which one it is. footer() writes the names out once per run."""
    safe = re.sub(r"[^a-zA-Z0-9_-]", "-", key.strip())  # the class Streamlit gives the button's box
    st.session_state.setdefault("_rb_btn_names", {})[safe] = name


# Roundup's decisions, one look on every page: kind -> (button type, icon). Saying yes (Approve, Publish,
# Confirm, Pick it up) is primary; saying no (Decline, Discard, No thanks) is secondary, never red; a quiet
# partner that takes something back or leaves it for later (Withdraw, Reopen, I can make it after all, Decide
# later) is tertiary. The same verb has the same icon everywhere.
ACTIONS = {
    "approve": ("primary", ":material/check:"),
    "publish": ("primary", ":material/publish:"),
    "confirm": ("primary", ":material/check:"),
    "pick_up": ("primary", ":material/add_circle:"),
    "decline": ("secondary", ":material/close:"),
    "discard": ("secondary", ":material/delete:"),
    "undo": ("tertiary", ":material/undo:"),
    "later": ("tertiary", ":material/schedule:"),
}
# The first words of each decision's label and the kind it is drawn as (tests/test_actions.py holds every page
# to it): an Approve looks like every other Approve.
ACTION_WORDS = {"Approve": "approve", "Publish": "publish", "Assign and publish": "publish", "Confirm": "confirm",
                "Pick it up": "pick_up", "Pick": "pick_up", "Decline": "decline", "No thanks": "decline",
                "Discard": "discard",
                "Withdraw": "undo", "Reopen": "undo", "Undo": "undo", "I can make it after all": "undo",
                "Decide later": "later", "Not now": "later"}


def action_button(kind: str, label: str, key: str, spoken: str = "", **kwargs) -> bool:
    """One of Roundup's decisions (ACTIONS), drawn the same way on every page: the same kind of button, icon,
    size and words for the same verb. Pass the change as an `on_click` callback that says what it did in the
    row's own place (assign.note, answer.say): a click is one run, with no second question and no toast, and a
    quiet partner (Withdraw, Reopen) undoes it. In a row of several, the yes comes first, then the no, then
    the quiet one. `spoken`: the name a screen reader gives it ("Approve: Pat E., time off Mon Jan 4")."""
    kind_type, icon = ACTIONS[kind]
    clicked = st.button(label, key=key, type=kind_type, icon=icon, **kwargs)
    if spoken:
        name_button(key, spoken)
    return clicked


# The widths of a row that waits for a yes or a no: its words, then Approve and Decline side by side at the
# right, the same on every page, so the buttons line up from one list to the next.
DECISION_COLUMNS = [5, 2.6]


def decision_row(words_html: str, key: str):
    """A row that waits for a decision: `words_html` on the left; returns the place for its buttons (or for
    the line that says why there are none), at the right and side by side, wrapping between buttons on a
    narrow screen. Team availability and Assignments draw their approvals with it, so they line up."""
    words, acts = st.columns(DECISION_COLUMNS, vertical_alignment="center", gap="small")
    words.markdown(words_html, unsafe_allow_html=True)
    return acts.container(horizontal=True, gap="small", vertical_alignment="center", horizontal_alignment="right",
                          key=f"rb_decide_{key}")


def field_width(px: int):
    """A field's width in a row of fields (field_row): `px` at the default text size, grown with the text
    (text_scale), so a picked choice, which can't wrap, shows whole; the whole width on a phone."""
    return "stretch" if is_phone() else round(px * text_scale())


def field_row(key: str, *, outer: bool = False):
    """A row of fields that wraps onto another line where it is too narrow, never cutting a field (each as wide as
    field_width makes it). The outer row (`outer=True`) takes the page's width; a row inside it is as wide as its
    fields and wraps as one piece (From and To stay together). On a phone, one field a line."""
    if is_phone():
        return st.container(key=key)
    return st.container(key=key, horizontal=True, gap="small", vertical_alignment="bottom",
                        width="stretch" if outer else "content")


def _heading(level: int, text: str, style: str) -> None:
    # Streamlit gives every heading an id of its own (from its words), so a link on the page jumps to a
    # marker drawn just before the heading instead (`anchor_marker`).
    cls = f"rb-h{level} {style}".strip()
    st.markdown(f"<h{level} class='{html.escape(cls, quote=True)}'>{html.escape(text)}</h{level}>",
                unsafe_allow_html=True, anchors=False)


def section(text: str, style: str = "") -> None:
    """A section heading (h2) in the size the pages use for sections."""
    _heading(2, text, style)


def subsection(text: str, style: str = "") -> None:
    """A heading inside a section (h3), so the headings a screen reader lists never skip a level."""
    _heading(3, text, style)


def anchor_marker(anchor: str) -> None:
    """A place a link on the page (href='#anchor') jumps to: draw it just before the heading it is for.
    It takes no room, and lands with the heading clear of the top bar."""
    st.markdown(f"<div id='{html.escape(anchor, quote=True)}' class='rb-anchor' tabindex='-1'></div>",
                unsafe_allow_html=True)


def card_flag(status: str) -> str:
    """The letter in an event card's widget key that sets its outline (see the evb- CSS rules): "p" on hold or
    requested (striped, a solid edge), "d" a draft or an estimate (dotted), "x" cancelled, "c" otherwise."""
    if status == "cancelled":
        return "x"
    if status in ("draft", "estimate"):
        return "d"
    return "p" if status in C.PENDING_STATUSES else "c"


STATUS_FLAGS = {readiness.NO_INSTRUCTOR: "sr", readiness.NEEDS: "so", readiness.READY: "sg",
                readiness.UNKNOWN: "su", readiness.CANCELLED: "sx"}


def status_flag(st_: readiness.Status | None, conflict: bool = False) -> str:
    """The status part of an event card's widget key ('sr' red … 'sn' no chip), plus 'k' for a conflict.
    The evb- CSS rules color the card from it, so every page shows a status the same way."""
    flag = STATUS_FLAGS.get(st_.key, "su") if st_ is not None and st_.applies else "sn"
    return flag + ("k" if conflict else "")


def status_chip(st_: readiness.Status | None, conflict: bool = False) -> str:
    """The status as a pill (icon and words, never color alone), plus a conflict pill. HTML."""
    out = ""
    if st_ is not None and st_.applies:
        # A real space after the mark (cp3a #56: "✕No instructor" where the pill's own gap doesn't reach, a copy, a
        # reader's text); inside the pill the gap still sets it, the space adds nothing.
        out += (f"<span class='rb-st rb-st-{st_.key}'><span aria-hidden='true'>{html.escape(st_.icon)}</span> "
                f"{html.escape(st_.label)}</span>")
    if conflict:
        out += " <span class='rb-st rb-st-conflict'><span aria-hidden='true'>\u26a0\ufe0e</span> Conflict</span>"
    return out


def card_text(ev, ctx: Context, *, when: str = "", names: bool = False, sep: str = " · ",
              named: bool = False) -> str:
    """time · program · status · instructor · participants · volunteers · place, plus "⚠ Conflict".
    `names`: list confirmed volunteers by name where the rules allow it (Day, Agenda, details). `named`: the
    program said in words ("Archery · Morning Group", readiness.named_title), for Home's pictures and rows; the
    Calendar, the boards and Details keep the booking's own title."""
    st_ = ctx.status(ev)
    bits = readiness.card_bits(ev, who(ev, ctx), st_, vol_names=names and ctx.volunteer_names_ok, when=when,
                               roster=ctx.roster, named=named)
    if ev["event_id"] in ctx.conflict_ids:
        at = (2 if when else 1) + int(st_.applies)
        if st_.applies and st_.key == readiness.READY and at - 1 < len(bits) and bits[at - 1] == st_.chip:
            # Never Ready beside a conflict (cp3a #14): one status, the conflict, as the week boards and the chips
            # count it (programs._card_label, calendar_view.chip_kinds).
            bits[at - 1] = "⚠︎ Conflict"
        else:
            bits.insert(min(len(bits), at), "⚠︎ Conflict")
    return sep.join(bits)


def style_chart(chart):
    """Text size and font from the accessibility settings, for any Altair chart.

    Call it before the chart's own configure_* calls: Altair's configure() starts the config afresh."""
    s = settings()
    k = s.scale
    if s.readable:
        chart = chart.configure(font=access.READABLE_FONT)
    return (chart.configure_axis(labelFontSize=round(11 * k), titleFontSize=round(12 * k))
            .configure_legend(labelFontSize=round(12 * k), titleFontSize=round(12 * k))
            .configure_title(fontSize=round(15 * k), subtitleFontSize=round(12 * k)))


def expander_label(ev: dict, ctx: Context, several_days: bool = False) -> str:
    """One booking's row in a list of them (event_expanders): its problem first, in the card's icon and words, then
    its time, title and who teaches it, and "⚠︎ Conflict". In a list that spans more than one day (Find's horse, room
    or vehicle: "Van 12 · coming up"), each row leads with its day: "Wed Dec 30 · 8:00 AM · ..." (cp2 #29)."""
    time_part = "All day" if ev["all_day"] else rules.fmt_time(ev["start"])
    if several_days:
        start = pd.Timestamp(ev["start"])
        time_part = f"{keep_together(f'{start:%a %b} {start.day}')} · {time_part}"
    status = "" if ev["status"] == "confirmed" else f"{status_text(ev['status'])} · "
    # The program in words, as Details' heading says it ("Archery · Morning Group", never "AR - Morning Group").
    label = f"{status}{time_part} · {_md(title_words(ev, ctx))}"
    crew = [ctx.staff_name(s) for s in ev["staff"] if s not in ctx.volunteer_ids]
    if crew and ev["event_type"] in C.PROGRAM_EVENT_TYPES:
        # A list of same-time lessons is told apart by who is teaching each.
        label += f" · {_md(', '.join(crew[:2]))}" + (f" +{len(crew) - 2}" if len(crew) > 2 else "")
    st_ = ctx.status(ev)
    if st_ is not None and st_.applies and st_.problem:
        # The problem first, in the same icon and words as the card (✕ No instructor, ! Needs 2 vols).
        label = f"**{st_.chip}** · {label}"
    if ev["event_id"] in ctx.conflict_ids:
        label += " · ⚠︎ Conflict"
    return label


def event_expanders(events: pd.DataFrame, ctx: Context, key: str, limit: int = 150) -> None:
    several = (not events.empty
               and events["start"].map(lambda s: pd.Timestamp(s).date()).nunique() > 1)
    for ev in events.head(limit).to_dict("records"):
        with st.expander(expander_label(ev, ctx, several)):
            event_detail(pd.Series(ev), ctx, key=key)
    if len(events) > limit:
        st.caption(f"Showing the first {limit} of {len(events)}. Narrow the filters to see the rest.")


# ---------------------------------------------------------------------------
# The day being looked at: one for Home, Calendar and Program schedules,
# kept in the address (?day=YYYY-MM-DD) so Back, refresh and shared links work.
# ---------------------------------------------------------------------------
DAY_KEY = "rb_day"
# Roundup opens on today (owner, Dec 26, 2026), by Utah's clock, never the server's (tests/test_today.py):
# - TODAY_KEY: the today the session's day last followed. While the day is still that today, the session hasn't
#   picked a day (the arrows, Today aside, a date picker, a week strip day, a link or an address with another day
#   all set DAY_KEY to something else), so after midnight in Utah its next run shows the new today.
# - HAD_KEY: a fresh visit whose address named a day gone by (a tab restored days later, a bookmark, an old link)
#   opens on today instead and offers that day once (had_day_line).
# - RUNS_KEY: full runs of this session so far (count_run, from context()), so a fresh visit is told apart from a
#   link followed inside the session, which opens any day, past days included.
TODAY_KEY = "_rb_day_today"
HAD_KEY = "_rb_day_had"
RUNS_KEY = "_rb_runs"


def count_run() -> None:
    """context() calls it first, once per full run."""
    st.session_state[RUNS_KEY] = st.session_state.get(RUNS_KEY, 0) + 1


def _fresh_visit() -> bool:
    """This session's first run, with no day of its own yet."""
    return DAY_KEY not in st.session_state and st.session_state.get(RUNS_KEY, 0) <= 1


def current_day(ctx: Context) -> date:
    """The day Home, the Calendar and Program schedules show: today unless the session picked another. A fresh
    visit never opens in the past (an address's day gone by is offered instead, had_day_line); a day to come in
    the address opens, so a shared link to it still works."""
    now = ctx.default_day
    asked = st.query_params.get("day")
    if asked and asked != st.session_state.get("_rb_day_qp"):
        fresh = _fresh_visit()
        st.session_state["_rb_day_qp"] = asked
        try:
            day = date.fromisoformat(asked)
        except ValueError:
            day = None
        if day is not None and fresh and day < now:
            st.session_state[HAD_KEY] = day
        elif day is not None:
            st.session_state[DAY_KEY] = day
    if DAY_KEY not in st.session_state or st.session_state[DAY_KEY] == st.session_state.get(TODAY_KEY):
        st.session_state[DAY_KEY] = now  # not picked: follows the clock past midnight
    st.session_state[TODAY_KEY] = now
    if HAD_KEY in st.session_state and st.session_state[DAY_KEY] != now:
        del st.session_state[HAD_KEY]  # the day changed: the offer has gone
    return st.session_state[DAY_KEY]


def _session_today() -> date:
    """The today current_day last saw (Utah's, or the sample's), else Utah's: never the server's own date."""
    return st.session_state.get(TODAY_KEY) or data.mountain_today()


def set_day(day: date) -> None:
    st.session_state[DAY_KEY] = day


def shift_day(days: int) -> None:
    st.session_state[DAY_KEY] = st.session_state.get(DAY_KEY, _session_today()) + timedelta(days=days)


def keep_day_in_address(day: date) -> None:
    """The address names the day only when it isn't today, so a bookmark or a tab reopened later opens on that
    day's today; another day stays in it, for Back, refresh and shared links."""
    iso = day.isoformat()
    st.session_state["_rb_day_qp"] = iso
    if day == st.session_state.get(TODAY_KEY):
        if "day" in st.query_params:
            del st.query_params["day"]
    elif st.query_params.get("day") != iso:
        st.query_params["day"] = iso


def day_words(day: date) -> str:
    """"Wed Dec 23", kept on one line."""
    return keep_together(f"{day:%a %b} {day.day}")


def _open_had(day: date) -> None:
    set_day(day)
    st.session_state.pop(HAD_KEY, None)


def had_day_line(ctx: Context, page: str) -> None:
    """Under a page's title, after a fresh visit opened on today in place of a day gone by: "You had Wed Dec 23
    open." and a quiet "Open Wed Dec 23" that goes there. Gone once the day changes or it is used."""
    had = st.session_state.get(HAD_KEY)
    if had is None or current_day(ctx) != ctx.default_day:
        return
    with st.container(key=f"rb_had_day_{page}", horizontal=True, vertical_alignment="center", gap="small"):
        st.caption(f"You had {day_words(had)} open.", width="content")
        # Drawn as the quiet partner of a decision (ACTIONS["undo"]: tertiary, undo's icon), since it takes back
        # opening on today; not a decision itself, so not ui.action_button (tests/test_actions.py).
        kind, icon = ACTIONS["undo"]
        st.button(f"Open {day_words(had)}", key=f"rb_had_open_{page}", type=kind, icon=icon, on_click=_open_had,
                  args=(had,), help="Go back to the day this address had open")


def today(ctx: Context) -> date:
    """Today in Mountain time (real data) or the sample's own "today"."""
    return data.mountain_today() if ctx.snap.mode == "real" else ctx.default_day


# ---------------------------------------------------------------------------
# Filtering helpers
# ---------------------------------------------------------------------------
def on_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    start = pd.Timestamp(day)
    return events[(events["start"] < start + pd.Timedelta(days=1)) & (events["end"] > start)]


def in_range(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    return events[(events["start"] < pd.Timestamp(last) + pd.Timedelta(days=1)) & (events["end"] > pd.Timestamp(first))]


def covered_dates(ctx: Context) -> tuple[date, date]:
    """The first and last day the snapshot covers. Outside them nothing is loaded, so every day would
    look free: date pickers stay inside."""
    return ctx.first_day, max(ctx.first_day, ctx.last_day)


def covered_help(ctx: Context) -> str:
    lo, hi = covered_dates(ctx)
    return f"The data covers {lo:%b} {lo.day}, {lo:%Y} to {hi:%b} {hi.day}, {hi:%Y}."


def keep_dates_inside(key: str, lo: date, hi: date) -> None:
    """Forget a remembered date choice that falls outside lo..hi (after a refresh moved the window)."""
    val = st.session_state.get(key)
    vals = val if isinstance(val, (list, tuple)) else [val]
    if any(isinstance(d, date) and not lo <= d <= hi for d in vals):
        del st.session_state[key]


_RANGE_DEFAULTS = "_rb_range_defaults"


def _range_default(ctx: Context, default_days: int, key: str = "") -> tuple[date, date]:
    """A date range's first choice: today (Utah's, or the sample's) and the `default_days` - 1 days after it, inside
    the dates covered. A range nobody changed follows the clock: after midnight its remembered choice, still the
    first choice of an earlier day, is forgotten, so it starts on the new today."""
    lo, hi = covered_dates(ctx)
    first = min(max(lo, ctx.default_day), hi)
    last = min(hi, first + timedelta(days=default_days - 1))
    if key:
        seen = st.session_state.setdefault(_RANGE_DEFAULTS, {})
        before = seen.get(key)
        if before is not None and before != (first, last) and key in st.session_state:
            kept = st.session_state[key]
            if isinstance(kept, (list, tuple)) and tuple(kept) == before:
                del st.session_state[key]
        seen[key] = (first, last)
    return first, last


def date_range_value(ctx: Context, default_days: int = 7, key: str = "") -> tuple[date, date]:
    """What date_range_input(..., key) gives this run, read before it's drawn, so a part of the page above it that
    follows its dates can be drawn first: the choice remembered under `key` while it's inside the dates covered,
    else the default range."""
    lo, hi = covered_dates(ctx)
    first, last = _range_default(ctx, default_days, key)
    if key:
        keep_dates_inside(key, lo, hi)
        picked = st.session_state.get(key)
        if isinstance(picked, (list, tuple)) and len(picked) in (1, 2):
            return picked[0], picked[-1]
    return first, last


def date_range_input(label: str, ctx: Context, default_days: int = 7, key: str = "") -> tuple[date, date]:
    lo, hi = covered_dates(ctx)
    first, last = _range_default(ctx, default_days, key)
    if key:
        keep_dates_inside(key, lo, hi)
    picked = st.date_input(label, value=(first, last), min_value=lo, max_value=hi, key=key, format="MM/DD/YYYY",
                           help=covered_help(ctx))
    if isinstance(picked, (list, tuple)):
        if len(picked) == 2:
            return picked[0], picked[1]
        if len(picked) == 1:
            return picked[0], picked[0]
    return first, last


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------
EXPORT_COLUMNS = ["title", "status", "department", "event_type", "program", "program_code", "start", "end",
                  "all_day", "location", "rooms", "vehicles", "equipment", "staff", "volunteers", "group_name",
                  "capacity", "booked", "spots_remaining", "waitlisted", "notes", "calendar", "source", "web_link",
                  "event_id"]


def export_frame(events: pd.DataFrame, ctx: Context) -> pd.DataFrame:
    """The events as a download holds them: a volunteer is never named, in any mode (counted in `volunteers`, the
    staff column names staff only), and the notes are the lines Details shows with volunteer names off
    (people.shown_notes), so nobody who said they can't make it is named back on. List columns stay lists."""
    out = events.copy()
    if out.empty:
        out["volunteers"] = pd.Series(dtype=int)
        return out
    vols, roster, plans = ctx.volunteer_ids, ctx.roster, ctx.plans
    recs = out.to_dict("records")
    out["volunteers"] = [len(readiness.volunteers_on(people.who(ev, roster))) + len(planning.volunteers_added(ev))
                         for ev in recs]
    out["notes"] = [people.shown_notes(ev, roster, False, plans=plans) for ev in recs]
    out["staff"] = [[s for s in (ids if isinstance(ids, (list, tuple)) else []) if s not in vols]
                    for ids in out["staff"]]
    return out


def downloads(events: pd.DataFrame, ctx: Context, name: str, key: str) -> None:
    """CSV and .ics of exactly what the page is showing, never naming a volunteer (export_frame)."""
    shown = export_frame(events, ctx)
    out = events_for_csv(shown)
    out["staff"] = shown["staff"].apply(lambda ids: "; ".join(ctx.staff_name(s) for s in ids))
    stamp = data.mountain_now().strftime("%Y%m%d")
    c1, c2, c3 = st.columns([1, 1, 3])
    c1.download_button("Download CSV", out[EXPORT_COLUMNS].to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-{name}-{stamp}.csv", mime="text/csv", key=f"csv-{key}", on_click="ignore",
                       help="The events in the current view and filters, as a spreadsheet.")
    c2.download_button("Download .ics", to_ics(events, f"{C.APP_NAME} – {name}", roster=ctx.roster,
                                               plans=ctx.plans).encode("utf-8"),
                       file_name=f"roundup-{name}-{stamp}.ics", mime="text/calendar", key=f"ics-{key}",
                       on_click="ignore", help="Import into Outlook or Google Calendar (a copy; it won't sync).")
    c3.caption(f"{plural(len(events), 'event')} in this view.")


# ---------------------------------------------------------------------------
# Dismissed rule hits (this browser session only)
# ---------------------------------------------------------------------------
def dismissed() -> set[str]:
    return st.session_state.setdefault("dismissed", set())


def dismiss(key: str) -> None:
    dismissed().add(key)


def restore(key: str) -> None:
    dismissed().discard(key)


def active_violations(ctx: Context, include_checks: bool = False) -> pd.DataFrame:
    """Conflicts (and checks) still open in the current view. Approved exceptions and hits marked "Not a
    problem" are listed on Conflicts only; one someone has "in hand" still counts."""
    v = ctx.scoped_violations
    if v.empty:
        return v
    v = v[~v["key"].isin(dismissed()) & ~v["severity"].isin(rules.QUIET)]
    return v if include_checks else v[v["severity"] == "conflict"]


CONFLICT_DAYS = 14  # views/conflicts.DAYS: the menu's count and Conflicts' "Next 14 days" count the same days


def decisions_due(ctx: Context, days: int = CONFLICT_DAYS) -> int:
    """Conflicts that are yours to decide (rulesettings.yours: the role that answers for the rule, a program
    manager on its own programs) and still need a decision (not in hand, not allowed, not cleared) over the
    Conflicts page's own dates: today and the next `days` - 1 days, as counts.open_conflicts counts them. The menu
    badge says this, so it matches the page's bottom line ("1 conflict is yours to decide in the next 14 days"); a
    hit another team decides and past days never count. A weekly hit (hours, days off) counts while any day of its
    week is in the dates."""
    lo, hi = covered_dates(ctx)
    first = min(max(lo, ctx.default_day), hi)
    last = min(hi, first + timedelta(days=days - 1))
    return len(counts_mod.open_conflicts(ctx.scoped_violations, ctx.by_id, ctx.snap.staff, first=first, last=last,
                                         to_decide=True, yours=(ctx.view.role, ctx.view.programs)))


# ---------------------------------------------------------------------------
# Calendars ("My calendars", like Outlook)
# ---------------------------------------------------------------------------
def cal_chip(key: str, text: str | None = None) -> str:
    """A colored pill naming a calendar (color plus a dot plus the name, never color alone)."""
    name = calendars.label(key) if text is None else text
    return (f'<span class="rb-cal rb-cal-{html.escape(key)}"><span class="rb-dot" aria-hidden="true"></span>'
            f'{html.escape(name)}</span>')


def cal_on() -> set[str]:
    """Calendars switched on. Kept for the whole browser session and shared by every page."""
    if "cal_on" not in st.session_state:
        st.session_state["cal_on"] = set(calendars.default_visible())
    return st.session_state["cal_on"]


def program_calendars(depts: list[str]) -> list[str]:
    """The calendars of these programs (config.DEPARTMENT_CALENDARS)."""
    return [C.DEPARTMENT_CALENDARS[d] for d in depts if d in C.DEPARTMENT_CALENDARS]


def _calendars_follow_programs(view: View) -> None:
    """When a program manager's programs change, "My calendars" (shared by Home and Calendar) switches to
    those programs' calendars; leaving the role puts the usual calendars back. Any calendar can still be
    switched on or off by hand afterwards."""
    applied = st.session_state.get("_rb_cal_programs")
    progs = tuple(view.programs)
    if progs and progs != applied:
        _set_cals(program_calendars(list(progs)) or calendars.default_visible())
        st.session_state["_rb_cal_programs"] = progs
    elif not progs and applied:
        _set_cals(calendars.default_visible())
        st.session_state.pop("_rb_cal_programs", None)


def _sync_cal(key: str) -> None:
    if st.session_state.get(f"calon_{key}"):
        cal_on().add(key)
    else:
        cal_on().discard(key)


def _set_cals(keys) -> None:
    on = cal_on()
    on.clear()
    on.update(keys)
    for k in C.CALENDARS:
        st.session_state[f"calon_{k}"] = k in on


def _only_cal(key: str) -> None:
    _set_cals([key])


def group_key(group: str | None) -> str:
    """The widget key of a master row: one per group of calendars, and "calall" for every calendar."""
    if group is None:
        return "calall"
    return "calgrp_" + "".join(c if c.isalnum() else "_" for c in group.lower()).strip("_")


def _set_group(keys: list[str], wkey: str) -> None:
    """A master row was ticked (turn every calendar under it on) or unticked (turn them all off)."""
    on = cal_on()
    if st.session_state.get(wkey):
        on.update(keys)
    else:
        on.difference_update(keys)
    for k in keys:
        st.session_state[f"calon_{k}"] = k in on


def how_many_on(n_on: int, total: int) -> str:
    """The state of a master row in words, so a part-on group is never shown by its box alone."""
    if n_on >= total:
        return "all on"
    if n_on == 0:
        return "all off"
    return f"{n_on} of {total} on"


def _master_row(label: str, keys: list[str], group: str | None, on: set[str]) -> bool:
    """A full-width row that turns a whole group on or off. Ticked when all are on, a dash when some are."""
    wkey = group_key(group)
    n_on = sum(k in on for k in keys)
    st.session_state[wkey] = n_on == len(keys)  # always follows the calendars under it
    # Plain words: a checkbox's label is also its spoken name, and markdown stars would be read out.
    st.checkbox(f"{label} · {how_many_on(n_on, len(keys))}", key=wkey, on_change=_set_group,
                args=(keys, wkey))
    return 0 < n_on < len(keys)


def calendar_counts(events: pd.DataFrame) -> dict[str, int]:
    counts: dict[str, int] = {}
    if "cals" in events.columns:
        for cs in events["cals"]:
            for k in cs:
                counts[k] = counts.get(k, 0) + 1
    return counts


def calendar_list(events: pd.DataFrame, title: str = "My calendars", columns: int = 1) -> set[str]:
    """Outlook-style calendar checklist, grouped, with a count for the current range.

    Each checkbox takes its calendar's color. Returns the calendars switched on. With columns > 1
    (a wide fold-out) the groups sit side by side, one group to a column, so the list stays short.
    """
    on = cal_on()
    counts = calendar_counts(events)
    st.markdown(f'<div class="rb-calhead">{html.escape(title)}</div>', unsafe_allow_html=True)
    mixed = []
    if _master_row("All calendars", list(C.CALENDARS), None, on):
        mixed.append(group_key(None))
    slots = st.container(key="calgrid").columns(columns, gap="medium") if columns > 1 else [st.container()]
    for i, (group, keys) in enumerate(calendars.groups().items()):
        with slots[i % len(slots)]:
            if _master_row(group, keys, group, on):
                mixed.append(group_key(group))
            for k in keys:
                wk = f"calon_{k}"
                if wk not in st.session_state:
                    st.session_state[wk] = k in on
                n = counts.get(k, 0)
                st.checkbox(f"{calendars.label(k)} ({n})", key=wk, on_change=_sync_cal, args=(k,))
    if mixed:
        # A dash in the box of a part-on group, as in Outlook (the words on the row say how many).
        st.html("<style>" + ", ".join(f".st-key-{m} label > span + div::after" for m in mixed)
                + " { content:''; position:absolute; left:22%; right:22%; top:calc(50% - 1.5px); height:3px;"
                  " border-radius:2px; background:var(--rb-heading); }</style>")
    st.button("Reset to default", key="cal_reset", on_click=_set_cals, args=(sorted(calendars.default_visible()),),
              type="tertiary", icon=":material/restart_alt:", help="Back to the calendars shown at first")
    return set(on)


# ---------------------------------------------------------------------------
# Event pop-up (one dialog for every page)
# ---------------------------------------------------------------------------
def nonce(name: str) -> int:
    """A counter for widget keys: bumping it gives a click-to-open widget a fresh, empty state."""
    return st.session_state.get(f"_rb_nonce_{name}", 0)


def bump(name: str) -> None:
    st.session_state[f"_rb_nonce_{name}"] = nonce(name) + 1


ASSIGN = "_rb_assign"  # the Assign pop-up (views/fill.py, views/assign._open_assign), routed by show_details


EDIT = "_rb_edit"  # Change this booking (views/edit.py, edit.open_edit), routed by show_details too


def open_details(ids, page: str, heading: str = "") -> None:
    st.session_state.pop(ASSIGN, None)  # one pop-up at a time: a booking clicked in the Assign pop-up opens here
    st.session_state.pop(EDIT, None)
    st.session_state["_rb_dialog"] = {"ids": list(ids), "page": page, "heading": heading}


def pop_up_open() -> bool:
    """Is Details or the Assign pop-up open? A page's own pop-up waits for them (Streamlit draws one at a time)."""
    return bool(st.session_state.get("_rb_dialog") or st.session_state.get(ASSIGN) or st.session_state.get(EDIT))


def _close_details() -> None:
    st.session_state.pop("_rb_dialog", None)
    from .views import assign as assign_view
    assign_view.forget_said()  # what a best fit saved in it said (with its Undo) goes with the pop-up


@st.dialog("Details", width="large", on_dismiss=_close_details)
def _details_dialog(ctx: Context, ids: list[str], heading: str) -> None:
    if st.session_state.get(ASSIGN) or st.session_state.get(EDIT):
        # A button here opened the Assign pop-up (or Change this booking) (views/fill.py): a click in a pop-up runs only the pop-up, and
        # Streamlit draws one at a time, so the page runs again and show_details draws it in Details' place.
        st.rerun()
    ctx = fresh(ctx)  # after a best fit saved here, the pop-up shows the schedule with it in
    # Each booking once: a hidden Salesforce twin opens the row that shows it, with the twin's sign-ups.
    ids = ctx.kept_ids(ids)
    evs = ctx.with_sign_ups(ctx.snap.events[ctx.snap.events["event_id"].isin(ids)]).sort_values(["start", "title"])
    if evs.empty:
        st.info("This event isn't in the current snapshot any more.")
        return
    if len(evs) == 1:
        ev = evs.iloc[0]
        subsection(title_words(ev, ctx))  # the program in words ("Archery · Morning Group"), never its code
        event_detail(ev, ctx, key="dlg", fit=True)
        return
    subsection(heading or f"{len(evs)} bookings")
    from .views import details
    details.many(ctx, ids, heading=heading, key="dlg")  # each a row that opens its Details here, with Back


# Boards on Program schedules are HTML tables (a grid of Streamlit buttons would lose the row and column
# headers that screen readers announce). Their bookings are real <button> elements carrying the event ids;
# this small component, which draws nothing, passes a click (or Enter or Space) on one back to Python.
_BOARD_JS = """
export default function ({ parentElement, setTriggerValue }) {
  const doc = parentElement.ownerDocument || document;
  const win = doc.defaultView || window;
  win.__rbOpen = setTriggerValue;
  if (!win.__rbBoardClick) {
    win.__rbBoardClick = function (e) {
      const el = e.target && e.target.closest ? e.target.closest('[data-rb-open]') : null;
      if (!el || !win.__rbOpen) return;
      e.preventDefault();
      win.__rbOpen('open', el.getAttribute('data-rb-open'));
    };
    doc.addEventListener('click', win.__rbBoardClick);
  }
  return function () { if (win.__rbOpen === setTriggerValue) win.__rbOpen = null; };
}
"""
try:
    _board_component = st.components.v2.component("rb_board_clicks", js=_BOARD_JS)
except Exception:  # noqa: BLE001 - an older Streamlit, or no runtime (some tests): boards still show
    _board_component = None


def open_attr(ids, heading: str = "") -> str:
    """The attribute that makes an element in an HTML board open these events in the Details pop-up."""
    payload = json.dumps({"ids": [str(i) for i in ids], "heading": heading})
    return f' data-rb-open="{html.escape(payload, quote=True)}"'


def board_clicks(page: str) -> bool:
    """Call once on a page with clickable boards (before show_details). True when a click on this run asked for
    Details (open_details), so a page with a pop-up of its own open can make way for it."""
    if _board_component is None:
        return False
    try:
        result = _board_component(key=f"rb_board_clicks_{page}", on_open_change=lambda: None)
    except Exception:  # noqa: BLE001 - no browser (tests)
        return False
    raw = getattr(result, "open", None)
    if not raw:
        return False
    try:
        asked = json.loads(raw) if isinstance(raw, str) else dict(raw)
        ids = [str(i) for i in asked.get("ids", [])][:200]
    except (ValueError, TypeError, AttributeError):
        return False
    if ids:
        open_details(ids, page, str(asked.get("heading", ""))[:120])
    return bool(ids)


def _picked(state, field: str) -> list:
    """What a table's ticked rows ("rows") or a chart's picked points (its selection's name) hold, from the
    state Streamlit keeps under the widget's key; [] when nothing is picked."""
    sel = getattr(state, "selection", None)
    if sel is None and isinstance(state, dict):
        sel = state.get("selection")
    got = getattr(sel, field, None)
    if got is None and isinstance(sel, dict):
        got = sel.get(field)
    return list(got or [])


def event_table(table: pd.DataFrame, event_ids, key: str, page: str, headings=None,
                hint: str = "Tick a row to open it.", **kwargs) -> None:
    """A table whose rows are events, in the order of `event_ids` (an id, or a list of ids, per row);
    ticking a row opens it in the Details pop-up, so a table is never a dead end. The tick is read before
    the page runs again (a callback), so one click is one run and the pop-up opens in it."""
    ids = list(event_ids)
    heads = list(headings) if headings is not None else None
    widget = f"{key}-{nonce(key)}"

    def ticked() -> None:
        picked = _picked(st.session_state.get(widget), "rows")
        chosen = ids[picked[0]] if picked and picked[0] < len(ids) else None
        if chosen is not None and len(chosen):  # a row with no event behind it (a plan not booked yet) opens nothing
            open_details(list(chosen) if isinstance(chosen, (list, tuple)) else [chosen], page,
                         heads[picked[0]] if heads is not None else "")
            bump(key)  # a fresh table next run: the tick doesn't stay

    st.dataframe(table, hide_index=True, on_select=ticked, selection_mode="single-row", key=widget, **kwargs)
    st.caption(hint)


def show_details(ctx: Context, page: str) -> None:
    """The one pop-up router: open the pop-up a click on this page asked for. Call once, at the end of the page.
    Details (open_details) or the Assign pop-up (views/fill.py, opened by assign._open_assign), never both on one
    run (Streamlit refuses two at once): Assign comes first. One opened on another page closes here; an Assign
    pop-up opened with no page takes this one. Change this booking (views/edit.py) routes the same way, first."""
    ed = st.session_state.get(EDIT)
    if ed:
        if not ed.get("page"):
            ed["page"] = page
        if ed.get("page") == page:
            if st.session_state.get("_rb_dialog"):
                _close_details()
            from .views import edit
            edit.dialog(ctx, ed)
            return
        st.session_state.pop(EDIT, None)
    a = st.session_state.get(ASSIGN)
    if a:
        if not a.get("page"):
            a["page"] = page
        if a.get("page") == page:
            if st.session_state.get("_rb_dialog"):  # only a Details still open: forget_said would also drop
                _close_details()  # the Assign pop-up's own refusal line before it is drawn
            from .views import fill
            fill.dialog(ctx, a)
            return
        st.session_state.pop(ASSIGN, None)
        st.session_state.pop("_rb_fill_done", None)
    d = st.session_state.get("_rb_dialog")
    if d and d.get("page") == page:
        _details_dialog(ctx, d["ids"], d.get("heading", ""))
    elif d:
        _close_details()


# ---------------------------------------------------------------------------
# Day timeline: one row per calendar, like a resource view in Outlook
# ---------------------------------------------------------------------------
TIMELINE_HIDE = (*C.SHIFT_LIKE_TYPES, "MOD", "on call", "time off", "banner")
_PLURAL = {"individual lesson": "lessons", "session": "sessions", "training": "trainings", "offering": "offerings",
           "day group": "groups", "overnight group": "groups", "camp": "camp sessions", "room booking": "room bookings",
           "vehicle": "vehicle trips", "lodge stay": "lodge stays", "meeting": "meetings", "closure": "closures"}
# A bar's own edge: dotted for a draft or an estimate; solid otherwise, on hold and requested too, whose labels lead
# with their words ("◐ Hold · …"): dashed is a conflict's alone (Wave 22).
_DASH = {"confirmed": "solid", "hold": "solid", "request": "solid", "draft": "dotted", "estimate": "dotted"}


def _lanes(items: list[dict]) -> int:
    """Greedy lane packing by start time; sets item['lane'] and returns the lane count."""
    ends: list[pd.Timestamp] = []
    for it in sorted(items, key=lambda r: (r["s"], r["e"])):
        for i, end in enumerate(ends):
            if end <= it["s"]:
                ends[i] = it["e"]
                it["lane"] = i
                break
        else:
            ends.append(it["e"])
            it["lane"] = len(ends) - 1
    return len(ends)


def cluster_label(evs: list[dict]) -> str:
    """'10 lessons, 2 trainings' for a block of events shown as one."""
    kinds: dict[str, int] = {}
    for e in evs:
        kinds[e["event_type"]] = kinds.get(e["event_type"], 0) + 1
    parts = [f"{n} {_PLURAL.get(t, t + 's') if n > 1 else t}" for t, n in
             sorted(kinds.items(), key=lambda kv: -kv[1])[:2]]
    return ", ".join(parts) + (" and more" if len(kinds) > 2 else "")


CONFLICT_SIGN = "\u26a0\ufe0e"  # ⚠︎, drawn as text (never the emoji)
CONFLICT_WORDS = f"{CONFLICT_SIGN} Conflict"
# A bar with a problem says it in words first (problem_words): its status, long and short, then a conflict.
_SHORT_WORDS = {readiness.NO_INSTRUCTOR: "No instructor", readiness.NEEDS: "Needs people",
                readiness.UNKNOWN: "Unknown"}
# Each status's look on the Timeline (bar_look): no instructor filled red with white words, needs people an orange
# border 2.5 px wide, the rest as the calendar draws them. A conflict adds a dashed outline in its own color.
NEEDS_BORDER_PX = 2.5


def bar_look(it: dict, cal_swatch: dict[str, str], ink: str) -> dict:
    """A Timeline bar's colors for its look, in the page's theme (dark and high contrast too, as pal() reads them):
    {"fill", "stroke", "sw" (stroke width), "ink" (its words inside)}. No instructor: the status's red fill and white
    words; needs people: the status's orange border, NEEDS_BORDER_PX wide; anything else the calendar's own."""
    look = it.get("look") or ""
    out = {"fill": cal_swatch["fill"], "stroke": cal_swatch["bar"], "sw": 1.0, "ink": ink}
    if look in (readiness.NO_INSTRUCTOR, readiness.NEEDS):
        c = theme.status_colors(look, is_dark(), settings().contrast)
        if look == readiness.NO_INSTRUCTOR:
            out.update(fill=c["fill"], stroke=c["border"], ink=c["text"])
        else:
            out.update(stroke=c["border"], sw=NEEDS_BORDER_PX)
    return out


def bar_marks(evs: list[dict], ctx: Context | None) -> tuple[readiness.Status | None, bool]:
    """(the loudest status, any in a conflict) for a bar's bookings, as the Calendar's chips count them: each
    booking's status from the session (ctx.status) and the day's conflict ids (ctx.conflict_ids, a hidden twin's
    conflict on the row that shows it). (None, False) with no context."""
    if ctx is None or not hasattr(ctx, "status"):
        return None, False
    sts = [x for x in (ctx.status(e) for e in evs) if x.applies]
    worst = min(sts, key=lambda x: readiness.RANK[x.key]) if sts else None
    conflicts = getattr(ctx, "conflict_ids", set()) or set()
    return worst, any(e["event_id"] in conflicts for e in evs)


def mark_of(st_: readiness.Status | None, conflict: bool) -> str:
    """The mark a bar leads with: '✕' no instructor, '!' needs people, '?' staffing unknown, '✓' ready, none for
    cancelled or anything not staffed; '⚠︎' beside it for a conflict ('✕ ⚠︎')."""
    status = st_.icon if st_ is not None and st_.applies and st_.key != readiness.CANCELLED else ""
    return " ".join(x for x in (status, CONFLICT_SIGN if conflict else "") if x)


def _conflict_words(ids, ctx: Context | None) -> str:
    """'⚠︎ Conflict: Find cover for “Archery · Morning Group”: …' (the first open conflict on these bookings, its
    headline as Conflicts says it: clash.headline, every booking named in words, a person by first name and initial, a
    volunteer "Someone", a vehicle by its name)."""
    from . import clash
    try:
        v = active_violations(ctx)
    except Exception:  # noqa: BLE001 - a stand-in context with no violations
        v = pd.DataFrame()
    want = set(ids) | set(ctx.kept_ids(ids) if hasattr(ctx, "kept_ids") else ())
    if not v.empty:
        for hit in v.to_dict("records"):
            if want & set(hit.get("event_ids") or ()):
                snap = ctx.snap
                head = clash.headline(hit, snap.events, names=clash.staff_names(getattr(snap, "staff", None)),
                                      resources=getattr(snap, "resources", None))
                return f"{CONFLICT_SIGN} Conflict: {head}"
    return f"{CONFLICT_SIGN} Conflict"


def status_words(evs: list[dict], ctx: Context | None) -> str:
    """The hover text's first line: the status in words ('✕ No instructor', '! Needs 2 volunteers'), then
    '⚠︎ Conflict: ' and what to do about it; '' when there is nothing to say."""
    worst, conflict = bar_marks(evs, ctx)
    chip = worst.chip if worst is not None and worst.key != readiness.CANCELLED else ""
    ids = [e["event_id"] for e in evs]
    return " · ".join(x for x in (chip, _conflict_words(ids, ctx) if conflict else "") if x)


def _marked(text: str, mark: str) -> str:
    return f"{mark} {text}" if mark and text else text


def problem_words(st_: readiness.Status | None, conflict: bool) -> tuple[str, str, str]:
    """A bar's problem in words, (long, short, least): '✕ No instructor · ⚠︎ Conflict', '! Needs 2 volunteers' /
    '! Needs people', '? Staffing unknown' / '? Unknown', '⚠︎ Conflict'; ('', '', '') for a bar with nothing wrong (a
    ready bar, or one not staffed). The least is the first part alone, for the narrowest bar that holds words."""
    key = st_.key if st_ is not None and st_.applies else ""
    status = key in _SHORT_WORDS
    long = [st_.chip] if status else []
    short = [f"{st_.icon} {_SHORT_WORDS[key]}"] if status else []
    if conflict:
        long.append(CONFLICT_WORDS)
        short.append(CONFLICT_WORDS)
    return " · ".join(long), " · ".join(short), (short[0] if short else "")


def _cluster_words(evs: list[dict], ctx: Context | None) -> str:
    """What a counted bar holds, then its worst problem and how many have it: '6 ski lessons · ✕ 2 need an
    instructor', '3 lessons · ! 1 needs people' (cluster_label without a problem)."""
    what = cluster_label(evs)
    if ctx is None or not hasattr(ctx, "status"):
        return what
    sts = [x for x in (ctx.status(e) for e in evs) if x.applies and x.problem]
    if not sts:
        return what
    worst = min(sts, key=lambda x: readiness.RANK[x.key])
    n = sum(1 for x in sts if x.key == worst.key)
    words = (f"{'needs' if n == 1 else 'need'} an instructor" if worst.key == readiness.NO_INSTRUCTOR
             else f"{'needs' if n == 1 else 'need'} people")
    return f"{what} · {worst.icon} {n} {words}"


def _cluster(cal: str, evs: list[dict], ctx: Context | None = None) -> dict:
    """One counted bar for a busy time slot. Its labels, longest first: its problem in words, then what it holds ('✕ 1
    needs an instructor · ⚠︎ Conflict · 3 lessons, 1 training'), then the count ('⚠︎ Conflict · 4 bookings'), then the
    problem alone; with nothing wrong, what it holds and then '4 bookings'. Never a mark alone and never a picture of a
    count: a bar too narrow for any of them is its color and outline, its words in its hover text. With the session's
    context, a booking in it a published Roundup plan changed lately puts ✎ before its labels and counts them in its
    hover text ("✎ 1 changed in Roundup")."""
    s, e = min(x["s"] for x in evs), max(x["e"] for x in evs)
    changed = sum(1 for x in evs if change_lines(ctx, x)) if ctx is not None else 0
    ids = [x["event_id"] for x in evs]
    worst, conflict = bar_marks(evs, ctx)
    sign = mark_of(worst, conflict)
    what, many = cluster_label(evs), f"{len(evs)} bookings"
    tip = _cluster_words(evs, ctx)
    trouble = tip[len(what) + 3:] if tip != what else ""  # '✕ 2 need an instructor', from _cluster_words
    parts = [x for x in (trouble, CONFLICT_WORDS if conflict else "") if x]
    problem = " · ".join(parts)
    fits = ([f"{problem} · {what}", f"{problem} · {many}", problem, parts[0]] if problem else [what, many])
    fits = list(dict.fromkeys(f"{CHANGED_MARK} {t}" if changed else t for t in fits))
    return {"cal": cal, "s": s, "e": e, "ids": ids, "label": fits[0], "fits": fits, "after": fits[1:] or fits,
            "short": "", "name": "", "plain": "", "code": many,
            "mark": sign, "look": worst.key if worst is not None else "", "conflict": conflict,
            "status": "confirmed", "tip_title": tip, "tip_when": rules.fmt_range(s, e),
            "tip_status": status_words(evs, ctx),
            "tip_more": (f"{CHANGED_MARK} {changed} changed in Roundup · " if changed else "") + "Click to list them"}


def glance_steps(ev, ctx: Context | None) -> list[str]:
    """Who is on it (glance), from the most said to the least, for a label that has to fit: up to three of
    each ("Sawyer T., Pat E. · Vol: Sam R., Remy A."), two, one ("Sawyer T. +1 · Vol: Sam R. +1"), then who
    teaches alone ("Sawyer T. +1"). Each once; [] when nobody is known."""
    if ctx is None:
        return []
    w, title = who(ev, ctx), str(ev["title"])
    kw = {"event_type": ev.get("event_type"), "vol_names": ctx.volunteer_names_ok}
    steps = [people.glance(w, title, n, **kw) for n in (3, 2, 1)]
    steps.append(people.glance(w, title, 1, kinds=("teach",), **kw))
    return [s for s in dict.fromkeys(steps) if s]


def _single(cal: str, ev: dict, ctx: Context | None) -> dict:
    steps = glance_steps(ev, ctx)
    who = steps[0] if steps else ""
    status = "" if ev["status"] == "confirmed" else f"{status_text(ev['status'])} · "
    # Home's pictures say what it is in words: "Archery · Morning Group", "Bus 05 · …", never a code (title_words).
    named = title_words(ev, ctx)
    program = readiness.program_name(ev.get("program_code"))
    start = pd.Timestamp(ev['s']).strftime('%I:%M').lstrip('0')
    # What it is called where its title doesn't fit: its program ("Archery"); with no program, what the named title
    # leads with ("Bus 05" for "B05 - …", "Manager on duty" for "MOD: …"), else the named title itself when it is two
    # words ("Winter Club" for "PC ALL - Winter Club") or its first word that names something ("Orientation"). Never a
    # code: a program code Roundup doesn't know names nothing, and the named title has none (words.no_code).
    lead = named.split(" · ", 1)[0] if " · " in named else ""
    called = program or lead or ("" if str(ev.get("program_code") or "").strip() else _called(named))
    short = f"{called} {start}" if called else ""
    # The title without the initials the masking left in it ("Snowboard lesson" for "Snowboard lesson · N.W."), as
    # the Calendar's boxes call it: still says what it is where the initials don't fit. Only where it says more
    # than the program's name ("Pickleball" for "Pickleball · Q.M." doesn't: "Pickleball 9:00" comes next).
    bare = readiness.program_and_people({**ev, "title": named}, {"part": people.participants(ev)})[0]
    names = [named] + ([bare] if bare != named and bare.strip() not in (program, _code(ev)) else [])
    # Its labels, longest first: everyone on it, then fewer of them, then the title alone (day_timeline draws
    # the first that fits inside the bar, else the short forms; the hover text and Details keep the whole).
    fits = [f"{named} · {w}" for w in steps] + names
    # A bar with a problem says it in words first ("✕ No instructor · Archery · …", "⚠︎ Conflict · Archery 10:30", then
    # "✕ No instructor" alone), never its marks alone; a fine bar leads with its ✓ ("✓ Archery 10:30"). On hold,
    # requested and draft keep their words first ("◐ Hold · ✓ Archery · …").
    worst, conflict = bar_marks([ev], ctx)
    sign = mark_of(worst, conflict)
    long, brief, least = problem_words(worst, conflict)
    if long:
        fits = [f"{status}{long} · {t}" for t in fits]
        names = [f"{status}{long} · {t}" for t in names]
        short = f"{status}{brief} · {short}" if short else ""
        name, called = f"{status}{brief}", (f"{status}{least}" if least != brief else "")
    else:
        fits, names = [f"{status}{_marked(t, sign)}" for t in fits], [f"{status}{_marked(t, sign)}" for t in names]
        short, name = _marked(short, sign), _marked(called, sign)
    # Changed in Roundup lately (a published swap, a van put on it, a new time): its mark leads every label, so
    # whichever fits says so; the hover text says what changed and when.
    changed = change_lines(ctx, ev) if ctx is not None else []
    if changed:
        fits, names = [f"{CHANGED_MARK} {t}" for t in fits], [f"{CHANGED_MARK} {t}" for t in names]
        short = f"{CHANGED_MARK} {short}" if short else short
        name = f"{CHANGED_MARK} {name}" if name else name
    more = " · ".join(x for x in [ev["location"], who] if x)
    if changed:
        more = f"{CHANGED_LABEL}: {changed[0]}" + (f" · {more}" if more else "")
    # The shortest label never falls back to a code (CA1) or a mark alone: what it is called (with ✎ when it changed;
    # for a bar with a problem, its problem alone). Narrower, the bar shows its color and outline, its words in its
    # hover text and Details.
    plain = f"{CHANGED_MARK} {called}" if changed and called else called
    return {"cal": cal, "s": ev["s"], "e": ev["e"], "ids": [ev["event_id"]],
            "label": fits[0], "fits": fits, "after": names, "code": _code(ev), "short": short, "name": name,
            "plain": plain, "tip_named": named, "changed": bool(changed),
            "mark": sign, "look": worst.key if worst is not None else "", "conflict": conflict,
            "status": ev["status"], "tip_title": ev["title"], "tip_what": f"{status}{named}",
            "tip_status": status_words([ev], ctx),
            "tip_when": rules.fmt_range(ev["start"], ev["end"]), "tip_more": more}


def timeline_items(events: pd.DataFrame, day: date, ctx: Context | None = None,
                   max_lanes: int = 3) -> tuple[list[dict], pd.DataFrame]:
    """Bars for the day timeline (busy calendars collapse into counted blocks) and the all-day events."""
    day_ev = on_day(rules.active(events), day)
    day_ev = day_ev[~day_ev["event_type"].isin(TIMELINE_HIDE)]
    if day_ev.empty:
        return [], day_ev
    long = day_ev["all_day"] | ((day_ev["end"] - day_ev["start"]) >= pd.Timedelta(hours=14))
    all_day, timed = day_ev[long], day_ev[~long]
    lo, hi = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
    items: list[dict] = []
    for cal, grp in timed.groupby("cal", sort=False):
        evs = []
        for ev in grp.to_dict("records"):
            ev["s"], ev["e"] = max(ev["start"], lo), min(ev["end"], hi)
            if ev["e"] > ev["s"]:
                evs.append(ev)
        bars = [_single(cal, ev, ctx) for ev in evs]
        if _lanes(bars) > max_lanes:
            # Busy calendar (a ski morning): one counted block per time slot.
            slots: dict[tuple, list[dict]] = {}
            for ev in evs:
                slots.setdefault((ev["s"], ev["e"]), []).append(ev)
            bars = [_cluster(cal, g, ctx) if len(g) > 1 else _single(cal, g[0], ctx) for g in slots.values()]
            if _lanes(bars) > max_lanes:
                bars = _merge_overlaps(cal, evs, ctx)
                _lanes(bars)
        items += bars
    return items, all_day


_NARROW, _WIDE = set("iljtfrI.,:;'!|()-·/"), set("mwMW@%&")


def text_px(text: str, size: float = 12, readable: bool = False) -> int:
    """About how wide a chart's text is in pixels, on the generous side: Source Sans letter widths at this font
    size (the Readable font is wider), a little over at every size. Used to pick a label that fits without being
    cut to "…"."""
    w = 0.0
    for ch in str(text):
        w += (2.4 if ch == " " else 3.6 if ch in _NARROW else 9.0 if ch in _WIDE else 6.0 if ch.isdigit()
              else 6.9 if ch.isupper() else 5.8 if ch.islower() else 12.0 if ord(ch) > 0x2000 else 6.5)
    return round((w * (1.35 if readable else 1.08) + 2) * size / 12)


_FILLER = {"sample", "the", "a", "an"}  # words that name nothing on their own ("Sample Climbing Night" is "Climbing")


def _called(named: str) -> str:
    """What a bar with no program is called where its title doesn't fit, from its named title (no code Roundup doesn't
    know left in it): the title itself when it is two words or fewer ("Winter Club"), else its first word that names
    something ("Orientation" for "Orientation for new staff", "Climbing Night" for "Sample Climbing Night"), whole."""
    words = str(named or "").replace(" - ", " ").split()
    while len(words) > 1 and words[0].lower() in _FILLER:
        words = words[1:]
    return " ".join(words) if len(words) <= 2 else (words[0] if words else "")


def _code(ev: dict) -> str:
    """What a short bar is called: its program code, or its title's first word that names something ("IC",
    "Private", "Climbing" for "Sample Climbing Night", never "Sample"), whole: "Orientation", never cut to
    "Orientatio". label_steps draws it only where it fits."""
    code = str(ev.get("program_code") or "").split("/")[0].strip()
    if not code:
        words = str(ev.get("title") or "").replace("-", " ").split()
        while len(words) > 1 and words[0].lower() in _FILLER:
            words = words[1:]
        code = words[0] if words else ""
    return code


def _merge_overlaps(cal: str, evs: list[dict], ctx: Context | None = None) -> list[dict]:
    """A busy calendar's bars when one counted bar per time slot still needs too many lanes: overlapping bookings
    merge into one counted bar, and a lone booking between them keeps its own bar, drawn with the session's context
    like every other bar (who is on it, and a change made in Roundup lately: its mark and what changed)."""
    out, cur = [], []
    for ev in sorted(evs, key=lambda r: r["s"]):
        if cur and ev["s"] >= max(x["e"] for x in cur):
            out.append(_cluster(cal, cur, ctx) if len(cur) > 1 else _single(cal, cur[0], ctx))
            cur = []
        cur.append(ev)
    if cur:
        out.append(_cluster(cal, cur, ctx) if len(cur) > 1 else _single(cal, cur[0], ctx))
    return out


def allday_chips(all_day: pd.DataFrame, group_over: int = 2) -> list[dict]:
    """Chips for the all-day strip: one per event, or one counted chip for a calendar with more
    than `group_over` of them (a night of lodge rooms), so the strip stays one or two lines."""
    chips: list[dict] = []
    if all_day.empty:
        return chips
    rows = all_day.sort_values(["cal", "start"]).to_dict("records")
    for cal in dict.fromkeys(e["cal"] for e in rows):
        mine = [e for e in rows if e["cal"] == cal]
        if len(mine) > group_over:
            chips.append({"cal": cal, "text": f"{calendars.label(cal)} · {len(mine)} all day",
                          "tip": " · ".join(e["title"] for e in mine[:12]) + (" …" if len(mine) > 12 else ""),
                          "ids": [e["event_id"] for e in mine], "status": "confirmed"})
            continue
        for e in mine:
            status = "" if e["status"] == "confirmed" else status_text(e["status"]) + " · "
            title = str(e["title"])
            if e["status"] == "estimate" and title.endswith(" (estimate)"):  # "≈ Estimate · …" says it once
                title = title[:-len(" (estimate)")]
            chips.append({"cal": cal, "text": f"{status}{title}", "tip": calendars.label(cal),
                          "ids": [e["event_id"]], "status": e["status"]})
    return chips


def _chip_flag(ids, ctx: Context | None) -> str:
    """Status flag for an all-day chip (no context, no status)."""
    if ctx is None:
        return "sn"
    worst, conflict = ctx.worst(ids)
    return status_flag(worst, conflict)


# The all-day line's kinds in words ("2 estimates, 1 hold"): a booking not yet confirmed by its status, else by kind.
_ALLDAY_KINDS = {"estimate": ("estimate", "estimates"), "hold": ("hold", "holds"), "request": ("request", "requests"),
                 "draft": ("draft", "drafts")}
ALLDAY_KINDS_SHOWN = 3  # kinds named on the line before "and N more"


def allday_words(all_day: pd.DataFrame) -> str:
    """The day's all-day bookings counted by kind, most first: '2 estimates, 1 hold', '3 lodge stays, 1 closure and 2
    more'; '' for none."""
    if all_day is None or all_day.empty:
        return ""
    counts: dict[tuple[str, str], int] = {}
    for e in all_day.to_dict("records"):
        status, kind = str(e.get("status") or ""), str(e.get("event_type") or "booking")
        names = _ALLDAY_KINDS.get(status) or (kind, _PLURAL.get(kind, kind + "s"))
        counts[names] = counts.get(names, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    said = [f"{n} {one if n == 1 else many}" for (one, many), n in ranked[:ALLDAY_KINDS_SHOWN]]
    rest = sum(n for _, n in ranked[ALLDAY_KINDS_SHOWN:])
    return ", ".join(said) + (f" and {rest} more" if rest else "")


def _allday_strip(all_day: pd.DataFrame, page: str = "", day: date | None = None,
                  ctx: Context | None = None, events: pd.DataFrame | None = None) -> None:
    """One quiet line on top of a day's picture: the weeks the day sits in (banners, from `events`) and its all-day
    bookings counted ("Running this week: Winter Internship Week 2 · All day: 2 estimates, 1 hold"; "This week" names
    only Home's seven-day list), then Show, which lists each in place (a pop-over), every one opening Details (a
    calendar's night of lodge rooms as one counted item, opening the list). Nothing on the day is a dead end, and the
    picture keeps its room."""
    banners = banners_on(events, day) if events is not None and day is not None and not events.empty else None
    rows = [] if banners is None or banners.empty else banners.to_dict("records")
    chips = allday_chips(all_day) if all_day is not None else []
    if not rows and not chips:
        return
    bits = []
    if rows:
        bits.append(f"<span class='rb-allday-label'>Running this week:</span> "
                    + html.escape(", ".join(keep_together(str(e["title"])) for e in rows)))
    if chips:
        bits.append(f"<span class='rb-allday-label'>All day:</span> {html.escape(keep_counts(allday_words(all_day)))}")
    where = wkey("ad", page, day)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_allday_{where}"):
        st.markdown("<div class='rb-allday-line'>" + "<span class='rb-meta-dot' aria-hidden='true'>·</span>".join(bits)
                    + "</div>", unsafe_allow_html=True)
        with st.popover("Show", type="tertiary", key=f"rb_allday_show_{where}",
                        help="Each of them, opening its details"):
            for n, e in enumerate(rows):
                last = (e["end"] - pd.Timedelta(seconds=1)).date()
                span = f"{e['start']:%b} {e['start'].day} – {last:%b} {last.day}"
                st.button(_md(f"{e['title']} · {span}"), help=calendars.label(e["cal"]), width="stretch",
                          key=f"evb-{e['cal']}-c-{wkey('bn', page, day, n, e['event_id'])}",
                          on_click=open_details, args=([e["event_id"]], page, f"{e['title']} · {span}"))
            for n, c in enumerate(chips):
                heading = f"{calendars.label(c['cal'])} · {c['text']} · all day"
                st.button(_md(c["text"]), help=c["tip"], width="stretch",
                          key=f"evb-{c['cal']}-{card_flag(c['status'])}-{_chip_flag(c['ids'], ctx)}-"
                              f"{wkey('ad', page, day, n, c['ids'][0])}",
                          on_click=open_details, args=(c["ids"], page, heading))


def banners_on(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """Camp weeks and intern weeks over this day (outlook.parse_row marks them "banner")."""
    b = events[(events["event_type"] == "banner") & (events["status"] != "cancelled")]
    return on_day(b, day).sort_values("start") if not b.empty else b


def allday_on(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """The day's all-day bookings, as the day timeline sets them apart (timeline_items: all day, or 14 hours and
    longer)."""
    day_ev = on_day(rules.active(events), day)
    day_ev = day_ev[~day_ev["event_type"].isin(TIMELINE_HIDE)]
    if day_ev.empty:
        return day_ev
    return day_ev[day_ev["all_day"] | ((day_ev["end"] - day_ev["start"]) >= pd.Timedelta(hours=14))]


def _said_key(page: str, day) -> str:
    return f"_rb_allday_said|{page}|{day}"


def banner_line(events: pd.DataFrame, day: date, page: str = "", *, all_day=True, ctx: Context | None = None) -> None:
    """The one quiet all-day line on top of a picture (_allday_strip): the weeks this day sits in ("Running this week:
    Winter Internship Week 2") and the day's all-day bookings in `events` counted ("All day: 2 estimates, 1 hold"), then
    Show. `all_day`: True finds them in `events`; a frame gives them; False leaves them out. Drawn once per page and
    day in a run: ui.day_timeline, drawn under it, doesn't draw a second line."""
    if all_day is True:
        all_day = allday_on(events, day)
    _allday_strip(all_day if isinstance(all_day, pd.DataFrame) else None, page, day, ctx, events=events)
    st.session_state[_said_key(page, day)] = st.session_state.get(RUNS_KEY, 0)


def day_list_entries(events: pd.DataFrame, day: date, ctx: Context | None = None) -> list[dict]:
    """The day as a list: all-day events first, then everything else by start time. Busy calendars
    collapse into counted blocks, as on the timeline (a ski morning, a night of lodge rooms)."""
    items, all_day = timeline_items(events, day, ctx)
    out: list[dict] = []
    if not all_day.empty:
        recs = all_day.sort_values(["cal", "start"]).to_dict("records")
        for cal in dict.fromkeys(e["cal"] for e in recs):
            mine = [e for e in recs if e["cal"] == cal]
            if len(mine) > 2:
                out.append({"cal": cal, "when": "All day", "what": _cluster_words(mine, ctx), "status": "confirmed",
                            "more": "", "ids": [e["event_id"] for e in mine]})
                continue
            for e in mine:
                out.append({"cal": cal, "when": "All day", "what": title_words(e, ctx), "status": e["status"],
                            "more": e["location"], "ids": [e["event_id"]]})
    for it in sorted(items, key=lambda r: (r["s"], r["e"], r["cal"])):
        # A counted block reads as on the timeline: what it holds, then its worst problem and how many have it. One
        # booking says its program in words ("Archery · Morning Group", never "AR - Morning Group").
        out.append({"cal": it["cal"], "when": it["tip_when"], "what": it.get("tip_named") or it["tip_title"],
                    "status": it["status"], "more": "" if len(it["ids"]) > 1 else it["tip_more"], "ids": it["ids"],
                    "s": it["s"]})
    return out


def now_row_at(entries: list[dict], now) -> int | None:
    """Where the day list's "Now" row goes: after the last booking that started before `now` (all-day rows count as
    started), so before the next one; None when `now` is None."""
    if now is None:
        return None
    at = 0
    for n, e in enumerate(entries):
        if e.get("s") is None or pd.Timestamp(e["s"]) <= pd.Timestamp(now):
            at = n + 1
    return at


def day_list(events: pd.DataFrame, day: date, ctx: Context, page: str, *, program: str = "",
             all_day: bool = True) -> None:
    """The day as a list of buttons, one per event or block (phones, and "Show schedules as: Lists").

    Each says its time and calendar in words, so nothing depends on color, and opens the details. `program`: the one
    program the page shows (its h1 names it), left off the rows on its own calendar; `all_day=False` leaves the all-day
    rows to the one quiet line above the list (banner_line)."""
    entries = day_list_entries(events, day, ctx)
    if not all_day:
        entries = [e for e in entries if e["when"] != "All day"]
    if not entries:
        st.info("Nothing on the calendars that are switched on.")
        return
    def cal_part(cal: str) -> str:
        said = calendars.label(cal)
        return "" if program and said == program else f"{_md(said)} · "

    # On today, a "Now, 10:43 AM" row sits where now is (Utah's clock, in sample mode too); never on another day.
    now = todo_now(ctx, day)
    at = now_row_at(entries, now)
    for n, e in enumerate(entries):
        if n == at:
            _now_row(now)
        booking = "" if e["status"] in ("confirmed", "cancelled") else f"{status_text(e['status'])} · "
        worst, conflict = ctx.worst(e["ids"])
        if len(e["ids"]) == 1 and e["ids"][0] in ctx.by_id:
            # One event: the card in the order asked for, its program said in words, volunteers named where the
            # rules allow it; "✎ Changed in Roundup" first on a booking a published plan changed lately (as My
            # schedule says it).
            ev1 = ctx.by_id[e["ids"][0]]
            text = card_text(ev1, ctx, names=True, named=True)
            changed = f"{CHANGED_LABEL} · " if change_lines(ctx, ev1) else ""
            label = f"{changed}**{_md(e['when'])}** · {cal_part(e['cal'])}{booking}{_md(text)}"
        else:
            # A counted block says its worst problem and how many have it already (_cluster_words).
            label = (f"**{_md(e['when'])}** · {cal_part(e['cal'])}{booking}{_md(e['what'])}"
                     + (" · \u26a0\ufe0e Conflict" if conflict else ""))
        heading = f"{calendars.label(e['cal'])} · {e['what']} · {e['when']}"
        st.button(label, key=f"evb-{e['cal']}-{card_flag(e['status'])}-{status_flag(worst, conflict)}-"
                            f"{wkey('dl', page, day, n, e['ids'][0])}",
                  on_click=open_details, args=(e["ids"], page, heading), width="stretch")
    if at is not None and at >= len(entries):
        _now_row(now)


def todo_now(ctx: Context, day: date):
    """Now on Utah's clock (todo.now_for: in sample mode too) when `day` is today; None on any other day."""
    from .todo import now_for
    if day != today(ctx):
        return None
    now = now_for(ctx.snap.mode, day)
    return now if pd.Timestamp(now).date() == day else None


def _now_row(now) -> None:
    """The day list's "Now, 10:43 AM": a navy rule with the time, between what has started and what hasn't."""
    st.markdown(f"<div class='rb-list-now' role='separator'><span>Now, {html.escape(keep_together(rules.fmt_time(now)))}"
                "</span></div>", unsafe_allow_html=True)


# A bar's label on the day timeline, in pixels: it starts LABEL_IN into the bar (past the color tick at its start)
# and ends at least LABEL_END before the bar's end, so it never touches or crosses the bar's edge. A bar with room
# for none of its labels names itself just after its end instead, LABEL_GAP clear of it, when the empty time up
# to the next bar on its row (or the "Now" line) holds the words, again LABEL_END short of that.
LABEL_IN, LABEL_END, LABEL_GAP = 9, 10, 6
PIN_PX, PIN_GAP = 16, 4  # a Needs you today number on a bar (day_timeline's `pins`): its width, then the gap after it


def label_steps(it: dict) -> tuple[list[str], list[str]]:
    """(inside, after): the labels a timeline bar may show, in the order tried. Inside the bar: its labels from
    the longest (_single's `fits`: everyone on it, fewer, the title alone, the title without a lesson's initials),
    then the short form (the program's name and start, "✓ Archery 10:30"), the program's name with its mark ("✓
    Archery") and the name alone ("Archery"). A bar with a problem says it in words first in every one ("⚠︎ Conflict ·
    Archery 10:30"), its last the problem alone ("✕ No instructor"); a counted bar steps from what it holds to "4
    bookings". Never a code (owner, Dec 23, 2026: names everywhere) and never a mark alone (Wave 23): a bar too narrow
    for any words shows its color and outline only, its words in its hover text and Details. Just after the bar (when
    nothing fits inside): the title alone (`after`), the short form, the program's name. Each once, none empty, each
    with a letter in it."""
    fits = it.get("fits") or [it["label"]]
    short, name, plain = it.get("short") or "", it.get("name") or "", it.get("plain") or ""
    worded = re.compile(r"[^\W\d_]")
    inside = [t for t in dict.fromkeys([*fits, short, name, plain]) if t and worded.search(t)]
    after = [t for t in dict.fromkeys([*(it.get("after") or fits[-1:]), short, name, plain]) if t and worded.search(t)]
    return inside, after


def fit_expr(room: str, n: int, text: str = "t", width: str = "w") -> str:
    """A Vega expression for the first of a bar's `n` labels (datum.t0, datum.t1, …) whose width (datum.w0, …)
    fits `room` pixels, else nothing: the label is picked, never cut to "…"."""
    expr = "''"
    for i in reversed(range(n)):
        expr = f"{room} >= datum.{width}{i} ? datum.{text}{i} : {expr}"
    return expr


def _padded(texts: list[str], n: int) -> list[str]:
    """`texts` made `n` long by repeating the last (the shortest): one more try that never fits where it didn't."""
    return (texts + [texts[-1]] * n)[:n] if texts else [""] * n


def next_start(items: list[dict], it: dict, end, now=None) -> pd.Timestamp:
    """Where the next bar on `it`'s row of the timeline starts (its calendar and lane), or `end` (the day's last
    hour on the chart) when nothing comes after it: the room its label may use. The "Now" line (`now`, when the
    chart draws it) stops a label that would run on past its bar across the line."""
    after = [x["s"] for x in items if x is not it and x["cal"] == it["cal"] and x["lane"] == it["lane"]
             and x["s"] >= it["e"]]
    stop = pd.Timestamp(min(after)) if after else pd.Timestamp(end)
    if now is not None and pd.Timestamp(it["e"]) <= pd.Timestamp(now) < stop:
        stop = pd.Timestamp(now)
    return stop


def day_timeline(events: pd.DataFrame, day: date, ctx: Context, page: str, max_lanes: int = 3,
                 height_step: int = 30, empty=None, pins: dict | None = None) -> None:
    """The day at a glance: a row per calendar, bars in calendar colors, click a bar for details. `empty`: what to
    draw in place of the chart when nothing on it has a start and end time (Home's chips picked: they say so, with
    Show all, never "the calendars that are switched on"). `pins` ({event id: n}, Needs you today's numbers): a small
    navy number at the start of the bar that holds that booking (the smallest when a block holds several), its words
    after it, as the Team day's bars have them; a bar too narrow for it shows none."""
    import altair as alt

    items, all_day = timeline_items(events, day, ctx, max_lanes)
    if st.session_state.get(_said_key(page, day)) != st.session_state.get(RUNS_KEY, 0):  # not said above it already
        _allday_strip(all_day, page, day, ctx, events=events)
    if not items:
        if empty is not None:
            empty()
        else:
            st.info("Nothing with a start and end time on the calendars that are switched on.")
        return
    k = text_scale()
    readable = settings().readable
    height_step = round(height_step * k)
    order = {c: i for i, c in enumerate(C.CALENDARS)}
    earliest = min(it["s"] for it in items)
    latest = max(it["e"] for it in items)
    base = pd.Timestamp(day)
    lo = min(base + pd.Timedelta(hours=7), earliest.floor("h"))
    hi = max(base + pd.Timedelta(hours=18), latest.ceil("h"))
    now = data.mountain_now()
    now_shown = now.date() == day and lo <= pd.Timestamp(now) <= hi
    font_px = round(12 * k)
    text_color = pal()["ink"]
    steps = [label_steps(it) for it in items]
    n_in = max(len(inside) for inside, _ in steps)
    n_after = max(len(after) for _, after in steps)
    pins = {str(k): int(v) for k, v in (pins or {}).items() if v}
    rows, lookup = [], {}
    for n, (it, (inside, after)) in enumerate(zip(items, steps)):
        key = f"b{n}"
        lookup[key] = it
        pin = min((pins[str(i)] for i in it["ids"] if str(i) in pins), default=0)
        row = f"{order.get(it['cal'], 99):02d}|{calendars.label(it['cal'])}|{it['lane']}"
        # Every label it may show and how wide each is (text_px, on the generous side), for the chart to pick from.
        texts = {**{f"t{i}": t for i, t in enumerate(_padded(inside, n_in))},
                 **{f"a{i}": t for i, t in enumerate(_padded(after, n_after))}}
        looks = bar_look(it, swatch(it["cal"]), text_color)
        rows.append({"key": key, "row": row,
                     "fillc": looks["fill"], "strokec": looks["stroke"], "sw": looks["sw"], "inkc": looks["ink"],
                     "conflict": bool(it.get("conflict")), "Status": it.get("tip_status") or " ",
                     "cal": it["cal"], "s": it["s"].isoformat(), "e": it["e"].isoformat(),
                     "n": next_start(items, it, hi, pd.Timestamp(now) if now_shown else None).isoformat(),
                     **texts, **{f"w{f}": text_px(t, font_px, readable) for f, t in texts.items()},
                     "wmin": min(text_px(t, font_px, readable) for t in inside) if inside else 0,
                     "dash": _DASH.get(it["status"], "solid"), "pin": str(pin) if pin else "", "pinned": bool(pin),
                     "What": it.get("tip_what") or it["tip_title"], "When": it["tip_when"],
                     "More": it["tip_more"] or " ", "Calendar": calendars.label(it["cal"])})
    df = pd.DataFrame(rows)
    row_order = sorted(df["row"].unique())
    cals = [c for c in C.CALENDARS if c in set(df["cal"])]
    sw = {c: swatch(c) for c in cals}
    stroke = alt.Scale(domain=cals, range=[sw[c]["bar"] for c in cals])
    x = alt.X("s:T", title=None, scale=alt.Scale(domain=[lo.isoformat(), hi.isoformat()]),
              axis=alt.Axis(format="%-I %p", tickCount="hour", labelAngle=0,
                            grid=True, gridDash=[2, 3], orient="top", domain=False, ticks=False, labelPadding=6))
    y = alt.Y("row:N", title=None, sort=row_order,
              axis=alt.Axis(labelExpr="split(datum.value, '|')[2] == '0' ? split(datum.value, '|')[1] : ''",
                            labelLimit=round(200 * k), labelFontWeight="bold", labelFontSize=round(12 * k),
                            ticks=False, domain=False,
                            labelPadding=10, grid=False))
    pick = alt.selection_point(name="pick", fields=["key"], on="click", empty=False)
    # The hover text's first line says its status in words ("✕ No instructor", "⚠︎ Conflict: …"), then the rest.
    tooltip = [alt.Tooltip("Status:N", title=" "), "What:N", "When:N", "Calendar:N", alt.Tooltip("More:N", title=" ")]
    bar_px = round(height_step * 0.78)
    # Each bar's look (bar_look): the calendar's colors, a missing instructor filled red, needs people an orange
    # border; a draft or an estimate dotted (_DASH).
    bars = alt.Chart(df).mark_bar(cornerRadius=4, height=bar_px, cursor="pointer").encode(
        x=x, x2="e:T", y=y,
        fill=alt.Fill("fillc:N", scale=None, legend=None),
        stroke=alt.Stroke("strokec:N", scale=None, legend=None),
        strokeDash=alt.StrokeDash("dash:N", scale=alt.Scale(domain=["solid", "dashed", "dotted"],
                                                            range=[[1, 0], [5, 3], [2, 2]]), legend=None),
        strokeWidth=alt.condition(pick, alt.value(2.5), alt.StrokeWidth("sw:Q", scale=None, legend=None)),
        tooltip=tooltip,
    ).add_params(pick)
    accent = alt.Chart(df).mark_tick(thickness=4, size=bar_px, xOffset=2, cornerRadius=2).encode(
        x="s:T", y=alt.Y("row:N", sort=row_order), color=alt.Color("cal:N", scale=stroke, legend=None),
        tooltip=tooltip)
    # A label fits inside its bar, measured in pixels on the chart's own time scale ("x", shared by the layers), at
    # whatever width the chart is drawn: the longest that fits with room to spare (LABEL_IN after the bar's start,
    # LABEL_END before its end), so it never touches or crosses the bar's edge: everyone on it, fewer people, the
    # title alone, without a lesson's initials, the program code and start, the code (label_steps). Widths are
    # generous guesses (text_px, a few pixels over every label the sample has, in either font), so a word is never
    # cut to "…"; the limit is only a guard, 2 px short of the bar's end. A bar too short for any of them (a
    # 15-minute "Open the building") names itself just after its end, in the empty time up to the next bar on its
    # row or the "Now" line (next_start), or says nothing there; it still opens on a click, and its hover text and
    # Details say it all.
    room = f"(scale('x', toDate(datum.e)) - scale('x', toDate(datum.s)) - {LABEL_IN + LABEL_END})"
    room_after = f"(scale('x', toDate(datum.n)) - scale('x', toDate(datum.e)) - {LABEL_GAP + LABEL_END})"
    look = {"align": "left", "baseline": "middle", "fontSize": font_px, "cursor": "pointer"}
    pinned = bool(df["pinned"].any())
    pin_d = round(PIN_PX * k)        # a pin's width; its words start PIN_GAP after it
    pin_room = pin_d + PIN_GAP
    # On a bar with a pin its words start after the pin and have that much less room (each bar its own, in Vega).
    room_in = f"({room} - (datum.pinned ? {pin_room} : 0))" if pinned else room
    labels = alt.Chart(df).mark_text(  # inside its bar: white on a red bar, else the page's ink
        dx=alt.ExprRef(f"datum.pinned ? {LABEL_IN + pin_room} : {LABEL_IN}") if pinned else LABEL_IN,
        text=alt.ExprRef(fit_expr(room_in, n_in, "t", "wt")),
        limit=alt.ExprRef(f"max(1, {room_in} + {LABEL_END - 2})"), **look,
    ).encode(x="s:T", y=alt.Y("row:N", sort=row_order), color=alt.Color("inkc:N", scale=None, legend=None),
             tooltip=tooltip)
    after = alt.Chart(df).mark_text(
        dx=LABEL_GAP, limit=alt.ExprRef(f"max(1, {room_after} + {LABEL_END - 2})"), color=text_color, **look,
        text=alt.ExprRef(f"{room_in} >= datum.wmin ? '' : {fit_expr(room_after, n_after, 'a', 'wa')}"),
    ).encode(x="e:T", y=alt.Y("row:N", sort=row_order), tooltip=tooltip)
    layers = [bars, accent]
    if df["conflict"].any():
        # A conflict: a dashed outline in the conflict color just outside its bar (theme.CONFLICT), drawn under it,
        # so the bar's own edge (dotted as a draft) still shows.
        ring = theme.conflict_colors(is_dark(), settings().contrast)["border"]
        outline = alt.Chart(df).transform_filter("datum.conflict").mark_bar(
            cornerRadius=5, height=bar_px + 6, fillOpacity=0, stroke=ring, strokeWidth=2, strokeDash=[5, 3],
            cursor="pointer").encode(x=x, x2="e:T", y=y, tooltip=tooltip)
        layers = [outline, *layers]
    if now_shown:  # over the bars, under their words; navy (light blue in dark mode): orange means "needs people"
        now_df = pd.DataFrame({"t": [pd.Timestamp(now).isoformat()], "tag": [f"Now {rules.fmt_time(now)}"]})
        layers.append(alt.Chart(now_df).mark_rule(color=pal()["heading"], strokeWidth=2).encode(
            x="t:T", tooltip=[alt.Tooltip("tag:N", title=" ")]))
    if pinned:  # a navy disc with its number, LABEL_IN - 2 into the bar, on a bar wide enough to hold it
        fits = f"(scale('x', toDate(datum.e)) - scale('x', toDate(datum.s))) >= {LABEL_IN - 2 + pin_d + LABEL_END}"
        centre = LABEL_IN - 2 + pin_d / 2
        layers.append(alt.Chart(df).transform_filter("datum.pinned").mark_circle(
            xOffset=centre, opacity=1, color=pal()["heading"], cursor="pointer",
            size=alt.ExprRef(f"{fits} ? {round(3.1416 * (pin_d / 2) ** 2)} : 0"),
        ).encode(x="s:T", y=alt.Y("row:N", sort=row_order), tooltip=tooltip))
        layers.append(alt.Chart(df).transform_filter("datum.pinned").mark_text(
            dx=centre, align="center", baseline="middle", fontSize=round(11 * k), fontWeight="bold",
            color=pal()["card"], cursor="pointer", text=alt.ExprRef(f"{fits} ? datum.pin : ''"),
        ).encode(x="s:T", y=alt.Y("row:N", sort=row_order), tooltip=tooltip))
    layers += [labels, after]
    chart = style_chart(alt.layer(*layers).properties(height=alt.Step(height_step))).configure_view(stroke=None)
    counts = calendar_counts(pd.DataFrame({"cals": [[it["cal"]] for it in items]}))
    alt_text = (f"Timeline for {day:%A, %B} {day.day}, from {rules.fmt_time(lo)} to {rules.fmt_time(hi)}: "
                + "; ".join(f"{calendars.label(c)}, {n} item{'s' if n != 1 else ''}" for c, n in counts.items())
                + (f". A line across it marks now, {rules.fmt_time(now)}" if now_shown else "")
                + ". For the same day as a list, choose Show schedules as: Lists in Accessibility & display.")
    widget = f"tl-{page}-{day}-{nonce('tl-' + page)}"

    def clicked() -> None:  # read before the page runs again: one click, one run, and the pop-up opens in it
        points = _picked(st.session_state.get(widget), "pick")
        hit = lookup.get(points[0].get("key")) if points and isinstance(points[0], dict) else None
        if hit:
            open_details(hit["ids"], page, f"{calendars.label(hit['cal'])} · {hit['tip_title']} · {hit['tip_when']}")
            bump("tl-" + page)  # a fresh chart next run: the bar doesn't stay picked

    with st.container(key=f"rb_hold_tl_{page}"):  # keeps its room while the chart is drawn anew (_theme_marker)
        st.altair_chart(chart, width="stretch", on_select=clicked, selection_mode="pick", alt=alt_text, key=widget)


