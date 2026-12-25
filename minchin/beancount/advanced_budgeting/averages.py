# Copyright (c) 2026 William Minchin
"""
Works out what usually comes in and goes out, from a year of the ledger.

This doesn't need a budget for that year. It sorts the spending into the lines there
are now, so it helps with setting up a new budget too.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
import datetime
from decimal import Decimal
from typing import Any

from beancount.core import prices
from beancount.core.data import Directive, Transaction

from .config import Budget
from .engine import ZERO, _Calculator, _Flows, round_money
from .periods import next_period, period_label, period_start

#: How many periods make a year.
YEAR = {"weekly": 52, "monthly": 12, "annual": 1}


@dataclass
class Averages:
    """What a period comes to, on average."""

    #: How many periods it's over, and the first and last.
    count: int
    first: str
    last: str
    income: Decimal = ZERO
    #: What each line spent, in the budget's order.
    lines: dict[str, Decimal] = field(default_factory=dict)
    #: Spending that no line covers, by account.
    unbudgeted: dict[str, Decimal] = field(default_factory=dict)

    @property
    def spent(self) -> Decimal:
        """Everything spent, budgeted or not."""
        return sum([*self.lines.values(), *self.unbudgeted.values()], ZERO)

    @property
    def left(self) -> Decimal:
        """What the income didn't have to cover; negative if it fell short."""
        return self.income - self.spent


def averages(
    entries: Sequence[Directive],
    options: dict[str, Any],
    budget: Budget,
    date: datetime.date,
    today: datetime.date | None = None,
) -> Averages | None:
    """
    Average the year before a period.

    Args:
        entries: The ledger's directives, in date order.
        options: Beancount's options map.
        budget: Its lines on ``date`` are the ones to sort spending into.
        date: Any day of the period. If it's in the future, this uses the year up to
            now instead.
        today: The period with this date in it isn't over, so it's left out.

    Returns:
        The averages, or ``None`` if there's nothing from before the period. If the
        ledger is newer than a year, they're over the periods since its first
        income or spending.
    """
    today = today or datetime.date.today()
    transactions = [entry for entry in entries if isinstance(entry, Transaction)]
    if not transactions:
        return None
    cadence = budget.cadence
    start = period_start(date, cadence)
    lines = budget.lines(start, next_period(start, cadence))
    end = min(start, period_start(today, cadence))
    starts = []
    at = period_start(transactions[0].date, cadence)
    while at < end:
        starts.append(at)
        at = next_period(at, cadence)
    calculator = _Calculator(
        budget, transactions, prices.build_price_map(entries), options, today, None
    )

    def flows(first: datetime.date, last: datetime.date) -> _Flows | None:
        """What happened between two dates, or ``None`` for nothing."""
        found = calculator.flows(first, last, lines)
        return found if found.income or found.spending or found.unbudgeted else None

    # a ledger's opening balances can be from well before the rest of it, but once it's
    # going, quiet periods count too
    year = starts[-YEAR[cadence] :]
    is_going = bool(year) and flows(starts[0], year[0]) is not None
    found = []
    for at in year:
        period = flows(at, next_period(at, cadence))
        is_going = is_going or period is not None
        if is_going:
            found.append((at, period or _Flows()))
    if not found:
        return None
    income = ZERO
    spent: dict[str, Decimal] = defaultdict(Decimal)
    unbudgeted: dict[str, Decimal] = defaultdict(Decimal)
    for _, period in found:
        income += period.income if budget.allowance is None else budget.allowance
        for line in lines:
            spent[line.name] += period.spent(line.name)
        for account, number in period.unbudgeted.items():
            unbudgeted[account] += number
    count = len(found)
    return Averages(
        count,
        period_label(found[0][0], cadence),
        period_label(found[-1][0], cadence),
        round_money(income / count),
        {name: round_money(number / count) for name, number in spent.items()},
        {
            account: round_money(number / count)
            for account, number in sorted(unbudgeted.items())
            if number
        },
    )
