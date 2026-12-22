"""Rule results kept between runs, so a page works out only what changed (rules.run_all_checks).

The answer is always the one running every check over the whole schedule gives (tests/test_perf.py checks
it on the sample data, before and after many kinds of change). How:

- Each check says how its hits divide (rules.CHECKS): by day, by week, by vehicle, room or horse, or not at
  all ("whole": it reads everything, or today's date, and runs every time; those are quick).
- A day part is a run of days joined by timed bookings (with their buffers), plus every all-day entry that
  touches those days (time off, an overnight group's stay). A day check's hits are always dated on a timed
  booking that starts in its part, and everything that booking could be compared with is in the part, so
  parts never share a hit and each part's hits are exactly the full run's hits on its days.
- Week parts: the weekly hour, day-off and specialist checks per week judged; the horse checks per week.
- Each part's hits are kept under a digest of everything they came from: the part's rows (every column, in
  schedule order), the code of the checks, the settings in effect (config, the rules catalog, Conflicts >
  Rules, and which days the season rules judge: rules.seasons_key), and what the check reads besides the
  events (staff, resources, Roundup's availability and horse roster). Change any of it and only that part is
  checked again: a change in Roundup's store re-checks the days, weeks and resources it touched.
- Hits with the same date and rule come from one part, in the order the full run lists them, so the results
  frame (sorted by date and rule, first of each key kept) comes out identical.
- A check is run by name (rules.Check.live): a stand-in put in its place (a test's) runs over everything and
  none of its hits are kept.

/refresh-data saves the day's parts beside the CSVs (`rule_results.json`, written by roundup/refresh.py),
sample_data saves the sample copy, and data.load_snapshot reads them back, so the first page after a start
only reads them. Real results stay in data/raw/ with the rest of the real data.

- The file carries a digest of its own entries. A copy whose text was changed after it was written is never
  used: tiled like the rest of the sample's files, each hit's day would move but not its key (a hex digest),
  so a hit could be listed a week off. So roundup/sampleshift.py never copies it: each sample world gets its
  own, worked out from its own files when its store seed is built.
- /refresh-data writes the CSVs first and this file last, so a page can read the new snapshot before the file
  lands: a file that changed since it was looked at is read again the next time a part isn't kept.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import sys
import textwrap
import threading
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import catalog
from . import config as C
from . import rules

RESULTS_FILE = "rule_results.json"
FORMAT = 2  # 2: the file carries its entries' digest
MAX_ENTRIES = 50_000
# When more than this share of a check's parts must be worked out, one run over everything is quicker.
WHOLE_RUN_SHARE = 0.4
ENABLED = True
NEEDED_COLUMNS = ("event_id", "start", "end", "all_day", "status", "buffer_before_min", "buffer_after_min",
                  "staff", "rooms", "vehicles", "equipment")
# Roundup's own tables the plan checks read (availability and the horse roster); `created_at` never counts.
PLAN_FRAMES = ("availability_patterns", "availability_exceptions", "availability_responses", "horses",
               "horse_unavailable")
# The code each key covers besides the checks themselves: the rules.py helpers the parts use, and the
# planning.py functions the plan checks call. A kept check may use nothing else from another Roundup module
# but the rules catalog module and constants (tests/test_perf.py checks it).
RULE_HELPERS = ("staff_week_summary", "snapshot_weeks", "_resource_hits", "resource_lookup", "event_resource_ids")
PLAN_FUNCTIONS = ("time_off", "hours_on", "available", "horse_out", "horse_limits")
_DAY_NS = 86_400 * 10**9
_EPOCH = date(1970, 1, 1)

_CACHE: OrderedDict[bytes, tuple] = OrderedDict()
_LOCK = threading.Lock()
_RECORDERS: list[dict] = []
# Results files looked at with a snapshot: path -> the file's change time then (None: there was none). One that
# changes later is read again when a part isn't kept (_reread).
_FILES: dict[str, float | None] = {}
_UNSEEN = object()
# How the file's entries are set out (write), so load can check their digest before reading them.
_ENTRIES = ',"entries":{\n'
_END = "\n}}\n"
# How the last runs went (tests and tests/time_pages.py read it): parts reused or worked out, checks run over
# everything at once, and runs that skipped the parts entirely.
STATS = {"reused": 0, "worked_out": 0, "whole_runs": 0, "fallbacks": 0}


# ---------------------------------------------------------------------------
# Digests
# ---------------------------------------------------------------------------
def _h(*parts) -> bytes:
    h = hashlib.blake2b(digest_size=16)
    for p in parts:
        b = p if isinstance(p, bytes) else str(p).encode()
        h.update(len(b).to_bytes(8, "little"))
        h.update(b)
    return h.digest()


def row_digests(df: pd.DataFrame) -> list[bytes]:
    """One digest per row, of every value in it, column by column."""
    cols = [df.iloc[:, j].tolist() for j in range(df.shape[1])]
    if not cols:
        return [_h() for _ in range(len(df))]
    return [hashlib.blake2b(repr(v).encode(), digest_size=16).digest() for v in zip(*cols)]


def frame_digest(df: pd.DataFrame | None, drop: tuple[str, ...] = ()) -> bytes:
    if df is None:
        return _h("none")
    keep = [c for c in df.columns if c not in drop]
    sub = df[keep] if len(keep) != len(df.columns) else df
    return _h(repr([str(c) for c in keep]), repr([str(t) for t in sub.dtypes]), *row_digests(sub))


def _canon(x) -> str:
    """A value as text that doesn't depend on set order (which changes from one process to the next)."""
    if isinstance(x, dict):
        return "{" + ",".join(sorted(f"{_canon(k)}:{_canon(v)}" for k, v in x.items())) + "}"
    if isinstance(x, (set, frozenset)):
        return "set(" + ",".join(sorted(_canon(v) for v in x)) + ")"
    if isinstance(x, (list, tuple)):
        body = ",".join(_canon(v) for v in x)
        return f"[{body}]" if isinstance(x, list) else f"({body})"
    return repr(x)


