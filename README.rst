Advanced Budgeting for Beancount
================================

Allow for complex budgeting in ``beancount``.

The assumptions are that income is unstable (e.g. self-employed, variable
hours, seasonal work, commission sales, etc) but that the budget should rework
itself each month based on available income; the budget is divided into
"tiers". The first tier is living minimums (sometimes called your "monthly
nut"), and then tiers beyond that are a combination of items that are
completely "funded" before moving to the next items. Each budget line can be
either a fixed amount or a percentage of the amount flowing into the top of that tier
(or a combination of the two).

The budgeting provides for a "true-up" before moving on to another tier: i.e.
if you spend more (or less) on your Tier 1 accounts than the budget, the
amounts flowing down to further tiers are adjusted accordingly.

Also provided for are "annual accounts", or savings buckets designed to track
attributed funds against irregular expenses. Configured as an "annual account"
(e.g. for house insurance or Christmas gifts), the budgeting tool will suggest
a monthly contribution to keep the account balancing at zero over the year.
Configured as a "target fund" (e.g. a vacation fund or car replacement fund),
it will take contributions up to the target, and provide a suggested
contribution amount to hit the target in time. Configured as "long term
savings", it will accept contributions without a target.

Budgeting also provides for "paper" transactions to add, reduce, or clear
(reset) an account balance.

Budget amounts can be adjusted each month (without requiring writing out the
whole budget each time). Comments pertaining to the budget can be added to each
month.

Budgets generally assume a monthly cadence, but weekly and annual budgets can
also be set up.

Included is a fava extension to provide worktables and pretty graphs.
