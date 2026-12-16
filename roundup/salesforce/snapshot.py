"""SnapshotReader: today's Metabase copy, renamed to Salesforce API names through the mapping.

/refresh-data pulls three BigQuery tables through Metabase into CSV files. This backend reads them
(only their whitelisted columns, as before) and hands each row on as a Salesforce-shaped record, so the
rest of Roundup reads snapshot and live data the same way. Things the copy doesn't hold yet (Equestrian
GoMeddo reservations, HandsOn Connect) come back empty, with a note saying so.
"""
from __future__ import annotations

from pathlib import Path

from .. import config as C
from ..sources import metabase
from .gateway import BaseReader, in_window, of_types
from .mapping import Mapping, Source
from .records import EXTRA, coerce, make_record, set_path

_FILES = {
    "offerings": (metabase.PORTAL_FILE, metabase.PORTAL_COLUMNS),
    "gomeddo_reservations": (metabase.LODGE_FILE, metabase.LODGE_COLUMNS),
    "group_estimates": (metabase.GROUP_FILE, metabase.GROUP_COLUMNS),
}


def row_to_record(row: dict, src: Source) -> dict:
    """One CSV row -> one Salesforce-shaped record. Columns with no known field go under EXTRA."""
    record_id = None
    fields: dict = {}
    extra: dict = {}
    for f in src.metabase_fields():
        value = row.get(f.metabase, "")
        if f.api == "Id":
            record_id = str(value).strip() or None
        elif f.api:
            fields[f.api] = coerce(value, f.type)
        else:
            extra[f.metabase] = "" if value is None else str(value)
    rec = make_record(src.object, record_id, fields)
    if extra:
        rec[EXTRA] = extra
    return rec


class SnapshotReader(BaseReader):
    mode = "snapshot"

    def __init__(self, folder: Path, mapping: Mapping, as_of: str = ""):
        super().__init__(mapping)
        self.folder = Path(folder)
        self.as_of = as_of

    def _rows(self, name: str) -> list[dict]:
        file, columns = _FILES[name]
        src = self.mapping.source(name)
        records = [row_to_record(r, src) for r in metabase._read(self.folder, file, columns).to_dict("records")]
        exists = (self.folder / file).exists()
        self._note(name, len(records), self.as_of, ok=exists,
                   message="" if exists else f"No {src.metabase_table} file in this snapshot yet.")
        return records

    def offerings(self, start=None, end=None) -> list[dict]:
        src = self.mapping.source("offerings")
        return [r for r in self._rows("offerings") if in_window(r, src, start, end)]

    def gomeddo_reservations(self, start=None, end=None, resource_types=None) -> list[dict]:
        # The copy (aa.lodge_reservations) holds lodge rooms only, so it answers only for lodge types.
        wanted = set(resource_types or C.GOMEDDO_LODGE_RESOURCE_TYPES)
        if not wanted & set(C.GOMEDDO_LODGE_RESOURCE_TYPES):
            self._note("gomeddo_reservations", 0, self.as_of,
                       message="Equestrian GoMeddo bookings aren't in the Metabase copy yet.")
            return []
        src = self.mapping.source("gomeddo_reservations")
        return [r for r in self._rows("gomeddo_reservations") if in_window(r, src, start, end)]

    def gomeddo_resources(self, types=None) -> list[dict]:
        self._note("gomeddo_resources", 0, self.as_of, message="GoMeddo resources aren't in the Metabase copy.")
        return []

    def group_estimates(self, start=None, end=None) -> list[dict]:
        src = self.mapping.source("group_estimates")
        return [r for r in self._rows("group_estimates") if in_window(r, src, start, end)]

    def volunteer_occurrences(self, start=None, end=None) -> list[dict]:
        self._note("volunteer_occurrences", 0, self.as_of, message="HandsOn Connect isn't in the Metabase copy.")
        return []

    def volunteer_signup_counts(self, occurrence_ids) -> dict[str, int]:
        self._note("volunteer_signups", 0, self.as_of, message="HandsOn Connect isn't in the Metabase copy.")
        return {}


__all__ = ["SnapshotReader", "row_to_record", "of_types", "set_path"]
