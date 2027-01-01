# Customer Onboarding — Discovery Call Sheet

**Audience:** Implementation / CS (customer-facing)  
**Use:** First discovery call attachment or Notion paste  
**Principle:** Under ~15 minutes on first pass — ask only what systems cannot discover.  
**Source of truth for formal fields:** Customer Environment Profile (CEP / ABS-009) v1.0

---

## How to use this sheet

| Label | Meaning |
|-------|---------|
| **CEP** | Documented Customer Environment Profile field — safe to treat as formal onboarding |
| **Gate** | Concrete ARR / subscription decision from GPES + Billing CKR — blocks ARR until answered |
| **Recommended** | Reconstructed from product methodology docs — **not yet a formal CEP field**; do not over-claim |
| **Readiness gate** | Books-quality prerequisite (Section 0). If any gate fails, onboarding pauses — no Readiness Score is produced until the customer resolves it |
| **Score input** | Accounting-policy answer that sets module status (READY / PARTIAL / UNAVAILABLE) in the Readiness Score and names the improvement path |

**Do not ask on this call:** API scopes, auth methods, field mappings, custom fields, pipeline inventories, currencies, org hierarchies — those are auto-discovered after connect.

**Capture style:** Decision + owner (who confirmed) + date. Prefer “accept SMPL default” over inventing policy on the fly.

---

## Data ownership — read this first

> **You own your data and the process that creates it.** SMPL reports on what your books and source systems contain. We do not reconcile, reclassify, rebuild, or post entries on your behalf.
>
> What SMPL does:
> - Tells you exactly what each report needs from your books and systems.
> - Flags gaps during discovery and the systems review, along with what each gap will mean for your reporting.
> - Recommends ways to improve your process, if you ask.
>
> Where a gap comes from how data is recorded, closing it is an action for your team. Reports reflect your books as recorded — gaps show up as labeled limitations, not as numbers SMPL has adjusted. If the readiness gates in Section 0 are not met, onboarding pauses until they are.

---

## 0. Readiness gates *(Readiness gate — Recommended)*

> Ask first. A “No” on any gate means SMPL cannot produce reliable reporting from the books as they stand. Record the answer, explain why, and agree to revisit once the customer has resolved it. Do not work around a failed gate.

| # | Gate question | Required | Customer answer |
|---|---------------|----------|-----------------|
| 0.1 | Are the books kept on an **accrual basis** (not cash or tax basis)? | Yes | |
| 0.2 | Which **single book of record** should SMPL report from (e.g. GAAP books — not tax books, a bank-feed spreadsheet, or an investor-adjusted copy)? Who owns it? | One named book + owner | |
| 0.3 | Are the books **closed monthly**, with a named close owner and a target close day? | Yes | |
| 0.4 | Can the finance lead walk through the most recent month’s income statement and explain the material lines? | Yes | |
| 0.5 | Does the customer accept the data-ownership terms above? | Yes | |

---

## 1. Company overview *(CEP)*

| # | Question | Notes / answer |
|---|----------|----------------|
| 1.1 | Company name (legal or preferred operating)? | |
| 1.2 | Industry? | Tunes benchmark / definition defaults |
| 1.3 | Business model? | SaaS subscription / usage-based / hybrid / services |
| 1.4 | Headquarters? | |
| 1.5 | Operating countries / entities? | |
| 1.6 | Primary reporting currency? | Consolidated FI reporting |
| 1.7 | Approximate revenue range? | Order of magnitude only |
| 1.8 | Approximate employee count? | Order of magnitude only |
| 1.9 | Fiscal year end? | Anchors all period reporting |

---

## 2. Connected systems *(CEP)*

For each relevant system (ERP, CRM, Billing, HRIS, Payroll, Planning, Data Warehouse, BI, other):

| # | Question | Notes / answer |
|---|----------|----------------|
| 2.1 | Vendor? | SYSTEM-VERIFIED after connect |
| 2.2 | Current version (if known)? | Leave blank if unknown |
| 2.3 | Primary business owner? | Accountable person, not tech admin |
| 2.4 | Implementation contact? | Access provisioning / connector setup |

Skip technical connector detail here.

---

## 3. Business definitions *(CEP)*

Customer-specific definition **or** accept SMPL standard default:

