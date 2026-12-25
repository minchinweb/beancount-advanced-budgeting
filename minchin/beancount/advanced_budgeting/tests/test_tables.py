# Copyright (c) 2026 William Minchin
from __future__ import annotations

from dataclasses import replace
import datetime
from decimal import Decimal
import html
import json
from pathlib import Path
import re
import textwrap
from typing import Any

from beancount import loader
import pytest

from minchin.beancount.advanced_budgeting.config import (
    LINE_TYPES,
    Budget,
    Line,
    read_budgets,
)
from minchin.beancount.advanced_budgeting.editor import account_choices
from minchin.beancount.advanced_budgeting.tables import (
    COLUMNS,
    Row,
    changed_rows,
    format_table,
    parse_budget,
    parse_table,
    parse_target,
    rows_for,
)

from .test_budget import ACCOUNTS, START, line, share

date = datetime.date
JANUARY = date(2026, 1, 1)


def table(text: str, *meta: str, on: str = "2026-01-01") -> str:
    lines = "".join(f"  {item}\n" for item in meta)
    return f'{on} custom "advanced-budget" "table" "\n{text}\n"\n{lines}'


def read(text: str) -> tuple[Budget | None, str]:
    entries, errors, options = loader.load_string(ACCOUNTS + START + text)
    assert not errors
    budgets, problems = read_budgets(entries, options)
    return (budgets or [None])[0], "\n".join(error.message for error in problems)


def lines_of(text: str, on: date = JANUARY) -> list[Line]:
    """The lines in a month, without the places they're written."""
    budget, problems = read(text)
    assert not problems
    found = budget.lines(on, (on + datetime.timedelta(days=31)).replace(day=1))
    return [
        replace(
            item,
            position=(0, 0),
            shares=tuple(replace(part, position=(0, 0)) for part in item.shares),
        )
        for item in found
    ]


FULL = """
  Line       | Budget      | Accounts                    | Target           | Asset
  # Tier 1: to live
  Rent       | 1000        | Expenses:Rent
  ; a comment
  Bills      |             | Expenses:Bills              | 1200/year Jun 15 | Assets:Savings
  # Tier 2
  Fun        | 50 + 10%    | Expenses:Fun, Expenses:Food
  Car        | 200         |                             | 9000 by 2027-06-01
  Trip       |             |                             | 1000 USD
  # Tier 3
  Car        | 20%
  Spare      | rest
"""


def test_a_table_is_the_same_as_directives() -> None:
    directives = (
        line("Rent", "amount: 1000", 'accounts: "Expenses:Rent"')
        + line(
            "Bills",
            'type: "annual"',
            "target: 1200",
            "due: 2026-06-15",
            'accounts: "Expenses:Bills"',
            'asset: "Assets:Savings"',
        )
        + line(
            "Fun",
            "tier: 2",
            "amount: 50",
            "percent: 10",
            'accounts: "Expenses:Fun, Expenses:Food"',
        )
        + line(
            "Car",
            "tier: 2",
            'type: "target"',
            "amount: 200",
            "target: 9000",
            "due: 2027-06-01",
        )
        + line("Trip", "tier: 2", 'type: "target"', "target: 1000 USD")
        + share("Car", "tier: 3", "percent: 20")
        + line("Spare", "tier: 3", 'type: "savings"', "overflow: TRUE")
    )
    assert lines_of(table(FULL)) == lines_of(directives)


