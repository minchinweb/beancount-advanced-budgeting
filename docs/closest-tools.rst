The Closest Tools, Reviewed
===========================

A closer look at beancount-envelope-budget_, and at the budgeting built into Fava
and Beancount. ``prior-art.rst`` covers the wider field. Written on 2026-12-25.

In Short
--------

- **Beancount has no budgeting.** It has a place to write budgets (the ``custom``
  directive), and nothing that acts on them.
- **Fava compares spending with a goal**, by account. It's good at that, but knows
  nothing of income, priorities or balances.
- **beancount-envelope-budget assigns the cash you have.** It is careful and well
  tested, but only two months old. It does what this project can't: show that the
  money for each fund exists.
- **None of them spreads a varying income through tiers by itself**, so there is
  still a reason for this project.
- **What it changed here:** target funds no longer save twice for what they have
  already paid, and there is a check against real accounts. See
  `What This Means for Us`_.

================================  =========  ==============  ===================  ============
Question                          Beancount  Fava's budgets  envelope-budget      This project
================================  =========  ==============  ===================  ============
What is budgeted?                 --         accounts        envelopes of cash    lines in tiers
Uses your income?                 --         no              yes, once assigned   yes, by itself
Who assigns the money?            --         nobody          you, or a command    worked out
When money is short?              --         --              priority order       tier order, then in order or in proportion
Unspent money carries over?       --         no              always               funds do; the rest is a setting
Saving for a date?                --         no              yes                  yes
Yearly bills?                     --         daily share     monthly, to a limit  yes
Percentage of income?             --         no              no                   yes
Checked against real cash?        --         no              yes                  for lines with an ``asset``
Periods                           --         day to year     month                week, month, year
More than one currency?           --         yes             no                   one for each budget
Changes your ledger?              --         no              yes, if allowed      no
================================  =========  ==============  ===================  ============

Beancount
---------

Tested with version 3.2.3.

**What there is:** ``custom "budget" Expenses:Food "monthly" 100 CAD`` is valid
Beancount, and so is any other list of values. Beancount stores it and does nothing
else: a budget for an account that doesn't exist, every "whatever", loads without
an error. The ``custom`` directive was added so that Fava and others could try out
budgeting (`TODO`_, "Budgets & Temporal Constraints").

**What was planned:** three ideas, none of them built.

- Balance checks with ``<`` and ``>``, so that a budget is a limit that can fail
  (`Beancount v3 goals`_)
- Goals over a range of dates (`TODO`_)
- Envelopes as sub-accounts of a real account, filled by transfers (`TODO`_)

**Forecasting** was an example plugin that repeated a transaction. It isn't in
version 3; it has moved to `beanlabs`_.

**What it means for a plugin like ours:**

- **Padding is added after plugins run.** In a test, a plugin saw one transaction,
  and the finished ledger had two. Our Fava page reads the finished ledger, so it
  counts padded spending correctly. Our plugin doesn't see padding, so it could miss
  an error that only a padded entry causes. (beancount-envelope-budget works out the
  padding for itself.)
- **Queries can't see custom directives.** ``bean-query`` has no table for them, so
  neither our budgets nor anyone else's can be queried.

Fava's Budgets
--------------

Tested with version 1.31, on small ledgers made for the purpose.

How They Work
~~~~~~~~~~~~~

.. code-block:: beancount

   2026-01-01 custom "budget" Expenses:Food "monthly" 600 CAD

The amount applies to that account and currency until a later directive replaces it.
Periods can be ``daily``, ``weekly``, ``monthly``, ``quarterly`` or ``yearly``.

Fava divides the amount by the days in its period, then adds up the days shown.
That one rule explains everything it does:

=============================================  ==============================
Budget                                         Result
=============================================  ==============================
600 a month, looking at January 1 to 10        193.55
100 a month, started February 15               50.00 for February
100 a month, raised to 200 on March 16         151.61 for March
1200 a year                                    101.92 for January, 92.05 for February
70 a week                                      300.00 for April
=============================================  ==============================

It is shown in two places only:

- as a bar behind the *Income* and *Expenses* bar charts, on the income statement
  and account pages
- as a difference beside each number in an account's *Changes* and *Balances*
  tables

People often look for it in the income statement's table, where it isn't (issues
`#1961 <https://github.com/beancount/fava/issues/1961>`_ and
`#2140 <https://github.com/beancount/fava/issues/2140>`_). Changes to add it there
(`#2471 <https://github.com/beancount/fava/pull/2471>`_), and to the *Net Profit*
chart (`#2478 <https://github.com/beancount/fava/pull/2478>`_), were open at the time
of writing.