| # | Metric / concept | Decision (custom / SMPL default) |
|---|------------------|----------------------------------|
| 3.1 | Active Customer | |
| 3.2 | **ARR** | |
| 3.3 | **MRR** | |
| 3.4 | Churn | |
| 3.5 | Expansion | |
| 3.6 | Contraction | |
| 3.7 | Renewal | |
| 3.8 | Bookings | |
| 3.9 | Qualified Pipeline | |
| 3.10 | Active Employee | |
| 3.11 | Contractor | |
| 3.12 | FTE | |

**Also ask *(CEP + FIE intent):*** Do you report more than one ARR to different audiences (e.g. Board / Investor / Operational / Sales)? If yes, which is canonical for SMPL Day 1?

**Also ask *(Recommended — Score input):*** Do you report **adjusted profitability metrics** (e.g. Adjusted EBITDA, contribution margin) differently by audience? For each, capture the audience, the add-backs, and who owns the definition. All versions come from the same book of record plus documented adjustments — SMPL does not keep separate P&L copies.

| Audience | Metric name | Add-backs / adjustments | Definition owner |
|----------|-------------|-------------------------|------------------|
| Internal management | | | |
| Investor / board | | | |
| Lender / covenant | | | |

---

## 4. ARR / subscription policy decisions — hard gates *(Gate)*

These come from the **Subscription Normalization Gate** (GPES Stripe reference + Billing CKR). ARR Movement is blocked until resolved. Defaults below are SMPL defaults — confirm explicitly; trial treatment is the most common ARR disagreement.

| # | Gate question | SMPL default | Customer answer |
|---|---------------|--------------|-----------------|
| 4.1 | Include **trialing** subscriptions in ARR? | **Exclude** | |
| 4.2 | Include **past_due / unpaid** subscriptions in ARR? | **Exclude** | |
| 4.3 | **Usage-based ARR policy** (only if metered pricing exists): are committed minimums in ARR? Uncommitted overages? | N/A if no metered pricing | |
| 4.4 | If usage exists: pricing method? | per-unit / tiered / volume | |

**Related billing decisions *(Gate / Billing CKR Implementation Decision Flow):***

| # | Question | Answer |
|---|----------|--------|
| 4.5 | Is Billing the authoritative source for subscriptions, or is there a separate CPQ / contract system? | |
| 4.6 | Multiple subscription items / add-ons — how should they aggregate into ARR? | |
| 4.7 | Multiple billing accounts / sites (regional / product) — consolidation strategy? | |
| 4.8 | Non-card methods (ACH / invoice) present? Settlement lag / banking pairing needed? | |
| 4.9 | Live-only data confirmed (exclude test / sandbox)? | Enforced automatically for Stripe (`livemode`); still confirm expectation |
| 4.10 | **Restart window:** a customer who leaves (churns, or pauses with ARR going to zero) and comes back within how many months keeps its age of first MRR? A later return restarts the age: the customer comes back as a New Business winback. Counted in calendar months from the first month without ARR to the month they return, inclusive. | 3 / 6 / 12 / no window (the age never restarts). **SMPL default: 6** — confirm explicitly. |
| 4.11 | **Paused subscriptions:** does a pause take the customer's ARR to zero until they restart, keep it in ARR, or are pauses not offered? A pause that takes ARR to zero is a departure like a churn: a restart within the restart window (4.10) keeps the customer's age, a later restart restarts it. | removes ARR / keeps ARR / not offered |
| 4.12 | **New Business period:** how many months after a customer's first MRR does it move from New Business to Customer Success, and into retention (GRR, NRR)? | 6 / 12 / 18 / 24. **SMPL default: 12** — confirm explicitly. |

> **How SMPL uses 4.10–4.12:** every customer has an **age of first MRR**: months since its first MRR, restarted when it comes back after the restart window (4.10). Customers younger than the New Business period (4.12) are in **New Business**: new logo, winback, first-year expansion, first-year contraction and no-start (ARR to zero inside the period). New Business is excluded from retention. Older customers are in **Customer Success**: expansion, contraction, churn (pauses that take ARR to zero included) and reactivation. Reactivation is a customer back within the restart window that left at or past the New Business period; any other return is a winback in New Business. GRR and NRR are measured on Customer Success only. The age comes from the first MRR date on the customer export (7.39); where it is missing, the customer's bucket is reported as a data gap, not assumed. Each return also carries the customer's ARR before leaving and the part of the returned ARR above it; commission rules for returns are separate questions (Section 7).

---

## 5. Business policies *(CEP)*

