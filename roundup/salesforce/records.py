"""The one record shape every backend returns: a Salesforce REST query record.

    {"attributes": {"type": "B25__Reservation__c", "url": "/services/data/v64.0/sobjects/..."},
     "Id": "a0B...", "Name": "R-00012", "B25__Resource__r": {"Name": "Room 215"}, ...}

Keys are API field names; a related record's fields sit under its relationship name, exactly as
Salesforce returns them. Snapshot mode may add one more key, EXTRA, holding values today's BigQuery copy
works out that have no Salesforce field yet (see mapping.example.toml, api = "").
"""
from __future__ import annotations

import re

import pandas as pd

from .. import config as C

EXTRA = "_roundup_extra"
NUMBER_TYPES = ("double", "int", "integer", "currency", "percent", "long")
_TRUE = ("true", "1", "1.0", "yes", "y")
_FALSE = ("false", "0", "0.0", "no", "n")
_OFFSET_RE = re.compile(r"[+-]\d{2}:?\d{2}$")


def make_record(sobject: str, record_id: str | None, fields: dict | None = None) -> dict:
    url = f"/services/data/{C.SF_API_VERSION}/sobjects/{sobject}/{record_id}" if record_id else ""
    rec: dict = {"attributes": {"type": sobject, "url": url}, "Id": record_id}
    for path, value in (fields or {}).items():
        set_path(rec, path, value)
    return rec


def set_path(rec: dict, path: str, value) -> None:
    """set_path(r, "B25__Resource__r.Name", "Room 1") -> r["B25__Resource__r"]["Name"] = "Room 1"."""
    parts = path.split(".")
    node = rec
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            node[part] = nxt
        node = nxt
    node[parts[-1]] = value


def get_path(rec: dict, path: str):
    node = rec
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def coerce(value, ftype: str):
    """A text value from a CSV copy -> the JSON type Salesforce would send (null, number, true/false)."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text.lower() in ("nan", "none"):
        return None
    if ftype in NUMBER_TYPES:
        try:
            return float(text)
        except ValueError:
            return text
    if ftype == "boolean":
        low = text.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        return text
    return text


def to_text(value) -> str:
    """A Salesforce JSON value -> the text the parsers in roundup/sources/ already read.

    A datetime Salesforce sends with a UTC offset ("2026-12-09T15:00:00.000+0000") becomes Mountain
    wall-clock time. Values ending in "Z" come from the BigQuery copy, whose parsers already treat them
    as wall-clock time, so they pass through unchanged.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return str(value)
    text = str(value)
    if _OFFSET_RE.search(text) and "T" in text:
        try:
            ts = pd.Timestamp(text).tz_convert(C.TIMEZONE).tz_localize(None)
            return ts.isoformat()
        except (ValueError, TypeError):
            return text
    return text


def query_response(records: list[dict], as_of: str = "") -> dict:
    """The body of a finished REST query, as the sample fixtures store it."""
    body = {"totalSize": len(records), "done": True, "records": records}
    if as_of:
        body["as_of"] = as_of
    return body
