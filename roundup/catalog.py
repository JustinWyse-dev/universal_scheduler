"""The rules catalog (`roundup/rules_catalog.toml`): every check, its settings, where they come from
and which role may approve an exception; the allowed double-bookings; equipment pools; mini-pilots.

This module imports nothing from Roundup, so `config.py` can read its numbers from here.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parent / "rules_catalog.toml"
SEVERITIES = ("conflict", "check")
STATUSES = ("confirmed", "TO CONFIRM")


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
                            tuple(r.get("settings_in_config", [])))
    return out


def rule(rule_id: str) -> Rule | None:
    return rules().get(rule_id)


def setting(rule_id: str, key: str, default=None):
    """One setting of one rule (the catalog is the place to change it)."""
    r = rule(rule_id)
    return r.settings.get(key, default) if r else default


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


def problems(path: Path | None = None, roles: list[str] | None = None, rule_ids: list[str] | None = None) -> list[str]:
    """What's wrong with the catalog, in words ([] when it's sound)."""
    out = []
    found = rules(path)
    for r in found.values():
        if r.severity not in SEVERITIES:
            out.append(f"{r.id}: severity {r.severity!r} must be one of {', '.join(SEVERITIES)}")
        if r.status not in STATUSES:
            out.append(f"{r.id}: status {r.status!r} must be one of {', '.join(STATUSES)}")
        if not r.source:
            out.append(f"{r.id}: no source document")
        if roles is not None and r.exception_approver not in roles:
            out.append(f"{r.id}: the approver must be a role ({r.exception_approver!r} isn't one)")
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
