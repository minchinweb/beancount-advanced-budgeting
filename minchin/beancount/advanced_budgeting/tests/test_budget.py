# Copyright (c) 2026 William Minchin
from __future__ import annotations

import datetime
from decimal import Decimal
from pathlib import Path
import re

from beancount import loader
import pytest

from minchin.beancount.advanced_budgeting.averages import Averages, averages
from minchin.beancount.advanced_budgeting.charts import (
    Chart,
    FundCharts,
    Mark,
    charts,
    fund_charts,
    tick_values,
)
from minchin.beancount.advanced_budgeting.config import match_depth
from minchin.beancount.advanced_budgeting.engine import (
    LineResult,
    PeriodResult,
    Result,
    compute,
    share_out,
)
from minchin.beancount.advanced_budgeting.fava_ext import parse_income
from minchin.beancount.advanced_budgeting.flow import (
    OVERSPENT,
    flow_chart,
    most_income,
    stages,
)
from minchin.beancount.advanced_budgeting.periods import (
    next_period,
    period_start,
    periods_through,
    yearly_cycle,
)

D = Decimal
date = datetime.date
#: Every period before this one is finished.
TODAY = date(2026, 4, 10)

ACCOUNTS = """
option "operating_currency" "CAD"
2020-01-01 open Assets:Bank
2020-01-01 open Assets:Savings
2020-01-01 open Assets:Savings:Car
2020-01-01 open Income:Work
2020-01-01 open Income:Gifts
2020-01-01 open Expenses:Taxes
2020-01-01 open Expenses:Rent
2020-01-01 open Expenses:Food
2020-01-01 open Expenses:Food:Out
2020-01-01 open Expenses:Fun
2020-01-01 open Expenses:Bills
"""
START = '2026-01-01 custom "advanced-budget" "start"\n'


def line(name: str, *settings: str, on: str = "2026-01-01", kind: str = "line") -> str:
    head = f'{on} custom "advanced-budget" "{kind}" "{name}"\n'
    return head + "".join(f"  {setting}\n" for setting in settings)


def paper(on: str, kind: str, name: str, amount: str = "") -> str:
    return f'{on} custom "advanced-budget" "{kind}" "{name}" {amount}\n'


def move(on: str, account: str, amount: str, *meta: str) -> str:
    lines = "".join(f"  {item}\n" for item in meta)
    return f'{on} * "Test"\n{lines}  {account}  {amount} CAD\n  Assets:Bank\n'


def earn(on: str, amount: str) -> str:
    return move(on, "Income:Work", f"-{amount}")


RENT = line("Rent", "amount: 1000 CAD", 'accounts: "Expenses:Rent"')
FUN = line("Fun", "tier: 2", "percent: 10", 'accounts: "Expenses:Fun"')
REST = line("Rest", "tier: 3", 'type: "savings"', "percent: 100")
FUN_ACCOUNT = 'accounts: "Expenses:Fun"'
BILLS = ('type: "annual"', "target: 1200 CAD", 'accounts: "Expenses:Bills"')


def run(text: str, today: date = TODAY, expected: Decimal | None = None) -> Result:
    entries, errors, options = loader.load_string(ACCOUNTS + text)
    assert not errors
    return compute(entries, options, today=today, expected_income=expected)


def periods(text: str, today: date = TODAY) -> list[PeriodResult]:
    result = run(START + text, today)
    assert not result.errors
    return result.budgets[0].periods


def find(period: PeriodResult, name: str) -> LineResult:
    return next(item for item in period.lines if item.line.name == name)


def errors(text: str) -> str:
    result = run(text)
    return "\n".join(error.message for error in result.errors)


# Periods


def test_period_bounds() -> None:
    assert period_start(date(2026, 1, 1), "weekly") == date(2025, 12, 29)
    assert next_period(date(2026, 12, 1), "monthly") == date(2027, 1, 1)
    assert next_period(date(2026, 1, 1), "annual") == date(2027, 1, 1)
    assert periods_through(date(2026, 1, 1), date(2026, 6, 15), "monthly") == 6


def test_yearly_cycle() -> None:
    due = date(2024, 6, 15)
    june, july = date(2026, 6, 1), date(2026, 7, 1)
    assert yearly_cycle(due, june, "monthly") == (date(2025, 7, 1), date(2026, 6, 15))
    assert yearly_cycle(due, july, "monthly") == (july, date(2027, 6, 15))
    assert yearly_cycle(None, june, "monthly") == (
        date(2026, 1, 1),
        date(2026, 12, 31),
    )
    leap = yearly_cycle(date(2024, 2, 29), date(2026, 1, 1), "monthly")
    assert leap[1] == date(2026, 2, 28)


def test_match_depth() -> None:
    assert match_depth("Expenses:Food:Out", ["Expenses", "Expenses:Food"]) == 2
    assert match_depth("Expenses:Foodie", ["Expenses:Food"]) == 0
    assert match_depth("Expenses:Kids:Gifts", ["Expenses:*:Gifts"]) == 3


# Tiers


def test_income_flows_down_the_tiers() -> None:
    month = periods(
        RENT
        + FUN
        + REST
        + earn("2026-01-05", "3000")
        + move("2026-01-02", "Expenses:Rent", "1000")
    )[0]
    assert [tier.inflow for tier in month.tiers] == [3000, 2000, 2000]
    assert find(month, "Fun").funded == 200
    # nothing was spent on fun, so the true-up passes that on
    assert find(month, "Rest").funded == 2000
    assert month.left == 0


@pytest.mark.parametrize(("spent", "reaches"), [("900", 2100), ("1300", 1700)])
def test_true_up(spent: str, reaches: int) -> None:
    text = RENT + FUN + earn("2026-01-05", "3000")
    month = periods(text + move("2026-01-02", "Expenses:Rent", spent))[0]
    assert month.tiers[1].inflow == reaches
    assert find(month, "Fun").planned == D(reaches) / 10


def test_open_period_expects_the_rest_to_be_spent() -> None:
    text = RENT + FUN + earn("2026-01-05", "3000")
    today = date(2026, 1, 10)
    under = periods(text + move("2026-01-02", "Expenses:Rent", "200"), today)[0]
    assert under.is_open
    assert under.tiers[1].inflow == 2000
    over = periods(text + move("2026-01-02", "Expenses:Rent", "1300"), today)[0]
    assert over.tiers[1].inflow == 1700


def test_lines_are_funded_in_order() -> None:
    food = line("Food", "amount: 500 CAD", 'accounts: "Expenses:Food"')
    first = line("Fun", "order: -1", "amount: 400 CAD", 'accounts: "Expenses:Fun"')
    month = periods(RENT + food + first + earn("2026-01-05", "1500"))[0]
    funded = [(item.line.name, item.funded, item.short) for item in month.lines]
    assert funded == [("Fun", 400, 0), ("Rent", 1000, 0), ("Food", 100, 400)]


def tier(number: str, funding: str, on: str = "2026-01-01") -> str:
    head = f'{on} custom "advanced-budget" "tier" {number}\n'
    return f'{head}  funding: "{funding}"\n'


def test_share_out() -> None:
    thirds = [D(100)] * 3
    assert share_out(thirds, D(100), "in-order") == [100, 0, 0]
    shares = share_out(thirds, D(100), "proportional")
    assert sorted(shares) == [D("33.33"), D("33.33"), D("33.34")]
    assert share_out(thirds, D(500), "proportional") == thirds
    assert share_out(thirds, D(0), "proportional") == [0, 0, 0]
    assert share_out([D(0), D(0)], D(0), "proportional") == [0, 0]


