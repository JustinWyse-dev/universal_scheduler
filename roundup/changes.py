"""Changes made in Roundup, read from its audit log (pure: no Streamlit, no store writes).

Two lists read the log through here, and they are kept clearly different:
- **Your changes** (`mine`): what this person changed, each with Undo where it works (views/changes_view.py). With
  sign-in on, "yours" is the signed-in person (the log's by_key, a one-way tag, never a name); with nobody signed in
  (sample data, or sign-in off), it is this role's changes that touch My programs' bookings (Leadership: all of its
  own).
- **Everyone's changes** (`everyone`): every role's, for Leadership and for Home's "Changed since you looked"
  (views/changed.py). Never an Undo there, and never a note or a reason: the log keeps none.

`history` is one booking's changes, newest first (Details' History in Roundup). `lines` folds the log into one line
per click (a batch, store.Store.batch), and shows a draft and its publish once, as the publish. `may_undo` asks the
store's own test (store.undo_refusal), so an Undo is drawn only where Store.undo would do it.

A line's words are the ones saved with it, never rewritten in the store; given the schedule's bookings, each booking
the line is about is said as Home names it ("Closed the offer of AR - Morning Group" reads "Closed the offer of
Archery · Morning Group": named_summary, words.title), so a summary saved before names were said everywhere reads in
names too.

Check-ins at the front desk (store.QUIET_TABLES) are no change a person reviews: they are in none of these lists.
Tests: tests/test_changes_undo.py.
"""
from __future__ import annotations

import re
from collections import Counter

import pandas as pd

from . import config as C
from . import store as rstore
from . import words

# The tables whose rows name the booking they are about (event_id). A duty is its own booking ("duty-<id>").
EVENT_TABLES = ("assignments", "confirmations", "shift_offers", "help_offers", "volunteer_needs", "offer_asks")
# The rows an Undo looks at besides the line's own (store.offers_closed).
OFFER_TABLES = ("shift_offers", "offer_asks")
LEADERSHIP = "Leadership"
# A change in words when one click changed several rows: "Published 2 assignments".
TABLE_WORDS = {"assignments": ("assignment", "assignments"), "confirmations": ("shift answer", "shift answers"),
               "availability_exceptions": ("day of time off", "days of time off"),
               "shift_offers": ("offer", "offers"), "help_offers": ("hand up", "hands up"),
               "offer_asks": ("ask to the volunteer team", "asks to the volunteer team"), "duties": ("duty", "duties"),
               "availability_patterns": ("weekly hours", "weekly hours"), "reviews": ("review", "reviews"),
               "overrides": ("exception", "exceptions"), "rule_settings": ("rule setting", "rule settings"),
               "availability_requests": ("availability request", "availability requests"),
               "availability_responses": ("availability answer", "availability answers"),
               "horses": ("horse", "horses"), "horse_unavailable": ("day a horse is out", "days a horse is out"),
               "volunteer_needs": ("volunteer need", "volunteer needs"),
               "change_requests": ("change request", "change requests"),
               "export_batches": ("file", "files"), "staff_levels": ("instructor level", "instructor levels"),
               "privacy_settings": ("privacy setting", "privacy settings")}
# What a log line's own words start with when they only say which step it was: shown without it.
STEP_WORDS = ("Draft: ", "Published: ")
# Tables whose lines each say whose answer it is and for which booking ("Harper C. can't make it: Indoor Climbing ·
# O.Y."): one click's several read by the first and how many more, never "Added 2 shift answers".
SAID_EACH = ("confirmations",)
# One click of several rows of one kind names each of them up to this many ("Published 2 assignments: Darby L. on
# Pickleball · B.A.; Wren G. on Fat Tire Biking · I.L."), so the line says all it did; more are only counted.
NAMED_EACH = 3


def _blank(value) -> bool:
    return value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() in ("", "nan", "None")


def _text(value) -> str:
    return "" if _blank(value) else str(value)


def _rid(value) -> int | None:
    try:
        return None if _blank(value) else int(float(value))
    except (TypeError, ValueError):
        return None


def _records(rows) -> list[dict]:
    if rows is None:
        return []
    if isinstance(rows, pd.DataFrame):
        return rows.to_dict("records")
    return [dict(r) for r in rows]