| # | Policy | Decision |
|---|--------|----------|
| 5.1 | Revenue recognition approach | |
| 5.2 | **ARR methodology** (how annual recurring revenue is calculated) | |
| 5.3 | Usage-based billing — exists? how treated in reporting? | Aligns with gate 4.3 |
| 5.4 | Trial handling | Aligns with gate 4.1 |
| 5.5 | Renewal treatment (vs new bookings) | |
| 5.6 | Cancellation policy (impact on churn / ARR) | |
| 5.7 | Contractor policy (included in headcount metrics?) | |
| 5.8 | Department ownership rules (cost / spend attribution) | |
| 5.9 | Cost center ownership rules | |
| 5.10 | Multi-entity reporting rollup | |

### System of authority *(CEP)*

Which connected system is authoritative for each:

Customer · Product · Employee · Department · Cost Center · Opportunity · Subscription · Invoice · Revenue · Headcount · Compensation

| Concept | System of record |
|---------|------------------|
| | |
| | |

---

## 6. Forecasting methodology *(Recommended — not formal CEP)*

> **Recommended addition.** CEP lists Cash Forecasting / Scenario Planning as desired modules only. There is no dedicated forecast-driver interview in CEP v1.0. Questions below are reconstructed from `docs/Forecasting_Assumptions.md` and related methodology docs for call use — do not present them as frozen CEP fields.

### How they forecast today

| # | Question | Answer |
|---|----------|--------|
| 6.1 | Who owns Forecast vs Budget vs Actual? | |
| 6.2 | Combined cutover date (when Actual ends and Forecast begins)? | |
| 6.3 | Method today: driver-based, spreadsheet judgment, CRM pipeline-weighted, or mix? | |
| 6.4 | Which scenarios do you need (Forecast / Budget / Upside / Downside)? | |
| 6.5 | How often do you refresh? What happens after close (Actual ending → next Forecast beginning)? | |

### Drivers to confirm (map to platform assumptions)

Ask which they trust and can supply; skip what is irrelevant:

| Area | Drivers to confirm |
|------|--------------------|
| Revenue / subscriptions | New logo ARR growth; expansion rate; gross churn; NRR target; typical contract term (12/24/36); revenue ramp months |
| Pipeline / bookings | Win rates by stage; ASP by segment; sales cycle; quota attainment; pipeline coverage; closed-won ↔ new ARR tie-out |
| Billings / rev rec | Billings growth; recognition pattern; professional services % |
| Cash | DSO / DPO; collection lag; minimum cash balance |
| Headcount / opex | Hiring plan by dept; attrition; fully loaded cost |
| Marketing | Funnel rates (MQL→SQL→Opp); CAC payback if used |

---

## 7. Close / GL / data readiness *(Recommended — not formal CEP)*

> **Recommended addition.** Reconstructed from close / GL / reporting methodology docs. Useful for implementation blockers; not listed as CEP fields in v1.0.

| # | Question | Answer |
|---|----------|--------|
| 7.1 | Close calendar / SLA (e.g. business-day close)? | |
| 7.2 | First period of GL history available? Opening trial balance + ending retained earnings at cutoff? | |
| 7.3 | Chart of accounts → management reporting lines / EBITDA mapping? | |
| 7.4 | Multi-entity structure? Dept vs cost center mapping ready? | |
| 7.5 | Validation sources for ending ARR, revenue, headcount (what do you tie to today)? | |
| 7.6 | Who certifies Actual each month (Accounting / FP&A / RevOps)? | |

### Accounting policy & close practice *(Score input — Recommended)*

> Each answer sets module status in the Readiness Score. The consequence column is what to tell the customer if the practice isn’t in place. **Customer action** means their team changes how data is recorded. **SMPL connector** means connecting another system closes the gap. SMPL never closes a gap by adjusting the customer’s data.

