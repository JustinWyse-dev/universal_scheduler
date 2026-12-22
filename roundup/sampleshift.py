"""The sample follows today: its two template weeks take turns, week after week.

The invented sample (`python -m roundup.sample_data`) is made around config.SAMPLE_ANCHOR_DATE (Mon Dec 7, 2026).
Its first two weeks are the templates: A, Dec 7-13, 2026, and B, Dec 14-20. Sample mode reads a "world" built
from them: real week k (counted from the anchor's week, negative before it) is template k % 2 moved by
7 x (k - k % 2) days. Whole weeks keep every weekday as it was, and every week is a full week of bookings with
the template week's planted conflicts. Each date keeps its bookings and ids when the window moves on (a plan made
for next week is still on the same booking after Monday): every id in a tiled row carries its real week's number
(tile_id), so no id appears twice and a date always gets the same ids. The world covers C.SAMPLE_WEEKS_BACK weeks
before today's week to C.SAMPLE_WEEKS_AHEAD weeks after it, and it is as of midnight today (as_of_today): in sample
mode the sample is Roundup's own database, current as of the start of each day, so a world is built for each day.

What happens to each sample file (every file in data/sample/ is in exactly one list; tests/test_sampleshift.py
checks it). Tiled (TILED): the field giving a row's home day, then the fields each copy gets its own value of:
- outlook_events.csv: start; event_id.
- portal_offerings.csv: start_date_c; id, name.
- lodge.csv: b_25_start_date_c; name (a stay's event id is lodge:<name>:<room>).
- group_estimates.csv: service_date; id.
- big_picture.csv: first_day.
- equestrian_schedule.csv: date (its ids hash date, sheet and row; the sheet's tab, "Week of Dec 07", moves too).
- school_district.csv, ski_schedule.csv, ski_volunteers.csv, ski_ce_trainings.csv: date (their ids hash it; the
  ski sheet's participant keys stay as they are, each week's lessons keeping theirs, as its bookings' do).
- ski_coverage.csv: day; request_id.
- salesforce/offerings.json: Start_Date__c; Id, Name.
- salesforce/gomeddo_reservations.json: B25__Start_Date__c; Id, Name (the same Names as lodge.csv's).
- salesforce/group_estimates.json: _roundup_extra.service_date; Id.
- salesforce/volunteer_occurrences.json: Start_Date_Time__c, an instant (its Utah date); Id. The opportunity,
  location and coordinator it points at stay the same records.
- salesforce/ski_bookings.json: date; Id, booking_key (its participant keys stay, as the sheet's do).
Re-keyed (REKEYED): salesforce/volunteer_signup_counts.json, one row per tiled occurrence. Following today
(FOLLOW_TODAY): group_history.csv, past group bookings, moved by 7 x weeks_ahead(today) days (the Sales page looks
a year back). Copied as they are (COPIED): staff_overrides.csv, hoc_import_template.csv, ski_checkoffs.csv and
salesforce/gomeddo_resources.json. Written fresh (WRITTEN): refreshed_at.txt. Made again from the world's own
files (REBUILT): the ski sheet's and the ski bookings' two copies in snapshots/ (ski_snapshots, at the world's "as
of"). Never copied (DERIVED): store_seed.json and rule_results.json; each world gets its own (seed_file). Every
Salesforce fixture's "as of" is the world's, and each tiled record's attributes.url names its own Id. Nothing in a
world is booked or asked after its "as of" (_follow_clock: a ski booking's "created", a lesson coverage request's
"requested_on"), and one ski lesson is booked just before it, so the ski copies have a new booking on any day.

Left out: every row whose home day is outside the two template weeks (the committed window's other weeks, Nov 30
to Dec 6 and Dec 21 to Jan 3, and a few bookings in 2027), and any row longer than 14 days, which would run into
its own next copy (none today). With them go three rows that start before template A and run into it: the
six-week session banner (Nov 30 to Jan 4), a lodge resident's stay (Dec 2 to Jan 16) and a Sunday-to-Tuesday ski
training. Lodge rooms are listed from stays, so the world has no Lodge Rooms 104, 105 or 201. A row with no home
day is kept once, as it is.

The rules tied to the time of year follow the template, not the real date: every week of the world is a December
week, so sample mode judges each day's season on its template day (`template_day`, through `seasons(mode)` and
rules.judging_seasons_by; config.SKI_SEASON, config.SEASONS and the arena's horse limits), and the world keeps the
committed sample's hits all year: no ski lesson is "outside ski season" in May, and Winter's limits hold in July.
The seed's words keep the real calendar (its availability requests are named from their first day, a real date),
and the ski Season tab, which reads config.SKI_SEASON, shows the world's own weeks once they leave the real season.

- `weeks_ahead(today)`: whole weeks from the anchor's week to today's, never back.
- `as_of_today(today)`: the sample's "as of" on `today`, midnight in Utah.
- `shift_text(text, days)`: every date in a file's text, moved by `days`.
- `window(today)`: the real weeks the world covers; `home_day`, `tile_id`, `week_index`, `week_no`: the parts.
- `template_day(d)`: the template day a real day is a copy of; `seasons(mode)`: how the rules judge seasons there.
- `world_id()`: what the world is made from (the sample's files but REBUILT and DERIVED, and TILING_VERSION).
- `ski_snapshots(folder, as_of)`: the two copies of the ski sheet and the ski bookings, with what changed between
  them planted relative to `as_of` (sample_data calls it for data/sample, _write_world for each world).
- `folder(today)`: the folder sample mode reads: the world (built once a day, in the temp folder, and reused),
  or data/sample/ itself with the setting off or where no world can be written (data.load_snapshot then reads it
  as of midnight today too).
- `seed_file(today)`: the store seed for that folder. A world gets its own, built from its snapshot (its ids are
  not the committed sample's), and its rule results (rule_results.json, roundup/rulecache.py) are worked out then
  too, so a restart that day only reads them. A failure there never stops the seed; the rules are then simply
  worked out.

On by default; ROUNDUP_SAMPLE_FOLLOWS_TODAY=0 shows the sample on its own dates (config.SAMPLE_FOLLOWS_TODAY).
The tests run with it off. Only config and the standard library are imported here (the rest inside
functions), so data.py and store.py can use this module without an import cycle.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as C

COPIES = "roundup-sample"  # <temp folder>/roundup-sample/<signature>-<first Monday>-<last Monday>-<the world's day>
KEEP_DAYS = 8              # older copies are removed (best effort) when a new one is built
_LOCK = threading.RLock()  # one build at a time in this process
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Bump by hand whenever a change here would give any date different bookings or ids: world_id() changes with it.
TILING_VERSION = 2
TEMPLATES = 2                            # template weeks: A (the anchor's week), then B
LONGEST = timedelta(days=7 * TEMPLATES)  # a row longer than this would run into its own next copy
EPOCH = date(2000, 1, 3)                 # a Monday: tiled ids carry the real week's number counted from it
_SF_ID = re.compile(r"^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$")  # a Salesforce record Id, as exports/common.SF_ID


@dataclass(frozen=True)
class Tiled:
    """How a tiled file's rows are read: `home`, the field giving a row's home day (a dotted path in a JSON
    record); `ids`, the fields each copy gets its own value of; `end`, the field giving where the row ends ("":
    on its home day), which is the last day itself when `last_day`."""
    home: str
    ids: tuple[str, ...] = ()
    end: str = ""
    last_day: bool = False


TILED = {
    "outlook_events.csv": Tiled("start", ("event_id",), end="end"),
    "portal_offerings.csv": Tiled("start_date_c", ("id", "name")),
    "lodge.csv": Tiled("b_25_start_date_c", ("name",), end="b_25_end_date_c"),
    "group_estimates.csv": Tiled("service_date", ("id",)),
    "big_picture.csv": Tiled("first_day", end="last_day", last_day=True),
    "equestrian_schedule.csv": Tiled("date"),
    "school_district.csv": Tiled("date"),
    "ski_schedule.csv": Tiled("date"),
    "ski_volunteers.csv": Tiled("date"),
    "ski_ce_trainings.csv": Tiled("date"),
    "ski_coverage.csv": Tiled("day", ("request_id",)),
    "salesforce/offerings.json": Tiled("Start_Date__c", ("Id", "Name")),
    "salesforce/gomeddo_reservations.json": Tiled("B25__Start_Date__c", ("Id", "Name"), end="B25__End_Date__c"),
    "salesforce/group_estimates.json": Tiled("_roundup_extra.service_date", ("Id",)),
    "salesforce/volunteer_occurrences.json": Tiled("Start_Date_Time__c", ("Id",), end="End_Date_Time__c"),
    "salesforce/ski_bookings.json": Tiled("date", ("Id", "booking_key")),
}
# A file of rows keyed by another file's ids: (the key field, the tiled file it points into).
REKEYED = {"salesforce/volunteer_signup_counts.json": ("Occurrence__c", "salesforce/volunteer_occurrences.json")}
FOLLOW_TODAY = ("group_history.csv",)
COPIED = ("staff_overrides.csv", "hoc_import_template.csv", "ski_checkoffs.csv", "salesforce/gomeddo_resources.json")
WRITTEN = ("refreshed_at.txt",)
# The ski sheet's and the ski bookings' two copies (roundup/snapshots.py reads them, oldest first by the time inside),
# made from the folder's own ski_schedule.csv and salesforce/ski_bookings.json by ski_snapshots.
REBUILT = ("snapshots/ski/1.csv", "snapshots/ski/2.csv", "snapshots/ski_bookings/1.csv",
           "snapshots/ski_bookings/2.csv")
DERIVED = ("store_seed.json", "rule_results.json")  # store.SEED_FILE and rulecache.RESULTS_FILE

# A date, alone or starting a date-time: 2026-12-08, 2026-12-08T15:00:00, 2026-12-08 15:00,
# 2026-11-30T00:00:00Z, 2026-12-08T21:45:00.000+0000, 2026-12-07T07:00-07:00.
_DATE_TIME = re.compile(
    r"(?<!\d)(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})"
    r"(?:(?P<sep>[T ])(?P<h>\d{2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?P<frac>\.\d+)?)?"
    r"(?P<tz>Z|[+-]\d{2}:?\d{2})?)?(?!\d)")
# The Equestrian sheet's tabs: "Week of Dec 07".
_TAB = re.compile(r"\b(Week of )(" + "|".join(_MONTHS) + r") (\d{1,2})\b")


def weeks_ahead(today: date, anchor: date | None = None) -> int:
    """Whole weeks from the anchor's week to today's, never back: how far the past group bookings
    (group_history.csv) move to follow today."""
    anchor = anchor or C.SAMPLE_ANCHOR_DATE
    if isinstance(today, datetime):
        today = today.date()
    return max(0, (today - anchor).days // 7)


def as_of_today(today: date) -> str:
    """The sample's "as of" on `today`: midnight in Utah, with that date's offset ("2026-12-16T00:00-07:00";
    "-06:00" in daylight saving time). In sample mode the sample is Roundup's own database, current as of the start
    of each day: every sample source is as of this time, so the same staleness rules as real data's apply to it."""
    if isinstance(today, datetime):
        today = today.date()
    return datetime(today.year, today.month, today.day, tzinfo=ZoneInfo(C.TIMEZONE)).isoformat(timespec="minutes")