def test_a_later_table_changes_only_what_it_says() -> None:
    february, march = date(2026, 2, 1), date(2026, 3, 1)
    text = table(FULL)
    text += table("Rent | 1100\n# Tier 3\nCar | 30%\nFun |", on="2026-02-01")
    text += table("Rent | 900\n# Tier 3\nCar | 5%", "once: TRUE", on="2026-02-01")
    text += table("Fun | end\n# Tier 3\nCar | end", on="2026-03-01")

    def by_name(on: date) -> dict[str, Line]:
        return {item.name: item for item in lines_of(text, on)}

    january = by_name(date(2026, 1, 1))
    changed = by_name(february)
    assert (january["Rent"].amount, changed["Rent"].amount) == (1000, 900)
    assert changed["Rent"].accounts == ("Expenses:Rent",)
    assert changed["Fun"] == replace(january["Fun"], tier=3)  # moved
    assert [part.percent for part in changed["Car"].shares] == [5]
    after = by_name(march)
    assert after["Rent"].amount == 1100
    assert "Fun" not in after
    assert after["Car"] == replace(january["Car"], shares=())


def test_clearing_cells() -> None:
    text = table(FULL) + table(
        "Line | Budget | Target | Asset\nCar | suggested\nBills | 10 | none | none",
        on="2026-02-01",
    )
    lines = {item.name: item for item in lines_of(text, date(2026, 2, 1))}
    assert not lines["Car"].has_formula
    assert (lines["Bills"].type, lines["Bills"].target) == ("expense", None)
    assert (lines["Bills"].due, lines["Bills"].asset) == (None, None)


def test_type_and_order_columns() -> None:
    text = "Line | Budget | Accounts | Type | Order\n"
    text += "A | 10 | Expenses:Fun | Savings | \nB | 10 | Expenses:Food | | -1"
    lines = lines_of(table(text))
    assert [(item.name, item.type) for item in lines] == [
        ("B", "expense"),
        ("A", "savings"),
    ]


def test_comments_are_notes() -> None:
    text = "Line | Budget | Accounts | Comment\nFun | 5 | Expenses:Fun | Not much"
    budget, _ = read(table(text, 'comment: "New year"'))
    assert [(note.line, note.text) for note in budget.notes] == [
        ("Fun", "Not much"),
        (None, "New year"),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Rent | lots | Expenses:Rent", "'Rent': can't read the budget 'lots'"),
        ("Rent | 5 + 6 | Expenses:Rent", "can't read the budget '5 + 6'"),
        ("Rent | 5 USD | Expenses:Rent", "'Rent': 'amount' must be in CAD"),
        ("Rent | 5 | Expenses:Rnet", "no account matches 'Expenses:Rnet'"),
        ("Car | 5 | | 9000 by June", "can't read the target '9000 by June'"),
        ("Car | 5 | | 9000 by Jun 15", "can't read the target"),
        ("Car | 5 | | 9000 by 2027-13-01", "can't read the target"),
        ("Line | Bugdet\nRent | 5", "unknown or repeated column 'bugdet'"),
        ("# Teir 1\nRent | 5 | Expenses:Rent", "expected a heading like"),
        ("Rent | 5 | Expenses:Rent | | | 7", "more cells than there are columns"),
        (" | 5 | Expenses:Rent", "a row has no line's name"),
        ("Rent | 5 | Expenses:Rent\nRent | 6", "in the same tier of a table twice"),
        ("# Tier 1\nA | 5\n# Tier 2\nA | | Expenses:Fun", "accounts in its own tier"),
        ("# Tier 1\nA | 5\n# Tier 2\nA", "say what it gets from tier 2"),
        ("Nope | end", "no line 'Nope' yet"),
    ],
)
def test_mistakes(text: str, message: str) -> None:
    assert message in read(table(text))[1]


def test_a_mistake_says_which_row() -> None:
    entries, _, options = loader.load_string(
        'option "operating_currency" "CAD"\n' + START + table("A | 5\nB | lots")
    )
    _, [error] = read_budgets(entries, options)
    assert error.source["lineno"] == 5


def test_a_line_cannot_end_for_one_period() -> None:
    text = table("A | 5") + table("A | end", "once: TRUE", on="2026-02-01")
    assert "budget 0 instead" in read(text)[1]