def test_proportional_tier() -> None:
    """A short tier gives each line the same share of its plan, funds too."""
    text = (
        tier("1", "proportional")
        + RENT
        + line("Food", "amount: 500 CAD", 'accounts: "Expenses:Food"')
        + line("Car", 'type: "target"', "target: 500 CAD")
        + FUN
        + earn("2026-01-05", "1000")
        + earn("2026-02-05", "4000")
    )
    january, february = periods(text)[:2]
    funded = [find(january, name).funded for name in ("Rent", "Food", "Car")]
    assert funded == [500, 250, 250]
    assert find(january, "Car").closing == 250
    # with enough money, it makes no difference
    funded = [find(february, name).funded for name in ("Rent", "Food", "Car")]
    assert funded == [1000, 500, 250]


def test_funding_is_per_tier_and_can_change() -> None:
    food = line("Food", "amount: 1000 CAD", 'accounts: "Expenses:Food"')
    text = RENT + food + FUN + tier("2", "proportional")
    text += tier("1", "proportional", on="2026-02-01")
    text += tier("1", "in-order", on="2026-03-15")
    text += "".join(earn(f"2026-0{month}-05", "500") for month in (1, 2, 3))
    funded = [find(month, "Food").funded for month in periods(text)[:3]]
    assert funded == [0, 250, 0]


def test_amount_and_percent_together() -> None:
    both = line("Fun", "amount: 50", "percent: 10", 'accounts: "Expenses:Fun"')
    assert find(periods(both + earn("2026-01-05", "1000"))[0], "Fun").planned == 150


def test_overspending_gives_nothing_to_later_tiers() -> None:
    text = RENT + FUN + earn("2026-01-05", "1000")
    month = periods(text + move("2026-01-02", "Expenses:Rent", "1100"))[0]
    assert month.tiers[1].inflow == 0
    assert month.left == -100


def test_unbudgeted_spending_comes_off_whats_left() -> None:
    text = RENT + earn("2026-01-05", "3000") + move("2026-01-02", "Expenses:Fun", "30")
    month = periods(text)[0]
    assert month.unbudgeted == {"Expenses:Fun": 30}
    assert month.left == 2970
    assert month.spent == 30


def test_carry() -> None:
    text = RENT + earn("2026-01-05", "3000")
    assert periods(text)[1].tiers[0].inflow == 0
    result = run(START + "  carry: TRUE\n" + text)
    assert result.budgets[0].periods[1].tiers[0].inflow == 3000


def carry(on: str, amount: str) -> str:
    return f'{on} custom "advanced-budget" "carry-forward" {amount}\n'


def test_percent_of_income_ignores_the_tier() -> None:
    """It's the same in any tier, though the tier can still run short."""
    fun = FUN.replace("percent: 10", "amount: 50\n  percent-of-income: 10")
    fun += share("Fun", "tier: 3", "percent-of-income: 1")
    spent = move("2026-01-02", "Expenses:Rent", "1000")
    month = periods(RENT + fun + earn("2026-01-01", "3000") + spent)[0]
    assert find(month, "Fun").planned == 50 + 300 + 30
    spent += move("2026-01-02", "Expenses:Fun", "171")
    month = periods(RENT + fun + earn("2026-01-01", "1100") + spent)[0]
    assert (find(month, "Fun").planned, find(month, "Fun").funded) == (171, 100)
    # with a refund of income, there's nothing to take a share of
    month = periods(RENT + fun + earn("2026-01-01", "-100"))[0]
    assert find(month, "Fun").planned == 50


def test_carry_an_amount() -> None:
    """It joins the money for one period, but isn't income."""
    tithing = line("Tithing", 'type: "savings"', "percent-of-income: 10")
    rest = line("Rest", 'type: "savings"', "tier: 2", "percent: 50")
    text = tithing + rest + earn("2026-01-05", "1000") + earn("2026-02-05", "2000")
    text += carry("2026-01-20", "-300 CAD") + carry("2026-02-28", "300 CAD")
    text += carry("2026-02-01", "50.00 CAD")
    months = periods(text)
    assert [month.moved for month in months] == [-300, 350, 0, 0]
    assert [month.income for month in months] == [1000, 2000, 0, 0]
    assert [find(month, "Tithing").funded for month in months] == [100, 200, 0, 0]
    assert [find(month, "Rest").funded for month in months] == [300, 1075, 0, 0]


def test_carry_an_amount_as_well_as_what_is_left() -> None:
    text = RENT + earn("2026-01-05", "3000") + carry("2026-01-01", "-500 CAD")
    result = run(START + "  carry: TRUE\n" + text + carry("2026-03-01", "500 CAD"))
    months = result.budgets[0].periods
    assert [month.left for month in months[:3]] == [2500, 2500, 3000]


HOBBY = line("Hobby", 'type: "savings"', "tier: 2", "amount: 200")
GIFTS = line("Gifts", 'type: "savings"', "tier: 3", "percent: 50")


def test_carry_forward_from_a_tier() -> None:
    """The money that reaches it goes to next period, whatever it comes to."""
    text = RENT + HOBBY + GIFTS + earn("2026-01-05", "1500") + earn("2026-02-05", "900")
    text += carry("2026-01-31", '"Tier 2"')
    for spent in (1000, 900):
        rent = move("2026-01-09", "Expenses:Rent", str(spent))
        january, february = periods(text + rent)[:2]
        held = 1500 - spent
        assert [tier.held for tier in january.tiers] == [0, held, 0]
        assert [item.funded for item in january.funds] == [0, 0]
        assert [item.short for item in january.funds] == [0, 0]
        assert (january.held, january.left) == (held, 0)
        # it's not income, and it's only for one period
        assert (february.income, february.moved, february.held) == (900, held, 0)
        assert february.tiers[0].inflow == 900 + held
        assert find(february, "Hobby").funded == 200


def test_carry_forward_twice_in_a_row() -> None:
    text = RENT + HOBBY + "".join(earn(f"2026-0{n}-05", "1100") for n in (1, 2, 3))
    text += "".join(move(f"2026-0{n}-06", "Expenses:Rent", "1000") for n in (1, 2, 3))
    # the lowest of a period's tiers wins
    text += carry("2026-01-31", '"tier 2"') + carry("2026-02-10", '"Tier 2"')
    months = periods(text)[:3]
    assert [month.held for month in months] == [100, 200, 0]
    assert find(months[2], "Hobby").funded == 200
    assert months[2].left == 100


def test_carry_forward_doesnt_hide_spending() -> None:
    """What's spent in a tier that's held back is over budget."""
    text = RENT + FUN + earn("2026-01-05", "1500") + carry("2026-01-31", '"Tier 2"')
    text += move("2026-01-06", "Expenses:Rent", "1000")
    text += move("2026-01-07", "Expenses:Fun", "30")
    january, february = periods(text)[:2]
    assert (january.held, january.left) == (500, -30)
    assert february.tiers[0].inflow == 500
    months = run(START + "  carry: TRUE\n" + text).budgets[0].periods
    assert months[1].tiers[0].inflow == 470  # so no money is made up


def test_carry_forward_needs_the_tier() -> None:
    text = START + RENT + HOBBY + carry("2026-01-31", '"Tier 3"')
    [error] = run(text).errors
    assert "no tier 3 in 2026-01" in error.message


def test_transfer_between_funds() -> None:
    text = RENT + HOBBY + GIFTS + earn("2026-01-05", "1600")
    text += move("2026-01-06", "Expenses:Rent", "1000")
    text += paper("2026-01-10", "transfer", "Hobby", '"Gifts" 300 CAD')
    january, february = periods(text)[:2]
    hobby, gifts = january.funds
    assert (hobby.funded, hobby.contributed, hobby.closing) == (200, -100, -100)
    assert (gifts.funded, gifts.contributed, gifts.closing) == (200, 500, 500)
    assert (hobby.done, hobby.difference) == (-100, -300)
    assert (hobby.paper, gifts.paper, january.left) == (0, 0, 200)
    assert [item.opening for item in february.funds] == [-100, 500]
    assert [item.contributed for item in february.funds] == [0, 0]


