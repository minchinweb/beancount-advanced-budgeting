# Copyright (c) 2026 William Minchin
"""
Lays out the graphs. The page's template draws them as SVG.

(Fava's own charts can only plot currencies, not budget lines.)
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
import math

from beancount.core.amount import Amount

from .engine import LineResult, PeriodResult

WIDTH = 900
HEIGHT = 260
FUND_HEIGHT = 200
LEFT, RIGHT, TOP, BOTTOM = 70, 10, 10, 25
MOST_LABELS = 12
MOST_DIFFERENCE = 5  # times as large, before the small ones need a close-up
# mid-tones, to show up on Fava's light and dark themes
BLUE, ORANGE, GREEN = "#4c8bb8", "#d99a3d", "#5fa463"
RED, PURPLE, GREY = "#c0605f", "#8f79b8", "#8a8a8a"

#: The value at each index along the bottom.
Points = dict[int, Decimal]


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
    """Values that share a colour."""

    name: str
    colour: str
    points: Points
    #: ``"line"``, ``"dashes"``, or ``"bars"``, which stack up and down from zero.
    style: str = "line"
    marks: list[Mark] = field(default_factory=list)

    @property
    def path(self) -> str:
        """The marks as the ``points`` of an SVG ``polyline``."""
        return " ".join(f"{mark.x:.1f},{mark.y:.1f}" for mark in self.marks)

    @property
    def size(self) -> Decimal:
        """How far from zero it gets."""
        return max((abs(value) for value in self.points.values()), default=Decimal())


@dataclass
class Chart:
    """Everything needed to draw one graph."""

    title: str
    series: list[Series]
    #: Height and value of each grid line.
    ticks: list[tuple[float, Decimal]]
    #: Position and text of each label along the bottom.
    labels: list[tuple[float, str]]
    height: int = HEIGHT
    width: int = WIDTH
    left: int = LEFT
    #: Where the drawing starts and ends; a close-up has more beyond it.
    top: int = TOP
    bottom: int = BOTTOM


@dataclass
class FundCharts:
    """The graphs for one fund: all of it, after any close-ups."""

    name: str
    #: What a target fund has saved, including what's been spent, and its target.
    saved: Decimal | None
    target: Decimal | None
    #: The target as written, if it's in another currency.
    foreign_target: Amount | None
    charts: list[Chart]


def tick_values(low: Decimal, high: Decimal) -> list[Decimal]:
    """Round numbers that cover a range, about five of them."""
    if low == high:
        high = low + 1
    rough = (high - low) / 4
    size = Decimal(10) ** math.floor(rough.log10())
    step = next(size * n for n in (1, 2, 5, 10) if size * n >= rough)
    first, last = math.floor(low / step), math.ceil(high / step)
    return [step * n for n in range(first, last + 1)]


def _stack(series: Iterable[Series]) -> dict[str, dict[int, tuple[Decimal, Decimal]]]:
    """Where each bar starts and ends: stacked away from zero, in both directions."""
    ends: dict[tuple[int, bool], Decimal] = {}
    stacked: dict[str, dict[int, tuple[Decimal, Decimal]]] = {}
    for item in series:
        stacked[item.name] = {}
        for index, value in item.points.items():
            if value:
                start = ends.get((index, value > 0), Decimal())
                ends[index, value > 0] = start + value
                stacked[item.name][index] = (start, start + value)
    return stacked


def _chart(
    title: str,
    labels: Sequence[str],
    data: Sequence[Series],
    height: int = HEIGHT,
    most: Decimal | None = None,
) -> Chart:
    """
    Lay out a graph.

    Args:
        title: Shown above it.
        labels: The periods along the bottom.
        data: What to draw, without its marks. Later ones go on top.
        height: Of the whole graph.
        most: For a close-up, how far from zero to go, either way.
    """
    bars = _stack(series for series in data if series.style == "bars")
    values = [Decimal()]
    for series in data:
        if series.style == "bars":
            values += [end for _, end in bars[series.name].values()]
        else:
            values += series.points.values()
    low, high = min(values), max(values)
    if most is not None:
        low, high = max(low, -most), min(high, most)
    ticks = tick_values(low, high)
    low, high = ticks[0], ticks[-1]
    slot = (WIDTH - LEFT - RIGHT) / len(labels)

    def height_of(value: Decimal) -> float:
        share = float((value - low) / (high - low))
        return height - BOTTOM - share * (height - TOP - BOTTOM)

    drawn = []
    for series in data:
        marks = []
        for index, value in series.points.items():
            middle = LEFT + slot * (index + 0.5)
            if series.style != "bars":
                marks.append(Mark(middle, height_of(value), labels[index], value))
            elif value:
                ys = sorted(height_of(end) for end in bars[series.name][index])
                width = slot * 0.6
                x = middle - width / 2
                marks.append(Mark(x, ys[0], labels[index], value, width, ys[1] - ys[0]))
        drawn.append(replace(series, marks=marks))

    every = math.ceil(len(labels) / MOST_LABELS)
    return Chart(
        title,
        drawn,
        [(height_of(tick), tick) for tick in ticks],
        [
            (LEFT + slot * (index + 0.5), label)
            for index, label in enumerate(labels)
            if index % every == 0
        ],
        height,
    )


def _labels(periods: Sequence[PeriodResult]) -> list[str]:
    return [period.label.removeprefix("Week of ") for period in periods]


def charts(periods: Sequence[PeriodResult]) -> list[Chart]:
    """The graphs of the whole budget, for some periods, oldest first."""
    if not periods:
        return []
    totals = [
        Series(name, colour, {i: getattr(p, key) for i, p in enumerate(periods)})
        for name, key, colour in (
            ("Income", "income", BLUE),
            ("Budgeted", "planned", ORANGE),
            ("Spent", "spent", GREEN),
        )
    ]
    return [_chart("Income, budget and spending", _labels(periods), totals)]


def _scales(series: Iterable[Series]) -> list[Decimal]:
    """
    How far from zero each copy of a graph should go, smallest first.

    Everything is easy to see on at least one of them.
    """
    scales: list[Decimal] = []
    for size in sorted({item.size for item in series if item.size}, reverse=True):
        if not scales or size * MOST_DIFFERENCE < scales[0]:
            scales.insert(0, size)
    return scales


def fund_charts(periods: Sequence[PeriodResult]) -> list[FundCharts]:
    """
    The graphs for each fund: its balance and target, and what went in and out.

    It's all on one graph, to see how it lines up. A balance can be hundreds of times
    the deposits, so if some of it would be too small to see, close-ups of the same
    graph come first.

    Args:
        periods: The periods to show, oldest first.
    """
    labels = _labels(periods)
    results: dict[str, dict[int, LineResult]] = {}
    for index, period in enumerate(periods):
        for fund in period.funds:
            results.setdefault(fund.line.name, {})[index] = fund

    found = []
    for name, funds in results.items():
        latest = list(funds.values())[-1]
        is_target = latest.line.type == "target"
        # what each one does to the balance; a refund is a withdrawal that goes up
        everything = [
            # less than nothing, if more was transferred out
            Series(
                "Deposits",
                GREEN,
                {i: f.contributed for i, f in funds.items()},
                "bars",
            ),
            Series(
                "Withdrawals", RED, {i: -f.actual for i, f in funds.items()}, "bars"
            ),
            Series("On paper", PURPLE, {i: f.paper for i, f in funds.items()}, "bars"),
            Series(
                "Target",
                GREY,
                {i: f.line.target for i, f in funds.items() if f.line.target},
                "dashes",
            ),
            Series("Balance", BLUE, {i: f.closing for i, f in funds.items()}),
        ]
        shown = [item for item in everything if item.size or item.name == "Balance"]
        *close_ups, _ = _scales(shown) or [None]
        found.append(
            FundCharts(
                name,
                latest.saved if is_target else None,
                latest.line.target if is_target else None,
                latest.line.foreign_target if is_target else None,
                [
                    *(
                        _chart("Close-up", labels, shown, FUND_HEIGHT, most)
                        for most in close_ups
                    ),
                    _chart(
                        "All of it" if close_ups else "", labels, shown, FUND_HEIGHT
                    ),
                ],
            )
        )
    return found