Strengths
~~~~~~~~~

- Nothing to install, and one line for each budget
- Works for any range of dates, and any mix of periods
- A parent account shows its own budget plus those of its sub-accounts.
- Handles several currencies, each on its own
- Income can have a budget too, as a negative amount.
- *Balances* adds up both budget and spending over the dates shown. That is a simple
  carry-over, though it starts again wherever the dates start.

Weaknesses
~~~~~~~~~~

- **No link to income.** You can budget more than you earn, and nothing says so
  (`#1765 <https://github.com/beancount/fava/issues/1765>`_).
- **No priorities, funds or real carry-over.** A yearly bill is under budget for
  eleven months, and far over in the twelfth.
- **Even spreading suits groceries and not rent.** Part way through a month, rent
  paid on the 1st looks overspent, if the dates shown stop at today.
- **Mistakes are silent.** A budget for the misspelt ``Expenses:Fnu`` gave no error,
  and its 1000 a month was added to the total for ``Expenses``. (A bad period or a
  missing currency does give an error.)
- One budget for each account and currency, so a monthly and a yearly amount can't be
  combined (`#1285 <https://github.com/beancount/fava/pull/1285>`_, declined)
- No groups of accounts other than the account tree, no notes, and no change for one
  month without a second directive to change it back
- To stop a budget, set it to 0. That isn't in the help page, which also says that the
  *Net Profit* chart shows budgets. In our test, it didn't.

Fava's maintainer has said that they don't use budgets much, that improvements are
welcome (`#2140 <https://github.com/beancount/fava/issues/2140>`_), and that more
complicated ideas belong in plugins
(`#1285 <https://github.com/beancount/fava/pull/1285>`_).

**When to use it:** you want limits by account, and your income is steady. It also
works beside this project, as the two use different directives.

beancount-envelope-budget
-------------------------

Read at commit `56df9a7`_ (2026-12-15), and not run.

How It Works
~~~~~~~~~~~~

.. code-block:: beancount

   2026-01-01 open Assets:Checking
     on-budget: TRUE
   2026-01-01 open Expenses:Groceries
     envelope: "Groceries"

   2026-01-01 custom "envelope" "start"
   2026-01-01 custom "envelope" "open" "Groceries"
     monthly: 550.00
     priority: 1
   2026-01-31 custom "envelope" "allocate" "Groceries" 550.00 USD

1. You mark the accounts that hold spendable cash. Credit cards count too, as
   negative cash. At ``start``, all of it is in the **pool**.
2. Income goes into the pool. ``allocate`` moves money from there to an envelope.
3. Spending comes out of the envelope named on the account, the transaction or the
   posting. Transactions that don't touch cash are ignored.
4. Every balance carries over from month to month, even below zero.

**Plans** only suggest. There are three kinds:

==============================  ============================================
Plan                            Met when
==============================  ============================================
``monthly``                     this month's allocations reach the amount. Money
                                carried over doesn't count.
``monthly`` with ``up-to``      the balance reaches the limit, or this month's
                                amount has been added
``goal`` with ``by``            all contributions so far keep up with a straight
                                line to the goal. Spending doesn't count against
                                it.
==============================  ============================================

``fund month`` turns plans into ``allocate`` directives. It takes envelopes by
``priority``, then those with none, then in the order written, and gives each what
it needs until the pool is empty. The last gets part, and the rest are listed as
unfunded.

Strengths
~~~~~~~~~

- **The cash is real.** The pool and the envelopes always add up to your accounts. If
  you assign more than you have, the pool ends the month below zero, and you get a
  warning (``W001``).
- **Every figure can be explained.** ``explain`` shows the sums behind a plan, and
  the page links each figure to its directive.
- **History stays put.** An allocation is a record of what you decided. Changing a
  plan today doesn't change last year. In our case, it doesn't either, if you date
  the change; but correcting an old transaction here does change every later tier.
- **Good details:** averages of past months (``avg3``), notes on envelopes, splitting
  a transaction between envelopes, refunds, and an error for closing an envelope that
  has money in it
- **Useful pages:** a history of each envelope, an editor for plans that shows income
  less plans, and an overview with savings rate, months where spending beat income,
  and *runway* (how long the pool would last)
- **Care:** the calculation is separate from the display, about 550 tests, good
  documentation, and writing is off until you turn it on.

Weaknesses
~~~~~~~~~~

*For this project's goals:*

