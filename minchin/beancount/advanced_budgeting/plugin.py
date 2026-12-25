# Copyright (c) 2026 William Minchin
"""
The Beancount plugin: reports mistakes in the budget.

It never changes your entries. The budget itself is shown by the Fava page.
"""

from __future__ import annotations

from typing import Any

from beancount.core.data import Directive

from .config import BudgetError
from .engine import compute


def advanced_budgeting(
    entries: list[Directive], options_map: dict[str, Any]
) -> tuple[list[Directive], list[BudgetError]]:
    """Beancount's entry point for the plugin."""
    return entries, compute(entries, options_map).errors