def _strip(node: ast.AST) -> ast.AST:
    """Without docstrings: rewording one doesn't throw saved results away (comments and layout never count)."""
    for n in ast.walk(node):
        body = getattr(n, "body", None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            n.body = body[1:] or [ast.Pass()]
    return node


def _reachable(module, roots) -> tuple[str, set[tuple[str, str]]]:
    """The code of `roots` in `module` and of every top-level name they use, and the module constants they
    read (`C.SKI_SEASON` -> ("C", "SKI_SEASON")). An edit anywhere else in the module changes nothing here."""
    tree = ast.parse(inspect.getsource(module))
    named: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            named[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        named[n.id] = node
    seen: set[str] = set()
    todo, code, consts = list(roots), [], set()
    while todo:
        name = todo.pop()
        if name in seen or name not in named:
            continue
        seen.add(name)
        node = named[name]
        code.append(f"{name}={ast.dump(_strip(node))}")
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                todo.append(n.id)
            elif isinstance(n, ast.Attribute):
                todo.append(n.attr)
                if isinstance(n.value, ast.Name) and n.attr.isupper():
                    consts.add((n.value.id, n.attr))
    return "\n".join(sorted(set(code))), consts


# (digest of the source files, _code()) as first worked out in this process. The results file names this
# sources digest, not the files as they are on disk when it is written (a pull or a merge while a refresh
# runs), so the pairing it records always holds.
_CODE: tuple[str, tuple[bytes, bytes, frozenset]] | None = None
# _code() as worked out before for these exact source files (saved with the results): reading the syntax
# trees takes a good part of a second, reading the files a few milliseconds.
_KNOWN_CODE: dict[str, tuple[bytes, bytes, frozenset]] = {}


def _sources() -> str:
    """A digest of the files _code() reads, byte for byte (any edit at all gives another), with Windows line
    endings read as plain ones, so a checkout on another system finds the same digest."""
    from . import planning
    return _h(*(Path(m.__file__).read_bytes().replace(b"\r\n", b"\n")
                for m in (rules, planning, sys.modules[__name__], catalog))).hex()


def _code() -> tuple[bytes, bytes, frozenset]:
    """(digest of the checks' code, of the plan checks' code in planning.py, constants they read)."""
    return _code_and_sources()[1]


def _code_and_sources() -> tuple[str, tuple[bytes, bytes, frozenset]]:
    global _CODE
    if _CODE is None:
        src = _sources()
        code = _KNOWN_CODE.get(src) or _work_out_code()
        _KNOWN_CODE[src] = code
        _CODE = (src, code)
    return _CODE


def _work_out_code() -> tuple[bytes, bytes, frozenset]:
    from . import planning
    check_code, consts = _reachable(rules, [c.name for c in rules.CHECKS] + ["CHECKS", *RULE_HELPERS])
    plan_code, plan_consts = _reachable(planning, list(PLAN_FUNCTIONS))
    engine = ast.dump(_strip(ast.parse(inspect.getsource(sys.modules[__name__]))))
    cat = ast.dump(_strip(ast.parse(inspect.getsource(catalog))))
    return _h(FORMAT, check_code, engine, cat), _h(plan_code), frozenset(consts | plan_consts)


def _constants(consts: set[tuple[str, str]]) -> bytes:
    """The config values (and other module constants) the checks read, as they are now."""
    parts = []
    for alias, attr in sorted(consts):
        mod = {"C": C}.get(alias) or sys.modules.get(f"roundup.{alias}") or sys.modules.get(f"roundup.sources.{alias}")
        if mod is None and alias == "equestrian":
            from .sources import equestrian as mod
        if mod is not None and hasattr(mod, attr) and not inspect.ismodule(getattr(mod, attr)):
            parts.append(f"{alias}.{attr}={_canon(getattr(mod, attr))}")
    return _h(*parts)


_CATALOG: tuple[dict, bytes] | None = None


def _catalog() -> bytes:
    global _CATALOG
    raw = catalog.raw()
    if _CATALOG is None or _CATALOG[0] is not raw:
        _CATALOG = (raw, _h(_canon(raw)))
    return _CATALOG[1]


def made_with() -> str:
    """What the keys depend on besides the data, the code and the settings: the Python and pandas versions
    (the code is read as Python's own syntax tree, and the checks run on pandas). Saved results made with
    others are never used: their keys simply don't match."""
    return f"Python {sys.version_info[0]}.{sys.version_info[1]}, pandas {pd.__version__}"


def _plans(plans) -> bytes:
    if plans is None:
        return _h("no plans")
    return _h(_code()[1], *(frame_digest(getattr(plans, n, None), drop=("created_at",)) for n in PLAN_FRAMES))


# ---------------------------------------------------------------------------
# The cache (and what a recording() block touched, for saving)
# ---------------------------------------------------------------------------
def _get(key: bytes) -> tuple | None:
    with _LOCK:
        hits = _CACHE.get(key)
        if hits is not None:
            _CACHE.move_to_end(key)
            for rec in _RECORDERS:
                rec[key] = hits
    return hits


def _put(key: bytes, hits: tuple) -> None:
    with _LOCK:
        _CACHE[key] = hits
        _CACHE.move_to_end(key)
        for rec in _RECORDERS:
            rec[key] = hits
        while len(_CACHE) > MAX_ENTRIES:
            _CACHE.popitem(last=False)


def clear() -> None:
    """Forget every kept result (tests)."""
    with _LOCK:
        _CACHE.clear()
        _FILES.clear()
    for k in STATS:
        STATS[k] = 0


@contextmanager
def recording():
    """Collect every part used or worked out inside the block: {key: hits}."""
    rec: dict[bytes, tuple] = {}
    with _LOCK:
        _RECORDERS.append(rec)
    try:
        yield rec
    finally:
        with _LOCK:
            _RECORDERS.remove(rec)


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------
@dataclass
class _Part:
    positions: list[int]
    digest: bytes
    week: date | None = None
    days: list[int] = field(default_factory=list)  # day numbers its hits can be dated on (day parts)


def _day_numbers(ts: pd.Series) -> np.ndarray:
    return np.floor_divide(ts.to_numpy("datetime64[ns]").astype(np.int64), _DAY_NS)


def _minutes_ns(col: pd.Series) -> np.ndarray:
    """A buffer column as whole nanoseconds, rounded away from zero (the parts only need to be big enough)."""
    m = np.ceil(np.abs(pd.to_numeric(col, errors="coerce").fillna(0).to_numpy(float)))
    return m.astype(np.int64) * 60 * 10**9


def _day_parts(events: pd.DataFrame, rows: list[bytes]) -> list[_Part]:
    s = events["start"].to_numpy("datetime64[ns]").astype(np.int64)
    e = events["end"].to_numpy("datetime64[ns]").astype(np.int64)
    start_day = np.floor_divide(s, _DAY_NS)
    lo = np.minimum(np.floor_divide(s - _minutes_ns(events["buffer_before_min"]), _DAY_NS), start_day)
    hi = np.maximum(np.floor_divide(e + _minutes_ns(events["buffer_after_min"]), _DAY_NS), start_day)
    all_day = events["all_day"].astype(bool).to_numpy()
    timed_active = (events["status"] != "cancelled").to_numpy() & ~all_day
    # Runs of days joined by a timed booking (padded by its buffers): it can clash only with what's in them.
    runs: list[list[int]] = []
    for a, b in sorted(zip(lo[timed_active].tolist(), hi[timed_active].tolist())):
        if runs and a <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], b)
        else:
            runs.append([a, b])
    firsts = np.array([r[0] for r in runs], dtype=np.int64)
    idx = np.searchsorted(firsts, start_day, side="right") - 1
    inside = (idx >= 0) & (np.array([r[1] for r in runs], dtype=np.int64)[np.maximum(idx, 0)] >= start_day) \
        if runs else np.zeros(len(events), bool)
    members: dict[tuple, list[int]] = {}
    for i, (ok, j, d) in enumerate(zip(inside.tolist(), idx.tolist(), start_day.tolist())):
        members.setdefault((runs[j][0], runs[j][1]) if ok else (d, d), []).append(i)
    parts = []
    for (first, last), mine in sorted(members.items()):
        # Every all-day entry touching these days (time off, a stay) is read with them.
        touch = all_day & (s < (last + 1) * _DAY_NS) & (e > first * _DAY_NS)
        positions = sorted(set(mine) | set(np.flatnonzero(touch).tolist()))
        parts.append(_Part(positions, _h("day", *(rows[i] for i in positions)), days=list(range(first, last + 1))))
    return parts


