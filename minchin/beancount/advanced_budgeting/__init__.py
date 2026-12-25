# Copyright (c) 2026 William Minchin
"""
Tiered budgets for unsteady incomes in Beancount.

Load it with ``plugin "minchin.beancount.advanced_budgeting"``. See
``README.rst``.
"""

from __future__ import annotations

from .plugin import advanced_budgeting as advanced_budgeting

__plugins__ = ("advanced_budgeting",)

__title__ = "minchin.beancount.advanced_budgeting"
__version__ = "0.1.0-dev"
__author__ = "William Minchin"
__license__ = "MIT"
__copyright__ = "Copyright 2026 William Minchin"
__url__ = "https://github.com/MinchinWeb/beancount-advanced-budgeting"
