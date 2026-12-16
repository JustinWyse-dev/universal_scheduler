"""The read-only door to Salesforce: one protocol, three interchangeable backends.

    SampleReader    invented Salesforce-shaped records (data/sample/salesforce/), for the public demo
    SnapshotReader  today's Metabase copy (/refresh-data CSVs), renamed to Salesforce API names
    LiveReader      read-only REST on a host NAC approves (roundup/salesforce/live.py)

Every method returns records shaped exactly like the `records` of a Salesforce REST query
(roundup/salesforce/records.py), so live mode runs code that sample and snapshot mode already test.
Nothing here can write: there is no method for it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Protocol, runtime_checkable

from .. import config as C
from .mapping import Mapping, Source
from .records import get_path

SOURCE_NAMES = ("offerings", "gomeddo_reservations", "gomeddo_resources", "group_estimates",
                "volunteer_occurrences", "volunteer_signups")


@dataclass
class SourceStatus:
    """How fresh one Salesforce source is. Pages show this as the source's "as of" time."""
    source: str
    label: str
    as_of: str = ""        # ISO time the data was read (or the snapshot's refresh time)
    ok: bool = True        # False: the last read failed and this is the last good copy (shown with ⚠)
    rows: int = 0
    message: str = ""

    @property
    def mark(self) -> str:
        return "" if self.ok else "⚠"


@runtime_checkable
class SalesforceReader(Protocol):
    mode: str
    mapping: Mapping

    def offerings(self, start: date | None = None, end: date | None = None) -> list[dict]: ...
    def lodge_stays(self, start: date | None = None, end: date | None = None) -> list[dict]: ...
    def group_estimates(self, start: date | None = None, end: date | None = None) -> list[dict]: ...
    def gomeddo_reservations(self, start: date | None = None, end: date | None = None,
                             resource_types: Iterable[str] | None = None) -> list[dict]: ...
    def gomeddo_resources(self, types: Iterable[str] | None = None) -> list[dict]: ...
    def volunteer_occurrences(self, start: date | None = None, end: date | None = None) -> list[dict]: ...
    def volunteer_signup_counts(self, occurrence_ids: Iterable[str]) -> dict[str, int]: ...
    def describe(self, object_name: str) -> dict: ...
    def status(self) -> dict[str, SourceStatus]: ...


def _day(value) -> date | None:
    from ..sources.common import parse_wallclock
    ts = parse_wallclock(value)
    return ts.date() if ts is not None else None


def in_window(rec: dict, src: Source, start: date | None, end: date | None) -> bool:
    """For backends that hold everything in memory: keep records that touch [start, end]."""
    if start is None or end is None or not src.window_start:
        return True
    first = _day(get_path(rec, src.window_start))
    last = _day(get_path(rec, src.window_end)) if src.window_end else first
    if first is None:
        return True
    return first <= end and (last or first) >= start


def of_types(rec: dict, src: Source, types: Iterable[str] | None) -> bool:
    if not types or not src.resource_type_field:
        return True
    return str(get_path(rec, src.resource_type_field) or "") in set(types)


class BaseReader:
    """What every backend shares: lodge stays are GoMeddo reservations on lodge-room resources."""
    mode = "base"

    def __init__(self, mapping: Mapping):
        self.mapping = mapping
        self._status: dict[str, SourceStatus] = {}

    def lodge_stays(self, start=None, end=None) -> list[dict]:
        return self.gomeddo_reservations(start, end, resource_types=C.GOMEDDO_LODGE_RESOURCE_TYPES)

    def status(self) -> dict[str, SourceStatus]:
        return dict(self._status)

    def _note(self, name: str, rows: int, as_of: str, ok: bool = True, message: str = "") -> None:
        label = self.mapping.sources[name].label if name in self.mapping.sources else name
        self._status[name] = SourceStatus(name, label, as_of, ok, rows, message)

    def describe(self, object_name: str) -> dict:
        """A describe-shaped summary built from the mapping (sample and snapshot mode)."""
        fields = []
        for src in self.mapping.sources.values():
            if src.object != object_name:
                continue
            for f in src.fields:
                if f.api and "." not in f.api and not any(x["name"] == f.api for x in fields):
                    fields.append({"name": f.api, "type": f.type, "label": f.api.replace("__c", "").replace("_", " ")})
        return {"name": object_name, "fields": fields}