| # | Question | If not in place — reporting consequence | Improvement path | Answer |
|---|----------|------------------------------------------|------------------|--------|
| 7.7 | **Cost of revenue policy:** which costs count as cost of revenue (e.g. hosting / compute, support, technical account managers, third-party tools needed to deliver the service)? Who approved it? | Management P&L gross margin is **PARTIAL** — gross margin shows only as booked on the income statement | Customer action: document and approve the policy | |
| 7.8 | Does the GL support that policy — is **payroll posted by department / cost center** (not as one summary entry), so cost-of-revenue roles can be separated? | Labor can’t be split between cost of revenue and OpEx; Management P&L gross margin stays **PARTIAL** | Customer action: post payroll journal entries by department (most payroll providers export this) | |
| 7.9 | Are shared costs (compute, support, TAMs, facilities) **allocated** across departments or into cost of revenue? Are allocations **booked as journal entries**, or kept in a spreadsheet outside the GL? | Allocations outside the GL can’t be shown; Management P&L presents costs where they are booked | Customer action: book allocations as journal entries each month | |
| 7.10 | Are expenses **accrued monthly**, or only at quarter-end / year-end? | Monthly variances swing on timing; commentary confidence **lowered** for affected lines | Customer action: accrue monthly | |
| 7.11 | Do accruals **reverse** in the following period, and is the actual invoice posted to the same account and department as the accrual? | Commentary nets accrual + reversal + actual together; a missing or mismatched leg is reported as a **data gap**, not narrated | Customer action: consistent reversal and coding | |
| 7.12 | **Usage-based vendors** (cloud, messaging, API, data): accrued on estimate and trued up? Who owns the estimate? | Same as 7.11 — true-ups show as unexplained swings until all legs are present | Customer action: documented estimate + true-up practice | |
| 7.13 | **Year-end audit / review adjustments:** restate prior months, book to the final month / adjustment period, or both? How is prior board commentary handled once numbers change? | Board history is **PARTIAL** — previously reported periods may change without an agreed treatment | Customer action: choose and document a policy | |

### Sales commissions — capitalized contract costs, ASC 340-40 *(Normalization gate — Recommended)*

> Under GAAP (ASC 340-40), commissions that are incremental costs of obtaining a contract are capitalized and amortized over the period of benefit, including expected renewals when renewal commissions are not commensurate. Contracts with a benefit period of a year or less may be expensed (practical expedient). Companies choose and document the amortization period, so the answers differ from company to company.
>
> **How SMPL uses the answers:** the Forecast and Budget engines run on the **comp plan file**. Answers 7.14–7.19 are checked against it, and a disagreement is shown. The file must carry, for each plan: rate, `capitalize`, `amortization_months`, `payout_lag_months` and `capitalize_payroll_taxes`. In the engines, commission **cash** follows the plan's payout delay, and commission **expense** follows its months. Actuals come from the GL as booked.
>
> **How SMPL checks them:** after connect, each answer is compared with the GL and the payout export:
> - a deferred commissions asset exists if and only if commissions are capitalized;
> - commission expense is present;
> - the deferred balance is no larger than the stated amortization period allows;
> - an accrued commissions liability exists when payouts lag bookings;
> - payouts = commission expense + change in deferred commissions − change in accrued commissions, within 1% or $1,000.
>
> A conflict keeps Cash Forecasting, Scenario Planning and Board Reporting at **PARTIAL** until the customer corrects the books or the answer. Unanswered or "not sure" leaves the gate unresolved.

| # | Question | Choices | Answer |
|---|----------|---------|--------|
| 7.14 | **Sales commissions** on new and expansion contracts: capitalized and amortized, expensed as incurred, or no commissions? If unsure, confirm with the controller or auditor before go-live. | capitalized / expensed / no commissions / not sure | |
| 7.15 | If capitalized: **amortization period for new-business commissions**, in months, including expected renewals? | 12 / 24 / 36 / 48 / 60 / 72 / 84 | |
| 7.16 | If capitalized: **amortization period for expansion commissions**, in months? | 12 / 24 / 36 / 48 / 60 / 72 / 84 | |
| 7.17 | **Renewal commissions:** expensed under the 12-month practical expedient, capitalized, or not paid? | expensed / capitalized / not paid | |
| 7.18 | **When are commissions paid?** Drives forecast commission cash and whether an accrued commissions liability is expected. | month of booking / month after booking / quarter after booking / on customer payment | |
| 7.19 | **Employer payroll taxes on commissions:** expensed or capitalized with the commission? | expensed / capitalized | |
| 7.20 | **System of record for commission payouts** (comp tool such as CaptivateIQ, Spiff or Xactly; payroll export; spreadsheet; none)? Without payout detail, commission cash can be estimated but not checked. | comp tool / payroll export / spreadsheet / none | |
| 7.21 | **Back after cancelling** (a customer that cancelled returns within the restart window, 4.10: a Reactivation, or a New Business winback if it left during its New Business period, 4.12): commission only on ARR above what the customer paid before leaving, on all returned ARR, or none? A return after the window is new business and paid as new business. | above prior ARR / full amount / not paid | |
| 7.22 | **Back after a pause** (a pause of any length): commission only on ARR above the customer's ARR before the pause, on all of it, or none? A pause longer than the restart window is a New Business winback in the ARR waterfall (4.11), but its commission still follows this answer. | above prior ARR / full amount / not paid | |
| 7.23 | **Rate** on commissionable ARR from customers back after cancelling or a pause (7.21–7.22): the new-business rate or the expansion rate? | new business rate / expansion rate | |
| 7.24 | **Expansion after a contraction:** commission only on ARR above the customer's level before the contraction, or on all expansion? | above prior level / all expansion | |
| 7.41 | **Commission clawback window:** a new-business or expansion commission is recovered from the rep when the customer stops paying or cancels within how many months of the booking? | none / 3 / 6 / 12 | |
| 7.42 | If there is a window: **amount recovered** on a clawback — all of it, prorated over the clawback window for the months the customer paid, or prorated over the contract term? | full / prorated over the window / prorated over the contract term | |

