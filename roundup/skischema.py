"""The Ski & Snowboard column lists, in one place: the ski sheet's rows, Salesforce's ski bookings, the
check-offs, lesson coverage, the sheet's lessons, the Audit's issues and the Who could cover lists.

Constants only, with no imports, so every module that reads or writes these frames (the readers, the sample,
the checks and the pages) takes its columns from here and none waits on another. Change a list here, never
a copy of it.

Who fills each:
- SHEET_COLUMNS: the ski sheet's rows, W3's ten columns first. roundup/sources/ski.py writes them when the
  sheet is imported (`import_schedule ski`; its SNAPSHOT_COLUMNS is this list) and roundup/sample_data.py
  writes the sample's. data.Snapshot.ski_rows holds them, plus event_id.
- BOOKING_COLUMNS: Salesforce's ski bookings (the daily log), one row per booking.
  roundup/salesforce/ski_bookings.py reads them (its COLUMNS): from the sample's salesforce/ski_bookings.json,
  which roundup/sample_data.py writes, or from ski_bookings.csv, which `import_schedule ski-bookings` writes
  from the report export.
- CHECKOFF_COLUMNS: ski_checkoffs.csv, one row per check-off. roundup/sources/ski_checkoffs.py reads the
  check-off sheet (`import_schedule ski-checkoffs`); roundup/sample_data.py writes the sample's.
- COVERAGE_COLUMNS: ski_coverage.csv, one row per request on the lesson coverage sheet.
  roundup/sources/ski_coverage.py reads it (`import_schedule ski-coverage`); roundup/sample_data.py writes the
  sample's. Never a reason or a manager's initials.
- LESSON_COLUMNS: the sheet's lessons joined to their events, one row each: roundup/skidays.lessons.
- ISSUE_COLUMNS: the Audit's issues, one row per lesson and issue: roundup/skiaudit.audit.
- COVER_EXTRA: what Who could cover adds to needs.FREE_COLUMNS for each person: roundup/skicover.cover_lists.
- TAKEN_AT: the first column of every snapshot file: roundup/snapshots.write, and sampleshift for the
  sample's.
- DIFF_FALLBACK: what roundup/skiaudit.changes matches two snapshots' rows on when a row has no pkey (never
  event_id).
- BELONG_STATUSES, NOT_BELONG_STATUSES and ALTERNATIVE_STATUS: registration statuses in Salesforce's words,
  read by roundup/skiaudit.belongs. A status that starts with "Cancelled" never belongs either, and
  Alternative Lesson follows config.SKI_ALTERNATIVE_LESSON_BELONGS. roundup/sample_data.py uses each one.
"""

SHEET_COLUMNS = (
    # W3's ten
    "date", "half", "kind", "title", "instructor", "volunteers", "location", "status", "notes", "booked",
    # Wave 4. hoc is "1" when the cell held a HandsOn Connect number, never the number; pkey is a keyed hash
    # ("" while matching is off); discipline is "" unless in sample mode or with config.SKI_AUDIT_DISCIPLINE on.
    "start", "section", "lesson_type", "fill", "below_grid", "resort", "hoc", "initials", "pkey", "discipline",
    "tab",
)

BOOKING_COLUMNS = (
    "booking_key", "record_id", "date", "half", "start", "section", "equipment", "discipline", "resort", "status",
    "group", "participants", "initials", "pkey", "created",
)

CHECKOFF_COLUMNS = ("staff_id", "checkoff", "new_hire")

COVERAGE_COLUMNS = (
    "request_id", "staff_id", "day", "half", "resort", "section", "requested_on", "state", "sub_staff_id",
)

LESSON_COLUMNS = (
    "event_id", "day", "half", "start", "end", "section", "lesson_type", "resort", "initials", "pkey",
    "discipline", "hoc", "fill", "tab", "instructor", "staff",
)

ISSUE_COLUMNS = (
    "rule", "label", "severity", "day", "half", "start", "initials", "discipline", "what", "sheet_says",
    "salesforce_says", "fix", "event_id", "booking_key", "tab", "record_id", "needs",
)

COVER_EXTRA = ("equipment_lessons", "lessons", "words", "list")

TAKEN_AT = "taken_at"

DIFF_FALLBACK = ("date", "half", "start", "initials", "section")

BELONG_STATUSES = ("Registered", "Waitlist Registered", "Make-up Registered", "Scheduled", "Waitlist Scheduled")

NOT_BELONG_STATUSES = ("Waitlist/Request – Cancelled", "Waitlist", "Requested", "Online Cart",
                       "Waitlist/Request Cart")

ALTERNATIVE_STATUS = "Alternative Lesson"
