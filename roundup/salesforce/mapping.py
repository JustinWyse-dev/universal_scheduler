"""The mapping: which Salesforce objects and fields Roundup may read, and the SOQL built from it.

The mapping is the allowlist. Live mode queries only fields listed here (plus Id and SystemModstamp),
never FIELDS(ALL), and never a field that looks sensitive. Loading refuses a mapping that breaks
those rules, and build_query checks again, so a bad edit can't slip a field through.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .. import config as C
from .sensitive import is_sensitive

API_PATH_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)*$")
OBJECT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
SYSTEM_FIELDS = ("Id", "SystemModstamp")
DATE_TYPES = ("date",)
DATETIME_TYPES = ("datetime",)


class MappingError(ValueError):
    """The mapping file breaks a rule (a sensitive or malformed field)."""


class MappingNotReady(RuntimeError):
    """The mapping still has a placeholder where live mode needs a real name."""


@dataclass(frozen=True)
class Field:
    api: str           # Salesforce API path ("" = not known yet)
    metabase: str = ""  # column in today's BigQuery copy
    type: str = "string"


@dataclass(frozen=True)
class Source:
    name: str
    label: str
    object: str
    connection: str = "main"
    metabase_table: str = ""
    window_start: str = ""
    window_end: str = ""
    resource_type_field: str = ""
    count_by: str = ""
    count_statuses: tuple[str, ...] = ()
    verified: bool = False
    fields: tuple[Field, ...] = ()

    @property
    def is_placeholder(self) -> bool:
        return not OBJECT_RE.match(self.object or "")

    def allowlist(self) -> list[str]:
        names = list(SYSTEM_FIELDS)
        for f in self.fields:
            if f.api and f.api not in names:
                names.append(f.api)
        for extra in (self.resource_type_field, self.window_start, self.window_end, self.count_by):
            if extra and extra not in names:
                names.append(extra)
        return names

    def field_type(self, api: str) -> str:
        for f in self.fields:
            if f.api == api:
                return f.type
        return "datetime" if api == "SystemModstamp" else "string"

    def metabase_fields(self) -> list[Field]:
        return [f for f in self.fields if f.metabase]


@dataclass
class Mapping:
    sources: dict[str, Source]
    path: Path
    private: bool = False

    def source(self, name: str) -> Source:
        if name not in self.sources:
            raise MappingError(f"The mapping has no [sources.{name}] section.")
        return self.sources[name]

    def objects(self) -> set[str]:
        return {s.object for s in self.sources.values() if not s.is_placeholder}


def _check_api(path: str, where: str) -> None:
    if not API_PATH_RE.match(path):
        raise MappingError(f"{where}: '{path}' isn't a Salesforce field name.")
    if is_sensitive(path):
        raise MappingError(f"{where}: '{path}' looks like a sensitive field. Roundup never reads those.")


def parse_mapping(data: dict, path: Path, private: bool = False) -> Mapping:
    sources: dict[str, Source] = {}
    for name, raw in (data.get("sources") or {}).items():
        fields = []
        for i, f in enumerate(raw.get("fields") or []):
            api = str(f.get("api", "")).strip()
            metabase = str(f.get("metabase", "")).strip()
            where = f"[sources.{name}] field {i + 1}"
            if api:
                _check_api(api, where)
            if metabase and is_sensitive(metabase):
                raise MappingError(f"{where}: column '{metabase}' looks sensitive. Roundup never reads those.")
            if not api and not metabase:
                raise MappingError(f"{where}: give an api name, a metabase column, or both.")
            fields.append(Field(api=api, metabase=metabase, type=str(f.get("type", "string")).strip().lower()))
        src = Source(
            name=name, label=str(raw.get("label", name)), object=str(raw.get("object", "")).strip(),
            connection=str(raw.get("connection", "main")).strip() or "main",
            metabase_table=str(raw.get("metabase_table", "")), window_start=str(raw.get("window_start", "")).strip(),
            window_end=str(raw.get("window_end", "")).strip(),
            resource_type_field=str(raw.get("resource_type_field", "")).strip(),
            count_by=str(raw.get("count_by", "")).strip(),
            count_statuses=tuple(str(s) for s in raw.get("count_statuses", [])),
            verified=bool(raw.get("verified", False)), fields=tuple(fields),
        )
        for extra in (src.window_start, src.window_end, src.resource_type_field, src.count_by):
            if extra:
                _check_api(extra, f"[sources.{name}]")
        sources[name] = src
    return Mapping(sources=sources, path=path, private=private)


def load_mapping(path: Path | None = None, prefer_private: bool = True) -> Mapping:
    """The private mapping when it exists (and is wanted), otherwise the committed example."""
    if path is None:
        path = C.SF_MAPPING_PRIVATE if prefer_private and C.SF_MAPPING_PRIVATE.exists() else C.SF_MAPPING_EXAMPLE
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    return parse_mapping(data, Path(path), private=Path(path) == C.SF_MAPPING_PRIVATE)


# ---------------------------------------------------------------------------
# SOQL, built only from the allowlist
# ---------------------------------------------------------------------------
def _literal(value: date | datetime, ftype: str) -> str:
    if ftype in DATETIME_TYPES:
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%dT%H:%M:%SZ")
        return f"{value.isoformat()}T00:00:00Z"
    return (value.date() if isinstance(value, datetime) else value).isoformat()


def _quote(text: str) -> str:
    return "'" + str(text).replace("\\", "\\\\").replace("'", "\\'") + "'"


def build_query(src: Source, start: date | None = None, end: date | None = None,
                since: str | None = None, resource_types=None) -> str:
    """SELECT <allowlisted fields> FROM <object> WHERE <window> [AND SystemModstamp > since]."""
    if src.is_placeholder:
        raise MappingNotReady(f"{src.label}: the mapping still says '{src.object}'. "
                              "Fill in the real object name in data_private/salesforce/mapping.toml.")
    fields = src.allowlist()
    for f in fields:
        _check_api(f, src.label)
    where: list[str] = []
    if start is not None and end is not None:
        if not src.window_start:
            raise MappingNotReady(f"{src.label}: the mapping has no window_start field to filter dates on.")
        s_type = src.field_type(src.window_start)
        if src.window_end:
            e_type = src.field_type(src.window_end)
            where.append(f"{src.window_end} >= {_literal(start, e_type)}")
            where.append(f"{src.window_start} <= {_literal(end, s_type)}")
        else:
            where.append(f"{src.window_start} >= {_literal(start, s_type)}")
            where.append(f"{src.window_start} <= {_literal(end, s_type)}")
    if since:
        if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{4})$", since):
            raise MappingError(f"'{since}' isn't a Salesforce timestamp.")
        where.append(f"SystemModstamp > {since}")
    if resource_types and src.resource_type_field:
        where.append(f"{src.resource_type_field} IN ({', '.join(_quote(t) for t in resource_types)})")
    soql = f"SELECT {', '.join(fields)} FROM {src.object}"
    if where:
        soql += " WHERE " + " AND ".join(where)
    return soql + " ORDER BY Id"


def build_count_query(src: Source, occurrence_ids: list[str]) -> str:
    """Sign-up COUNTS per shift. Never selects who signed up."""
    if src.is_placeholder:
        raise MappingNotReady(f"{src.label}: the mapping still says '{src.object}'.")
    if not src.count_by:
        raise MappingNotReady(f"{src.label}: the mapping has no count_by field.")
    _check_api(src.count_by, src.label)
    ids = [i for i in occurrence_ids if re.match(r"^[A-Za-z0-9]{15,18}$", str(i))]
    where = [f"{src.count_by} IN ({', '.join(_quote(i) for i in ids) or _quote('')})"]
    status_field = next((f.api for f in src.fields if f.api.lower().endswith("status__c")), "")
    if src.count_statuses and status_field:
        _check_api(status_field, src.label)
        where.append(f"{status_field} IN ({', '.join(_quote(s) for s in src.count_statuses)})")
    return (f"SELECT {src.count_by}, COUNT(Id) n FROM {src.object} WHERE {' AND '.join(where)} "
            f"GROUP BY {src.count_by}")