def plural(n: int, table: str) -> str:
    one, many = TABLE_WORDS.get(table, (table.replace("_", " "), table.replace("_", " ") + "s"))
    return f"{n} {one if n == 1 else many}"


def attach(log: pd.DataFrame, rows_by_table: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The log with what each line is about, read from Roundup's store rows (`rows_by_table`: a table's rows by name,
    store.rows): "event_id", the booking ("" for none; "duty-<id>" for a duty), "target", the row as the store holds it
    now (None: gone), and "filled", whether that booking's offers were closed as filled (store.offers_closed)."""
    log = log.copy() if log is not None else pd.DataFrame(columns=rstore.columns("audit_log"))
    for col in ("by_key", "batch", "event_id"):
        if col not in log.columns:
            log[col] = None
    ids: dict[str, dict[int, dict]] = {}
    for table, rows in rows_by_table.items():
        recs = _records(rows)
        ids[table] = {int(r["id"]): r for r in recs if _rid(r.get("id")) is not None}
    by_event: dict[str, tuple[list, list]] = {}  # each booking's offers and asks, read once
    for i, t in enumerate(OFFER_TABLES):
        for r in ids.get(t, {}).values():
            by_event.setdefault(_text(r.get("event_id")), ([], []))[i].append(r)
    events, targets, filled = [], [], []
    for r in log.to_dict("records"):
        table, rid = str(r.get("table_name") or ""), _rid(r.get("record_id"))
        target = ids.get(table, {}).get(rid) if rid is not None else None
        # The booking the line itself names (written with it, so it outlives the row), else the row's own.
        eid = _text(r.get("event_id")) or (f"duty-{rid}" if table == "duties" and rid is not None
                                           else _text(target.get("event_id")) if target is not None else "")
        events.append(eid)
        targets.append(target)
        filled.append(rstore.offers_closed(target, *by_event.get(_text((target or {}).get("event_id")), ([], []))))
    log["event_id"] = events
    log["target"] = targets
    log["filled"] = filled
    return log


def named_summary(summary, event_ids, events_by_id, title_of=None) -> str:
    """A saved line's words with each booking it is about said as Home names it: its raw title ("AR - Morning Group",
    "PC ALL - Winter Club") replaced by `title_of(event)` (words.title: "Archery · Morning Group", "Winter Club"),
    the longest title first and only as a whole (never inside a longer word). A booking Roundup no longer has, time
    off and a title already in words stay as they are."""
    out = _text(summary)
    if not out or not events_by_id:
        return out
    title_of = title_of or words.title
    pairs = []
    for eid in dict.fromkeys(_text(e) for e in (event_ids or ()) if _text(e)):
        ev = events_by_id.get(eid)
        if ev is None or str(ev.get("event_type") or "") == "time off":
            continue
        raw, named = _text(ev.get("title")).strip(), _text(title_of(ev)).strip()
        if raw and named and raw != named:
            pairs.append((raw, named))
    for raw, named in sorted(pairs, key=lambda p: -len(p[0])):
        # Words already named stay as they are ("Morning Group" inside "Archery · Morning Group" is never named
        # again), so naming a line twice changes nothing.
        parts = out.split(named) if raw in named else [out]
        out = named.join(re.sub(rf"(?<!\w){re.escape(raw)}(?!\w)", lambda _m, n=named: n, p) for p in parts)
    return out


def _window(log: pd.DataFrame, since=None, now=None) -> pd.DataFrame:
    """The lines at or after `since` and at or before `now`, never about QUIET_TABLES, newest first."""
    if log is None or log.empty:
        return pd.DataFrame(columns=list(dict.fromkeys([*rstore.columns("audit_log"), "event_id"])))
    log = log[~log["table_name"].astype(str).isin(rstore.QUIET_TABLES)]
    log = log.assign(at=pd.to_datetime(log["at"], errors="coerce"))
    if since is not None:
        log = log[log["at"] >= pd.Timestamp(since)]
    if now is not None:
        log = log[log["at"] <= pd.Timestamp(now)]
    return log.sort_values(["at", "id"], ascending=False)