> **How SMPL uses 7.21–7.24:** "above prior" rules need each customer's history. SMPL measures the share of returned and expansion ARR above the prior level from CRM Churn and Contraction opportunities and applies it to planned ARR; if the history isn't there, that commission is left out of the plan and named, not assumed. Commission on a return follows how the customer left (7.21 cancelled, 7.22 paused), not its line in the ARR waterfall: Reactivation and Winback are retention buckets (4.10–4.12). The engines' plan has one reactivation line, so customers back after cancelling and after a pause must be paid the same way for reactivation commission to be computed. Answers are also checked against loaded payouts (for example, "not paid" while Reactivation payouts exist is a conflict).
>
> **How SMPL uses 7.41–7.42:** the window is checked against each new-business and expansion plan's clawback window in the commission plans file, and against the commission clawbacks file: a customer who stopped paying inside the window must be clawed back, and one who stopped later is written down instead. "Full" recovers the commission paid; "prorated over the window" recovers paid × (window − months paid) ÷ window; "prorated over the contract term" recovers paid × (term − months paid) ÷ term, with the term from the clawbacks file (contract_term_months) or the booking's opportunity. A clawback with no term on record is reported as missing, not assumed. Writing down the rest of a capitalized commission when the customer leaves is required under ASC 340-40 either way, so it isn't asked.

### Sales quota and comp plan *(Normalization gate — Recommended)*

> **How SMPL uses the answers:** the Budget Engine plans sales hiring around expected attainment: closers needed = new-business gap ÷ (ramped quota × expected attainment). New hires ramp into quota on the loaded ramp schedule, and commissions = planned bookings × plan rate. Quotas, starting heads by territory and role, ramp and variable pay come from the loaded HRIS, quota and commission plan files; nothing is estimated when they are missing, and commissions are shown as unplannable without commission plans.
>
> **How SMPL checks them:** after connect, each answer is compared with the loaded sales team:
> - expected attainment (7.25) vs the closers' attainment of ramped quota to date (review if more than 15 points apart);
> - quota credit (7.26) vs the attainment in the quota file, rebuilt from closed-won opportunities by owner and month;
> - measurement period (7.27) vs payouts: a monthly plan pays the accelerated rate exactly when the month's attainment reaches the threshold;
> - expansion ownership (7.28) vs the owners of closed-won Expansion opportunities;
> - variable pay (7.29) vs the commission each closer role earns at quota (annual quota × new-business rate) against the HRIS commission target (review if more than 10% apart). A bonus paid in addition to commissions is shown for review, because payroll would carry both.

| # | Question | Choices | Answer |
|---|----------|---------|--------|
| 7.25 | **Expected quota attainment** used to plan sales hiring, as a percent of ramped quota? | 50 / 55 / … / 120 | |
| 7.26 | **What counts toward a closer's quota:** new-business ARR, new and expansion ARR, or net new ARR (new + expansion − contraction − churn)? | new business / new + expansion / net new | |
| 7.27 | **Period over which attainment and accelerators are measured?** | monthly / quarterly / annual | |
| 7.28 | **Who owns and is paid on expansion deals?** | account executives / account managers / customer success / not paid | |
| 7.29 | **Sales variable pay in the HRIS** (commission target): paid through the commission plan, or a bonus in addition to commissions? | through commission plan / bonus in addition | |

