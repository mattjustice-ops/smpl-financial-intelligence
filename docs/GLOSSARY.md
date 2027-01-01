# Glossary (internal)

Terms as used by the platform and principles layer.  
**Not** the public marketing Glossary Hub IA (`docs/marketing/`).

| Term | Meaning |
|---|---|
| Actual | Loaded books in the DW for closed months. Not invented; not Board-formula. |
| Budget | Scenario produced by the Budget engine (formulaic) and stored in the DW. |
| Forecast | Scenario for open months produced by the Forecast engine and stored in the DW. When a month loads as Actual, DW Actual replaces that forecast month. |
| Board / Board platform | Actual-facing board and related reporting UI. **Reads DW only.** |
| Close month | Org’s current last Actual month = whatever is loaded (demo: **July 2026**). |
| DW / warehouse | Postgres (Neon) tables the platform reads: GL, statements, schedules, waterfalls, etc. |
| GL / gl_actuals | General ledger detail mart; SoT for statement construction and marketing spend dollars. |
| EquityAdj | Historical demo-rebuild cash/equity adjustment used to hit a cash target — **DW/data construction**, not a Board rule. |
| Formula / plug | Amount not from source detail. **Platform plugs forbidden.** DW plugs = documented data debt. |
| Flagged / generated | Rows/notes that admit non-source construction. Prefer loads over generation for Actual. |
| GL program accounts | Marketing program spend accounts **6300–6340**. |
| other-accounts | In commentary: sum of unnamed / sub-threshold parts that foot the line — never a plug. |
| uncoded | Explicit counterparty bucket when payee is blank — never a guessed vendor. |
| Campfire floor (M1) | Ledger-honest variance commentary bar ($10k or 10%, foot, counterparties, txn labels, no hedges in board prose). |
| Complete Why (M2) | Evidence-web Why for material drivers; else review queue with missing feed id. |
| Evidence web | Attached feed → driver map cited by commentary (m2-g0+). |
| Review queue | Owner questions / missing feeds — never board prose. |
| StandardPackage | Canonical commentary publish shape for board/MDA writers. |
| Tie-out | Checks that numbers foot; failing checks block or flag loads. |
| Usage meters / vendor usage | Unit × unit-cost feeds for metered CoR / related accounts. |
| Waterfall | ARR/MRR or pipeline roll-forward by movement type. |
| Customer ARR change | One customer's contract ARR at this month-end less the last month-end. Flat means no change: no row that month, and the last ending balance stands. New business means no earlier ARR. A customer that left and came back is named by how long it was gone, under the company's saved definitions. |
| Forecast P&L account row | One department and one GL account on the forecast engine P&L. Each department is its own block. The forecast cell is millions. |
| Forecast revenue split | Subscription, recurring services, and implementation on a forecast income statement. Total revenue is those three lines. |
| Forecast GTM MQLs | The marketing pipeline channel MQL counts on the forecast engine GTM screen. Those channels are the same names as the actual marketing pipeline. A saved version stores those counts on its marketing pipeline. |
| Forecast version GL | The full GL saved with a forecast version: revenue accounts, depreciation, interest, tax, department and account operating expense and cost of revenue, and every balance sheet and cash account. The engine generates these rows, and the version's income statement is their sum. Approve and Load write those rows onto the reporting copy. |
| Budget version GL | The income statement accounts saved with a budget version, by department and account, with cost of revenue by vendor. The engine writes them from its own plan lines and they equal the budget statements. They load to that version's ledger copy, `Budget:<id>`. |
| Pay in cost of revenue | The part of Support and Customer Success pay the GL books in cost of revenue. In the budget it is Headcount tab pay times that department's GL share for the last three months of the prior year. The rest is operating expense, and the two add up to the Headcount tab. |
| Renewal ARR | In the ARR waterfall: beginning ARR less contraction and churn, for actual, budget and forecast. In the forecast bookings summary: contracts up for renewal that month. Gross is all of them and renewal ARR is the part expected to renew, which is the ARR renewal commissions use. |
| Forecast engine statements | Open-month income statement, balance sheet, and cash flow on the forecast engine. The income statement is the Forecast GL plus the version's own inputs. Those months open on the close and roll by the Forecast GL. Other assets stay on that roll. Each cash-flow month begins at the prior ending cash. |
| Forecast people | The one people list: everyone on the payroll register at the close plus one person for each open requisition, less planned exits. A hire added in the engine is numbered `FEMP-` until there is an employee number. |
| Budget people | Everyone a saved budget pays: the December forecast people, less planned exits, plus one person for each planned hire. A planned hire is numbered `BEMP-` until there is an employee number. |
| Quota capacity | Annual quota of the people on staff at month end. Ramped is the share each person is expected to carry at their tenure. Sales includes sales development pipeline quota, as the budget file does. |
| Cash walk | Beginning cash to ending cash by line: collections, payroll, commissions, vendors, tax, interest, other operating, CapEx, and financing. Each line is the activity on its GL accounts, for actual, budget, and forecast. Non-cash entries cancel inside a line, such as depreciation against property and equipment. |
| CapEx | Purchases of property and equipment: the activity on the property account, before depreciation. Depreciation is a separate row on the same account, department Balance Sheet Activity. |
| CapEx % of revenue | GL CapEx ÷ revenue for the 12 months through the close, to one decimal. Both the Budget and Forecast engines start here and apply it to each month's revenue. |
| Cash floor | The lowest cash balance the company wants to hold. One company setting, asked in onboarding (7.60) and used for every scenario and month. When it is not set, screens say so. |
| Estimated remaining (contract events) | In an open forecast month, the part of an event's ARR goal that weighted opportunities do not cover yet. From opportunities plus estimated remaining is the total. The total is the goal: it starts at the base forecast's amount and holds. A new opportunity lowers the remaining. The total rises only when opportunities pass it. The remaining can be typed on a draft. In the exported opportunity file it is one line per event and month, with stage Estimate. |
| Change since the last forecast (opportunities) | The newest opportunity import against the opportunities saved with the forecast in use, for one open month, matched by opportunity ID. New means the ID was in no month of that forecast. An opportunity that moved between months is not new. |
| Comp plan in use | The most recently imported commission plan file. The commissions table shows its rates, its start date, and the day it was imported. No start date means every open month. An import replaces the earlier file, so a file with a later start date also carries the terms in force until then. |
| Forecast commissions | Deferred commissions the forecast engine writes for the open months. Closed months are the GL. Commissions paid are the GL cash line. The outlook commission book reads that ledger. The roll opens on the close deferred commissions and uses that forecast's bookings and the loaded comp plan's rates. Sales is past deals running off plus this forecast's deals. Customer Success is the renewal rate on the ARR renewing that month. Those amounts are the commission accounts in the GL and the income statement. |
| Budget commissions | Budget new business and expansion at the comp plan's rate that month, and renewals at the plan's rate on the share of beginning ARR up for renewal. The December opening is the deferred commissions of the forecast in use, and it runs off as past deals amortize. No payout file is read for a number. |
| Commission policy table | The comp plan's terms and rates beside the onboarding commission answers (7.14–7.24). The comp plan decides capitalize or expense, months, payout delay, payroll tax and renewals. Answers 7.14–7.19 are checked against it, and a disagreement is shown. Answers 7.21–7.24 say which reactivation and expansion ARR earns commission. The Budget and Forecast engines show the same table from the same definitions. It is read-only. |
| Payroll tax on commissions | The employer payroll tax policy rate on commissions paid. It is in Sales payroll taxes, as the GL books it, in the budget and the forecast. It is not commission expense. Tax the comp plan capitalizes is in deferred commissions, in both engines, and amortizes with the commission. |
| Line source | The records behind one amount. Click the number for that month. A label link goes to where the assumption was built. |
| Approved version | A saved forecast that has been approved. It is locked and can be loaded, and it is not in the warehouse yet. Unlocking it clears the approval. On a budget, Approve still writes the reporting copy `Budget:<id>`. |
| Engine version on screen | The version picked in the engine's dropdown. The engine reopens on it. The forecast engine header names its state. The board keeps its own pick. |
| Live forecast | The first choice in the forecast engine's dropdown: actuals to date, the newest opportunities imported, and the forecast in use for the rest. A new import changes Live only. Every version, and the original, keeps the opportunities it had. Changes there are not saved until Create New Version. |
| Locked version | A saved forecast that cannot be changed until it is unlocked. |
| Loaded version | A saved forecast that is in the warehouse and can be picked in reporting. It can never be changed. |
| Close Engine / Table Update / Freeze | Customer close compile → grain/insight packs → month freeze artifacts. |
| CURRENT.md / spine rung | Only active commentary build goal. |
| rXX (r60, r64, …) | **Retired** offline demo-rebuild version tags. Prefer org + close month + DW. |

Update this file when a principle introduces a durable term.
