"""Roundup's own store: the few things Roundup itself keeps, and a log of every change.

What lives here (nothing else does): weekly availability and time off, duties (barn chores, opening,
MOD, trainings, intern administrivia), assignments of a person, horse, room, vehicle or equipment to an
event (or one in place of another, or a new time), the horse roster and when a horse can't work,
volunteer needs, change requests, export batches, exceptions approved and conflicts reviewed on the
Conflicts page, rules changed there from the catalog's defaults, shift answers ("I'll be there" or "I
can't make it"), open shifts offered to people, volunteer spots waiting for the volunteer team's yes before they
go out (asks), hands up for an open one ("I can take this", "I can help"), front-desk check-ins on the ski Day board
(kept two days, roundup/checkin.py), and the audit log.

- **Real data:** SQLite at `data/raw/roundup.db` (git-ignored, stays on this machine).
- **Sample data:** an in-memory copy seeded from `data/sample/store_seed.json`. With
  `DEMO_STORE = "shared"` every visitor shares one copy (so a program manager's offer reaches a
  volunteer's Home); it starts over each night and whenever Roundup is updated (a restart), and when
  someone with the reset code starts it over from the sidebar (`ui.demo_reset_code`). Pages that save a
  decision there say that everyone sees it, and how long it lasts.

Each table maps one to one onto a future Salesforce custom object (or Postgres table); the field names
are in the comments, so moving storage later is a swap, not a redesign.

Roundup never writes to any other system. "Publish" only marks a row as published here; getting a change
into Salesforce, GoMeddo or HandsOn Connect is an export a person reviews and uploads (Phase 5).

Who may change what is `RIGHTS` below (the "View as" role, or with sign-in on the person's Roundup role). A program
manager's yes or no on someone's availability, hours or time off is narrower: only for the people in their programs
(`decides_for`), so the store refuses one the page would never offer. The audit log says in a column of its own when
an admin made a change (`Store.BY_ADMIN`), and a review keeps what its reviewer saw in its own column. A store file
made by an older Roundup gets the new columns when it opens, and its reviews are moved into them.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from . import checkin
from . import config as C
from . import privacy
from .signoffs import (DECLINED as ASK_DECLINED, FILLED as ASK_FILLED, OFFERED as ASK_OFFERED, OPEN as ASK_OPEN,
                       SET_ASIDE as ASK_SET_ASIDE, WAITING as ASK_WAITING, WITHDRAWN as ASK_WITHDRAWN)

DB_FILE = "roundup.db"
SEED_FILE = "store_seed.json"

# Every table: Salesforce object name, then its columns as (column, SQL type, Salesforce field).
TABLES: dict[str, tuple[str, list[tuple[str, str, str]]]] = {
    "availability_patterns": ("Roundup_Availability__c", [
        ("staff_id", "TEXT NOT NULL", "Staff__c"),             # lookup to the person (Contact or User)
        ("weekday", "INTEGER NOT NULL", "Weekday__c"),         # 0 = Monday ... 6 = Sunday
        ("start_time", "TEXT NOT NULL", "Start_Time__c"),      # HH:MM, Mountain time
        ("end_time", "TEXT NOT NULL", "End_Time__c"),
        ("effective_from", "TEXT NOT NULL", "Effective_From__c"),
        ("effective_to", "TEXT", "Effective_To__c"),           # blank = until changed
        ("status", "TEXT NOT NULL DEFAULT 'approved'", "Status__c"),  # approved | proposed | declined | replaced
        ("proposed_by_role", "TEXT", "Proposed_By_Role__c"),
        ("submission_id", "TEXT", "Submission__c"),            # the availability_responses row it came with
    ]),
    "availability_exceptions": ("Roundup_Availability_Exception__c", [
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("day", "TEXT NOT NULL", "Date__c"),
        ("start_time", "TEXT", "Start_Time__c"),               # blank = all day
        ("end_time", "TEXT", "End_Time__c"),
        ("kind", "TEXT NOT NULL", "Type__c"),                  # off | extra. Never a reason: shown as "Time off"
        ("status", "TEXT NOT NULL DEFAULT 'approved'", "Status__c"),
        ("proposed_by_role", "TEXT", "Proposed_By_Role__c"),
        ("submission_id", "TEXT", "Submission__c"),
    ]),
    "availability_requests": ("Roundup_Availability_Request__c", [  # "Send us your availability for …"
        ("title", "TEXT NOT NULL", "Name"),
        ("audience", "TEXT NOT NULL", "Audience__c"),          # instructors | volunteers (config.REQUEST_AUDIENCES)
        ("department", "TEXT", "Department__c"),               # blank = every program
        ("first_day", "TEXT NOT NULL", "Start_Date__c"),
        ("last_day", "TEXT NOT NULL", "End_Date__c"),
        ("due_day", "TEXT NOT NULL", "Due_Date__c"),
        ("status", "TEXT NOT NULL DEFAULT 'open'", "Status__c"),  # open | closed
        ("created_by_role", "TEXT", "Created_By_Role__c"),
    ]),
    "availability_responses": ("Roundup_Availability_Response__c", [  # one person's whole week, sent at once
        ("submission_id", "TEXT NOT NULL", "Submission_Key__c"),
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("request_id", "INTEGER", "Request__c"),               # blank = sent without being asked
        ("kind", "TEXT NOT NULL", "Type__c"),                  # week | no_change
        ("effective_from", "TEXT NOT NULL", "Effective_From__c"),
        ("effective_to", "TEXT", "Effective_To__c"),           # blank = until changed
        ("details", "TEXT", "Details__c"),                     # "Mon, Wed: mornings · 2 dates off". Never a reason
        ("status", "TEXT NOT NULL DEFAULT 'proposed'", "Status__c"),  # proposed | approved | declined
        ("proposed_by_role", "TEXT", "Proposed_By_Role__c"),
        # What its yes ended or replaced, so an Undo can put it back (JSON: "ended" [[pattern id, its effective_to
        # before, the day it was ended on]], "replaced" [pattern ids]; "newer": a newer answer or yes stands since,
        # so it can't be undone). Never a name, a note or a reason.
        ("undo_restore", "TEXT", "Undo_Restore__c"),
    ]),
    "duties": ("Roundup_Duty__c", [
        ("title", "TEXT NOT NULL", "Name"),
        ("kind", "TEXT NOT NULL", "Type__c"),                  # DUTY_KINDS
        ("department", "TEXT", "Department__c"),
        ("day", "TEXT NOT NULL", "Date__c"),
        ("start_time", "TEXT NOT NULL", "Start_Time__c"),
        ("end_time", "TEXT NOT NULL", "End_Time__c"),
        ("staff_id", "TEXT", "Staff__c"),                      # blank = still needs someone
        ("location", "TEXT", "Location__c"),
        ("status", "TEXT NOT NULL DEFAULT 'draft'", "Status__c"),  # draft | published
        ("created_by_role", "TEXT", "Created_By_Role__c"),
    ]),
    "assignments": ("Roundup_Assignment__c", [
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),         # the event's id in Roundup (a Salesforce Id once live)
        ("kind", "TEXT NOT NULL", "Type__c"),                  # staff | horse | room | vehicle | equipment | move
                                                               # | volunteer (a volunteer who picked up a spot)
                                                               # | <kind>_off | volunteers_needed (CHANGE_KINDS)
        ("value", "TEXT NOT NULL", "Assigned__c"),             # staff id, or the resource's name; move: "start/end"
        ("status", "TEXT NOT NULL DEFAULT 'draft'", "Status__c"),  # draft | published | dropped (a move whose
                                                               # booking changed in its source; never applied)
        ("created_by_role", "TEXT", "Created_By_Role__c"),
        ("replaces", "TEXT", "Replaces__c"),                   # the staff id or resource it takes the place of
                                                               # (blank = an addition); move: the old "start/end"
    ]),
    "horses": ("Roundup_Horse__c", [
        ("name", "TEXT NOT NULL UNIQUE", "Name"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | retired
        ("daily_limit", "INTEGER", "Daily_Lesson_Limit__c"),   # lessons a day, TO CONFIRM
        ("weekly_limit", "INTEGER", "Weekly_Lesson_Limit__c"),
    ]),
    "horse_unavailable": ("Roundup_Horse_Unavailable__c", [
        ("horse", "TEXT NOT NULL", "Horse__c"),
        ("first_day", "TEXT NOT NULL", "Start_Date__c"),
        ("last_day", "TEXT NOT NULL", "End_Date__c"),
        ("reason", "TEXT NOT NULL", "Reason__c"),              # HORSE_REASONS only
        ("created_by_role", "TEXT", "Created_By_Role__c"),
    ]),
    "volunteer_needs": ("Roundup_Volunteer_Need__c", [
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),
        ("role", "TEXT NOT NULL", "Role__c"),                  # Leader, Sidewalker, Spotter, Lift assist...
        ("needed", "INTEGER NOT NULL", "Needed__c"),
        ("filled", "INTEGER NOT NULL DEFAULT 0", "Filled__c"),  # a count, never who
        ("status", "TEXT NOT NULL DEFAULT 'open'", "Status__c"),
        ("created_by_role", "TEXT", "Created_By_Role__c"),
    ]),
    "change_requests": ("Roundup_Change_Request__c", [          # a proposal: the Salesforce admin would own it
        ("type", "TEXT NOT NULL", "Type__c"),                  # capacity drop | staff swap | horse swap | attendance
        ("target_object", "TEXT NOT NULL", "Target_Object__c"),
        ("target_record_id", "TEXT NOT NULL", "Target_Record_Id__c"),
        ("field", "TEXT", "Field__c"),
        ("current_value", "TEXT", "Current_Value__c"),
        ("proposed_value", "TEXT", "Proposed_Value__c"),
        ("reason", "TEXT", "Reason__c"),
        ("requested_by_role", "TEXT", "Requested_By_Role__c"),
        ("requested_at", "TEXT", "Requested_At__c"),
        ("status", "TEXT NOT NULL DEFAULT 'Proposed'", "Status__c"),
        ("source_as_of", "TEXT", "Source_As_Of__c"),
    ]),
    "export_batches": ("Roundup_Export_Batch__c", [
        ("kind", "TEXT NOT NULL", "Type__c"),
        ("built_at", "TEXT NOT NULL", "Built_At__c"),
        ("built_by_role", "TEXT", "Built_By_Role__c"),
        ("rows", "INTEGER", "Row_Count__c"),
        ("sha256", "TEXT", "SHA256__c"),
        ("expires_at", "TEXT", "Expires_At__c"),
        ("file", "TEXT", "File_Name__c"),
        ("sources", "TEXT", "Source_As_Of__c"),                # JSON: each source's "as of"
    ]),
    "overrides": ("Roundup_Exception_Approval__c", [           # a rule hit a role approved: still shown
        ("violation_key", "TEXT NOT NULL", "Violation_Key__c"),
        ("rule_id", "TEXT NOT NULL", "Rule__c"),
        ("details", "TEXT", "Details__c"),                     # plain words: what was approved
        ("reason", "TEXT", "Reason__c"),                       # Fine as booked: one of FINE_REASONS (blank before)
        ("approved_by_role", "TEXT NOT NULL", "Approved_By_Role__c"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | withdrawn
    ]),
    "staff_levels": ("Roundup_Staff_Level__c", [
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("department", "TEXT NOT NULL", "Department__c"),
        ("level", "TEXT NOT NULL", "Level__c"),                # config.INSTRUCTOR_LEVELS
        ("set_by_role", "TEXT", "Set_By_Role__c"),
    ]),
    "reviews": ("Roundup_Conflict_Review__c", [                # someone looked at a rule hit on Conflicts
        ("violation_key", "TEXT NOT NULL", "Violation_Key__c"),  # the hit's key (rules); never with more after it
        ("rule_id", "TEXT NOT NULL", "Rule__c"),
        ("state", "TEXT NOT NULL", "State__c"),                # REVIEW_STATES: in_hand | not_a_problem
        ("reason", "TEXT", "Reason__c"),                       # not_a_problem: one of REVIEW_REASONS
        ("note", "TEXT", "Note__c"),                           # up to 200 characters; everyone sees it
        ("reviewed_by_role", "TEXT NOT NULL", "Reviewed_By_Role__c"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | reopened
        ("fingerprint", "TEXT", "Fingerprint__c"),             # what the reviewer saw (rulesettings.fingerprint,
                                                               # 12 hex): once the hit differs, the review no longer
                                                               # applies. Blank: saved before fingerprints
    ]),
    "rule_settings": ("Roundup_Rule_Setting__c", [            # a rule changed from the catalog on Conflicts
        ("rule_id", "TEXT NOT NULL", "Rule__c"),
        ("enabled", "INTEGER NOT NULL DEFAULT 1", "Enabled__c"),  # 1 on, 0 off
        ("severity", "TEXT", "Severity__c"),                   # conflict | check | blank = the catalog's
        ("settings", "TEXT", "Settings__c"),                   # JSON: only the numbers changed from the catalog
        ("note", "TEXT", "Note__c"),
        ("changed_by_role", "TEXT NOT NULL", "Changed_By_Role__c"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | replaced | reset
    ]),
    "audit_log": ("Roundup_Audit__c", [
        ("at", "TEXT NOT NULL", "CreatedDate"),
        ("role", "TEXT NOT NULL", "Role__c"),                  # the role it was made as ("View as", or the sign-in's;
                                                               # an admin's: the role they viewed as)
        ("action", "TEXT NOT NULL", "Action__c"),              # added | changed | removed | published | approved ...
        ("table_name", "TEXT NOT NULL", "Object__c"),
        ("record_id", "INTEGER", "Record__c"),
        ("summary", "TEXT", "Summary__c"),                     # plain words; never a reason for time off
        ("by_admin", "INTEGER", "By_Admin__c"),                # 1: an admin made it, viewing as `role`
                                                               # (Store.BY_ADMIN); 0: not. Blank: written before
                                                               # this column
        ("by_key", "TEXT", "By_Key__c"),                       # a one-way tag of the signed-in person who made it
                                                               # (auth.signin_key, Store.as_person); '' with nobody
                                                               # signed in. Never a name, an address or a staff id
        ("batch", "TEXT", "Batch__c"),                         # one id per click (Store.batch): the lines one
                                                               # click wrote share it. Blank: written before this
        ("event_id", "TEXT", "Event_Key__c"),                  # the booking the line is about, as written (a duty's
                                                               # "duty-<id>"; '' for none), so a booking's history
                                                               # keeps a change after its row is taken back or gone
    ]),
    "confirmations": ("Roundup_Shift_Confirmation__c", [       # "I'll be there" or "I can't make it"
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("state", "TEXT NOT NULL", "State__c"),                # confirmed | declined
        ("note", "TEXT", "Note__c"),                           # blank or one of ANSWER_NOTES; never free text
        ("by_role", "TEXT", "By_Role__c"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | replaced (by a newer answer)
        ("volunteer", "INTEGER", "Volunteer__c"),              # 1: a volunteer's answer (counted, never named)
    ]),
    "shift_offers": ("Roundup_Shift_Offer__c", [               # an open shift offered to people (one row each)
        ("batch", "TEXT NOT NULL", "Offer_Key__c"),            # one offer to several people
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),
        ("kind", "TEXT NOT NULL", "Need__c"),                  # instructor | staff | volunteers (needs.KINDS)
        ("spots", "INTEGER NOT NULL DEFAULT 1", "Spots__c"),   # how many of the people asked can take it
        ("staff_id", "TEXT NOT NULL", "Staff__c"),             # the person asked
        ("status", "TEXT NOT NULL DEFAULT 'open'", "Status__c"),  # open | taken | passed | gone | filled | withdrawn
        ("offered_by_role", "TEXT", "Offered_By_Role__c"),
    ]),
    "help_offers": ("Roundup_Help_Offer__c", [                 # "I can take this" / "I can help": a hand up
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),         # the booking with the open need
        ("kind", "TEXT NOT NULL", "Need__c"),                  # instructor | staff | volunteers (needs.KINDS)
        ("staff_id", "TEXT NOT NULL", "Staff__c"),             # whose hand it is (only their own)
        ("status", "TEXT NOT NULL DEFAULT 'open'", "Status__c"),  # open | withdrawn. No note, no reason
        ("by_role", "TEXT", "By_Role__c"),
        ("volunteer", "INTEGER", "Volunteer__c"),              # 1: a volunteer's (counted, never named)
    ]),
    "offer_asks": ("Roundup_Offer_Ask__c", [                   # a volunteer spot waiting for the volunteer team's yes
        ("event_id", "TEXT NOT NULL", "Event_Key__c"),         # the booking with the open spots
        ("kind", "TEXT NOT NULL DEFAULT 'volunteers'", "Need__c"),  # volunteers (room for ski pick-ups later)
        ("spots", "INTEGER NOT NULL DEFAULT 1", "Spots__c"),   # how many places to offer
        ("asked_by_role", "TEXT", "Asked_By_Role__c"),         # the role that asked; '' when Roundup suggested it
        ("state", "TEXT NOT NULL DEFAULT 'waiting'", "State__c"),  # waiting | set_aside | offered | declined
                                                               # | withdrawn | filled (roundup/signoffs.py)
        ("day", "TEXT", "Day__c"),                             # set_aside: the Utah day it's set aside for
        ("batch", "TEXT", "Offer_Key__c"),                     # offered: the shift_offers batch the yes made
        ("decided_by_role", "TEXT", "Decided_By_Role__c"),     # never a note, a reason or a person
    ]),
    "privacy_settings": ("Roundup_Privacy_Setting__c", [       # what staff see of co-workers on Home (privacy.py)
        ("department", "TEXT NOT NULL", "Department__c"),      # the program (its department name)
        ("setting", "TEXT NOT NULL", "Setting__c"),            # a key of privacy.SETTINGS
        ("value", "INTEGER NOT NULL", "Value__c"),             # 1: names show; 0: counted
        ("changed_by_role", "TEXT", "Changed_By_Role__c"),     # a role, never a person; no note, no reason
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | replaced
    ]),
    # A front-desk mark on the ski Day board (roundup/checkin.py): no name, initials, note or reason. day is the
    # lesson's day (ISO); slot an instructor's staff id or a participant's place on the lesson ("1", "2"); at is Utah
    # time. Kept checkin.KEEP_DAYS, then deleted (prune_check_ins).
    "check_ins": ("Roundup_Check_In__c", [
        ("day", "TEXT NOT NULL", "Day__c"),
        ("program", "TEXT NOT NULL", "Program__c"),
        ("lesson_key", "TEXT NOT NULL DEFAULT ''", "Lesson_Key__c"),  # checkin.lesson_keys; "" for an instructor
        ("kind", "TEXT NOT NULL", "Kind__c"),                  # instructor | participant (checkin.KINDS)
        ("slot", "TEXT NOT NULL", "Slot__c"),
        ("state", "TEXT NOT NULL", "State__c"),                # in | out (the newest row decides)
        ("at", "TEXT NOT NULL", "At__c"),
        ("by_role", "TEXT NOT NULL", "By_Role__c"),            # a role, never a person
        ("by_admin", "INTEGER NOT NULL DEFAULT 0", "By_Admin__c"),  # 1: an admin made it (Store.BY_ADMIN)
    ]),
}

DUTY_KINDS = {"barn": "Barn chores", "opening": "Opening", "closing": "Closing", "schooling": "Horse schooling",
              "mod": "Manager on duty (MOD)", "training": "Training", "admin": "Administrivia", "other": "Other duty"}
# A horse's state while out (views/horses_view.py), never a medical detail. Rows saved with the older words still read:
# horses_view.reason_words says "Rest day" as "Resting", "Vet or farrier" as "Vet" and "Retiring" as "Out of work".
HORSE_REASONS = ("Resting", "Farrier", "Vet", "Out of work", "Other")
ASSIGN_KINDS = ("staff", "horse", "room", "vehicle", "equipment")
# Change this booking (views/edit.py, planning.EDIT_KINDS): a new time ("move"), someone or something taken off with
# nobody in their place ("<kind>_off") and how many volunteers a booking asks for ("volunteers_needed"). Values of
# assignments.kind, never new columns. change_booking saves them, with the Assign form's kinds, as one change.
CHANGE_KINDS = ("move", *(f"{k}_off" for k in ASSIGN_KINDS), "volunteers_needed")
# A volunteer who picked up a spot offered to them: an assignment of its own kind, never "staff", so they fill
# a volunteer spot and are never listed as the event's staff or instructor (planning.merge).
VOLUNTEER = "volunteer"
DRAFT, PUBLISHED = "draft", "published"
# A review of a rule hit (Conflicts): someone has it in hand, or it isn't a problem (and why).
REVIEW_STATES = {"in_hand": "In hand", "not_a_problem": "Not a problem"}
# Fine as booked (owner question 3, decided Dec 23, 2026): one of three fixed reasons, the only ones offered now. The
# older reasons stay so reviews saved with them still read.
FINE_REASONS = ("Planned this way", "They share it", "The data is wrong")
REVIEW_REASONS = (*FINE_REASONS, "Same booking entered twice", "Fine as booked", "Data slip in the source", "Other")
NOTE_MAX = 200
# A shift answer ("I'll be there" / "I can't make it"). Its note is one of a few fixed choices, never free
# text: free text invites a health or personal reason, which Roundup never keeps. Only planners see it.
CONFIRMED, DECLINED = "confirmed", "declined"
ANSWER_NOTE_MAX = 120
ANSWER_NOTES = ("I could take another shift that week", "I could swap with someone")
# Open shifts offered to people: what can be offered (a need from needs.KINDS) and where each offer stands.
# "gone": someone else took the last place; "filled": the need was filled another way, so the offer closed.
OFFER_KINDS = ("instructor", "staff", "volunteers")
OFFER_OPEN, OFFER_TAKEN, OFFER_PASSED, OFFER_GONE, OFFER_WITHDRAWN = "open", "taken", "passed", "gone", "withdrawn"
OFFER_FILLED = "filled"
# What take_offer says: picked up, or why not (each worded on Home, views/offer.py).
TAKE_OK, TAKE_TAKEN, TAKE_WITHDRAWN, TAKE_ANSWERED, TAKE_FILLED, TAKE_CANCELLED = (
    "ok", "taken", "withdrawn", "answered", "filled", "cancelled")
# A hand up for an open need ("I can take this" from staff, "I can help" from a volunteer, offer_help): it tells
# the program managers (or the volunteer team), who put the person on it as they would anyone. Only for
# yourself, with nothing to write: no note and no reason.
HELP_OPEN, HELP_WITHDRAWN = "open", "withdrawn"
# A volunteer spot goes out to volunteers only with the volunteer team's yes (owner answer 1, Dec 22, 2026): a
# program manager's or Leadership's offer of one is an ask (ask_to_offer) that waits for the team (sign_off,
# set_aside, decline_ask). Where an ask stands: signoffs.STATES. offer_shift refuses their offer with this.
ASK_TEAM = "Ask the volunteer team to offer it"
# What check_in says: marked (or taken back), or nothing to do because it already stood that way (a double tap, or
# two desks marking the same person: the first "here" and its time stand).
CHECK_IN_DONE, CHECK_IN_SAME = "done", "same"
# Tables whose writes are no change a person reviews: last_change (the TV board's "Last change in Roundup") and Your
# changes (changes.mine, changes.everyone) leave them out.
QUIET_TABLES = ("check_ins",)
# Undo (Store.undo, undo_batch; changes.may_undo asks the same undo_refusal, so Undo is drawn only where it works).
# What an audit line may be undone for: per table, the actions whose change has an inverse here. Anything else (a
# review, a rule setting, a duty, weekly hours, a check-in) is changed again where it was made.
UNDOABLE = {"assignments": ("added", "published"), "confirmations": ("added",), "availability_exceptions": ("added",),
            "shift_offers": ("offered",), "help_offers": ("added",), "offer_asks": ("asked",),
            # A week someone sent, approved on Team availability: Undo puts it back to waiting for approval and puts
            # back the hours its yes ended or replaced (Store.decide_submission keeps them in undo_restore).
            "availability_responses": ("approved",)}
UNDONE = "undone"  # the action of the audit line an Undo writes
ONLY_THEIRS = "Only the person who made a change can undo it."
STARTED = "It has started, so it can't be undone here."
NOT_UNDOABLE = "This change can't be undone here."
NOTHING_LEFT = "Nothing left to undo: it was changed or taken back since."
NO_RIGHT = "This role can't undo that change."
OFFERS_CLOSED = "Its offers were closed as filled, so it can't be undone here."
# A draft published this soon after it was added was one click (Assign and publish): undoing the publish takes the
# whole assignment back. A draft published later goes back to being a draft. Rows written by one store call are
# seconds apart at most (UNDO_SLACK).
ONE_CLICK = timedelta(seconds=60)
UNDO_SLACK = timedelta(seconds=5)

# What each "View as" role may change (section 7 of the build brief). Everything else is view only.
# The Conflicts page needs three more: "review" (I'm on it, Not a problem), "rules" (Conflicts > Rules) and
# "overrides" (approve an exception). These say only which tables a role may write. Which rules and hits
# it may act on is narrower, and lives in roundup/rulesettings.py: the role the rules catalog names to
# approve a rule's exceptions decides its hits (a program manager on its own programs), because that is
# the role that runs what the rule is about. Leadership approves hours and days off (and, since Dec 21, 2026,
# what a program manager approves, on every program); Lodge & operations vehicles and rooms; the volunteer team
# volunteers still needed. Leadership may also clear any hit. Group reservations runs no rule, so it clears
# nothing: it may say "I'm on it" on a check.
# Decided by the owner on Dec 16, 2026: Leadership, Lodge & operations and the Volunteer team review and edit
# (review hits, change rule settings, approve exceptions) for what they answer for. Leadership is not view-only.
# And on Dec 21, 2026: Leadership assigns instructors and fixes problems the way a program manager does, for
# every program (it has no My programs), and what it does takes effect at once (AT_ONCE): it assigns and
# publishes, approves time off and hours, offers open shifts and answers for someone who can't make one. The
# import files, instructor levels and availability requests stay with the program managers.
# Shifts: "confirm" answers for your own shifts (I'll be there / I can't make it) and picks up a shift
# offered to you; "confirmations" answers for anyone. "offers": offer an open shift to people (volunteer
# spots need only "volunteer_needs", so the volunteer team can offer those). "sign_off" (the volunteer team only,
# owner answer 1, Dec 22, 2026): what goes out to volunteers. Anyone else's offer of a volunteer spot is an ask
# that waits for the team's yes (needs_sign_off, ask_to_offer, sign_off). "privacy" (program managers and Leadership,
# owner answer 3, Dec 22, 2026): whether staff see their co-workers' names on Home, per program (set_privacy).
# "check_in" (owner, Dec 23, 2026): front-desk check-in on the ski Day board; a staff member only in Ski & Snowboard
# and a program manager only with it in My programs (checkin.may_check_in).
# "places" (owner question 7's default, Wave 20; it waits for the owner's yes): Lodge & operations, who run the rooms
# and vehicles, move a booking to another room or vehicle themselves (Store.move_place), published at once, in the
# audit log, with Undo (Store.remove on that row); never a person, a time or a volunteer count.
RIGHTS: dict[str, set[str]] = {
    "Leadership": {"assignments", "duties", "availability", "approve", "horses", "volunteer_needs", "publish",
                   "confirmations", "offers", "review", "rules", "overrides", "privacy", "check_in"},
    "Program manager": {"assignments", "duties", "availability", "approve", "horses", "volunteer_needs",
                        "change_requests", "exports", "export_gomeddo", "publish", "overrides", "levels",
                        "requests", "review", "rules", "confirmations", "offers", "privacy", "check_in"},
    "Staff member": {"own_availability", "confirm", "check_in"},
    "Volunteer": {"own_availability", "confirm"},
    "Volunteer team": {"volunteer_needs", "exports", "requests", "review", "rules", "overrides", "sign_off"},
    "Lodge & operations": {"review", "rules", "overrides", "places"},
    "Group reservations": {"review"},
    C.DISPLAY_ROLE: set(),
}
# Which right each table needs for a write.
TABLE_RIGHT = {"availability_patterns": "availability", "availability_exceptions": "availability",
               "duties": "duties", "assignments": "assignments", "horses": "horses",
               "horse_unavailable": "horses", "volunteer_needs": "volunteer_needs",
               "change_requests": "change_requests", "export_batches": "exports", "overrides": "overrides",
               "staff_levels": "levels", "availability_requests": "requests",
               "availability_responses": "availability", "reviews": "review", "rule_settings": "rules",
               "confirmations": "confirmations", "shift_offers": "offers", "offer_asks": "volunteer_needs",
               "privacy_settings": "privacy", "check_ins": "check_in"}
# Roles whose own availability needs no approval: a volunteer's is an offer, not working hours.
SELF_APPROVED = {"Volunteer"}
# Roles whose yes is the last word (the owner, Dec 21, 2026: "an immediate approval, does not need to go anywhere"):
# a ready-made fix they pick on Conflicts is published at once, not left as a draft for someone to publish. A
# program manager's stays a draft until they publish it on Assignments. Either way a fix that would break a
# conflict itself waits as a draft, as the Assign form keeps one.
AT_ONCE = {"Leadership"}
# Roles whose yes or no on someone's availability, hours or time off stops at their own programs: a program manager
# decides for the people in My programs (anyone when none are picked), whom the page works out (avail.team) and
# passes as `team`. The store refuses a decision for anyone else (decides_for), so a button somewhere else can't
# skip the page's rule. Leadership decides for anyone (Dec 21, 2026).
BY_PROGRAM = {"Program manager"}
NOT_IN_PROGRAMS = "Not in My programs: their own program manager approves or declines this."
# What the "places" right moves: a booking's room or vehicle, never a person, a time or a volunteer count.
PLACE_KINDS = ("room", "vehicle")
PLACES_ONLY = "Lodge & operations can move a booking to another room or vehicle only."
# Before reviews had a column for what the reviewer saw, it rode after the hit's key in violation_key
# ("<key>|fp=<12 hex>", as rulesettings.split_key reads it). A review in that form, in an older store file or
# written by code from before the column, is split into the two columns as it comes in (_plain_review).
_FP_MARK = "|fp="
_FP_HEX = re.compile(r"[0-9a-f]{12}")


def can(role: str, right: str) -> bool:
    return right in RIGHTS.get(role, set())


def decides_for(role: str, staff_id: str, team=None) -> bool:
    """May this role approve or decline this person's availability, hours or time off? A role with the right to
    approve; a program manager (BY_PROGRAM) only for `team`, the people in My programs (avail.team; None: none
    picked, so anyone)."""
    if not can(role, "approve"):
        return False
    return role not in BY_PROGRAM or team is None or str(staff_id) in {str(s) for s in team}


def _split_old_key(stored) -> tuple[str, str]:
    """(the hit's key, the fingerprint after it) from a review's violation_key in the old form, else (it, "")."""
    text = "" if stored is None or (isinstance(stored, float) and pd.isna(stored)) else str(stored)
    head, mark, tail = text.rpartition(_FP_MARK)
    return (head, tail) if mark and _FP_HEX.fullmatch(tail) else (text, "")


def _plain_review(values: dict) -> dict:
    """A review's values with the hit's key and what the reviewer saw each in its own column: a fingerprint riding
    after the key (_FP_MARK) goes to the fingerprint column, unless that is given already."""
    if "violation_key" not in values:
        return values
    key, fp = _split_old_key(values["violation_key"])
    if not fp:
        return values
    given = values.get("fingerprint")
    blank = given is None or (isinstance(given, float) and pd.isna(given)) or not str(given).strip()
    return {**values, "violation_key": key, "fingerprint": fp if blank else given}


def publishes_at_once(role: str) -> bool:
    """Does what this role puts in place take effect at once (AT_ONCE, and the right to publish)?"""
    return role in AT_ONCE and can(role, "publish")


def can_edit_anything(role: str) -> bool:
    return bool(RIGHTS.get(role))


def can_offer(role: str, kind: str) -> bool:
    """May this role offer an open shift of this kind? Program managers and Leadership any; the volunteer team,
    volunteer spots. A volunteer spot offered by anyone but the volunteer team is an ask for its yes (needs_sign_off)."""
    return kind in OFFER_KINDS and (can(role, "offers") or (kind == "volunteers" and can(role, "volunteer_needs")))


def needs_sign_off(role: str, kind: str) -> bool:
    """Does this role's offer of this kind wait for the volunteer team's yes? A volunteer spot offered by a program
    manager or Leadership (owner answer 1, Dec 22, 2026): it becomes an ask (Store.ask_to_offer), and offer_shift
    refuses it. The volunteer team's own offer is its yes."""
    return kind == "volunteers" and can_offer(role, kind) and not can(role, "sign_off")


def may_withdraw_offer(role: str, kind: str, offered_by_role) -> bool:
    """May this role take back an offer still open? One of a kind it may offer; a volunteer spot only the role that
    offered it or the volunteer team, which owns what has gone out to volunteers."""
    if not can_offer(role, kind):
        return False
    return kind != "volunteers" or can(role, "sign_off") or role == str(offered_by_role or "")


def may_withdraw_ask(role: str, asked_by_role) -> bool:
    """May this role take back an ask still waiting? The role that asked, or the volunteer team."""
    return can(role, "sign_off") or (bool(str(asked_by_role or "")) and role == str(asked_by_role))


def _naive(value) -> pd.Timestamp | None:
    """A time on Utah's clock with no zone (as mountain_now and the schedule's times are), or None."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() in ("", "NaT", "None"):
        return None
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_convert(C.TIMEZONE).tz_localize(None) if ts.tzinfo is not None else ts


def _span_start(text) -> pd.Timestamp | None:
    """The start of a move's "start/end" (an assignment's value or replaces), or None."""
    head = str(text or "").split("/", 1)[0]
    return _naive(head) if "/" in str(text or "") else None


def offers_closed(target: dict | None, offers=None, asks=None) -> bool:
    """Were the offers of this assignment's booking closed as filled since (the people asked were told "Filled", and an
    Undo couldn't open their offers again)? A person put on it (kind "staff"): any offer of the booking closed as
    filled. A lower volunteer count: its volunteer offer, or the ask for one, closed as filled. `offers` and `asks`:
    shift_offers and offer_asks rows (DataFrames or lists of dicts). As ui._undoable reads ctx.filled_offer_events."""
    if not target:
        return False
    kind, eid = str(target.get("kind") or ""), str(target.get("event_id") or "")

    def records(rows) -> list[dict]:
        if rows is None:
            return []
        return rows.to_dict("records") if isinstance(rows, pd.DataFrame) else list(rows)
    if kind == "staff":
        return any(str(o.get("event_id")) == eid and o.get("status") == OFFER_FILLED for o in records(offers))
    if kind == "volunteers_needed":
        try:
            lowered = int(float(str(target.get("value")))) < int(float(str(target.get("replaces"))))
        except (TypeError, ValueError):
            lowered = True
        if not lowered:
            return False
        return (any(str(o.get("event_id")) == eid and o.get("status") == OFFER_FILLED and o.get("kind") == "volunteers"
                    for o in records(offers))
                or any(str(a.get("event_id")) == eid and a.get("state") == ASK_FILLED for a in records(asks)))
    return False


def restore_of(response: dict | None) -> dict:
    """An availability answer's undo_restore as a dict ({} when blank or unreadable): "ended", "replaced", "newer"."""
    text = _text((response or {}).get("undo_restore"))
    if not text or not text.strip():
        return {}
    try:
        found = json.loads(text)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def undo_refusal(line: dict, target: dict | None, role: str, by_key: str = "", *, now=None, events_by_id=None,
                 own_staff_id: str = "", filled: bool = False) -> str:
    """Why this audit line's change can't be undone by this role and person, in plain words, or "" when it can. The
    one test Store.undo applies before it changes anything and changes.may_undo applies before Undo is drawn.

    `line`: the audit row; `target`: the row it is about as the store holds it now (None: gone). `by_key`: the one-way
    tag of the person asking (auth.signin_key; "" with nobody signed in). Another person's change is refused when both
    keys are set; else another role's. `now`: Utah's clock, no zone. `events_by_id`: the schedule's bookings by id
    (each with "start"), so a change to a booking that has started is refused (none given: not checked).
    `own_staff_id`: the person asking (a hand up is only theirs to take down). `filled`: offers_closed for the target."""
    table, action = str(line.get("table_name") or ""), str(line.get("action") or "")
    if action not in UNDOABLE.get(table, ()):
        return NOT_UNDOABLE
    mine, theirs = str(by_key or ""), str(_text(line.get("by_key")) or "")
    if mine and theirs:
        if mine != theirs:
            return ONLY_THEIRS
    elif str(line.get("role") or "") != str(role or ""):
        return ONLY_THEIRS
    right = {"assignments": "assignments", "confirmations": "confirmations", "availability_exceptions": "availability",
             "help_offers": "confirm", "availability_responses": "approve"}.get(table)
    if right is not None and not can(role, right) and not _moves_a_place(table, role, target):
        return NO_RIGHT
    if target is None:
        return NOTHING_LEFT
    made_by = str(line.get("role") or "")
    at = _naive(line.get("at"))
    created = _naive(target.get("created_at"))
    same_time = at is not None and created is not None and abs(at - created) <= UNDO_SLACK
    if table == "assignments":
        if action == "added":  # the row this line added, still as it was made (not dropped)
            gone = (target.get("status") not in (DRAFT, PUBLISHED) or not same_time
                    or str(target.get("created_by_role") or "") != made_by)
        else:  # a publish: still published (undone, it goes back to a draft, or off when it was one click)
            gone = target.get("status") != PUBLISHED
        if gone:
            return NOTHING_LEFT
        if str(target.get("kind") or "") == VOLUNTEER:
            return NOT_UNDOABLE  # a volunteer's own pick-up is theirs to give back
        if filled:
            return OFFERS_CLOSED
    elif table == "confirmations":
        if (target.get("status") or "active") != "active" or str(target.get("by_role") or "") != made_by:
            return NOTHING_LEFT
    elif table == "availability_exceptions":
        if (target.get("status") not in ("approved", "proposed") or str(target.get("proposed_by_role") or "") != made_by
                or not same_time):
            return NOTHING_LEFT
    elif table == "shift_offers":
        if target.get("status") != OFFER_OPEN or str(target.get("offered_by_role") or "") != made_by:
            return NOTHING_LEFT
        if not may_withdraw_offer(role, str(target.get("kind") or ""), target.get("offered_by_role")):
            return NO_RIGHT
    elif table == "help_offers":
        if target.get("status") != HELP_OPEN or (own_staff_id and str(target.get("staff_id")) != str(own_staff_id)):
            return NOTHING_LEFT
    elif table == "offer_asks":
        if target.get("state") not in ASK_OPEN:
            return NOTHING_LEFT
        if not may_withdraw_ask(role, target.get("asked_by_role")):
            return NO_RIGHT
    elif table == "availability_responses":
        # A week a planner entered themselves, or a volunteer's own, was never asked for a yes: nothing to wait again.
        if can(str(target.get("proposed_by_role") or ""), "availability") or str(
                target.get("proposed_by_role") or "") in SELF_APPROVED:
            return NOT_UNDOABLE
        # Decided again, replaced, or a newer answer or yes stands since (restore_of(...)["newer"]).
        if target.get("status") != "approved" or restore_of(target).get("newer"):
            return NOTHING_LEFT
    now = _naive(now)
    if now is not None:
        if table == "availability_exceptions":
            day = _naive(target.get("day"))
            if day is not None and day.date() < now.date():
                return STARTED
        elif events_by_id is not None:
            ev = events_by_id.get(str(target.get("event_id") or ""))
            starts = [_naive(ev.get("start")) if ev is not None else None]
            if table == "assignments" and str(target.get("kind") or "") == "move":
                starts += [_span_start(target.get("value")), _span_start(target.get("replaces"))]
            if any(s is not None and s <= now for s in starts):
                return STARTED
    return ""


