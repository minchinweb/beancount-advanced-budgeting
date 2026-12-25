# Copyright (c) 2026 William Minchin
"""
Reads and writes budgets as tables, with a row for each line.

A table is the text of a ``"table"`` directive::

    Line      | Budget   | Accounts       | Target
    # Tier 1
    Rent      | 1400     | Expenses:Rent
    # Tier 2
    Fun       | 50 + 10% | Expenses:Fun
    New roof  | rest     |                | 9000 by 2027-06-01

This turns each cell into the settings that the other directives use, and
``config.py`` takes it from there. An empty cell changes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
import datetime
from decimal import Decimal
import re
from typing import TYPE_CHECKING, Any

from beancount.core.amount import Amount

if TYPE_CHECKING:
    from .config import Line, Share

COLUMNS = ("line", "budget", "accounts", "target", "asset", "type", "order", "comment")
#: What the cells are, in a table without a header.
USUAL = COLUMNS[:5]
END, REST, SUGGESTED, NONE = "end", "rest", "suggested", "none"
#: What to write in a cell to take its setting away.
CLEARED = {
    "budget": SUGGESTED,
    "accounts": NONE,
    "target": NONE,
    "asset": NONE,
    "order": "0",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

HEADING = re.compile(r"#+\s*tier\s+(\d+)\s*:?\s*(.*)", re.IGNORECASE)
# a "$" is how spreadsheets copy an amount; it means the budget's currency
MONEY = r"\$?\s*(\d[\d,]*(?:\.\d+)?|\.\d+)\s*([A-Z][A-Z0-9'._-]*[A-Z0-9])?"
PERCENT = re.compile(r"(\d+(?:\.\d+)?|\.\d+)\s*%(\s*of\s+income)?", re.IGNORECASE)
TARGET = re.compile(
    MONEY + r"\s*(/\s*(?:year|yr)|(?:a|per)\s+year)?\s*(?:(?:by|due)\b)?\s*(.*)"
)


@dataclass
class Row:
    """One row: a line, or what it gets from another tier."""

    name: str
    tier: int | None = None
    #: By column, without ``line`` or any that are empty.
    cells: dict[str, str] = field(default_factory=dict)
    #: Where it is, counting from the table's first line of text.
    offset: int = 0
    #: The comments above it.
    before: list[str] = field(default_factory=list)
    #: Whether it's for what the line gets from a tier that isn't its own.
    is_share: bool = False


@dataclass
class Table:
    """A table, as it's written."""

    rows: list[Row] = field(default_factory=list)
    #: What comes after a tier's number, in its heading.
    headings: dict[int, str] = field(default_factory=dict)
    #: Comments after the last row.
    after: list[str] = field(default_factory=list)
    #: Where, and what's wrong.
    problems: list[tuple[int, str]] = field(default_factory=list)


def parse_table(text: str) -> Table:
    """Split a table into rows. Their cells aren't checked."""
    table = Table()
    columns: Sequence[str] = USUAL
    tier = None
    is_first = True
    for offset, raw in enumerate(text.splitlines()):
        content = raw.strip()
        if not content or not content.strip("-|:+ "):  # blank, or a drawn line
            continue
        if content.startswith(";"):
            table.after.append(content)
            continue
        if content.startswith("#"):
            heading = HEADING.fullmatch(content)
            if heading and int(heading[1]):
                tier = int(heading[1])
                if heading[2] or tier not in table.headings:
                    table.headings[tier] = heading[2]
            else:
                message = f"expected a heading like '# Tier 2', not '{content}'"
                table.problems.append((offset, message))
            continue
        if len(content) > 1 and content[0] == content[-1] == "|":
            content = content[1:-1]
        cells = [cell.strip() for cell in content.split("|")]
        if is_first and cells[0].casefold() == "line":
            is_first = False
            columns = [cell.casefold() for cell in cells]
            for column in columns:
                if column not in COLUMNS or columns.count(column) > 1:
                    known = ", ".join(COLUMNS).title()
                    message = f"unknown or repeated column '{column}' (known: {known})"
                    table.problems.append((offset, message))
            continue
        is_first = False
        if any(cells[len(columns) :]):
            message = f"'{cells[0]}' has more cells than there are columns"
            table.problems.append((offset, message))
        if not cells[0]:
            table.problems.append((offset, "a row has no line's name"))
            continue
        found = {column: cell for column, cell in zip(columns[1:], cells[1:]) if cell}
        table.rows.append(Row(cells[0], tier, found, offset, table.after))
        table.after = []
    return table


