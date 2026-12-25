Prior Art
=========

A review of the other ways to budget with plain text accounting: what they do,
where they fall short of this project's goals, what they do better, and what is
worth borrowing. Written on 2026-12-25 from each project's documentation, and
from the source code where noted. None of the tools were run, except for Fava and
Beancount.

``closest-tools.rst`` reviews beancount-envelope-budget and the budgeting in Fava and
Beancount in more depth.

In Short
--------

- **Nothing found does all of it.** No other tool spreads each period's income
  down through tiers by itself *and* corrects each tier for what was really spent
  before funding the next.
- **Two come close.** beancount-envelope-budget_ (Beancount) funds envelopes in
  priority order, and has savings goals and dated plans. `Actual Budget`_ (not
  plain text) has priorities, percentages, yearly bills and weighted sharing.
- **The main difference is one of approach.** Those two are *envelope* budgets:
  they track real cash, and you record each allocation. This one works out the
  allocations again from your ledger every time, so there is nothing to record.
  It checks that the money is there only for lines that name an ``asset``.
- **Most worth borrowing:** amounts based on average spending, and headings with
  subtotals. (A check of balances against real cash has since been added.) See
  `What to Borrow`_.

If you want strict envelope budgeting of the cash you have, look at
beancount-envelope-budget before this project.

What We're Looking For
----------------------

From the Readme:

1. **Tiers**, funded one after another from an income that varies
2. Lines that are an **amount, a percentage**, or both
3. A **true-up**: over- or underspending changes what reaches the next tier
4. **Annual accounts**, with a suggested contribution
5. **Target funds** with a date, and open-ended **savings**
6. **Paper** changes to a balance
7. Changes from a date on, or for **one month**, with **comments**
8. **Weekly and annual** budgets as well as monthly ones
9. **Fava** worktables and graphs

Comparison
----------

"Part" is explained in each tool's section.

===========================  =====  ====  =======  ======  ======  =====  =======  =======  ====
Tool                         Tiers  %     True-up  Annual  Target  Paper  Changes  Cadence  Fava
===========================  =====  ====  =======  ======  ======  =====  =======  =======  ====
**This project**             yes    yes   yes      yes     yes     yes    yes      yes      yes
beancount-envelope-budget    part   no    part     no      yes     yes    part     no       yes
fava-envelope                no     no    part     no      no      yes    no       no       yes
fava-envelope-airmail        no     no    part     no      no      yes    part     no       yes
refried                      no     no    part     no      no      yes    no       no       yes
Fava's own budgets           no     no    no       part    no      no     part     yes      yes
fava_budget_freedom          no     no    no       part    no      no     part     yes      yes
fava-budget                  no     no    no       part    no      no     part     part     yes
budget_report                no     no    no       part    no      no     no       yes      no
beancount-budget-tool        no     no    no       no      part    no     part     part     no
Ledger                       no     part  no       part    no      yes    part     yes      no
hledger                      no     part  no       part    no      yes    part     yes      no
Actual Budget                yes    yes   part     yes     yes     yes    part     part     no
===========================  =====  ====  =======  ======  ======  =====  =======  =======  ====

In an envelope budget, the true-up is only ever "part": overspending leaves less
to assign, but you decide what gives way. Nothing is re-planned for you.

Beancount
---------

beancount-envelope-budget
~~~~~~~~~~~~~~~~~~~~~~~~~

https://github.com/slimslickner/beancount-envelope-budget (Apache-2.0; started
October 2026, v0.1.0, and very active. It wasn't on PyPI under that name.)

The closest match, and only two months old. Envelopes are declared with
``custom "envelope" "open"``, and hold real cash moved with ``"allocate"``. It is
a plugin, a command line and a Fava report, and is much larger than this project
(about 15,000 lines).

*Falls short:*

- Money moves only when an ``allocate`` directive is written. ``fund month``
  writes them for you, in ``priority`` order, but you run it each month, and again
  when more income arrives or plans change.
- No percentage of income
- Goals are for one date. A yearly bill has to be set up as a monthly amount with
  an ``up-to`` limit, or a new goal each year.
- ``plan`` changes an envelope from a date on; there is no change for one month.
- Months only
- A shortfall is always filled in order, never shared (``_plan_topup`` in
  ``cli.py``).

*Does better:*

- **The cash is real**: unassigned money plus all envelopes equals the cash in your
  accounts, and a warning says so if you assign more than you have.
- ``monthly: "avg3"`` budgets the average of the last three months.
- ``up-to`` stops filling an envelope at a balance.
- ``parent`` groups envelopes under a heading with a subtotal.
- ``explain`` shows how each figure was reached.
- The Fava page can write directives, and has an overview with savings rate and
  runway.
