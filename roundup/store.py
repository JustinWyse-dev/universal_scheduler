"""Roundup's own store: the few things Roundup itself keeps, and a log of every change.

What lives here (nothing else does): weekly availability and time off, duties (barn chores, opening,
MOD, trainings, intern administrivia), assignments of a person, horse, room, vehicle or equipment to an
event, the horse roster and when a horse can't work, volunteer needs, change requests, export batches
and the audit log.

- **Real data:** SQLite at `data/raw/roundup.db` (git-ignored, stays on this machine).
- **Sample data:** an in-memory copy seeded from `data/sample/store_seed.json`, one per browser session,
  so the public demo resets itself and visitors never see each other's edits.

Each table maps one to one onto a future Salesforce custom object (or Postgres table); the field names
are in the comments, so moving storage later is a swap, not a redesign.

Roundup never writes to any other system. "Publish" only marks a row as published here; getting a change
into Salesforce, GoMeddo or HandsOn Connect is an export a person reviews and uploads (Phase 5).

Who may change what is `RIGHTS` below ("View as" roles; there is no login in this draft).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import config as C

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
    ]),
    "availability_exceptions": ("Roundup_Availability_Exception__c", [
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("day", "TEXT NOT NULL", "Date__c"),
        ("start_time", "TEXT", "Start_Time__c"),               # blank = all day
        ("end_time", "TEXT", "End_Time__c"),
        ("kind", "TEXT NOT NULL", "Type__c"),                  # off | extra. Never a reason: shown as "Time off"
        ("status", "TEXT NOT NULL DEFAULT 'approved'", "Status__c"),
        ("proposed_by_role", "TEXT", "Proposed_By_Role__c"),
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
        ("kind", "TEXT NOT NULL", "Type__c"),                  # staff | horse | room | vehicle | equipment
        ("value", "TEXT NOT NULL", "Assigned__c"),             # staff id, or the resource's name
        ("status", "TEXT NOT NULL DEFAULT 'draft'", "Status__c"),  # draft | published
        ("created_by_role", "TEXT", "Created_By_Role__c"),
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
        ("approved_by_role", "TEXT NOT NULL", "Approved_By_Role__c"),
        ("status", "TEXT NOT NULL DEFAULT 'active'", "Status__c"),  # active | withdrawn
    ]),
    "staff_levels": ("Roundup_Staff_Level__c", [
        ("staff_id", "TEXT NOT NULL", "Staff__c"),
        ("department", "TEXT NOT NULL", "Department__c"),
        ("level", "TEXT NOT NULL", "Level__c"),                # config.INSTRUCTOR_LEVELS
        ("set_by_role", "TEXT", "Set_By_Role__c"),
    ]),
    "audit_log": ("Roundup_Audit__c", [
        ("at", "TEXT NOT NULL", "CreatedDate"),
        ("role", "TEXT NOT NULL", "Role__c"),                  # the "View as" role (no login in this draft)
        ("action", "TEXT NOT NULL", "Action__c"),              # added | changed | removed | published | approved ...
        ("table_name", "TEXT NOT NULL", "Object__c"),
        ("record_id", "INTEGER", "Record__c"),
        ("summary", "TEXT", "Summary__c"),                     # plain words; never a reason for time off
    ]),
}

DUTY_KINDS = {"barn": "Barn chores", "opening": "Opening", "closing": "Closing", "schooling": "Horse schooling",
              "mod": "Manager on duty (MOD)", "training": "Training", "admin": "Administrivia", "other": "Other duty"}
HORSE_REASONS = ("Rest day", "Vet or farrier", "Retiring", "Other")
ASSIGN_KINDS = ("staff", "horse", "room", "vehicle", "equipment")
DRAFT, PUBLISHED = "draft", "published"

# What each "View as" role may change (section 7 of the build brief). Everything else is view only.
RIGHTS: dict[str, set[str]] = {
    "Leadership": set(),
    "Program manager": {"assignments", "duties", "availability", "approve", "horses", "volunteer_needs",
                        "change_requests", "exports", "export_gomeddo", "publish", "overrides", "levels"},
    "Staff member": {"own_availability"},
    "Volunteer team": {"volunteer_needs", "exports"},
    "Lodge & operations": set(),
    "Group reservations": set(),
    C.DISPLAY_ROLE: set(),
}
# Which right each table needs for a write.
TABLE_RIGHT = {"availability_patterns": "availability", "availability_exceptions": "availability",
               "duties": "duties", "assignments": "assignments", "horses": "horses",
               "horse_unavailable": "horses", "volunteer_needs": "volunteer_needs",
               "change_requests": "change_requests", "export_batches": "exports", "overrides": "overrides",
               "staff_levels": "levels"}


def can(role: str, right: str) -> bool:
    return right in RIGHTS.get(role, set())


def can_edit_anything(role: str) -> bool:
    return bool(RIGHTS.get(role))


def schema_sql() -> str:
    out = []
    for table, (sf_object, cols) in TABLES.items():
        lines = ["  id INTEGER PRIMARY KEY"]
        lines += [f"  {name} {kind}" for name, kind, _ in cols]
        if table != "audit_log":
            lines.append("  created_at TEXT NOT NULL")
        out.append(f"-- Salesforce: {sf_object}\nCREATE TABLE IF NOT EXISTS {table} (\n" + ",\n".join(lines) + "\n);")
    out.append("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);")
    return "\n".join(out)


def columns(table: str) -> list[str]:
    cols = ["id"] + [c[0] for c in TABLES[table][1]]
    return cols if table == "audit_log" else cols + ["created_at"]


def _now() -> str:
    from .data import mountain_now
    return mountain_now().replace(microsecond=0).isoformat()


class NotAllowed(PermissionError):
    """The role can't make this change (the page also hides the form; this is the backstop)."""


