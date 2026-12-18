"""The public demo's sample follows today.

The invented sample (`python -m roundup.sample_data`) is made for one fixed week, config.SAMPLE_ANCHOR_DATE
(Mon Dec 7, 2026), with a window of Nov 30, 2026 to Jan 4, 2027. Once real time passes that week the planted
conflicts fall behind today, and after Jan 4 the demo would be empty. So sample mode reads a copy of
data/sample/ moved forward by whole weeks, far enough that today falls in the anchor's week. Whole weeks
keep every weekday as it was.

Not yet every rule, though: some settings are tied to the time of year, not to the sample (config.SKI_SEASON,
Nov 25, 2026 to Apr 15, 2027; config.SEASONS and the arena's horse limits). From late March 2027 a moved copy
falls outside the ski season and into other seasons' limits, so it shows more conflicts than the committed
sample has (time-block limits above all). Left for later: in sample mode those rules would judge each date as
it was before the move (the date less 7 x weeks_ahead).

- `weeks_ahead(today)`: how many weeks to move.
- `shift_text(text, days)`: every date in a file's text, moved by `days`.
- `folder(today)`: the folder sample mode reads: data/sample/ itself, or the moved copy (built once, in the
  temp folder, and reused).
- `seed_file(today)`: the store seed for that folder. A moved copy gets its own, built from the moved
  snapshot: ski, Equestrian and school event ids hash their dates, so a moved copy of the committed seed
  would point at events that no longer exist. Its rule results (rule_results.json, roundup/rulecache.py) are
  worked out then too, from the moved files and that seed, so a restart that week only reads them. The
  committed results are never copied: moved, their hits would sit on days their keys weren't made for (they
  would be refused). A failure there never stops the seed; the rules are then simply worked out.

On by default; ROUNDUP_SAMPLE_FOLLOWS_TODAY=0 shows the sample on its own dates (config.SAMPLE_FOLLOWS_TODAY).
The tests run with it off. Only config and the standard library are imported here (the rest inside
functions), so data.py and store.py can use this module without an import cycle.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as C

COPIES = "roundup-sample"  # <temp folder>/roundup-sample/<signature>-w<weeks>
KEEP_DAYS = 8              # older copies are removed (best effort) when a new one is built
_LOCK = threading.RLock()  # one build at a time in this process
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# A date, alone or starting a date-time: 2026-12-08, 2026-12-08T15:00:00, 2026-12-08 15:00,
# 2026-11-30T00:00:00Z, 2026-12-08T21:45:00.000+0000, 2026-12-07T07:00-07:00.
_DATE_TIME = re.compile(
    r"(?<!\d)(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})"
    r"(?:(?P<sep>[T ])(?P<h>\d{2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?P<frac>\.\d+)?)?"
    r"(?P<tz>Z|[+-]\d{2}:?\d{2})?)?(?!\d)")
# The Equestrian sheet's tabs: "Week of Dec 07".
_TAB = re.compile(r"\b(Week of )(" + "|".join(_MONTHS) + r") (\d{1,2})\b")


def weeks_ahead(today: date, anchor: date | None = None) -> int:
    """Whole weeks to move the sample so today falls on its own weekday in the anchor's week. Never back:
    the ski sheet, the Equestrian sheet and the volunteer shifts only cover the anchor's first two weeks."""
    anchor = anchor or C.SAMPLE_ANCHOR_DATE
    if isinstance(today, datetime):
        today = today.date()
    return max(0, (today - anchor).days // 7)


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
# The moved copy and its store seed
# ---------------------------------------------------------------------------
def _today() -> date:
    from .data import mountain_today
    return mountain_today()


def signature() -> str:
    """Names, sizes and change times of the sample files and of Roundup's code: a new sample or new code
    makes a new copy."""
    from .code_reload import code_stamp
    files = []
    for path in sorted(C.SAMPLE_DIR.rglob("*")):
        if path.is_file():
            info = path.stat()
            files.append((path.relative_to(C.SAMPLE_DIR).as_posix(), info.st_size, info.st_mtime_ns))
    return hashlib.sha256(repr((files, code_stamp(extra=()))).encode("utf-8")).hexdigest()[:16]


def _build(dest: Path, days: int) -> None:
    """Every sample file but the store seed and the rule results (seed_file makes the copy's own), its dates
    moved, written into a temporary sibling folder that is renamed into place once it is whole (so a copy that
    exists is always complete)."""
    from .rulecache import RESULTS_FILE
    from .store import SEED_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    for src in sorted(C.SAMPLE_DIR.rglob("*")):
        if not src.is_file() or src in (C.SAMPLE_DIR / SEED_FILE, C.SAMPLE_DIR / RESULTS_FILE):
            continue
        out = tmp / src.relative_to(C.SAMPLE_DIR)
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = src.read_bytes()
        try:
            out.write_bytes(shift_text(raw.decode("utf-8"), days).encode("utf-8"))
        except UnicodeDecodeError:  # not text: copied as it is
            out.write_bytes(raw)
    try:
        os.replace(tmp, dest)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        if not dest.is_dir():
            raise
        # another process put the same copy in place first: use theirs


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
    """The folder sample mode reads: data/sample/ when the setting is off or today is in the anchor's week,
    otherwise a copy of it moved forward by whole weeks, kept in <root or the temp folder>/roundup-sample/.
    Where no copy can be written, the sample is shown on its own dates."""
    if not C.SAMPLE_FOLLOWS_TODAY:
        return C.SAMPLE_DIR
    weeks = weeks_ahead(today or _today())
    if weeks <= 0:
        return C.SAMPLE_DIR
    base = Path(root or tempfile.gettempdir()) / COPIES
    dest = base / f"{signature()}-w{weeks}"
    if dest.is_dir():
        return dest
    with _LOCK:
        if not dest.is_dir():
            try:
                _build(dest, 7 * weeks)
            except OSError:
                return C.SAMPLE_DIR
            _tidy(base, keep=dest)
    return dest


def seed_file(today: date | None = None, root: Path | None = None) -> Path:
    """The store seed for folder(today): the committed one for data/sample/; for a moved copy, one built
    once from the moved snapshot (sample_store.build_seed for the moved week) and kept in the copy, with the
    copy's own rule results beside it (best effort)."""
    from .store import SEED_FILE
    today = today or _today()
    where = folder(today, root)
    if where == C.SAMPLE_DIR:
        return C.SAMPLE_DIR / SEED_FILE
    path = where / SEED_FILE
    if path.exists():
        return path
    with _LOCK:
        if not path.exists():
            from . import data, sample_store
            snap = data.load_snapshot("sample", folder=where)
            week = C.SAMPLE_ANCHOR_DATE + timedelta(days=7 * (weeks_ahead(today) + 1))
            seed = sample_store.build_seed(snap.events, snap.staff, snap.window, week=week)
            tmp = where / f".{SEED_FILE}.{os.getpid()}-{threading.get_ident()}.tmp"
            tmp.write_text(json.dumps(seed, indent=1, default=str) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            _save_rule_results(snap, path, where)
    return path


def _save_rule_results(snap, seed: Path, where: Path) -> None:
    """The moved copy's rule results, as sample_data makes the committed ones (rulecache.save: the snapshot,
    then the seed store's plans as a planner and as everyone else sees them), so the first page after a
    restart that week reads them instead of working them out. Best effort: any failure leaves the rules to be
    worked out as usual."""
    try:
        from . import rulecache
        from .store import Store
        rulecache.save(snap, Store.open("sample", seed=seed), where)
    except Exception:  # noqa: BLE001 - a speed-up only: never fail the seed for it
        pass