def _week_number(day_numbers: np.ndarray) -> np.ndarray:
    return day_numbers - (day_numbers + 3) % 7  # Monday (1970-01-01 was a Thursday)


def _as_day(n: int) -> date:
    return date.fromordinal(_EPOCH.toordinal() + int(n))


def _day_of(d: date) -> int:
    return d.toordinal() - _EPOCH.toordinal()


# ---------------------------------------------------------------------------
# One run of every check
# ---------------------------------------------------------------------------
class _Run:
    def __init__(self, events, staff, resources, window, plans, today):
        self.events, self.staff, self.resources = events, staff, resources
        self.window, self.plans, self.today = window, plans, today
        self.rows = row_digests(events)
        check_code, _, consts = _code()
        # rules.seasons_key(): which days the season rules judge (sample mode judges the sample's template days),
        # so hits worked out one way are never reused for the other.
        self.base = _h(check_code, _constants(consts), _catalog(), catalog.overrides_key(), rules.seasons_key(),
                       made_with(), repr([str(c) for c in events.columns]), repr([str(t) for t in events.dtypes]))
        self._reads: dict[str, bytes] = {}
        self._parts: dict[str, list[_Part]] = {}
        self._index: dict[str, dict] = {}
        self._summaries: dict[int, pd.DataFrame] = {}
        self._summary = None
        self._start_week = None
        self._looked_again = False  # results files read again this run (_kept)

    # what a check reads besides the events, and its digest
    def arg(self, name: str):
        if name == "summary":
            if self._summary is None:
                self._summary = rules.staff_week_summary(self.events, self.staff,
                                                         rules.snapshot_weeks(self.events, self.window))
            return self._summary
        return {"staff": self.staff, "resources": self.resources, "plans": self.plans, "today": self.today}[name]

    def read(self, name: str) -> bytes:
        if name not in self._reads:
            if name == "staff":
                self._reads[name] = frame_digest(self.staff)
            elif name == "resources":
                self._reads[name] = frame_digest(self.resources)
            elif name == "plans":
                self._reads[name] = _plans(self.plans)
            elif name == "summary":  # worked out from the week's rows and the staff, both in the digest
                self._reads[name] = b""
            else:
                raise ValueError(f"a check split into parts can't read {name}")
        return self._reads[name]

    def ctx(self, check) -> bytes:
        return _h(self.base, check.name, check.split, *(self.read(r) for r in check.reads))

    # parts
    def start_week(self) -> np.ndarray:
        if self._start_week is None:
            self._start_week = _week_number(_day_numbers(self.events["start"]))
        return self._start_week

    def parts(self, split: str) -> list[_Part]:
        if split not in self._parts:
            if split == "day":
                self._parts[split] = _day_parts(self.events, self.rows)
            elif split == "weekly":  # every week judged, with the bookings someone works on that start in it
                staffed = np.fromiter((len(x) > 0 for x in self.events["staff"]), bool, len(self.events))
                wk = self.start_week()
                self._parts[split] = [self._week_part("week", d, np.flatnonzero(staffed & (wk == _day_of(d))))
                                      for d in rules.snapshot_weeks(self.events, self.window)]
            elif split == "horses":  # weeks with a booking that names any equipment (horses are equipment)
                named = np.fromiter((len(x) > 0 for x in self.events["equipment"]), bool, len(self.events))
                wk = self.start_week()
                self._parts[split] = [self._week_part("horses", _as_day(n), np.flatnonzero(named & (wk == n)))
                                      for n in sorted(set(wk[named].tolist()))]
            else:
                raise ValueError(split)
        return self._parts[split]

    def _week_part(self, kind: str, week: date, positions: np.ndarray) -> _Part:
        positions = positions.tolist()
        return _Part(positions, _h(kind, week.isoformat(), *(self.rows[i] for i in positions)), week=week)

    def _where(self, split: str, d: date) -> int | None:
        """Which part a hit dated `d` belongs to (a day part by its days, a week part by its week)."""
        if split not in self._index:
            parts = self.parts(split)
            self._index[split] = ({n: i for i, p in enumerate(parts) for n in p.days} if split == "day"
                                  else {p.week: i for i, p in enumerate(parts)})
        return self._index[split].get(_day_of(d) if split == "day" else rules.week_start(d))

    def _run_part(self, check, part: _Part) -> list:
        sub = self.events.iloc[part.positions]
        args = []
        for r in check.reads:
            if r == "summary":
                key = _day_of(part.week)
                if key not in self._summaries:
                    self._summaries[key] = rules.staff_week_summary(sub, self.staff, [part.week])
                args.append(self._summaries[key])
            else:
                args.append(self.arg(r))
        return check.fn(sub, *args)

    def _kept(self, keys: list[bytes]) -> list:
        """Each key's kept hits (None: not kept). At the first part not kept, results files that changed since
        their snapshot was read are read again (once a run): /refresh-data writes them after the CSVs."""
        found = [_get(k) for k in keys]
        if not self._looked_again and any(f is None for f in found):
            self._looked_again = True
            if _reread():
                found = [f if f is not None else _get(k) for k, f in zip(keys, found)]
        return found

    def hits(self, check) -> list:
        fn = check.live
        if check.split == "whole" or fn is not check.fn:
            # Every time, over everything: a "whole" check, or a stand-in put in a check's place (a test's),
            # whose hits are never kept.
            return fn(self.events, *(self.arg(r) for r in check.reads))
        if check.split == "resource":
            return self._resource_hits(check)
        parts = self.parts(check.split)
        ctx = self.ctx(check)
        keys = [_h(ctx, p.digest) for p in parts]
        found = self._kept(keys)
        missing = [i for i, f in enumerate(found) if f is None]
        STATS["reused"] += len(parts) - len(missing)
        STATS["worked_out"] += len(missing)
        if missing and len(missing) > WHOLE_RUN_SHARE * len(parts):
            # One run over everything, its hits shared out to the parts by date.
            STATS["whole_runs"] += 1
            whole = check.fn(self.events, *(self.arg(r) for r in check.reads))
            shared: list[list] = [[] for _ in parts]
            for v in whole:
                i = self._where(check.split, v.date)
                if i is None:
                    return whole  # can't place it: use the run as it is, keep nothing
                shared[i].append(v)
            for k, hits in zip(keys, shared):
                _put(k, tuple(hits))
            return whole
        for i in missing:
            found[i] = tuple(self._run_part(check, parts[i]))
            _put(keys[i], found[i])
        return [v for hits in found for v in hits]

    def _resource_hits(self, check) -> list:
        """One vehicle, room or horse at a time, in the order the full check meets them."""
        types, rule_id = check.resource
        lookup = rules.resource_lookup(self.resources, types)
        names = dict(zip(self.resources["resource_id"], self.resources["name"]))
        members: dict[str, list[int]] = {}
        ev = self.events
        for i, (status, rooms, vehicles, equipment) in enumerate(zip(ev["status"], ev["rooms"], ev["vehicles"],
                                                                     ev["equipment"])):
            if status == "cancelled":
                continue
            mine: list[str] = []
            for token in [*rooms, *vehicles, *equipment]:
                rid = lookup.get(token)
                if rid and rid not in mine:
                    mine.append(rid)
            for rid in mine:
                members.setdefault(rid, []).append(i)
        ctx = self.ctx(check)
        keys = [_h(ctx, "resource", rid, *(self.rows[i] for i in positions)) for rid, positions in members.items()]
        out: list = []
        for (rid, positions), key, hits in zip(members.items(), keys, self._kept(keys)):
            if hits is None:
                STATS["worked_out"] += 1
                hits = tuple(rules._resource_hits(ev.iloc[positions].to_dict("records"), names.get(rid, rid), rule_id))
                _put(key, hits)
            else:
                STATS["reused"] += 1
            out += hits
        return out


