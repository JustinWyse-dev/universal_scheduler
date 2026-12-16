"""Check the mapping against describe files from NAC's org, offline. No sign-in, no connection.

    .\\.venv\\Scripts\\python.exe -m roundup.salesforce.check_mapping describe\\B25__Reservation__c.json ...

The Salesforce admin exports one describe file per object (`sf sobject describe --sobject <Object>
--json`, or Workbench > Info > Standard & Custom Objects). This reads them and reports, per source:
- fields the mapping lists that the object doesn't have
- type mismatches (the mapping says number, Salesforce says text)
- any listed field whose NAME OR LABEL looks sensitive (roundup/salesforce/sensitive.py)
- sources still pointing at a <placeholder> object, or with no describe file given
Exit code 0 when everything checks out, 1 otherwise. Mapping: --mapping, else the private one, else the
example.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .mapping import Mapping, load_mapping
from .sensitive import is_sensitive

# Salesforce describe types that satisfy each mapping type.
COMPATIBLE = {
    "id": {"id", "reference"}, "reference": {"reference", "id"},
    "string": {"string", "textarea", "picklist", "email", "phone", "url", "reference", "id", "combobox"},
    "picklist": {"picklist", "string", "multipicklist", "combobox"},
    "double": {"double", "int", "currency", "percent", "long"}, "boolean": {"boolean"},
    "date": {"date", "datetime"}, "datetime": {"datetime"}, "time": {"time", "string"},
}


def load_describe(path: Path) -> dict:
    body = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(body, dict) and "result" in body:  # `sf ... --json` wraps the describe in "result"
        body = body["result"]
    return body


def check(mapping: Mapping, describes: list[dict]) -> list[str]:
    by_object = {d.get("name"): d for d in describes if d.get("name")}
    problems: list[str] = []
    for src in mapping.sources.values():
        if src.is_placeholder:
            problems.append(f"{src.label}: the object is still a placeholder ({src.object}).")
            continue
        desc = by_object.get(src.object)
        if not desc:
            problems.append(f"{src.label}: no describe file for {src.object} was given.")
            continue
        fields = {f["name"].lower(): f for f in desc.get("fields", [])}
        rels = {str(f.get("relationshipName") or "").lower(): f for f in desc.get("fields", []) if f.get("relationshipName")}
        for f in src.fields:
            if not f.api:
                problems.append(f"{src.label}: '{f.metabase}' has no Salesforce field yet (live mode leaves it blank).")
                continue
            head, _, rest = f.api.partition(".")
            if rest:
                rel = rels.get(head.lower())
                if not rel:
                    problems.append(f"{src.label}: {f.api}: {src.object} has no relationship called {head}.")
                # The far end of a relationship needs that object's own describe file; not checked here.
                continue
            got = fields.get(f.api.lower())
            if not got:
                problems.append(f"{src.label}: {f.api} isn't a field on {src.object}.")
                continue
            if is_sensitive(got.get("name", ""), got.get("label", "")):
                problems.append(f"{src.label}: {f.api} (label '{got.get('label', '')}') looks SENSITIVE. Remove it.")
            sf_type = str(got.get("type", "")).lower()
            if sf_type and sf_type not in COMPATIBLE.get(f.type, {f.type}):
                problems.append(f"{src.label}: {f.api} is '{sf_type}' in Salesforce, but the mapping says '{f.type}'.")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check Roundup's Salesforce mapping against describe files.")
    ap.add_argument("describe", nargs="*", help="describe JSON files exported from NAC's org")
    ap.add_argument("--mapping", type=Path, default=None)
    args = ap.parse_args(argv)
    mapping = load_mapping(args.mapping)
    files: list[Path] = []
    for pattern in args.describe:  # PowerShell doesn't expand wildcards for Python, so do it here
        path = Path(pattern)
        files += sorted(path.parent.glob(path.name)) if any(c in path.name for c in "*?[") else [path]
    problems = check(mapping, [load_describe(p) for p in files])
    print(f"Mapping: {mapping.path.name}{' (private)' if mapping.private else ' (example)'}")
    if not problems:
        print("Everything checks out.")
        return 0
    print(f"{len(problems)} thing{'s' if len(problems) != 1 else ''} to fix:")
    for p in problems:
        print(f"  - {p}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
