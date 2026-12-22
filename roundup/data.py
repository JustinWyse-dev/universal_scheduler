"""The only place pages get data from.

load_events(), load_staff() and load_resources() pick real or sample mode
(config.DATA_MODE / env DATA_MODE) and read the matching snapshot through
roundup/sources/. Pages never read files or call connectors themselves.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import away, calendars, eqsync, skisync
from . import config as C
from .schema import normalize_events, normalize_resources, normalize_staff, empty_events
from .salesforce import adapters as sf_adapters
from .salesforce import settings as sf_settings
from .sources import bigpicture, equestrian, manual, metabase, outlook, school, ski, ski_extra
from .sources.outlook import SNAPSHOT_FILE

_ROLE_FROM_TYPE = {
    "GF shift": "group facilitator",
    "MOD": "manager",
    "staff shift": "staff",
    "session": "instructor", "individual lesson": "instructor", "day group": "instructor",
    "overnight group": "instructor", "camp": "instructor", "offering": "instructor",
}
_ROLE_ORDER = ("program specialist", "group facilitator", "intern", "instructor", "manager", "volunteer", "staff")


@dataclass
class Snapshot:
    mode: str                     # "real" or "sample"
    folder: Path
    events: pd.DataFrame
    staff: pd.DataFrame
    resources: pd.DataFrame
    refreshed_at: str = ""
    window: tuple[str, str] = ("", "")
    messages: list[str] = field(default_factory=list)
    # Rows dropped because a start or end time was missing (shown on About the data).
    missing_times: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Ski & Snowboard: Salesforce bookings against the ski sheet, one row per day and half day (skisync).
    ski_sync: pd.DataFrame = field(default_factory=pd.DataFrame)
    # When the ski sheet was imported (real mode; it arrives separately from /refresh-data).
    ski_imported_at: str = ""
    # Equestrian: the session sheet's groups against the NAC Equestrian Outlook calendar (eqsync).
    eq_sync: pd.DataFrame = field(default_factory=pd.DataFrame)
    # When the Equestrian sheet was imported (real mode), and its cleaned rows (volunteer shifts).
    eq_imported_at: str = ""
    eq_rows: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Salesforce: which backend read it ("sample", "snapshot" or "live") and each source's "as of".
    sf_mode: str = ""
    salesforce: dict = field(default_factory=dict)
    # Ski & Snowboard volunteer shifts and CE trainings, as counts (None: no export yet).
    ski_volunteers: pd.DataFrame | None = None
    ski_ce: pd.DataFrame | None = None
    # Groups & Military's Big Picture plan: groups, days, people and lodge rooms (empty until imported).
    big_picture: pd.DataFrame = field(default_factory=pd.DataFrame)


def resolve_mode(requested: str | None = None) -> str:
    mode = (requested or C.DATA_MODE or "auto").lower()
    has_real = (C.RAW_DIR / SNAPSHOT_FILE).exists()
    if mode == "real":
        return "real" if has_real else "sample"
    if mode == "sample":
        return "sample"
    return "real" if has_real else "sample"


def _read_refresh_info(folder: Path) -> tuple[str, tuple[str, str]]:
    path = folder / "refreshed_at.txt"
    if not path.exists():
        return "", ("", "")
    info = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line)
    return info.get("refreshed_at", ""), (info.get("window_start", ""), info.get("window_end", ""))


def build_staff(raw: pd.DataFrame, overrides: pd.DataFrame | None = None) -> pd.DataFrame:
    """People seen as attendees on shared calendars, with inferred department and role."""
    people: dict[str, dict] = {}
    if not raw.empty and "staff" in raw.columns:
        for ev in raw.to_dict("records"):
            ids = ev.get("staff") if isinstance(ev.get("staff"), list) else []
            names = ev.get("staff_names") if isinstance(ev.get("staff_names"), list) else [""] * len(ids)
            emails = ev.get("staff_emails") if isinstance(ev.get("staff_emails"), list) else [""] * len(ids)
            # Sources that know each person's role on the event (the ski schedule) say so.
            given = ev.get("staff_roles") if isinstance(ev.get("staff_roles"), list) else [""] * len(ids)
            for sid, name, email, given_role in zip(ids, names, emails, given):
                p = people.setdefault(sid, {"names": Counter(), "emails": set(), "depts": Counter(), "roles": set()})
                if name:
                    p["names"][name] += 1
                if email:
                    p["emails"].add(email.lower())
                if ev.get("department") and ev["department"] != C.UNASSIGNED and ev.get("event_type") not in ("MOD", "meeting"):
                    p["depts"][ev["department"]] += 1
                role = given_role or _ROLE_FROM_TYPE.get(ev.get("event_type"))
                if calendars.is_intern_shift(ev, roles=True):
                    role = "intern"
                if role:
                    p["roles"].add(role)
    rows = []
    for sid, p in people.items():
        roles = sorted(p["roles"], key=lambda r: _ROLE_ORDER.index(r) if r in _ROLE_ORDER else 99)
        role = roles[0] if roles else "staff"
        rows.append({
            "staff_id": sid,
            "name": p["names"].most_common(1)[0][0] if p["names"] else sid,
            "email": "; ".join(sorted(p["emails"])),
            "department": p["depts"].most_common(1)[0][0] if p["depts"] else C.UNASSIGNED,
            "role": role, "roles_seen": roles,
            "hourly": role not in C.SALARIED_ROLES, "max_weekly_hours": C.HOURLY_MAX_WEEKLY_HOURS,
        })
    staff = pd.DataFrame(rows, columns=["staff_id", "name", "email", "department", "role", "roles_seen",
                                        "hourly", "max_weekly_hours"])
    if overrides is not None and not overrides.empty:
        staff = apply_overrides(staff, overrides)
    return normalize_staff(staff)


def apply_overrides(staff: pd.DataFrame, overrides: pd.DataFrame) -> pd.DataFrame:
    """staff_overrides.csv: match by staff_id, email or name; set role/department/hourly/max hours."""
    staff = staff.copy()
    for o in overrides.fillna("").astype(str).to_dict("records"):
        mask = pd.Series(False, index=staff.index)
        if o.get("staff_id"):
            mask |= staff["staff_id"] == o["staff_id"]
        if o.get("email"):
            mask |= staff["email"].str.lower().str.contains(o["email"].lower(), regex=False)
        if o.get("name"):
            mask |= staff["name"].str.lower() == o["name"].lower()
        if not mask.any():
            continue
        for col in ("role", "department"):
            if o.get(col):
                staff.loc[mask, col] = o[col]
        if o.get("hourly"):
            staff.loc[mask, "hourly"] = o["hourly"].lower() in ("true", "1", "yes", "y")
        if o.get("max_weekly_hours"):
            staff.loc[mask, "max_weekly_hours"] = float(o["max_weekly_hours"])
    return staff


def build_resources(events: pd.DataFrame) -> pd.DataFrame:
    """Rooms, vehicles and lodge rooms seen in events, plus config placeholders (bikes, horses)."""
    rows = []
    # Only rooms with their own booking mailbox are exclusive; a space named in a
    # location ("Observation Room", "The Hub") is an area several groups can share.
    bookable = set(C.ROOM_MAILBOXES.values()) - set(C.SHARED_AREAS)
    for room in sorted({r for rs in events["rooms"] for r in rs}):
        loc = next((l for l, rs in C.LOCATIONS.items() if room in rs), "")
        if room.lower().startswith("lodge room"):
            rows.append({"resource_id": room, "name": room, "resource_type": "lodge room", "location": "The Ranch"})
        elif room in bookable:
            rows.append({"resource_id": room, "name": room, "resource_type": "room", "location": loc})
        else:
            rows.append({"resource_id": room, "name": room, "resource_type": "area", "location": loc})
    for v in sorted({v for vs in events["vehicles"] for v in vs}):
        prefix = re.match(r"[A-Z]+", v).group(0) if re.match(r"[A-Z]+", v) else ""
        kind = C.VEHICLE_KINDS.get(prefix, "Vehicle")
        rows.append({"resource_id": v, "name": f"{kind} {v[len(prefix):]}", "resource_type": "vehicle", "location": ""})
    # Horses named on the Equestrian session sheet; the placeholder horses stand in until there are some.
    sheet = events[events["source"] == equestrian.SOURCE] if "source" in events.columns else events.iloc[0:0]
    horses = sorted({h for hs in sheet["equipment"] for h in hs})
    for h in horses:
        rows.append({"resource_id": h, "name": h, "resource_type": "horse", "location": equestrian.LOCATION})
    for p in C.PLACEHOLDER_RESOURCES:
        if horses and p.get("resource_type") == "horse":
            continue
        rows.append({**p, "source": "placeholder"})
    df = pd.DataFrame(rows)
    df["source"] = df.get("source", pd.Series(dtype=str)).fillna("events")
    return normalize_resources(df)


def load_snapshot(mode: str | None = None, folder: Path | None = None) -> Snapshot:
    from . import sampleshift  # sample mode: `folder`, or data/sample/ moved forward to follow today
    mode = resolve_mode(mode)
    folder = C.RAW_DIR if mode == "real" else Path(folder or sampleshift.folder())
    refreshed, window = _read_refresh_info(folder)
    # Salesforce bookings come through roundup/salesforce/ only (sample, snapshot or live backend).
    reader, messages = sf_settings.get_reader(mode, folder, refreshed)
    sf_window = sf_settings.live_window(mountain_today()) if reader.mode == "live" else (None, None)
    frames = [outlook.load(folder, C.MASK_PARTICIPANT_NAMES), sf_adapters.load_events(reader, *sf_window),
              ski.load(folder), school.load(folder), equestrian.load(folder)]
    if mode == "real":
        manual_df, messages = manual.load(C.MANUAL_DIR)
        frames.append(manual_df)
    frames = [f.dropna(axis=1, how="all") for f in frames if not f.empty]
    raw = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    raw = eqsync.link_instructors(raw)
    overrides_path = folder / "staff_overrides.csv"
    overrides = pd.read_csv(overrides_path, dtype=str) if overrides_path.exists() else None
    staff = build_staff(raw, overrides)
    events = normalize_events(raw) if not raw.empty else empty_events()
    no_time = events["start"].isna() | events["end"].isna()
    missing = events.loc[no_time, ["source", "calendar", "title", "event_type"]].reset_index(drop=True)
    events = events[~no_time].sort_values("start").reset_index(drop=True)
    events, eq_sync = eqsync.merge(events, window)
    events = calendars.assign(events, staff)
    # Who on each lesson is on time off in the sources (Outlook, the ski sheet): planning.merge marks it again
    # with the time off approved in Roundup.
    events = away.mark(events, staff)
    if mode == "sample":
        events["web_link"] = ""  # invented events aren't in Outlook or Salesforce: nothing to open
    from . import rulecache
    rulecache.load(folder)  # rule results saved with these files (refresh.py, sample_data): read, not redone
    return Snapshot(mode, folder, events, staff, build_resources(events), refreshed, window, messages, missing,
                    skisync.build(events, staff), _imported_at(folder / C.SKI_SCHEDULE_FILE) if mode == "real" else "",
                    eq_sync, _imported_at(folder / C.EQUESTRIAN_SCHEDULE_FILE) if mode == "real" else "",
                    equestrian.read_rows(folder), reader.mode, reader.status(),
                    ski_extra.load_volunteers(folder), ski_extra.load_ce(folder), bigpicture.load(folder))


def load_group_history(mode: str | None = None) -> pd.DataFrame:
    """Past group bookings by organization, for the Sales page (empty until /refresh-data pulls them)."""
    from . import sampleshift
    return metabase.load_group_history(C.RAW_DIR if resolve_mode(mode) == "real" else sampleshift.folder())


def _imported_at(path: Path) -> str:
    """A program sheet's own "as of": when import_schedule last wrote it."""
    if not path.exists():
        return ""
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="minutes")