- Closing an envelope that still has a balance is an error.
- ``pin`` records past choices, so that reorganizing accounts doesn't change
  history.

fava-envelope and its forks
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- https://github.com/polarmutex/fava-envelope (MIT; the best known, with about 145
  stars; last release July 2024)
- https://github.com/stenius/fava-envelope-airmail (MIT; the most active fork
  found, released February 2026)

A YNAB-like table of *budgeted*, *activity* and *available* for each month, with
``custom "envelope" "allocate"`` for every envelope, every month.

*Falls short:* there are no plans, only allocations, so nothing is suggested,
ordered or repeated. (The fork can repeat an allocation with ``repeat-until``.)
The original handles one currency, and skips other currencies that have no price
in the transaction, without saying so.

*Does better:*

- By default an overspent envelope starts the next month at zero, and the
  overspending comes off the next month's money. This is a middle way between our
  two settings of ``carry``.
- Budgeting for months ahead
- The fork's ``allocate fill`` covers whatever is overspent, and its statistics
  show how often each envelope is kept to.

refried
~~~~~~~

https://github.com/scauligi/refried (GPL-3.0; last changed November 2024, tested
with Fava 1.26)

Also like YNAB, but allocations are real transactions between income and expense
accounts, tagged ``#rebudget`` by a plugin.

*Falls short:* as fava-envelope, and it puts budgeting into your real accounts, so
every other report needs a filter to leave it out.

*Does better:* standard queries see the budget, as it's made of transactions. It
can also show the order and names of accounts from metadata on ``open``.

Fava's own budgets
~~~~~~~~~~~~~~~~~~

``fava/core/budgets.py`` in https://github.com/beancount/fava (MIT)

``custom "budget" Expenses:Books "monthly" 20.00 EUR`` sets an amount for an
account from a date on. Fava shows it beside the actual spending in its reports
and charts.

*Falls short:* these are goals only. Income, balances and priorities play no part.
A yearly budget is spread evenly by day, so it doesn't track saving for a bill. A
budget for a misspelt account is accepted, and counted in its parent's total.

*Does better:* nothing to install; it works in any date range, by adding up a
daily share; and budgets of sub-accounts add up into their parents.

Because Fava reports an error for any ``"budget"`` directive it can't read, this
project uses ``"advanced-budget"``.

fava-budget and fava_budget_freedom
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- https://github.com/lildude/fava-budget (MIT; 2026)
- https://github.com/Leon2xiaowu/fava_budget_freedom (no licence given; 2026)

Both add a better page for budgets like Fava's own.

*Fall short:* again, goals only. ``fava_budget_freedom`` can roll over monthly
budgets, but from the start of the calendar year only.

*Do better:*

- ``fava-budget`` marks where spending *should* be by today, projects the total for
  the month, and suggests budgets for unbudgeted accounts from recent months.
- ``fava-budget`` reconciles budgeted, unbudgeted and excluded spending to the
  total.
- ``fava_budget_freedom`` handles costs spread over months by
  ``beancount_periodic``.

Others
~~~~~~

`budget_report <https://github.com/sulemankm/budget_report>`_ (GPL-3.0, 2023)
   A command-line table of budget and spending. Goals only.

`beancount-budget-tool <https://github.com/TinySnow/beancount-budget-tool>`_ (MIT, 2026, in Chinese)
   Reads the ledger, and keeps its plans in YAML. It has spending limits with
   carry-over, planned savings, periods that follow *paydays*, and warnings that
   say which fund could cover an overspent one.

`beancount-budget-review <https://github.com/dthigpen/beancount-budget-review>`_ (MIT, 2026)
   Lists transactions by envelope, for one period described in a JSON file.

`minibudget <https://github.com/fdavies93/minibudget>`_ (AGPL-3.0, 2024)
   A plain text format for a budget alone. It doesn't read a ledger.

Ledger
------

https://ledger-cli.org/doc/ledger3.html, "Budgeting and Forecasting" and
"Automated Transactions"

**Goals:** periodic transactions (``~ Monthly``) hold the amounts, and
``--budget``, ``--add-budget`` and ``--unbudgeted`` compare spending with them.

**Envelopes:** automated transactions (``= /^Income/``) can add virtual postings to
``Budget:`` accounts, by amount or as a share of the income. Many people have
written up their own versions; see https://plaintextaccounting.org/Budgeting.

*Falls short:* each rule sees only one posting. It can't know what is left after
earlier rules, whether a fund is full, or what was spent, so tiers, targets and
the true-up are out of reach without a script around it. Changing an amount means
ending one rule and starting another.

*Does better:* the same rules forecast the future (``--forecast``), such as when an
account will run out. Envelopes are ordinary balances that every report can show.

hledger
-------

https://hledger.org/budgeting.html and https://hledger.org/hledger.html, "Budget
report"