def format_table(table: Table) -> str:
    """
    Write a table, with its columns lined up and its rows in order of tier.

    Raises:
        ValueError: If a cell has something that a table can't hold.
    """
    for row in table.rows:
        for cell in (row.name, *row.cells.values()):
            if "|" in cell or len(cell.splitlines()) > 1:
                raise ValueError(f"'{row.name}': a cell can't have '|' or a new line")
        if not row.name or row.name.startswith(("#", ";")):
            raise ValueError(f"a line can't be called '{row.name}'")
    used = {column for row in table.rows for column in row.cells}
    columns = [name for name in COLUMNS if name in used or name in ("line", "budget")]
    grid = [[name.title() for name in columns]]
    for row in table.rows:
        grid.append([row.name, *(row.cells.get(name, "") for name in columns[1:])])
    widths = [max(len(cells[i]) for cells in grid) for i in range(len(columns))]
    written = [
        " | ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip(" |")
        for cells in grid
    ]

    text = [written[0]]
    for tier in sorted({row.tier for row in table.rows}, key=lambda tier: tier or 0):
        if tier:
            heading = table.headings.get(tier)
            text += ["", f"# Tier {tier}" + (f": {heading}" if heading else "")]
        for row, line in zip(table.rows, written[1:]):
            if row.tier == tier:
                text += [*row.before, line]
    text += table.after
    return "\n" + "".join(f"  {line}".rstrip() + "\n" for line in text)


# Cells


def _money(number: str, currency: str | None) -> Decimal | Amount:
    value = Decimal(number.replace(",", ""))
    return Amount(value, currency) if currency else value


def parse_budget(text: str) -> dict[str, Any]:
    """
    Read a formula, such as ``50 + 10%``.

    Returns:
        ``amount``, ``percent``, ``percent-of-income`` and ``overflow``, with ``None``
        for those it doesn't use.

    Raises:
        ValueError: If it isn't one.
    """
    keys = ("amount", "percent", "percent-of-income", "overflow")
    found: dict[str, Any] = dict.fromkeys(keys)
    word = text.casefold()
    if word in (REST, "overflow"):
        return {**found, "overflow": True}
    if word == SUGGESTED:
        return found
    for term in text.split("+"):
        percent = PERCENT.fullmatch(term.strip())
        money = re.fullmatch(MONEY, term.strip())
        key = "amount"
        if percent:
            key = "percent-of-income" if percent[2] else "percent"
        if not (percent or money) or found[key] is not None:
            raise ValueError(
                f"can't read the budget '{text}'; write it like 100, 10%, 100 + 10%, "
                f"10% of income, {REST}, {SUGGESTED} or {END}"
            )
        found[key] = Decimal(percent[1]) if percent else _money(*money.groups())
    return found


def _parse_due(text: str, year: int) -> datetime.date | None:
    """Read a date, which may be only a month and a day."""
    try:
        if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", text):
            return datetime.date(*map(int, text.split("-")))
        words = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})", text)
        if words and words[1].title() in MONTHS:
            month, day = MONTHS.index(words[1].title()) + 1, int(words[2])
            if (month, day) == (2, 29):
                year -= year % 4  # the only years that have one
            return datetime.date(year, month, day)
    except ValueError:
        pass
    return None


def parse_target(text: str, year: int) -> dict[str, Any]:
    """
    Read a target, such as ``1140/year Jun 15`` or ``9000 by 2027-06-01``.

    Args:
        text: The cell.
        year: For a yearly date, which doesn't say.

    Returns:
        ``target``, ``due`` and, unless it's ``none``, ``type``.

    Raises:
        ValueError: If it isn't one.
    """
    if text.casefold() == NONE:
        return {"target": None, "due": None}
    match = TARGET.fullmatch(text)
    if match:
        number, currency, is_yearly, day = match.groups()
        due = _parse_due(day, year) if day else None
        has_year = day[:4].isdigit()
        if due or not day:
            if is_yearly or has_year or not day:
                return {
                    "target": _money(number, currency),
                    "due": due,
                    "type": "annual" if is_yearly else "target",
                }
    raise ValueError(
        f"can't read the target '{text}'; write it like 9000, 9000 by 2027-06-01, "
        "600/year or 600/year Jun 15"
    )


def _number(number: Decimal) -> str:
    return f"{number:f}"


def budget_cell(terms: Line | Share) -> str:
    """Write a line's formula. It's empty if the line takes what's suggested."""
    if terms.overflow:
        return REST
    parts = []
    if terms.amount is not None:
        parts.append(_number(terms.amount))
    if terms.percent is not None:
        parts.append(f"{_number(terms.percent.normalize())}%")
    if terms.percent_of_income is not None:
        parts.append(f"{_number(terms.percent_of_income.normalize())}% of income")
    return " + ".join(parts)


