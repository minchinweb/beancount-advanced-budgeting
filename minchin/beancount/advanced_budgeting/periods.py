# Copyright (c) 2026 William Minchin
"""Splits the calendar into weeks, months or years."""

from __future__ import annotations

import datetime

CADENCES = ("weekly", "monthly", "annual")


def period_start(date: datetime.date, cadence: str) -> datetime.date:
    """The first day of the period a date is in. Weeks start on Monday."""
    if cadence == "weekly":
        return date - datetime.timedelta(days=date.weekday())
    if cadence == "annual":
        return date.replace(month=1, day=1)
    return date.replace(day=1)


def next_period(start: datetime.date, cadence: str) -> datetime.date:
    """The first day of the period after the one that starts on ``start``."""
    if cadence == "weekly":
        return start + datetime.timedelta(days=7)
    if cadence == "annual":
        return datetime.date(start.year + 1, 1, 1)
    return datetime.date(start.year + start.month // 12, start.month % 12 + 1, 1)


def periods_through(start: datetime.date, date: datetime.date, cadence: str) -> int:
    """Count the periods from the one starting on ``start`` to the one with ``date``."""
    count = 0
    while start <= date:
        count += 1
        start = next_period(start, cadence)
    return count


def period_label(start: datetime.date, cadence: str) -> str:
    """A short name for a period, e.g. ``2026-03``."""
    if cadence == "weekly":
        return f"Week of {start}"
    return start.strftime("%Y" if cadence == "annual" else "%Y-%m")


def anniversary(due: datetime.date, year: int) -> datetime.date:
    """The same day in another year; February 29 becomes the 28th if need be."""
    try:
        return due.replace(year=year)
    except ValueError:
        return due.replace(year=year, day=28)


def yearly_cycle(
    due: datetime.date | None, start: datetime.date, cadence: str
) -> tuple[datetime.date, datetime.date]:
    """
    Find the year that a period belongs to, for a bill due once a year.

    A year runs from the period after one due date to the period with the next.

    Args:
        due: Any one of the due dates. Without one, it's December 31.
        start: The first day of the period.
        cadence: How long periods are.

    Returns:
        The first day of the year, and the next due date.
    """
    due = due or datetime.date(start.year, 12, 31)
    year = start.year
    if anniversary(due, year) < start:
        year += 1
    previous = anniversary(due, year - 1)
    return next_period(period_start(previous, cadence), cadence), anniversary(due, year)
