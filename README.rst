Advanced Budgeting for Beancount
================================

Allow for complex budgeting in ``beancount``.

The assumptions are that income is unstable (e.g. self-employed, variable
hours, seasonal work, commission sales, etc) but that the budget should rework
itself each month based on available income; the budget is divided into
"tiers". The first tier is living minimums (sometimes called your "monthly
nut"), and then tiers beyond that are a combination of items that are
completely "funded" before moving to the next items. Each budget line can be
either a fixed amount or a percentage, of the amount flowing into the top of that tier
or of all your income (or a combination of these).

The budgeting provides for a "true-up" before moving on to another tier: i.e.
if you spend more (or less) on your Tier 1 accounts than the budget, the
amounts flowing down to further tiers are adjusted accordingly.

Also provided for are "annual accounts", or savings buckets designed to track
attributed funds against irregular expenses. Configured as an "annual account"
(e.g. for house insurance or Christmas gifts), the budgeting tool will suggest
a monthly contribution to keep the account balancing at zero over the year.
Configured as a "target fund" (e.g. a vacation fund or car replacement fund),
it will provide a suggested contribution amount to hit the target in time (and then
stop), or take the contributions you choose. Configured as "long term
savings", it will accept contributions without a target.

Budgeting also provides for "paper" transactions to add, reduce, or clear
(reset) an account balance.

Budget amounts can be adjusted each month (without requiring writing out the
whole budget each time). Comments pertaining to the budget can be added to each
month.

Budgets generally assume a monthly cadence, but weekly and annual budgets can
also be set up.

Included is a fava extension to provide worktables and pretty graphs.

Setting Up
----------

.. code-block:: sh

   pip install "minchin.beancount.advanced_budgeting[fava]"

or, from a copy of this repository, ``pip install ".[fava]"``.

Add this to your main ledger file:

.. code-block:: beancount

   plugin "minchin.beancount.advanced_budgeting"
   include "budget.bean"

and put your budget in ``budget.bean``:

.. code-block:: beancount

   2026-01-01 custom "fava-extension" "minchin.beancount.advanced_budgeting.fava_ext"

   2026-01-01 custom "advanced-budget" "start"

   2026-01-01 custom "advanced-budget" "table" "
     Line | Budget   | Accounts

     # Tier 1
     Rent | 1400     | Expenses:Rent

     # Tier 2
     Fun  | 50 + 10% | Expenses:Fun, Expenses:Restaurants
   "

or write only the ``"start"``, and fill in the table on Fava's *Budget* page.

The plugin only reports mistakes in the budget; it never changes your entries.
The budget is on Fava's *Budget* page. There is a complete one to try in
``examples/example.beancount``.

(The directives are called ``"advanced-budget"`` because Fava already uses
``"budget"`` for its own, simpler, budgets.)

Tables
------

A table has a row for each line of the budget. Put the rows under a heading for their
tier. The columns can be in any order, and you can leave out those you don't need;
without the first row, they're the first five of these:

============  ================================================================
Column        What to write
============  ================================================================
``Line``      The line's name
``Budget``    ``1400``, ``10%`` (of what reaches the tier),
              ``10% of income``, ``50 + 10%``, ``rest`` (see
              `Whatever Is Left`_) or ``suggested``
``Accounts``  Where the money is spent, with commas between them
``Target``    ``9000``, ``9000 by 2027-06-01``, ``600/year`` or
              ``1140/year Jun 15``. Amounts can have a currency: ``1000 USD``
``Asset``     The account that should hold the money
``Type``      Only for what the other columns don't say. A line with a target is
              a target or annual fund, one with accounts is an expense, and any
              other is savings
``Order``     To fund it before or after its place in the table
``Comment``   A note to show with the period
============  ================================================================

`Lines`_ explains what these do. Rows that start with ``;`` are comments. A line that's
in two tiers of a table is paid for by both, and the first is its own (see `One Line,
Several Tiers`_).

To change the budget, write another table with only what changes. An empty cell leaves
things as they were; ``none`` takes away a target, an asset or accounts:

.. code-block:: beancount

   ; July and onwards
   2026-07-01 custom "advanced-budget" "table" "
     Line      | Budget | Comment
     Groceries | 625    | Prices are up
     Gym       | end
   "

   ; March only
   2026-03-01 custom "advanced-budget" "table" "
     Groceries | 750
   "
     once: TRUE

A row in another tier moves the line there. If the line already gets a share from that
tier, the row changes the share instead.

**To drop a line**, budget ``end``. From that period on, it's gone, along with a fund's
balance. That's not the same as ``0``, which keeps the line but gives it nothing: a fund
keeps its balance and its place, and anything spent on an expense line is over budget.

Editing in Fava
---------------

At the top of the *Budget* page, choose what to edit:

- *From a date on* shows the whole budget as it is in that period. Change what you like,
  and only the changes are written, as a new table. The date can be in the future.
- *For one period only* does the same, with ``once: TRUE``.
- *The table of* a date changes a table that you already have, and keeps its comments.

The links beside the title go to the table before or after this one or, if you're editing
the whole budget, to the closest periods that change it.

You can paste rows from a spreadsheet. In *Accounts* and *Asset*, type any part of an
account's name to find it: Enter or Tab takes the one that's picked, and the arrow keys
pick another. After a comma, it starts on the next account. New tables go at the end of the file with your
latest one. If there's a mistake, or the budget has changed since you opened the page,
it tells you and writes nothing. Lines written with ``"line"`` can be changed too, as the
new table comes after them. In ``--read-only`` mode, nothing can be saved.

Directives
----------

Tables are the quickest way to write a budget, but each row can also be a directive of
its own, and you can use both. Each is written ``DATE custom "advanced-budget"``, followed by:

==============================  ==============================================
Directive                       Meaning
==============================  ==============================================
``"start"``                     Begins the budget, and holds its settings
``"tier" 2``                    Says how a tier shares out its money, from this
                                period on
``"table" "..."``               Adds or changes many lines (see `Tables`_)
``"line" "Name"``               Adds a line, or changes it from this period on
``"share" "Name"``              Gives a line money from another tier too, from
                                this period on
``"adjust" "Name"``             Changes a line for this period only
``"end" "Name"``                Removes a line from this period on
``"add" "Name" 50.00 CAD``      Adds to a fund's balance, on paper
``"reduce" "Name" 50.00 CAD``   Takes from a fund's balance, on paper
``"transfer" "A" "B" 50 CAD``   Moves money from one fund to another (see
                                `Moving Money Between Funds`_)
``"clear" "Name"``              Sets a fund's balance to zero, on paper
``"carry-forward" 50.00 CAD``   Adds to this period's money, without counting as
                                income (see `Carrying Money Forward`_)
``"carry-forward" "Tier 2"``    Keeps what reaches that tier for the next period
``"note" "Text"``               Shows a comment with this period
==============================  ==============================================

Any of them can also have a ``comment: "..."``, which is shown with that period.
(For a ``"note"``, use ``line: "Name"`` to say which line it's about.)

To change a line, write only the settings that change:

.. code-block:: beancount

   ; March only
   2026-03-01 custom "advanced-budget" "adjust" "Groceries"
     amount: 750.00 CAD
     comment: "Hosting Easter"

   ; July and onwards
   2026-07-01 custom "advanced-budget" "line" "Groceries"
     amount: 625.00 CAD

A change applies to the whole period its date is in. To take a setting away,
leave its value out (``amount:``).

Lines
-----

=====================  =============  ================================================
Setting                Default        Meaning
=====================  =============  ================================================
``type``               ``"expense"``  ``"expense"``, ``"annual"``, ``"target"`` or
                                      ``"savings"``
``tier``               ``1``          Lower tiers are funded first
``order``              ``0``          Within a tier, lower numbers are funded first,
                                      and then in the order they're written
``amount``             none           A fixed amount each period
``percent``            none           A percentage of the money reaching the top of the
                                      tier, added to ``amount``
``percent-of-income``  none           A percentage of all the period's income, whatever
                                      reaches the tier. It's added to the others
``overflow``           ``FALSE``      ``TRUE`` gives it whatever is left in its tier,
                                      instead of an ``amount`` or ``percent`` (see
                                      `Whatever Is Left`_)
``accounts``           none           Where the money is spent. Separate them with
                                      commas; each includes everything beneath it, and
                                      ``*`` is a wildcard
``target``             none           ``"annual"``: what a year costs. ``"target"``:
                                      how much to save up. It can be in another
                                      currency (see `Other Currencies`_)
``due``                none           ``"annual"``: when the bill comes each year
                                      (otherwise, December 31). ``"target"``: when to
                                      reach the target
``asset``              none           The account that should hold the money (see
                                      `Where the Money Is Kept`_)
=====================  =============  ================================================

If an account fits two lines, the one that names it most closely gets it. To put
a transaction or a posting in a different line, give it ``budget-line``:

.. code-block:: beancount

   2026-08-09 * "Restaurant at the lake"
     budget-line: "Vacation"
     Expenses:Restaurants   85.00 CAD
     Assets:Chequing

**Expense** lines start fresh each period. The other types are funds, and keep
their balance:

- **Annual**: the suggested contribution is what the year still has to cost, less
  the balance, spread over the periods up to ``due``. For a single bill, set
  ``due`` in the month that you'll pay, and it refills for the next year after that.
  For spending spread through the year, such as gifts for birthdays and Christmas,
  leave ``due`` out: ``target`` is then the total for the calendar year, and it
  refills each January.
- **Target**: saves up for something. The suggestion is what's
  missing, spread over the periods up to ``due``, and zero once that has passed.
  Without ``due``, there's no suggestion. If you give it an ``amount``, ``percent`` or
  ``overflow`` instead, it takes that every period, even past its target; to stop it,
  budget 0 or ``suggested``. It fills up once: what you've spent from
  it counts as saved, so paying a deposit early doesn't make it save that money
  again. To save for the same thing later, add a line with a new name, or ``"end"``
  this one for at least one period.
- **Savings**: takes its ``amount``, ``percent`` or ``overflow``, without a limit.

Annual and target lines contribute the suggestion, unless you give an ``amount``,
``percent`` or ``overflow``. A target line with none of these and no ``due`` takes all it can
get, up to its target.

Contributions happen in the budget only; no transactions are made. If you list
an account that you transfer savings to, the transfers count as spending, and the
balance is what you still have to move.

Where the Money Is Kept
-----------------------

To check that the money you've set aside is really there, give lines an ``asset``.
Several can share an account, such as one savings account for all your goals:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "line" "Vacation"
     type: "target"
     target: 1500.00 CAD
     asset: "Assets:Savings"

   2026-01-01 custom "advanced-budget" "line" "New roof"
     type: "savings"
     amount: 100.00 CAD
     asset: "Assets:Savings"

The *Budget* page then compares what the account holds with what its lines have set
aside. If it's *short*, that is how much to move there; *spare* money isn't set aside
for anything. It shows this for the end of each period, or so far in the current one.

- An account includes everything beneath it. If ``Assets:Savings:Car`` is another
  line's ``asset``, that line's money counts towards ``Assets:Savings`` too.
- An expense line only needs its money until the end of the period.
- Lines from your other budgets count too, if they use the same account.
- Being short isn't reported as an error in your ledger, as it's normal until you've
  made the period's transfer.
- An ``asset`` can't also be one of the line's ``accounts``, where moving money in
  counts as spending it.

One Line, Several Tiers
-----------------------

A line belongs to one tier, but others can pay for it too. This puts away 200.00 in
tier 2, and then 20% of what reaches tier 3:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "line" "Car replacement"
     tier: 2
     type: "target"
     target: 20000.00 CAD
     amount: 200.00 CAD

   2026-01-01 custom "advanced-budget" "share" "Car replacement"
     tier: 3
     percent: 20

It's still one fund, with one balance and one target. A
``"share"`` takes a ``tier``, an ``amount``, a ``percent`` or a ``percent-of-income``
(or several of them) or ``overflow``, and an ``order``. Another one for the same tier replaces it, and ``percent: 0`` ends it.

- If a line contributes what's suggested, it stops at its target, whichever tier pays.
  An earlier tier's share counts towards the suggestion, and a later one is extra.
- Within a tier, shares and lines are funded in the order they're written. If a line
  before it takes everything (``percent: 100``), use ``overflow`` for that line
  instead.
- For an expense line, spending uses up each tier's money in turn. The last tier pays
  for anything more.

Other Currencies
----------------

A budget is kept in one currency. Income and spending in others are converted at the
rate on the transaction (``10.00 USD @ 1.40 CAD``), or else at the latest ``price`` up
to that day. ``amount`` has to be in the budget's currency, but a ``target`` doesn't:

.. code-block:: beancount

   2026-01-01 price USD 1.40 CAD

   2026-01-01 custom "advanced-budget" "line" "Trip to Boston"
     type: "target"
     target: 1000.00 USD
     due: 2026-09-01

Each period converts the target at its latest price, so what's suggested follows the
rate. The fund's balance stays in the budget's currency.

- If the rate goes up after the fund is full, it's suggested to add more. If it goes down, it
  keeps what it has.
- What you've already spent from it counts at the rate you paid.
- Without a price, it's reported, and the target counts as zero until there is one.

Whatever Is Left
----------------

``overflow: TRUE`` gives a line all the money that its tier's other lines leave:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "line" "Long-term savings"
     tier: 3
     type: "savings"
     overflow: TRUE

It's funded last, wherever it's written, and after the tier's true-up: if the other
lines spend less than planned, it gets the difference. As it has no plan of its own,
it's never short, unlike a line with ``percent: 100`` that comes after others.

- Nothing reaches the tiers below, even if it's a fund that has reached its target. To
  fill up a target and then move on, leave out its budget and its ``due``.
- If a tier has several, the first gets everything.
- To change a line from ``percent`` to ``overflow``, take the other setting away with
  ``percent:``.
- Spending that isn't in any line comes off after all the tiers, so it makes *Left*
  negative.

Carrying Money Forward
----------------------

To pay for only the first tiers in a period, and keep the rest of its money for the
next one, name the first tier to skip:

.. code-block:: beancount

   2026-04-30 custom "advanced-budget" "carry-forward" "Tier 2"
     comment: "May will be tight"

Whatever reaches tier 2 in April goes to the top of tier 1 in May, and it's worked out
again if April's spending changes. In April, the lines in tier 2 and later are budgeted
nothing. Anything spent on them is over budget, and doesn't change what's kept.

To choose the amount or the period yourself, take it out with a negative amount, and
put it into another period with a positive one:

.. code-block:: beancount

   2026-05-20 custom "advanced-budget" "carry-forward" -1500.00 CAD
   2026-06-01 custom "advanced-budget" "carry-forward" 1500.00 CAD
     comment: "Kept from May"

If the first period still had the money left after all its tiers, only the second is
needed.

- It joins the income at the top of tier 1, for the whole period that its date is in
  (or the next period, with a tier).
- It isn't income, so ``10% of income`` doesn't count it again. A plain ``10%`` does, as
  that's a share of whatever reaches the tier.
- To move everything that's left, every period, set ``carry`` for the whole budget
  instead (see `A Whole Budget`_). With both, don't also carry the same money by hand.

Moving Money Between Funds
--------------------------

.. code-block:: beancount

   2026-04-10 custom "advanced-budget" "transfer" "Travel" "Gifts" 300.00 CAD
   2026-04-10 custom "advanced-budget" "transfer" "Travel" 200.00 CAD

The first moves money from one fund to another. The second has only one fund, so the
money goes back to the top of tier 1, to be budgeted again. Like what's carried
forward, it isn't income.

A transfer counts as part of what each fund was given in the period. If more was taken
out than the tiers put in, that's negative. It changes only the budget: if the funds are
kept in different accounts (``asset``), move the real money too.

Several Accounts in One Line
----------------------------

To budget one number for several accounts, list them all in one line. Its name is
the heading:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "line" "Transportation"
     tier: 1
     amount: 400.00 CAD
     accounts: "Expenses:Fuel, Expenses:Transit, Expenses:Car:Repairs"

When a Tier Is Short
--------------------

If there isn't enough money for a whole tier, its lines are funded in order: each
in full before the next. To give every line the same share of its plan instead,
set the tier's ``funding``:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "tier" 2
     funding: "proportional"

If tier 2 needs 1000.00 and only 600.00 reaches it, each of its lines then gets
60% of its plan. ``funding: "in-order"`` changes it back. Each tier has its own
setting, and it makes no difference in periods with enough money.

A line with a big plan gets a big share. In particular, a target line without an
``amount``, ``percent`` or ``due`` asks for its whole target at once, so in a
proportional tier it's better to give it one.

A Whole Budget
--------------

These go under ``"start"``, and can't be changed later:

==============  ========================  ====================================
Setting         Default                   Meaning
==============  ========================  ====================================
``cadence``     ``"monthly"``             ``"weekly"`` (from Monday),
                                          ``"monthly"`` or ``"annual"``
``income``      ``"Income"``              Accounts that count as income
``exclude``     none                      Income and expenses to ignore
``allowance``   none                      Use this amount each period, instead
                                          of income
``carry``       ``FALSE``                 Move what's left, or overspent, to the
                                          next period
``currency``    first operating currency  Other currencies are converted to it
==============  ========================  ====================================

To budget with what's left after taxes, count them as (negative) income:
``income: "Income, Expenses:Taxes"``.

To have several budgets, name the others with ``budget`` on *all* their
directives. Each is worked out separately, so give the extra ones an
``allowance`` or they'll all spend the same income:

.. code-block:: beancount

   2026-01-01 custom "advanced-budget" "start"
     budget: "Pocket money"
     cadence: "weekly"
     allowance: 40.00 CAD
     exclude: "Expenses"   ; don't list everything it doesn't cover

   2026-01-01 custom "advanced-budget" "line" "Treats"
     budget: "Pocket money"
     percent: 100
     accounts: "Expenses:Treats"

How It's Worked Out
-------------------

For each period:

1. The period's own income (plus or minus what was carried, and plus anything
   transferred back from funds) goes to the top of tier 1.
2. The tier's lines are funded in order, each in full before the next, until the
   money runs out; or in proportion (see `When a Tier Is Short`_). An ``overflow``
   line waits until after the true-up.
3. The true-up: what the tier *used* is taken off, and the rest goes to the next
   tier. Expense lines use what was spent, and funds use what was contributed.
4. Spending that no line covers comes off what's left at the end.

- In the current period, an expense line uses what was funded or what was spent,
  whichever is more, as you may not be done spending.
- If a tier overspends, the next ones get nothing, and *Left* is negative.
- Overspending a fund makes its balance negative, and doesn't affect the tiers.
  For annual and target lines, the next suggestions make up for it.
- With ``carry``, percentages apply to the carried money again, except for those of
  income.

Paper transactions, and transfers, happen after the day's spending. On the first day of a period
(or of the budget), they come before the contribution instead, to set an opening
balance.

The Budget Page
---------------

- Fava's time filter chooses which periods are in the history and the graphs, up
  to 36 of them.
- *Actual and Budget* puts the last 12 periods side by side, with how far each line
  was from its budget in brackets, as in Fava's own reports. Hold the mouse over a
  difference to see the budget. For funds, it compares what was put in.
- *Averages* has what usually comes in and goes out, over the 12 months (or 52 weeks)
  before the period. It reads your ledger and not the budget, so it works for the time
  before the budget began too, and spending is sorted into the lines you have now. It's
  also at the top of the editor, with what each line usually spends beside its budget.
- *Try another income* shows how a different income would be spread over the
  current period. Move the slider, or type an amount. The chart and the tables under
  it change; nothing is saved.
- *Where It Goes* is a chart of the money flowing from your income, through the tiers,
  to each line. Widths are to scale. Lines that got less than planned are in red.
  Spending that there was no money for comes from *Tier 0*, and not from the line's own
  tier, which may have had nothing to give. In the current period, expense lines are
  drawn with what they're expected to use, as in the true-up.
- In the worktable, each bar has a mark at 100% of the budget. Overspending goes past
  it, at the same scale, up to 200%.
- *Savings* has a graph for each fund: its balance and target as lines, deposits as
  bars going up, and withdrawals as bars going down. A refund is a withdrawal that goes
  up. If some of it would be too small to see, such as saving 200 a month towards
  100,000, close-ups of the same graph come first, with the months lined up. A target
  fund also shows how much of its target has been saved.

Other Tools
-----------

``docs/prior-art.rst`` compares this with the other ways to budget in Beancount,
Ledger and hledger.

Working on This Package
-----------------------

.. code-block:: sh

   uv sync
   uv run invoke format
   uv run invoke check
   uv run fava examples/example.beancount

``config.py`` reads the directives and ``tables.py`` the tables, ``periods.py`` handles
dates, and ``engine.py`` does the arithmetic. ``averages.py`` works out what's usual. ``editor.py`` writes tables to the ledger. ``charts.py`` and ``flow.py`` lay out the graphs, and
``plugin.py`` and ``fava_ext.py`` connect it all to Beancount and Fava.
