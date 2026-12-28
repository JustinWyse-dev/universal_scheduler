"""The rules catalog (`roundup/rules_catalog.toml`): every check, its settings, where they come from
and which role may approve an exception; the allowed double-bookings; equipment pools; mini-pilots; the
check-offs each kind of ski lesson needs (`ski_checkoffs`); and the closed days (`red_days`, `full_lodge_days`).

The catalog holds NAC's defaults. A rule changed on the Conflicts page (store table `rule_settings`,
turned into a dict by `roundup/rulesettings.py`) is laid over them with `using(...)` for one block of
code, or `activate(...)` for the rest of one Streamlit run. The changes are kept in Roundup's store, so
everyone who uses that store gets them (every user of the real one; everyone on the shared demo). The
context variable only keeps one run's rules from mixing with another run going at the same time, and
the cached load every session shares (`ui._load`) always runs NAC's defaults.

This module imports nothing from Roundup, so `config.py` can read its numbers from here.
"""
from __future__ import annotations

import contextvars
import json
import re
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

PATH = Path(__file__).resolve().parent / "rules_catalog.toml"
SEVERITIES = ("conflict", "check")
STATUSES = ("confirmed", "TO CONFIRM")

# rule id -> {"enabled": bool, "severity": "conflict" | "check" | "", "settings": {key: value}}; only rules
# changed from the catalog are in it. Empty: the catalog as written.
_OVERRIDES: contextvars.ContextVar[dict] = contextvars.ContextVar("roundup_rule_overrides", default={})


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    description: str
    programs: tuple[str, ...]
    severity: str
    source: str
    exception_approver: str
    status: str
    settings: dict = field(default_factory=dict)
    settings_in_config: tuple[str, ...] = ()
    label: str = ""  # the short code shown before the name ("AUD-01", "SKI-PREF-01"); "" for most rules
    # The rule as the Rules tab reads it, a setting's key in braces where its number goes ("Flag hourly staff booked
    # more than {hourly_max} hours in a week."); "" for a rule with nothing to set (sentence() then gives its
    # description). Plain words: no code and no ski label inside it.
    sentence: str = ""


class Part(NamedTuple):
    """One piece of a rule's sentence (sentence()): kind "text" with its words, or "setting" with a setting's key."""
    kind: str
    value: str


@dataclass(frozen=True)
class Allowed:
    id: str
    rule: str
    description: str
    first_types: tuple[str, ...]
    second_types: tuple[str, ...]
    approver: str
    source: str
    status: str


@dataclass(frozen=True)
class Pool:
    name: str
    count: int
    programs: tuple[str, ...]
    draw: str | int
    default_draw: int
    status: str


@dataclass(frozen=True)
class Pilot:
    department: str
    goal: str
    checks_off: tuple[str, ...]
    status: str


@lru_cache(maxsize=4)
def _raw(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def raw(path: Path | None = None) -> dict:
    return _raw(str(path or PATH))


def rules(path: Path | None = None) -> dict[str, Rule]:
    out = {}
    for r in raw(path).get("rule", []):
        out[r["id"]] = Rule(r["id"], r["name"], r.get("description", ""), tuple(r.get("programs", ["*"])),
                            r.get("severity", "conflict"), r.get("source", ""), r.get("exception_approver", ""),
                            r.get("status", "TO CONFIRM"), dict(r.get("settings", {})),
                            tuple(r.get("settings_in_config", [])), str(r.get("label", "")),
                            str(r.get("sentence", "")).strip())
    return out


def rule(rule_id: str) -> Rule | None:
    return rules().get(rule_id)


PLACEHOLDER = re.compile(r"\{(\w+)\}")


def sentence_parts(text: str) -> list[Part]:
    """'Flag ... than {hourly_max} hours ...' -> [Part("text", "Flag ... than "), Part("setting", "hourly_max"),
    Part("text", " hours ...")]. Empty text pieces are left out."""
    out, at = [], 0
    for m in PLACEHOLDER.finditer(text):
        if m.start() > at:
            out.append(Part("text", text[at:m.start()]))
        out.append(Part("setting", m.group(1)))
        at = m.end()
    if at < len(text):
        out.append(Part("text", text[at:]))
    return out


def sentence(rule_id: str, path: Path | None = None) -> list[Part]:
    """A rule as the Rules tab reads it, in parts: its text pieces and, where a number goes, the setting's key, so
    the page can put a box there. A rule with no sentence of its own reads as its description (no settings in it);
    [] for a rule the catalog doesn't have."""
    r = rules(path).get(rule_id)
    if r is None:
        return []
    return sentence_parts(r.sentence) if r.sentence else [Part("text", r.description)] if r.description else []


def numeric(value) -> bool:
    """Is a setting a number (a count, hours, a range or a number per season), so its rule needs a sentence?"""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, (list, tuple)):
        return bool(value) and all(numeric(x) for x in value)
    if isinstance(value, dict):
        return bool(value) and all(numeric(x) for x in value.values())
    return False