def test_transfer_back_to_the_tiers() -> None:
    text = RENT + HOBBY + earn("2026-01-05", "1200") + earn("2026-02-05", "900")
    text += move("2026-01-06", "Expenses:Rent", "1000")
    text += move("2026-02-06", "Expenses:Rent", "1000")
    text += paper("2026-02-01", "transfer", "Hobby", "150 CAD")
    february = periods(text)[1]
    assert (february.income, february.moved, february.returned) == (900, 0, 150)
    assert find(february, "Rent").funded == 1000
    hobby = find(february, "Hobby")
    assert (hobby.funded, hobby.contributed, hobby.closing) == (50, -100, 100)


def test_closest_account_wins() -> None:
    food = line("Food", "amount: 500 CAD", 'accounts: "Expenses:Food"')
    out = line("Out", "amount: 50 CAD", 'accounts: "Expenses:Food:Out"')
    month = periods(food + out + move("2026-01-02", "Expenses:Food:Out", "20"))[0]
    assert (find(month, "Food").actual, find(month, "Out").actual) == (0, 20)


def test_budget_line_metadata() -> None:
    text = RENT + FUN
    text += move("2026-01-02", "Expenses:Food", "20", 'budget-line: "Fun"')
    text += (
        '2026-01-03 * "Split"\n  Expenses:Food  7 CAD\n    budget-line: "Fun"\n'
        "  Expenses:Food  5 CAD\n  Assets:Bank\n"
    )
    month = periods(text)[0]
    assert find(month, "Fun").actual == 27
    assert month.unbudgeted == {"Expenses:Food": 5}


def test_income_settings() -> None:
    pay = """
2026-01-31 * "Pay"
  Income:Work     -1000 CAD
  Expenses:Taxes    200 CAD
  Income:Gifts      -50 CAD
  Assets:Bank
"""
    settings = '  income: "Income, Expenses:Taxes"\n  exclude: "Income:Gifts"\n'
    month = run(START + settings + RENT + pay).budgets[0].periods[0]
    assert month.income == 800
    assert not month.unbudgeted


def test_other_currencies() -> None:
    text = '2026-01-02 price USD 1.50 CAD\n2026-01-03 * "Trip"\n'
    text += "  Expenses:Fun  10 USD\n  Assets:Bank\n"
    assert find(periods(FUN + text)[0], "Fun").actual == 15
    unpriced = START + FUN + text.replace("USD 1.50", "EUR 1.50")
    assert errors(unpriced).count("no price to convert USD") == 1


# Changes over time


def test_changes_and_adjustments() -> None:
    text = (
        RENT
        + line("Rent", "amount: 1500 CAD", on="2026-02-15", kind="adjust")
        + line("Rent", "amount: 1100 CAD", on="2026-03-01")
        + line("Rent", on="2026-04-01", kind="end")
    )
    months = periods(text)
    assert [find(month, "Rent").planned for month in months[:3]] == [1000, 1500, 1100]
    assert not months[3].lines


def test_notes() -> None:
    text = (
        RENT
        + paper("2026-02-03", "note", "Slow month")
        + line("Rent", 'comment: "Goes up"', on="2026-02-01", kind="adjust")
    )
    months = periods(text)
    assert not months[0].notes
    assert [(note.text, note.line) for note in months[1].notes] == [
        ("Goes up", "Rent"),
        ("Slow month", None),
    ]


# Funds


def test_annual_account_balances_at_zero() -> None:
    text = line("Bills", *BILLS)
    text += "".join(earn(f"2026-{month:02}-01", "500") for month in range(1, 13))
    text += move("2026-05-10", "Expenses:Bills", "700")
    text += move("2026-11-10", "Expenses:Bills", "500")
    funds = [find(month, "Bills") for month in periods(text, date(2027, 1, 1))]
    assert [fund.funded for fund in funds[:12]] == [100] * 12
    assert funds[11].closing == 0
    assert funds[12].suggested == 100


def test_annual_account_catches_up() -> None:
    """A month without income is made up over the rest of the year."""
    text = line("Bills", *BILLS) + earn("2026-01-01", "500")
    assert find(periods(text)[2], "Bills").suggested == 110  # 1100 over 10 months


def test_annual_account_with_due_date() -> None:
    text = line("Bills", *BILLS, "due: 2020-03-15") + earn("2026-01-01", "500")
    months = periods(text)
    assert find(months[0], "Bills").suggested == 400
    assert find(months[2], "Bills").suggested == 800
    # March is over, so April starts on the next year's bill. The shortfall
    # isn't made up, as the bill was never paid.
    assert find(months[3], "Bills").suggested == D("66.67")


def test_annual_account_counts_bills_already_paid() -> None:
    text = move("2026-02-01", "Expenses:Bills", "1200")
    text += '2026-03-01 custom "advanced-budget" "start"\n'
    text += line("Bills", *BILLS, on="2026-03-01")
    assert find(run(text).budgets[0].periods[0], "Bills").suggested == 0


def test_target_fund() -> None:
    trip = ('type: "target"', "target: 300 CAD", "due: 2026-03-15")
    text = line("Trip", *trip)
    text += "".join(earn(f"2026-0{month}-01", "500") for month in range(1, 5))
    funds = [find(month, "Trip") for month in periods(text)]
    assert [fund.funded for fund in funds] == [100, 100, 100, 0]
    assert funds[-1].closing == 300


@pytest.mark.parametrize(
    ("budget", "funded"),
    [
        # it's what was asked for, so it goes past the target
        ("amount: 400 CAD", [400, 400, 400]),
        ("percent: 80", [400, 400, 400]),
        ("percent-of-income: 80", [400, 400, 400]),
        ("overflow: TRUE", [500, 500, 500]),
        # but these stop
        ("amount: 0 CAD", [0, 0, 0]),
        ("amount:", [500, 200, 0]),
        ("due: 2026-02-15", [350, 350, 0]),
    ],
)
def test_target_fund_stops_at_the_target(budget: str, funded: list[int]) -> None:
    text = line("Car", 'type: "target"', "target: 700 CAD", budget)
    text += "".join(earn(f"2026-0{month}-01", "500") for month in (1, 2, 3))
    months = periods(text)[:3]
    assert [find(month, "Car").funded for month in months] == funded
    assert find(months[-1], "Car").saved == sum(funded)


def test_target_fund_is_saved_up_once() -> None:
    """What a target fund has paid for isn't saved up again."""
    trip = ('type: "target"', "target: 1200 CAD", 'accounts: "Expenses:Fun"')
    text = line("Trip", *trip, "due: 2026-12-31")
    text += "".join(earn(f"2026-{month:02}-01", "500") for month in range(1, 13))
    text += move("2026-03-20", "Expenses:Fun", "150")
    funds = [find(month, "Trip") for month in periods(text, date(2026, 12, 31))]
    assert {fund.funded for fund in funds} == {100}
    assert (funds[-1].closing, funds[-1].saved) == (1050, 1200)

    # without a date, it stops in the same place
    text = text.replace("due: 2026-12-31", "due:")
    funds = [find(month, "Trip") for month in periods(text)]
    assert [fund.funded for fund in funds] == [500, 500, 200, 0]


def test_target_fund_makes_up_for_overspending() -> None:
    trip = ('type: "target"', "target: 300 CAD")
    text = line("Trip", *trip, 'accounts: "Expenses:Fun"')
    text += "".join(earn(f"2026-0{month}-01", "500") for month in (1, 2, 3))
    text += move("2026-01-20", "Expenses:Fun", "350")
    funds = [find(month, "Trip") for month in periods(text)[:3]]
    assert [fund.funded for fund in funds] == [300, 50, 0]
    assert funds[-1].closing == 0