def snapshot_stamp(mode: str | None = None) -> float:
    """Changes whenever /refresh-data writes new files, so cached loads refresh. In sample mode it also
    changes each week the sample moves to follow today (roundup/sampleshift.py), so a page cached by the stamp
    alone never keeps last week's copy on a server that runs across a Monday."""
    real = resolve_mode(mode) == "real"
    folder = C.RAW_DIR if real else C.SAMPLE_DIR
    files = [p for p in folder.glob("*.csv")] + [folder / "refreshed_at.txt"]
    manual_files = list(C.MANUAL_DIR.glob("*")) if C.MANUAL_DIR.exists() else []
    stamp = max((p.stat().st_mtime for p in files + manual_files if p.exists()), default=0.0)
    if not real and C.SAMPLE_FOLLOWS_TODAY:
        from . import sampleshift
        stamp += sampleshift.weeks_ahead(mountain_today())
    if sf_settings.sf_mode(resolve_mode(mode)) == "live":  # live data has no file to watch: look again on a timer
        step = C.SF_LIVE_REFRESH_SECONDS
        stamp = max(stamp, (datetime.now().timestamp() // step) * step)
    return stamp


@dataclass
class SourceTime:
    """One source's "as of": when Roundup last got a copy, whether that copy is good, and where it stops."""
    key: str
    label: str
    as_of: str          # ISO time, "" when never read
    ok: bool = True     # False: the last read failed and this is the last good copy
    note: str = ""      # plain words: what it holds, or why it's missing
    stale: bool = False
    # The last day the copy has data for (None: no copy, or nothing dated in it). Past it an empty day means
    # "not in Roundup yet", never "nothing booked": pages say so with where_data_stops().
    covers_to: date | None = None


def _timestamp(as_of: str) -> pd.Timestamp | None:
    try:
        ts = pd.Timestamp(as_of)
    except (ValueError, TypeError):
        return None
    if ts is pd.NaT:
        return None
    return ts.tz_convert(C.TIMEZONE).tz_localize(None) if ts.tzinfo is not None else ts


def _age_hours(as_of: str, now: datetime) -> float | None:
    ts = _timestamp(as_of)
    return None if ts is None else (pd.Timestamp(now) - ts).total_seconds() / 3600


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _last_day(events: pd.DataFrame, mask) -> date | None:
    """The last day these events reach (an event ending at midnight ends the day before)."""
    hit = events.loc[mask, ["start", "end"]] if not events.empty else events
    if hit.empty:
        return None
    last = (hit["end"] - pd.Timedelta(seconds=1)).where(hit["end"] > hit["start"], hit["start"])
    return last.max().date()


def _latest(values) -> date | None:
    days = pd.to_datetime(pd.Series(list(values), dtype=object), errors="coerce").dropna()
    return days.max().date() if not days.empty else None


def _handson_time(snap: "Snapshot") -> SourceTime:
    """The HandsOn Connect export, dropped in data/raw/manual/ (real data only; sources/manual.py reads it)."""
    label = "HandsOn Connect volunteer shifts"
    if snap.mode != "real":
        return SourceTime("handson", label, "", True, "Not in the sample data")
    files = manual.drop_files(snap.folder / C.MANUAL_DIR.name, manual.HANDSON)
    if not files:
        return SourceTime("handson", label, "", True, "No copy yet: put the HandsOn Connect export in "
                                                       "data/raw/manual/")
    newest = max(files, key=lambda p: p.stat().st_mtime)
    return SourceTime("handson", label, _imported_at(newest), True, "Dropped in data/raw/manual/")


def _covers_to(snap: "Snapshot") -> dict[str, date | None]:
    """The last day each source's copy covers. A loaded snapshot never changes (pages share one cached copy),
    so this is worked out once per snapshot: a page asks several times a run."""
    ends = getattr(snap, "_ends", None)
    if ends is None:
        ends = snap._ends = _find_ends(snap)
    return ends


def _find_ends(snap: "Snapshot") -> dict[str, date | None]:
    """Outlook and Salesforce are copied for a window (/refresh-data's, or the live reader's), so they stop
    where it ends; a sheet, plan or export stops on its last day."""
    ev = snap.events
    src = ev["source"] if not ev.empty else pd.Series(dtype=str)
    window_end = _day(snap.window[1])
    sf_end = sf_settings.live_window(mountain_today())[1] if snap.sf_mode == "live" else window_end
    out = {"outlook": window_end or _last_day(ev, src == "outlook")}
    for key, source in (("offerings", "portal"), ("gomeddo_reservations", "lodge"),
                        ("group_estimates", "group_estimates")):
        s = (snap.salesforce or {}).get(key)
        if s is not None and s.rows:
            out[f"sf:{key}"] = sf_end or _last_day(ev, src == source)
    out["ski"] = max(skisync.sheet_days(ev), default=None)
    rows = snap.eq_rows
    out["equestrian"] = _latest(rows["date"]) if rows is not None and "date" in rows else None
    for key, frame in (("ski_volunteers", snap.ski_volunteers), ("ski_ce", snap.ski_ce)):
        out[key] = _latest(frame["date"]) if frame is not None and "date" in frame else None
    plan = snap.big_picture
    out["big_picture"] = _latest(plan["last_day"]) if plan is not None and "last_day" in plan else None
    out["school"] = _last_day(ev, src == "school_district")
    if snap.mode == "real":
        drops = {manual.calendar_name(p) for p in manual.drop_files(snap.folder / C.MANUAL_DIR.name, manual.HANDSON)}
        out["handson"] = (_last_day(ev, (src == "manual") & ev["calendar"].isin(drops))
                          if drops and not ev.empty else None)
    return out


def source_times(snap: "Snapshot", now: datetime | None = None) -> list[SourceTime]:
    """Every source's "as of" and the last day it covers, oldest problem first.

    A copy older than STALE_AFTER_HOURS is stale, in both modes. Real data goes by the real clock (`now`, Utah
    time by default). Sample data has an invented clock, as fresh as its newest source, so a sample source is
    stale only when it is that much older than the newest one (whatever the real date)."""
    now = now or mountain_now()
    out = [SourceTime("outlook", "Outlook shared calendars", snap.refreshed_at, note="Copied by /refresh-data")]
    for key, s in (snap.salesforce or {}).items():
        if not s.ok and not s.as_of:
            out.append(SourceTime(f"sf:{key}", s.label, "", False, s.message))
        elif s.rows or s.ok:
            note = s.message or f"{s.rows} record{'s' if s.rows != 1 else ''}"
            out.append(SourceTime(f"sf:{key}", s.label, s.as_of, s.ok, note))
        else:
            out.append(SourceTime(f"sf:{key}", s.label, "", True, s.message or "Not read in this mode"))
    sheet_time = snap.refreshed_at if snap.mode == "sample" else ""
    for key, label, stamp, file in (("ski", "Ski & Snowboard sheet", snap.ski_imported_at, C.SKI_SCHEDULE_FILE),
                                    ("equestrian", "Equestrian session sheet", snap.eq_imported_at,
                                     C.EQUESTRIAN_SCHEDULE_FILE),
                                    ("ski_volunteers", "Ski volunteer shifts", "", C.SKI_VOLUNTEERS_FILE),
                                    ("ski_ce", "Ski CE trainings", "", C.SKI_CE_FILE),
                                    ("big_picture", "Big Picture plan (Groups & Military)", "", C.BIG_PICTURE_FILE),
                                    ("school", "SLC School District term", "", C.SCHOOL_DISTRICT_FILE)):
        path = snap.folder / file
        when = stamp or (sheet_time if path.exists() else "") or (_imported_at(path) if snap.mode == "real" else "")
        out.append(SourceTime(key, label, when, True, "Imported from a file" if path.exists() else
                              "No copy yet: import the sheet to add it"))
    out.append(_handson_time(snap))
    ends = _covers_to(snap)
    for s in out:
        s.covers_to = ends.get(s.key) if s.as_of else None
    if snap.mode != "real":  # the sample's own clock: as fresh as its newest source
        stamps = [t for t in (_timestamp(s.as_of) for s in out if s.as_of) if t is not None]
        now = max(stamps).to_pydatetime() if stamps else None
    for s in out:
        # A term calendar kept by hand changes once a term, and a HandsOn Connect export comes when someone drops
        # one in data/raw/manual/ (not with /refresh-data): their age says nothing, so it never makes "Some data
        # may be out of date" a banner on every page. Where each stops still shows (covers_to).
        if s.key in ("school", "handson") or now is None:
            continue
        age = _age_hours(s.as_of, now) if s.as_of else None
        s.stale = age is not None and age > C.STALE_AFTER_HOURS
    return out


def source_ends(snap: "Snapshot") -> dict[str, date]:
    """Source key -> the last day its copy covers (only the sources that have one)."""
    return {s.key: s.covers_to for s in source_times(snap) if s.covers_to}


# How the one plain line names each source: (who, what comes later, "on" a sheet or "in" a copy).
_STOPS = {
    "outlook": ("Roundup's copy of the Outlook calendars", "days", "in"),
    "sf:offerings": ("Roundup's copy of Salesforce offerings", "days", "in"),
    "sf:gomeddo_reservations": ("Roundup's copy of GoMeddo reservations", "days", "in"),
    "sf:group_estimates": ("Roundup's copy of Salesforce group estimates", "days", "in"),
    "ski": ("The ski sheet", "days", "on"),
    "equestrian": ("The session sheet", "weeks", "on"),
    "ski_volunteers": ("The volunteer sheet", "days", "on"),
    "ski_ce": ("The CE training sheet", "days", "on"),
    "big_picture": ("The Big Picture plan", "days", "on"),
    "school": ("The district's schedule", "days", "on"),
    "handson": ("The HandsOn Connect export", "shifts", "in"),
}


def stop_text(s: SourceTime) -> str:
    """'The session sheet ends Sat Dec 19; later weeks aren't on it yet.' ("" when it has no end)."""
    if s.covers_to is None:
        return ""
    who, later, prep = _STOPS.get(s.key, (f"Roundup's copy of {s.label}", "days", "in"))
    return f"{who} ends {s.covers_to:%a %b} {s.covers_to.day}; later {later} aren't {prep} it yet."


def where_data_stops(snap: "Snapshot", keys, last: date) -> str:
    """One plain line when an answer that runs to `last` reaches past where one of these sources stops, or "".

    Pages show it beside the answer (a week, a list of days, a date range), so an empty day past the end reads
    as "not in Roundup yet", never as "nothing booked". When several stop before `last`, the earliest is named.
    Keys are SourceTime keys: "outlook", "sf:offerings", "sf:gomeddo_reservations", "ski", "equestrian",
    "handson" and the rest of source_times()."""
    wanted = set(keys)
    stops = [s for s in source_times(snap) if s.key in wanted and s.covers_to and s.covers_to < last]
    return stop_text(min(stops, key=lambda s: s.covers_to)) if stops else ""


def mountain_now() -> datetime:
    """Wall-clock time in Utah (naive), whatever the machine's time zone."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
    except Exception:  # no tz database: fall back to the machine's clock
        return datetime.now()


def mountain_today() -> date:
    return mountain_now().date()


def load_events(mode: str | None = None) -> pd.DataFrame:
    return load_snapshot(mode).events


def load_staff(mode: str | None = None) -> pd.DataFrame:
    return load_snapshot(mode).staff


def load_resources(mode: str | None = None) -> pd.DataFrame:
    return load_snapshot(mode).resources


def app_today(events: pd.DataFrame, mode: str = "sample", window: tuple[str, str] = ("", "")) -> date:
    """Today (Mountain time) if the snapshot covers it, otherwise a date the snapshot does cover.

    The snapshot's own window decides when it has one: a booking months ahead doesn't make the empty
    weeks before it "covered" (the sample copy would otherwise open on blank days once its window
    has passed).
    """
    today = mountain_today()
    if events.empty:
        return today
    first, last = events["start"].min().date(), events["end"].max().date()
    try:
        first, last = date.fromisoformat(window[0]), date.fromisoformat(window[1])
    except (TypeError, ValueError, IndexError):
        pass  # no window on file: go by the events themselves
    if first <= today <= last:
        return today
    if mode == "sample" and first <= C.SAMPLE_ANCHOR_DATE <= last:
        return C.SAMPLE_ANCHOR_DATE
    return first if today < first else last
