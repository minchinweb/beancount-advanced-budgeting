# Copyright (c) 2026 William Minchin
"""
Works out how each period's income is spread over the budget.

Nothing here writes files or knows about Fava. ``compute`` takes the ledger's
directives and returns every period of every budget, up to the current one.

Money goes in at the top of tier 1. Each tier's lines are funded in order (or in
proportion), and then what the tier really used is taken off (the "true-up") to give what reaches
the next tier.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from beancount.core import convert, prices
from beancount.core.amount import Amount
from beancount.core.data import Directive, Posting, Transaction
from beancount.core.inventory import Inventory
from beancount.core.position import Position

from .config import (
    Budget,
    BudgetError,
    Line,
    Note,
    Paper,
    Share,
    first_period,
    is_within,
    match_depth,
    read_budgets,
)
from .periods import next_period, period_label, periods_through, yearly_cycle

ZERO = Decimal()
CENT = Decimal("0.01")
OVERRIDE = "budget-line"  # names the line to use, on a transaction or a posting


@dataclass
class LineResult:
    """How one line did in one period."""

    line: Line
    #: What it should get, if there is enough money.
    planned: Decimal = ZERO
    #: What it did get.
    funded: Decimal = ZERO
    #: What was spent from its accounts.
    actual: Decimal = ZERO
    #: What this takes from the money flowing down.
    used: Decimal = ZERO
    #: What would reach the target in time; ``None`` if there's no way to tell.
    suggested: Decimal | None = None
    # The balance, for funds only
    opening: Decimal = ZERO
    #: Net, by "transfer" directives; negative if more was taken out.
    transferred: Decimal = ZERO
    paper: Decimal = ZERO
    closing: Decimal = ZERO
    #: For target funds: everything saved so far, including what's been spent.
    saved: Decimal = ZERO
    #: How much of ``actual`` the tiers so far have dealt with.
    settled: Decimal = ZERO

    @property
    def short(self) -> Decimal:
        """How far the funding is below the plan."""
        return self.planned - self.funded

    @property
    def remaining(self) -> Decimal:
        """What is left to spend; negative if overspent."""
        return self.closing if self.line.is_fund else self.funded - self.actual

    @property
    def contributed(self) -> Decimal:
        """What a fund got from the tiers and from other funds, less what it gave."""
        return self.funded + self.transferred

    @property
    def done(self) -> Decimal:
        """What to compare with the plan: money spent or, for funds, put in."""
        return self.contributed if self.line.is_fund else self.actual

    @property
    def difference(self) -> Decimal:
        """How far ``done`` is from the plan; negative is bad."""
        if self.line.is_fund:
            return self.contributed - self.planned
        return self.planned - self.actual


@dataclass
class Portion:
    """What one tier gives to a line. Most lines have only one."""

    result: LineResult
    #: For what a line gets from outside its own tier.
    share: Share | None = None
    planned: Decimal = ZERO
    funded: Decimal = ZERO
    used: Decimal = ZERO

    @property
    def line(self) -> Line:
        return self.result.line

    @property
    def terms(self) -> Line | Share:
        """Where its ``amount`` and ``percent`` are."""
        return self.share or self.line

    @property
    def short(self) -> Decimal:
        """How far the funding is below the plan."""
        return self.planned - self.funded


@dataclass
class TierResult:
    """One tier in one period."""

    number: int
    inflow: Decimal
    funding: str
    portions: list[Portion] = field(default_factory=list)
    outflow: Decimal = ZERO
    #: What it kept for the next period, instead of paying for its lines.
    held: Decimal = ZERO

    def total(self, name: str) -> Decimal:
        """Add up one of the portions' amounts, e.g. ``"planned"``."""
        return sum((getattr(portion, name) for portion in self.portions), ZERO)


