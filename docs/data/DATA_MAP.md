# Data map (starter)

**Status:** Starter — settled routes only. Expand as feeds are verified.  
**Rule:** Board / Reporting / Commentary read the **DW**. Engines may formula, then **write DW**.  
**Last updated:** 2026-12-30.

Full field catalog: [FIELDS.md](./FIELDS.md) (also starter).  
Holes: [../OPEN_ITEMS.md](../OPEN_ITEMS.md).

---

## How to read this

| Column | Meaning |
|---|---|
| Feed | What arrives (file / API / engine output) |
| DW | Warehouse table(s) / mart |
| Surface | Who consumes it |
| Notes | Honesty constraints |

---

## Core paths (settled direction)

| Feed | DW | Surface | Notes |
|---|---|---|---|
| Actual GL detail (customer / demo load) | `gl_actuals` (Actual) | Financial statements, cash flow, cash forecast, Management P&L, MD&A, Board, marketing **spend** | Primary actuals source. Same classification every month. A vendor-payment file, a cash-flow CSV, or a recognition schedule does not replace the GL for one month. |
| Forecast / Budget GL detail | `gl_actuals` and/or `forecast_gl_detail` (as loaded/synced) | Drilldown / engines, Forecast P&L by team | Scenario-tagged; not a substitute for Actual books. A saved version keeps its own accounts and vendors on its copy (`Forecast:<id>`, `Budget:<id>`). `budget_gl_detail` is saved with the version and loads to that copy only. The forecast P&L shows one row per department and account. Each department is its own block, with labor, discretionary, and department totals. Labor rows start with base salaries and wages. Employee benefits and 401(k) sit together. Stock-based compensation is last. A forecast discretionary cell stays editable when that month has no GL amount. Open forecast months on the forecast engine roll the close balance sheet and cash flow by this Forecast GL. Other assets stay on that roll. Each cash-flow month begins at the prior ending cash. A saved forecast version stores that version's full GL: subscription, implementation, and recurring services, depreciation, interest, tax, department and account operating expense and cost of revenue, and every balance sheet and cash account. Approve and Load write those rows onto `Forecast:<id>`. The engine generates every row from this Forecast GL plus the version's own inputs, and the income statement is the sum of those rows. A version with no account rows, or whose rows do not equal its income statement, cannot be approved or loaded until it is saved again. A new save carries the opportunities and pipeline waterfall of the forecast in use, one copy. The board reads the selected copy. |
| Saved forecast income statement | Version `results.tables.forecast_income_statement` | Forecast engine Income Statement and Services | Stores subscription, recurring services, and implementation with total revenue. A version saved with only the total does not show that total as subscription. |
| ARR / MRR movements | The contracts (`actual_subscriptions`). `actual_customer_arr_history` opens with every customer's December 2023 balance, then holds one row per change: last month-end, this month-end, and the change. A flat customer has no row that month and keeps its last ending balance. Table Update writes the month in that same shape. The company's definitions (4.10, 4.12) name the change. An uploaded customer table for the month is used as sent. The waterfall is the sum of those rows | Board ARR, commentary, Forecast/Budget bridges | Written only when the rows reach the contracts open that day. CRM opportunities check each row (`note`) and never add or change one. Trace: a closed amount opens to its customers with the CRM check beside each. An open month opens to its opportunities and adds the estimate. Bookings stay on opportunities. |
| Marketing volumes (funnel, MQLs, channels) | Marketing / funnel tables | GTM, commentary volumes | **Volumes only** — dollars from GL 6300–6340. Channel MQLs use `marketing_channel` on the marketing pipeline, the same names every month. A saved forecast version stores that version's pipeline channel MQLs. The previously loaded marketing pipeline file does not replace them. |
| Vendor usage meters | Vendor usage marts | CoR bottom-up where metered | Display when loaded; don’t invent usage |
| Tabs billing (our Tabs company only) | Loaded rows named `Tabs · <dataset> · <month>` in `warehouse_csv_rows`. Customers, invoices, and payments also land in `actual_customers`, `actual_invoices`, and `actual_customer_payments`. Contract items and revenue by item keep the customer, contract, and item on every row | Nothing reads these rows yet. ARR is checked against the ARR report in Tabs, and revenue by item against the revenue report in Tabs. A difference is named on the load | Tabs is billing, not a general ledger. It writes no GL rows. Only sent invoices and completed cash payments load. Usage, one-time, and tiered items have no MRR |
| Customer / product usage (ARR labels, usage revenue, and cost of revenue) | `actual_product_usage`: period × customer × product × meter. Qty, contracted qty, rates, commit, overage, nullable unit cost. No per-user events. | Revenue facts rung after G6. ARR dollars stay on the waterfall. | See OPEN_ITEMS **F8** |
| Closed-month headcount | `actual_payroll_register` | Board headcount, MD&A people | One person row, every closed month, same departments. The count of people is the headcount. January–June 2026 are 212, 213, 220, 219, 220, and 222. July 2026 is 224. Wage columns on this file tie to GL payroll before commissions, by department, in every closed month. Reports do not read them. |
| Actual payroll dollars | `gl_actuals` | Statements, board payroll, MD&A labor cost | Same payroll expense types, every month. The board already uses this for people cost. |
| Budget people and department payroll | `budget_employees` and `budget_headcount_plan` | Board budget headcount, MD&A plan | The employee file is the people. The headcount plan is the same headcount by department, plus monthly cash payroll, stock-based compensation, and quota. July 2026 is 232. A budget saved from the engine writes its own employee file, open requisitions (`budget_open_requisitions`), quota by person (`budget_sales_quotas`) and headcount plan, and reporting reads one budget at a time. Quota on the plan is the annual quota of the people on staff at month end. Payroll and stock compensation on a saved budget's headcount plan include the part in cost of revenue, the same as the forecast. |
| Forecast people and department payroll | `actual_payroll_register` and `actual_open_requisitions` at the close, then the saved forecast's own `forecast_employees` and `forecast_headcount_plan_upload` | Forecast Engine and Budget Engine Headcount tabs and sales team, board people list and forecast headcount, MD&A outlook, Plan Assurance attrition | One list (`people.py`). The register names everyone each month; the open requisitions file is who is still to be hired. Both carry `annual_salary`, `bonus_target_pct` and `region`; the register also carries `commission_target`. Ramp and sub-department are the monthly quota file. Stock compensation is the GL, by department. A saved forecast writes one row per person, with exits and planned hires, equal to its headcount by department every month, and a save stops if anyone has no salary. A row in `forecast_employees` with no forecast version is the old upload and is not read. A company with no payroll register still uses its employee file. |
| Commissions | Closed months: `gl_actuals` accounts 1250, 1550, 6200, 6210, and the cash account line for commissions paid. Plans: `*_commission_plans`. Payouts: `actual_commission_payouts`, `actual_renewal_commissions`. Bookings: the ARR waterfall | Board statements, cash forecast, Forecast engine, Budget engine | Closed months are the GL. The outlook commission book reads that ledger. Commissions paid are the GL cash line. The cash walk takes commissions paid from the accounts behind that line: commission expense and the change in deferred and owed commissions. The next month begins at the prior ending balance. The opening runoff is compiled from GL commission activity and the plan amortization months. Forecast months roll this forecast's bookings at the plan's rates and amortization, and renewals at the plan's rate on `forecast_renewal_pipeline` ARR weighted by renewal probability. The plan is the most recently imported `forecast_commission_plans` or `actual_commission_plans` file. The Budget engine reads the same plan and runs the same calculation. The plan's `capitalize`, `amortization_months`, `payout_lag_months` and `capitalize_payroll_taxes` are the terms; onboarding 7.14–7.19 are checked against them. A payout delay needs an accrued commissions account in the GL. Payroll tax on commissions is the `*_payroll_policies` rate on commissions paid, in Sales payroll taxes. A payout file, a commission schedule, or a deferred-commission roll-forward file does not fill the cash line. |
| Cash walk / CFS mapping | `gl_actuals` account activity for Actual, Budget, and the selected `Forecast:<id>`, read by `cash_walk_gl.py`. The cash floor is `organization_profiles.cash_floor` | Board cash, forecast engine cash, commentary cash, cash exports, drill-downs, tie-outs | The old cash bridge and cash collections tables are retired. Nothing writes or reads them. No floor set shows as not set |
| Close month setting | `organizations.close_month` | All modules | = loaded Actual close (demo July 2026) |
| Commentary grains / freeze packs | Close insight / freeze artifacts | Board Why, MD&A | Evidence-only; other-accounts foots. One section, one subject, one dollar voice (P26). ARR movements are not restated under revenue. |
| Statement line records | Ledger, pipeline, or the assumption tab that built the line | Board, Forecast engine, Budget engine | Click the amount for that month to open the records. A label link goes to where the assumption was built. A Source tag on the line label is not the path. |
| Approved forecast or budget copy | `gl_actuals` and the forecast or budget statement tables, version `Forecast:<id>` or `Budget:<id>` | Board comparison dropdown | Approve writes this copy beside the versions already in reporting. The saved version keeps the full GL, including revenue, depreciation, interest, tax, other assets, deferred commissions, and cash. Load into warehouse keeps that copy as its own warehouse version. Board forecast reads that engine ledger. The forecast with no version is the original forecast: a choice in the dropdown for closing a month before the loaded version starts, never the default. The forecast engine is the exception: it starts from the unstamped Forecast GL and the unstamped open requisitions, then applies the version's saved edits. |
| Forecast funnel and opportunities | `forecast_marketing_pipeline`, `forecast_opportunities` | Forecast engine GTM, board GTM, forecast export | A saved version carries MQLs, SQLs, SALs, opportunities created, spend, and pipeline by month and channel, plus every open deal with its `opportunity_id` and `snapshot_date`. SQLs, SALs, and opportunities created come from the unstamped forecast file. Open forecasts read the newest opportunity import (rows with no version). A locked forecast and the board read the copy saved with that forecast. |
| Engine version on screen | Saved forecast or budget version | Forecast engine, Budget engine | The engine reopens on the version last shown or saved there. The forecast engine header names that version. The board still reads the book in use until reporting selects another version. |

