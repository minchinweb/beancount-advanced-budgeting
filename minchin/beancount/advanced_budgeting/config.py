# Copyright (c) 2026 William Minchin
"""
Reads the budget, which lives in the ledger as dated ``custom`` directives.

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "start"

   2026-01-01 custom "advanced-budget" "line" "Groceries"
     tier: 1
     amount: 600.00 CAD
     accounts: "Expenses:Groceries"

   2026-03-01 custom "advanced-budget" "adjust" "Groceries"
     amount: 750.00 CAD
     comment: "Hosting Easter"

(Plain ``custom "budget"`` is taken: Fava reads those for its own budgets.)
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
import datetime
from decimal import Decimal, InvalidOperation
from fnmatch import fnmatchcase
import re
from typing import Any, NamedTuple

from beancount.core.amount import Amount
from beancount.core.data import Custom, Directive, Open

from .periods import CADENCES, period_start
from .tables import END, SUGGESTED, Row, parse_budget, parse_table, parse_target

DIRECTIVE = "advanced-budget"
DEFAULT_NAME = "Budget"
LINE_TYPES = ("expense", "annual", "target", "savings")
PAPER = ("add", "reduce", "clear")
FUNDING = ("in-order", "proportional")
KINDS = (
    "start",
    "tier",
    "table",
    "line",
    "share",
    "adjust",
    "end",
    *PAPER,
    "transfer",
    "carry-forward",
    "note",
)
#: How "carry-forward" names a tier.
TIER_NAME = re.compile(r"tier\s+([1-9]\d{0,8})", re.IGNORECASE | re.ASCII)
#: How many values follow each kind of directive.
VALUE_COUNTS = {"start": 0, "add": 2, "reduce": 2}

SETTINGS = ("cadence", "currency", "income", "exclude", "allowance", "carry")
TIER_KEYS = ("funding",)
TABLE_KEYS = ("once",)
SHARE_KEYS = ("tier", "order", "amount", "percent", "percent-of-income", "overflow")
LINE_KEYS = (
    "type",
    "tier",
    "order",
    "amount",
    "percent",
    "percent-of-income",
    "overflow",
    "accounts",
    "target",
    "due",
    "asset",
)


class Value(NamedTuple):
    """A value of a ``custom`` directive, as Beancount's parser makes them."""

    value: Any
    dtype: Any = str


class BudgetError(NamedTuple):
    """A problem to report, in the shape Beancount and Fava expect."""

    source: dict[str, Any]
    message: str
    entry: Directive | None


@dataclass(frozen=True)
class Share:
    """What a line gets from a tier other than its own."""

    tier: int
    order: Decimal = Decimal()
    amount: Decimal | None = None
    #: Of the money reaching the top of that tier.
    percent: Decimal | None = None
    #: Of all the period's income.
    percent_of_income: Decimal | None = None
    #: Whether it gets whatever that tier's other lines leave.
    overflow: bool = False
    #: Where it's written, to fund a tier in that order.
    position: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class Line:
    """One line of the budget, as it stands in one period."""

    name: str
    type: str = "expense"
    tier: int = 1
    order: Decimal = Decimal()
    amount: Decimal | None = None
    #: Of the money reaching the top of the tier.
    percent: Decimal | None = None
    #: Of all the period's income.
    percent_of_income: Decimal | None = None
    #: Whether it gets whatever the tier's other lines leave.
    overflow: bool = False
    accounts: tuple[str, ...] = ()
    #: "annual": the cost of a year. "target": what to save up.
    target: Decimal | None = None
    #: The target as written, if it's in another currency. ``target`` is then its
    #: number, until ``compute`` converts it at each period's price.
    foreign_target: Amount | None = None
    due: datetime.date | None = None
    #: The account that should hold the money until it's spent.
    asset: str | None = None
    #: From other tiers, on top of the line's own.
    shares: tuple[Share, ...] = ()
    #: Where it's first written, to fund a tier in that order.
    position: tuple[int, int] = (0, 0)

    @property
    def is_fund(self) -> bool:
        """Whether it keeps a balance from one period to the next."""
        return self.type != "expense"

    @property
    def has_formula(self) -> bool:
        """Whether you chose the contribution, instead of taking the suggestion."""
        parts = (self.amount, self.percent, self.percent_of_income)
        return self.overflow or any(part is not None for part in parts)

    @property
    def last_tier(self) -> int:
        """The last tier that pays for it."""
        return max([self.tier, *(share.tier for share in self.shares)])

    def with_share(self, share: Share) -> Line:
        """The line with a new share, instead of any it had from the same tier."""
        shares = [other for other in self.shares if other.tier != share.tier]
        for other in self.shares:
            if other.tier == share.tier:
                share = replace(share, position=other.position)
        parts = (share.amount, share.percent, share.percent_of_income, share.overflow)
        if any(parts):
            shares.append(share)
        return replace(self, shares=tuple(shares))