@dataclass
class Holding:
    """An account that should hold some lines' money, at the end of a period."""

    account: str
    #: What is really there, including the accounts beneath it.
    balance: Decimal
    #: What should be there, by line.
    lines: dict[str, Decimal] = field(default_factory=dict)

    @property
    def wanted(self) -> Decimal:
        return sum(self.lines.values(), ZERO)

    @property
    def spare(self) -> Decimal:
        """What is there beyond the lines' money; negative if some is missing."""
        return self.balance - self.wanted


@dataclass
class PeriodResult:
    """The whole budget in one period."""

    start: datetime.date
    end: datetime.date  # exclusive
    label: str
    #: Whether it's still going, so spending may not be finished.
    is_open: bool
    income: Decimal = ZERO
    #: From the period before, if the budget has ``carry``.
    carried: Decimal = ZERO
    #: By "carry-forward" directives; negative if it's moved out. This has what the
    #: period before held, but not what this one does.
    moved: Decimal = ZERO
    #: Taken out of funds, for the tiers.
    returned: Decimal = ZERO
    tiers: list[TierResult] = field(default_factory=list)
    #: Spending that no line covers, by account.
    unbudgeted: dict[str, Decimal] = field(default_factory=dict)
    #: What is left after every tier; negative if more was spent than came in.
    left: Decimal = ZERO
    notes: list[Note] = field(default_factory=list)
    #: Whether the money is where it should be.
    holdings: list[Holding] = field(default_factory=list)

    @property
    def lines(self) -> list[LineResult]:
        """Every line once, in the order of their own tiers."""
        return [
            portion.result
            for tier in self.tiers
            for portion in tier.portions
            if not portion.share
        ]

    @property
    def funds(self) -> list[LineResult]:
        """The lines that keep a balance."""
        return [line for line in self.lines if line.line.is_fund]

    @property
    def spent(self) -> Decimal:
        """Everything spent, budgeted or not."""
        return sum((line.actual for line in self.lines), ZERO) + sum(
            self.unbudgeted.values(), ZERO
        )

    @property
    def held(self) -> Decimal:
        """What tiers kept for the next period."""
        return sum((tier.held for tier in self.tiers), ZERO)

    @property
    def planned(self) -> Decimal:
        return sum((line.planned for line in self.lines), ZERO)


@dataclass
class BudgetResult:
    """Every period of one budget, oldest first."""

    budget: Budget
    periods: list[PeriodResult] = field(default_factory=list)


@dataclass
class Result:
    """Everything ``compute`` works out."""

    budgets: list[BudgetResult] = field(default_factory=list)
    errors: list[BudgetError] = field(default_factory=list)


