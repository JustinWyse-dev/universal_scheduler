"""Propose Salesforce API names for the columns Roundup reads from today's BigQuery copy.

    .\\.venv\\Scripts\\python.exe -m roundup.salesforce.propose_mapping

The BigQuery copy flattens Salesforce names: B25__Start_Date__c arrives as b_25_start_date_c, and a
custom field Start_Date__c as start_date_c. This works those names back out and prints field lists to
paste into data_private/salesforce/mapping.toml. Every proposal is a guess (verified = false) until
check_mapping confirms it against a describe file from NAC's org. A column with no clear Salesforce
name (worked out by BigQuery, or taken from a related record) gets api = "" and a hint.
It reads only the column lists in roundup/sources/metabase.py; it connects to nothing.
"""
from __future__ import annotations

import re

from ..sources import metabase

STANDARD = {"id": "Id", "name": "Name", "last_modified_date": "LastModifiedDate",
            "created_date": "CreatedDate", "system_modstamp": "SystemModstamp"}
# Hints for columns that are probably a related record's field (never written into the proposal).
HINTS = {
    "resource_name": "B25__Resource__r.Name",
    "reservation_type": "B25__Reservation_Type__r.Name",
    "reservation_status": "B25__Status__r.Name",
    "location_name": "a location lookup's Name",
    "class_name": "a class or product lookup's Name",
    "group_name": "the Account's Name",
    "opp_stage": "the Opportunity's StageName",
    "opp_type": "the Opportunity's Type",
    "product_name": "the Product's Name",
}
# GoMeddo's public relationship names: safe to propose outright.
KNOWN_RELATIONSHIPS = {"resource_name": "B25__Resource__r.Name"}

TABLES = {
    "offerings (aa.portal_offering)": metabase.PORTAL_COLUMNS,
    "gomeddo_reservations (aa.lodge_reservations)": metabase.LODGE_COLUMNS,
    "group_estimates (aa.group_exp)": metabase.GROUP_COLUMNS,
}


def propose(column: str) -> tuple[str, str]:
    """('b_25_start_date_c') -> ('B25__Start_Date__c', note)."""
    col = column.strip().lower()
    if col in STANDARD:
        return STANDARD[col], "standard field"
    if col in KNOWN_RELATIONSHIPS:
        return KNOWN_RELATIONSHIPS[col], "GoMeddo relationship (public package name)"
    m = re.match(r"^([a-z])_(\d+)_(.+)_c$", col)  # b_25_start_date_c -> B25__Start_Date__c
    if m:
        prefix = f"{m.group(1).upper()}{m.group(2)}"
        return f"{prefix}__{_title(m.group(3))}__c", "managed-package field"
    if col.endswith("_c"):
        return f"{_title(col[:-2])}__c", "custom field"
    return "", f"worked out by BigQuery or from a related record; ask the admin (maybe {HINTS[col]})" \
        if col in HINTS else "worked out by BigQuery or from a related record; ask the admin"


def _title(snake: str) -> str:
    return "_".join(part[:1].upper() + part[1:] for part in snake.split("_") if part)


def main() -> None:
    print("# Proposed by roundup.salesforce.propose_mapping. Every name is a guess: verified = false.")
    for title, columns in TABLES.items():
        print(f"\n# {title}\nfields = [")
        for col in columns:
            api, note = propose(col)
            print(f'  {{ metabase = "{col}", api = "{api}" }},  # {note}')
        print("]")


if __name__ == "__main__":
    main()