def _about_other_programs(summary, progs: set[str]) -> bool:
    """Do a line's words name a program, and only programs outside `progs` ("Asked Ski & Snowboard instructors for
    their January availability" for a Recreation manager)? A line that names none is about no program."""
    said = _text(summary)
    named = [d for d in C.DEPARTMENTS if d and d != C.UNASSIGNED and d in said]
    return bool(named) and not any(d in progs for d in named)


def mine(log: pd.DataFrame, *, role: str, by_key: str = "", programs=(), events_by_id=None, since=None,
         now=None) -> pd.DataFrame:
    """Your changes, newest first. With `by_key` (someone signed in): the lines that person made, whatever role they
    made them as. With none: this role's lines; for a role with My programs picked (never Leadership, whose programs
    are every one), only those about a booking in them (a line about no booking, time off say, stays: this role made
    it, unless its words name only other programs; so does one about a booking of no program, a duty added with
    none). One click is one change: every line of a batch stays when any of them is about My programs, so the line
    counts and names all it did and its Undo says all it takes back. `events_by_id`: the schedule's bookings (each
    with "department"); `log` as attach gives it (a log without "event_id" keeps every line of the role)."""
    log = _window(log, since, now)
    if log.empty:
        return log
    key = str(by_key or "")
    if key:
        return log[log["by_key"].fillna("").astype(str) == key]
    log = log[log["role"].astype(str) == str(role)]
    progs = {str(p) for p in (programs or ())}
    if progs and role != LEADERSHIP and events_by_id is not None and "event_id" in log.columns:
        def in_programs(row) -> bool:  # a booking of no program (a duty added with none, say) is this role's too
            eid = _text(row.get("event_id"))
            if not eid:
                return not _about_other_programs(row.get("summary"), progs)
            ev = events_by_id.get(eid)
            dept = "" if ev is None else str(ev.get("department") or "").strip()
            return not dept or dept in progs
        keep = log.apply(in_programs, axis=1).astype(bool) if not log.empty else pd.Series(dtype=bool)
        batch = log["batch"].fillna("").astype(str) if "batch" in log.columns else pd.Series("", index=log.index)
        whole = set(batch[keep]) - {""}
        log = log[keep | batch.isin(whole)]
    return log


def everyone(log: pd.DataFrame, *, since=None, now=None) -> pd.DataFrame:
    """Every role's changes, newest first: when, the role, what changed (the log's own words, which never hold a note
    or a reason; a volunteer is "A volunteer"), and the booking. Never who by name: not even the one-way tag."""
    log = _window(log, since, now)
    keep = [c for c in ("id", "at", "role", "action", "table_name", "record_id", "summary", "by_admin", "batch",
                        "event_id", "target", "filled") if c in log.columns]
    return log[keep]


def _when(at, now=None) -> str:
    from .rules import fmt_time
    at = pd.Timestamp(at)
    if now is not None and at.date() == pd.Timestamp(now).date():
        return fmt_time(at)
    return f"{at:%a} {fmt_time(at)}" if now is not None and (pd.Timestamp(now) - at).days < 6 else (
        f"{at:%a %b} {at.day}, {fmt_time(at)}")


def words_of(summary) -> str:
    """A log line's words without the step they were saved at ("Published: Indy T. on Archery" reads "Indy T. on
    Archery")."""
    said = _text(summary).strip()
    for head in STEP_WORDS:
        said = said.removeprefix(head)
    return said


def history(log: pd.DataFrame, event_id, *, role: str | None = None, by_key: str = "", now=None, events_by_id=None,
            own_staff_id: str = "") -> list[dict]:
    """One booking's changes in Roundup, newest first (one line per click): each {"id" (the newest audit line),
    "at", "role", "words": "Wed 8:14 AM · Program manager · Moved from 10:30 AM", "summary", "may_undo" (this role and
    person could undo it now; False with no `role`), "line" (the line, for Undo)}. `log` as attach gives it."""
    log = _window(log, None, now)
    if log.empty or "event_id" not in log.columns:
        return []
    out = []
    for line in lines(log[log["event_id"].astype(str) == str(event_id)], events_by_id=events_by_id):
        out.append({"id": line["id"], "at": line["at"], "role": line["role"], "summary": line["summary"],
                    "words": f"{_when(line['at'], now)} · {line['role']} · {line['summary']}",
                    "may_undo": role is not None and may_undo(line, role, by_key, now, events_by_id,
                                                              own_staff_id=own_staff_id),
                    "line": line})
    return out