7.25 and 7.26 are always asked; 7.27–7.29 are asked when commissions are paid (7.14 capitalized or expensed).

### Cash minimum *(Recommended)*

> **How SMPL uses the answer:** this is the company's cash floor. The board, the MD&A exports, and the Forecast and Budget Engines compare cash to it, and 7.45–7.47 below are measured against it. With no minimum, those comparisons are left out.

| # | Question | Choices | Answer |
|---|----------|---------|--------|
| 7.60 | **Is there a cash minimum** you want to hold or compare against? | Dollar amount / no minimum | |

### Plan risk policy *(Recommended)*

> **How SMPL uses the answers:** these are the company's own cutoffs for when a Budget or Forecast is on watch or breaks, and the levers management says it will pull. The Forecast and Budget Engine stress tests and the Plan Assurance service read them: the cash watch and alarm bands (7.43–7.44) and the ARR miss line (7.51) set what each Monte Carlo trial counts as a shortfall; 7.45 decides when a December cash floor breach is high severity; 7.46–7.50 and 7.52 turn the stress results into Healthy / Watch / Break; 7.53–7.54 size the "cut programs" and "collect faster" management actions; 7.55–7.58 decide when one named stress case (a deal slip, a lead-cost overshoot) is a watch or a break. SMPL does not supply defaults. An unanswered cutoff or lever is shown as "not set", and the rate or action that depends on it is not reported.
>
> **How SMPL checks them:** each break level must be above its watch level (7.44 above 7.43, 7.47 above 7.46, 7.49 above 7.48, 7.57 above 7.56). A pair answered out of order is reported as a conflict and both values are treated as not set.

| # | Question | Choices | Answer |
|---|----------|---------|--------|
| 7.43 | **Cash watch band:** December cash at least this % below plan puts cash on watch? | 10 / 15 / … / 75 | |
| 7.44 | **Cash alarm band:** December cash at least this % below plan is an operating-liquidity alarm? | 10 / 15 / … / 75 | |
| 7.45 | **Hard floor breach:** December cash below this % of the cash floor is high severity? | 50 / 55 / … / 95 | |
| 7.46 | **Chance of ending the year below the cash floor** that puts the plan on watch, in %? | 1–50 | |
| 7.47 | **Chance of ending the year below the cash floor** that breaks the plan, in %? | 1–50 | |
| 7.48 | **Chance of December cash in the watch band (7.43)** that puts the plan on watch, in %? | 1–50 | |
| 7.49 | **Chance of December cash in the watch band (7.43)** that breaks the plan, in %? | 1–50 | |
| 7.50 | **Chance of missing the ending ARR target (7.51)** that puts the plan on watch, in %? | 1–50 | |
| 7.51 | **Ending ARR target miss:** December ARR more than this % below the target? | 0.25 / 0.5 / 1 / 2 / 5 | |
| 7.52 | **Named stress cases** that break before the whole plan is a break? | 1–5 | |
| 7.53 | **Program spend management will cut** for the rest of the year if the plan trips, in %? | 5 / 10 / … / 50 | |
| 7.54 | **Collections improvement management can drive** if the plan trips, in days of DSO? | 0–30 | |
| 7.55 | **Named stress case on watch:** December cash at least this % below plan? | 1–25 | |
| 7.56 | **Named stress case on watch:** December ARR, December cash or FY EBITDA moves by at least this many dollars? | $100K / $250K / $500K / $1M / $2.5M / $5M / $10M | |
| 7.57 | **Named stress case breaks:** December ARR, December cash or FY EBITDA moves by at least this many dollars? | $100K / $250K / $500K / $1M / $2.5M / $5M / $10M | |
| 7.58 | **Named stress case on watch:** FY program spend more than this % above plan? | 5 / 10 / … / 50 | |

### Data sources and subledgers *(Recommended)*

> **How SMPL uses the answers:** each answer says which files to expect in the upload. The upload manifest (`GET /readiness/manifest`, written to `master_upload_order.csv` by `backend/scripts/write_upload_manifest.py`) lists every file SMPL ingests, the canonical object it supplies, the table it loads to, the load order and the question below that covers it. Running the script against an upload folder lists files the manifest doesn't declare (to be declared or dropped before loading), duplicate file names, and manifest files that haven't arrived. Answers don't change the Readiness Score. They decide what SMPL asks for and what it reports as missing.