def _usable(events) -> bool:
    if not ENABLED or not isinstance(events, pd.DataFrame) or events.empty:
        return False
    if any(c not in events.columns for c in NEEDED_COLUMNS) or not events["event_id"].is_unique:
        return False
    return all(pd.api.types.is_datetime64_dtype(events[c]) and not events[c].isna().any() for c in ("start", "end"))


def all_hits(events, staff, resources, window=None, plans=None, today=None) -> list:
    """rules._all_hits, with every part that hasn't changed taken from the cache: the same hits."""
    if not _usable(events):
        return rules._all_hits(events, staff, resources, window, plans, today)
    try:
        run = _Run(events, staff, resources, window, plans, today)
        found = []
        for check in rules.CHECKS:
            if check.plans_only and plans is None:
                continue
            found += run.hits(check)
        return found
    except Exception:  # noqa: BLE001 - anything unexpected in the parts: the full run always gives the answer
        STATS["fallbacks"] += 1
        return rules._all_hits(events, staff, resources, window, plans, today)


# ---------------------------------------------------------------------------
# Saved with each refresh, read back with the snapshot
# ---------------------------------------------------------------------------
def _dump(v) -> list | None:
    texts = (v.rule_id, v.rule, v.subject, v.message, v.recommendation, v.severity, v.approved_by)
    if (type(v.date) is not date or type(v.request_only) is not bool or not all(type(t) is str for t in texts)
            or not all(type(i) is str for i in v.event_ids)):
        return None
    return [v.rule_id, v.rule, v.date.isoformat(), list(v.event_ids), v.subject, v.message, v.recommendation,
            v.request_only, v.severity, v.approved_by]