# ---------------------------------------------------------------------------
# Moving the dates in a file's text
# ---------------------------------------------------------------------------
def _offset(text: str) -> timedelta:
    if text == "Z":
        return timedelta(0)
    digits = text[1:].replace(":", "")
    size = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
    return -size if text[0] == "-" else size


def _offset_text(offset: timedelta, like: str) -> str:
    """`offset` written the way `like` was (+0000 or +00:00)."""
    minutes = int(offset.total_seconds() // 60)
    hh, mm = divmod(abs(minutes), 60)
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{hh:02d}:{mm:02d}" if ":" in like else f"{sign}{hh:02d}{mm:02d}"


def _move_instant(m: re.Match, day: date, days: int) -> str:
    """A date-time with an offset is an instant: the same Utah wall time `days` later, written back with the
    same offset notation (Utah's offset on the new date when it was in Utah's) and the same fraction."""
    zone = ZoneInfo(C.TIMEZONE)
    offset = _offset(m["tz"])
    instant = datetime(day.year, day.month, day.day, int(m["h"]), int(m["mi"]), int(m["s"] or 0),
                       tzinfo=timezone(offset))
    local = instant.astimezone(zone)
    moved = (local.replace(tzinfo=None) + timedelta(days=days)).replace(tzinfo=zone)
    if not offset:  # Z, +0000, +00:00: stays in UTC
        out, tz = moved.astimezone(timezone.utc), m["tz"]
    elif offset == local.utcoffset():  # written in Utah time: Utah's offset on the new date
        out = moved
        tz = _offset_text(moved.utcoffset(), m["tz"])
    else:  # another fixed offset: kept
        out, tz = moved.astimezone(timezone(offset)), m["tz"]
    text = f"{out:%Y-%m-%d}{m['sep']}{out:%H:%M}"
    if m["s"] is not None:
        text += f":{out:%S}{m['frac'] or ''}"  # whole days and offsets never change the fraction
    return text + tz


def _move_date_time(m: re.Match, days: int) -> str:
    try:
        day = date(int(m["y"]), int(m["mo"]), int(m["d"]))
        if m["tz"] is None or m.group(0)[10:] == "T00:00:00Z":
            # A date, a naive date-time (Utah wall time) or a date at midnight UTC (a Salesforce date field).
            return f"{day + timedelta(days=days):%Y-%m-%d}{m.group(0)[10:]}"
        if int(m["h"]) > 23 or int(m["mi"]) > 59 or int(m["s"] or 0) > 59:
            return m.group(0)
        return _move_instant(m, day, days)
    except (ValueError, OverflowError):  # not a real date: an id or a number that looks like one
        return m.group(0)


def _move_tab(m: re.Match, days: int, anchor: date) -> str:
    """"Week of Dec 07": the year is the one closest to the anchor; the zero padding stays."""
    month, day_text = _MONTHS.index(m[2]) + 1, m[3]
    options = []
    for year in (anchor.year - 1, anchor.year, anchor.year + 1):
        try:
            options.append(date(year, month, int(day_text)))
        except ValueError:
            continue
    if not options:
        return m.group(0)
    moved = min(options, key=lambda d: abs((d - anchor).days)) + timedelta(days=days)
    number = f"{moved.day:02d}" if len(day_text) == 2 else str(moved.day)
    return f"{m[1]}{_MONTHS[moved.month - 1]} {number}"


def shift_text(text: str, days: int, anchor: date | None = None) -> str:
    """Every date in a file's text moved by `days` (a multiple of 7); all other text left alone.

    - Dates and naive date-times (2026-12-08, 2026-12-08T15:00:00, 2026-12-08 15:00): the date moves.
    - Exactly T00:00:00Z with no fraction is a date (Salesforce date fields): the date moves.
    - Any other date-time with an offset (Z, +0000, ±hh:mm) is an instant: its Utah wall time moves, so a
      9:00 lesson stays at 9:00 across daylight saving time.
    - The Equestrian sheet's tab names ("Week of Dec 07").
    """
    if not days:
        return text
    anchor = anchor or C.SAMPLE_ANCHOR_DATE
    text = _DATE_TIME.sub(lambda m: _move_date_time(m, days), text)
    return _TAB.sub(lambda m: _move_tab(m, days, anchor), text)


# ---------------------------------------------------------------------------
# The weeks: which template each real week is, and the ids its copies get
# ---------------------------------------------------------------------------
def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_index(d: date) -> int:
    """Real weeks from the anchor's week to d's: 0 is template A's own week, 1 template B's, -1 the week before."""
    if isinstance(d, datetime):
        d = d.date()
    return (monday(d) - monday(C.SAMPLE_ANCHOR_DATE)).days // 7


def week_no(k: int) -> int:
    """Real week k's number, counted in weeks from Mon Jan 3, 2000: what its copies' ids carry."""
    return (monday(C.SAMPLE_ANCHOR_DATE) + timedelta(weeks=k) - EPOCH).days // 7


def tile_id(value, week: int):
    """A row's id in the copy for real week number `week` (week_no). A Salesforce record Id stays one, 18
    characters with its own prefix: its first 4 characters, the week in 5 digits, then its last 9. Any other id
    gets "-W<week>"."""
    if not isinstance(value, str) or not value:
        return value
    if _SF_ID.match(value):
        return f"{value[:4]}{week:05d}{value[-9:]}"
    return f"{value}-W{week}"


def window(today: date) -> range:
    """The real weeks the world covers: C.SAMPLE_WEEKS_BACK before today's week to C.SAMPLE_WEEKS_AHEAD after it."""
    k0 = week_index(today)
    return range(k0 - C.SAMPLE_WEEKS_BACK, k0 + C.SAMPLE_WEEKS_AHEAD + 1)


def template_day(d: date) -> date:
    """The template day real day `d` is a copy of: d moved back by the whole weeks its week was moved forward
    (7 x (k - k % 2), k = week_index(d)), so always the same weekday between Mon Dec 7 and Sun Dec 20, 2026."""
    k = week_index(d)
    return d - timedelta(days=7 * (k - k % TEMPLATES))


def seasons(mode: str):
    """How the rules judge a day's time of year in `mode` (rules.judging_seasons_by): while the sample follows today,
    sample mode judges each day on its template day, so the moving sample, every week of it December's, is the
    winter it was made as whatever the real date (no ski lesson "outside ski season" in May, Winter's limits all
    year). None, each day itself, otherwise: real data, and the sample with the setting off. (Where no world can be
    written, sample mode reads data/sample itself: its template weeks are their own template days, and its other
    rows get the same hits either way.)"""
    return template_day if mode == "sample" and C.SAMPLE_FOLLOWS_TODAY else None


def _wall(text) -> datetime | None:
    """A date or date-time in a sample file as a Utah wall time, read as shift_text reads it: a date, a naive
    date-time and exactly T00:00:00Z (a Salesforce date field) as written; any other instant in Utah's time."""
    m = _DATE_TIME.match(str(text or "").strip())
    if not m:
        return None
    try:
        day = date(int(m["y"]), int(m["mo"]), int(m["d"]))
        if m["sep"] is None or m.group(0)[10:] == "T00:00:00Z":
            return datetime(day.year, day.month, day.day)
        clock = datetime(day.year, day.month, day.day, int(m["h"]), int(m["mi"]), int(m["s"] or 0))
        if m["tz"] is None:
            return clock
        instant = clock.replace(tzinfo=timezone(_offset(m["tz"])))
        return instant.astimezone(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
    except (ValueError, OverflowError):
        return None


def home_day(text) -> date | None:
    """The day a row belongs to, from its home field (None: it has none)."""
    wall = _wall(text)
    return wall.date() if wall else None


def _get(rec: dict, path: str):
    for part in path.split("."):
        rec = rec.get(part) if isinstance(rec, dict) else None
    return rec


def _too_long(rec: dict, spec: Tiled) -> bool:
    if not spec.end:
        return False
    start, end = _wall(_get(rec, spec.home)), _wall(_get(rec, spec.end))
    if start is None or end is None:
        return False
    if spec.last_day:
        end = datetime.combine(end.date() + timedelta(days=1), datetime.min.time())
    return end - start > LONGEST


def _split(rows: list[dict], spec: Tiled) -> tuple[list[list[dict]], list[dict]]:
    """(each template week's rows, the rows kept once); every other row is left out."""
    weeks: list[list[dict]] = [[] for _ in range(TEMPLATES)]
    once = []
    for rec in rows:
        day = home_day(_get(rec, spec.home))
        if day is None:
            once.append(rec)
            continue
        k = week_index(day)
        if 0 <= k < TEMPLATES and not _too_long(rec, spec):
            weeks[k].append(rec)
    return weeks, once


# ---------------------------------------------------------------------------
# What the world is made from
# ---------------------------------------------------------------------------
_WORLD_IDS: dict[tuple, str] = {}
_CODE_ID: list[str] = []


def _sample_files(where: Path | None = None) -> list[Path]:
    where = Path(where or C.SAMPLE_DIR)
    return [p for p in sorted(where.rglob("*"))
            if p.is_file() and p.relative_to(where).as_posix() not in DERIVED + REBUILT]


def world_id() -> str:
    """What the world is made from: TILING_VERSION and every data/sample file but the derived and rebuilt ones
    (each one's path and text, read with LF line endings, so a Windows checkout and Linux agree). Worked out again
    only when a file's size or change time changes."""
    files = _sample_files()
    stats = [p.stat() for p in files]
    key = (TILING_VERSION, str(C.SAMPLE_DIR),
           tuple((p.as_posix(), s.st_size, s.st_mtime_ns) for p, s in zip(files, stats)))
    found = _WORLD_IDS.get(key)
    if found is None:
        digest = hashlib.sha256(f"tiling {TILING_VERSION}\n".encode("utf-8"))
        for path in files:
            digest.update(path.relative_to(C.SAMPLE_DIR).as_posix().encode("utf-8") + b"\0")
            digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
        found = _WORLD_IDS[key] = digest.hexdigest()
        if len(_WORLD_IDS) > 8:
            _WORLD_IDS.pop(next(iter(_WORLD_IDS)))
    return found


def _code_id() -> str:
    """This module's own source: new tiling code builds new worlds."""
    if not _CODE_ID:
        _CODE_ID.append(hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest())
    return _CODE_ID[0]


def signature() -> str:
    """The name the world's folders start with: what the world is made from (world_id) and the code that tiles
    it. A new sample or new tiling code makes a new world."""
    return f"{world_id()[:12]}-{_code_id()[:6]}"


# ---------------------------------------------------------------------------
# Building the world
# ---------------------------------------------------------------------------
def _today() -> date:
    from .data import mountain_today
    return mountain_today()


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _tile_csv(text: str, spec: Tiled, weeks: range) -> str:
    reader = csv.DictReader(io.StringIO(text))
    fields = list(reader.fieldnames or [])
    by_template, once = _split(list(reader), spec)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for k in weeks:
        t = k % TEMPLATES
        days, week = 7 * (k - t), week_no(k)
        for row in by_template[t]:
            new = {f: shift_text(v, days) if isinstance(v, str) else v for f, v in row.items()}
            new.update({f: tile_id(row.get(f), week) for f in spec.ids})
            writer.writerow(new)
    writer.writerows(once)
    return out.getvalue()


def _tile_records(records: list[dict], spec: Tiled, weeks: range) -> tuple[list[dict], dict[str, list[str]]]:
    """The tiled records, and each template record's Id -> its copies' Ids."""
    by_template, once = _split(records, spec)
    out, copies = [], {}
    for k in weeks:
        t = k % TEMPLATES
        days, week = 7 * (k - t), week_no(k)
        for rec in by_template[t]:
            new = json.loads(shift_text(json.dumps(rec), days))
            new.update({f: tile_id(rec.get(f), week) for f in spec.ids if f in rec})
            old_id, new_id = rec.get("Id"), new.get("Id")
            attrs = new.get("attributes")
            if old_id and isinstance(attrs, dict) and str(attrs.get("url", "")).endswith(f"/{old_id}"):
                attrs["url"] = f"{attrs['url'][: -len(old_id)]}{new_id}"
            if old_id:
                copies.setdefault(old_id, []).append(new_id)
            out.append(new)
    for rec in once:
        if rec.get("Id"):
            copies.setdefault(rec["Id"], []).append(rec["Id"])
        out.append(rec)
    return out, copies


def _fixture(body: dict, records: list[dict], as_of: str) -> str:
    body = {**body, "records": records, "totalSize": len(records)}
    if isinstance(body.get("as_of"), str):
        body["as_of"] = as_of
    return json.dumps(body, indent=1) + "\n"


def _write_world(out: Path, today: date) -> None:
    """Every sample file as the world for `today` has it (the lists in the module docstring), into `out`, as of
    midnight that day (as_of_today): refreshed_at.txt, every Salesforce fixture and the ski copies alike."""
    weeks = window(today)
    as_of = as_of_today(today)
    src = C.SAMPLE_DIR
    copies: dict[str, dict[str, list[str]]] = {}

    def write(name: str, text: str) -> None:
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    for name, spec in TILED.items():
        if not (src / name).exists():
            continue
        text = _read(src / name)
        if name.endswith(".csv"):
            write(name, _tile_csv(text, spec, weeks))
            continue
        body = json.loads(text)
        records, copies[name] = _tile_records(body.get("records", []), spec, weeks)
        write(name, _fixture(body, records, as_of))
    for name, (key, into) in REKEYED.items():
        if not (src / name).exists():
            continue
        body = json.loads(_read(src / name))
        ids = copies.get(into, {})
        records = [{**r, key: new} for r in body.get("records", []) for new in ids.get(r.get(key), [])]
        write(name, _fixture(body, records, as_of))
    for name in FOLLOW_TODAY:
        if (src / name).exists():
            write(name, shift_text(_read(src / name), 7 * weeks_ahead(today)))
    for name in COPIED:
        if not (src / name).exists():
            continue
        if name.endswith(".json"):  # a fixture: its "as of" is the world's
            body = json.loads(_read(src / name))
            write(name, _fixture(body, body.get("records", []), as_of))
        else:
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / name, out / name)
    _follow_clock(out, as_of)  # nothing booked or asked after the "as of"; one lesson booked just before it
    ski_snapshots(out, as_of)  # the world's own two copies, at its "as of"
    first = monday(C.SAMPLE_ANCHOR_DATE) + timedelta(weeks=weeks[0])
    end = monday(C.SAMPLE_ANCHOR_DATE) + timedelta(weeks=weeks[-1] + 1)
    write("refreshed_at.txt", f"refreshed_at={as_of}\nwindow_start={first}\nwindow_end={end}\n")


# ---------------------------------------------------------------------------
# The ski sheet's and the ski bookings' two copies (REBUILT)
# ---------------------------------------------------------------------------
SNAPSHOT_GAP = timedelta(hours=6)              # the first copy is taken this long before the folder's "as of"
_HALF_START = {"AM": "09:00", "PM": "12:30"}   # a lesson's time when it has no start (sources/ski.py's windows)
_SKI_BOOKINGS = "salesforce/ski_bookings.json"


def _lesson_at(rec: dict) -> datetime | None:
    """When a sheet row's or a booking's lesson starts (its start, else its half day's), Utah wall time."""
    day = home_day(rec.get("date"))
    clock = str(rec.get("start") or _HALF_START.get(str(rec.get("half") or ""), "")).strip()
    m = re.match(r"^(\d{1,2}):(\d{2})", clock)
    if day is None or not m:
        return None
    return datetime(day.year, day.month, day.day, int(m.group(1)), int(m.group(2)))


def _on_grid(rec: dict) -> bool:
    return rec.get("kind") == "lesson" and rec.get("below_grid") != "1" and rec.get("status") != "cancelled"


def _soonest(recs: list[dict], fits) -> list[dict]:
    """The records with a lesson time that `fits(rec, time)`, soonest first (then in file order)."""
    found = [(t, i, r) for i, r in enumerate(recs) if (t := _lesson_at(r)) is not None and fits(r, t)]
    return [r for _, _, r in sorted(found, key=lambda x: (x[0], x[1]))]


def _plant_changes(rows: list[dict], books: list[dict], now: datetime) -> tuple[list[dict], list[dict]]:
    """The first copy of the sheet's rows and the bookings: the second's (`rows`, `books`) with what changed since
    taken back out. Each change goes on the soonest lesson after `now` that fits it; one that nothing fits is left
    out."""
    rows, books = [dict(r) for r in rows], [dict(b) for b in books]
    hours = timedelta(hours=C.SKI_DV_CHANGE_HOURS)
    day = timedelta(hours=24)
    then = now - SNAPSHOT_GAP

    def booking_of(row: dict) -> list[dict]:
        return [b for b in books if b.get("pkey") and b["pkey"] == row.get("pkey") and b["date"] == row["date"]]

    def row_of(book: dict) -> dict | None:
        found = [r for r in rows if r.get("kind") == "lesson" and r.get("pkey") and r["pkey"] == book.get("pkey")
                 and r["date"] == book["date"]]
        return found[0] if found else None

    def swap(resort: str, low: timedelta, high: timedelta | None) -> bool:
        """The instructor a lesson at `resort` had before: someone else teaching that day (first by name)."""
        for r in _soonest(rows, lambda r, t: _on_grid(r) and r.get("instructor") and r.get("resort") == resort
                          and t - now >= low and (high is None or t - now <= high)):
            others = sorted({x["instructor"] for x in rows if x["date"] == r["date"] and _on_grid(x)
                             and x.get("instructor") and x["instructor"] != r["instructor"]})
            if others:
                r["instructor"] = others[0]
                return True
        return False

    # The sheet: Deer Valley swaps inside and past the rule's hours, a Canyons one inside them. Inside is 24 hours to
    # the rule's ahead or, with no lesson there (a world's "as of" is midnight, so on some days the next one is that
    # day's), the soonest still to come within 24 hours.
    swap(C.SKI_DV_CODE, day, hours) or swap(C.SKI_DV_CODE, timedelta(0), day)
    swap(C.SKI_DV_CODE, hours + SNAPSHOT_GAP, None)
    swap("CY", day, hours) or swap("CY", timedelta(0), day)
    # Booked since: the booking and its row are new.
    new = [b for b in books if (made := _wall(b.get("created"))) is not None and then < made <= now]
    for b in new:
        r = row_of(b)
        if r is not None and _on_grid(r):
            rows.remove(r)
        books.remove(b)
    # Cancelled since: a lesson below the grid whose booking is cancelled was on the grid, booked.
    for r in _soonest(rows, lambda r, t: r.get("kind") == "lesson" and r.get("below_grid") == "1" and t - now > day
                      and any(str(b.get("status", "")).startswith("Cancelled") for b in booking_of(r))):
        b = booking_of(r)[0]
        r.update(below_grid="", status="confirmed", section=b.get("section", ""), start=b.get("start", ""))
        b["status"] = "Registered"
        break
    # A pink row (offered) still Waitlist Scheduled: it wasn't pink before.
    for r in _soonest(rows, lambda r, t: _on_grid(r) and r.get("fill") == "offered" and t - now > day
                      and any(b.get("status") == "Waitlist Scheduled" for b in booking_of(r))):
        r["fill"] = ""
        break
    # Salesforce: Waitlist Registered since (its row offered), a start and a resort changed (each to its row's).
    for b in _soonest(books, lambda b, t: b.get("status") == "Waitlist Registered" and t - now > day
                      and (row_of(b) or {}).get("fill") == "offered"):
        b["status"] = "Waitlist Scheduled"
        break
    for b in _soonest(books, lambda b, t: t - now > day and (r := row_of(b)) is not None and _on_grid(r)
                      and r.get("start") and b.get("start") and r["start"] != b["start"] and r["half"] == b["half"]):
        b["start"] = row_of(b)["start"]
        break
    for b in _soonest(books, lambda b, t: t - now > day and (r := row_of(b)) is not None and _on_grid(r)
                      and r.get("resort", "") != b.get("resort", "")):
        b["resort"] = row_of(b).get("resort", "")
        break
    # More than SKI_UNALERTED_DAYS days out: moved into Priority Booking (no one was alerted).
    for b in _soonest(books, lambda b, t: t - now > timedelta(days=C.SKI_UNALERTED_DAYS)
                      and b.get("section") == "Priority Booking"):
        b["section"] = "Single"
        break
    return rows, books


def _before(text, limit: datetime):
    """A date or date-time (its text) moved back by whole weeks, its weekday and time kept, until it is no later than
    `limit`; as it is when it already is, or when it isn't a date."""
    wall = _wall(text)
    if wall is None or wall <= limit:
        return text
    return shift_text(str(text), -7 * -((limit - wall) // timedelta(weeks=1)))


def _bookable(books: list[dict], rows: list[dict], now: datetime) -> dict | None:
    """The booking a world books just before its "as of": the soonest lesson more than a day and at most a week
    ahead that is a plain one at the home mountain, so no other change _plant_changes plants is on it (registered on
    its own, in Single or Equipment, no group, no other booking with its key, its one row on the grid with the same
    half and start, not pink, no resort on either side)."""
    keys = Counter((b.get("pkey"), b.get("date")) for b in books)

    def plain(b: dict) -> bool:
        found = [r for r in rows if r.get("kind") == "lesson" and r.get("pkey") == b.get("pkey")
                 and r.get("date") == b.get("date")]
        return (len(found) == 1 and _on_grid(found[0]) and not found[0].get("fill") and not found[0].get("resort")
                and found[0].get("half") == b.get("half") and bool(b.get("start"))
                and found[0].get("start") == b.get("start"))

    found = _soonest(books, lambda b, t: timedelta(hours=24) < t - now <= timedelta(days=7) and bool(b.get("pkey"))
                     and keys[(b.get("pkey"), b.get("date"))] == 1 and b.get("status") == "Registered"
                     and b.get("section") in ("Single", "Equipment") and not b.get("group") and not b.get("resort")
                     and plain(b))
    return found[0] if found else None


def _follow_clock(folder: Path, as_of: str) -> None:
    """A world's ski bookings and lesson coverage requests as of `as_of`: nothing booked or asked after it. Tiling
    moves a booking's "created" and a request's "requested_on" with their week, so in the weeks ahead some fall after
    the world's "as of": each goes back by whole weeks until a booking's is before the ski copies' first copy
    (SNAPSHOT_GAP before `as_of`) and a request's is before `as_of`'s day. Then one lesson (_bookable) is booked an
    hour before `as_of`, so ski_snapshots finds a booking made since the first copy on any day. A world only: the
    committed sample plants its own (sample_data)."""
    now = _wall(as_of)
    if now is None:
        return
    books_path, sheet_path = folder / _SKI_BOOKINGS, folder / C.SKI_SCHEDULE_FILE
    if books_path.exists():
        body = json.loads(_read(books_path))
        records = body.get("records", [])
        for rec in records:
            if rec.get("created"):
                rec["created"] = _before(rec["created"], now - SNAPSHOT_GAP)
        rows = list(csv.DictReader(io.StringIO(_read(sheet_path)))) if sheet_path.exists() else []
        new = _bookable(records, rows, now)
        if new is not None:
            new["created"] = f"{now - timedelta(hours=1):%Y-%m-%dT%H:%M}"
        books_path.write_bytes((json.dumps(body, indent=1) + "\n").encode("utf-8"))
    cover = folder / C.SKI_COVERAGE_FILE
    if cover.exists():
        reader = csv.DictReader(io.StringIO(_read(cover)))
        fields, requests = list(reader.fieldnames or []), list(reader)
        if "requested_on" in fields:
            last = datetime.combine(now.date() - timedelta(days=1), datetime.min.time())
            for req in requests:
                req["requested_on"] = _before(req["requested_on"], last)
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(requests)
            cover.write_bytes(out.getvalue().encode("utf-8"))


def ski_snapshots(folder: Path, as_of: str) -> dict[str, int]:
    """The ski sheet's and the ski bookings' two copies in `folder`/snapshots/ (REBUILT), from the folder's own
    ski_schedule.csv and salesforce/ski_bookings.json: the second taken at `as_of` (the folder's "as of", read as
    Utah wall time) with every row as it is, the first SNAPSHOT_GAP earlier with what changed since taken back out
    (_plant_changes), each change on the soonest lesson after `as_of` that fits it, so every world has them in the
    days just after its "as of":
    - the sheet: an instructor swapped on a Deer Valley lesson 24 to SKI_DV_CHANGE_HOURS hours ahead, or with none
      there the soonest within 24 hours (AUD-12; none as of a Saturday or a Sunday midnight, the sample's next Deer
      Valley lesson with an instructor then being Tuesday's), on one more than SKI_DV_CHANGE_HOURS + 6 hours ahead
      and on a Canyons one inside the hours as the first (neither is a hit); a lesson booked since (its row and its
      booking new: a booking whose "created" falls between the two copies, _follow_clock's in a world); one moved
      below the grid as cancelled since (and its booking cancelled); a row that turned pink (offered);
    - Salesforce: a booking now Waitlist Registered that was Waitlist Scheduled, one whose start and one whose
      resort changed, and one more than SKI_UNALERTED_DAYS days out moved into Priority Booking.
    Each file is snapshots.py's: skischema.TAKEN_AT (naive Utah time, to the second), then the source's columns.
    Standard library only. Returns {path: rows} for the copies written; nothing when either file is missing."""
    from . import skischema as S
    folder = Path(folder)
    now = _wall(as_of)
    sheet_path, books_path = folder / C.SKI_SCHEDULE_FILE, folder / _SKI_BOOKINGS
    if now is None or not sheet_path.exists() or not books_path.exists():
        return {}
    rows = [{c: row.get(c) or "" for c in S.SHEET_COLUMNS} for row in csv.DictReader(io.StringIO(_read(sheet_path)))]
    books = []
    for rec in json.loads(_read(books_path)).get("records", []):
        book = {c: "" if rec.get(c) is None else str(rec.get(c)) for c in S.BOOKING_COLUMNS if c != "record_id"}
        book["record_id"] = str(rec.get("Id") or "")
        books.append(book)
    before_rows, before_books = _plant_changes(rows, books, now)
    out: dict[str, int] = {}
    for source, columns, copies in (("ski", S.SHEET_COLUMNS, (before_rows, rows)),
                                    ("ski_bookings", S.BOOKING_COLUMNS, (before_books, books))):
        for n, (taken, recs) in enumerate(zip((now - SNAPSHOT_GAP, now), copies), 1):
            text = io.StringIO()
            writer = csv.writer(text, lineterminator="\n")
            writer.writerow([S.TAKEN_AT, *columns])
            stamp = taken.isoformat(timespec="seconds")
            writer.writerows([stamp, *(rec.get(c, "") for c in columns)] for rec in recs)
            name = f"snapshots/{source}/{n}.csv"
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(text.getvalue().encode("utf-8"))
            out[name] = len(recs)
    return out


def _build(dest: Path, today: date) -> None:
    """The world for `today`, written into a temporary sibling folder that is renamed into place once it is whole
    (so a world that exists is always complete)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        _write_world(tmp, today)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    try:
        os.replace(tmp, dest)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        if not dest.is_dir():
            raise
        # another process put the same world in place first: use theirs


def _tidy(base: Path, keep: Path, now: float | None = None) -> None:
    """Best effort: remove copies (and half-built ones) older than KEEP_DAYS."""
    cutoff = (now or time.time()) - KEEP_DAYS * 86400
    try:
        for path in base.iterdir():
            if path != keep and path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def folder(today: date | None = None, root: Path | None = None) -> Path:
    """The folder sample mode reads: the world for today, as of its midnight, built once in <root or the temp
    folder>/roundup-sample/ and reused that day; data/sample/ itself when the setting is off, or where no world can
    be written (the sample is then shown on its own dates)."""
    if not C.SAMPLE_FOLLOWS_TODAY:
        return C.SAMPLE_DIR
    today = today or _today()
    if isinstance(today, datetime):
        today = today.date()
    base = Path(root or tempfile.gettempdir()) / COPIES
    weeks = window(today)
    # Its first and last Monday (a change to C.SAMPLE_WEEKS_BACK or SAMPLE_WEEKS_AHEAD builds a new world), then its
    # day: the bookings are the same all week, but its "as of" and the ski copies made at it are that day's.
    first, last = (monday(C.SAMPLE_ANCHOR_DATE) + timedelta(weeks=k) for k in (weeks[0], weeks[-1]))
    try:
        dest = base / f"{signature()}-{first:%Y%m%d}-{last:%Y%m%d}-{today:%Y%m%d}"
        if dest.is_dir():
            return dest
        with _LOCK:
            if not dest.is_dir():
                _build(dest, today)
                _tidy(base, keep=dest)
    except (OSError, ValueError, csv.Error):  # can't read the sample or write here: the sample on its own dates
        return C.SAMPLE_DIR
    return dest


def _seed_name() -> str:
    """The world's seed is named after Roundup's code (the sample store, the rules and the needs it is built
    with), so new code builds a new one in the same world."""
    from .code_reload import code_stamp
    digest = hashlib.sha256(repr(code_stamp(extra=())).encode("utf-8")).hexdigest()
    return f"store_seed-{digest[:8]}.json"


def seed_file(today: date | None = None, root: Path | None = None) -> Path:
    """The store seed for folder(today): the committed one for data/sample/; for a world, one built once from
    its snapshot (sample_store.build_seed, planted in the week after today's) and kept in the world, with the
    world's own rule results beside it (best effort)."""
    from .store import SEED_FILE
    today = today or _today()
    if isinstance(today, datetime):
        today = today.date()
    where = folder(today, root)
    if where == C.SAMPLE_DIR:
        return C.SAMPLE_DIR / SEED_FILE
    path = where / _seed_name()
    if path.exists():
        return path
    with _LOCK:
        if not path.exists():
            from . import data, rules, sample_store
            snap = data.load_snapshot("sample", folder=where)
            # Its words go by the real calendar, whatever run builds it ("Spring session availability" in May): its
            # requests are named from their first day, a real date, as their months are.
            with rules.judging_seasons_by(None):
                seed = sample_store.build_seed(snap.events, snap.staff, snap.window,
                                               week=monday(today) + timedelta(days=7))
            tmp = where / f".{path.name}.{os.getpid()}-{threading.get_ident()}.tmp"
            tmp.write_text(json.dumps(seed, indent=1, default=str) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            _save_rule_results(snap, path, where)
    return path


def _save_rule_results(snap, seed: Path, where: Path) -> None:
    """The world's rule results, as sample_data makes the committed ones (rulecache.save: the snapshot, then the
    seed store's plans as a planner and as everyone else sees them), so the first page after a restart that day
    reads them instead of working them out. Seasons are judged as sample mode judges them (seasons): on the template
    days. Best effort: any failure leaves the rules to be worked out as usual."""
    try:
        from . import rulecache, rules
        from .store import Store
        with rules.judging_seasons_by(template_day):
            rulecache.save(snap, Store.open("sample", seed=seed), where)
    except Exception:  # noqa: BLE001 - a speed-up only: never fail the seed for it
        pass
