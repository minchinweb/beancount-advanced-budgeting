# Copyright (c) 2026 William Minchin
"""
Lays out the chart of where a period's money goes, in the style of a Sankey diagram.

Income is on the left. It flows through the tiers, and each line takes its share on
the right. Widths are to scale, and what goes into a tier always equals what comes out.

Spending that there was no money for doesn't go through a tier. It comes from "tier 0".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from .charts import tick_values
from .engine import PeriodResult, TierResult

ZERO = Decimal()
WIDTH = 900
SCALE_HEIGHT = 300  # of the most money the chart is meant for
BLOCK = 12  # width
LABELS = 270  # room on the right
ROW, GAP, GROUP_GAP = 18, 5, 36  # heights, with room for a tier's label
TIER_COLOURS = ("#4c8bb8", "#d99a3d", "#8f79b8", "#3fa5a0", "#b8729e", "#8a8a4a")
OVERSPENT = "Tier 0 (over budget)"
INCOME, LEFT, BAD, OTHER = "#7a8794", "#5fa463", "#c0605f", "#999999"


@dataclass(eq=False)
class Block:
    """A place where money comes from, passes through, or ends up."""

    name: str
    value: Decimal
    colour: str
    #: ``"above"`` or ``"below"`` the block, or to its ``"right"``.
    label: str = "right"
    #: What it should have had, if it got less.
    wanted: Decimal | None = None
    #: How much of it there was no money for.
    overspent: Decimal = ZERO
    x: float = 0
    y: float = 0
    height: float = 0
    #: How much of each side has its ribbons.
    filled_in: float = 0
    filled_out: float = 0


@dataclass
class Ribbon:
    """Money moving from one block to another."""

    name: str
    value: Decimal
    colour: str
    path: str


@dataclass
class FlowChart:
    """Everything needed to draw the chart."""

    blocks: list[Block] = field(default_factory=list)
    ribbons: list[Ribbon] = field(default_factory=list)
    width: int = WIDTH
    height: float = 0


@dataclass
class Payment:
    """Money leaving a tier for good. A line can have one from each of several."""

    block: Block
    value: Decimal
    colour: str
    #: What it was given; using more than that may be going over budget.
    funded: Decimal
    #: How much of ``value`` there was no money for.
    overspent: Decimal = ZERO


@dataclass
class Stage:
    """A tier, with everything that goes in and comes out of it."""

    name: str
    colour: str
    #: Money that joins here, other than from the stage before.
    sources: list[Block] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    #: From the stage before.
    arrives: Decimal = ZERO
    #: To the next one.
    onward: Decimal = ZERO

    @property
    def value(self) -> Decimal:
        """All the money in it, which doesn't include any overspending."""
        return self.arrives + sum((block.value for block in self.sources), ZERO)

    def pay(self, name: str, value: Decimal, colour: str, funded: Decimal) -> None:
        """Send money to a block of its own."""
        self.payments.append(Payment(Block(name, value, colour), value, colour, funded))

    def balance(self) -> None:
        """Say which spending there was no money for."""
        spare = self.value - self.onward
        for payment in self.payments:
            payment.overspent = max(payment.value - payment.funded, ZERO)
            spare -= payment.value - payment.overspent
        for payment in self.payments:
            # what the others didn't need covers it first
            covered = min(payment.overspent, max(spare, ZERO))
            payment.overspent -= covered
            payment.block.overspent += payment.overspent
            spare -= covered
        if spare > 0:  # refunds, after an earlier tier overspent
            self.pay("Makes up for earlier", spare, BAD, spare)


def _tier_stage(
    tier: TierResult, colour: str, arrives: Decimal, blocks: dict[str, Block]
) -> Stage:
    """
    Read a tier's lines.

    Args:
        tier: The tier.
        colour: For everything it pays for.
        arrives: What the tier before passes on.
        blocks: The lines that earlier tiers paid into. This adds its own.
    """
    stage = Stage(f"Tier {tier.number}", colour, arrives=arrives)
    ranks: dict[str, int] = {}
    for portion in tier.portions:
        result, used = portion.result, portion.used
        name = result.line.name
        if used < 0:  # more was refunded than spent
            stage.sources.append(Block(f"{name} (refund)", -used, colour, "below"))
            continue
        # to keep ribbons from crossing: lines from the tier above are at the top, and
        # those that the next one also pays for are at the bottom
        ranks[name] = 0 if name in blocks else 2 if result.line.shares else 1
        if name not in blocks:
            is_short = result.short > 0 and result.used < result.planned
            wanted = result.planned if is_short else None
            blocks[name] = Block(name, ZERO, colour, wanted=wanted)
        blocks[name].value += used
        stage.payments.append(Payment(blocks[name], used, colour, portion.funded))
    stage.payments.sort(key=lambda payment: ranks[payment.block.name])
    return stage