def test_cells() -> None:
    found = parse_budget("$1,400.50")
    assert found.pop("amount") == Decimal("1400.50")
    assert set(found.values()) == {None}
    found = parse_budget("1.5% Of Income + 10% + 50")
    assert [found[key] for key in ("amount", "percent", "percent-of-income")] == [
        50,
        10,
        Decimal("1.5"),
    ]
    assert parse_budget("2.5% + 10")["percent"] == Decimal("2.5")
    leap = parse_target("10/year Feb 29", 2026)
    assert leap["due"] == date(2024, 2, 29)
    for text in ("600 / year", "600 per year", "600/yr"):
        assert parse_target(text, 2026)["type"] == "annual"
    assert parse_target("600/year due June 5", 2026)["due"] == date(2026, 6, 5)


def test_format_keeps_everything() -> None:
    first = format_table(parse_table(FULL))
    assert format_table(parse_table(first)) == first
    assert lines_of(table(first)) == lines_of(table(FULL))
    assert "# Tier 1: to live\n" in first
    assert "  ; a comment\n  Bills" in first


def test_the_budget_as_rows() -> None:
    """Writing out the whole budget, and reading that, changes nothing."""
    budget, _ = read(table(FULL))
    rows = rows_for(budget.lines(date(2026, 1, 1), date(2026, 2, 1)))
    from_rows = format_table(parse_table(format_table_of(rows)))
    assert lines_of(table(from_rows)) == lines_of(table(FULL))


def format_table_of(rows: list[Row]) -> str:
    return format_table(replace(parse_table(""), rows=rows))


Edit = dict[str, Any]


@pytest.mark.parametrize(
    "edits",
    [
        {("Rent", 1): {"budget": "1100"}},
        {("Rent", 1): {"tier": 4}},
        {("Rent", 1): None},
        {("Car", 2): {"tier": 1}},
        {("Car", 2): {"tier": 1}, ("Car", 3): {"budget": "30%"}},
        {("Car", 3): {"tier": 4}},
        {("Car", 3): {"tier": 4}, ("Car", 2): {"tier": 1, "budget": "5"}},
        {("Car", 3): None},
        {("Car", 2): None, ("Car", 3): None},
        {("Car", 3): {"budget": ""}},
        {("Bills", 1): {"asset": "", "target": "900/year"}},
        {("Car", 2): {"budget": "", "target": "8000"}},
        {("Fun", 2): {"budget": "rest", "order": "3"}},
        {("Fun", 2): {"budget": "50 + 1% of income"}},
        {("Car", 3): {"budget": "10% + 5% of income"}},
        {("Rent", 5): {"budget": "5", "new": True}},
        {("Rent", 1): {"accounts": ""}},
        {("Rent", 1): {"type": "savings"}},
        {("Rent", 1): {"accounts": "", "target": "900"}},
        {("Bills", 1): {"target": "", "budget": "5"}},
        {("Bills", 1): {"target": "", "budget": "5", "type": "savings"}},
        {("Spare", 3): {"accounts": "Expenses:Taxes"}},
        {("New", 2): {"budget": "5", "accounts": "Expenses:Taxes", "new": True}},
    ],
)
def test_changed_rows(edits: dict[tuple[str, int], Edit | None]) -> None:
    """Writing only what changed gives the same budget as writing all of it."""
    budget, _ = read(table(FULL))
    before = rows_for(budget.lines(date(2026, 1, 1), date(2026, 2, 1)))
    after: list[tuple[Row, tuple[str, int] | None]] = []
    for row in before:
        key = (row.name, row.tier)
        edit = edits.get(key, {})
        if edit is None:
            continue
        cells = {**row.cells, **edit}
        tier = cells.pop("tier", row.tier)
        cells = {name: cell for name, cell in cells.items() if cell}
        after.append((Row(row.name, tier, cells), key))
    for (name, tier), edit in edits.items():
        if edit and "new" in edit:
            cells = {column: cell for column, cell in edit.items() if column != "new"}
            after.append((Row(name, tier, cells), None))

    changes = table(format_table_of(changed_rows(before, after)), on="2026-02-01")
    changed, problems = read(table(FULL) + changes)
    assert not problems
    found = rows_for(changed.lines(date(2026, 2, 1), date(2026, 3, 1)))
    # a share without a budget is one that's gone
    wanted = [row for row, _ in after if row.cells]
    assert sorted((row.name, row.tier, sorted(row.cells.items())) for row in found) == (
        sorted((row.name, row.tier, sorted(row.cells.items())) for row in wanted)
    )


