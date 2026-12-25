# Copyright (c) 2026 William Minchin
"""
Lays out the graphs. The page's template draws them as SVG.

(Fava's own charts can only plot currencies, not budget lines.)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
import math

from .engine import PeriodResult

WIDTH = 900
HEIGHT = 260
LEFT, RIGHT, TOP, BOTTOM = 70, 10, 10, 25
MOST_LABELS = 12
# mid-tones, to show up on Fava's light and dark themes
COLOURS = (
    "#4c8bb8",
    "#d99a3d",
    "#5fa463",
    "#c0605f",
    "#8f79b8",
    "#3fa5a0",
    "#b8729e",
    "#8a8a4a",
)


@dataclass
class Mark:
    """One bar, or one point on a line."""

    x: float
    y: float
    label: str
    value: Decimal
    width: float = 0
    height: float = 0


@dataclass
class Series:
    """The marks that share a colour."""

    name: str
    colour: str
    marks: list[Mark] = field(default_factory=list)

    @property
    def path(self) -> str:
        """The marks as the ``points`` of an SVG ``polyline``."""
        return " ".join(f"{mark.x:.1f},{mark.y:.1f}" for mark in self.marks)


@dataclass
class Chart:
    """Everything needed to draw one graph."""

    title: str
    is_bars: bool
    series: list[Series]
    #: Height and value of each grid line.
    ticks: list[tuple[float, Decimal]]
    #: Position and text of each label along the bottom.
    labels: list[tuple[float, str]]
    width: int = WIDTH
    height: int = HEIGHT
    left: int = LEFT


def tick_values(low: Decimal, high: Decimal) -> list[Decimal]:
    """Round numbers that cover a range, about five of them."""
    if low == high:
        high = low + 1
    rough = (high - low) / 4
    size = Decimal(10) ** math.floor(rough.log10())
    step = next(size * n for n in (1, 2, 5, 10) if size * n >= rough)
    first, last = math.floor(low / step), math.ceil(high / step)
    return [step * n for n in range(first, last + 1)]


def _chart(
    title: str,
    is_bars: bool,
    labels: Sequence[str],
    data: dict[str, dict[int, Decimal]],
) -> Chart:
    """
    Lay out a graph.

    Args:
        title: Shown above it.
        is_bars: Draw bars instead of lines.
        labels: The periods along the bottom.
        data: For each series, the value at each index of ``labels`` it has.
    """
    values = [Decimal(), *(v for points in data.values() for v in points.values())]
    ticks = tick_values(min(values), max(values))
    low, high = ticks[0], ticks[-1]
    slot = (WIDTH - LEFT - RIGHT) / len(labels)

    def height_of(value: Decimal) -> float:
        share = float((value - low) / (high - low))
        return HEIGHT - BOTTOM - share * (HEIGHT - TOP - BOTTOM)

    zero = height_of(Decimal())
    bar = slot * 0.8 / max(len(data), 1)
    series = []
    for number, (name, points) in enumerate(data.items()):
        marks = []
        for index, value in points.items():
            y = height_of(value)
            x = LEFT + slot * (index + 0.5)
            if is_bars:
                x = LEFT + slot * (index + 0.1) + bar * number
                marks.append(
                    Mark(x, min(y, zero), labels[index], value, bar, abs(y - zero))
                )
            else:
                marks.append(Mark(x, y, labels[index], value))
        series.append(Series(name, COLOURS[number % len(COLOURS)], marks))

    every = math.ceil(len(labels) / MOST_LABELS)
    return Chart(
        title,
        is_bars,
        series,
        [(height_of(tick), tick) for tick in ticks],
        [
            (LEFT + slot * (index + 0.5), label)
            for index, label in enumerate(labels)
            if index % every == 0
        ],
    )


def charts(periods: Sequence[PeriodResult]) -> list[Chart]:
    """The graphs for some periods, oldest first."""
    if not periods:
        return []
    labels = [period.label.removeprefix("Week of ") for period in periods]
    totals = {
        name: {index: getattr(period, key) for index, period in enumerate(periods)}
        for name, key in (
            ("Income", "income"),
            ("Budgeted", "planned"),
            ("Spent", "spent"),
        )
    }
    result = [_chart("Income, budget and spending", True, labels, totals)]
    funds: dict[str, dict[int, Decimal]] = {}
    for index, period in enumerate(periods):
        for fund in period.funds:
            funds.setdefault(fund.line.name, {})[index] = fund.closing
    if funds:
        result.append(_chart("Fund balances", False, labels, funds))
    return result