@dataclass(frozen=True)
class LineChange:
    """Settings for a line, from a date on or (``once``) for a single period."""

    date: datetime.date
    name: str
    values: dict[str, Any]
    entry: Custom
    once: bool = False
    ends: bool = False
    share: Share | None = None
    position: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class TierChange:
    """How a tier shares out its money, from a date on."""

    date: datetime.date
    tier: int
    funding: str


@dataclass(frozen=True)
class Paper:
    """A change to a fund's balance that moves no real money."""

    date: datetime.date
    kind: str
    name: str
    amount: Decimal
    entry: Custom
    #: Whether it's half of a "transfer", which counts as a contribution.
    is_transfer: bool = False


@dataclass(frozen=True)
class Move:
    """Money moved into a period (or out, if negative), on top of its income."""

    date: datetime.date
    amount: Decimal
    #: Whether it's out of a fund, and not from another period.
    from_fund: bool = False


@dataclass(frozen=True)
class Hold:
    """Keeps whatever reaches a tier for the next period."""

    date: datetime.date
    tier: int
    entry: Custom


@dataclass(frozen=True)
class Note:
    """A comment to show with a period."""

    date: datetime.date
    text: str
    line: str | None = None


@dataclass
class Budget:
    """A whole budget, with all its changes over time."""

    name: str
    start: datetime.date
    entry: Custom
    currency: str
    income: tuple[str, ...]
    cadence: str = "monthly"
    exclude: tuple[str, ...] = ()
    #: A fixed amount to use each period instead of income.
    allowance: Decimal | None = None
    #: Whether what's left (or overspent) moves to the next period.
    carry: bool = False
    changes: list[LineChange] = field(default_factory=list)
    tier_changes: list[TierChange] = field(default_factory=list)
    papers: list[Paper] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    holds: list[Hold] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)

    def lines(self, start: datetime.date, end: datetime.date) -> list[Line]:
        """
        The lines that apply in a period, in the order they are funded.

        Args:
            start: The first day of the period.
            end: The first day of the next one.
        """
        lines: dict[str, Line] = {}
        due_once = []
        for change in self.changes:
            if change.date >= end:
                continue
            if change.once:
                if change.date >= start:
                    due_once.append(change)
            elif change.ends:
                lines.pop(change.name, None)
            else:
                new = Line(change.name, position=change.position)
                line = lines.get(change.name) or new
                if change.share:
                    lines[change.name] = line.with_share(change.share)
                else:
                    lines[change.name] = replace(line, **change.values)
        for change in due_once:
            if change.name in lines and change.share:
                lines[change.name] = lines[change.name].with_share(change.share)
            elif change.name in lines:
                lines[change.name] = replace(lines[change.name], **change.values)
        return sorted(
            lines.values(), key=lambda line: (line.tier, line.order, line.position)
        )

    def funding(self, tier: int, end: datetime.date) -> str:
        """How a tier shares out its money, in the period up to ``end``."""
        funding = FUNDING[0]
        for change in self.tier_changes:
            if change.tier == tier and change.date < end:
                funding = change.funding
        return funding


def is_within(account: str, parent: str) -> bool:
    """Whether an account is another one, or beneath it."""
    return account == parent or account.startswith(f"{parent}:")