def test_target_fund_starts_again_after_it_ends() -> None:
    trip = ('type: "target"', "target: 300 CAD")
    trip += ('accounts: "Expenses:Fun"',)
    text = line("Trip", *trip) + line("Trip", on="2026-02-01", kind="end")
    text += line("Trip", *trip, on="2026-03-01")
    text += earn("2026-01-01", "500") + earn("2026-03-01", "500")
    text += move("2026-01-20", "Expenses:Fun", "300")
    january, _, march = periods(text)[:3]
    assert (find(january, "Trip").funded, find(march, "Trip").funded) == (300, 300)


def test_annual_account_refills_each_year() -> None:
    text = line("Bills", *BILLS, "due: 2026-02-15")
    text += "".join(earn(f"2026-0{month}-01", "5000") for month in (1, 2, 3))
    text += move("2026-02-15", "Expenses:Bills", "1200")
    funds = [find(month, "Bills").funded for month in periods(text)[:3]]
    assert funds == [600, 600, 100]


def test_annual_account_without_a_due_date() -> None:
    """Gifts, for birthdays and Christmas: spending any time, refilled in January."""
    gifts = ('type: "annual"', "target: 600 CAD", 'accounts: "Expenses:Fun"')
    text = line("Gifts", *gifts)
    text += "".join(earn(f"2026-{month:02}-01", "500") for month in range(1, 13))
    text += earn("2027-01-01", "500")
    for day, amount in (("02-10", "80"), ("07-10", "120"), ("12-15", "340")):
        text += move(f"2026-{day}", "Expenses:Fun", amount)
    *year, january = [find(p, "Gifts") for p in periods(text, date(2027, 1, 5))]
    # birthdays don't change what each month puts in
    assert {fund.funded for fund in year} == {50}
    assert year[-1].closing == 60
    # what wasn't spent counts towards the next year
    assert january.funded == 45


# Lines that several tiers pay for


def share(name: str, *settings: str, on: str = "2026-01-01") -> str:
    return line(name, *settings, on=on, kind="share")


CAR = line("Car", "tier: 2", 'type: "target"', "target: 1000 CAD", "amount: 200 CAD")
CAR += share("Car", "tier: 3", "percent: 20")


def test_share() -> None:
    """200 from tier 2, and 20% of what reaches tier 3, in one fund."""
    text = RENT + CAR + REST
    for month in (1, 2, 3):
        text += earn(f"2026-0{month}-01", "3000")
        text += move(f"2026-0{month}-02", "Expenses:Rent", "1000")
    january, february = periods(text)[:2]
    car = find(january, "Car")
    assert (car.planned, car.funded, car.closing) == (560, 560, 560)
    assert [tier.total("used") for tier in january.tiers] == [1000, 200, 1800]
    assert [item.line.name for item in january.lines] == ["Rent", "Car", "Rest"]
    # both keep going past the target of 1000
    assert portions_of(february, "Car") == [200, 360]
    assert find(february, "Car").closing == 1120


def portions_of(period: PeriodResult, name: str) -> list[Decimal]:
    """What a line gets from each tier."""
    portions = [item for tier in period.tiers for item in tier.portions]
    return [item.funded for item in portions if item.line.name == name]


def test_share_stops_if_the_line_takes_what_it_needs() -> None:
    text = line("Car", "tier: 2", 'type: "target"', "target: 1000 CAD")
    text += share("Car", "tier: 1", "amount: 200 CAD")
    text += share("Car", "tier: 3", "percent: 20")
    text += earn("2026-01-01", "700") + earn("2026-02-01", "3000")
    text += earn("2026-03-01", "3000")
    found = [portions_of(month, "Car") for month in periods(text)[:3]]
    assert found == [[200, 500, 0], [200, 100, 0], [0, 0, 0]]


def test_share_from_an_earlier_tier_counts_towards_the_suggestion() -> None:
    text = line("Bills", *BILLS, "tier: 2") + share(
        "Bills", "tier: 1", "amount: 30 CAD"
    )
    january = periods(text + earn("2026-01-01", "500"))[0]
    funded = [item.funded for tier in january.tiers for item in tier.portions]
    assert funded == [30, 70]


@pytest.mark.parametrize(
    ("spent", "used"),
    [("60", [60, 0]), ("120", [100, 20]), ("180", [100, 80]), ("-20", [-20, 0])],
)
def test_share_true_up(spent: str, used: list[int]) -> None:
    """Spending uses each tier's money in turn, and the last tier has the rest."""
    text = line("Fun", "amount: 100 CAD", 'accounts: "Expenses:Fun"')
    text += share("Fun", "tier: 2", "amount: 50 CAD") + earn("2026-01-01", "1000")
    january = periods(text + move("2026-01-09", "Expenses:Fun", spent))[0]
    assert [tier.total("used") for tier in january.tiers] == used
    assert find(january, "Fun").remaining == 150 - D(spent)
    assert january.left == 1000 - D(spent)


def test_shares_are_funded_in_the_order_written() -> None:
    text = earn("2026-01-01", "1000") + move("2026-01-02", "Expenses:Fun", "0")
    before, after = periods(CAR + REST + text)[0], periods(REST + CAR + text)[0]
    assert (find(before, "Car").funded, find(after, "Car").funded) == (360, 200)
    first = CAR.replace("percent: 20", "percent: 20\n  order: -1")
    assert find(periods(REST + first + text)[0], "Car").funded == 360


def test_share_changes_and_stops() -> None:
    text = RENT + CAR + REST
    text += share("Car", "tier: 3", "amount: 10 CAD", on="2026-02-01")
    text += share("Car", "tier: 3", "percent: 0", on="2026-03-01")
    text += "".join(earn(f"2026-0{month}-01", "2000") for month in (1, 2, 3))
    text += "".join(
        move(f"2026-0{month}-02", "Expenses:Rent", "1000") for month in (1, 2, 3)
    )
    funded = [find(month, "Car").funded for month in periods(text)[:3]]
    assert funded == [360, 210, 200]


# Targets in other currencies


def usd(on: str, price: str) -> str:
    return f"{on} price USD {price} CAD\n"


def test_foreign_target_follows_the_price() -> None:
    """Each period uses its latest price, and a full fund is topped up if it rises."""
    text = line("Trip", 'type: "target"', "target: 100 USD")
    text += usd("2026-01-01", "1.30") + usd("2026-01-31", "1.40")
    text += usd("2026-02-10", "1.50") + usd("2026-03-10", "1.20")
    text += "".join(earn(f"2026-0{month}-01", "500") for month in (1, 2, 3))
    trips = [find(month, "Trip") for month in periods(text)[:3]]
    assert [trip.line.target for trip in trips] == [140, 150, 120]
    assert [trip.funded for trip in trips] == [140, 10, 0]
    assert trips[-1].closing == 150  # nothing is taken back


def test_foreign_target_ignores_later_prices() -> None:
    text = line("Trip", 'type: "target"', "target: 100 USD", "amount: 10 CAD")
    text += usd("2026-01-01", "1.30") + usd("2026-01-20", "1.40")
    [january] = periods(text, date(2026, 1, 10))
    assert find(january, "Trip").line.target == 130


def test_foreign_target_changes_the_suggestion() -> None:
    text = line("Bills", *BILLS).replace("CAD", "USD")
    text += usd("2026-01-01", "1.50") + earn("2026-01-01", "500")
    text += line("Bills", "target: 600 CAD", on="2026-02-01")
    january, february = periods(text)[:2]
    assert find(january, "Bills").suggested == 150
    # back to the budget's own currency: (600 - 150) over 11 months
    assert find(february, "Bills").suggested == D("40.91")
    assert find(february, "Bills").line.foreign_target is None