def _refusals(rows: list[dict], role: str, by_key: str, now, events_by_id, own_staff_id: str) -> list[str]:
    return [rstore.undo_refusal(r, r.get("target"), role, by_key, now=now, events_by_id=events_by_id,
                                own_staff_id=own_staff_id, filled=bool(r.get("filled"))) for r in rows]


def may_undo(row: dict, role: str, by_key: str = "", now=None, events_by_id=None, *, own_staff_id: str = "") -> bool:
    """Would Store.undo (one audit line, as attach gives it) or Store.undo_batch (a line of `lines`, its "undo" a
    batch) do it for this role and person now? The store's own test (store.undo_refusal), so Undo is drawn only
    where it works. A batch: every part could be undone, or was taken back already, and at least one is left."""
    if "rows" not in row:
        return rstore.undo_refusal(row, row.get("target"), role, by_key, now=now, events_by_id=events_by_id,
                                   own_staff_id=own_staff_id, filled=bool(row.get("filled"))) == ""
    spec = row.get("undo")
    if not spec:
        return False
    kind, value = spec
    parts = ([r for r in row["rows"] if int(r["id"]) == int(value)] if kind == "row"
             else rstore.undo_rows([r for r in row["rows"] if _text(r.get("batch")) == str(value)]))
    why = _refusals(parts, role, by_key, now, events_by_id, own_staff_id)
    return bool(why) and all(w in ("", rstore.NOTHING_LEFT) for w in why) and "" in why


def _record(row: dict) -> tuple:
    """The row an audit line changed: (table, record id), or the line itself when it names no row (two change
    requests asked for at once are two changes, not one)."""
    rid = _rid(row.get("record_id"))
    return (str(row.get("table_name")), rid if rid is not None else ("line", _rid(row.get("id"))))


def _same_start(a: str, b: str) -> bool:
    """Do two log lines' words start the same (their first word: "Published", "Added")?"""
    return (a.split() or [""])[0] == (b.split() or [""])[0]


_END_STOP = re.compile(r"(?<!\b[A-Z])\.$")  # a sentence's own period, never an initial's ("B.A.", "Ash R.")
_LOWER_FIRST = ("Time off ", "The ", "Your hand ")  # words that start a part, lowercased after the first part


def _undone_words(said: list[str]) -> str:
    """One Undo click's words from what it took back on each row ("Undone: Ash R. is back on Archery · Morning Group,
    and time off on Thu Dec 17 is gone."), so its line in Your changes says all it did while each booking's History
    keeps only its own row's words (Store.undo_batch's `each`)."""
    parts = []
    for i, x in enumerate(said):
        part = _END_STOP.sub("", x.removeprefix("Undone: ").strip())
        if i and part.startswith(_LOWER_FIRST):
            part = part[:1].lower() + part[1:]
        parts.append(part)
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f", and {parts[-1]}"
    return f"Undone: {joined}" + ("" if joined.endswith((".", "!", "?")) else ".")


def _summary(rows: list[dict]) -> str:
    """One click's words: its one line's, or "Published 2 assignments" for several of one kind (never for answers,
    SAID_EACH), else the first line written and how many more ("Ash R. can't make it: Archery · Morning Group (and 2
    more)")."""
    heads = [r for r in rows if not (str(r.get("table_name")) == "assignments" and r.get("action") == "added"
                                     and any(x.get("action") == "published" and x.get("record_id") == r.get("record_id")
                                             for x in rows))]
    # In the order they were written: a mark-out reads by its first "can't make it", not its last day of time off.
    said = list(dict.fromkeys(_text(r.get("summary")).strip() for r in reversed(heads)
                              if _text(r.get("summary")).strip()))
    records = {_record(r) for r in heads}
    if len(said) <= 1:
        return said[0] if said else ""
    tables = Counter(t for t, _ in records)
    actions = Counter(str(r.get("action") or "") for r in heads)
    batches = {_text(r.get("batch")) for r in heads}
    one_click = len(batches) == 1 and bool(next(iter(batches)))
    if set(actions) == {rstore.UNDONE} and one_click and len(said) <= NAMED_EACH:
        # An Undo of one click: each row's own words as one sentence, in the order the click it undoes made them (an
        # Undo takes the newest back first).
        return _undone_words(said[::-1])
    if len(tables) == 1 and len(actions) == 1:
        action = next(iter(actions))
        if action == rstore.UNDONE:
            return f"Undone: {len(records)} changes"
        if next(iter(tables)) not in SAID_EACH:
            head = f"{action.capitalize()} {plural(len(records), next(iter(tables)))}"
            if one_click and len(said) == len(records) <= NAMED_EACH:
                return f"{head}: {'; '.join(words_of(x) for x in said)}"  # one click: what it did, each named
            return head
    more = len(said) - 1
    return f"{said[0]} (and {more} more)"


