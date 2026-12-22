"""Which Salesforce backend runs, and the guard that keeps live mode off where it must be off.

Live mode refuses to start:
- in sample mode (the public demo and anything on invented data),
- on Streamlit Community Cloud (*.streamlit.app), which may only ever show sample data,
- without its secrets (SF_DOMAIN, SF_CLIENT_ID, SF_CLIENT_SECRET in the host's environment or its
  .streamlit/secrets.toml),
- with SF_AUTH = "as_user" until Entra sign-in exists.
When it refuses, Roundup reads the snapshot instead and says why on About the data.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

from .. import config as C
from .live import Connection, LiveReader, SalesforceHttp
from .mapping import load_mapping
from .sample import SampleReader
from .snapshot import SnapshotReader

SECRET_NAMES = ("SF_DOMAIN", "SF_CLIENT_ID", "SF_CLIENT_SECRET")
HANDSON_SECRET_NAMES = ("SF_HANDSON_DOMAIN", "SF_HANDSON_CLIENT_ID", "SF_HANDSON_CLIENT_SECRET")


class LiveModeRefused(RuntimeError):
    pass


def sf_mode(data_mode: str) -> str:
    """SF_MODE if set, otherwise what DATA_MODE implies: sample -> sample, real -> snapshot."""
    if C.SF_MODE in ("sample", "snapshot", "live"):
        return C.SF_MODE
    return "sample" if data_mode == "sample" else "snapshot"


def _request_host() -> str:
    try:
        import streamlit as st
        return str(st.context.headers.get("host", "") or "")
    except Exception:  # noqa: BLE001 - no Streamlit session (tests, command line)
        return ""


def on_streamlit_cloud() -> bool:
    root = str(C.ROOT).replace("\\", "/")
    return (root.startswith("/mount/src") or os.environ.get("HOSTNAME", "") == "streamlit"
            or _request_host().split(":")[0].endswith(".streamlit.app"))


def secret(name: str) -> str:
    """A setting from the host's environment, or from .streamlit/secrets.toml on that host."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    try:
        import streamlit as st
        return str(st.secrets.get(name, "") or "").strip()
    except Exception:  # noqa: BLE001 - no secrets file, or no Streamlit at all
        return ""


def missing_secrets() -> list[str]:
    return [n for n in SECRET_NAMES if not secret(n)]


def live_refusal(data_mode: str) -> str:
    """Why live mode can't start here, in plain words; "" when it may."""
    if data_mode == "sample":
        return "the app is in sample mode, which never reads real Salesforce data"
    if on_streamlit_cloud():
        return "this is the public Streamlit copy, which may only show sample data"
    if C.SF_AUTH == "as_user":
        return "reading as each signed-in user needs Microsoft sign-in, which isn't built yet"
    if C.SF_AUTH != "integration":
        return f"SF_AUTH is '{C.SF_AUTH}'; it must be 'integration' or 'as_user'"
    missing = missing_secrets()
    if missing:
        return "its settings aren't on this computer (" + ", ".join(missing) + ")"
    return ""


def live_connections() -> dict[str, SalesforceHttp]:
    main = SalesforceHttp(Connection("main", *(secret(n) for n in SECRET_NAMES)))
    conns = {"main": main}
    if all(secret(n) for n in HANDSON_SECRET_NAMES):
        conns["handson"] = SalesforceHttp(Connection("handson", *(secret(n) for n in HANDSON_SECRET_NAMES)))
    return conns


def get_reader(data_mode: str, folder: Path, as_of: str = ""):
    """(reader, messages). Sample mode always uses the committed example mapping."""
    mode = sf_mode(data_mode)
    messages: list[str] = []
    if mode == "live":
        why = live_refusal(data_mode)
        if not why:
            return LiveReader(load_mapping(), live_connections()), messages
        messages.append(f"Live Salesforce reading is off: {why}. Showing the "
                        f"{'sample records' if data_mode == 'sample' else 'snapshot'} instead.")
        mode = "sample" if data_mode == "sample" else "snapshot"
    if mode == "sample":
        # Sample data: the records in the sample folder given (data/sample/, or its copy moved to follow today), as
        # of the sample's "as of" (`as_of`: midnight today, data.load_snapshot). Asked for with real data, the
        # committed records keep their own.
        where = Path(folder) / "salesforce" if data_mode == "sample" else C.SF_SAMPLE_DIR
        return SampleReader(where, load_mapping(prefer_private=False),
                            as_of=as_of if data_mode == "sample" else ""), messages
    return SnapshotReader(folder, load_mapping(), as_of), messages


def live_window(today: date) -> tuple[date, date]:
    return today - timedelta(days=C.REFRESH_DAYS_BACK), today + timedelta(days=C.REFRESH_DAYS_AHEAD)
