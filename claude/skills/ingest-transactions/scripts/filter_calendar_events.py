#!/usr/bin/env python3
"""
Shrink Google Calendar `list_events` results to what ingestion needs, as JSON.

Usage:
    filter_calendar_events.py EVENTS.json [EVENTS.json ...]

`EVENTS.json` is a saved `list_events` result (`{"events": [...]}`). Prints one
object per event with `date` and `start_time` (in the time zone the event was
created in, which is where it happened, not the calendar's display time zone),
`end_date` (the last day, only when it is a later day), `summary`, and
`location`, sorted by start. Cancelled events and descriptions are left out.
"""

from __future__ import annotations

import json
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, NotRequired, TypedDict
from zoneinfo import ZoneInfo

from common import write_json

STATUS_CANCELLED = "cancelled"


class Event(TypedDict):
    """
    A calendar event reduced to what ingestion needs.

    Attributes:
        date: The first day, in the time zone the event was created in.
        start_time: The local `HH:MM` start time, unless the event is all day.
        end_date: The last day, when later than `date`.
        summary: The event's title.
        location: The event's location, usually a Google Maps name.
    """

    date: str
    start_time: NotRequired[str]
    end_date: NotRequired[str]
    summary: str
    location: str


def convert_to_local(moment: dict[str, Any]) -> datetime | None:
    """
    Convert an event's start or end to the time zone it was created in.

    Args:
        moment: The start or end from `list_events`.

    Returns:
        The local time, or `None` for an all-day event.
    """
    if "dateTime" not in moment:
        return None
    instant = datetime.fromisoformat(moment["dateTime"])
    time_zone = moment.get("timeZone")
    return instant.astimezone(ZoneInfo(time_zone)) if time_zone else instant


def summarize_event(raw: dict[str, Any]) -> Event:
    """
    Reduce an event from `list_events` to what ingestion needs.

    Args:
        raw: The event from `list_events`.

    Returns:
        The reduced event.
    """
    start, end = convert_to_local(raw["start"]), convert_to_local(raw["end"])
    if start and end:
        first_day, last_day = start.date(), end.date()
    else:
        first_day = date.fromisoformat(raw["start"]["date"])
        last_day = date.fromisoformat(raw["end"]["date"]) - timedelta(days=1)
    event: Event = {
        "date": first_day.isoformat(),
        "summary": raw.get("summary", ""),
        "location": raw.get("location", ""),
    }
    if start:
        event["start_time"] = f"{start:%H:%M}"
    if last_day > first_day:
        event["end_date"] = last_day.isoformat()
    return event


def main() -> None:
    """Print the events in the saved results, sorted by start."""
    parser = ArgumentParser(
        description=__doc__,
        formatter_class=RawDescriptionHelpFormatter,
    )
    parser.add_argument("results", nargs="+", type=Path)
    arguments = parser.parse_args()
    write_json(
        sorted(
            (
                summarize_event(raw)
                for path in arguments.results
                for raw in json.loads(path.read_text()).get("events", [])
                if raw.get("status") != STATUS_CANCELLED
            ),
            key=lambda event: (event["date"], event.get("start_time", "")),
        )
    )


if __name__ == "__main__":
    main()