Much the same two methods, and the clearest explanation of the difference between
them. ``balance --budget`` shows actual, goal and percentage for each period, and
``--cumulative`` carries both forward. Auto postings (``= ^income``) with a
multiplier (``*0.1``) can fill envelopes.

*Falls short:* as Ledger. Its manual calls envelope budgeting "quite a bit more
work", as allocations are your own journal entries.
`hledger-envelope-budget <https://github.com/zombor/hledger-envelope-budget>`_
(CC0) is a good guide to doing it by hand.

*Does better:*

- Amounts without a goal of their own count towards the nearest parent with one,
  and the rest is gathered in ``<unbudgeted>``.
- Several budgets in one journal, chosen by description (``--budget=DESCPAT``)
- Forecasting, from the same rules
- The guide sets aside money for a credit card bill when you buy, not when you pay.

.. _Actual Budget:

Actual Budget
-------------

https://actualbudget.org/docs/experimental/goal-templates (MIT)

Not plain text accounting: it's an app with its own database. It's here because
its budget templates are the closest to these goals of anything found. (They are
experimental, and moving from text notes to forms.)

- **Priorities**: each level is funded from what the earlier ones left.
- **Percentages** of all income, one income, *last month's* income, or the money
  reaching that priority. The last is the same as our ``percent``: its source takes
  the amount at the start of the level (``availStart`` in ``goal-template.ts``).
- **"By" a date**, repeating every so many months or years, with "spend from" for
  costs that begin before the date, such as Christmas
- **"Up to"** a limit; **averages** of past months, adjusted up or down; and copies
  of the same month last year
- **Remainders** by weight: what's left is split in the ratio of the weights, and
  what doesn't fit in a full category is split again among the others.

*Falls short:* your data has to be there and not in Beancount. Templates run when
you press the button, and later spending doesn't change what they gave. Within a
priority, categories are filled in database order, and only remainders are shared.

What to Borrow
--------------

None of this is built yet, except where noted. The order is a suggestion.

1. **Check funds against real cash** (from beancount-envelope-budget). *Built since:*
   a line's ``asset`` names the account that should hold its money, and the page says
   if there isn't enough in it.
2. **Average spending as an amount**, such as ``amount: "avg3"``
   (beancount-envelope-budget, Actual). It suits groceries and power bills. Use
   finished periods only, as both of them do, so the amount doesn't move during the
   month.
3. **Headings with a subtotal** for several lines (``parent`` in
   beancount-envelope-budget). Display only, with no effect on funding.
4. **A limit on a balance** (``up-to``, in both). Target funds stop if they
   take what's suggested; it would let other lines stop too.
5. **Bills that aren't yearly** (Actual's "repeat every 6 months" or "2 years").
   ``yearly_cycle`` in ``periods.py`` would need a length.
6. **Last month's income** (Actual's "previous"). Planning from money you already
   have suits an unsteady income well.
7. **An error for ending a fund that has money in it** (beancount-envelope-budget).
   At present, the balance just disappears from the page.
8. **Pace**: a mark for today on each spending bar (``fava-budget``). It hides its
   projection for the first three days, when it would mean little.
9. **Forecast** the next few periods from an expected income (Ledger, hledger). The
   page's *Try another income* already does this for the current one.
10. **Weights** for sharing (Actual). ``funding: "proportional"`` shares by the size
    of each plan; weights would let you favour some lines.

*Already built after this review began:* sharing a short tier in proportion. No
plain text tool was found that does this. Actual gives the last category whatever
rounding leaves over; ours shares out the running total instead, so the cents
always add up.

*Not worth copying:*

- Writing allocations to the ledger. Having nothing to keep up to date is the point
  of working them out.
- Budgeting with real transactions (``refried``), which gets into every other
  report
- Rules that see one posting at a time (Ledger and hledger), which can't do tiers

Licences
--------

This project is MIT, and no code was copied from any of these. Should that change:

- **MIT** (Fava, fava-envelope and its fork, fava-budget, beancount-budget-tool,
  beancount-budget-review, Actual): code can be used if its copyright notice is
  kept.
- **Apache-2.0** (beancount-envelope-budget): the same, and changes must be marked.
- **GPL and AGPL** (refried, budget_report, minibudget, hledger) and **no licence**
  (fava_budget_freedom): take ideas only.

How This Was Done
-----------------

Searches of GitHub and the web; the lists at
https://plaintextaccounting.org/Budgeting and
https://beancount.github.io/docs/external_contributions/; then each project's
documentation. The source was read for Fava's budgets and for parts of
beancount-envelope-budget, fava-envelope, fava-budget, fava_budget_freedom and
Actual. Private or unpublished tools, and those without "budget" or "envelope" in
their description, may have been missed.