def test_changed_rows_when_the_type_is_blank_again() -> None:
    """It goes back to what the other columns say."""
    cells = {"budget": "5", "accounts": "Expenses:Fun"}
    before = Row("Fun", 1, {**cells, "type": "savings"})
    [row] = changed_rows([before], [(Row("Fun", 1, cells), ("Fun", 1))])
    assert row.cells == {"type": "expense"}


def test_changed_rows_refuses_to_rename() -> None:
    row = Row("Rent", 1, {"budget": "5"})
    with pytest.raises(ValueError, match="can't be renamed"):
        changed_rows([row], [(Row("House", 1, {"budget": "5"}), ("Rent", 1))])


def test_nothing_changed() -> None:
    rows = [Row("Rent", 1, {"budget": "5"})]
    assert changed_rows(rows, [(rows[0], ("Rent", 1))]) == []


# The editor


EXTENSION = "minchin.beancount.advanced_budgeting.fava_ext"
MONTH = datetime.date.today().replace(day=1)


class Page:
    """Fava, with a budget in an included file."""

    def __init__(self, folder: Path, text: str, read_only: bool = False) -> None:
        from fava.application import create_app

        self.path = folder / "budget.bean"
        self.path.write_text(text, encoding="utf-8", newline="")
        main = folder / "main.beancount"
        main.write_text(
            ACCOUNTS
            + f'2020-01-01 custom "fava-extension" "{EXTENSION}"\n'
            + 'include "budget.bean"\n',
            encoding="utf-8",
        )
        self.app = create_app([main], load=True, read_only=read_only)
        self.client = self.app.test_client()
        slug = self.client.get("/").headers["Location"].strip("/").split("/")[0]
        self.url = f"/{slug}/extension/AdvancedBudget/"

    def open(self, edit: str, on: date = MONTH) -> dict[str, Any]:
        """Read the grid, as the page's script does."""
        response = self.client.get(self.url, query_string={"edit": edit, "from": on})
        page = response.text
        assert response.status_code == 200
        grid = page[page.index('<table class="budget-table budget-editor"') :]
        grid = grid[: grid.index("</table>")]
        data = dict(re.findall(r'data-(budget|edit|from|version)="([^"]*)"', grid))
        data["rows"] = []
        for index, row in re.findall(r'<tr data-index="(\d+)">(.*?)</tr>', grid, re.S):
            cells = dict(re.findall(r'name="(\w+)".*?value="([^"]*)"', row))
            kind = re.search(r'<option value="(\w*)" selected', row)
            data["rows"].append({**cells, "type": kind[1], "index": int(index)})
        return data

    def save(self, data: dict[str, Any], **headers: str) -> tuple[int, str]:
        response = self.client.post(f"{self.url}save", json=data, headers=headers)
        return response.status_code, (response.json or {}).get("error", "")

    @property
    def table_ids(self) -> list[str]:
        page = self.client.get(self.url).text
        return re.findall(r'<option value="([0-9a-f]{16})"', page)