| # | Question | Choices | Answer |
|---|----------|---------|--------|
| 7.30 | **Payroll register export** (Gusto, ADP, Rippling, Paylocity): by employee and pay period, by department, summary only, or none? Payroll is booked and planned from the register. | by employee / by department / summary only / none | |
| 7.31 | **Payroll policies documented:** employer tax rates, benefits, 401(k) match and bonus payout timing? | yes / no | |
| 7.32 | **HRIS export includes terminated employees** with termination dates? Leavers are needed for attrition and backfill planning. | yes / no | |
| 7.33 | **AP subledger exportable from the ERP:** vendor bills (vendor, bill date, due date, amount, GL account) and bill payments? Needed for AP aging, DPO and vendor-level cash drill-down. | yes / no | |
| 7.34 | If 7.33 is yes: **standard vendor payment terms?** | net 15 / net 30 / net 45 / net 60 / mixed | |
| 7.35 | **Supporting schedules kept outside the GL:** prepaid, accrued expense, lease (ASC 842), fixed asset, debt and allowance for doubtful accounts schedules? | all / some / none | |
| 7.36 | **Equity grant / stock-based compensation schedule** (Carta, Shareworks)? | yes / no | |
| 7.37 | **AR subledger exportable** from billing or the ERP: customer payments applied to invoices (payment date and amount) and AR aging? Needed for DSO, collections forecasting and AR aging. | yes / no | |
| 7.38 | **Collections history kept:** dunning steps, service suspensions and write-offs by customer, with the reason? Separates non-payment churn and no-starts from other churn. | yes / no | |
| 7.39 | **Customer export includes each customer's first MRR date** (the first month billed recurring revenue), restarted when the customer returns after the restart window (4.10)? Sets the age of first MRR that splits New Business from Customer Success (4.12). | yes / no | |
| 7.40 | **Expansion and contraction reasons recorded** by customer (for example new feature or product, platform upgrade, more or fewer users, price change)? They become sub-lines under expansion and contraction; without them those lines are not split. | yes / no | |
| 7.59 | **Usage and compute suppliers** (hosting, model APIs, messaging, and similar platforms). How is forecast spend supplied for each supplier? The customer enters expected dollars by month, or gives SMPL a method to use only for that supplier. SMPL does not invent a usage forecast. | customer monthly amounts / customer method / none | |

7.34 is asked only when the AP subledger can be exported (7.33 yes). 7.59 records the customer's usage path. Monthly amounts, or the method they give us, are loaded with their data. The demo company's meter is a unit cost fitted to its own ledger and is not this answer.

---

## 8. Desired modules *(CEP)*

Select for implementation roadmap:

| Module | Include? (Y/N / Phase 2) |
|--------|--------------------------|
| Financial Reporting | |
| Board Reporting | |
| Executive Dashboards | |
| Cash Forecasting | |
| ARR Reporting | |
| MRR Reporting | |
| Pipeline Analytics | |
| Workforce Planning | |
| Scenario Planning | |
| Executive Commentary | |

---

## 9. Optional — CRM stages / headcount *(Gate examples from GPES)*

Ask only if CRM or HRIS is in scope and ambiguity appears after (or before) connect.

| # | Question | Answer |
|---|----------|--------|
| 9.1 | For any ambiguous CRM stage: does it mean Proposal vs Negotiate (or equivalent)? | Example: HubSpot “Contract Sent” |
| 9.2 | Which employment statuses count as active headcount — Active only, or Active + Leave of Absence? | |
| 9.3 | Should contractors be included in headcount? | |
| 9.4 | Allocate employee costs to GL cost centers for Department Expense Forecasting? | Can defer to Phase 2 |

---

## 10. Platform access acknowledgment *(Recommended)*

> SMPL assumes that everyone the customer gives platform access to may see the information being reported **and the detail underneath it** — including payroll-related GL lines, vendor-level transactions, and department spend. The customer decides who gets access.

| # | Question | Answer |
|---|----------|--------|
| 10.1 | Acknowledged: platform users can see reported numbers and the underlying detail, including payroll-related lines? | |
| 10.2 | Who will get logins (finance team, executives, department heads, board members)? | |
| 10.3 | Who on the customer side approves new access? | |

---

## 11. Systems & data review — findings and sign-off *(completed after connect)*