def match_depth(account: str, patterns: Iterable[str]) -> int:
    """
    Check an account against patterns.

    A pattern matches the account it names and everything beneath it. Each part
    may use ``*`` wildcards, e.g. ``Expenses:*:Gifts``.

    Returns:
        The number of parts in the longest pattern that matches; 0 if none do.
    """
    parts = account.split(":")
    depth = 0
    for pattern in patterns:
        wanted = pattern.split(":")
        if depth < len(wanted) <= len(parts) and all(
            fnmatchcase(part, want) for part, want in zip(parts, wanted)
        ):
            depth = len(wanted)
    return depth


def _parse_money(key: str, value: Any, currency: str) -> Decimal:
    """
    Read an amount, with or without its currency.

    Raises:
        ValueError: If it isn't a positive amount in the budget's currency.
    """
    if isinstance(value, Amount):
        if value.currency != currency:
            raise ValueError(f"'{key}' must be in {currency}, not {value.currency}")
        value = value.number
    if not isinstance(value, Decimal) or value < 0:
        raise ValueError(f"'{key}' must be an amount, e.g. 100.00 {currency}")
    return value


def _parse_value(key: str, value: Any, currency: str) -> Any:
    """
    Check one setting and convert it to the type that is stored.

    Raises:
        ValueError: If the value isn't usable.
    """
    if key in ("amount", "target", "allowance"):
        return _parse_money(key, value, currency)
    if key in ("percent", "percent-of-income"):
        if not isinstance(value, Decimal) or not 0 <= value <= 100:
            raise ValueError(f"'{key}' must be a number from 0 to 100")
        return value
    if key == "tier":
        if not isinstance(value, Decimal) or value < 1 or value % 1:
            raise ValueError("'tier' must be a whole number, 1 or more")
        return int(value)
    if key == "order":
        if not isinstance(value, Decimal):
            raise ValueError("'order' must be a number")
        return value
    if key == "due":
        if not isinstance(value, datetime.date):
            raise ValueError("'due' must be a date, without quotes")
        return value
    if key in ("carry", "overflow", "once"):
        if not isinstance(value, bool):
            raise ValueError(f"'{key}' must be TRUE or FALSE")
        return value
    if not isinstance(value, str) or not value:
        raise ValueError(f"'{key}' must be text in quotes")
    if key in ("income", "exclude", "accounts"):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if key == "cadence" and value not in CADENCES:
        raise ValueError(f"'cadence' must be one of: {', '.join(CADENCES)}")
    if key == "funding" and value not in FUNDING:
        raise ValueError(f"'funding' must be one of: {', '.join(FUNDING)}")
    if key == "type" and value not in LINE_TYPES:
        raise ValueError(f"'type' must be one of: {', '.join(LINE_TYPES)}")
    return value


def _check_line(line: Line) -> list[str]:
    """List the problems with a complete line."""
    problems = []
    if line.type in ("expense", "savings") and not line.has_formula:
        problems.append(f"'{line.name}' needs an 'amount', 'percent' or 'overflow'")
    for terms in (line, *line.shares):
        parts = (terms.amount, terms.percent, terms.percent_of_income)
        if terms.overflow and any(part is not None for part in parts):
            problems.append(
                f"'{line.name}': 'overflow' takes what's left in tier {terms.tier}, "
                "so it can't have an 'amount' or a 'percent' too"
            )
    if line.type in ("expense", "annual") and not line.accounts:
        problems.append(f"'{line.name}' needs 'accounts'")
    if line.type in ("annual", "target"):
        if line.target is None:
            problems.append(f"'{line.name}' needs a 'target'")
    elif line.target is not None:
        problems.append(f"'{line.name}': type '{line.type}' takes no 'target'")
    if line.due and line.type not in ("annual", "target"):
        problems.append(f"'{line.name}': type '{line.type}' takes no 'due'")
    if any(share.tier == line.tier for share in line.shares):
        problems.append(f"'{line.name}' is already in tier {line.tier}")
    if line.asset and match_depth(line.asset, line.accounts):
        # moving money there would count as spending it
        problems.append(f"'{line.name}': 'asset' can't be one of its 'accounts'")
    return problems