def _undump(x: list) -> rules.Violation:
    rule_id, rule, day, ids, subject, message, rec, request_only, severity, approved_by = x
    return rules.Violation(str(rule_id), str(rule), date.fromisoformat(day), tuple(str(i) for i in ids), str(subject),
                           str(message), str(rec), bool(request_only), str(severity), str(approved_by))


def write(folder: Path, entries: dict[bytes, tuple]) -> int:
    """Write the parts to `folder`/rule_results.json (one line each, sorted, so the file only changes when they
    do), with a digest of those lines. Returns how many were written."""
    lines = []
    for key in sorted(entries):
        dumped = [_dump(v) for v in entries[key]]
        if all(d is not None for d in dumped):
            lines.append(json.dumps(key.hex()) + ":" + json.dumps(dumped, ensure_ascii=False, separators=(",", ":")))
    body = ",\n".join(lines)
    path = Path(folder) / RESULTS_FILE
    tmp = path.with_name(path.name + ".tmp")
    sources, (check, plan, consts) = _code_and_sources()
    code = {sources: [check.hex(), plan.hex(), sorted(list(c) for c in consts)]}
    head = json.dumps({"format": FORMAT, "made_with": made_with(), "code": code, "entries_digest": _h(body).hex()})
    tmp.write_text(head[:-1] + _ENTRIES + body + _END, encoding="utf-8")
    os.replace(tmp, path)
    return len(lines)