def stages(period: PeriodResult) -> list[Stage]:
    """Work out what goes in and comes out of each tier, starting with income."""
    carried, moved, returned = period.carried, period.moved, period.returned
    forward = max(carried, ZERO) + max(moved, ZERO)
    added = forward + returned
    onward = max(period.income + carried + moved + returned, ZERO)
    arrives = max(period.income + added, ZERO)
    income = Stage("Income", INCOME, arrives=arrives, onward=onward)
    if added:
        extra = ["carried forward"] * bool(forward) + ["from funds"] * bool(returned)
        income.name = f"Income, and {' and '.join(extra)}"
    taken = arrives - onward
    if carried < 0:
        owed = min(-carried, taken)
        income.pay("Over budget before", owed, BAD, owed)
        taken -= owed
    if moved < 0:
        income.pay("Kept for another period", taken, LEFT, taken)

    result = [income]
    blocks: dict[str, Block] = {}
    for index, tier in enumerate(period.tiers):
        colour = TIER_COLOURS[index % len(TIER_COLOURS)]
        stage = _tier_stage(tier, colour, result[-1].onward, blocks)
        stage.onward = max(tier.outflow, ZERO)
        if tier.held:
            stage.pay("Kept for the next period", tier.held, LEFT, tier.held)
        result.append(stage)

    last = result[-1]
    unbudgeted = sum(period.unbudgeted.values(), ZERO)
    if unbudgeted > 0:
        last.pay("Not in the budget", unbudgeted, OTHER, ZERO)
    elif unbudgeted < 0:
        last.sources.append(Block("Refunds", -unbudgeted, OTHER, "below"))
    last.onward = ZERO
    left = max(period.left, ZERO)
    last.pay("Left", left, LEFT, left)
    for stage in result[1:]:
        stage.balance()
    return result


def _join(
    chart: FlowChart,
    start: Block,
    end: Block,
    name: str,
    value: Decimal,
    scale: float,
    colour: str | None = None,
) -> None:
    """Draw some money moving, below what the two blocks already have."""
    if value <= 0:
        return
    height = float(value) * scale
    x0, x1 = start.x + BLOCK, end.x
    y0, y1 = start.y + start.filled_out, end.y + end.filled_in
    start.filled_out += height
    end.filled_in += height
    middle = (x0 + x1) / 2
    path = (
        f"M{x0:.1f},{y0:.1f} C{middle:.1f},{y0:.1f} {middle:.1f},{y1:.1f} "
        f"{x1:.1f},{y1:.1f} V{y1 + height:.1f} C{middle:.1f},{y1 + height:.1f} "
        f"{middle:.1f},{y0 + height:.1f} {x0:.1f},{y0 + height:.1f} Z"
    )
    chart.ribbons.append(Ribbon(name, value, colour or end.colour, path))


def flow_chart(period: PeriodResult, most: Decimal = ZERO) -> FlowChart:
    """
    Lay out where a period's money goes.

    Args:
        period: The period to draw.
        most: Draw to a scale that has room for this much money, so that charts of
            different incomes can be compared.
    """
    chart = FlowChart()
    steps = stages(period)
    most = max(most, *(stage.value for stage in steps))
    scale = SCALE_HEIGHT / float(most) if most else 0
    gap = (WIDTH - LABELS - BLOCK) / len(steps)
    bottom = float(GROUP_GAP)
    ends: list[Block] = []
    before: Block | None = None
    for index, stage in enumerate(steps):
        # each stage is level with its own lines, and below the ones before, so that
        # nothing crosses
        # a longer name for income would run into the first tier's
        label = "above" if before or stage.name == "Income" else "below"
        block = Block(stage.name, stage.value, stage.colour, label)
        block.x, block.y = gap * index, bottom
        block.height = float(stage.value) * scale
        chart.blocks.append(block)
        if before:
            name = f"{before.name} to {stage.name}"
            _join(chart, before, block, name, stage.arrives, scale)

            source_y = block.y + float(stage.arrives) * scale
            source_y = max(source_y, before.y + before.height) + ROW
            for source in stage.sources:
                source.x, source.y = before.x, source_y
                source.height = float(source.value) * scale
                source_y += source.height + ROW + GAP
                chart.blocks.append(source)
                name = f"{source.name} to {stage.name}"
                _join(chart, source, block, name, source.value, scale)
            chart.height = max(chart.height, source_y)

        for payment in stage.payments:
            end = payment.block
            if end not in ends:
                ends.append(end)
                chart.blocks.append(end)
                end.x, end.y = WIDTH - LABELS, bottom
                end.height = float(end.value) * scale
                end.y += max(ROW - end.height, 0) / 2  # level with its label
                bottom += max(end.height, ROW) + GAP
            name = f"{stage.name} to {end.name}"
            value = payment.value - payment.overspent
            _join(chart, block, end, name, value, scale, payment.colour)
        if stage.payments or index:
            bottom += GROUP_GAP
        end_y = block.y + block.height + (ROW if label == "below" else 0)
        chart.height = max(chart.height, bottom - GROUP_GAP, end_y)
        before = block

    overspent = [end for end in ends if end.overspent]
    if overspent:
        # nothing flows on from a tier that overspent, so there's room below it
        total = sum((end.overspent for end in overspent), ZERO)
        source = Block(OVERSPENT, total, BAD, "below")
        income = chart.blocks[0]
        source.y = max(income.y + income.height + ROW, overspent[0].y)
        source.height = float(total) * scale
        chart.blocks.append(source)
        for end in overspent:
            name = f"{OVERSPENT} to {end.name}"
            _join(chart, source, end, name, end.overspent, scale, BAD)
        chart.height = max(chart.height, source.y + source.height + ROW)
    return chart


def most_income(periods: Sequence[PeriodResult]) -> Decimal:
    """The top of the income slider: a round number, with room above the usual."""
    if not periods:
        return Decimal(1000)
    finished = [period.income for period in periods if not period.is_open]
    usual = sum(finished, ZERO) / len(finished) if finished else ZERO
    latest = periods[-1]
    top = max(usual * 2, latest.income * Decimal("1.25"), latest.planned)
    return tick_values(ZERO, top)[-1] if top > 0 else Decimal(1000)