def _parse_number(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"'order' must be a number, not '{text}'") from None


def _own_row(line: Line | None, rows: Sequence[Row]) -> Row | None:
    """
    Find which of a table's rows for a line is for the line itself.

    The others are shares, as is a single row in a tier that already has one.
    """
    if not line:
        return rows[0]
    for row in rows:
        if row.tier in (None, line.tier):
            return row
    shared = {share.tier for share in line.shares}
    # it moves to a tier that it's not in yet
    return next((row for row in rows if row.tier not in shared), None)


class _Reader:
    """Holds what the steps of ``read_budgets`` share."""

    def __init__(self, entries: Sequence[Directive], options: dict[str, Any]) -> None:
        self.options = options
        self.accounts = {e.account for e in entries if isinstance(e, Open)}
        self.budgets: dict[str, Budget] = {}
        self.errors: list[BudgetError] = []
        #: Where each directive is in the ledger, by ``id``.
        self.positions: dict[int, tuple[int, int]] = {}
        #: The directives made from the rows of tables, by ``id``.
        self.from_rows: dict[int, Custom] = {}

    def error(self, entry: Custom, message: str) -> None:
        if id(entry) in self.from_rows:
            name = f"'{entry.values[1].value}'"
            message = message if name in message else f"{name}: {message}"
        self.errors.append(BudgetError(entry.meta, f"Budget: {message}", entry))

    def kind(self, entry: Custom) -> str | None:
        """Check the values after the directive's type, and return the first."""
        values = [value.value for value in entry.values]
        kind = values[0] if values else None
        if kind not in KINDS:
            self.error(entry, f"expected one of: {', '.join(KINDS)}")
            return None
        rest = values[1:]
        if kind == "tier":
            is_good = len(rest) == 1 and isinstance(rest[0], Decimal)
        elif kind == "carry-forward":
            is_good = len(rest) == 1 and (
                isinstance(rest[0], Amount)
                or bool(isinstance(rest[0], str) and TIER_NAME.fullmatch(rest[0]))
            )
        elif kind == "transfer":
            is_good = (
                len(rest) in (2, 3)
                and all(isinstance(name, str) and name for name in rest[:-1])
                and isinstance(rest[-1], Amount)
            )
        else:
            is_good = len(rest) == VALUE_COUNTS.get(kind, 1) and (
                not rest or bool(isinstance(rest[0], str) and rest[0])
            )
        if not is_good:
            wanted = {
                "start": "nothing",
                "tier": "the tier's number, without quotes",
                "table": "the table, in quotes",
                "carry-forward": "an amount, which can be negative, or a tier, "
                'e.g. "Tier 2"',
                "transfer": "the fund it's from, the one it's to (if any) and an amount",
                "note": "the text of the note",
                "add": "a line's name and an amount",
                "reduce": "a line's name and an amount",
            }.get(kind, "a line's name")
            self.error(entry, f'"{kind}" must be followed by {wanted}')
            return None
        return kind

    def values(
        self, entry: Custom, known: Sequence[str], currency: str, extra: Sequence[str]
    ) -> dict[str, Any]:
        """Read the settings under a directive, reporting any it can't take."""
        values = {}
        for key, value in entry.meta.items():
            if key in ("filename", "lineno", "budget", *extra) or key.startswith("__"):
                continue
            if key not in known:
                names = ", ".join(sorted({*known, *extra})) or "none"
                self.error(entry, f"unknown setting '{key}' (known: {names})")
                continue
            name = key.replace("-", "_")
            if key == "target":
                is_foreign = isinstance(value, Amount) and value.currency != currency
                values["foreign_target"] = value if is_foreign else None
                value = value.number if is_foreign else value
            if value is None:  # `amount:` with nothing after it: back to the default
                if known is LINE_KEYS:
                    values[name] = Line.__dataclass_fields__[name].default
                continue
            try:
                values[name] = _parse_value(key, value, currency)
            except ValueError as error:
                self.error(entry, str(error))
        for key in ("income", "accounts"):
            # a typo here would silently leave money out
            for pattern in values.get(key, ()):
                if not any(match_depth(acct, [pattern]) for acct in self.accounts):
                    self.error(entry, f"'{key}': no account matches '{pattern}'")
        asset = values.get("asset")
        if asset and not any(is_within(account, asset) for account in self.accounts):
            self.error(entry, f"'asset': there is no account '{asset}'")
        return values

    def start(self, entry: Custom) -> None:
        name = entry.meta.get("budget", DEFAULT_NAME)
        if name in self.budgets:
            self.error(entry, f"'{name}' was already started")
            return
        currency = entry.meta.get("currency") or next(
            iter(self.options.get("operating_currency") or ()), None
        )
        if not isinstance(currency, str):
            self.error(
                entry, "no currency: set 'currency', or the 'operating_currency' option"
            )
            currency = ""
        settings = {"currency": currency, "income": (self.options["name_income"],)}
        settings |= self.values(entry, SETTINGS, currency, extra=("comment",))
        self.budgets[name] = Budget(name, entry.date, entry, **settings)

    def budget(self, entry: Custom) -> Budget | None:
        """The budget a directive belongs to."""
        name = entry.meta.get("budget", DEFAULT_NAME)
        budget = self.budgets.get(name)
        if not budget:
            self.error(entry, f"there is no \"start\" for the budget '{name}'")
        elif entry.date < budget.start:
            self.error(entry, f"this is before the budget starts, on {budget.start}")
            return None
        return budget

    def change(self, entry: Custom, kind: str, budget: Budget) -> None:
        name = entry.values[1].value
        known = LINE_KEYS if kind != "end" else ()
        values = self.values(entry, known, budget.currency, extra=("comment",))
        budget.changes.append(
            LineChange(
                entry.date,
                name,
                values,
                entry,
                once=kind == "adjust",
                ends=kind == "end",
                position=self.positions[id(entry)],
            )
        )

    def table(self, entry: Custom, budget: Budget) -> None:
        """Read a table, as if each row were a directive of its own."""
        settings = self.values(entry, TABLE_KEYS, budget.currency, extra=("comment",))
        once = settings.get("once", False)
        table = parse_table(entry.values[1].value)
        for offset, message in table.problems:
            meta = {**entry.meta, "lineno": entry.meta["lineno"] + offset}
            self.errors.append(BudgetError(meta, f"Budget: {message}", entry))
        # only the changes so far, without any that are for one period
        latest = budget.lines(datetime.date.max, datetime.date.max)
        lines = {line.name: line for line in latest}
        rows: dict[str, list[Row]] = {}
        for row in table.rows:
            rows.setdefault(row.name, []).append(row)
        for name, group in rows.items():
            own = _own_row(lines.get(name), group)
            for row in sorted(group, key=lambda row: row is not own):
                self.row(entry, budget, row, lines.get(name), row is own, once)
            tiers = [row.tier for row in group]
            if len(set(tiers)) < len(tiers):
                self.error(entry, f"'{name}' is in the same tier of a table twice")

    def row(
        self,
        entry: Custom,
        budget: Budget,
        row: Row,
        line: Line | None,
        is_own: bool,
        once: bool,
    ) -> None:
        """
        Turn a row into a directive, and read that.

        Args:
            entry: The table.
            budget: The table's budget.
            row: The row.
            line: How the line was before the table, if there was one.
            is_own: Whether the row is for the line, and not a share.
            once: Whether it's for a single period.
        """
        cells = row.cells
        meta: dict[str, Any] = {
            "filename": entry.meta.get("filename"),
            "lineno": entry.meta["lineno"] + row.offset,
        }
        kind = ("adjust" if once else "line") if is_own else "share"
        made = Custom(meta, entry.date, DIRECTIVE, [Value(kind), Value(row.name)])
        self.from_rows[id(made)] = made
        index, _ = self.positions[id(entry)]
        self.positions[id(made)] = (index, row.offset)

        if row.tier:
            meta["tier"] = Decimal(row.tier)
        if "comment" in cells:
            meta["comment"] = cells["comment"]
        is_ending = cells.get("budget", "").casefold() == END
        try:
            if "order" in cells:
                meta["order"] = _parse_number(cells["order"])
            if is_ending:
                meta["percent"] = Decimal()
            elif "budget" in cells:
                meta |= parse_budget(cells["budget"])
            if "target" in cells:
                meta |= parse_target(cells["target"], entry.date.year)
        except ValueError as error:
            self.error(made, str(error))
            return

        if not is_own:
            extra = sorted(cells.keys() - {"budget", "order", "comment"})
            if extra:
                self.error(made, f"put its {' and '.join(extra)} in its own tier")
            if cells.get("budget", SUGGESTED).casefold() == SUGGESTED:
                self.error(made, f"say what it gets from tier {row.tier}")
            self.share(made, budget, once)
        elif is_ending:
            if once:
                self.error(made, "a line can't end for one period; budget 0 instead")
            kind = "end"
            for key in ("tier", "order", "percent"):
                meta.pop(key, None)
            self.change(made, kind, budget)
        else:
            for key in ("accounts", "asset"):
                if key in cells:
                    is_none = cells[key].casefold() == "none"
                    meta[key] = None if is_none else cells[key]
            if "type" in cells:
                meta["type"] = cells["type"].casefold()
            elif "type" not in meta and (not line or "target" in cells):
                accounts = meta.get("accounts", line and line.accounts)
                meta["type"] = "expense" if accounts else "savings"
            self.change(made, kind, budget)
        self.note(made, kind, budget)

    def share(self, entry: Custom, budget: Budget, once: bool = False) -> None:
        name = entry.values[1].value
        values = self.values(entry, SHARE_KEYS, budget.currency, extra=("comment",))
        if "tier" not in entry.meta:
            self.error(entry, "a \"share\" needs a 'tier'")
        if (
            not {"amount", "percent", "percent-of-income", "overflow"}
            & entry.meta.keys()
        ):
            self.error(entry, "a \"share\" needs an 'amount', 'percent' or 'overflow'")
        position = self.positions[id(entry)]
        share = Share(**{"tier": 0, **values}, position=position)
        budget.changes.append(
            LineChange(entry.date, name, {}, entry, once=once, share=share)
        )

    def tier(self, entry: Custom, budget: Budget) -> None:
        values = self.values(entry, TIER_KEYS, budget.currency, extra=("comment",))
        if "funding" not in entry.meta:
            self.error(entry, "a \"tier\" needs 'funding'")
        try:
            number = _parse_value("tier", entry.values[1].value, budget.currency)
        except ValueError as error:
            self.error(entry, str(error))
            return
        funding = values.get("funding", FUNDING[0])
        budget.tier_changes.append(TierChange(entry.date, number, funding))

    def paper(self, entry: Custom, kind: str, budget: Budget) -> None:
        name = entry.values[1].value
        self.values(entry, (), budget.currency, extra=("comment",))
        amount = Decimal()
        if kind != "clear":
            try:
                amount = _parse_money(kind, entry.values[2].value, budget.currency)
            except ValueError as error:
                self.error(entry, str(error))
        if not any(change.name == name for change in budget.changes):
            self.error(entry, f"there is no line '{name}'")
        budget.papers.append(Paper(entry.date, kind, name, amount, entry))

    def transfer(self, entry: Custom, budget: Budget) -> None:
        """Read a "transfer" between funds, or from one to the top of tier 1."""
        self.values(entry, (), budget.currency, extra=("comment",))
        *names, amount = [value.value for value in entry.values[1:]]
        try:
            number = _parse_money("transfer", amount, budget.currency)
        except ValueError as error:
            self.error(entry, str(error))
            return
        if len(set(names)) < len(names):
            self.error(entry, f"'{names[0]}' can't have a \"transfer\" to itself")
        for name, kind in zip(names, ("reduce", "add")):
            if not any(change.name == name for change in budget.changes):
                self.error(entry, f"there is no line '{name}'")
            budget.papers.append(Paper(entry.date, kind, name, number, entry, True))
        if len(names) == 1:
            budget.moves.append(Move(entry.date, number, from_fund=True))

    def move(self, entry: Custom, budget: Budget) -> None:
        """Read a "carry-forward"."""
        self.values(entry, (), budget.currency, extra=("comment",))
        amount = entry.values[1].value
        if isinstance(amount, str):
            number = int(TIER_NAME.fullmatch(amount)[1])
            budget.holds.append(Hold(entry.date, number, entry))
            return
        if amount.currency != budget.currency:
            self.error(
                entry,
                f'"carry-forward" must be in {budget.currency}, not {amount.currency}',
            )
        budget.moves.append(Move(entry.date, amount.number))

    def note(self, entry: Custom, kind: str, budget: Budget) -> None:
        """Keep a "note", or the ``comment`` on any other directive."""
        if kind == "note":
            self.values(entry, (), budget.currency, extra=("line",))
            text, line = entry.values[1].value, entry.meta.get("line")
        else:
            text = entry.meta.get("comment")
            line = None
            if len(entry.values) > 1 and kind not in ("table", "carry-forward"):
                line = entry.values[1].value
            if kind == "tier":
                line = f"Tier {line}"
            if kind == "transfer" and len(entry.values) == 4:
                line = f"{line} to {entry.values[2].value}"
        if text:
            budget.notes.append(Note(entry.date, str(text), line))

    def check_changes(self, budget: Budget) -> None:
        """Check each line as it stands after every change."""
        lines: dict[str, Line] = {}
        for change in budget.changes:
            line = lines.get(change.name)
            if not line and (change.once or change.ends or change.share):
                self.error(change.entry, f"there is no line '{change.name}' yet")
                continue
            if change.ends:
                del lines[change.name]
                continue
            line = replace(line or Line(change.name), **change.values)
            if change.share:
                line = line.with_share(change.share)
            for problem in _check_line(line):
                self.error(change.entry, problem)
            if not change.once:
                lines[change.name] = line


