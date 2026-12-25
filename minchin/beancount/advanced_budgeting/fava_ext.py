# Copyright (c) 2026 William Minchin
"""
The Fava page: a worktable for each period, fund balances and graphs.

Load it with
``custom "fava-extension" "minchin.beancount.advanced_budgeting.fava_ext"``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fava.context import g
from fava.ext import FavaExtensionBase, extension_endpoint
from fava.helpers import FavaAPIError
from flask import request

from .averages import Averages, averages
from .charts import Chart, FundCharts, charts, fund_charts
from .config import Budget, BudgetError, read_budgets
from .editor import (
    STALE,
    EditError,
    Editor,
    Link,
    account_choices,
    check,
    file_for,
    is_own_page,
    list_tables,
    neighbours,
    new_text,
    open_editor,
    table_label,
    write,
)
from .engine import LineResult, PeriodResult, compute
from .flow import FlowChart, flow_chart, most_income

MOST_PERIODS = 36  # in the history and the graphs, or they get too cramped
MOST_COMPARED = 12  # periods side by side


@dataclass
class View:
    """What to show, from the page's address and Fava's time filter."""

    errors: list[BudgetError]
    names: list[str] = field(default_factory=list)
    budget: Budget | None = None
    #: The periods that Fava's time filter lets through, oldest first.
    periods: list[PeriodResult] = field(default_factory=list)
    period: PeriodResult | None = None
    previous: PeriodResult | None = None
    next: PeriodResult | None = None
    #: The income typed in, if the period is worked out from it.
    expected: Decimal | None = None
    #: Where the period's money goes.
    flow: FlowChart | None = None
    #: The top of the income slider.
    most_income: Decimal = Decimal()
    charts: list[Chart] = field(default_factory=list)
    fund_charts: list[FundCharts] = field(default_factory=list)
    #: The latest periods, newest first, and how each line did in them.
    compared: list[PeriodResult] = field(default_factory=list)
    comparison: dict[str, list[LineResult | None]] = field(default_factory=dict)
    #: What a period usually comes to, before this one or the one being edited.
    averages: Averages | None = None
    #: The tables that can be edited: their IDs, and when they start.
    tables: list[tuple[str, str]] = field(default_factory=list)
    #: The first day to change, in the editor's form.
    edit_from: datetime.date | None = None
    editor: Editor | None = None
    #: What to edit before and after this.
    edit_previous: Link | None = None
    edit_next: Link | None = None
    #: The accounts to offer in its cells, by column.
    choices: dict[str, list[str]] = field(default_factory=dict)
    editor_error: str = ""


def compare(periods: list[PeriodResult]) -> dict[str, list[LineResult | None]]:
    """Line up each line's results, with ``None`` where it wasn't in the budget."""
    names = dict.fromkeys(item.line.name for period in periods for item in period.lines)
    by_name = [{item.line.name: item for item in period.lines} for period in periods]
    return {name: [items.get(name) for items in by_name] for name in names}


def parse_income(text: str | None) -> Decimal | None:
    """Read the income typed in on the page; ``None`` if it isn't usable."""
    try:
        number = Decimal((text or "").replace(",", "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() and 0 <= number < 10**12 else None


def parse_date(text: Any) -> datetime.date | None:
    """Read a date; ``None`` if it isn't one."""
    try:
        return datetime.date.fromisoformat(str(text))
    except ValueError:
        return None


class AdvancedBudget(FavaExtensionBase):
    """Adds the "Budget" page."""

    report_title = "Budget"
    has_js_module = True

    def view(self) -> View:
        """Work out what the page shows."""
        entries, options = self.ledger.all_entries, self.ledger.options
        result = compute(entries, options)
        view = View(result.errors, [item.budget.name for item in result.budgets])
        if not result.budgets:
            return view
        wanted = request.args.get("budget")
        index = view.names.index(wanted) if wanted in view.names else 0
        view.budget = result.budgets[index].budget
        self.view_editor(view, result.budgets[index].periods)

        dates = g.filtered.date_range
        view.periods = [
            period
            for period in result.budgets[index].periods
            if not dates or (period.start < dates.end and period.end > dates.begin)
        ][-MOST_PERIODS:]
        if not view.periods:
            return view
        view.charts = charts(view.periods)
        view.fund_charts = fund_charts(view.periods)
        view.compared = view.periods[: -MOST_COMPARED - 1 : -1]
        view.comparison = compare(view.compared)
        starts = [str(period.start) for period in view.periods]
        start = request.args.get("period")
        at = starts.index(start) if start in starts else len(starts) - 1
        view.period = view.periods[at]
        view.previous = view.periods[at - 1] if at else None
        view.next = view.periods[at + 1] if at + 1 < len(starts) else None

        expected = parse_income(request.args.get("income"))
        if expected is not None and view.period.is_open:
            view.expected = expected
            what_if = compute(entries, options, expected_income=expected)
            view.period = what_if.budgets[index].periods[-1]
        if view.period.is_open:  # one scale for every income, to compare them
            view.most_income = max(most_income(view.periods), expected or Decimal())
        view.flow = flow_chart(view.period, view.most_income)
        if not view.editor:
            view.averages = averages(entries, options, view.budget, view.period.start)
        return view

    def view_editor(self, view: View, periods: list[PeriodResult]) -> None:
        """Get the editor's part of the page ready."""
        entries = self.ledger.all_entries
        view.tables = [
            (key, table_label(entry))
            for key, entry in list_tables(entries, view.budget)
        ]
        view.edit_from = (
            parse_date(request.args.get("from"))
            or parse_date(request.args.get("period"))
            or (periods[-1].start if periods else view.budget.start)
        )
        target = request.args.get("edit")
        if target:
            try:
                view.editor = open_editor(entries, view.budget, target, view.edit_from)
                view.edit_previous, view.edit_next = neighbours(
                    entries, view.budget, view.editor, view.edit_from
                )
                view.averages = averages(
                    entries, self.ledger.options, view.budget, view.editor.date
                )
                view.choices = account_choices(
                    entries, self.ledger.options, view.editor.date
                )
            except EditError as error:
                view.editor_error = str(error)

    @extension_endpoint("save", ["POST"])
    def save(self) -> tuple[dict[str, Any], int]:
        """Write the editor's table to the ledger."""
        # another website can't send JSON here without the browser asking us first
        if not request.is_json or not is_own_page(request.headers, request.host):
            return {"error": "This can only be used from Fava's own page."}, 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return {"error": "The request wasn't readable."}, 400
        # Fava can take a moment to notice a change made in another program
        self.ledger.load_file()
        entries, options = self.ledger.all_entries, self.ledger.options
        budgets, _ = read_budgets(entries, options)
        budget = next(
            (item for item in budgets if item.name == data.get("budget")), None
        )
        date = parse_date(data.get("from"))
        try:
            if not budget or not date:
                raise EditError(STALE)
            editor = open_editor(entries, budget, str(data.get("edit")), date)
            if editor.version != data.get("version"):
                raise EditError(STALE)
            text = new_text(editor, data.get("rows"))
            check(entries, options, editor, budget, text)
            path = Path(file_for(entries, editor, budget))
            source, digest = self.ledger.file.get_source(path)
            source = write(source, editor, budget, text)
            self.ledger.file.set_source(path, source, digest)
        except (EditError, FavaAPIError, OSError) as error:
            return {"error": str(error)}, 400
        return {"saved": str(path)}, 200