def _moves_a_place(table: str, role: str, target: dict | None) -> bool:
    """Is this Lodge & operations (right "places" without "assignments") taking back a move of a room or a vehicle
    (Store.move_place)? The only assignment that role may undo; anything else stays NO_RIGHT."""
    return (table == "assignments" and can(role, "places")
            and (target is None or str(target.get("kind") or "") in PLACE_KINDS))


def undo_rows(rows: list[dict]) -> list[dict]:
    """Of one click's audit lines (newest first), the ones an Undo takes back (Store.batch_lines; changes.may_undo
    reads the same): each row once, a part of Change this booking by its "added" line rather than its "published" one,
    which goes with it; never an Undo's own lines or QUIET_TABLES'."""
    def rid(r):
        try:
            return int(float(r.get("record_id")))
        except (TypeError, ValueError):
            return None
    rows = [r for r in rows if r.get("action") != UNDONE and r.get("table_name") not in QUIET_TABLES]
    added = {rid(r) for r in rows if r.get("table_name") == "assignments" and r.get("action") == "added"}
    out, seen = [], set()
    for r in rows:
        key = (r.get("table_name"), rid(r))
        if key in seen or (r.get("table_name") == "assignments" and r.get("action") == "published"
                           and rid(r) in added):
            continue
        seen.add(key)
        out.append(r)
    return out