- **You have to run it.** A paycheque does nothing until you allocate it. With an
  income that arrives in pieces, that means funding several times a month.
- **Overspending doesn't re-plan anything.** The envelope goes below zero, and you
  choose where the money comes from.
- **No percentages**, so "10% of whatever comes in" is worked out by hand.
- **Shortfalls go in order only**, never in proportion.
- **Months only.** No weekly or annual budgets.
- **No repeating yearly bill.** You need a monthly amount with a limit, or a new goal
  each year.
- **No change for one month.** Change the plan, then change it back.

*In general:*

- **One currency.** A transaction with an amount that can't be converted by its own
  cost or price is reported, and left out completely. Investments can't back an
  envelope (issues
  `#74 <https://github.com/slimslickner/beancount-envelope-budget/issues/74>`_ and
  `#104 <https://github.com/slimslickner/beancount-envelope-budget/issues/104>`_).
- **Accounts don't pass on their settings.** Every account needs its own
  ``envelope`` or ``on-budget``, sub-accounts included.
- **Many directives**: one for each envelope each month. ``consolidate`` merges them.
- **The balance check is weaker than it sounds.** Both sides come from the same
  transactions, so they agree unless a transaction doesn't balance. It catches errors
  in the ledger or the program, and not a wrong budget. ``W001`` is the one that tells
  you something.
- **Fava leaves out what it couldn't fund** (`#40
  <https://github.com/slimslickner/beancount-envelope-budget/issues/40>`_); the
  command line does say.
- **It is new.** One author, one release, not on PyPI, and marked pre-alpha. Several
  directives were renamed in October, and speed on large ledgers hasn't been measured
  (`#88 <https://github.com/slimslickner/beancount-envelope-budget/issues/88>`_).
- **It is big**: about 15,000 lines, a third of them for reports.

**When to use it:** you want to know what each dollar in the bank is for, you don't
mind funding by hand, and you budget by month in one currency.

What This Means for Us
----------------------

Keep going, and keep the two approaches apart. Theirs answers *"what is this money
for?"*, and ours *"how should this income be spread?"*. Adding allocations here would
give up the main advantage, which is that there is nothing to keep up to date.

**1. Fix target funds that pay out early.** *(Done.)*
   A target was met by its *balance*, so paying a deposit from the fund made it save
   that money again. In a test with 1200 due in December, and a 150 deposit paid in
   March, it saved 1350 in total. Now what's been spent counts as saved, and it stops at
   1200. Annual lines still refill each year.

**2. Add a check against real cash.** *(Done, in our own way.)*
   Each line can name the account that should hold its money (``asset``), and several
   can share one. The page says if an account holds less than its lines have set aside.
   Theirs compares all cash with all envelopes, so it can't say *where* money is
   missing; ours can't see lines without an ``asset``.

**3. Borrow some smaller features.**
   In this order: averages of past periods, headings with subtotals, an error for ending
   a fund with money in it, then runway and savings rate.

**4. Keep doing these differently.**
   - *Catching up.* If a month is missed, their goal asks for all of the missing amount
     next month. Ours spreads it over the time left (100.00 became 111.11 a month in a
     test), which suits an unsteady income better.
   - *Account names.* Fava accepts a misspelt account without a word. Ours reports a
     line whose accounts don't exist (tested).
   - *Writing to the ledger.* Leave it out. There would be nothing to write, and it
     makes an open Fava page something to protect.

**5. Perhaps: feed Fava's charts.**
   A plugin can add directives, so ours could turn simple lines into Fava budgets, and
   they would appear in its own charts. Fava's maintainer suggested this approach for
   another feature. It only suits lines with one account.

How This Was Done
-----------------

- **Beancount and Fava** were run, with small ledgers, and their code was read. The
  figures above are from those runs.
- **beancount-envelope-budget** was only read: its documentation, calculation, funding
  rules, plugin, the writing parts of its Fava page, and open issues. Its report and
  command-line code was read in part. Nothing here says how well it runs.
- **This project's** target funds and padding were tested in the same way.

.. _beancount-envelope-budget: https://github.com/slimslickner/beancount-envelope-budget
.. _56df9a7: https://github.com/slimslickner/beancount-envelope-budget/commit/56df9a75acba4527714a976a74906f1976bafb57
.. _TODO: https://github.com/beancount/beancount/blob/master/TODO
.. _Beancount v3 goals: https://beancount.github.io/docs/beancount_v3/
.. _beanlabs: https://github.com/beancount/beanlabs/blob/master/beanlabs/plugins/forecast.py
