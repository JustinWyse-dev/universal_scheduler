"""Salesforce-shaped records -> Roundup's canonical event rows.

Each record is turned back into the row today's parsers know (the BigQuery copy's column names, as
text) and handed to the same functions in roundup/sources/metabase.py. So sample, snapshot and live
records all go through one tested path, and the golden check proves the refactor changed nothing.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from .. import config as C
from ..sources import metabase
from .gateway import SalesforceReader
from .mapping import Source
from .records import EXTRA, get_path, to_text


def to_metabase_row(rec: dict, src: Source) -> dict:
    """A record -> {BigQuery column: text}, for the parsers in sources/metabase.py."""
    extra = rec.get(EXTRA) or {}
    row = {}
    for f in src.metabase_fields():
        if f.api == "Id":
            row[f.metabase] = to_text(rec.get("Id"))
        elif f.api:
            row[f.metabase] = to_text(get_path(rec, f.api))
        else:
            row[f.metabase] = to_text(extra.get(f.metabase))
    return row


def record_link(rec: dict, src: Source) -> str:
    """One click to the record in Salesforce: <base>/lightning/r/<Object>/<Id>/view."""
    rid = rec.get("Id")
    if not (C.SALESFORCE_BASE_URL and rid) or src.is_placeholder:
        return ""
    return f"{C.SALESFORCE_BASE_URL.rstrip('/')}/lightning/r/{src.object}/{rid}/view"


def _events(records: list[dict], src: Source, parser) -> list[dict]:
    rows = []
    for rec in records:
        ev = parser(to_metabase_row(rec, src))
        if not ev:
            continue
        link = record_link(rec, src)
        if link:
            ev["web_link"] = link
        rows.append(ev)
    return rows


def load_events(reader: SalesforceReader, start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """Offerings, lodge stays and group estimates as events (what metabase.load gave before)."""
    m = reader.mapping
    rows = (_events(reader.offerings(start, end), m.source("offerings"), metabase.parse_offering)
            + _events(reader.lodge_stays(start, end), m.source("gomeddo_reservations"), metabase.parse_lodge)
            + _events(reader.group_estimates(start, end), m.source("group_estimates"),
                      metabase.parse_group_estimate))
    return pd.DataFrame(rows)