def test_foreign_target_without_a_price() -> None:
    text = line("Trip", 'type: "target"', "target: 100 USD")
    result = run(START + text + earn("2026-01-01", "500"))
    [error] = result.errors
    assert "target of 'Trip' from USD to CAD by 2026-01-31" in error.message
    assert find(result.budgets[0].periods[0], "Trip").funded == 0


# Lines that get whatever is left


SPARE = line("Spare", "tier: 2", 'type: "savings"', "overflow: TRUE")


@pytest.mark.parametrize(
    ("spent", "spare"),
    [("0", 2000), ("150", 1850), ("300", 1700), ("2500", 0), ("-50", 2050)],
)
def test_overflow_gets_what_is_left(spent: str, spare: int) -> None:
    """It comes after the true-up, and is never short, wherever it's written."""
    text = RENT + SPARE + FUN + earn("2026-01-01", "3000")
    text += move("2026-01-02", "Expenses:Rent", "1000")
    january = periods(text + move("2026-01-03", "Expenses:Fun", spent))[0]
    found = find(january, "Spare")
    assert (found.funded, found.short) == (spare, 0)
    assert find(january, "Fun").planned == 200
    assert january.left == min(2000 - D(spent), 0)


def test_overflow_in_the_current_period() -> None:
    """Money that may still be spent isn't left over yet."""
    text = RENT + FUN + SPARE + earn("2026-01-01", "3000")
    january = periods(text, date(2026, 1, 10))[0]
    assert find(january, "Spare").funded == 1800


def test_overflow_in_a_proportional_tier() -> None:
    """The others come first, even when there isn't enough for them."""
    tier = '2026-01-01 custom "advanced-budget" "tier" 1\n  funding: "proportional"\n'
    text = tier + line("A", 'type: "savings"', "amount: 300 CAD")
    text += line("B", 'type: "savings"', "amount: 100 CAD")
    text += line("Spare", 'type: "savings"', "overflow: TRUE")
    text += earn("2026-01-01", "200") + earn("2026-02-01", "500")
    january, february = periods(text)[:2]
    assert [item.funded for item in january.lines] == [150, 50, 0]
    assert [item.funded for item in february.lines] == [300, 100, 100]


def test_overflow_after_a_target_that_fills_up() -> None:
    text = line("Car", 'type: "target"', "target: 700 CAD")
    text += line("Spare", 'type: "savings"', "overflow: TRUE")
    text += earn("2026-01-01", "500") + earn("2026-02-01", "500")
    january, february = periods(text)[:2]
    assert [item.funded for item in january.lines] == [500, 0]
    assert [item.funded for item in february.lines] == [200, 300]


def test_overflow_share() -> None:
    text = line("Car", 'type: "target"', "target: 9000 CAD", "amount: 200 CAD")
    text += share("Car", "tier: 2", "overflow: TRUE") + FUN
    january = periods(text + earn("2026-01-01", "1000"), date(2026, 1, 10))[0]
    assert find(january, "Car").funded == 200 + 800 - 80
    assert january.left == 0


# Where the money is

SAVINGS = 'asset: "Assets:Savings"'


def test_funds_can_share_an_account() -> None:
    text = (
        line("Trip", 'type: "target"', "target: 900 CAD", "amount: 100 CAD", SAVINGS)
        + line(
            "Car", 'type: "savings"', "amount: 50 CAD", 'asset: "Assets:Savings:Car"'
        )
        + line("Rainy day", 'type: "savings"', "amount: 25 CAD")
        + earn("2026-01-01", "1000")
        + earn("2026-02-01", "1000")
        + move("2026-01-15", "Assets:Savings", "120")
        + move("2026-01-15", "Assets:Savings:Car", "50")
        + move("2026-02-15", "Assets:Savings", "100")
    )
    january, february = periods(text)[:2]
    savings, car = january.holdings
    # the one above includes the one beneath, in what it has and in what it needs
    assert savings.account == "Assets:Savings"
    assert savings.lines == {"Trip": 100, "Car": 50}
    assert (savings.balance, savings.wanted, savings.spare) == (170, 150, 20)
    assert (car.balance, car.wanted, car.spare) == (50, 50, 0)
    assert [holding.spare for holding in february.holdings] == [-30, -50]


def test_expense_lines_hold_what_is_still_to_be_spent() -> None:
    text = line("Food", "amount: 300 CAD", 'accounts: "Expenses:Food"', SAVINGS)
    text += earn("2026-03-01", "1000") + earn("2026-04-01", "1000")
    text += move("2026-04-05", "Expenses:Food", "80")
    march, april = periods(text)[2:]
    assert (march.holdings[0].wanted, april.holdings[0].wanted) == (0, 220)


def test_budgets_can_share_an_account() -> None:
    trip = ('type: "savings"', "amount: 100 CAD", SAVINGS)
    text = START + line("Trip", *trip) + earn("2026-01-01", "1000")
    text += '2026-01-05 custom "advanced-budget" "start"\n  budget: "Other"\n'
    text += '  cadence: "weekly"\n  allowance: 10 CAD\n'
    text += line("Fun", *trip, 'budget: "Other"', on="2026-01-05")
    january = run(text).budgets[0].periods[0]
    # three whole weeks from the 5th; the one that ends in February isn't over
    assert january.holdings[0].lines == {"Trip": 100, "Fun (Other)": 30}


def test_holdings_in_other_currencies() -> None:
    text = line("Trip", 'type: "savings"', "amount: 100 CAD", SAVINGS)
    text += '2026-01-02 * "US"\n  Assets:Savings  50 USD @ 1.40 CAD\n  Assets:Bank\n'
    result = run(START + text)
    assert "no price to convert USD to CAD" in result.errors[0].message
    text += "2026-01-31 price USD 1.50 CAD\n"
    assert periods(text)[0].holdings[0].balance == 75


def test_target_fund_without_a_plan_takes_what_it_can() -> None:
    text = line("Car", 'type: "target"', "target: 700 CAD") + earn("2026-01-01", "500")
    fund = find(periods(text)[0], "Car")
    assert (fund.funded, fund.suggested) == (500, None)


def test_savings_grow() -> None:
    text = line("Rest", 'type: "savings"', "percent: 50")
    text += earn("2026-01-01", "500") + earn("2026-02-01", "300")
    assert [find(month, "Rest").closing for month in periods(text)[:2]] == [250, 400]


def test_paper_transactions() -> None:
    text = (
        line("Bills", *BILLS)
        + earn("2026-01-05", "500")
        + paper("2026-01-01", "add", "Bills", "600 CAD")
        + paper("2026-02-10", "reduce", "Bills", "50 CAD")
        + paper("2026-03-31", "clear", "Bills")
        + move("2026-03-31", "Expenses:Bills", "10")
    )
    funds = [find(month, "Bills") for month in periods(text)]
    # an opening balance lowers what is suggested
    assert (funds[0].suggested, funds[0].paper, funds[0].closing) == (50, 600, 650)
    assert (funds[1].paper, funds[1].closing) == (-50, 600)
    assert (funds[2].paper, funds[2].closing) == (-590, 0)


def test_clear_on_the_first_day_keeps_the_contribution() -> None:
    text = (
        REST
        + earn("2026-01-05", "500")
        + earn("2026-02-05", "200")
        + paper("2026-02-01", "clear", "Rest")
    )
    assert find(periods(text)[1], "Rest").closing == 200


# Cadence