@dataclass
class Store:
    conn: sqlite3.Connection
    mode: str
    path: Path | None = None

    def __post_init__(self) -> None:
        self._lock = threading.RLock()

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
        seed = seed or (C.SAMPLE_DIR / SEED_FILE)
        if seed.exists():
            store.load_seed(json.loads(seed.read_text(encoding="utf-8")))
        return store

    def _create(self) -> None:
        with self._lock:
            self.conn.executescript(schema_sql())
            self._add_new_columns()
            self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('version', '0')")
            self.conn.commit()

    def _add_new_columns(self) -> None:
        """A store made by an older Roundup gets the columns added since (never removes or renames one)."""
        for table, (_, cols) in TABLES.items():
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for name, kind, _ in cols:
                if name not in have:
                    # SQLite can't add a NOT NULL column without a default; the app always fills it.
                    kind = kind.replace(" NOT NULL", "") if "DEFAULT" not in kind else kind
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    def load_seed(self, seed: dict) -> None:
        """Rows straight in (no audit, no rights check): the sample's starting point."""
        with self._lock:
            for table, rows in seed.items():
                if table not in TABLES:
                    continue
                for row in rows:
                    row = {k: v for k, v in row.items() if k in columns(table) and k != "id"}
                    row.setdefault("created_at", _now()) if table != "audit_log" else None
                    keys = ", ".join(row)
                    self.conn.execute(f"INSERT INTO {table} ({keys}) VALUES ({', '.join('?' * len(row))})",
                                      list(row.values()))
            self.conn.commit()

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

    def fingerprint(self) -> str:
        """Changes whenever anything the schedule reads changes (for caching the merged schedule)."""
        h = hashlib.sha256()
        for table in ("assignments", "duties", "availability_patterns", "availability_exceptions",
                      "horse_unavailable", "horses", "change_requests", "overrides", "staff_levels"):
            h.update(self.rows(table).to_csv(index=False).encode())
        return h.hexdigest()[:16]

    # -- writing (every write checks the role and lands in the audit log) -------
    def _bump(self) -> None:
        self.conn.execute("UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'version'")

    def _audit(self, role: str, action: str, table: str, record_id: int | None, summary: str) -> None:
        self.conn.execute("INSERT INTO audit_log (at, role, action, table_name, record_id, summary) "
                          "VALUES (?, ?, ?, ?, ?, ?)", (_now(), role, action, table, record_id, summary))

    def _check(self, role: str, table: str) -> None:
        right = TABLE_RIGHT.get(table)
        if right is None or not can(role, right):
            raise NotAllowed(f"{role} can't change {table.replace('_', ' ')}")

    def add(self, table: str, role: str, summary: str, check: bool = True, **values) -> int:
        if check:
            self._check(role, table)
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
        values = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in values.items()}
        with self._lock:
            self.conn.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
                              [*values.values(), int(row_id)])
            self._audit(role, action, table, int(row_id), summary)
            self._bump()
            self.conn.commit()

    def remove(self, table: str, row_id: int, role: str, summary: str, check: bool = True) -> None:
        if check:
            self._check(role, table)
        with self._lock:
            self.conn.execute(f"DELETE FROM {table} WHERE id = ?", (int(row_id),))
            self._audit(role, "removed", table, int(row_id), summary)
            self._bump()
            self.conn.commit()

    # -- the few things with rules of their own --------------------------------
    def propose_availability(self, role: str, own_staff_id: str, staff_id: str, summary: str, table: str,
                             **values) -> int:
        """A staff member proposes their own availability (a manager approves); a manager's change is
        approved at once."""
        status = values.pop("status", "approved")
        if can(role, "availability"):
            return self.add(table, role, summary, staff_id=staff_id, status=status, proposed_by_role=role, **values)
        if can(role, "own_availability") and staff_id == own_staff_id:
            return self.add(table, role, summary, check=False, staff_id=staff_id, status="proposed",
                            proposed_by_role=role, **values)
        raise NotAllowed(f"{role} can only propose their own availability")

    def decide(self, table: str, row_id: int, role: str, approve: bool, summary: str) -> None:
        """Approve or decline a proposal. An approved weekly pattern takes over the person's hours for
        that weekday from its start date: an earlier pattern ends the day before; one starting the
        same day or later is replaced."""
        if not can(role, "approve"):
            raise NotAllowed(f"{role} can't approve availability")
        row = self.get(table, row_id)
        if row is None:
            return
        if approve and table == "availability_patterns":
            start = date.fromisoformat(str(row["effective_from"])[:10])
            day_before = date.fromordinal(start.toordinal() - 1).isoformat()
            with self._lock:
                same = ("staff_id = ? AND weekday = ? AND status = 'approved' AND id != ?",
                        (row["staff_id"], int(row["weekday"]), int(row_id)))
                self.conn.execute(
                    f"UPDATE availability_patterns SET effective_to = ? WHERE {same[0]} AND effective_from < ? "
                    "AND (effective_to IS NULL OR effective_to = '' OR effective_to >= ?)",
                    (day_before, *same[1], start.isoformat(), start.isoformat()))
                self.conn.execute(
                    f"UPDATE availability_patterns SET status = 'replaced' WHERE {same[0]} AND effective_from >= ?",
                    (*same[1], start.isoformat()))
        self.update(table, row_id, role, summary, action="approved" if approve else "declined", check=False,
                    status="approved" if approve else "declined")

    def publish(self, role: str, table: str, ids: list[int], summary: str) -> None:
        if not can(role, "publish"):
            raise NotAllowed(f"{role} can't publish")
        for row_id in ids:
            self.update(table, row_id, role, summary, action="published", check=False, status=PUBLISHED)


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
