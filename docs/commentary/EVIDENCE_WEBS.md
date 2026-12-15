# Evidence webs (m2-g0)

Registry that maps **feeds** → **driver kinds** commentary may cite beyond the Campfire ledger floor.

**Code:** `backend/app/services/commentary/evidence_webs.py`  
**Rule:** Cite an M2 driver only when its feed is **attached** on the evidence pack. Otherwise queue `kind=missing_feed` with **`feed_id`** — never invent.

Ledger / Campfire-floor Why (`driver=ledger`) does **not** require an extra web.

## Done-when (this rung)

- [x] Registry maps feeds → driver kinds
- [x] `cite_or_queue` / attach path queues precise missing `feed_id`
- [x] Tests in `backend/tests/test_evidence_webs.py`

## m2-g1 labor attach

**Code path:** `_attach_labor_bridge_drivers` in `revenue_rollup.py` loads `compensation_bridges_by_period`, adapts department rows via `department_bridge_as_labor_result`, and calls `apply_labor_bridge_to_section`.

- Ships only when bars foot (`ties` + bar sum ≈ change) → volume/rate/timing drivers + `labor_cost_bridge` stamp on the evidence pack.
- Otherwise queues `source=labor_cost_bridge` / `feed_id=labor_cost_bridge` — never invents HC narrative.

**Follow-up (not this rung):** board prose still rarely names “+N hires” / HC +/− even when facts/bridge exist — see `OPEN_ITEMS` F7. Bring hire/HC counts into sentences when labor drivers are published (or under `m2-g4`).

## m2-g2 vendor / software

**Code path:** `_attach_vendor_opex_why` + `vendor_opex_why.py` — material software/hosting lines/drivers match flux `vendor_spend` events → `vendor_counterparties` stamp; `vendor_usage` stamped when usage tables have period rows; else queue `gl_flux_events`.

- [x] Top counterparties stamp when flux payees match
- [x] Usage stamp when loaded
- [x] Precise feed queue when material software/hosting has neither
- [x] Tests in `backend/tests/test_m2_g2_vendor_opex_why.py`

## m2-g3 revenue / ARR

**Code path:** `_attach_arr_revenue_why` + `arr_revenue_why.py` — scope ARR customers onto subscription; stamp `customer_arr_history` / `arr_waterfall` when present; else queue those feed ids. Writer publishes ARR customer context on subscription when feeds ship (ARR ≠ GAAP foot).

- [x] Customers scoped to subscription `account_label`
- [x] History + waterfall stamps (or precise queue)
- [x] Board prose names customers when feeds ship
- [x] Tests in `backend/tests/test_m2_g3_arr_revenue_why.py`

## m2-g4 operational facts

**Code path:** `_attach_operational_facts` + `operational_facts.py` — stamp `operational_volumes` / `headcount_roster` from loaded line facts (volume×rate, HC/hires); queue `operational_volumes` or `headcount_roster` when material implementation/hosting/software/compensation lacks them. Writer names volume×rate and HC when present.

**Ingest rule (F8), read on `m2-g7-revenue-facts`:** one grouped table, period × customer × product × meter. It labels ARR expansion and contraction and splits usage revenue into commit versus overage. The same quantity times unit cost feeds cost of revenue only when unit cost is on the row. G4 stays headcount and other operational counts. See `OPEN_ITEMS` F8.

- [x] Stamp when facts support dollars
- [x] Precise feed queue when missing
- [x] HC mention in board prose when loaded (F7 thin path)
- [x] Tests in `backend/tests/test_m2_g4_operational_facts.py`

## m2-g5 integrity / continuity

**Code path:** `_attach_integrity_continuity` + `integrity_continuity.py` — check ARR history source (customer vs compiled/rewritten) and failed waterfall feet; stamp `integrity_continuity`. That flag stays off the board paragraph. Do not invent an operational cause for the rewrite.

- [x] Compiled/missing ARR history → disclosed mismatch
- [x] Waterfall foot fail → disclosed mismatch
- [x] The mismatch is not a sentence in the board paragraph
- [x] Tests in `backend/tests/test_m2_g5_integrity_continuity.py`

## m2-g6 material escalation

**Code path:** `material_escalation.py` stamps each line `silence`, `ledger`, or `web`. `attach_standard_package` queues a missing feed only when the stamp is `web`.

- [x] Immaterial family line does not ask for a web
- [x] Material line with no web keeps the ledger path (no M2 queue)
- [x] Material family line queues the missing feed
- [x] Board sentence does not let a counterparty comment stand as the Why when the web is missing
- [x] Loaded usage, labor bridge, funnel counts, or implementation counts are cited
- [x] A stamp with nothing citeable is queued
- [x] Tests in `backend/tests/test_m2_g6_material_escalation.py`

