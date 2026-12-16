"""Field names and labels Roundup must never read from Salesforce.

CLAUDE.md lists what Roundup never pulls: health, disability and support needs; height, weight, age and
birth date; contact details; payments and scholarships; incidents. This pattern is the machine check for
that list. The mapping loader refuses any allowlisted field that matches it, the SOQL builder checks every
field again, and check_mapping runs it over field labels from Salesforce's own describe files.

Names and labels are lower-cased and every run of other characters becomes "_" before matching, so
"Participant Age", "Participant_Age__c" and "participant age" all read "participant_age". "age" counts
only as a whole word part, so "opp_stage" and "Page" pass.
"""
from __future__ import annotations

import re

SENSITIVE_PATTERN = re.compile(
    r"disab|diagnos|medic|health|weight|height|birth|dob|(^|_)age(_|$)|phone|email|address|emergency"
    r"|scholar|payment|card|incident|allerg|seizure"
    # Added Dec 2026 (Phase 0 report, question 7): support needs and other personal details.
    r"|support|accommodat|impair|injur|insur|guardian|diet|(^|_)ssn(_|$)|gender",
    re.I,
)


def normalize(text: str) -> str:
    """'Participant Age' -> 'participant_age'; 'B25__Start__c' -> 'b25_start_c'."""
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def is_sensitive(name: str, label: str = "") -> bool:
    """True if a field's API name or its label looks like something Roundup must never read."""
    for text in (name, label):
        if text and SENSITIVE_PATTERN.search(normalize(text)):
            return True
    # A relationship path ("Contact__r.Phone") is checked one part at a time too.
    return any(SENSITIVE_PATTERN.search(normalize(part)) for part in str(name or "").split("."))