@dataclass
class _Flows:
    """What the ledger says happened between two dates."""

    income: Decimal = ZERO
    #: By line: when, and how much.
    spending: dict[str, list[tuple[datetime.date, Decimal]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    unbudgeted: dict[str, Decimal] = field(default_factory=lambda: defaultdict(Decimal))

    def spent(self, name: str) -> Decimal:
        return sum((number for _, number in self.spending.get(name, ())), ZERO)


def round_money(number: Decimal) -> Decimal:
    """Round to the cent, with halves going away from zero."""
    return number.quantize(CENT, rounding=ROUND_HALF_UP)


def share_out(
    planned: Sequence[Decimal], available: Decimal, funding: str
) -> list[Decimal]:
    """
    Share a tier's money between its lines.

    Args:
        planned: What each line should get, in order.
        available: The money there is, zero or more.
        funding: ``"in-order"`` fills each line before the next.
            ``"proportional"`` gives each the same share of its plan.

    Returns:
        What each line gets, to the cent. It never adds up to more than there is.
    """
    total = sum(planned, ZERO)
    if total <= available:
        return list(planned)
    shares = []
    before = given = ZERO
    for number in planned:
        before += number
        # sharing out the running total, and not each line, loses no cents
        reached = min(before, available)
        if funding == "proportional":
            reached = round_money(available * before / total)
        shares.append(reached - given)
        given = reached
    return shares


class _Calculator:
    """Works through one budget, a period at a time."""

    def __init__(
        self,
        budget: Budget,
        transactions: Sequence[Transaction],
        price_map: prices.PriceMap,
        options: dict[str, Any],
        today: datetime.date,
        expected_income: Decimal | None,
    ) -> None:
        self.budget = budget
        self.transactions = transactions
        self.prices = price_map
        self.expenses = options["name_expenses"]
        self.today = today
        self.expected_income = expected_income
        self.errors: list[BudgetError] = []
        self.reported: set[tuple[str, ...]] = set()
        #: Each fund's balance at the end of the last period worked out.
        self.balances: dict[str, Decimal] = defaultdict(Decimal)
        #: The first period each line was in.
        self.first_seen: dict[str, datetime.date] = {}
        #: What each line spent in each period.
        self.history: dict[str, list[tuple[datetime.date, Decimal]]] = defaultdict(list)
        #: When each target fund in the last period began saving.
        self.saving_since: dict[str, datetime.date] = {}

    def error(self, entry: Directive, message: str, *key: str) -> None:
        """Report a problem, but only once for each ``key``."""
        if key and key in self.reported:
            return
        self.reported.add(key)
        self.errors.append(BudgetError(entry.meta, f"Budget: {message}", entry))

    # Reading the ledger

    def value(self, entry: Transaction, posting: Posting) -> Decimal:
        """A posting's value on the day, preferring the rate it was booked at."""
        currency = self.budget.currency
        weight = convert.get_weight(posting)
        for amount in (posting.units, weight):
            if amount.currency == currency:
                return amount.number
        for amount in (posting.units, weight):
            converted = convert.convert_amount(
                amount, currency, self.prices, entry.date
            )
            if converted.currency == currency:
                return converted.number
        source = posting.units.currency
        self.error(
            entry,
            f"no price to convert {source} to {currency}; it was left out",
            "price",
            source,
        )
        return ZERO

    def line_for(
        self, entry: Transaction, account: str, lines: Sequence[Line]
    ) -> str | None:
        """The line an account belongs to: the one that names it most closely."""
        best = 0
        names: list[str] = []
        for line in lines:
            depth = match_depth(account, line.accounts)
            if depth and depth >= best:
                names = [*names, line.name] if depth == best else [line.name]
                best = depth
        if len(names) > 1:
            self.error(
                entry,
                f"{account} is in more than one line: {', '.join(names)}; "
                f"it was counted in '{names[0]}'",
                "overlap",
                *names,
            )
        return names[0] if names else None

    def flows(
        self, start: datetime.date, end: datetime.date, lines: Sequence[Line]
    ) -> _Flows:
        """Sort everything from ``start`` up to ``end`` into income and spending."""
        flows = _Flows()
        names = {line.name for line in lines}
        known: dict[str, str | None] = {}
        first = bisect_left(self.transactions, start, key=lambda entry: entry.date)
        last = bisect_left(self.transactions, end, key=lambda entry: entry.date)
        for entry in self.transactions[first:last]:
            for posting in entry.postings:
                account = posting.account
                is_expense = account.split(":")[0] == self.expenses
                name = (posting.meta or {}).get(OVERRIDE)
                if name is None and is_expense:
                    name = entry.meta.get(OVERRIDE)
                is_excluded = match_depth(account, self.budget.exclude)
                if name not in names:
                    if match_depth(account, self.budget.income):
                        if not is_excluded:
                            flows.income -= self.value(entry, posting)
                        continue
                    if account not in known:
                        known[account] = self.line_for(entry, account, lines)
                    name = known[account]
                if name:
                    value = self.value(entry, posting)
                    flows.spending[name].append((entry.date, value))
                elif is_expense and not is_excluded:
                    flows.unbudgeted[account] += self.value(entry, posting)
        return flows

    # Funds

    def convert_target(self, line: Line, date: datetime.date) -> Line:
        """The line with its target in the budget's currency, at the latest price."""
        if not line.foreign_target:
            return line
        currency = self.budget.currency
        converted = convert.convert_amount(
            line.foreign_target, currency, self.prices, date
        )
        if converted.currency == currency:
            return replace(line, target=round_money(converted.number))
        self.error(
            self.budget.entry,
            f"no price to convert the target of '{line.name}' from "
            f"{line.foreign_target.currency} to {currency} by {date}; "
            "it counts as zero until there is one",
            "target",
            line.name,
        )
        return replace(line, target=ZERO)

    def spent_since(
        self, line: Line, since: datetime.date, lines: Sequence[Line]
    ) -> Decimal:
        """What a line has spent from ``since`` to the end of the last period."""
        first_seen = self.first_seen[line.name]
        spent = sum(
            (number for start, number in self.history[line.name] if start >= since),
            ZERO,
        )
        if since < first_seen:  # bills paid before there was a budget for them
            spent += self.flows(since, first_seen, lines).spent(line.name)
        return spent

    def needed(
        self, line: Line, since: datetime.date, balance: Decimal, lines: Sequence[Line]
    ) -> Decimal:
        """What a fund is missing, given what it has already paid for."""
        to_come = max(line.target - self.spent_since(line, since, lines), ZERO)
        return max(to_come - balance, ZERO)

    def suggest(
        self, line: Line, start: datetime.date, balance: Decimal, lines: Sequence[Line]
    ) -> Decimal | None:
        """What to put into a fund this period, to have enough in time."""
        cadence = self.budget.cadence
        if line.type == "annual":
            since, due = yearly_cycle(line.due, start, cadence)
        elif line.type == "target" and line.due:
            since, due = self.saving_since[line.name], line.due
            if due < start:
                return ZERO
        else:
            return None
        periods = max(periods_through(start, due, cadence), 1)
        return round_money(self.needed(line, since, balance, lines) / periods)

    def plan(
        self,
        portion: Portion,
        inflow: Decimal,
        income: Decimal,
        balance: Decimal,
        lines: Sequence[Line],
        rest: Decimal,
    ) -> Decimal:
        """
        What a line should get from a tier, if there is enough money.

        Args:
            portion: The line, and what it asks this tier for.
            inflow: The money reaching the top of the tier.
            income: The period's income, without anything carried.
            balance: The line's balance, before any contribution.
            lines: All of the period's lines.
            rest: What the tier has left, for an ``overflow``.
        """
        line, terms = portion.line, portion.terms
        given = portion.result.funded  # by earlier tiers
        if terms.overflow:
            planned = rest
        elif portion.share or line.has_formula:
            planned = (
                (terms.amount or ZERO)
                + inflow * (terms.percent or ZERO) / 100
                + income * (terms.percent_of_income or ZERO) / 100
            )
        elif portion.result.suggested is not None:
            planned = max(portion.result.suggested - given, ZERO)
        else:  # a target with no date takes all it can get
            planned = line.target
        if line.type == "target" and not line.has_formula:
            # one with a formula keeps going, past its target
            since = self.saving_since[line.name]
            needed = self.needed(line, since, balance, lines) - given
            planned = min(planned, max(needed, ZERO))
        return round_money(planned)

    def apply_papers(self, papers: Iterable[Paper], balance: Decimal) -> Decimal:
        """The balance after some paper transactions."""
        for paper in papers:
            if paper.kind == "clear":
                balance = ZERO
            else:
                balance += paper.amount if paper.kind == "add" else -paper.amount
        return balance

    def settle(
        self,
        balance: Decimal,
        spending: Sequence[tuple[datetime.date, Decimal]],
        papers: Sequence[Paper],
    ) -> Decimal:
        """The balance after a period's spending and later paper transactions."""
        # a day's paper transactions come after its spending, so that "clear"
        # leaves nothing at the end of the day
        for paper in papers:
            due = [number for date, number in spending if date <= paper.date]
            spending = spending[len(due) :]
            balance = self.apply_papers([paper], balance - sum(due, ZERO))
        return balance - sum((number for _, number in spending), ZERO)

    # Periods

    def open_line(
        self, line: Line, period: PeriodResult, flows: _Flows, lines: Sequence[Line]
    ) -> LineResult:
        """Start a line's results, before any tier gives it money."""
        result = LineResult(line, actual=flows.spent(line.name))
        self.first_seen.setdefault(line.name, period.start)
        if line.type == "target":
            self.saving_since.setdefault(line.name, period.start)
        if line.is_fund:
            result.opening = self.balances[line.name]
            balance = self.early_balance(result, period)
            result.suggested = self.suggest(line, period.start, balance, lines)
        return result

    def early_balance(self, result: LineResult, period: PeriodResult) -> Decimal:
        """A fund's balance just before the period's contribution."""
        if not result.line.is_fund:
            return ZERO
        return self.apply_papers(self.papers(result.line, period)[0], result.opening)

    def papers(
        self, line: Line, period: PeriodResult
    ) -> tuple[list[Paper], list[Paper]]:
        """A period's paper transactions, before and after the contribution."""
        # those on the first day set the opening balance
        first_day = max(period.start, self.budget.start)
        papers = [
            paper
            for paper in self.budget.papers
            if paper.name == line.name and period.start <= paper.date < period.end
        ]
        early = [paper for paper in papers if paper.date <= first_day]
        return early, papers[len(early) :]

    def use(self, portion: Portion, tier: int, is_open: bool) -> None:
        """See what a line did with a tier's money, and add it to the line's results."""
        result = portion.result
        portion.used = portion.funded
        if not portion.line.is_fund:
            # spending uses up each tier's money in turn, and the last has the rest
            spent = result.actual - result.settled
            if tier != portion.line.last_tier:
                spent = min(spent, portion.funded)
            result.settled += spent
            # until the period is over, assume that what's left will be spent
            portion.used = max(portion.funded, spent) if is_open else spent
        result.planned += portion.planned
        result.funded += portion.funded
        result.used += portion.used

    def close_fund(
        self, result: LineResult, period: PeriodResult, flows: _Flows
    ) -> None:
        """Work out a fund's balance, once it has all of its money."""
        line = result.line
        early, late = self.papers(line, period)
        result.transferred = sum(
            (
                paper.amount if paper.kind == "add" else -paper.amount
                for paper in early + late
                if paper.is_transfer
            ),
            ZERO,
        )
        balance = self.early_balance(result, period) + result.funded
        result.closing = self.settle(balance, flows.spending.get(line.name, ()), late)
        result.paper = result.closing - (
            result.opening + result.contributed - result.actual
        )
        self.balances[line.name] = result.closing
        if line.type == "target":
            since = self.saving_since[line.name]
            spent = self.spent_since(line, since, ()) + result.actual
            result.saved = result.closing + spent

    def check_papers(self, period: PeriodResult) -> None:
        """Report paper transactions that nothing used."""
        funds = {result.line.name for result in period.funds}
        for paper in self.budget.papers:
            if period.start <= paper.date < period.end and paper.name not in funds:
                self.error(
                    paper.entry,
                    f"'{paper.name}' has no balance to change in {period.label}; "
                    "only annual, target and savings lines do",
                )

    def held_from(self, period: PeriodResult, last_tier: int) -> int | None:
        """The first tier whose money is for the next period, if any."""
        numbers = []
        for hold in self.budget.holds:
            if period.start <= hold.date < period.end:
                numbers.append(hold.tier)
                if hold.tier > last_tier:
                    self.error(
                        hold.entry,
                        f"there is no tier {hold.tier} in {period.label} to carry "
                        "forward from",
                    )
        return min(numbers, default=None)

    def period(
        self, start: datetime.date, carried: Decimal, held: Decimal
    ) -> PeriodResult:
        """
        Work out one period.

        Args:
            start: Its first day.
            carried: What was left in the one before, if the budget has ``carry``.
            held: What tiers in the one before kept for this one.
        """
        budget = self.budget
        end = next_period(start, budget.cadence)
        period = PeriodResult(
            start,
            end,
            period_label(start, budget.cadence),
            is_open=start <= self.today < end,
            carried=carried,
            notes=[note for note in budget.notes if start <= note.date < end],
        )
        day = min(end - datetime.timedelta(days=1), self.today)
        lines = [self.convert_target(line, day) for line in budget.lines(start, end)]
        targets = {line.name for line in lines if line.type == "target"}
        # one that was away, or was something else, starts again
        self.saving_since = {
            name: since for name, since in self.saving_since.items() if name in targets
        }
        flows = self.flows(start, end, lines)
        period.unbudgeted = {
            account: number for account, number in sorted(flows.unbudgeted.items())
        }
        period.income = flows.income
        if budget.allowance is not None:
            period.income = budget.allowance
        if period.is_open and self.expected_income is not None:
            period.income = self.expected_income

        results = [self.open_line(line, period, flows, lines) for line in lines]
        portions = [(result.line.tier, Portion(result)) for result in results]
        for result in results:
            for share in result.line.shares:
                portions.append((share.tier, Portion(result, share)))
        portions.sort(
            key=lambda item: (item[0], item[1].terms.order, item[1].terms.position)
        )

        moves = [move for move in budget.moves if start <= move.date < end]
        period.moved = held + sum(
            (move.amount for move in moves if not move.from_fund), ZERO
        )
        period.returned = sum((move.amount for move in moves if move.from_fund), ZERO)
        flow = period.income + carried + period.moved + period.returned
        income = max(period.income, ZERO)
        numbers = sorted({number for number, _ in portions})
        held_from = self.held_from(period, max(numbers, default=0))
        for number in numbers:
            tier = TierResult(number, max(flow, ZERO), budget.funding(number, end))
            in_tier = [portion for at, portion in portions if at == number]
            first = [portion for portion in in_tier if not portion.terms.overflow]
            last = [portion for portion in in_tier if portion.terms.overflow]
            tier.portions = first + last
            if held_from is not None and number >= held_from:
                # its lines are budgeted nothing, though they may still have spending
                tier.held = tier.inflow
                flow -= tier.held
                for portion in tier.portions:
                    self.use(portion, number, period.is_open)
                first = last = []
            for portion in first:
                balance = self.early_balance(portion.result, period)
                portion.planned = self.plan(
                    portion, tier.inflow, income, balance, lines, ZERO
                )
            funded = share_out(
                [portion.planned for portion in first], tier.inflow, tier.funding
            )
            for portion, money in zip(first, funded):
                portion.funded = money
                self.use(portion, number, period.is_open)
            for portion in last:  # after the true-up, so it's what's really left
                rest = max(flow - tier.total("used"), ZERO)
                balance = self.early_balance(portion.result, period)
                portion.planned = self.plan(
                    portion, tier.inflow, income, balance, lines, rest
                )
                portion.funded = portion.planned
                self.use(portion, number, period.is_open)
            flow -= tier.total("used")
            tier.outflow = flow
            period.tiers.append(tier)
        period.left = flow - sum(period.unbudgeted.values(), ZERO)
        for result in period.funds:
            self.close_fund(result, period, flows)

        for result in period.lines:
            self.history[result.line.name].append((start, result.actual))
        self.check_papers(period)
        return period

    def run(self) -> BudgetResult:
        """Work out every period up to today's."""
        result = BudgetResult(self.budget)
        start = first_period(self.budget)
        carried = held = ZERO
        while start <= self.today:
            period = self.period(start, carried, held)
            result.periods.append(period)
            held = period.held
            if self.budget.carry:
                carried = period.left
            start = period.end
        return result


def _set_aside(
    budget: BudgetResult, end: datetime.date, is_open: bool
) -> list[tuple[str, str, Decimal]]:
    """
    What a budget wants held at the end of a period, which may be another's.

    Returns:
        The account, the line's name and the amount, for lines with an ``asset``.
    """
    periods = [period for period in budget.periods if is_open or period.end <= end]
    found = []
    for item in periods[-1].lines if periods else ():
        number = item.closing
        if not item.line.is_fund:
            # what an expense line doesn't spend moves on when the period ends
            number = max(item.remaining, ZERO) if periods[-1].is_open else ZERO
        if item.line.asset:
            found.append((item.line.asset, item.line.name, number))
    return found


def add_holdings(
    budgets: Sequence[BudgetResult],
    transactions: Sequence[Transaction],
    price_map: prices.PriceMap,
) -> list[BudgetError]:
    """
    Compare what accounts hold with what the lines say should be in them.

    Several lines may share an account, even from different budgets.

    Args:
        budgets: The budgets, already worked out. Their periods get ``holdings``.
        transactions: The ledger's transactions, in date order.
        price_map: For balances in other currencies.

    Returns:
        A problem for each currency that couldn't be converted.
    """
    errors: dict[tuple[str, str], BudgetError] = {}

    def value(position: Position, budget: Budget, date: datetime.date) -> Decimal:
        currency = budget.currency
        converted = convert.convert_position(position, currency, price_map, date)
        if converted.currency == currency:
            return converted.number
        source = position.units.currency
        errors[source, currency] = BudgetError(
            budget.entry.meta,
            f"Budget: no price to convert {source} to {currency}; "
            "it was left out of what your accounts hold",
            budget.entry,
        )
        return ZERO

    for result in budgets:
        budget = result.budget
        balances: dict[str, Inventory] = defaultdict(Inventory)
        done = 0
        for period in result.periods:
            last = bisect_left(transactions, period.end, key=lambda entry: entry.date)
            for entry in transactions[done:last]:
                for posting in entry.postings:
                    balances[posting.account].add_position(posting)
            done = last
            assets = sorted({item.line.asset for item in period.lines} - {None})
            if not assets:
                continue
            day = period.end - datetime.timedelta(days=1)
            wanted = []
            for other in budgets:
                for account, name, number in _set_aside(
                    other, period.end, period.is_open
                ):
                    if other is not result:
                        name = f"{name} ({other.budget.name})"
                        amount = Amount(number, other.budget.currency)
                        number = value(Position(amount, None), budget, day)
                    wanted.append((account, name, number))
            for asset in assets:
                held = sum(
                    (
                        value(position, budget, day)
                        for account, balance in balances.items()
                        if is_within(account, asset)
                        for position in balance
                    ),
                    ZERO,
                )
                # lines kept in the accounts beneath it share its balance
                lines = {
                    name: number
                    for account, name, number in wanted
                    if is_within(account, asset)
                }
                period.holdings.append(Holding(asset, held, lines))
    return list(errors.values())


def compute(
    entries: Sequence[Directive],
    options: dict[str, Any],
    today: datetime.date | None = None,
    expected_income: Decimal | None = None,
) -> Result:
    """
    Work out every budget in a ledger.

    Args:
        entries: The ledger's directives, in date order.
        options: Beancount's options map.
        today: The last period is the one with this date in it.
        expected_income: What to use as income in the current period, to see how
            it would be spread.

    Returns:
        The budgets, and any errors.
    """
    budgets, errors = read_budgets(entries, options)
    result = Result(errors=errors)
    if not budgets:
        return result
    transactions = [entry for entry in entries if isinstance(entry, Transaction)]
    price_map = prices.build_price_map(entries)
    names = {change.name for budget in budgets for change in budget.changes}
    first = min(first_period(budget) for budget in budgets)
    for entry in transactions:
        for meta in (entry.meta, *(posting.meta or {} for posting in entry.postings)):
            name = meta.get(OVERRIDE)
            if name is not None and name not in names and entry.date >= first:
                message = f"Budget: there is no line '{name}'"
                result.errors.append(BudgetError(entry.meta, message, entry))
    for budget in budgets:
        calculator = _Calculator(
            budget,
            transactions,
            price_map,
            options,
            today or datetime.date.today(),
            expected_income,
        )
        result.budgets.append(calculator.run())
        result.errors += calculator.errors
    result.errors += add_holdings(result.budgets, transactions, price_map)
    return result