## m2-g7 revenue facts

**Code path:** `product_usage.py` plus `actual_product_usage`. The loader rejects a per-user event and a cost amount with no unit cost. Revenue cites quantity, price, commit, and overage. Cost of revenue cites the same quantity and unit cost only when that cost is on the row. An empty stamp queues `product_usage` and leaves the paragraph alone. ARR customers stay on the waterfall sentence.

- [x] Grouped grain only
- [x] Empty feed does not invent seats, commit, or overage
- [x] Loaded rows cite quantity, commit versus overage, and unit cost
- [x] A customer is not named as the margin story
- [x] Tests in `backend/tests/test_m2_g7_product_usage.py`

## m2-g8 review queue

**Code path:** `review_queue.py` builds `reporting_queue` from missing feeds and tie breaks. The reporting screen lists those items beside the paragraph and opens the named line. The paragraph does not contain the queue text. Owner questions are not on the screen. How a customer fixes an edited comment, an engine foot, or a missing explanation table is F10, not this rung.

- [x] Two kinds only: missing feed and tie break
- [x] Each item carries the line label
- [x] Queue text stays out of the board paragraph
- [x] Tests in `backend/tests/test_m2_g8_review_queue.py` and `frontend/scripts/review-queue.selftest.mjs`

## m2-g9 multi-comparison

**Done — #753, #754, #756.**

**Code path:** `build_revenue_evidence` scales the dollar floor by the window, then the same package and writer run. The reporting route attaches warehouse facts for every comparison, not only month-over-month and forecast. Quarter over quarter uses three months, so the floor is $30,000 or 10% of the quarter. `usage_rows_for_comparison` keeps a monthly meter on month-over-month, pairs year-over-year with the same month last year, and cites nothing for budget, forecast, or a quarter. Year-over-year subscription lines cite customer count, average revenue, the new-business versus expansion mix, and net dollar retention when both periods are loaded. When the subscription book foots ending ARR, that count replaces the movement extract and the paragraph adds who stayed, who left, and who joined. Closed new business is cited against last year when it matches the waterfall. A renewal cohort cites flat renewals of the customers who started a year earlier, and omits a month that has no renewal rows. A renewal step stays expansion or contraction. Year-to-date cites the growth trend against last year and whether the monthly revenue and net-new ARR paths follow last year. When a path does not follow, the paragraph says whether the months run higher or lower, whether the period total is higher, lower, or in line, whether each closed quarter is higher or lower, and which loaded movements are higher or lower. Budget cites the same movements, retention, pipeline, and MQL conversion against budget, and whether the monthly revenue path follows the budget. A net-dollar-retention move cites churn and contraction as a share of new business and expansion, and expansion as a share of the starting book. Customers who expanded are a count and dollars. Budget and year to date add marketing spend, pipeline per dollar of that spend, and the channel close rate when both sides are loaded. Cost of revenue, sales and marketing, research and development, and general and administrative tell that comparison from their own lines and from headcount when both sides are loaded. Sales and marketing adds the marketing result. Month over month keeps departments and vendors. An open quarter is not given a quarter story. Customer names stay on month-over-month and forecast.

- [x] MoM, budget, forecast, and YoY share the family-line web rule
- [x] A quarter scales the floor and still queues a material family line
- [x] A monthly meter is not cited on budget or a quarter
- [x] YoY and YTD cite ending ARR count, average, and mix when both months are loaded
- [x] Tests in `backend/tests/test_m2_g9_multi_comparison.py` and `backend/tests/test_m2_g9_customer_comparison.py`

Next: `spine/m2-g12-variance-workbook`.

## m2-g10 executive tabs

**Done — #758, #759, #760, #762.**

Executive Discussion and Executive Summary keep their sections. The opening is one paragraph for the comparison on the screen. Each section is a short summation of the loaded book, retention, revenue, spending and profit, cash, go-to-market, and headcount. A missing feed is left out.

## m2-g11 MD&A slides

**Code path:** `discussion_sections.py` writes the sections. The named-slot deck places those sentences in the commentary boxes and does not add a paragraph of its own. A sentence whose dollar is not already on the slide is left off.

- [x] A slide sentence is one of the discussion sections
- [x] A dollar that is not on the slide is not in the sentence
- [x] The deck does not add its own explanation
- [x] Tests in `backend/tests/test_m2_g11_discussion.py`

## m2-g12 variance workbook

**Code path:** `mda_variance_package.py` places the discussion on the executive summary and each line's own commentary in the flux comment. A sentence whose dollar is not on the sheet is left off. Variance is the formula current minus comparison.

- [x] The workbook quotes the discussion
- [x] A dollar that is not on the sheet is left off
- [x] The flux grid keeps a variance formula
- [x] Tests in `backend/tests/test_m2_g12_variance_workbook.py`