def target_cell(line: Line) -> str:
    """Write a line's target."""
    if line.target is None:
        return ""
    text = _number(line.target)
    if line.foreign_target:
        text += f" {line.foreign_target.currency}"
    if line.type == "annual":
        text += "/year"
        if line.due:
            text += f" {MONTHS[line.due.month - 1]} {line.due.day}"
    elif line.due:
        text += f" by {line.due}"
    return text


def rows_for(lines: Iterable[Line]) -> list[Row]:
    """Write lines as rows, in the order they're funded."""
    found = []
    for line in lines:
        cells = {
            "budget": budget_cell(line),
            "accounts": ", ".join(line.accounts),
            "target": target_cell(line),
            "asset": line.asset or "",
            "type": "" if line.type == usual_type(line) else line.type,
            "order": _number(line.order) if line.order else "",
        }
        found.append((line.tier, line.order, line.position, Row(line.name)))
        found[-1][-1].cells = cells
        for share in line.shares:
            cells = {
                "budget": budget_cell(share),
                "order": _number(share.order) if share.order else "",
            }
            row = Row(line.name, cells=cells, is_share=True)
            found.append((share.tier, share.order, share.position, row))
    found.sort(key=lambda item: item[:3])
    for tier, _, _, row in found:
        row.tier = tier
        row.cells = {column: cell for column, cell in row.cells.items() if cell}
    return [row for *_, row in found]


def usual_type(line: Line) -> str:
    """The type a line has, unless its row says."""
    if line.target is not None:
        return line.type if line.type in ("annual", "target") else "target"
    return "expense" if line.accounts else "savings"


def _type_of(cells: dict[str, str]) -> str:
    """The type that a line's complete row gives it."""
    if "type" in cells:
        return cells["type"].casefold()
    target = cells.get("target", NONE)
    if target.casefold() != NONE:
        match = TARGET.fullmatch(target)
        return "annual" if match and match[3] else "target"
    accounts = cells.get("accounts", NONE)
    return "savings" if accounts.casefold() == NONE else "expense"


# Changes


def changed_rows(
    before: Sequence[Row], after: Sequence[tuple[Row, tuple[str, int] | None]]
) -> list[Row]:
    """
    Find the rows to write, to get from one whole budget to another.

    Args:
        before: From ``rows_for``.
        after: Each row that's wanted, with the name and tier it had before.

    Raises:
        ValueError: If a line was renamed, as its balance would be lost.
    """
    old = {(row.name, row.tier): row for row in before}
    own_tier = {row.name: row.tier for row in before if not row.is_share}
    kept = {was for _, was in after if was}
    wanted = []
    for row, was in after:
        key = (row.name, row.tier or 1)
        if not was and key in old and key not in kept:  # taken out and put back
            was = key
            kept.add(key)
        wanted.append((row, was))

    gone = {name for name, tier in own_tier.items() if (name, tier) not in kept}
    found = [
        Row(row.name, row.tier, {"budget": END}, is_share=row.is_share)
        for key, row in old.items()
        if key not in kept and not (row.is_share and row.name in gone)
    ]
    new_shares = set()
    for row, was in wanted:
        if not was:
            found.append(Row(row.name, row.tier or 1, dict(row.cells)))
            if row.name in own_tier:
                new_shares.add(row.name)
            continue
        original = old[was]
        if row.name != original.name:
            raise ValueError(
                f"'{original.name}' can't be renamed, as that would lose its history; "
                "add a new line, and take this one out"
            )
        if row.name in gone:
            continue
        tier = row.tier or original.tier
        if original.is_share and tier != original.tier:
            found.append(Row(row.name, original.tier, {"budget": END}, is_share=True))
            found.append(Row(row.name, tier, dict(row.cells), is_share=True))
            new_shares.add(row.name)
            continue
        cells = {}
        for column in COLUMNS[1:]:
            cell = row.cells.get(column, "")
            if cell != original.cells.get(column, ""):
                cells[column] = cell or CLEARED.get(column, "")
                if original.is_share and column == "budget" and not cell:
                    cells[column] = END
        # a target says what type it is, but otherwise a line keeps the one it had
        kind = _type_of(row.cells)
        says_type = "type" not in row.cells and cells.get("target", NONE) != NONE
        if not original.is_share and kind != _type_of(original.cells) and not says_type:
            cells["type"] = kind
        cells = {column: cell for column, cell in cells.items() if cell}
        if cells or tier != original.tier:
            found.append(Row(row.name, tier, cells, is_share=original.is_share))
        if not original.is_share:
            own_tier[row.name] = tier
    # a row in a new tier moves the line there, unless its own row is there too
    for name in new_shares - gone:
        if not any((row.name, row.tier) == (name, own_tier[name]) for row in found):
            found.append(Row(name, own_tier[name]))
    return found