def read_budgets(
    entries: Iterable[Directive], options: dict[str, Any]
) -> tuple[list[Budget], list[BudgetError]]:
    """
    Read every ``custom "advanced-budget"`` directive.

    If anything is wrong, no budgets are returned: figures from a half-read
    budget would mislead.

    Args:
        entries: The ledger's directives, in date order.
        options: Beancount's options map.

    Returns:
        The budgets in the order they start, and any errors.
    """
    entries = list(entries)
    reader = _Reader(entries, options)
    found = []
    for entry in entries:
        if isinstance(entry, Custom) and entry.type == DIRECTIVE:
            kind = reader.kind(entry)
            if kind:
                found.append((entry, kind))

    reader.positions = {id(entry): (index, 0) for index, (entry, _) in enumerate(found)}

    # Beancount orders a day's directives by line number, even across files. So
    # that it doesn't matter how a budget is split up, take the kinds in turn.
    for entry, kind in found:
        if kind == "start":
            reader.start(entry)
    rank = {"line": 0, "share": 1, "end": 2, "table": 3, "adjust": 4}
    belongs = [(entry, kind, reader.budget(entry)) for entry, kind in found]
    for entry, kind, budget in sorted(
        (item for item in belongs if item[2] and item[1] in rank),
        key=lambda item: (item[0].date, rank[item[1]]),
    ):
        if kind == "share":
            reader.share(entry, budget)
        elif kind == "table":
            reader.table(entry, budget)
        else:
            reader.change(entry, kind, budget)
    for entry, kind, budget in belongs:
        if budget:
            if kind == "tier":
                reader.tier(entry, budget)
            elif kind in PAPER:
                reader.paper(entry, kind, budget)
            elif kind == "transfer":
                reader.transfer(entry, budget)
            elif kind == "carry-forward":
                reader.move(entry, budget)
            reader.note(entry, kind, budget)
    for budget in reader.budgets.values():
        reader.check_changes(budget)
    return ([] if reader.errors else list(reader.budgets.values())), reader.errors


def first_period(budget: Budget) -> datetime.date:
    """The first day of a budget's first period, which may be before its start."""
    return period_start(budget.start, budget.cadence)
