"""The Ski & Snowboard team's other sheets: volunteer shifts (front and back of house) and CE trainings.

Counts only. Volunteer sheets list people by name; Roundup keeps how many each shift needs and how many
have signed up, never who. The reader takes a CSV or an Excel export and keeps only the columns below
(matched case-insensitively, spaces or underscores alike); everything else, names included, is dropped
before anything is written.

**Shapes, TO CONFIRM with the Ski & Snowboard team once the real exports are in hand:**

- Volunteer shifts (`ski_volunteers.csv`): date, area (front of house / back of house), shift (AM, PM
  or Day), role, needed, filled. A sheet that lists one name per row instead of a count is counted:
  each row with a name in a name column is one filled spot, each row without is one open spot.
- CE trainings (`ski_ce_trainings.csv`): date, start, end, title, capacity, signed_up. A sign-up
  sheet with one name per row is counted the same way.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .. import config as C

VOLUNTEER_COLUMNS = ["date", "area", "shift", "role", "needed", "filled"]
CE_COLUMNS = ["date", "start", "end", "title", "capacity", "signed_up"]
AREAS = {"foh": "front of house", "front": "front of house", "front of house": "front of house",
         "boh": "back of house", "back": "back of house", "back of house": "back of house"}
_NAME_HEADS = re.compile(r"^(volunteer|name|first|last|participant|attendee|staff|instructor)", re.I)


def _key(text) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).strip().lower()).strip("_")


def _read_any(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        return pd.read_excel(path, dtype=str).fillna("")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _count_names(df: pd.DataFrame, group: list[str], total: str, have: str) -> pd.DataFrame:
    """One row per person -> one row per shift with how many spots and how many are filled."""
    name_cols = [c for c in df.columns if _NAME_HEADS.match(c)]
    filled = df[name_cols].apply(lambda r: any(str(v).strip() for v in r), axis=1) if name_cols else False
    df = df.assign(_spot=1, _filled=filled.astype(int) if name_cols else 0)
    out = df.groupby(group, as_index=False).agg(**{total: ("_spot", "sum"), have: ("_filled", "sum")})
    return out


def clean_volunteers(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.rename(columns=_key)
    df = df.rename(columns={"half": "shift", "position": "role", "job": "role", "location": "area",
                            "spots": "needed", "slots": "needed", "signed_up": "filled"})
    if "date" not in df.columns:
        return pd.DataFrame(columns=VOLUNTEER_COLUMNS)
    for col in ("area", "shift", "role"):
        if col not in df.columns:
            df[col] = ""
    if "needed" not in df.columns:
        df = _count_names(df, ["date", "area", "shift", "role"], "needed", "filled")
    elif "filled" not in df.columns:
        df["filled"] = 0
    out = df[VOLUNTEER_COLUMNS].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.date
    out = out.dropna(subset=["date"])
    out["area"] = out["area"].map(lambda a: AREAS.get(str(a).strip().lower(), str(a).strip().lower() or "front of house"))
    out["shift"] = out["shift"].astype(str).str.strip().str.upper().replace({"": "DAY", "ALL DAY": "DAY"})
    out["shift"] = out["shift"].map(lambda s: s.title() if s == "DAY" else s)
    for col in ("needed", "filled"):
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype(int)
    out["role"] = out["role"].astype(str).str.strip()
    return out.sort_values(["date", "area", "shift", "role"]).reset_index(drop=True)


def clean_ce(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.rename(columns=_key)
    df = df.rename(columns={"training": "title", "session": "title", "name_of_training": "title",
                            "spots": "capacity", "max": "capacity", "signups": "signed_up", "registered": "signed_up",
                            "start_time": "start", "end_time": "end"})
    if "date" not in df.columns or "title" not in df.columns:
        return pd.DataFrame(columns=CE_COLUMNS)
    for col in ("start", "end"):
        if col not in df.columns:
            df[col] = ""
    if "signed_up" not in df.columns:
        counted = _count_names(df, ["date", "start", "end", "title"], "_rows", "signed_up")
        cap = df.groupby(["date", "start", "end", "title"], as_index=False)["capacity"].first() \
            if "capacity" in df.columns else counted.assign(capacity=counted["_rows"])[["date", "start", "end", "title", "capacity"]]
        df = counted.drop(columns="_rows").merge(cap, on=["date", "start", "end", "title"], how="left")
    elif "capacity" not in df.columns:
        df["capacity"] = ""
    out = df[CE_COLUMNS].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.date
    out = out.dropna(subset=["date"])
    for col in ("capacity", "signed_up"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype("Int64")
    out["title"] = out["title"].astype(str).str.strip()
    return out.sort_values(["date", "start", "title"]).reset_index(drop=True)


def import_file(kind: str, src: Path) -> pd.DataFrame:
    raw = _read_any(src)
    return clean_volunteers(raw) if kind == "volunteers" else clean_ce(raw)


def load_volunteers(folder: Path) -> pd.DataFrame | None:
    """None when there's no export yet (the page then says what it needs)."""
    path = Path(folder) / C.SKI_VOLUNTEERS_FILE
    return clean_volunteers(pd.read_csv(path, dtype=str, keep_default_na=False)) if path.exists() else None


def load_ce(folder: Path) -> pd.DataFrame | None:
    path = Path(folder) / C.SKI_CE_FILE
    return clean_ce(pd.read_csv(path, dtype=str, keep_default_na=False)) if path.exists() else None
