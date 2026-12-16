"""Export events as an iCalendar (.ics) file, wall-clock times in America/Denver."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from . import config as C

_VTIMEZONE = """BEGIN:VTIMEZONE
TZID:America/Denver
BEGIN:DAYLIGHT
TZOFFSETFROM:-0700
TZOFFSETTO:-0600
TZNAME:MDT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:-0600
TZOFFSETTO:-0700
TZNAME:MST
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
END:STANDARD
END:VTIMEZONE"""


def _escape(text: str) -> str:
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line: str) -> str:
    """Lines longer than 75 octets are folded (RFC 5545 §3.1)."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 74:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def to_ics(events: pd.DataFrame, cal_name: str = C.APP_NAME) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{C.ORG_NAME}//{C.APP_NAME}//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_escape(cal_name)}", "X-WR-TIMEZONE:America/Denver",
             *_VTIMEZONE.splitlines()]
    for ev in events.to_dict("records"):
        if pd.isna(ev["start"]) or pd.isna(ev["end"]):
            continue
        status_label = C.STATUSES.get(ev["status"], {}).get("label", ev["status"])
        summary = ev["title"] if ev["status"] == "confirmed" else f"[{status_label}] {ev['title']}"
        lines += ["BEGIN:VEVENT", f"UID:{_escape(ev['event_id'])}@nac-roundup", f"DTSTAMP:{stamp}"]
        if ev["all_day"]:
            lines += [f"DTSTART;VALUE=DATE:{ev['start']:%Y%m%d}", f"DTEND;VALUE=DATE:{ev['end']:%Y%m%d}"]
        else:
            lines += [f"DTSTART;TZID=America/Denver:{ev['start']:%Y%m%dT%H%M%S}",
                      f"DTEND;TZID=America/Denver:{ev['end']:%Y%m%dT%H%M%S}"]
        desc = [f"Status: {status_label}", f"Department: {ev['department']}", f"Type: {ev['event_type']}"]
        for label, key in (("Vehicles", "vehicles"), ("Equipment", "equipment")):
            items = ev.get(key) if isinstance(ev.get(key), list) else []
            if items:
                desc.append(f"{label if ev['source'] != 'equestrian_schedule' or key != 'equipment' else 'Horses'}: "
                            + ", ".join(items))
        if ev["notes"]:
            desc.append(ev["notes"])
        if ev["web_link"]:
            desc.append(f"Source: {ev['web_link']}")
        lines += [f"SUMMARY:{_escape(summary)}", f"LOCATION:{_escape(', '.join([ev['location'], *ev['rooms']]).strip(', '))}",
                  f"DESCRIPTION:{_escape(chr(10).join(desc))}",
                  f"STATUS:{'CANCELLED' if ev['status'] == 'cancelled' else ('CONFIRMED' if ev['status'] == 'confirmed' else 'TENTATIVE')}",
                  f"CATEGORIES:{_escape(ev['department'])}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