def test_weekly_and_annual_budgets_beside_a_monthly_one() -> None:
    text = START + RENT
    for name, cadence in (("Pocket", "weekly"), ("Year", "annual")):
        text += START + f'  budget: "{name}"\n  cadence: "{cadence}"\n'
        text += "  allowance: 40 CAD\n"
        text += line(
            "Fun", f'budget: "{name}"', "amount: 40", 'accounts: "Expenses:Fun"'
        )
    result = run(text + move("2026-01-06", "Expenses:Fun", "25"), date(2026, 1, 12))
    assert not result.errors
    main, pocket, year = result.budgets
    assert [item.label for item in main.periods] == ["2026-01"]
    assert [item.label for item in pocket.periods] == [
        "Week of 2025-12-29",
        "Week of 2026-01-05",
        "Week of 2026-01-12",
    ]
    assert [find(week, "Fun").actual for week in pocket.periods] == [0, 25, 0]
    assert year.periods[0].income == 40


def test_expected_income_only_changes_the_open_period() -> None:
    result = run(START + RENT + earn("2026-03-05", "3000"), expected=D(900))
    incomes = [period.income for period in result.budgets[0].periods]
    assert incomes == [0, 0, 3000, 900]
    assert find(result.budgets[0].periods[-1], "Rent").funded == 900


# Averages


def average(text: str, on: date = TODAY, today: date = TODAY) -> Averages | None:
    entries, errors, options = loader.load_string(ACCOUNTS + text)
    assert not errors
    [budget] = compute(entries, options, today=today).budgets
    return averages(entries, options, budget.budget, on, today)


def test_averages_are_over_the_year_before() -> None:
    text = START + RENT + line("Trip", 'type: "savings"', "amount: 5", FUN_ACCOUNT)
    text += earn("2025-02-01", "99999") + earn("2026-03-02", "99999")  # outside it
    text += earn("2025-03-01", "2400") + earn("2026-02-28", "1200")
    text += move("2025-06-01", "Expenses:Rent", "1200")
    text += move("2025-06-01", "Expenses:Fun", "240")
    text += move("2025-06-01", "Expenses:Food", "60")
    found = average(text, date(2026, 3, 15))
    assert (found.count, found.first, found.last) == (12, "2025-03", "2026-02")
    assert found.income == 300
    # sorted into today's lines, though most of it is from before the budget
    assert found.lines == {"Rent": 100, "Trip": 20}
    assert found.unbudgeted == {"Expenses:Food": 5}
    assert (found.spent, found.left) == (125, 175)
    # for a date in the future, it's the last finished year
    assert average(text, date(2027, 1, 1)).last == "2026-03"


def test_averages_of_a_new_ledger() -> None:
    text = START + RENT + earn("2026-02-10", "300") + earn("2026-04-01", "9999")
    found = average(text)
    assert (found.count, found.first, found.income) == (2, "2026-02", 150)
    assert average(text, date(2026, 2, 1)) is None
    assert average(START + RENT) is None
    opening = move("2025-10-31", "Assets:Savings", "500")
    assert average(START + RENT + opening) is None
    assert average(text + opening) == found


def test_averages_follow_the_cadence() -> None:
    settings = '  cadence: "weekly"\n  allowance: 40 CAD\n'
    text = START + settings + RENT + move("2025-01-01", "Expenses:Rent", "1")
    found = average(text + move("2026-04-01", "Expenses:Rent", "52"))
    assert (found.count, found.income, found.lines) == (52, 40, {"Rent": 1})


# Mistakes


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (RENT, "no \"start\" for the budget 'Budget'"),
        (START + START, "already started"),
        (START + '2026-01-01 custom "advanced-budget" "lines" "X"\n', "expected one"),
        (START + '2026-01-01 custom "advanced-budget" "line"\n', "a line's name"),
        (START + line("X", 'accounts: "Expenses:Fun"'), "needs an 'amount'"),
        (START + line("X", "amount: 5"), "needs 'accounts'"),
        (START + line("X", "amount: 5", 'accounts: "Expenses:Fnu"'), "no account"),
        (START + line("X", 'asset: "Assets:Svings"'), "no account 'Assets:Svings'"),
        (
            START + line("X", "amount: 5", 'accounts: "Assets:Savings"', SAVINGS),
            "can't be one of its 'accounts'",
        ),
        (START + RENT + share("Rnet", "tier: 2", "percent: 5"), "no line 'Rnet' yet"),
        (START + RENT + share("Rent", "tier: 1", "percent: 5"), "already in tier 1"),
        (START + RENT + share("Rent", "percent: 5"), "needs a 'tier'"),
        (START + carry("2026-01-01", '"5"'), "an amount, which can be negative"),
        (START + carry("2026-01-01", '"Tier 0"'), "or a tier"),
        (START + carry("2026-01-01", "5 USD"), '"carry-forward" must be in CAD'),
        (START + line("X", "percent-of-income: 101"), "'percent-of-income' must be"),
        (START + RENT + share("Rent", "tier: 2"), "needs an 'amount', 'percent' or"),
        (START + line("X", 'type: "savings"', "overflow: 5"), "TRUE or FALSE"),
        (START + SPARE.replace("overflow", "percent: 5\n  overflow"), "can't have an"),
        (
            START + RENT + share("Rent", "tier: 2", "amount: 5", "overflow: TRUE"),
            "what's left in tier 2",
        ),
        (START + line("X", "ammount: 5"), "unknown setting 'ammount'"),
        (START + line("X", "amount: 5 USD"), "must be in CAD"),
        (START + line("X", "tier: 1.5"), "'tier' must be"),
        (START + line("X", 'type: "yearly"'), "'type' must be"),
        (START + line("X", 'type: "target"'), "needs a 'target'"),
        (START + line("X", "amount: 5", kind="adjust"), "no line 'X' yet"),
        (START + line("Rent", on="2025-01-01"), "before the budget starts"),
        (START + tier('"1"', "proportional"), "the tier's number"),
        (START + tier("1.5", "proportional"), "'tier' must be"),
        (START + tier("1", "fair"), "'funding' must be"),
        (START + RENT + paper("2026-01-01", "clear", "Rnet"), "no line 'Rnet'"),
        (START + RENT + paper("2026-01-01", "clear", "Rent"), "no balance to change"),
        (
            START + RENT + paper("2026-01-01", "transfer", "Rent", "5 CAD"),
            "no balance to change",
        ),
        (
            START + SPARE + paper("2026-01-01", "transfer", "Spare", '"Rnet" 5 CAD'),
            "no line 'Rnet'",
        ),
        (
            START + SPARE + paper("2026-01-01", "transfer", "Spare", '"Spare" 5 CAD'),
            "to itself",
        ),
        (
            START + SPARE + paper("2026-01-01", "transfer", "Spare", "5 USD"),
            "must be in CAD",
        ),
        (START + SPARE + paper("2026-01-01", "transfer", "Spare"), "the fund it's"),
        (START + RENT + paper("2026-01-01", "add", "Rent"), "a line's name and an"),
        (
            START + RENT + move("2026-01-02", "Expenses:Fun", "5", 'budget-line: "X"'),
            "no line 'X'",
        ),
        (
            START
            + RENT
            + line("Rent 2", "amount: 5", 'accounts: "Expenses:Rent"')
            + move("2026-01-02", "Expenses:Rent", "5"),
            "in more than one line: Rent, Rent 2",
        ),
    ],
)
def test_mistakes(text: str, message: str) -> None:
    assert message in errors(text)


def test_order_of_a_days_directives_doesnt_matter() -> None:
    """Beancount sorts a day by line number, even across included files."""
    opening = paper("2026-01-01", "add", "Rest", "5 CAD")
    result = run(opening + REST + START)
    assert not result.errors
    assert find(result.budgets[0].periods[0], "Rest").closing == 5