def lines(rows, *, events_by_id=None, title_of=None) -> list[dict]:
    """One line per click, newest first. Lines that share a batch are one click; an older line with no batch folds
    with the line before it when the role and the minute are the same and their words start the same ("Published"),
    so two lines of one publish are one. A draft and its publish (same assignment and booking) show once, as the
    publish ("Published", cp2 #29). Each: {"id" (newest line's), "at", "role", "batch", "summary" (in words),
    "table_name", "action", "event_id" (the first booking it is about), "event_ids", "rows" (the audit lines),
    "count" (rows changed), "undo": ("batch", id), ("row", audit id) or None, what Store.undo_batch or Store.undo
    would take back (may_undo says whether it may)}. With `events_by_id` (event_id -> booking), each summary names its
    bookings as Home does (named_summary; `title_of`, words.title unless given)."""
    recs = sorted(_records(rows), key=lambda r: (pd.Timestamp(r["at"]), int(r["id"])), reverse=True)
    groups: list[list[dict]] = []
    by_batch: dict[str, list[dict]] = {}
    for r in recs:
        b = _text(r.get("batch"))
        if b:
            if b in by_batch:
                by_batch[b].append(r)
                continue
            by_batch[b] = [r]
            groups.append(by_batch[b])
            continue
        last = groups[-1] if groups else None
        if (last is not None and not _text(last[0].get("batch")) and str(last[0].get("role")) == str(r.get("role"))
                and pd.Timestamp(last[0]["at"]).floor("min") == pd.Timestamp(r["at"]).floor("min")
                and _same_start(_text(last[0].get("summary")), _text(r.get("summary")))):
            last.append(r)
            continue
        groups.append([r])
    # A draft and its publish (cp2 #29): the draft's line goes, the publish's line says it.
    published = {(_rid(r.get("record_id")), _text(r.get("event_id"))) for g in groups for r in g
                 if str(r.get("table_name")) == "assignments" and r.get("action") == "published"}
    out = []
    for g in groups:
        has_publish = any(str(r.get("table_name")) == "assignments" and r.get("action") == "published" for r in g)
        if not has_publish:
            g = [r for r in g if not (str(r.get("table_name")) == "assignments" and r.get("action") == "added"
                                      and (_rid(r.get("record_id")), _text(r.get("event_id"))) in published)]
        if not g:
            continue
        head = g[0]
        batches = {_text(r.get("batch")) for r in g}
        if len(batches) == 1 and next(iter(batches)):
            undo = ("batch", next(iter(batches)))
        elif len(g) == 1:
            undo = ("row", int(head["id"]))
        else:  # older lines folded by the minute: no one click to take back
            undo = None
        eids = list(dict.fromkeys(_text(r.get("event_id")) for r in g if _text(r.get("event_id"))))
        out.append({"id": int(head["id"]), "at": pd.Timestamp(head["at"]), "role": str(head.get("role") or ""),
                    "batch": _text(head.get("batch")),
                    "summary": (named_summary(_summary(g), eids, events_by_id, title_of) if events_by_id
                                else _summary(g)),
                    "table_name": str(head.get("table_name")),
                    "action": str(head.get("action") or ""), "event_id": eids[0] if eids else "", "event_ids": eids,
                    "rows": g, "count": len({_record(r) for r in g}),
                    "undo": undo, "by_admin": head.get("by_admin")})
    return out
