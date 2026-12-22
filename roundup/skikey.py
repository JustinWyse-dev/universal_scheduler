"""Participant keys: how a ski booking in Salesforce and a lesson on the ski sheet are known to be the same person's,
without either side keeping the person's name.

- `normalize(name)`: the name as both sides are compared: accents dropped (NFKD), case folded, hyphens and
  apostrophes read as spaces, runs of spaces as one. "José O'Neil-Smith" and "jose o neil smith" are one name.
- `key(name)`: the first 16 hex characters of an HMAC-SHA256 of the normalized name, under the secret this host
  keeps in its environment (ROUNDUP_MATCH_KEY). "" when the secret isn't set or lesson-by-lesson matching is off
  (config.SKI_AUDIT_PARTICIPANTS), so with matching off no key is ever made. The secret is read each time (never
  kept, logged or printed), and a key can't be turned back into a name without it.
- `combined(names)`: one lesson for several people (a sheet cell naming two, a group booking's participants):
  their keys sorted and joined by "+", so both sides key the same people alike.
- `initials(name)`: the ski sheet's own masking ("Jo Smith" -> "J.S."), the only part of a name that is kept.

Names stay in memory: the readers (roundup/sources/ski.py for the sheet, roundup/salesforce/ski_bookings.py for
the daily log) turn each one into its key and initials as they read it, and write only those. Two people with one
name share a key, and so do the same person's AM and PM lessons: the Audit pairs on the day and half too
(roundup/skiaudit.py). The sample uses invented keys ("s-0001" ...), the same on both sides.

Only config and the standard library are imported here.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import unicodedata

from . import config as C

SECRET = "ROUNDUP_MATCH_KEY"  # the environment variable that holds the host's secret (its name only)
KEY_LENGTH = 16
# Hyphens, dashes and apostrophes (straight and curly): "Mary-Jo", "O'Neil" and "O’Neil" read as two words.
_JOINERS = re.compile(r"[-\u2010\u2011\u2012\u2013\u2014\u2015'\u2018\u2019\u02bc`\u00b4]")


def normalize(name) -> str:
    """'  José  O’Neil-Smith ' -> 'jose o neil smith'."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = _JOINERS.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _secret() -> bytes:
    if not C.SKI_AUDIT_PARTICIPANTS:
        return b""
    return os.environ.get(SECRET, "").strip().encode("utf-8")


def enabled() -> bool:
    """Whether keys are made here: matching is on and the host has its secret (never says what it is)."""
    return bool(_secret())


def key(name) -> str:
    """The participant key for a name, or "" (no secret on this host, matching off, or no name)."""
    secret = _secret()
    text = normalize(name)
    if not secret or not text:
        return ""
    return hmac.new(secret, text.encode("utf-8"), hashlib.sha256).hexdigest()[:KEY_LENGTH]


def join_keys(keys) -> str:
    """Several people's keys as one: each once, sorted and joined by "+" ("" when there is none, or one is "")."""
    keys = list(keys)
    return "+".join(sorted(set(keys))) if keys and all(keys) else ""


def combined(names) -> str:
    """One lesson's key when it is for several people (a sheet cell naming two, a group booking with its participant
    rows): their keys, each once, sorted and joined by "+", so the sheet and Salesforce key the same people alike
    whatever order they list them in. One name gives its own key; "" when there is no name or no key."""
    return join_keys(key(n) for n in names if normalize(n))


def initials(name) -> str:
    """'Jo Smith' -> 'J.S.': the first letter of each word, as the ski sheet masks a participant."""
    return "".join(w[0].upper() + "." for w in str(name or "").split() if w[:1].isalpha())