@contextmanager
def using(overrides: dict | None):
    """Rules as changed on the Conflicts page (`rulesettings.overrides(plans)`) for the code inside;
    None or {} means NAC's defaults. Nested blocks restore the outer value on the way out."""
    token = _OVERRIDES.set(dict(overrides or {}))
    try:
        yield
    finally:
        _OVERRIDES.reset(token)


def activate(overrides: dict | None) -> None:
    """The same for the rest of this run (ui.context() calls it once per Streamlit script run with the
    changes in that run's store; each script thread has its own context, so one run never sees another's)."""
    _OVERRIDES.set(dict(overrides or {}))


def overrides() -> dict:
    """The changes in effect here ({} = NAC's defaults)."""
    return _OVERRIDES.get()


def overrides_key(found: dict | None = None) -> str:
    """The changes in effect as stable text: part of a cache key for anything that runs the rules."""
    found = overrides() if found is None else found
    slim = {rid: {k: o.get(k) for k in ("enabled", "severity", "settings")} for rid, o in found.items()}
    return json.dumps(slim, sort_keys=True, default=str) if slim else ""


def default_setting(rule_id: str, key: str, default=None):
    """One setting as the catalog has it (NAC's default), whatever was changed on the Conflicts page."""
    r = rule(rule_id)
    return r.settings.get(key, default) if r else default


def setting(rule_id: str, key: str, default=None):
    """One setting of one rule: a change saved on the Conflicts page first, else the catalog's."""
    changed = (_OVERRIDES.get().get(rule_id) or {}).get("settings") or {}
    if key in changed:
        return changed[key]
    return default_setting(rule_id, key, default)


def state(rule_id: str) -> dict:
    """The rule as it runs now: {"enabled", "severity", "settings", "changed"} ("changed" is True when
    anything differs from the catalog)."""
    r = rule(rule_id)
    o = _OVERRIDES.get().get(rule_id) or {}
    settings = dict(r.settings) if r else {}
    settings.update(o.get("settings") or {})
    severity = o.get("severity") or (r.severity if r else "conflict")
    return {"enabled": bool(o.get("enabled", True)), "severity": severity, "settings": settings,
            "changed": bool(o)}


def allowed(path: Path | None = None) -> list[Allowed]:
    return [Allowed(a["id"], a["rule"], a.get("description", ""), tuple(a.get("first_types", [])),
                    tuple(a.get("second_types", [])), a.get("approver", ""), a.get("source", ""),
                    a.get("status", "TO CONFIRM")) for a in raw(path).get("allowed", [])]


def pools(path: Path | None = None) -> list[Pool]:
    return [Pool(p["name"], int(p["count"]), tuple(p.get("programs", [])), p.get("draw", "booked"),
                 int(p.get("default_draw", 1)), p.get("status", "TO CONFIRM")) for p in raw(path).get("pool", [])]


def pilots(path: Path | None = None) -> list[Pilot]:
    return [Pilot(p["department"], p.get("goal", ""), tuple(p.get("checks_off", [])), p.get("status", "TO CONFIRM"))
            for p in raw(path).get("pilot", [])]


def checks_off() -> dict[str, set[str]]:
    """Department -> rule ids turned off for its bookings during its pilot."""
    return {p.department: set(p.checks_off) for p in pilots() if p.checks_off}