---

## Engine write paths

| Engine | Writes | Board reads |
|---|---|---|
| Close / GL load | Actual GL rows. Schedules are not written here. | Yes — primary Actual path. Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped. |
| Forecast engine | Forecast scenario tables / GL lines for **open months** | Yes — after write to DW. Plan Assurance pace checks compare closed months through the loaded close with the remaining forecast months. Contract event totals open on the base `forecast_mrr_waterfall` (rows with no version), the weighted part is `forecast_opportunities`, and the rest is the estimate still to come. A saved forecast writes that estimate into its opportunities as `EST-` lines, which readers do not count as deals. Must also generate commission-related outputs from bookings/pipeline/quotas (**F2** in OPEN_ITEMS) |
| Budget engine | Budget scenario tables. Commission amounts are written from budget bookings, `*_commission_plans`, `forecast_renewal_pipeline`, and a December opening from the GL and the forecast in use. Payouts are not read for a number | Yes — after write to DW |

---

## Explicit non-sources for Board

- Live recalculation of Actual tax, cash plugs, or MQLs from spend÷CPL
- A vendor-payment file, a cash-flow CSV, or a recognition schedule standing in for GL detail on one month
- A commission schedule or a deferred-commission roll-forward file. Closed-month commissions are the GL. Forecast months roll from that close.
- Marketing channel $ as booked spend
- Summary P&L that disagrees with GL
- Stale typed assumption files presented as books
- `workforce_period_summary`. It is an old department rollup, not the payroll register and not the budget or forecast employee files. July 2026 on it is 130 actual people with no pay, 144 budget, and 251 forecast. Do not use it in discussion, analysis, or reports.
- `actual_employees` / `Actual_Employees.csv` as closed-month headcount. That file is the 130-person roster. The close is the payroll register.
- A second dollar format, or a second section, repeating a fact the discussion already stated
- rXX seed folder names (historical only)

---

## Gaps to map next (not blocking this starter)

- Exact table list per close-domain CSV name → ORM table (generate from loader registry when prioritized)
- July+ Neon load inventory vs Dec 2023–June history
- Forecast version export manifest (what promote/create writes) — with Forecast commission work
