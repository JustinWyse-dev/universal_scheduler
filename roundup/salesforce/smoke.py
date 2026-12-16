"""Smoke test for live mode, run by NAC's Salesforce admin or IT Lead on the approved host. Never by Claude.

    .\\.venv\\Scripts\\python.exe -m roundup.salesforce.smoke

Reads each source once and prints only counts and "as of" times: no names, no records. It refuses
(and connects to nothing) unless live mode is allowed on this computer; see settings.live_refusal.
"""
from __future__ import annotations

import sys

from .. import data
from .gateway import SalesforceReader
from .settings import live_connections, live_refusal, live_window
from .mapping import load_mapping


def run(reader: SalesforceReader, today) -> list[str]:
    start, end = live_window(today)
    lines = [f"Window: {start} to {end}"]
    reader.offerings(start, end)
    reader.lodge_stays(start, end)
    reader.group_estimates(start, end)
    reader.gomeddo_reservations(start, end)
    reader.gomeddo_resources()
    occ = reader.volunteer_occurrences(start, end)
    reader.volunteer_signup_counts([o.get("Id") for o in occ if o.get("Id")])
    for st in reader.status().values():
        lines.append(f"{'OK ' if st.ok else '⚠  '} {st.label}: {st.rows} rows, as of {st.as_of or 'never'}"
                     + (f" ({st.message})" if st.message else ""))
    return lines


def main() -> int:
    why = live_refusal("real")
    if why:
        print(f"Live mode can't run here: {why}. Nothing was sent.")
        return 2
    from .live import LiveReader
    reader = LiveReader(load_mapping(), live_connections())
    for line in run(reader, data.mountain_today()):
        print(line)
    return 0 if all(s.ok for s in reader.status().values()) else 1


if __name__ == "__main__":
    sys.exit(main())