def test_plugin_reports_mistakes() -> None:
    plugin = 'plugin "minchin.beancount.advanced_budgeting"\n'
    _, found, _ = loader.load_string(plugin + ACCOUNTS + START + RENT)
    assert not found
    _, found, _ = loader.load_string(plugin + ACCOUNTS + RENT)
    assert ["start" in error.message for error in found] == [True]


# The Fava page


def test_tick_values() -> None:
    assert tick_values(D(-60), D(400)) == [-200, 0, 200, 400]
    assert tick_values(D(0), D(0))[0] == 0


def test_charts() -> None:
    [totals] = charts(periods(RENT + REST + earn("2026-01-01", "1500")))
    assert [series.name for series in totals.series] == ["Income", "Budgeted", "Spent"]
    assert {series.style for series in totals.series} == {"line"}
    assert [mark.value for mark in totals.series[0].marks][0] == 1500
    assert charts([]) == []


def tops(fund: FundCharts) -> list[Decimal]:
    return [chart.ticks[-1][1] for chart in fund.charts]


def marks(chart: Chart, name: str) -> list[Mark]:
    return next(series.marks for series in chart.series if series.name == name)


def test_fund_charts() -> None:
    """All of a fund is on one graph, with close-ups of what's too small to see."""
    roof = ('type: "target"', "target: 100000 CAD", "amount: 200 CAD")
    text = line("Roof", *roof, 'accounts: "Expenses:Bills"')
    text += paper("2026-01-01", "add", "Roof", "50000 CAD")
    text += "".join(earn(f"2026-0{month}-01", "500") for month in (1, 2, 3))
    text += move("2026-02-20", "Expenses:Bills", "3000")
    [fund] = fund_charts(periods(text))
    assert (fund.saved, fund.target) == (50600, 100000)
    assert tops(fund) == [200, 4000, 100000]
    names = ["Deposits", "Withdrawals", "On paper", "Target", "Balance"]
    for chart in fund.charts:
        assert [series.name for series in chart.series] == names
    # the months line up, from one copy to the next
    assert len({tuple(chart.labels) for chart in fund.charts}) == 1

    # with nothing hard to see, there's only one
    text = line("Trip", 'type: "target"', "target: 900 CAD", "amount: 300 CAD")
    [fund] = fund_charts(periods(text + earn("2026-01-01", "500")))
    assert tops(fund) == [1000]
    assert fund_charts(periods(RENT)) == []


def test_fund_chart_directions() -> None:
    """Up adds to the balance and down takes from it, whatever caused it."""
    text = line("Bills", *BILLS) + earn("2026-01-01", "500")
    text += move("2026-01-20", "Expenses:Bills", "40")
    text += move("2026-02-20", "Expenses:Bills", "-30")
    found = periods(text)
    find(found[2], "Bills").funded = D(-60)  # a contribution taken back
    chart = fund_charts(found)[0].charts[0]
    zero = next(y for y, value in chart.ticks if value == 0)

    def is_up(mark: Mark) -> bool:
        assert mark.height > 0
        assert mark.y == pytest.approx(zero) or mark.y + mark.height <= zero + 0.01
        return mark.y < zero - 0.01

    january, march = marks(chart, "Deposits")
    withdrawal, refund = marks(chart, "Withdrawals")
    assert (is_up(january), is_up(march)) == (True, False)
    assert (is_up(withdrawal), is_up(refund)) == (False, True)
    assert (withdrawal.value, refund.value) == (-40, 30)


def test_bars_stack() -> None:
    """A deposit and a refund in the same period don't hide each other."""
    text = line("Bills", *BILLS) + earn("2026-01-01", "500")
    text += move("2026-01-20", "Expenses:Bills", "-30")
    chart = fund_charts(periods(text))[0].charts[0]
    deposit, refund = marks(chart, "Deposits")[0], marks(chart, "Withdrawals")[0]
    assert refund.y + refund.height == pytest.approx(deposit.y)


@pytest.mark.parametrize(
    ("text", "settings"),
    [
        (earn("2026-01-01", "5000"), ""),
        (earn("2026-01-01", "600"), ""),
        ("", ""),
        # overspending, in a tier and outside the budget
        (earn("2026-01-01", "1500") + move("2026-01-09", "Expenses:Rent", "1900"), ""),
        (earn("2026-01-01", "1500") + move("2026-01-09", "Expenses:Food", "1900"), ""),
        # refunds
        (move("2026-01-09", "Expenses:Rent", "-70"), ""),
        (move("2026-01-09", "Expenses:Food", "-70"), ""),
        (move("2026-01-09", "Expenses:Rent", "80") + earn("2026-01-01", "-50"), ""),
        # moving an amount, both ways, and more than there is
        (earn("2026-01-01", "3000") + carry("2026-01-01", "-700 CAD"), ""),
        (earn("2026-01-01", "600") + carry("2026-01-01", "-700 CAD"), ""),
        (carry("2026-01-01", "700 CAD"), ""),
        (earn("2026-01-01", "-50") + carry("2026-01-01", "700 CAD"), ""),
        (
            move("2026-01-09", "Expenses:Food", "400")
            + earn("2026-02-01", "900")
            + carry("2026-02-01", "-200 CAD"),
            "  carry: TRUE\n",
        ),
        # keeping a tier's money, with spending and a refund in it too
        (earn("2026-01-01", "3000") + carry("2026-01-01", '"Tier 2"'), ""),
        (
            earn("2026-01-01", "3000")
            + carry("2026-01-01", '"Tier 1"')
            + move("2026-01-09", "Expenses:Food", "40"),
            "",
        ),
        (
            earn("2026-01-01", "3000")
            + carry("2026-01-01", '"Tier 1"')
            + move("2026-01-09", "Expenses:Food", "-40"),
            "",
        ),
        # carrying forward, both ways
        (earn("2026-01-01", "3000"), "  carry: TRUE\n"),
        (
            move("2026-01-09", "Expenses:Food", "400") + earn("2026-02-01", "100"),
            "  carry: TRUE\n",
        ),
    ],
)
def test_flows_add_up(text: str, settings: str) -> None:
    """All the money that goes into a tier comes out again."""
    shared = share("Rent", "tier: 2", "amount: 100 CAD")
    found = periods(settings + RENT + FUN + text)
    found += periods(settings + RENT + FUN + shared + text)
    found += periods(settings + RENT + SPARE + FUN + text)
    for period in found:
        steps = stages(period)
        for stage in steps:
            assert all(block.value >= 0 for block in stage.sources)
            ends = sum(item.value - item.overspent for item in stage.payments)
            assert all(0 <= item.overspent <= item.value for item in stage.payments)
            assert stage.value == stage.onward + ends
        for stage, following in zip(steps, steps[1:]):
            assert stage.onward == following.arrives
        chart = flow_chart(period)
        for block in chart.blocks:
            if block.label == "right":
                assert block.filled_in == pytest.approx(block.height)
            assert block.y + block.height <= chart.height + 0.01


def test_flow_chart_joins_tiers() -> None:
    """A line that two tiers pay for is one block, with a ribbon from each."""
    text = RENT + CAR + REST + earn("2026-01-01", "3000")
    text += move("2026-01-02", "Expenses:Rent", "1000")
    chart = flow_chart(periods(text)[0])
    [car] = [block for block in chart.blocks if block.name == "Car"]
    assert car.value == 560
    ribbons = {item.name: item for item in chart.ribbons if "Car" in item.name}
    values = {name: ribbon.value for name, ribbon in ribbons.items()}
    assert values == {"Tier 2 to Car": 200, "Tier 3 to Car": 360}
    assert len({ribbon.colour for ribbon in ribbons.values()}) == 2