def test_editor_writes_only_changes(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table(FULL.replace("USD", "CAD")))
    before = page.path.read_text(encoding="utf-8")
    data = page.open("new")
    assert [row["line"] for row in data["rows"]][:2] == ["Rent", "Bills"]
    data["rows"][0]["budget"] = "1100"
    data["rows"].append(
        {"line": 'The "Fund"', "tier": "3", "budget": "5", "accounts": "Expenses:Taxes"}
    )
    assert page.save(data) == (200, "")
    after = page.path.read_text(encoding="utf-8")
    assert after == before + (
        f'\n{MONTH} custom "advanced-budget" "table" "\n'
        "  Line       | Budget | Accounts\n"
        "\n  # Tier 1\n"
        "  Rent       | 1100\n"
        "\n  # Tier 3\n"
        '  The \\"Fund\\" | 5      | Expenses:Taxes\n'
        '"\n'
    )
    rows = {row["line"]: row for row in page.open("new")["rows"]}
    assert rows["Rent"]["budget"] == "1100"


def test_account_choices() -> None:
    """Spending comes first, and only asset accounts can hold money."""
    text = """
    2020-01-01 open Expenses:Old
    2020-01-01 open Expenses:Kids:School
    2025-06-01 close Expenses:Old
    2026-06-01 close Expenses:Kids:School
    """
    entries, _, options = loader.load_string(ACCOUNTS + textwrap.dedent(text))
    choices = account_choices(entries, options, JANUARY)
    accounts = choices["accounts"]
    assert "Expenses:Old" not in accounts
    # a parent that was never opened, and one that closes later
    assert {"Expenses:Kids", "Expenses:Kids:School"} <= set(accounts)
    assert accounts.index("Expenses:Taxes") < accounts.index("Assets:Bank")
    assert choices["asset"] == ["Assets:Bank", "Assets:Savings", "Assets:Savings:Car"]