def load(folder: Path) -> int:
    """Read `folder`/rule_results.json into the cache (once per version of the file). Returns how many parts.
    A missing or unreadable file, or one whose entries changed after it was written, is skipped: the rules are
    then simply worked out. Whatever it was, the file is looked at again when a part isn't kept (_reread), so
    results written after the snapshot was read are still used."""
    path = Path(folder) / RESULTS_FILE
    try:
        stamp = path.stat().st_mtime
    except OSError:
        stamp = None
    with _LOCK:
        if _FILES.get(str(path), _UNSEEN) == stamp:
            return 0
        _FILES[str(path)] = stamp
    if stamp is None:
        return 0
    try:
        text = path.read_text(encoding="utf-8")
        at = text.find(_ENTRIES)
        if at < 0 or not text.endswith(_END):
            return 0
        head = json.loads(text[:at] + "}")
        if head.get("format") != FORMAT:
            return 0
        code = {src: (bytes.fromhex(check), bytes.fromhex(plan), frozenset(tuple(c) for c in consts))
                for src, (check, plan, consts) in (head.get("code") or {}).items()}
        body = text[at + len(_ENTRIES):-len(_END)]
        # Entries as written, or none: a hit's day must be the one its key was worked out for.
        entries = ({bytes.fromhex(k): tuple(_undump(v) for v in hits) for k, hits in json.loads("{" + body + "}").items()}
                   if _h(body).hex() == head.get("entries_digest") else {})
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return 0
    for src, known in code.items():  # the code's digests have no dates: they hold whatever happened to the entries
        _KNOWN_CODE.setdefault(src, known)
    with _LOCK:
        for key, hits in entries.items():
            if key not in _CACHE:
                _CACHE[key] = hits
                _CACHE.move_to_end(key, last=False)  # oldest first: live results outlast saved ones
        while len(_CACHE) > MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return len(entries)


def _reread() -> int:
    """Read again each results file that changed since it was read with its snapshot: /refresh-data writes the
    CSVs first and the results last, so a page can read the new snapshot before they land. Returns how many
    parts were read."""
    with _LOCK:
        files = list(_FILES.items())
    found = 0
    for path, stamp in files:
        try:
            changed = Path(path).stat().st_mtime != stamp
        except OSError:
            continue
        if changed:
            found += load(Path(path).parent)
    return found


def save(snap, store=None, folder: Path | None = None) -> int:
    """Work out the rules as the app's first page will (the snapshot alone, then with Roundup's plans as a
    planner and as everyone else sees them) and write every part to `folder` (the snapshot's own folder).
    Returns how many parts were written."""
    from . import planning
    with recording() as rec:
        with catalog.using({}):
            rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window)
        if store is not None:
            plans = planning.Plans.from_store(store)
            for p in (plans, plans.published_only()):
                if p.empty:
                    continue
                merged = planning.merge(snap.events, p, snap.staff)
                rules.run_all_checks(merged, snap.staff, planning.resources_with(snap.resources, merged, p),
                                     snap.window, plans=p)
    return write(Path(folder or snap.folder), rec)