> Completed by SMPL after systems connect and the first data pull, then reviewed with the customer’s finance lead. Any failed readiness gate, or any **PARTIAL / UNAVAILABLE** status on a module the customer expects Day 1, must go to SMPL leadership **before** implementation continues. That way the path forward is agreed up front and the resulting reporting limits are understood and signed off.

**Readiness Score summary**

| Field | Value |
|-------|-------|
| Readiness gates (Section 0) | Pass / Fail — list any failures |
| Overall Readiness Score | % |
| Modules READY | |
| Modules PARTIAL (and why) | |
| Modules UNAVAILABLE (and why) | |
| Biggest next improvement (customer action or SMPL connector) and expected score change | |

**Findings**

| # | Finding | Area (question ref) | Reporting consequence | Path: Customer action / SMPL connector / Accept limitation | Customer owner | Target date |
|---|---------|---------------------|-----------------------|------------------------------------------------------------|----------------|-------------|
| F1 | | | | | | |
| F2 | | | | | | |

**Sign-off**

| Role | Name | Date |
|------|------|------|
| Customer finance lead (owns books and fixes) | | |
| SMPL engagement lead | | |
| SMPL leadership review (required if any gate failed or Day-1 module is PARTIAL / UNAVAILABLE) | | |

---

## Call-time shortlist (~15 min)

**Must cover (CEP + gates):**  
Data ownership + readiness gates (Section 0) → company snapshot → systems & owners → ARR/MRR/churn definitions → trials / past_due / usage min-vs-overage → ARR methodology → rev-rec & renewal/cancel → systems of record → modules → FYE/currency/entities.

**Should cover if time:**  
Pipeline stage meanings · headcount/contractor · multi-account billing · live-only data · cost of revenue policy + payroll by department (7.7–7.8) · commission capitalization policy, payout timing and clawbacks (7.14–7.20, 7.41–7.42) · quota and comp plan (7.25–7.29) · cash minimum (7.60) · plan risk policy (7.43–7.58) · payroll register, AP and AR subledgers, supporting schedules, collections history, first MRR dates, expansion/contraction reasons, and usage or compute suppliers (7.30–7.40, 7.59) · access acknowledgment (Section 10).

**Recommended extras (label clearly):**  
How Forecast is built today · trusted drivers · multiple ARR intents · adjusted metrics by audience · close calendar + GL cutoff artifacts · allocations, accrual / reversal practice, audit adjustments (7.9–7.13).

---

## Source map

| Content | Source | Status |
|---------|--------|--------|
| Sections 1–3, 5, 8, SoA | `backend/tmp/impl-docs/CEP_v1.0.txt` | Formal CEP |
| Section 4 ARR gates | `backend/tmp/impl-docs/phase3/SMPL_GPES_001_SaaS_Golden_Path_v1.1.txt` + `backend/tmp/impl-docs/SMPL_CKR_Billing_Registry_v0.2.txt` | Formal gate / CKR |
| Section 6 Forecasting | `docs/Forecasting_Assumptions.md` (+ reporting methodology) | **Recommended — not CEP** |
| Section 7 Close / GL | `docs/Close_Process.md`, close/GL readiness materials | **Recommended — not CEP** |
| Section 9 CRM / HC | GPES HubSpot + Rippling gate examples | Documented examples |
| Data ownership, Section 0 gates, 7.7–7.13, Sections 10–11 | SMPL onboarding policy; accounting-quality inputs to the Readiness Score | **Recommended — not CEP** |
| 7.14–7.24, 7.41–7.42 Sales commissions | ASC 340-40; `docs/COMMISSION_CAPITALIZATION_DESIGN.md` | **Recommended — not CEP** |
| 7.25–7.29 Sales quota and comp plan | Loaded HRIS, quota, opportunity and commission files | **Recommended — not CEP** |
| 7.43–7.58 Plan risk policy | The company's risk appetite; `backend/app/services/readiness/plan_risk_policy.py` | **Recommended — not CEP** |
| 7.30–7.40, 7.59 Data sources and subledgers | Upload manifest generated from `backend/app/services/readiness/registry.py` | **Recommended — not CEP** |
| Readiness Score (Section 11) | `backend/tmp/impl-docs/SMPL_AI_Agent_Playbooks_v1.0.txt` (CAL.4–CAL.7) + GPES Stage 7 | Methodology spec |

---

*Internal working sheet for customer discovery. CEP remains the evolving implementation record after systems connect.*