def test_editor_offers_accounts(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"))
    text = page.client.get(page.url, query_string={"edit": "new"}).text
    choices = json.loads(html.unescape(re.search('data-choices="(.*?)"', text)[1]))
    assert "Expenses:Food:Out" in choices["accounts"]
    assert choices["asset"][0] == "Assets:Bank"


def test_editor_shows_averages(tmp_path: Path) -> None:
    """Even when there's nothing in the budget yet."""
    spent = "".join(
        f'2026-0{month}-05 * "Shop"\n  {account}  90 CAD\n  Assets:Bank\n'
        for month in (1, 2, 3)
        for account in ("Expenses:Rent", "Expenses:Food")
    )
    start = START.replace("2026-01-01", "2026-04-01")
    page = Page(tmp_path, start + spent)
    query = {"edit": "new", "from": "2026-04-01"}
    text = page.client.get(page.url, query_string=query).text
    assert "On average, from 2026-01 to 2026-03 (3 months)" in text
    assert len(re.findall(r"</a>\s*: 90", text)) == 2

    page = Page(tmp_path, start + spent + table(FULL, on="2026-04-01"))
    text = page.client.get(page.url, query_string=query).text
    grid = text.split("budget-editor")[-1].split("</table>")[0]
    assert grid.count("Usually spent") == 1
    assert re.findall(r'class="num usual">([^<]*)</td>', grid)[:1] == ["90"]


def test_editor_help_is_right(tmp_path: Path) -> None:
    """What it says you can write is what can be read."""
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"))
    for edit in ("new", page.table_ids[0]):
        text = page.client.get(page.url, query_string={"edit": edit}).text
        rows = text[text.index("budget-table budget-help") :].split("<tr>")
        examples = {
            row.split("<th>")[1].split("<")[0]: re.findall(r"<dt>(.*?)</dt>", row)
            for row in rows
            if "<td>" in row
        }
        assert [name.lower() for name in examples] == ["tier", *COLUMNS]
        found = {
            name: [code for item in items for code in re.findall("<code>(.*?)<", item)]
            for name, items in examples.items()
        }
        assert ("none" in found["Target"]) == (edit != "new")
        for budget in found["Budget"]:
            if budget != "end":
                parse_budget(budget)
        for target in found["Target"]:
            parse_target(target, 2026)
        assert sorted(found["Type"]) == sorted(LINE_TYPES)


def test_editor_type_choices(tmp_path: Path) -> None:
    text = "Line | Budget | Accounts | Type\nTrips | 5 | Expenses:Fun | Savings"
    page = Page(tmp_path, START + table(text))
    for edit in ("new", page.table_ids[0]):
        response = page.client.get(page.url, query_string={"edit": edit}).text
        choices = response[response.index('<select name="type"') :].split("</select>")[
            0
        ]
        found = re.findall(r'<option value="(\w*)"', choices)
        assert sorted(found) == sorted(["", *LINE_TYPES])
        assert page.open(edit)["rows"][0]["type"] == "savings"


def links(page: Page, edit: str, on: str) -> list[tuple[str, str]]:
    """The labels and addresses of the links to the previous and next ones."""
    text = page.client.get(page.url, query_string={"edit": edit, "from": on}).text
    found = re.findall(r'<a class="budget-leave".*?href="(.*?)">(.*?)</a>', text)
    return [(label, html.unescape(address)) for address, label in found]


def test_editor_steps_through_changes(tmp_path: Path) -> None:
    text = START + table("Rent | 1000 | Expenses:Rent")
    text += table("Rent | 900", "once: TRUE", on="2026-03-10")
    text += line("Rent", "amount: 1100", on="2026-05-20")
    page = Page(tmp_path, text + table("Rent | 1200", on="2030-01-01"))

    def labels(edit: str, on: str) -> list[str]:
        return [label for label, _ in links(page, edit, on)]

    assert labels("new", "2026-01-15") == ["2026-05 &rarr;"]
    assert labels("new", "2026-04-01") == ["&larr; 2026-01", "2026-05 &rarr;"]
    assert labels("new", "2026-05-31") == ["&larr; 2026-01", "2030-01 &rarr;"]
    assert labels("new", "2031-01-01") == ["&larr; 2030-01"]
    assert labels("once", "2026-04-01") == ["&larr; 2026-03", "2026-05 &rarr;"]
    # the links work
    [_, (_, address)] = links(page, "new", "2026-04-01")
    assert "Edit the Budget: From 2026-05 on" in page.client.get(address).text

    # tables, from the last to the first
    newest, middle, oldest = page.table_ids
    assert labels(newest, "2026-01-01") == ["&larr; 2026-03-10 (one period)"]
    assert labels(middle, "2026-01-01") == ["&larr; 2026-01-01", "2030-01-01 &rarr;"]
    [(label, address)] = links(page, oldest, "2026-01-01")
    assert label == "2026-03-10 (one period) &rarr;"
    assert "The table of 2026-03-10" in page.client.get(address).text


def test_editor_for_one_period(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table(FULL.replace("USD", "CAD")))
    data = page.open("once")
    data["rows"][0]["budget"] = "0"
    assert page.save(data) == (200, "")
    assert page.path.read_text(encoding="utf-8").endswith('"\n  once: TRUE\n')
    assert page.open("once")["rows"][0]["budget"] == "0"
    assert page.open("new")["rows"][0]["budget"] == "1000"
    # taking a line out has to be for good
    data = page.open("once")
    del data["rows"][0]
    status, error = page.save(data)
    assert (status, "budget 0 instead" in error) == (400, True)


def test_editor_changes_come_after_others_in_the_period(tmp_path: Path) -> None:
    later = MONTH.replace(day=15)
    text = START + table("Rent | 1000 | Expenses:Rent")
    text += table("Rent | 1200", on=str(later))
    page = Page(tmp_path, text)
    data = page.open("new")
    data["rows"][0]["budget"] = "1300"
    assert page.save(data) == (200, "")
    assert page.open("new")["rows"][0]["budget"] == "1300"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_editor_changes_a_table(tmp_path: Path, newline: str) -> None:
    """The rest of the file stays as it is, down to the kind of new lines."""
    text = (
        START
        + "; before\n"
        + table(FULL.replace("USD", "CAD"), 'comment: "x"')
        + "; after\n"
    )
    page = Page(tmp_path, text.replace("\n", newline))
    [key] = page.table_ids
    data = page.open(key)
    del data["rows"][0]
    data["rows"][0]["budget"] = "75"
    data["rows"].reverse()
    assert page.save(data) == (200, "")
    raw = page.path.read_bytes().decode()
    after = raw.replace("\r\n", "\n")
    assert (raw.count("\r\n") > 0) == (newline == "\r\n")
    assert after.startswith(START + "; before\n2026-01-01 custom")
    assert after.endswith('"\n  comment: "x"\n; after\n')
    assert "Rent" not in after
    assert "  ; a comment\n  Bills | 75" in after
    # upside down, but still in their tiers
    names = [row["line"] for row in page.open(page.table_ids[0])["rows"]]
    assert names == ["Bills", "Trip", "Car", "Fun", "Spare", "Car"]


def test_editor_refuses_mistakes(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"))
    before = page.path.read_bytes()
    for change, message in [
        ({"budget": "lots"}, "can't read the budget 'lots'"),
        ({"accounts": "Expenses:Nope"}, "no account matches"),
        ({"tier": "x"}, "whole number"),
        ({"budget": "5 | 6"}, "can't have '|'"),
        ({"line": "House"}, "can't be renamed"),
        ({"line": ""}, "no line's name"),
        ({"index": 7}, "has changed since"),
        ({}, "Nothing has changed"),
    ]:
        data = page.open("new")
        data["rows"][0] |= change
        status, error = page.save(data)
        assert (status, message in error) == (400, True), error
    for rows in (None, "x", [1]):
        assert page.save({**page.open("new"), "rows": rows})[0] == 400
    assert page.path.read_bytes() == before


def test_editor_refuses_to_write_over_newer_changes(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"))
    [key] = page.table_ids
    opened = [page.open("new"), page.open(key)]
    text = page.path.read_text(encoding="utf-8").replace("1000", "1234")
    page.path.write_text(text, encoding="utf-8")
    for data in opened:
        data["rows"][0]["budget"] = "5"
        status, error = page.save(data)
        assert (status, "has changed since" in error) == (400, True)
    assert page.path.read_text(encoding="utf-8") == text


def test_editor_is_only_for_its_own_page(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"))
    before = page.path.read_bytes()
    data = page.open("new")
    data["rows"][0]["budget"] = "5"
    assert page.save(data, Origin="https://example.com")[0] == 403
    assert page.save(data, **{"Sec-Fetch-Site": "cross-site"})[0] == 403
    form = page.client.post(f"{page.url}save", data="{}", content_type="text/plain")
    assert form.status_code == 403
    assert page.client.get(f"{page.url}save").status_code == 404
    assert page.path.read_bytes() == before
    own = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}
    assert page.save(data, **own)[0] == 200


def test_editor_when_fava_is_read_only(tmp_path: Path) -> None:
    page = Page(tmp_path, START + table("Rent | 1000 | Expenses:Rent"), read_only=True)
    before = page.path.read_bytes()
    data = page.open("new")
    data["rows"][0]["budget"] = "5"
    assert page.save(data)[0] == 401
    assert page.path.read_bytes() == before


def test_editor_with_an_empty_or_other_budget(tmp_path: Path) -> None:
    other = f'{MONTH} custom "advanced-budget" "start"\n  budget: "Other"\n'
    page = Page(tmp_path, START + other)
    data = page.open("new")
    assert data["rows"] == []
    response = page.client.get(
        page.url, query_string={"budget": "Other", "edit": "new"}
    )
    version = re.search(r'data-version="(\w+)"', response.text)[1]
    data |= {"budget": "Other", "version": version}
    data["rows"] = [{"line": "Rent", "budget": "5", "accounts": "Expenses:Rent"}]
    assert page.save(data) == (200, "")
    assert page.path.read_text(encoding="utf-8").endswith('"\n  budget: "Other"\n')