def schema_sql() -> str:
    out = []
    for table, (sf_object, cols) in TABLES.items():
        lines = ["  id INTEGER PRIMARY KEY AUTOINCREMENT"]  # an id is never given again (Store._never_reuse_ids)
        lines += [f"  {name} {kind}" for name, kind, _ in cols]
        if table != "audit_log":
            lines.append("  created_at TEXT NOT NULL")
        out.append(f"-- Salesforce: {sf_object}\nCREATE TABLE IF NOT EXISTS {table} (\n" + ",\n".join(lines) + "\n);")
    out.append("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);")
    return "\n".join(out)


def columns(table: str) -> list[str]:
    cols = ["id"] + [c[0] for c in TABLES[table][1]]
    return cols if table == "audit_log" else cols + ["created_at"]


def _as_day(value) -> date:
    """A check-in's day: a date (a datetime's date) or ISO date text; ValueError for anything else."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise ValueError(f"Not a day: {value!r}")


# What an Undo checks before it takes a row back (Store.remove's `expect`): the row with that id is still the one it
# saved, by its booking, kind, value and when it was saved. Ids are never given again (AUTOINCREMENT), but a store file
# from before that, or another worker's, could hold a newer row under an id an Undo still on screen remembers.
UNDO_COLUMNS = ("event_id", "kind", "value", "created_at")
# A table made before ids were kept from being given again: its "id INTEGER PRIMARY KEY" without AUTOINCREMENT.
_REUSED_IDS = re.compile(r"\bid\s+INTEGER\s+PRIMARY\s+KEY\b(?!\s+AUTOINCREMENT)", re.IGNORECASE)


def _text(value) -> str | None:
    return None if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)


def saved_row(row: dict | None) -> dict:
    """What an Undo keeps of the row it may take back (UNDO_COLUMNS, as text), for Store.remove's `expect`."""
    return {k: _text(row.get(k)) for k in UNDO_COLUMNS if k in row} if row else {}


def same_row(row: dict | None, expect: dict | None) -> bool:
    """Is this row (store.get's, or None) still the one an Undo saved (saved_row)? Never for an empty `expect`."""
    return bool(row) and bool(expect) and all(_text(row.get(k)) == _text(v) for k, v in expect.items())


def _now() -> str:
    from .data import mountain_now
    return mountain_now().replace(microsecond=0).isoformat()


class NotAllowed(PermissionError):
    """The role can't make this change (the page also hides the form; this is the backstop)."""


class NothingToUndo(NotAllowed):
    """An Undo found nothing left to take back: the change was changed or taken back since (NOTHING_LEFT)."""


class NotFree(Exception):
    """The person picking up an offered shift isn't free then any more; the message says why in plain words
    ("you're on Morning lesson then (9:00 AM–12:00 PM)"). Nothing is written and the offer stays open."""


def _one_click(method):
    """A store call that writes several audit lines writes them as one batch (Store.batch): one click, one change."""
    import functools

    @functools.wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.batch():
            return method(self, *args, **kwargs)
    return wrapped


