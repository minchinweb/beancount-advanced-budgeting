# Copyright (c) 2026 William Minchin
"""
Edits the budget's tables, for the Fava page.

You can edit a table that's in the ledger, or the whole budget as it stands in some
period. For the second, only what you changed is written, as a new table. Nothing is
written if it would leave a mistake in the budget.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import datetime
import hashlib
import re
from typing import Any

from beancount.core.data import Close, Custom, Directive, Open

from .config import (
    DEFAULT_NAME,
    DIRECTIVE,
    Budget,
    Value,
    read_budgets,
)
from .periods import next_period, period_label, period_start
from .tables import (
    COLUMNS,
    Row,
    Table,
    changed_rows,
    format_table,
    parse_table,
    rows_for,
)

NEW, ONCE = "new", "once"
STALE = "The budget has changed since you opened this. Reload the page and try again."
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "b": "\b"}
FIND_TABLE = re.compile(
    r'[^\n]*?\bcustom\s+"advanced-budget"\s+"table"\s+"((?:[^"\\]|\\.)*)"', re.DOTALL
)


class EditError(ValueError):
    """Why a change can't be saved, to show on the page."""


@dataclass
class Editor:
    """What the grid shows, and where it goes when it's saved."""

    #: ``"new"``, ``"once"`` or a table's ID.
    target: str
    title: str
    #: The date of the table.
    date: datetime.date
    rows: list[Row]
    #: Changes if the budget does, so that nobody's work is written over.
    version: str = ""
    #: The table being edited, if it's in the ledger already.
    entry: Custom | None = None
    table: Table = field(default_factory=Table)

    def __post_init__(self) -> None:
        text = repr((self.target, self.date, self.rows, self.table))
        self.version = _digest(text)


@dataclass
class Link:
    """Another thing to edit."""

    target: str
    date: datetime.date
    label: str


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n")


def list_tables(
    entries: Sequence[Directive], budget: Budget
) -> list[tuple[str, Custom]]:
    """A budget's tables, newest first, each with an ID."""
    found = []
    for entry in entries:
        if (
            isinstance(entry, Custom)
            and entry.type == DIRECTIVE
            and entry.values[0].value == "table"
            and entry.meta.get("budget", DEFAULT_NAME) == budget.name
        ):
            place = (
                entry.meta["filename"],
                entry.meta["lineno"],
                entry.values[1].value,
            )
            found.append((_digest(repr(place)), entry))
    return found[::-1]


def table_label(entry: Custom) -> str:
    """What to call a table."""
    return f"{entry.date}{' (one period)' if entry.meta.get('once') else ''}"


def account_choices(
    entries: Sequence[Directive], options: dict[str, Any], date: datetime.date
) -> dict[str, list[str]]:
    """
    List the accounts to offer while typing, by column.

    Accounts closed before ``date`` are left out. Parents are included, as they stand
    for everything beneath them.
    """
    closed = {e.account for e in entries if isinstance(e, Close) and e.date < date}
    found = set()
    for entry in entries:
        if isinstance(entry, Open) and entry.account not in closed:
            parts = entry.account.split(":")
            found |= {":".join(parts[:count]) for count in range(2, len(parts) + 1)}
    expenses, assets = f"{options['name_expenses']}:", f"{options['name_assets']}:"
    return {
        # it can be any account, such as one that you move savings to
        "accounts": sorted(
            found, key=lambda name: (not name.startswith(expenses), name)
        ),
        "asset": sorted(name for name in found if name.startswith(assets)),
    }


def open_editor(
    entries: Sequence[Directive], budget: Budget, target: str, date: datetime.date
) -> Editor:
    """
    Get the grid ready.

    Args:
        entries: The ledger's directives.
        budget: The budget to edit.
        target: ``"new"`` for changes from a period on, ``"once"`` for changes to one
            period, or the ID of a table.
        date: Any day of the period to change. It isn't used for a table.

    Raises:
        EditError: If there's no such table, or the budget hadn't started.
    """
    if target not in (NEW, ONCE):
        entry = dict(list_tables(entries, budget)).get(target)
        if not entry:
            raise EditError(STALE)
        table = parse_table(entry.values[1].value)
        title = f"The table of {entry.date}"
        return Editor(target, title, entry.date, table.rows, "", entry, table)

    start = period_start(date, budget.cadence)
    end = next_period(start, budget.cadence)
    if end <= budget.start:
        raise EditError(f"The budget starts on {budget.start}.")
    is_once = target == ONCE
    # after everything else in the period, or that would undo these changes
    dates = [
        change.date
        for change in budget.changes
        if start <= change.date < end and (is_once or not change.once)
    ]
    label = period_label(start, budget.cadence)
    return Editor(
        target,
        f"{label} only" if is_once else f"From {label} on",
        max(start, budget.start, *dates),
        # nothing is both from the end on and before it, so this leaves out changes
        # for one period
        rows_for(budget.lines(start if is_once else end, end)),
    )


def neighbours(
    entries: Sequence[Directive], budget: Budget, editor: Editor, date: datetime.date
) -> tuple[Link | None, Link | None]:
    """
    Find what to edit before and after this.

    For a table, that's the ones on either side. Otherwise, it's the closest periods
    that change the budget.

    Args:
        entries: The ledger's directives.
        budget: The budget being edited.
        editor: What's being edited now.
        date: Any day of its period.
    """
    if editor.entry:
        links = [
            Link(key, date, table_label(entry))
            for key, entry in reversed(list_tables(entries, budget))
        ]
        at = [link.target for link in links].index(editor.target)
        before, after = links[:at], links[at + 1 :]
    else:
        dates = [
            change.date
            for change in budget.changes
            if editor.target == ONCE or not change.once
        ]
        starts = {period_start(day, budget.cadence) for day in [budget.start, *dates]}
        links = [
            Link(editor.target, start, period_label(start, budget.cadence))
            for start in sorted(starts)
        ]
        now = period_start(date, budget.cadence)
        before = [link for link in links if link.date < now]
        after = [link for link in links if link.date > now]
    return before[-1] if before else None, after[0] if after else None