def ski_checkoffs(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """[[ski_checkoff]]: a ski lesson's discipline (a generic term, never a person's) -> the check-offs that let an
    instructor teach it, any one of them. A discipline that isn't here has no mapping: Roundup can't check it, and
    never counts that as a pass (roundup/skicover.py)."""
    return {str(t.get("discipline", "")): tuple(str(c) for c in t.get("checkoffs", []))
            for t in raw(path).get("ski_checkoff", [])}


def _days(table: str, path: Path | None = None) -> dict[str, str]:
    return {str(t.get("date", "")).strip(): str(t.get("name", "")).strip() for t in raw(path).get(table, [])}


def red_days(path: Path | None = None) -> dict[str, str]:
    """[[red_day]]: the days the center is closed, "MM-DD" (every year) or "YYYY-MM-DD" -> what the day is
    ("Christmas Day"). config.RED_DAYS; Booking skips them and says why (rules.closed_days)."""
    return _days("red_day", path)


def full_lodge_days(path: Path | None = None) -> dict[str, str]:
    """[[full_lodge_day]]: the days the lodge has no room for an overnight group, as red_days. config.FULL_LODGE_DAYS."""
    return _days("full_lodge_day", path)


def day_key_ok(key: str) -> bool:
    """True for "MM-DD" (a day of every year, Feb 29 included) or "YYYY-MM-DD"."""
    text = f"2000-{key}" if len(key) == 5 else key
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return len(text) == 10


def problems(path: Path | None = None, roles: list[str] | None = None, rule_ids: list[str] | None = None) -> list[str]:
    """What's wrong with the catalog, in words ([] when it's sound)."""
    out = []
    found = rules(path)
    for table in ("red_day", "full_lodge_day"):
        keys = []
        for t in raw(path).get(table, []):
            key = str(t.get("date", "")).strip()
            keys.append(key)
            if not day_key_ok(key):
                out.append(f"{table} {key or '(no date)'}: date must be MM-DD or YYYY-MM-DD")
            if not str(t.get("name", "")).strip():
                out.append(f"{table} {key}: no name (say what the day is)")
            if t.get("status", "TO CONFIRM") not in STATUSES:
                out.append(f"{table} {key}: status {t.get('status')!r} must be one of {', '.join(STATUSES)}")
        out += [f"{table} {k}: listed twice" for k in sorted({k for k in keys if keys.count(k) > 1})]
    for r in found.values():
        if r.severity not in SEVERITIES:
            out.append(f"{r.id}: severity {r.severity!r} must be one of {', '.join(SEVERITIES)}")
        if r.status not in STATUSES:
            out.append(f"{r.id}: status {r.status!r} must be one of {', '.join(STATUSES)}")
        if not r.source:
            out.append(f"{r.id}: no source document")
        if roles is not None and r.exception_approver not in roles:
            out.append(f"{r.id}: the approver must be a role ({r.exception_approver!r} isn't one)")
        if r.sentence:
            out += [f"{r.id}: the sentence names {key!r}, which isn't one of its settings"
                    for key in PLACEHOLDER.findall(r.sentence) if key not in r.settings]
            if "{" in PLACEHOLDER.sub("", r.sentence) or "}" in PLACEHOLDER.sub("", r.sentence):
                out.append(f"{r.id}: the sentence has a brace that isn't around a setting's key")
        elif any(numeric(v) for v in r.settings.values()):
            out.append(f"{r.id}: a rule with a number to set needs a sentence")
    labels = [r.label for r in found.values() if r.label]
    out += [f"label {x!r} is used by more than one rule" for x in sorted({x for x in labels if labels.count(x) > 1})]
    seen: set[str] = set()
    for t in raw(path).get("ski_checkoff", []):
        term = str(t.get("discipline", "")).strip()
        if not term:
            out.append("ski_checkoff: a table with no discipline")
        elif term.casefold() in seen:
            out.append(f"ski_checkoff {term}: listed twice")
        seen.add(term.casefold())
        checkoffs = t.get("checkoffs")
        if not isinstance(checkoffs, list) or not checkoffs or not all(str(c).strip() for c in checkoffs):
            out.append(f"ski_checkoff {term}: checkoffs must be a list of at least one check-off")
        if t.get("status", "TO CONFIRM") not in STATUSES:
            out.append(f"ski_checkoff {term}: status {t.get('status')!r} must be one of {', '.join(STATUSES)}")
    for a in allowed(path):
        if a.rule not in found:
            out.append(f"allowed {a.id}: no rule {a.rule!r}")
        if roles is not None and a.approver not in roles:
            out.append(f"allowed {a.id}: the approver must be a role")
    for p in pools(path):
        if p.count < 1:
            out.append(f"pool {p.name}: count must be at least 1")
    for p in pilots(path):
        for c in p.checks_off:
            if c not in found:
                out.append(f"pilot {p.department}: no rule {c!r} to turn off")
    if rule_ids is not None:
        out += [f"{rid}: missing from the catalog" for rid in rule_ids if rid not in found]
        out += [f"{rid}: in the catalog but Roundup has no such check" for rid in found if rid not in rule_ids]
    return out