@dataclass
class Store:
    conn: sqlite3.Connection
    mode: str
    path: Path | None = None
    # The store as an admin writes to it (ui.AdminStore sets this True): each audit line it writes says so in the
    # log's own column, by_admin. Read from the class, never an instance: an admin's store shares the store's own
    # attributes (ui.admin_store), so one set on an instance would mark everyone's changes.
    BY_ADMIN = False
    # The one-way tag of the signed-in person writing through this face of the store (as_person; auth.signin_key),
    # which each audit line keeps in by_key. Read from the class, as BY_ADMIN is: a face shares the store's own
    # attributes, so one set on an instance would mark everyone's changes. "" with nobody signed in.
    BY_KEY = ""

    def __post_init__(self) -> None:
        self._lock = threading.RLock()
        self._batches = threading.local()  # this thread's open batch (batch()): its id and how deep
        # ((version, rows changed), fingerprint) as last worked out
        self._fingerprint: tuple[tuple[int, int], str] | None = None

    # -- opening ---------------------------------------------------------------
    @classmethod
    def open(cls, mode: str, folder: Path | None = None, seed: Path | None = None) -> "Store":
        """Real: the file in data/raw (created on first use). Sample: in memory, from the seed file."""
        if mode == "real":
            folder = Path(folder or C.RAW_DIR)
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / DB_FILE
            conn = sqlite3.connect(path, check_same_thread=False)
            store = cls(conn, mode, path)
            store._create()
            return store
        store = cls(sqlite3.connect(":memory:", check_same_thread=False), mode)
        store._create()
        from . import sampleshift  # the committed seed, or the one built for the sample moved to follow today
        seed = seed or sampleshift.seed_file()
        if seed.exists():
            store.load_seed(json.loads(seed.read_text(encoding="utf-8")))
        return store

    def _create(self) -> None:
        with self._lock:
            self.conn.executescript(schema_sql())
            self._add_new_columns()
            self._never_reuse_ids()
            self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('version', '0')")
            if self._move_fingerprints():
                self._bump()
            self._prune_check_ins()  # a store left untouched for weeks still forgets them
            self.conn.commit()

    def _add_new_columns(self) -> None:
        """A store made by an older Roundup gets the columns added since (never removes or renames one). Another
        worker opening the same file may add one between the look and the change: it is there, so that's no error."""
        for table, (_, cols) in TABLES.items():
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for name, kind, _ in cols:
                if name not in have:
                    # SQLite can't add a NOT NULL column without a default; the app always fills it.
                    kind = kind.replace(" NOT NULL", "") if "DEFAULT" not in kind else kind
                    try:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                    except sqlite3.OperationalError as e:
                        if "duplicate column" not in str(e).lower():
                            raise

    def _reused_id_tables(self) -> list[tuple[str, str]]:
        """(name, CREATE statement) of each of Roundup's tables made before ids were never given again."""
        return [(name, sql) for name, sql in
                self.conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall()
                if name in TABLES and sql and _REUSED_IDS.search(sql)]

    def _never_reuse_ids(self) -> int:
        """A store file made before AUTOINCREMENT: each such table is made again with it, every row and column kept
        (its own CREATE statement, which holds the columns added since, with AUTOINCREMENT added), so an id a row was
        removed from is never given to a new row. One write for all of them: a failure leaves the file as it was. A
        second worker opening the file at the same time waits for it and then finds nothing left to do; one that
        can't get the file in time leaves it to the next opening (an Undo checks its row anyway, saved_row).
        Returns how many tables were made again."""
        if not self._reused_id_tables():
            return 0
        if self.conn.in_transaction:
            self.conn.commit()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:  # another worker holds the file: the next opening does it
            if "locked" not in str(e).lower():
                raise
            return 0
        done = 0
        try:
            for name, sql in self._reused_id_tables():  # again, inside the write
                cols = ", ".join(r[1] for r in self.conn.execute(f"PRAGMA table_info({name})"))
                old = f"{name}__ids_before"
                self.conn.execute(f"ALTER TABLE {name} RENAME TO {old}")
                self.conn.execute(_REUSED_IDS.sub(lambda m: f"{m.group(0)} AUTOINCREMENT", sql, count=1))
                self.conn.execute(f"INSERT INTO {name} ({cols}) SELECT {cols} FROM {old}")
                self.conn.execute(f"DROP TABLE {old}")
                done += 1
            self.conn.commit()
        except sqlite3.OperationalError as e:
            self.conn.rollback()  # nothing changed
            if "locked" not in str(e).lower():
                raise
            return 0  # another worker held the file too long: the next opening tries again
        except BaseException:
            self.conn.rollback()
            raise
        return done

    def _move_fingerprints(self) -> int:
        """Reviews saved before the column for what the reviewer saw (it rode after the key, _FP_MARK) are put in
        today's form, so an older store file reads as a new one does. Returns how many moved. The caller holds the
        lock and commits; it runs inside the opening's write (after the meta row), so a second worker opening the
        file at the same time waits its turn and finds nothing left to move."""
        moved = 0
        for row_id, stored, given in self.conn.execute(
                "SELECT id, violation_key, fingerprint FROM reviews WHERE violation_key LIKE ?",
                (f"%{_FP_MARK}%",)).fetchall():
            new = _plain_review({"violation_key": stored, "fingerprint": given})
            if new["violation_key"] != stored:
                self.conn.execute("UPDATE reviews SET violation_key = ?, fingerprint = ? WHERE id = ?",
                                  (new["violation_key"], new["fingerprint"], row_id))
                moved += 1
        return moved

    def load_seed(self, seed: dict) -> None:
        """Rows straight in (no audit, no rights check): the sample's starting point."""
        with self._lock:
            for table, rows in seed.items():
                if table not in TABLES:
                    continue
                for row in rows:
                    row = {k: v for k, v in row.items() if k in columns(table) and k != "id"}
                    row = _plain_review(row) if table == "reviews" else row
                    row.setdefault("created_at", _now()) if table != "audit_log" else None
                    keys = ", ".join(row)
                    self.conn.execute(f"INSERT INTO {table} ({keys}) VALUES ({', '.join('?' * len(row))})",
                                      list(row.values()))
            self.conn.commit()
            self._fingerprint = None  # rows went in without a version bump

    # -- reading ---------------------------------------------------------------
    def rows(self, table: str, **where) -> pd.DataFrame:
        sql = f"SELECT * FROM {table}"
        args: list = []
        if where:
            sql += " WHERE " + " AND ".join(f"{k} = ?" for k in where)
            args = list(where.values())
        with self._lock:
            df = pd.read_sql_query(sql + " ORDER BY id", self.conn, params=args)
        return df if not df.empty else pd.DataFrame(columns=columns(table))

    def get(self, table: str, row_id: int) -> dict | None:
        df = self.rows(table, id=int(row_id))
        return df.iloc[0].to_dict() if not df.empty else None

    def version(self) -> int:
        with self._lock:
            return int(self.conn.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0])

    def last_change(self) -> str:
        """When anything was last written here (the audit log's newest line, Utah time, ISO), or "". The TV
        board says it ("Last change in Roundup 6:10 PM"), so a change made in Roundup is seen to land. Lines
        dated after now are left out: the sample's seed plants some in the coming days (moved with the sample
        to follow today), and those must never hide a change made today. So are lines about QUIET_TABLES: a
        check-in at the front desk is no change to the schedule, and the TV board must not move on one (owner
        answer 2, Dec 23, 2026)."""
        quiet = ", ".join("?" * len(QUIET_TABLES))
        with self._lock:
            row = self.conn.execute(f"SELECT MAX(at) FROM audit_log WHERE at <= ? AND table_name NOT IN ({quiet})",
                                    (_now(), *QUIET_TABLES)).fetchone()
        return str(row[0]) if row and row[0] else ""

    def fingerprint(self) -> str:
        """Changes whenever anything the schedule reads changes (for caching the merged schedule).

        Of the shift answers only the ones that aren't a plain "confirmed" count: a confirmation changes
        nothing in the schedule (so it doesn't redo every check), a "can't make it" takes the person off.
        Check-ins are left out altogether: a check-in changes nothing in the schedule, so it never redoes the merge
        or the rules.

        Worked out again only after a write: every write moves version() on (and this connection's count of
        changed rows, so even a write that skipped the version counts), so a page view that changed nothing
        reads two numbers instead of every table."""
        with self._lock:
            version = (self.version(), self.conn.total_changes)
            if self._fingerprint is not None and self._fingerprint[0] == version:
                return self._fingerprint[1]
            h = hashlib.sha256()
            for table in ("assignments", "duties", "availability_patterns", "availability_exceptions",
                          "horse_unavailable", "horses", "change_requests", "overrides", "staff_levels",
                          "availability_requests", "availability_responses", "reviews", "rule_settings",
                          "shift_offers", "offer_asks", "privacy_settings"):
                h.update(self.rows(table).to_csv(index=False).encode())
            answers = self.rows("confirmations")
            h.update(answers[answers["state"] != CONFIRMED].to_csv(index=False).encode())
            self._fingerprint = (version, h.hexdigest()[:16])
            return self._fingerprint[1]

    @contextlib.contextmanager
    def reading(self):
        """Several reads as one picture: the lock every write takes is held for the whole block, so no write
        lands between them (ui.load_planned reads the plans and their fingerprint in one). The reads are also one
        SQLite read transaction, so a write from another process on the same file (a second worker) waits for the
        block too. Keep the block to reads of this store: every writer waits for it, and loading the schedule
        inside it would hold them all."""
        with self._lock:
            own = not self.conn.in_transaction  # inside a write of this thread's, its transaction is the picture
            if own:
                self.conn.execute("BEGIN")
            try:
                yield self
            finally:
                if own and self.conn.in_transaction:
                    self.conn.commit()  # reads only: this ends the read transaction

    # -- who made a change, and which click (audit_log.by_key, audit_log.batch) ----
    def as_person(self, key: str) -> "Store":
        """This store as one signed-in person writes to it: the same store, not a copy (it shares the store's own
        attributes, as ui.admin_store's face does), whose audit lines keep `key` in by_key (auth.signin_key: a one-way
        tag, never a name, an address or a staff id). Its class is made once per key and kind of store (BY_KEY a class
        attribute, read from the class). It composes with an admin's face: ui.admin_store(db).as_person(key) keeps both
        (it subclasses the admin's class). With key "" it is this store itself."""
        key = str(key or "").strip()
        if not key or type(self).BY_KEY == key:
            return self
        face = _person_class(type(self), key).__new__(_person_class(type(self), key))
        face.__dict__ = self.__dict__  # shared, not copied: one store, whatever state it keeps
        return face

    def _batch_state(self):
        state = self.__dict__.get("_batches")
        if state is None:  # a store made without __post_init__ (a face of one made before batches)
            state = self.__dict__.setdefault("_batches", threading.local())
        return state

    @contextlib.contextmanager
    def batch(self):
        """One click's writes as one change: every audit line written inside the block (by this thread) gets one batch
        id (uuid4().hex[:12]), which the block yields. A batch inside a batch uses the outer one's id. A write outside
        any batch gets an id of its own. Store.undo_batch takes back every line of one."""
        state = self._batch_state()
        if not getattr(state, "depth", 0):
            import uuid
            state.id = uuid.uuid4().hex[:12]
        state.depth = getattr(state, "depth", 0) + 1
        try:
            yield state.id
        finally:
            state.depth -= 1
            if not state.depth:
                state.id = None

    @contextlib.contextmanager
    def _own_batch(self):
        """A batch of its own even inside another (an Undo is its own change): the outer one resumes after it."""
        state = self._batch_state()
        held = (getattr(state, "id", None), getattr(state, "depth", 0))
        state.id, state.depth = None, 0
        try:
            with self.batch() as bid:
                yield bid
        finally:
            state.id, state.depth = held

    # -- writing (every write checks the role and lands in the audit log) -------
    def _bump(self) -> None:
        # Not on a check-in (check_in, prune_check_ins): version() is the cache key of Conflicts' ways to fix it,
        # Change this booking, the Assign pop-up and ui.fresh, and nothing cached reads check_ins.
        self.conn.execute("UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'version'")

    def _audit(self, role: str, action: str, table: str, record_id: int | None, summary: str,
               by_admin: bool | None = None, by_key: str | None = None, about: str | None = None) -> None:
        """One audit line. by_admin None: the class's BY_ADMIN (an admin's store marks its lines); False for Roundup's
        own housekeeping (_prune_check_ins), which no admin made even when an admin's write set it off. by_key None:
        the class's BY_KEY (a person's face, as_person); "" for nobody's. The line's batch is the open one (batch()),
        else one of its own. about None: the booking the row names now (_about); a caller that has removed the row
        passes it, read before."""
        admin = type(self).BY_ADMIN if by_admin is None else by_admin
        key = type(self).BY_KEY if by_key is None else str(by_key or "")
        bid = getattr(self._batch_state(), "id", None)
        if not bid:
            import uuid
            bid = uuid.uuid4().hex[:12]
        eid = self._about(table, record_id) if about is None else str(about or "")
        self.conn.execute("INSERT INTO audit_log (at, role, action, table_name, record_id, summary, by_admin, by_key, "
                          "batch, event_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (_now(), role, action, table, record_id, summary, int(bool(admin)), key, bid, eid))

    def _about(self, table: str, record_id) -> str:
        """The booking a row is about ("duty-<id>" for a duty; its event_id for a table that names one), or ""."""
        if record_id is None or table not in TABLES:
            return ""
        try:
            rid = int(record_id)
        except (TypeError, ValueError):
            return ""
        if table == "duties":
            return f"duty-{rid}"
        if "event_id" not in columns(table) or table == "audit_log":
            return ""
        found = self.conn.execute(f"SELECT event_id FROM {table} WHERE id = ?", (rid,)).fetchone()
        return str(found[0]) if found and found[0] is not None else ""

    def _check(self, role: str, table: str) -> None:
        right = TABLE_RIGHT.get(table)
        if right is None or not can(role, right):
            raise NotAllowed(f"{role} can't change {table.replace('_', ' ')}")

    def add(self, table: str, role: str, summary: str, check: bool = True, **values) -> int:
        if check:
            self._check(role, table)
        if table == "reviews":
            values = _plain_review(values)
        values = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in values.items()}
        values["created_at"] = _now()
        keys = ", ".join(values)
        with self._lock:
            cur = self.conn.execute(f"INSERT INTO {table} ({keys}) VALUES ({', '.join('?' * len(values))})",
                                    list(values.values()))
            new_id = int(cur.lastrowid)
            self._audit(role, "added", table, new_id, summary)
            self._bump()
            self.conn.commit()
        return new_id

    def update(self, table: str, row_id: int, role: str, summary: str, action: str = "changed",
               check: bool = True, **values) -> None:
        if check:
            self._check(role, table)
        if table == "reviews":
            values = _plain_review(values)
        values = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in values.items()}
        with self._lock:
            self.conn.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
                              [*values.values(), int(row_id)])
            self._audit(role, action, table, int(row_id), summary)
            self._bump()
            self.conn.commit()

    @_one_click
    def change_booking(self, role: str, rows: list[dict], summary: str, publish: bool = False) -> list[int]:
        """Several changes to one booking saved as one (Change this booking, views/edit.py): assignments of the
        Assign form's kinds and CHANGE_KINDS, each in the audit log, all as drafts or all published, in one
        transaction, so a refusal leaves nothing half saved. Needs the right "assignments" (and "volunteer_needs"
        for a volunteer count, "publish" to publish). Returns the new rows' ids."""
        self._check(role, "assignments")
        if any(r.get("kind") == "volunteers_needed" for r in rows) and not can(role, "volunteer_needs"):
            raise NotAllowed(f"{role} can't change how many volunteers a booking needs")
        if publish and not can(role, "publish"):
            raise NotAllowed(f"{role} can't publish")
        for r in rows:
            if r.get("kind") not in (*ASSIGN_KINDS, *CHANGE_KINDS):
                raise ValueError(f"kind must be one of {(*ASSIGN_KINDS, *CHANGE_KINDS)}")
        ids: list[int] = []
        with self._lock:
            try:
                for r in rows:
                    values = {"event_id": str(r["event_id"]), "kind": r["kind"], "value": str(r["value"]),
                              "replaces": str(r.get("replaces") or ""), "status": DRAFT, "created_by_role": role,
                              "created_at": _now()}
                    cur = self.conn.execute(f"INSERT INTO assignments ({', '.join(values)}) VALUES "
                                            f"({', '.join('?' * len(values))})", list(values.values()))
                    new_id = int(cur.lastrowid)
                    ids.append(new_id)
                    self._audit(role, "added", "assignments", new_id, f"Draft: {summary}")
                    if publish:
                        self.conn.execute("UPDATE assignments SET status = ? WHERE id = ?", (PUBLISHED, new_id))
                        self._audit(role, "published", "assignments", new_id, f"Published: {summary}")
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return ids

    @_one_click
    def move_place(self, role: str, event_id: str, kind: str, value: str, replaces: str = "", *,
                   summary: str = "") -> int:
        """Move a booking to another room or vehicle (`kind` "room" or "vehicle" only, else NotAllowed): one assignments
        row with `replaces` and one audit line ("Moved Ski transport, Thu 9:00 AM from Bus 05 to Van 03": `summary` is
        what follows "Moved"), in one transaction. Needs the right "places" (Lodge & operations) or "assignments".
        Published at once for a "places" role and for one whose yes is final (publishes_at_once); a program manager's
        stays a draft until it is published on Assignments, as every one of its assignments does. Never a person, a
        time or a volunteer count. Returns the new row's id; Undo is remove(..., expect=saved_row(...))."""
        if kind not in PLACE_KINDS:
            raise NotAllowed(PLACES_ONLY)
        if not (can(role, "places") or can(role, "assignments")):
            raise NotAllowed(f"{role} can't move a booking to another room or vehicle")
        published = (can(role, "places") and not can(role, "assignments")) or publishes_at_once(role)
        values = {"event_id": str(event_id), "kind": kind, "value": str(value), "replaces": str(replaces or ""),
                  "status": PUBLISHED if published else DRAFT, "created_by_role": role, "created_at": _now()}
        words = summary or f"{event_id} to {value}"
        with self._lock:
            try:
                cur = self.conn.execute(f"INSERT INTO assignments ({', '.join(values)}) VALUES "
                                        f"({', '.join('?' * len(values))})", list(values.values()))
                new_id = int(cur.lastrowid)
                self._audit(role, "published" if published else "added", "assignments", new_id,
                            f"Moved {words}" if published else f"Draft: moved {words}")
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return new_id

    def remove(self, table: str, row_id: int, role: str, summary: str, check: bool = True,
               expect: dict | None = None) -> bool:
        """Remove a row (in the audit log). `expect` (saved_row: an Undo's): only while the row with this id is still
        the one it saved, checked in the same statement that removes it; otherwise nothing is removed or logged.
        Returns whether a row was removed. A role with "places" and not "assignments" (Lodge & operations) may remove
        only an assignment that moves a room or a vehicle (PLACE_KINDS): the Undo of its own move_place."""
        if check:
            if table == "assignments" and not can(role, "assignments") and can(role, "places"):
                row = self.get(table, int(row_id))
                if row is not None and str(row.get("kind")) not in PLACE_KINDS:
                    raise NotAllowed(PLACES_ONLY)
            else:
                self._check(role, table)
        sql, args = f"DELETE FROM {table} WHERE id = ?", [int(row_id)]
        for k, v in (expect or {}).items():
            if k not in columns(table):
                raise ValueError(f"{table} has no column {k}")
            sql += f" AND CAST({k} AS TEXT) IS ?"
            args.append(_text(v))
        with self._lock:
            about = self._about(table, row_id)  # read before the row goes
            gone = self.conn.execute(sql, args).rowcount
            if expect is not None and not gone:
                self.conn.rollback()
                return False
            self._audit(role, "removed", table, int(row_id), summary, about=about)
            self._bump()
            self.conn.commit()
        return bool(gone)

    # -- Undo: any change this store recorded, taken back by the one who made it ------
    def _audit_line(self, audit_id: int) -> dict | None:
        cur = self.conn.execute("SELECT * FROM audit_log WHERE id = ?", (int(audit_id),))
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row)) if row else None

    def _target(self, line: dict) -> dict | None:
        """The row an audit line is about, as the store holds it now (None: gone, or a line about no row)."""
        table = str(line.get("table_name") or "")
        if table not in UNDOABLE or _text(line.get("record_id")) is None:
            return None
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE id = ?", (int(float(line["record_id"])),))
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row)) if row else None

    def _closed(self, target: dict | None) -> bool:
        """offers_closed for the target, read from this store."""
        if not target or not target.get("event_id"):
            return False
        eid = str(target["event_id"])
        offers = [{"event_id": e, "kind": k, "status": s} for e, k, s in self.conn.execute(
            "SELECT event_id, kind, status FROM shift_offers WHERE event_id = ?", (eid,)).fetchall()]
        asks = [{"event_id": e, "state": s} for e, s in self.conn.execute(
            "SELECT event_id, state FROM offer_asks WHERE event_id = ?", (eid,)).fetchall()]
        return offers_closed(target, offers, asks)

    def _refusal(self, role: str, line: dict, me: str, now, events_by_id, own_staff_id: str) -> str:
        target = self._target(line)
        return undo_refusal(line, target, role, me, now=now, events_by_id=events_by_id, own_staff_id=own_staff_id,
                            filled=self._closed(target))

    def _undo_one(self, role: str, line: dict, me: str, now, events_by_id, own_staff_id: str, words: str,
                  team=None) -> str:
        """Take back what one audit line recorded (the caller holds the lock, a batch of its own, and commits): the
        change's own inverse, then one audit line ("undone") by the same person. Raises NotAllowed (NothingToUndo when
        there's nothing left) before anything is written. `team` as for decide: a program manager takes back a yes on
        someone's availability only for the people in My programs (decides_for)."""
        why = self._refusal(role, line, me, now, events_by_id, own_staff_id)
        if why:
            raise (NothingToUndo if why == NOTHING_LEFT else NotAllowed)(why)
        table, action = str(line["table_name"]), str(line["action"])
        rid, target = int(float(line["record_id"])), self._target(line)
        if table == "availability_responses" and not decides_for(role, target.get("staff_id"), team):
            raise NotAllowed(NOT_IN_PROGRAMS)
        said = str(line.get("summary") or "").strip()
        for head in ("Draft: ", "Published: "):
            said = said.removeprefix(head)
        said = words or f"Undone: {said or table.replace('_', ' ')}"
        if table == "assignments":
            at, made = _naive(line.get("at")), _naive(target.get("created_at"))
            one_click = action == "added" or (
                at is not None and made is not None and timedelta(0) <= at - made <= ONE_CLICK
                and str(target.get("created_by_role") or "") == str(line.get("role") or ""))
            if one_click:  # the row it added (Assign and publish: the publish took it with it)
                sql, args = "DELETE FROM assignments WHERE id = ?", [rid]
                for k, v in saved_row(target).items():
                    sql += f" AND CAST({k} AS TEXT) IS ?"
                    args.append(_text(v))
                gone = self.conn.execute(sql, args).rowcount
            else:  # a draft published later: a draft again
                gone = self.conn.execute("UPDATE assignments SET status = ? WHERE id = ? AND status = ?",
                                         (DRAFT, rid, PUBLISHED)).rowcount
                said = words or f"Back to a draft: {said.removeprefix('Undone: ')}"
        elif table == "confirmations":  # the answer comes off; the one it replaced stands again
            gone = self.conn.execute("DELETE FROM confirmations WHERE id = ? AND COALESCE(status, 'active') = 'active'",
                                     (rid,)).rowcount
            ev, sid = str(target["event_id"]), str(target["staff_id"])
            before = self.conn.execute("SELECT id FROM confirmations WHERE event_id = ? AND staff_id = ? AND status = "
                                       "'replaced' AND id < ? ORDER BY id DESC LIMIT 1", (ev, sid, rid)).fetchone()
            if gone and before is not None and self.conn.execute(
                    "SELECT 1 FROM confirmations WHERE event_id = ? AND staff_id = ? AND COALESCE(status, 'active') = "
                    "'active'", (ev, sid)).fetchone() is None:
                self.conn.execute("UPDATE confirmations SET status = 'active' WHERE id = ?", (int(before[0]),))
        elif table == "availability_exceptions":
            gone = self.conn.execute("DELETE FROM availability_exceptions WHERE id = ? AND created_at IS ?",
                                     (rid, _text(target.get("created_at")))).rowcount
        elif table == "shift_offers":  # the people this click asked who haven't answered
            gone = self.conn.execute(
                "UPDATE shift_offers SET status = ? WHERE batch = ? AND status = ? AND created_at IS ? AND "
                "COALESCE(offered_by_role, '') = ?", (OFFER_WITHDRAWN, str(target["batch"]), OFFER_OPEN,
                                                      _text(target.get("created_at")),
                                                      str(target.get("offered_by_role") or ""))).rowcount
        elif table == "help_offers":
            gone = self.conn.execute("UPDATE help_offers SET status = ? WHERE id = ? AND status = ?",
                                     (HELP_WITHDRAWN, rid, HELP_OPEN)).rowcount
        elif table == "availability_responses":  # waiting for approval again, and the hours its yes ended stand again
            gone = self._unapprove(rid, target)
            plain = str(line.get("summary") or "").strip().removeprefix("Approved: ")
            said = words or f"Waiting for approval again: {plain or 'an availability answer'}"
        else:  # offer_asks
            gone = self.conn.execute(f"UPDATE offer_asks SET state = ?, decided_by_role = ?, day = NULL WHERE id = ? "
                                     f"AND state IN ({', '.join('?' * len(ASK_OPEN))})",
                                     (ASK_WITHDRAWN, role, rid, *ASK_OPEN)).rowcount
        if not gone:
            raise NothingToUndo(NOTHING_LEFT)
        self._audit(role, UNDONE, table, rid, said, by_key=me, about=str(target.get("event_id") or ""))
        return said

    def _unapprove(self, rid: int, target: dict) -> int:
        """The inverse of an approved availability answer (the caller holds the lock and commits): the answer and its
        week's rows wait for approval again, and the hours its yes ended or replaced (undo_restore) stand again, each
        only while it is still as that yes left it. Returns 1 when the answer was still approved, else 0."""
        restore = restore_of(target)
        gone = self.conn.execute("UPDATE availability_responses SET status = 'proposed', undo_restore = NULL "
                                 "WHERE id = ? AND status = 'approved'", (rid,)).rowcount
        if not gone:
            return 0
        sub = str(target.get("submission_id") or "")
        for table in ("availability_patterns", "availability_exceptions"):
            self.conn.execute(f"UPDATE {table} SET status = 'proposed' WHERE submission_id = ? AND status = 'approved'",
                              (sub,))
        for found in restore.get("ended") or []:
            pid, before, ended = (list(found) + [None, None, None])[:3]
            self.conn.execute("UPDATE availability_patterns SET effective_to = ? WHERE id = ? AND status = 'approved' "
                              "AND effective_to IS ?", (before, int(pid), ended))
        for pid in restore.get("replaced") or []:
            self.conn.execute("UPDATE availability_patterns SET status = 'approved' WHERE id = ? AND status = 'replaced'",
                              (int(pid),))
        return 1

    def _mark_newer(self, where: str, args: tuple) -> None:
        """Approved answers a newer answer or yes stands over (`where` on availability_responses, ANDed with
        status = 'approved'): their Undo is refused from now on (undo_refusal, restore_of(...)["newer"]), since
        putting their week back would undo what came after. The caller holds the lock and commits."""
        for row_id, text in self.conn.execute(
                f"SELECT id, undo_restore FROM availability_responses WHERE status = 'approved' AND ({where})",
                args).fetchall():
            self.conn.execute("UPDATE availability_responses SET undo_restore = ? WHERE id = ?",
                              (json.dumps({**restore_of({"undo_restore": text}), "newer": True}), int(row_id)))

    def _mark_owners_newer(self, pattern_ids: list[int]) -> None:
        """The approved answers whose weeks these patterns came with: a later yes ended or replaced them."""
        if not pattern_ids:
            return
        marks = ", ".join("?" * len(pattern_ids))
        self._mark_newer(f"submission_id IN (SELECT submission_id FROM availability_patterns WHERE id IN ({marks}) "
                         "AND COALESCE(submission_id, '') != '')", tuple(int(p) for p in pattern_ids))

    def _undo_write(self, work: Callable[[], str]) -> str:
        with self._lock:
            try:
                with self._own_batch():
                    said = work()
                    self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return said

    def undo(self, role: str, audit_id: int, *, by_key: str = "", now=None, events_by_id=None,
             own_staff_id: str = "", words: str = "", team=None) -> str:
        """Take back what one audit line recorded, by the one who made it, and return what it did in words ("Undone:
        …", or `words`). Per kind, the change's own inverse: an assignment (or one part of Change this booking) comes
        off, only as it was saved, and a draft published later goes back to a draft; a "can't make it" (or "I'll be
        there") said for someone comes off, so they're back on and their answer before it stands; time off a planner
        added is removed; an offer is withdrawn for the people that click asked who haven't answered; a hand up comes
        down; an ask to the volunteer team is withdrawn; an availability answer approved on Team availability waits for
        approval again, and the hours its yes ended or replaced stand again (a program manager's only for the people in
        My programs, `team`, as for decide).

        Refused with NotAllowed in plain words, nothing written (undo_refusal): another person's change when both keys
        are set (ONLY_THEIRS; with nobody signed in, another role's), a booking that has started (STARTED, by `now` and
        `events_by_id`), a role without the right, a kind with no undo here; NothingToUndo when it was changed or taken
        back since. `by_key`: the person asking (else this face's BY_KEY). The undo is in the audit log itself, in a
        batch of its own, by the same key. One transaction."""
        me = str(by_key or "") or type(self).BY_KEY
        now = _naive(now) if now is not None else _naive(_now())

        def work() -> str:
            line = self._audit_line(audit_id)
            if line is None:
                raise NothingToUndo(NOTHING_LEFT)
            return self._undo_one(role, line, me, now, events_by_id, own_staff_id, words, team)
        return self._undo_write(work)

    def batch_lines(self, batch: str) -> list[dict]:
        """The audit lines one click wrote that an Undo would take back, newest first: each row once (a part of Change
        this booking's "added" line rather than its "published" one, which goes with it), never an Undo's own lines or
        QUIET_TABLES'."""
        with self._lock:
            cur = self.conn.execute("SELECT * FROM audit_log WHERE batch = ? ORDER BY id DESC", (str(batch),))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return undo_rows(rows)

    def undo_batch(self, role: str, batch: str, *, by_key: str = "", now=None, events_by_id=None,
                   own_staff_id: str = "", words: str = "", each: dict | None = None, team=None) -> str:
        """Take back every change one click made (its batch, batch_lines), newest first, in one transaction: all of it
        or none. A part already taken back on its own is passed over; any other refusal (undo_refusal) refuses the
        lot, nothing written. Returns what it did in words (`words`, the whole click's, else the one change's or
        "Undone: N changes"). Each line it writes in the log says what was undone on its own row (`each`: words by the
        audit line's id; else "Undone: " and that line's own words), never one row's words for all of them: a
        booking's History names only what changed on it. `team` as for undo (an approved availability answer)."""
        me = str(by_key or "") or type(self).BY_KEY
        now = _naive(now) if now is not None else _naive(_now())
        each = {int(k): str(v) for k, v in (each or {}).items() if v}

        def work() -> str:
            todo = []
            for line in self.batch_lines(batch):
                why = self._refusal(role, line, me, now, events_by_id, own_staff_id)
                if why == NOTHING_LEFT:
                    continue
                if why:
                    raise NotAllowed(why)
                todo.append(line)
            if not todo:
                raise NothingToUndo(NOTHING_LEFT)
            said = [self._undo_one(role, line, me, now, events_by_id, own_staff_id, each.get(int(line["id"]), ""),
                                   team) for line in todo]
            return words or (said[0] if len(set(said)) == 1 else f"Undone: {len(said)} changes")
        return self._undo_write(work)

    # -- the few things with rules of their own --------------------------------
    @_one_click
    def propose_availability(self, role: str, own_staff_id: str, staff_id: str, summary: str, table: str,
                             team=None, **values) -> int:
        """A staff member proposes their own availability (a manager approves); a manager's change is
        approved at once. So is a volunteer's own (SELF_APPROVED, as with the weeks they send): nobody is ever
        asked to approve it, so it would otherwise never count.

        `team` as for decide: a program manager's change approved at once is only for the people in My programs; for
        anyone else it is refused (NOT_IN_PROGRAMS) before anything is written. One saved as "proposed" waits for
        Leadership or that person's own program manager."""
        status = values.pop("status", "approved")
        if can(role, "availability"):
            if status == "approved" and not decides_for(role, staff_id, team):
                raise NotAllowed(NOT_IN_PROGRAMS)
            return self.add(table, role, summary, staff_id=staff_id, status=status, proposed_by_role=role, **values)
        if can(role, "own_availability") and staff_id == own_staff_id:
            row_id = self.add(table, role, summary, check=False, staff_id=staff_id, status="proposed",
                              proposed_by_role=role, **values)
            if role in SELF_APPROVED:
                self.decide(table, row_id, role, True, summary, check=False)
            return row_id
        raise NotAllowed(f"{role} can only propose their own availability")

    def decide(self, table: str, row_id: int, role: str, approve: bool, summary: str, check: bool = True,
               team=None) -> None:
        """Approve or decline a proposal. An approved weekly pattern takes over the person's hours for
        that weekday from its start date: an earlier pattern ends the day before; one starting the
        same day or later is replaced. check=False: a volunteer's own, which needs nobody's yes.

        `team`: the people in a program manager's programs (avail.team, as To approve lists them; None: none
        picked, so anyone). One outside them is refused (decides_for) and nothing is written."""
        if check and not can(role, "approve"):
            raise NotAllowed(f"{role} can't approve availability")
        row = self.get(table, row_id)
        if row is None:
            return
        if check and not decides_for(role, row["staff_id"], team):
            raise NotAllowed(NOT_IN_PROGRAMS)
        if approve and table == "availability_patterns":
            start = date.fromisoformat(str(row["effective_from"])[:10])
            day_before = date.fromordinal(start.toordinal() - 1).isoformat()
            with self._lock:
                same = ("staff_id = ? AND weekday = ? AND status = 'approved' AND id != ?",
                        (row["staff_id"], int(row["weekday"]), int(row_id)))
                # The answers those hours came with can't be undone any more: this yes stands over them.
                self._mark_owners_newer([int(r[0]) for r in self.conn.execute(
                    f"SELECT id FROM availability_patterns WHERE {same[0]} AND (effective_from >= ? OR effective_to "
                    "IS NULL OR effective_to = '' OR effective_to >= ?)", (*same[1], start.isoformat(),
                                                                        start.isoformat())).fetchall()])
                self.conn.execute(
                    f"UPDATE availability_patterns SET effective_to = ? WHERE {same[0]} AND effective_from < ? "
                    "AND (effective_to IS NULL OR effective_to = '' OR effective_to >= ?)",
                    (day_before, *same[1], start.isoformat(), start.isoformat()))
                self.conn.execute(
                    f"UPDATE availability_patterns SET status = 'replaced' WHERE {same[0]} AND effective_from >= ?",
                    (*same[1], start.isoformat()))
        self.update(table, row_id, role, summary, action="approved" if approve else "declined", check=False,
                    status="approved" if approve else "declined")

    @_one_click
    def submit_availability(self, role: str, own_staff_id: str, staff_id: str, *, spans: list[tuple[int, str, str]],
                            off_days: list[date], effective_from: date, effective_to: date | None = None,
                            request_id: int | None = None, kind: str = "week", summary: str = "", team=None) -> int:
        """One person's availability sent at once: their whole week from `effective_from` (to `effective_to`
        when it's for a set period), and the days in it they can't make. Returns the response row's id.

        A manager's entry, and a volunteer's own, take effect at once; a staff member's own waits for a
        program manager (decide_submission), in place of one of theirs still waiting for the same request (or the
        same regular week), which is marked replaced. kind "no_change" just confirms what's on file. `team` as for
        decide: a program manager's entry is only for the people in My programs (NOT_IN_PROGRAMS, nothing written)."""
        own = staff_id == own_staff_id and can(role, "own_availability")
        if not (can(role, "availability") or own):
            raise NotAllowed(f"{role} can only send their own availability")
        at_once = can(role, "availability") or role in SELF_APPROVED or kind == "no_change"
        if can(role, "availability") and not decides_for(role, staff_id, team):
            raise NotAllowed(NOT_IN_PROGRAMS)
        if not at_once:
            self._replace_waiting(role, staff_id, request_id, effective_from)
        import uuid
        sub = uuid.uuid4().hex[:12]
        values = dict(submission_id=sub, staff_id=staff_id, request_id=request_id, kind=kind,
                      effective_from=effective_from, effective_to=effective_to, details=summary,
                      status="proposed", proposed_by_role=role)
        rid = self.add("availability_responses", role, f"Sent availability: {summary}" if summary else
                       "Sent availability", check=False, **values)
        with self._lock:  # an approved answer to the same ask can't be undone now: this one is newer
            if request_id is not None:
                self._mark_newer("staff_id = ? AND id != ? AND request_id = ?", (staff_id, rid, int(request_id)))
            else:
                self._mark_newer("staff_id = ? AND id != ? AND request_id IS NULL AND substr(effective_from, 1, 10) = ?",
                                 (staff_id, rid, str(effective_from)[:10]))
            self.conn.commit()
        if kind == "week":
            for weekday, start, end in spans:
                self.add("availability_patterns", role, f"Weekly availability ({summary})", check=False,
                         staff_id=staff_id, weekday=int(weekday), start_time=start, end_time=end,
                         effective_from=effective_from, effective_to=effective_to, status="proposed",
                         proposed_by_role=role, submission_id=sub)
            for d in off_days:
                self.add("availability_exceptions", role, f"Time off, {d:%a %b} {d.day}", check=False,
                         staff_id=staff_id, day=d, kind="off", status="proposed", proposed_by_role=role,
                         submission_id=sub)
        if at_once:
            self.decide_submission(rid, role, True, "Saved availability" + (f": {summary}" if summary else ""),
                                   check=False)
        return rid

    def _replace_waiting(self, role: str, staff_id: str, request_id: int | None, effective_from: date) -> int:
        """A person's answers still waiting for the same request (no request: the same regular week, from the same
        day) are replaced by the one being sent, so a program manager is asked once. Returns how many."""
        waiting = self.rows("availability_responses", staff_id=staff_id, status="proposed")
        if waiting.empty:
            return 0
        asked = pd.to_numeric(waiting["request_id"], errors="coerce")
        same = (asked == int(request_id)) if request_id is not None else (
            asked.isna() & (waiting["effective_from"].astype(str).str[:10] == str(effective_from)[:10]))
        n = 0
        for old in waiting[same].to_dict("records"):
            with self._lock:
                for table in ("availability_patterns", "availability_exceptions"):
                    self.conn.execute(f"UPDATE {table} SET status = 'replaced' WHERE submission_id = ? AND "
                                      "status = 'proposed'", (old["submission_id"],))
            self.update("availability_responses", int(old["id"]), role, "Replaced by a newer answer",
                        action="replaced", check=False, status="replaced")
            n += 1
        return n

    def decide_submission(self, response_id: int, role: str, approve: bool, summary: str,
                          check: bool = True, team=None) -> None:
        """Approve or decline a whole submission. Approved, it takes over the person's week from its start
        date: an open-ended week ends their earlier open-ended hours the day before (and replaces any that
        start later); a week for a set period overrides only those dates (planning.hours_on). `team` as for
        decide: a program manager decides only for the people in their programs."""
        if check and not can(role, "approve"):
            raise NotAllowed(f"{role} can't approve availability")
        resp = self.get("availability_responses", response_id)
        if resp is None:
            return
        if check and not decides_for(role, resp["staff_id"], team):
            raise NotAllowed(NOT_IN_PROGRAMS)
        sub, staff_id = resp["submission_id"], resp["staff_id"]
        status = "approved" if approve else "declined"
        restore: dict = {}  # what this yes ends or replaces, kept so its Undo can put it back (undo_restore)
        if approve and resp["kind"] == "week":
            start = str(resp["effective_from"])[:10]
            bounded = bool(resp.get("effective_to")) and not pd.isna(resp.get("effective_to"))
            if not bounded:
                day_before = date.fromordinal(date.fromisoformat(start).toordinal() - 1).isoformat()
                with self._lock:
                    # earlier open-ended hours stop the day before; ones starting later are replaced
                    open_ended = ("staff_id = ? AND status = 'approved' AND (effective_to IS NULL OR effective_to = '') "
                                  "AND COALESCE(submission_id, '') != ?")
                    ended = self.conn.execute(
                        f"SELECT id, effective_to FROM availability_patterns WHERE {open_ended} AND effective_from < ?",
                        (staff_id, sub, start)).fetchall()
                    replaced = [int(r[0]) for r in self.conn.execute(
                        f"SELECT id FROM availability_patterns WHERE {open_ended} AND effective_from >= ?",
                        (staff_id, sub, start)).fetchall()]
                    restore = {"ended": [[int(i), to, day_before] for i, to in ended], "replaced": replaced}
                    self._mark_owners_newer([int(i) for i, _ in ended] + replaced)
                    self.conn.execute(
                        f"UPDATE availability_patterns SET effective_to = ? WHERE {open_ended} AND effective_from < ?",
                        (day_before, staff_id, sub, start))
                    self.conn.execute(
                        f"UPDATE availability_patterns SET status = 'replaced' WHERE {open_ended} "
                        "AND effective_from >= ?", (staff_id, sub, start))
        with self._lock:
            for table in ("availability_patterns", "availability_exceptions"):
                self.conn.execute(f"UPDATE {table} SET status = ? WHERE submission_id = ?", (status, sub))
        self.update("availability_responses", response_id, role, summary,
                    action="approved" if approve else "declined", check=False, status=status,
                    undo_restore=json.dumps(restore) if approve and (restore.get("ended") or restore.get("replaced"))
                    else None)

    @_one_click
    def publish(self, role: str, table: str, ids: list[int], summary: str) -> None:
        if not can(role, "publish"):
            raise NotAllowed(f"{role} can't publish")
        for row_id in ids:
            self.update(table, row_id, role, summary, action="published", check=False, status=PUBLISHED)

    def confirm_shift(self, role: str, own_staff_id: str, staff_id: str, event_id: str, state: str,
                      note: str = "", summary: str = "", volunteer: bool | None = None) -> int:
        """A person's answer for one shift or lesson: "confirmed" (I'll be there) or "declined" (I can't
        make it). Staff and volunteers answer for themselves; a program manager can answer for anyone (who
        phoned in, say). The newest answer counts: an earlier one is marked replaced (and its note cleared).
        The note is a few words for the manager and never goes in the audit log; no reason is asked for.
        `volunteer` marks a volunteer's answer (None: not said)."""
        if state not in (CONFIRMED, DECLINED):
            raise ValueError(f"state must be {CONFIRMED!r} or {DECLINED!r}")
        own = bool(staff_id) and staff_id == own_staff_id and can(role, "confirm")
        if not (can(role, "confirmations") or own):
            raise NotAllowed(f"{role} can only answer for their own shifts")
        note = " ".join(str(note or "").split())
        note = note if note in ANSWER_NOTES else ""  # fixed choices only: no free text is ever kept
        words = "Confirmed" if state == CONFIRMED else "Can't make it"
        with self._lock:
            try:
                new_id = self._answer(role, str(staff_id), str(event_id), state, note, volunteer,
                                      summary or f"{words}: {event_id}")
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return new_id

    @_one_click
    def decline_shifts(self, role: str, own_staff_id: str, staff_id: str, event_ids,
                       summaries: dict | None = None, volunteer: bool | None = None) -> list[int]:
        """Someone called out: "can't make it" for each of these shifts at once, as a manager marks it on the
        Someone called out page (views/callout.py). One transaction: every answer is written, or none is. The
        same write as confirm_shift (state "declined", no note and no reason; the audit log's line for each is
        `summaries[event_id]`, else "Can't make it: <event id>"). A shift whose answer still standing is already
        "can't make it" is left as it is, so a cover found since stays found (avail.cover). Returns the new
        answers' ids."""
        own = bool(staff_id) and staff_id == own_staff_id and can(role, "confirm")
        if not (can(role, "confirmations") or own):
            raise NotAllowed(f"{role} can only answer for their own shifts")
        sid, said = str(staff_id), summaries or {}
        out: list[int] = []
        with self._lock:
            try:
                for eid in dict.fromkeys(str(e) for e in event_ids if str(e)):
                    if self._said_no(sid, eid):
                        continue
                    out.append(self._answer(role, sid, eid, DECLINED, "", volunteer,
                                            said.get(eid) or f"Can't make it: {eid}"))
                if out:
                    self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return out

    def _answer(self, role: str, staff_id: str, event_id: str, state: str, note: str, volunteer: bool | None,
                summary: str) -> int:
        """Write one answer (the caller holds the lock and commits): the older one is replaced, note cleared."""
        self.conn.execute("UPDATE confirmations SET status = 'replaced', note = NULL WHERE event_id = ? "
                          "AND staff_id = ? AND status = 'active'", (event_id, staff_id))
        cur = self.conn.execute(
            "INSERT INTO confirmations (event_id, staff_id, state, note, by_role, status, volunteer, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
            (event_id, staff_id, state, note or None, role, None if volunteer is None else int(bool(volunteer)),
             _now()))
        new_id = int(cur.lastrowid)
        self._audit(role, "added", "confirmations", new_id, summary)
        return new_id

    # -- open shifts offered to people (roundup/offers.py) ---------------------
    def offer_shift(self, role: str, event_id: str, kind: str, staff_ids, spots: int = 1, summary: str = "") -> str:
        """Offer an open shift (a lesson with no instructor, a volunteer spot) to people: one row each, one
        audit row for the lot. People already asked (and not yet answered) are skipped; they join the offer
        still open for the same shift, which then has `spots` more places. Returns the offer's key ('' when
        everyone was already asked). A volunteer spot goes out only with the volunteer team's yes: anyone else's
        offer of one is refused before anything is written (needs_sign_off; they ask_to_offer instead)."""
        if kind not in OFFER_KINDS:
            raise ValueError(f"kind must be one of {OFFER_KINDS}")
        if needs_sign_off(role, kind):
            raise NotAllowed(ASK_TEAM)
        if not can_offer(role, kind):
            raise NotAllowed(f"{role} can't offer {'volunteer spots' if kind == 'volunteers' else 'shifts'}")
        with self._lock:
            try:
                batch = self._offer_rows(role, str(event_id), kind, staff_ids, spots, summary)
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return batch

    def _offer_rows(self, role: str, eid: str, kind: str, staff_ids, spots, summary: str) -> str:
        """The offer itself (the caller holds the lock and commits): a row for each person not asked yet, one audit
        row for the lot. They join the offer still open for the same shift, which then has `spots` more places.
        Returns the offer's key, or '' when everyone given was already asked (nothing is written)."""
        import uuid
        open_rows = self.conn.execute("SELECT batch, staff_id FROM shift_offers WHERE event_id = ? AND kind = ? "
                                      "AND status = 'open'", (eid, kind)).fetchall()
        asked = {r[1] for r in open_rows}
        ids = [s for s in dict.fromkeys(str(x).strip() for x in staff_ids) if s and s not in asked]
        if not ids:
            return ""
        batch = open_rows[0][0] if open_rows else uuid.uuid4().hex[:12]
        taken = self.conn.execute("SELECT COUNT(*) FROM shift_offers WHERE batch = ? AND status = 'taken'",
                                  (batch,)).fetchone()[0]
        places = int(taken) + max(1, int(spots or 1))
        now, first = _now(), None
        for sid in ids:
            cur = self.conn.execute(
                "INSERT INTO shift_offers (batch, event_id, kind, spots, staff_id, status, offered_by_role, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (batch, eid, kind, places, sid, OFFER_OPEN, role, now))
            first = first or int(cur.lastrowid)
        self.conn.execute("UPDATE shift_offers SET spots = ? WHERE batch = ?", (places, batch))
        self._audit(role, "offered", "shift_offers", first,
                    summary or f"Offered {eid} to {len(ids)} {'person' if len(ids) == 1 else 'people'}")
        self._bump()
        return batch

    # -- a volunteer spot waits for the volunteer team's yes (roundup/signoffs.py) ----
    def _open_ask(self, eid: str, kind: str):
        """(id, spots, asked_by_role) of the ask still waiting (or set aside) for this booking and kind, or None.
        There's one at most. The caller holds the lock."""
        return self.conn.execute(
            "SELECT id, spots, asked_by_role FROM offer_asks WHERE event_id = ? AND kind = ? AND state IN (?, ?) "
            "ORDER BY id LIMIT 1", (eid, kind, *ASK_OPEN)).fetchone()

    def _ask_write(self, write: Callable[[], tuple[int, str, str]], role: str) -> int:
        """One write to offer_asks as one transaction: `write()` changes the rows and gives (row id, action,
        summary) for the one audit line. Returns the row id."""
        with self._lock:
            try:
                row_id, action, summary = write()
                self._audit(role, action, "offer_asks", row_id, summary)
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return row_id

    def ask_to_offer(self, role: str, event_id: str, kind: str = "volunteers", spots: int = 1,
                     summary: str = "") -> int:
        """A program manager's or Leadership's offer of a volunteer spot (needs_sign_off): an ask that waits for
        the volunteer team, who offer it to volunteers (sign_off), set it aside for today (set_aside) or decline it
        (decline_ask). Nobody is asked until then. One ask per booking and kind while it waits: asking again adds
        its spots to it (a set-aside suggestion becomes this role's ask) and returns its id. No note, no reason and
        no person: the asker is a role."""
        if kind not in OFFER_KINDS:
            raise ValueError(f"kind must be one of {OFFER_KINDS}")
        if not needs_sign_off(role, kind):
            raise NotAllowed(f"{role} can't ask for a volunteer spot to be offered")
        eid, n = str(event_id), max(1, int(spots or 1))

        def write() -> tuple[int, str, str]:
            row = self._open_ask(eid, kind)
            said = summary or f"Asked the volunteer team to offer {eid}"
            if row is not None:
                had = int(row[1] or 0) if str(row[2] or "") else 0  # a suggestion asked nobody for any
                self.conn.execute("UPDATE offer_asks SET spots = ?, asked_by_role = ? WHERE id = ?",
                                  (had + n, str(row[2] or "") or role, int(row[0])))
                return int(row[0]), "asked", said
            cur = self.conn.execute("INSERT INTO offer_asks (event_id, kind, spots, asked_by_role, state, created_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?)", (eid, kind, n, role, ASK_WAITING, _now()))
            return int(cur.lastrowid), "asked", said
        return self._ask_write(write, role)

    @_one_click
    def sign_off(self, role: str, event_id: str, staff_ids, kind: str = "volunteers", spots: int = 1,
                 summary: str = "") -> str:
        """The volunteer team's yes: the spot goes out to these volunteers (the offer offer_shift makes, one audit
        line for it), and the ask it answers is marked offered, with the offer's key and who said yes. With no ask
        (a spot Roundup suggested to the team), a row already offered records the yes, asked by nobody.
        Returns the offer's key, or '' when everyone given was already asked (nothing is written: an ask stays as
        it was)."""
        if kind not in OFFER_KINDS:
            raise ValueError(f"kind must be one of {OFFER_KINDS}")
        if not can(role, "sign_off"):
            raise NotAllowed(f"{role} can't decide which volunteer spots go out: the volunteer team does")
        eid = str(event_id)
        with self._lock:
            try:
                batch = self._offer_rows(role, eid, kind, staff_ids, spots, summary)
                if batch:
                    row = self._open_ask(eid, kind)
                    if row is not None:
                        self.conn.execute("UPDATE offer_asks SET state = ?, batch = ?, decided_by_role = ?, day = NULL "
                                          "WHERE id = ?", (ASK_OFFERED, batch, role, int(row[0])))
                    elif self.conn.execute("SELECT 1 FROM offer_asks WHERE event_id = ? AND kind = ? AND state = ? "
                                           "AND batch = ?", (eid, kind, ASK_OFFERED, batch)).fetchone() is None:
                        self.conn.execute(
                            "INSERT INTO offer_asks (event_id, kind, spots, asked_by_role, state, batch, decided_by_role, "
                            "created_at) VALUES (?, ?, ?, '', ?, ?, ?, ?)",
                            (eid, kind, max(1, int(spots or 1)), ASK_OFFERED, batch, role, _now()))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return batch

    def set_aside(self, role: str, event_id: str, day, kind: str = "volunteers", summary: str = "") -> int:
        """The volunteer team's "Not now": the ask waiting for this booking (or, for Roundup's own suggestion, a
        new row) is set aside for that Utah day (an ISO date). From the next day it waits again (signoffs.state).
        Nothing asks why. Returns the row's id."""
        if kind not in OFFER_KINDS:
            raise ValueError(f"kind must be one of {OFFER_KINDS}")
        if not can(role, "sign_off"):
            raise NotAllowed(f"{role} can't decide which volunteer spots go out: the volunteer team does")
        on = (day if isinstance(day, str) else day.isoformat())[:10]
        date.fromisoformat(on)  # a day, or ValueError
        eid = str(event_id)

        def write() -> tuple[int, str, str]:
            row = self._open_ask(eid, kind)
            said = summary or f"Set aside until tomorrow: {eid}"
            if row is not None:
                self.conn.execute("UPDATE offer_asks SET state = ?, day = ?, decided_by_role = ? WHERE id = ?",
                                  (ASK_SET_ASIDE, on, role, int(row[0])))
                return int(row[0]), "set aside", said
            cur = self.conn.execute("INSERT INTO offer_asks (event_id, kind, spots, asked_by_role, state, day, "
                                    "decided_by_role, created_at) VALUES (?, ?, 1, '', ?, ?, ?, ?)",
                                    (eid, kind, ASK_SET_ASIDE, on, role, _now()))
            return int(cur.lastrowid), "set aside", said
        return self._ask_write(write, role)

    def _answer_ask(self, role: str, ask_id: int, state: str, action: str, summary: str) -> bool:
        """Close an ask still waiting (or set aside): declined or withdrawn (`action`, the audit line's). False when
        it isn't waiting any more (answered or taken back since), and nothing is written."""
        with self._lock:
            row = self.conn.execute("SELECT state, event_id FROM offer_asks WHERE id = ?", (int(ask_id),)).fetchone()
            if row is None or row[0] not in ASK_OPEN:
                return False
            said = summary or f"{'Declined' if state == ASK_DECLINED else 'Withdrew'} the ask to offer {row[1]}"

            def write() -> tuple[int, str, str]:
                self.conn.execute("UPDATE offer_asks SET state = ?, decided_by_role = ?, day = NULL WHERE id = ?",
                                  (state, role, int(ask_id)))
                return int(ask_id), action, said
            self._ask_write(write, role)
        return True

    def decline_ask(self, role: str, ask_id: int, summary: str = "") -> bool:
        """The volunteer team's no to an ask: it won't go out to volunteers. Nothing asks why. False when the ask
        isn't waiting any more."""
        if not can(role, "sign_off"):
            raise NotAllowed(f"{role} can't decide which volunteer spots go out: the volunteer team does")
        return self._answer_ask(role, ask_id, ASK_DECLINED, "declined", summary)

    def withdraw_ask(self, role: str, ask_id: int, summary: str = "") -> bool:
        """Take back an ask while it waits (or is set aside): the role that asked, or the volunteer team. False
        when it isn't waiting any more (the volunteer team answered it first)."""
        with self._lock:
            row = self.get("offer_asks", int(ask_id))
            if row is None:
                return False
            if not may_withdraw_ask(role, row.get("asked_by_role")):
                raise NotAllowed(f"{role} can't take back another role's ask")
            return self._answer_ask(role, ask_id, ASK_WITHDRAWN, "withdrawn", summary)

    # -- what staff see of their co-workers on Home (roundup/privacy.py) ----------------
    def set_privacy(self, role: str, department: str, setting: str, value, mine=()) -> int:
        """Turn one of a program's privacy settings on (names show) or off (counted): a program manager for My
        programs (`mine`; any program when none are picked) or Leadership, any program (privacy.may_change). One
        transaction: the setting's active row for that program is replaced and the new one added, with one audit
        line that names the program and the setting, never a person. Returns the new row's id."""
        if setting not in privacy.SETTINGS:
            raise ValueError(f"Not a privacy setting: {setting}")
        dept = str(department or "").strip()
        if not can(role, "privacy") or not privacy.may_change(role, dept, mine):
            raise NotAllowed(f"Only a program manager for {dept or 'this program'} or Leadership can change this.")
        on = 1 if bool(value) else 0
        with self._lock:
            try:
                self.conn.execute("UPDATE privacy_settings SET status = 'replaced' WHERE department = ? AND setting = ? "
                                  "AND status = 'active'", (dept, setting))
                cur = self.conn.execute("INSERT INTO privacy_settings (department, setting, value, changed_by_role, "
                                        "status, created_at) VALUES (?, ?, ?, ?, 'active', ?)",
                                        (dept, setting, on, role, _now()))
                row_id = int(cur.lastrowid)
                self._audit(role, "changed", "privacy_settings", row_id,
                            f"{privacy.SETTINGS[setting]}, {dept}: {'on' if on else 'off'}")
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return row_id

    # -- front-desk check-in on the ski Day board (roundup/checkin.py) ------------------
    def check_in(self, role: str, *, day, program: str, kind: str, lesson_key: str, slot: str, state: str, mine=(),
                 own_department: str = "") -> str:
        """Mark someone here (state checkin.IN) or take it back (checkin.OUT) at the front desk: an instructor (slot
        their staff id, lesson_key "") or a participant (slot their place on the lesson, "1", "2"). Only a role
        checkin.may_check_in allows (`mine`: My programs; `own_department`: the staff-list department of the person
        viewing, checkin.own_department). One transaction: check-ins older than checkin.KEEP_DAYS go; when the newest
        row for the same person already says `state` (no row counts as out), nothing is written and CHECK_IN_SAME
        comes back (a double tap, or two desks marking the same person: the first "here" and its time stand); else
        the row and one audit line that names nobody, and CHECK_IN_DONE. No version bump: nothing cached reads
        check_ins, so a check-in moves neither version() nor fingerprint()."""
        if program not in checkin.PROGRAMS:
            raise ValueError(f"Not a program with check-in: {program}")
        if kind not in checkin.KINDS:
            raise ValueError(f"kind must be one of {checkin.KINDS}")
        if state not in (checkin.IN, checkin.OUT):
            raise ValueError(f"state must be {checkin.IN!r} or {checkin.OUT!r}")
        on = _as_day(day)
        slot = str(slot or "").strip()
        if not slot:
            raise ValueError("A check-in needs a slot")
        key = str(lesson_key or "")
        if not can(role, "check_in") or not checkin.may_check_in(role, program, mine=mine,
                                                                 own_department=own_department):
            raise NotAllowed(checkin.NOT_ALLOWED)
        with self._lock:
            try:
                self._prune_check_ins()
                last = self.conn.execute(
                    "SELECT state FROM check_ins WHERE day = ? AND program = ? AND kind = ? AND lesson_key = ? "
                    "AND slot = ? ORDER BY id DESC LIMIT 1", (on.isoformat(), program, kind, key, slot)).fetchone()
                if (last[0] if last else checkin.OUT) == state:
                    self.conn.commit()  # the prune, if it cleared anything
                    return CHECK_IN_SAME
                now = _now()
                cur = self.conn.execute(
                    "INSERT INTO check_ins (day, program, lesson_key, kind, slot, state, at, by_role, by_admin, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (on.isoformat(), program, key, kind, slot, state, now, role, int(bool(type(self).BY_ADMIN)), now))
                when = f"{on:%a %b} {on.day}"
                if kind == checkin.INSTRUCTOR:
                    words = (f"Checked in an instructor, {when}" if state == checkin.IN
                             else f"Took back an instructor's check-in, {when}")
                else:
                    words = (f"Checked in participant {slot} of a lesson, {when}" if state == checkin.IN
                             else f"Took back participant {slot}'s check-in on a lesson, {when}")
                self._audit(role, "checked in" if state == checkin.IN else "took back", "check_ins",
                            int(cur.lastrowid), words)
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return CHECK_IN_DONE

    def check_ins_on(self, day, program: str) -> pd.DataFrame:
        """That day's and program's check-in rows, oldest first (checkin.marks reads them)."""
        with self._lock:
            df = pd.read_sql_query("SELECT * FROM check_ins WHERE day = ? AND program = ? ORDER BY id", self.conn,
                                   params=[_as_day(day).isoformat(), program])
        return df if not df.empty else pd.DataFrame(columns=columns("check_ins"))

    def prune_check_ins(self) -> int:
        """Delete check-ins made before Utah midnight checkin.KEEP_DAYS - 1 days ago (2 keeps today's and
        yesterday's), with one audit line when any went. No version bump. Returns how many went."""
        with self._lock:
            try:
                gone = self._prune_check_ins()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return gone

    def _prune_check_ins(self) -> int:
        """prune_check_ins inside the caller's transaction (the caller holds the lock and commits). By created_at,
        when the row was written, so a store's age is what counts."""
        keep = max(1, int(checkin.KEEP_DAYS))
        today = datetime.fromisoformat(_now()).date()
        cutoff = datetime.combine(today - timedelta(days=keep - 1), time(0, 0)).isoformat()
        gone = self.conn.execute("DELETE FROM check_ins WHERE created_at < ?", (cutoff,)).rowcount or 0
        if gone:
            days = "1 day" if keep == 1 else f"{keep} days"
            # Store's own _audit, not an admin store's: the clearing is Roundup's, never marked "(admin)".
            Store._audit(self, "Roundup", "removed", "check_ins", None,
                         f"Cleared {gone} check-in{'' if gone == 1 else 's'} older than {days}", by_admin=False,
                         by_key="")
        return int(gone)

    @_one_click
    def take_offer(self, role: str, own_staff_id: str, offer_id: int, what: str = "", who: str = "",
                   busy: Callable[[str, str], str] | None = None,
                   needed: Callable[[str, str], int | None] | None = None) -> str:
        """The person asked picks the shift up. First come, first served: once its places are taken the rest
        of the people asked see it as taken. Returns TAKE_OK, or why not: TAKE_TAKEN (someone else took the
        last place), TAKE_FILLED (filled another way; the offer closes for everyone asked), TAKE_WITHDRAWN (the
        offer was taken back), TAKE_ANSWERED (they already answered it) or TAKE_CANCELLED (the shift is gone).

        All of it is one transaction inside the lock. Just before anything is written, `needed(event_id,
        kind)` says how many more of that kind the shift needs on the fresh schedule with published plans only
        (a draft fills nothing; None: cancelled or gone), and `busy(staff_id, event_id)` whether the person is still
        free then (offers.clash: nothing else of theirs at the time, no time off). A non-empty answer from
        `busy` raises NotFree with it: nothing is written and the offer stays open for everyone asked.

        Picked up, a duty gets the person on its own row (still published; in the place of the one it named, if
        they said they can't make it); a lesson or program gets a published "staff" assignment, as the Assign
        page would; a volunteer spot a "volunteer" assignment (a volunteer fills a spot and is never listed as
        staff). Their answer is "confirmed". `what` and `who` word the audit log; a volunteer is always "A
        volunteer" there."""
        with self._lock:
            try:
                result = self._take(role, own_staff_id, int(offer_id), what, who, busy, needed)
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return result

    def _take(self, role, own_staff_id, offer_id, what, who, busy, needed) -> str:
        row = self.conn.execute("SELECT batch, event_id, kind, spots, staff_id, status FROM shift_offers WHERE id = ?",
                                (offer_id,)).fetchone()
        if row is None:
            return TAKE_WITHDRAWN
        batch, eid, kind, spots, sid, status = row
        sid, eid = str(sid), str(eid)
        if not (sid and sid == own_staff_id and can(role, "confirm")):
            raise NotAllowed(f"{role} can only pick up a shift offered to them")
        volunteer = kind == "volunteers"
        who = "A volunteer" if volunteer else (who or "Someone")
        what = what or eid
        if status != OFFER_OPEN:
            return {OFFER_GONE: TAKE_TAKEN, OFFER_FILLED: TAKE_FILLED, OFFER_WITHDRAWN: TAKE_WITHDRAWN}.get(
                status, TAKE_ANSWERED)
        taken = int(self.conn.execute("SELECT COUNT(*) FROM shift_offers WHERE batch = ? AND status = 'taken'",
                                      (batch,)).fetchone()[0])
        places = int(spots or 1)
        if taken >= places:
            self._close_offer(role, batch, OFFER_GONE, f"Closed the offer of {what}: every place is taken")
            return TAKE_TAKEN
        if needed is not None:
            left = needed(eid, kind)
            if left is None:
                return TAKE_CANCELLED
            if left <= 0:
                self._close_offer(role, batch, OFFER_FILLED, f"Closed the offer of {what}: it was filled another way")
                return TAKE_FILLED
        why = busy(sid, eid) if busy is not None else ""
        if why:
            raise NotFree(why)
        now = _now()
        duty = (self.conn.execute("SELECT staff_id, status FROM duties WHERE id = ?", (int(eid[5:]),)).fetchone()
                if eid.startswith("duty-") and eid[5:].isdigit() else None)
        if duty is not None:  # a Roundup duty: the person goes on the duty itself
            if duty[1] != PUBLISHED:
                return TAKE_WITHDRAWN
            # Filled: someone is on it who hasn't said they can't make it. Someone who has is off it already
            # (planning._apply_declines), so the taker goes on the duty in their place.
            if duty[0] and not self._said_no(str(duty[0]), eid):
                self._close_offer(role, batch, OFFER_FILLED, f"Closed the offer of {what}: it was filled another way")
                return TAKE_FILLED
            self.conn.execute("UPDATE duties SET staff_id = ? WHERE id = ?", (sid, int(eid[5:])))
            self._audit(role, "changed", "duties", int(eid[5:]), f"Put {who} on {what} (picked up an offer)")
        else:
            cur = self.conn.execute(
                "INSERT INTO assignments (event_id, kind, value, status, created_by_role, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)", (eid, VOLUNTEER if volunteer else "staff", sid, PUBLISHED, role, now))
            self._audit(role, "added", "assignments", int(cur.lastrowid),
                        f"Put {who} on {what} (picked up an offer)")
        self.conn.execute("UPDATE shift_offers SET status = ? WHERE id = ?", (OFFER_TAKEN, offer_id))
        self._audit(role, "taken", "shift_offers", offer_id, f"{who} picked up {what}")
        self._answer(role, sid, eid, CONFIRMED, "", volunteer, f"{who} confirmed {what} (picked it up)")
        if taken + 1 >= places:
            self._close_offer(role, batch, OFFER_GONE, f"Closed the offer of {what} for the others asked: it's taken")
        self._bump()
        return TAKE_OK

    def _said_no(self, staff_id: str, event_id: str) -> bool:
        """Is this person's answer still standing for this shift "can't make it"? (The caller holds the lock.)"""
        row = self.conn.execute("SELECT state FROM confirmations WHERE event_id = ? AND staff_id = ? "
                                "AND COALESCE(status, 'active') = 'active' ORDER BY id DESC LIMIT 1",
                                (str(event_id), str(staff_id))).fetchone()
        return row is not None and row[0] == DECLINED

    def _close_offer(self, role: str, batch: str, status: str, summary: str) -> int:
        """Close what's still open in an offer (caller holds the lock and commits): one audit row for all."""
        ids = [r[0] for r in self.conn.execute("SELECT id FROM shift_offers WHERE batch = ? AND status = 'open'",
                                               (batch,)).fetchall()]
        if ids:
            self.conn.execute("UPDATE shift_offers SET status = ? WHERE batch = ? AND status = 'open'", (status, batch))
            self._audit(role, status, "shift_offers", int(ids[0]), f"{summary} ({len(ids)} still asked)")
            self._bump()
        return len(ids)

    @_one_click
    def close_filled_offers(self, role: str, event_id: str, kind: str, summary: str = "") -> int:
        """The shift no longer needs that kind of person (someone was put on it another way): close what's
        still open in its offers, so nobody asked is left with a "Pick it up" for a filled need. An ask still
        waiting (or set aside) for it is filled too: the volunteer team has nothing left to offer. Returns how many
        people's offers closed."""
        with self._lock:
            batches = [r[0] for r in self.conn.execute(
                "SELECT DISTINCT batch FROM shift_offers WHERE event_id = ? AND kind = ? AND status = 'open'",
                (str(event_id), kind)).fetchall()]
            n = sum(self._close_offer(role, b, OFFER_FILLED, summary or f"Closed the offer of {event_id}: "
                                                                        "it was filled another way") for b in batches)
            asks = [r[0] for r in self.conn.execute(
                "SELECT id FROM offer_asks WHERE event_id = ? AND kind = ? AND state IN (?, ?) ORDER BY id",
                (str(event_id), kind, *ASK_OPEN)).fetchall()]
            if asks:
                marks = ", ".join("?" * len(asks))
                self.conn.execute(f"UPDATE offer_asks SET state = ?, day = NULL WHERE id IN ({marks})",
                                  (ASK_FILLED, *asks))
                said = (summary.replace("Closed the offer of", "Closed the ask to offer", 1) if summary
                        else f"Closed the ask to offer {event_id}: it was filled another way")
                self._audit(role, ASK_FILLED, "offer_asks", int(asks[0]), said)
                self._bump()
            self.conn.commit()
        return n

    def pass_offer(self, role: str, own_staff_id: str, offer_id: int, what: str = "", who: str = "") -> None:
        """"No thanks": the person asked won't take it, and it leaves their list. No reason is asked for."""
        with self._lock:
            row = self.get("shift_offers", offer_id)
            if row is None:
                return
            if not (str(row["staff_id"]) == own_staff_id and own_staff_id and can(role, "confirm")):
                raise NotAllowed(f"{role} can only answer a shift offered to them")
            who = "A volunteer" if row["kind"] == "volunteers" else (who or "Someone")
            if row["status"] == OFFER_OPEN:
                self.update("shift_offers", int(offer_id), role, f"{who} said no thanks to {what or row['event_id']}",
                            action="passed", check=False, status=OFFER_PASSED)

    def withdraw_offer(self, role: str, batch: str, summary: str = "") -> int:
        """Take back an offer nobody has answered yet (for the people still asked). Returns how many. A volunteer
        spot's offer: only the role that made it, or the volunteer team (may_withdraw_offer)."""
        with self._lock:
            rows = self.conn.execute("SELECT id, kind, offered_by_role FROM shift_offers WHERE batch = ? "
                                     "AND status = 'open'", (str(batch),)).fetchall()
            if not rows:
                return 0
            if not may_withdraw_offer(role, rows[0][1], rows[0][2]):
                raise NotAllowed(f"{role} can't withdraw an offer"
                                 + (": the volunteer team decides what goes out to volunteers"
                                    if rows[0][1] == "volunteers" and can_offer(role, rows[0][1]) else ""))
            self.conn.execute("UPDATE shift_offers SET status = 'withdrawn' WHERE batch = ? AND status = 'open'",
                              (str(batch),))
            self._audit(role, "withdrawn", "shift_offers", int(rows[0][0]), summary or f"Withdrew offer {batch}")
            self._bump()
            self.conn.commit()
            return len(rows)

    # -- a hand up for an open need ("I can take this", "I can help") ----------
    def offer_help(self, role: str, own_staff_id: str, event_id: str, kind: str, summary: str = "",
                   volunteer: bool = False) -> int:
        """Someone says they can take an open shift ("I can take this") or help on a volunteer spot ("I can
        help"): one row for the program managers (or the volunteer team) to act on. Only for themselves (the
        right to answer their own shifts), with nothing written: no note, no reason. Said again while it stands,
        it stays the one hand. Returns its row id. `summary` words the audit log, which never names a volunteer."""
        if kind not in OFFER_KINDS:
            raise ValueError(f"kind must be one of {OFFER_KINDS}")
        sid, eid = str(own_staff_id or ""), str(event_id)
        if not (sid and can(role, "confirm")):
            raise NotAllowed(f"{role} can only say so for themselves")
        with self._lock:
            row = self.conn.execute("SELECT id FROM help_offers WHERE event_id = ? AND kind = ? AND staff_id = ? "
                                    "AND status = ?", (eid, kind, sid, HELP_OPEN)).fetchone()
            if row is not None:
                return int(row[0])
            try:
                cur = self.conn.execute(
                    "INSERT INTO help_offers (event_id, kind, staff_id, status, by_role, volunteer, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (eid, kind, sid, HELP_OPEN, role, int(bool(volunteer)), _now()))
                new_id = int(cur.lastrowid)
                self._audit(role, "added", "help_offers", new_id,
                            summary or f"{'A volunteer' if volunteer else 'Someone'} can help with {eid}")
                self._bump()
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return new_id

    def withdraw_help(self, role: str, own_staff_id: str, row_id: int, summary: str = "") -> None:
        """Take a hand back down: only the person whose hand it is. One already down stays as it is."""
        with self._lock:
            row = self.get("help_offers", row_id)
            if row is None or row["status"] != HELP_OPEN:
                return
            if not (own_staff_id and str(row["staff_id"]) == str(own_staff_id) and can(role, "confirm")):
                raise NotAllowed(f"{role} can only take back their own")
            self.update("help_offers", int(row_id), role, summary or f"Took it back: {row['event_id']}",
                        action="withdrawn", check=False, status=HELP_WITHDRAWN)


_PERSON_CLASSES: dict[tuple[type, str], type] = {}
_PERSON_LOCK = threading.Lock()


def _person_class(base: type, key: str) -> type:
    """The class of `base`'s faces for one person (Store.as_person): a subclass of `base` (Store, or ui.AdminStore for
    an admin) whose BY_KEY is `key`, made once per (base, key). A face of a face is made from the first face's base,
    so a person's key is never stacked on another's."""
    base = getattr(base, "_FACE_OF", None) or base
    with _PERSON_LOCK:
        cls = _PERSON_CLASSES.get((base, key))
        if cls is None:
            cls = _PERSON_CLASSES[(base, key)] = type(f"{base.__name__}AsPerson", (base,),
                                                      {"BY_KEY": key, "_FACE_OF": base, "__module__": base.__module__})
        return cls


# ---------------------------------------------------------------------------
# Opening the store for the app
# ---------------------------------------------------------------------------
_REAL: dict[str, Store] = {}
_REAL_LOCK = threading.Lock()


def shared_real_store(folder: Path | None = None) -> Store:
    """One connection to data/raw/roundup.db for the whole app (writes are serialized by a lock)."""
    key = str(Path(folder or C.RAW_DIR))
    with _REAL_LOCK:
        if key not in _REAL:
            _REAL[key] = Store.open("real", folder)
        return _REAL[key]


# The demo (sample data): one copy of the invented seed for everyone using this server, so a tester's
# availability reaches the manager testing beside them, and a published plan reaches the TV board.
# It is in memory only: it starts again from the seed when the server restarts (a push to the live copy
# does that), each new day, or when someone with the reset code chooses "Start the sample data over".
_DEMO: dict[str, tuple[str, Store]] = {}


def shared_demo_store(day: str = "", seed: Path | None = None) -> Store:
    key = str(seed or "")
    with _REAL_LOCK:
        held = _DEMO.get(key)
        if held is None or (day and held[0] != day):
            held = _DEMO[key] = (day, Store.open("sample", seed=seed))
        return held[1]


def reset_demo_store(day: str = "", seed: Path | None = None) -> Store:
    """Throw away everyone's demo changes: back to the invented seed."""
    with _REAL_LOCK:
        _DEMO.pop(str(seed or ""), None)
    return shared_demo_store(day, seed)


def forget_demo_stores() -> None:
    """Tests: every test starts from the seed."""
    with _REAL_LOCK:
        _DEMO.clear()
