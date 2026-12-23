"""Change requests: a file shaped like a proposed Salesforce staging object, `Roundup_Change_Request__c`.

The object is a proposal: the Salesforce admin would own it. A manager asks for a change in Roundup (a
same-day capacity drop that closes a slot, a staff swap, a horse swap, or an attendance count); the file
carries the asks to Salesforce, where a person applies them. Roundup never applies a change.

A request is "Proposed" (waiting to go) until a file carries it. Making the file moves it to "Requested"
(sent, waiting on Salesforce's admin), so the next file never carries it twice; the manager then marks it
"Done" or "Rejected" as the admin says, or sends it again ("Proposed"). These statuses are Roundup's own
record: nothing here reads back from Salesforce. A request still open shows in an event's details.

The reason is picked from a short list (weather, staffing...). There is no free text, so nothing
personal or medical can end up in it.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .common import STOP, Built, Problem, is_sf_id, template_problems

COLUMNS = ["Type__c", "Target_Object__c", "Target_Record_Id__c", "Field__c", "Current_Value__c",
           "Proposed_Value__c", "Reason__c", "Requested_By_Role__c", "Requested_At__c", "Status__c",
           "Source_As_Of__c"]
STORE_FIELDS = ["type", "target_object", "target_record_id", "field", "current_value", "proposed_value", "reason",
                "requested_by_role", "requested_at", "status", "source_as_of"]
# Kind -> (what it changes, the field, how the proposed value is asked for). Field names TO CONFIRM.
KINDS = {
    "Capacity drop": ("Close spots on a class today", "Capacity__c", "number"),
    "Staff swap": ("Give a booking to another instructor", "Instructor__c", "person"),
    "Horse swap": ("Put another horse on a lesson", "Horse__c", "horse"),
    "Attendance": ("Record how many came", "Attended_Count__c", "number"),
}
REASONS = ("Weather", "Staffing", "Horse availability", "Facility", "Low sign-ups", "Schedule change",
           "Other operational")
OPEN = ("Proposed", "Requested")  # still open: shown in a booking's details
TO_SEND = ("Proposed",)  # what the next file carries: asked for, in no file yet
SENT = "Requested"  # in a file made, waiting on Salesforce's admin
# Field -> the word on screen (the file keeps the field name).
FIELD_WORDS = {field: word for field, word in [("Capacity__c", "capacity"), ("Instructor__c", "instructor"),
                                                ("Horse__c", "horse"), ("Attended_Count__c", "how many came")]}


def target_of(ev) -> tuple[str, str] | None:
    """(Salesforce object, record Id) a change to this event would be made on; None when it has no
    Salesforce record (an Outlook entry, a sheet line, a Roundup duty)."""
    sid = str(ev.get("source_id") or "")
    if ev.get("source") == "portal" and is_sf_id(sid):
        return "Offering", sid
    if ev.get("source") == "lodge" and is_sf_id(sid):
        return "B25__Reservation__c", sid
    if is_sf_id(sid) and sid.startswith("a0R"):
        return "B25__Reservation__c", sid
    return None


# Change this booking (views/edit.py): the fields of a Salesforce booking a change request can change, by the field's
# name there, and what a role without the right to send one reads instead.
FIELD_KINDS = {"staff": "Staff swap", "equipment": "Horse swap", "capacity": "Capacity drop"}
ASK_WORDS = "A program manager sends this to Salesforce as a change request."


def request_kind(ev, field: str) -> str:
    """The kind of change request (KINDS) that asks Salesforce to change this field of this booking, or "" when
    none does: the booking has no Salesforce record, or no request changes that field."""
    kind = FIELD_KINDS.get(field, "")
    return kind if kind and target_of(ev) is not None else ""


def build(requests: pd.DataFrame, sources: dict[str, str]) -> Built:
    built = Built("change_requests", "Change requests (Roundup_Change_Request__c)", pd.DataFrame(), sources)
    if requests is None or requests.empty:
        built.rows = pd.DataFrame(columns=COLUMNS)
        built.problems.append(Problem(STOP, "No change requests waiting to go."))
        return built
    reqs = requests[requests["status"].isin(TO_SEND)].copy()
    out = pd.DataFrame({col: reqs[fld].fillna("").astype(str) if fld in reqs else ""
                        for col, fld in zip(COLUMNS, STORE_FIELDS)}, columns=COLUMNS).reset_index(drop=True)
    out["Status__c"] = "Proposed"
    built.rows = out
    built.record_ids = [int(i) for i in reqs["id"]] if "id" in reqs else []
    built.event_ids = [[] for _ in range(len(out))]
    built.problems += template_problems(out, COLUMNS, ["Type__c", "Target_Object__c", "Target_Record_Id__c",
                                                       "Proposed_Value__c", "Requested_By_Role__c"])
    for n, r in enumerate(out.to_dict("records"), start=1):
        if not is_sf_id(r["Target_Record_Id__c"]):
            built.problems.append(Problem(STOP, "The target isn't a Salesforce record ID.", n))
        if r["Type__c"] not in KINDS:
            built.problems.append(Problem(STOP, f"“{r['Type__c']}” isn't a kind of change Roundup asks for.", n))
        if r["Reason__c"] and r["Reason__c"] not in REASONS:
            built.problems.append(Problem(STOP, "The reason isn't one from the list.", n))
        if "@" in " ".join(map(str, r.values())):
            built.problems.append(Problem(STOP, "A field holds an email address. Requests carry roles, not people.", n))
    if out.empty:
        built.problems.append(Problem(STOP, "No change requests waiting to go."))
    return built


def now_iso() -> str:
    from ..data import mountain_now
    return mountain_now().replace(microsecond=0).isoformat()


def stamp(when: datetime) -> str:
    return when.replace(microsecond=0).isoformat()
