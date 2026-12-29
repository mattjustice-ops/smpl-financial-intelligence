# Fields catalog (starter)

**Status:** Starter — conventions + critical fields only. Expand from loader schemas / ORM when prioritized.  
**Last updated:** 2026-12-07.

Principles: [../PRINCIPLES.md](../PRINCIPLES.md). Map: [DATA_MAP.md](./DATA_MAP.md).

---

## Conventions

| Topic | Rule |
|---|---|
| Money | Store and foot in major currency units as the warehouse already does for that table; commentary may display `$k` / whole dollars per Campfire floor rules |
| Signs (GL) | Expense positive (debit-positive convention in demo GL); revenue negative — follow existing `gl_actuals` convention; do not “fix” sign in Board with a silent flip |
| Period | `YYYY-MM` or first-of-month date consistent with table; close month = org loaded Actual |
| Scenario / version | Actual vs Forecast vs Budget must not be mixed when labeling books |
| Missing | Null / absent / flagged — never a typed constant pretending to be Actual |

---

## Critical fields (known)

| Area | Field / account | Meaning | Source |
|---|---|---|---|
| Close | `organizations.close_month` | Last Actual month for the org | Set by close workflow / load |
| GL | `gl_actuals.account_number` / `amount` / `period` / `department` | Booked activity | Loaded GL |
| Tax | `7200` Tax Expense | Income tax as booked | DW only — Jan–Jun hole possible |
| Marketing spend | `6300`–`6340` | Program spend | GL only |
| Commissions (GL intent) | `6200` amort; `6210` expensed; `1250`/`1550` deferred asset | ASC 340-40 presentation | Closed months are the GL. Plans and payouts support the forecast roll. |
| Cash bridge | Named cash-out lines + `bridge_check` / residual | GL-led bridge | Compile schedules; residual ≠ Other-operating plug |
| Commentary | other-accounts remainder | Sum of unnamed parts | Computed from evidence that foots — not a plug field in DW |
| ARR | Waterfall ending / movements | Subscription ARR story | ARR history / waterfall tables |

---

## Not cataloged yet

- Full column lists for every demo CSV / ORM model
- Units for every operational volume feed
- Per-customer chart-of-accounts aliases

Add rows here when a feed is wired and tied — do not invent fields “for completeness.”