def test_flow_chart_says_what_is_short() -> None:
    rent, food = RENT, line("Food", "amount: 500 CAD", 'accounts: "Expenses:Food"')
    text = rent + food + earn("2026-01-01", "1200")
    text += move("2026-01-02", "Expenses:Rent", "1000")
    text += move("2026-01-02", "Expenses:Food", "200")
    blocks = {block.name: block for block in flow_chart(periods(text)[0]).blocks}
    assert (blocks["Food"].value, blocks["Food"].wanted) == (200, 500)
    assert blocks["Rent"].wanted is None
    assert OVERSPENT not in blocks


def test_flow_chart_has_one_overspent_block() -> None:
    """A tier that no money reaches shows none, even if its lines were spent from."""
    text = RENT + FUN + earn("2026-01-01", "700")
    text += move("2026-01-09", "Expenses:Rent", "1000")
    text += move("2026-01-09", "Expenses:Fun", "80")
    text += move("2026-01-09", "Expenses:Food", "20")
    period = periods(text)[0]
    chart = flow_chart(period)
    blocks = {block.name: block for block in chart.blocks}
    assert (blocks["Tier 1"].value, blocks["Tier 2"].value) == (700, 0)
    assert (blocks["Rent"].overspent, blocks["Fun"].overspent) == (300, 80)
    assert [block.value for block in chart.blocks if block.name == OVERSPENT] == [400]
    assert period.left == -400


def test_flow_chart_true_up_is_not_overspending() -> None:
    """Going over one line is fine, if the tier below can pay for it."""
    text = RENT + FUN + earn("2026-01-01", "3000")
    text += move("2026-01-09", "Expenses:Rent", "1100")
    blocks = {block.name: block for block in flow_chart(periods(text)[0]).blocks}
    assert OVERSPENT not in blocks
    assert blocks["Tier 2"].value == 1900


def test_flow_charts_can_share_a_scale() -> None:
    period = periods(RENT + earn("2026-01-01", "1000"))[0]
    assert flow_chart(period, D(2000)).blocks[0].height == pytest.approx(150)
    assert flow_chart(period).blocks[0].height == pytest.approx(300)


def test_income_slider() -> None:
    assert most_income(periods(RENT + earn("2026-01-01", "900"))) >= 1000
    assert most_income([]) == 1000


@pytest.mark.parametrize(
    ("text", "number"),
    [("1,500.50", D("1500.50")), ("", None), ("x", None), ("NaN", None), ("-1", None)],
)
def test_parse_income(text: str, number: Decimal | None) -> None:
    assert parse_income(text) == number


def test_fava_page(tmp_path: Path) -> None:
    from fava.application import create_app

    extension = "minchin.beancount.advanced_budgeting.fava_ext"
    month = datetime.date.today().replace(day=1)
    last = (month - datetime.timedelta(days=1)).replace(day=1)
    trip = ('type: "target"', "target: 3000 CAD", SAVINGS)
    path = tmp_path / "main.beancount"
    path.write_text(
        ACCOUNTS
        + f'2020-01-01 custom "fava-extension" "{extension}"\n'
        + f'{last} custom "advanced-budget" "start"\n'
        + line("Rent", "amount: 1000", 'accounts: "Expenses:Rent"', on=str(last))
        + line("Trip <b>", "tier: 2", *trip, on=str(last))
        + line("Tithing", 'type: "savings"', "percent-of-income: 10", on=str(last))
        + carry(str(last), '50 CAD\n  comment: "From the summer"')
        + paper(str(last), "transfer", "Trip <b>", '"Tithing" 7 CAD')
        + paper(str(last), "transfer", "Tithing", "3 CAD")
        + carry(str(datetime.date.today()), '"Tier 2"')
        + paper(str(last), "note", "Slow month")
        + earn(str(last), "1234")
        + move(str(last), "Expenses:Fun", "11"),
        encoding="utf-8",
    )
    client = create_app([path], load=True).test_client()
    slug = client.get("/").headers["Location"].strip("/").split("/")[0]
    url = f"/{slug}/extension/AdvancedBudget/"

    page = client.get(url)
    assert page.status_code == 200
    assert "Try another income" in page.text
    assert "Trip &lt;b&gt;" in page.text
    # where it goes, the totals and the two funds; graphs have another inside
    assert page.text.count("<svg") == 7
    assert 'type="range"' in page.text
    script = client.get(f"/{slug}/extension_js_module/AdvancedBudget.js")
    assert "onExtensionPageLoad" in script.text

    page = client.get(f"{url}?period={last}").text
    assert "1234" in page
    assert "Slow month" in page
    assert re.search(r"From funds</dt><dd>\s*3", page)
    assert "carried forward and from funds" in page
    assert "10% of income" in page
    assert re.search(r"Carried in</dt><dd>\s*50", page)
    assert f"<li>{last}: From the summer</li>" in page
    assert "Where the Money Is" in page
    assert "(short)" in page
    # nothing was spent of the 1000 for rent
    assert re.search(r'class="under" title="Budget: 1000"\s*>\(\+1000\)', page)
    assert "not in the budget" in page
    assert "Try another income" not in page
    assert "Where It Goes" in page
    assert "Averages" not in page  # there's nothing from before it
    page = client.get(url).text
    assert f"from {last:%Y-%m} to {last:%Y-%m} (1 month)" in page
    averages = page.split("budget-averages")[-1].split("</table>")[0]
    assert "1234" in averages
    assert "not in the budget" in averages

    # the slider swaps in this part of the page
    page = client.get(url + "?income=5,432&partial=true").text
    assert page.lstrip().startswith("<style>")
    changes = page.split('id="budget-period"')[1]
    assert "as if income were 5432 CAD" in changes
    assert "Income: 5432" in changes
    assert "Kept for the next period</dt>" in changes
    assert "Kept for the next period</em>" in changes
    assert client.get(url + "?income=x&period=x&budget=x").status_code == 200
    assert "nothing in the dates" in client.get(url + "?time=2020").text


def test_fava_page_bars_go_past_the_budget(tmp_path: Path) -> None:
    from fava.application import create_app

    extension = "minchin.beancount.advanced_budgeting.fava_ext"
    month = datetime.date.today().replace(day=1)
    path = tmp_path / "main.beancount"
    path.write_text(
        ACCOUNTS
        + f'2020-01-01 custom "fava-extension" "{extension}"\n'
        + f'{month} custom "advanced-budget" "start"\n'
        + line("Rent", "amount: 1000", 'accounts: "Expenses:Rent"', on=str(month))
        + earn(str(month), "2000")
        + move(str(month), "Expenses:Rent", "1500")
        + usd(str(month), "1.50")
        + line(
            "Trip",
            'type: "target"',
            "target: 100.00 USD",
            "amount: 10 CAD",
            on=str(month),
        ),
        encoding="utf-8",
    )
    client = create_app([path], load=True).test_client()
    slug = client.get("/").headers["Location"].strip("/").split("/")[0]
    page = client.get(f"/{slug}/extension/AdvancedBudget/").text
    assert page.count(">150 <small>(100.00 USD)</small>") == 1
    assert "saved of 150 CAD <small>(100.00 USD)</small>" in page
    # the budget is half of the bar's width
    assert 'class="used" style="width: 50.0%"' in page
    assert 'class="over" style="left: 50.0%; width: 25.0%"' in page


def test_fava_page_without_a_budget(tmp_path: Path) -> None:
    from fava.application import create_app

    extension = "minchin.beancount.advanced_budgeting.fava_ext"
    path = tmp_path / "main.beancount"
    path.write_text(
        ACCOUNTS + f'2020-01-01 custom "fava-extension" "{extension}"\n' + RENT,
        encoding="utf-8",
    )
    client = create_app([path], load=True).test_client()
    slug = client.get("/").headers["Location"].strip("/").split("/")[0]
    page = client.get(f"/{slug}/extension/AdvancedBudget/").text
    assert "There is no budget yet" in page
    assert "for the budget" in page
