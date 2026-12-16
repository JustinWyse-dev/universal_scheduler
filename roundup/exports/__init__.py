"""Files a person reviews and uploads: Roundup never writes to another system itself.

- `hoc`: HandsOn Connect volunteer occurrences from the Equestrian sheet (pilot, draft only)
- `gomeddo`: a GoMeddo schedule import (set up a season, or clone a week)
- `change_requests`: asks for Salesforce, shaped like a proposed `Roundup_Change_Request__c`
- `common`: the checks, the manifest and saving (real mode: `data/raw/exports/`)

The per-person `.ics` is on My schedule (`roundup/ics.py`).
"""