def _read_rows(data: Any) -> list[tuple[Row, int | None]]:
    """
    Check the rows that the page sent.

    Returns:
        Each row, and which of the editor's rows it was, unless it's new.

    Raises:
        EditError: If they aren't usable.
    """
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise EditError("There are no rows.")
    found = []
    for item in data:
        cells = {
            name: " ".join(str(item.get(name) or "").split())
            for name in ("tier", *COLUMNS)
        }
        if not any(cell for name, cell in cells.items() if name != "tier"):
            continue
        name, tier = cells.pop("line"), cells.pop("tier")
        if not name:
            raise EditError(f"A row has no line's name: {' '.join(cells.values())}")
        if tier and not (tier.isascii() and tier.isdigit() and 0 < int(tier) < 1000):
            raise EditError(f"'{name}': the tier must be a whole number, 1 or more")
        row = Row(name, int(tier) if tier else None)
        row.cells = {column: cell for column, cell in cells.items() if cell}
        index = item.get("index")
        found.append((row, index if isinstance(index, int) else None))
    return found


def new_text(editor: Editor, data: Any) -> str:
    """
    Write the table to save, from the rows that the page sent.

    Raises:
        EditError: If they aren't usable, or nothing changed.
    """
    rows = _read_rows(data)
    indexes = [index for _, index in rows if index is not None]
    if len(set(indexes)) < len(indexes) or any(
        not 0 <= index < len(editor.rows) for index in indexes
    ):
        raise EditError(STALE)
    try:
        if editor.entry:
            table = Table(
                [row for row, _ in rows], editor.table.headings, editor.table.after
            )
            for row, index in rows:
                if index is not None:
                    row.before = editor.rows[index].before
            # keep the comments of rows that are gone
            for index, row in enumerate(editor.rows):
                if index not in indexes:
                    table.after = [*row.before, *table.after]
        else:
            before = editor.rows
            after = [
                (
                    row,
                    (
                        None
                        if index is None
                        else (before[index].name, before[index].tier or 1)
                    ),
                )
                for row, index in rows
            ]
            table = Table(changed_rows(before, after))
            if not table.rows:
                raise EditError("Nothing has changed.")
        return format_table(table)
    except EditError:
        raise
    except ValueError as error:
        raise EditError(str(error)) from error


def check(
    entries: Sequence[Directive],
    options: dict[str, Any],
    editor: Editor,
    budget: Budget,
    text: str,
) -> None:
    """
    Make sure that the budget would still be right.

    Raises:
        EditError: With every mistake, one to a line.
    """
    values = [Value("table"), Value(text)]
    if editor.entry:
        changed = editor.entry._replace(values=values)
        entries = [changed if entry is editor.entry else entry for entry in entries]
    else:
        meta: dict[str, Any] = {"filename": "", "lineno": 0, "budget": budget.name}
        if editor.target == ONCE:
            meta["once"] = True
        entries = [*entries, Custom(meta, editor.date, DIRECTIVE, values)]
    _, errors = read_budgets(entries, options)
    if errors:
        messages = dict.fromkeys(error.message for error in errors)
        raise EditError("\n".join(message.split(": ", 1)[-1] for message in messages))


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _unescape(text: str) -> str:
    return re.sub(
        r"\\(.)", lambda match: ESCAPES.get(match[1], match[1]), text, flags=re.DOTALL
    )


def write(source: str, editor: Editor, budget: Budget, text: str) -> str:
    """
    Put the table into the text of a ledger file.

    Args:
        source: The file. For a table that's already in the ledger, the one it's in.
        editor: What's being edited.
        budget: The budget it belongs to.
        text: The table.

    Returns:
        The file, with nothing else changed.

    Raises:
        EditError: If the table isn't where it should be.
    """
    if not editor.entry:
        lines = [f'{editor.date} custom "advanced-budget" "table" "{_escape(text)}"']
        if budget.name != DEFAULT_NAME:
            lines.append(f'  budget: "{_escape(budget.name)}"')
        if editor.target == ONCE:
            lines.append("  once: TRUE")
        return source.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n"
    start = 0
    for _ in range(editor.entry.meta["lineno"] - 1):
        start = source.find("\n", start) + 1
    match = FIND_TABLE.match(source, start)
    if not match or _clean(_unescape(match[1])) != _clean(editor.entry.values[1].value):
        raise EditError(STALE)
    return source[: match.start(1)] + _escape(text) + source[match.end(1) :]


def file_for(entries: Sequence[Directive], editor: Editor, budget: Budget) -> str:
    """The file to write to: where the table is, or else the budget's latest one."""
    if editor.entry:
        return editor.entry.meta["filename"]
    tables = list_tables(entries, budget)
    return (tables[0][1] if tables else budget.entry).meta["filename"]


def is_own_page(headers: Any, host: str) -> bool:
    """
    Whether a request comes from Fava's own page.

    Any website you have open can send requests to Fava, so check who's asking.
    """
    site = headers.get("Sec-Fetch-Site")
    origin = headers.get("Origin")
    if site and site != "same-origin":
        return False
    return not origin or origin.split("://", 1)[-1] == host
