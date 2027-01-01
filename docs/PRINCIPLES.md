# Principles & guardrails

**Status:** Living operating foundation (Part 2 — authored 2026-12-07 from principles-layer pack + owner conflict answers C1–C14 / C6).  
**Authority:** Prefer this file over stale domain docs when they disagree. Update `DOC_STATUS.md` when a doc is refreshed.  
**Open holes:** `OPEN_ITEMS.md`. **Data paths:** `docs/data/DATA_MAP.md`.

---

## Operating model (non-negotiable)

```
GL detail (every actual month, same rules)  →  DW (Actual as loaded)
Forecast engine (forecast months)           →  formulas → writes DW
Budget engine                               →  always formulaic → writes DW
Board / Reporting / Commentary / Close      →  read DW only
```

- **GL detail is the actuals source.** The income statement, the balance sheet, the cash flow statement, and the cash forecast all read that ledger. A vendor-payment file, a cash-flow CSV, a recognition schedule, or a summary pack does not replace it for one month.
- **The same classification every month.** A month that was built differently is a finding. It does not get its own file, its own classifier, or a formula so the tab looks like the other months.
- **Close month** = whatever Actuals are loaded for that org (**demo now: July 2026**).
- **Missing data** is flagged or left blank — **never** invented, never hidden behind a formula fallback.
- **A screen that does not match the books is an open item, written down in the same pass.** Zeros on the cash forecast, the cash forecast disagreeing with the cash flow tab, and contract events sitting in the wrong ARR bucket are examples. Do not relabel, reclassify, or fill the screen to clear them.
- **Data problems** → document in `OPEN_ITEMS.md` and fix later. **Do not** work around them in the platform.
- **Platform plugs are forbidden.** If a plug lives **in the DW**, leave it for now and list it as future data work; always say **DW vs platform** when calling something a plug.

## Standardization

Our goal is standardization. Not making things work with new sources and pasting over old ones. We need to find the key/core data that we can run our platform on.

That core is the input set for every month. GL detail is the actuals core. We cannot switch sources on a monthly basis, or pull from another location to make one tab work.

## Commentary shape

The executive discussion is one comparison. The opening is one paragraph. Each section states one subject: ARR and customers, retention, revenue, spending and profit, cash, go to market, workforce. A fact lives in one section. ARR movements stay with ARR and retention. Revenue does not restate them. Every dollar in that discussion uses one voice (`$11.07M`, `$734.67k`). A path comparison uses that same voice. Named dollars foot. A missing feed is left out.

## Import and Table Update

Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped.

## Forecast risk checks follow the close

Plan Assurance pace checks on the forecast overview compare the monthly average of closed months through the loaded close with the monthly average of the remaining forecast months. A September close compares January–September actuals with October–December forecast. January–June versus July–December is a calendar split. It is not the forecast window.

---

## Principles

| # | Rule |
|---|---|
| P1 | Every file / number ties; validations on every change. |
| P2 | All numbers come from data; missing data is **flagged, never filled**. |
| P3 | **Formulas** live only inside the **Forecast engine** (open forecast months) and the **Budget engine** (budget months). When Actuals load for a month, that month becomes Actual in the DW and replaces forecast. **Board / reporting / commentary never run a second formula layer** and never patch Actual. |
| P4 | Income statement (and the three statements as shown) are built from the **GL** / DW Actuals — not a competing summary P&L. |
| P5 | **GL is the only marketing spend source** (6300–6340); marketing tables supply volumes only. |
| P6 | Marketing program Actuals follow **loaded GL / DW** (as-is). Do not scale programs to hit an S&M %. Demo Actuals span **loaded history through the close month** (currently through **July 2026**). |
| P7 | Generated history / gap months must be **flagged as generated** — never presented as books. Prefer not to generate Actuals in the platform at all. |
| P8 | Documented demo anchors that still matter as *history*: **$75M** YE 2025 ARR. **~$30M** cash / EquityAdj-style targeting was demo-data construction / year-end intent — **not** a Board formula. Track residual DW cash plugs in `OPEN_ITEMS.md`. Opening ARR (**$52.0M**) must be documented or flagged (**unconfirmed** completeness). |
| P9 | One PR per item; always add validations; remove dead code. Commentary: **one spine rung = one branch** (`docs/commentary/CURRENT.md`). |
| P10 | Don’t re-litigate settled principles; don’t ask questions answerable from this file + code. |
| P11 | Loads: dry run → report → **backup** (verify) → `--commit`; never chain; never print secrets. |
| P12 | Keep scope to what the platform **reads**; don’t invent subledgers nothing consumes. |
| P13 | Named dollars in commentary **foot**; **other-accounts** = sum of unnamed / sub-threshold parts — never a plug, never “unexplained” as a fake remainder. |
| P14 | Board prose: **no questions** and **no speculative hedges**; owner questions → review queue only. |
| P15 | Commentary climbs one rung at a time; **M1 Campfire floor ≠ product done** (M2 is). |
| P16 | **No formula tax (or any formula fallback) for Actual.** Engines/Board show warehouse/GL as loaded. Missing tax is a **data hole**. Do not write calculated tax into GL/DW to fix UI. |
| P17 | **Close / Actual month = the loaded close.** Do not present unloaded months as Actual (demo: Aug 2026–Feb 2027 not loaded as of 2026-12-07). |
| P18 | Do **not invent operational metrics from accounting ratios** (e.g. MQLs from spend÷CPL). |
| P19 | **The cash walk is the GL.** Every line, for actual, budget, and forecast, is the activity on the GL accounts behind it, and each account sits on one line. Beginning and ending cash are the statement cash. Other liabilities are Other operating and equity is Financing, the same groups as the cash flow statement. No bridge table, payroll register, payout file, or vendor-payment file fills a line. An account with no group is reported as the gap. It is not added to Other operating. |
| P20 | Extra Why context (ops / contract / policy) only when feeds are **loaded and tied**; else review-queue with missing feed id — never invent narrative. |
| P21 | **Forecast engine must generate** the DW outputs Board needs from forecasted bookings / pipeline / quotas (commissions and related). Simpler math is fine; “only consume pre-loaded lines” is not enough. **Post-M2** upgrade — see `OPEN_ITEMS.md`. |
| P22 | **A shown total is the sum of the loaded detail for that subject.** Statements and spend sum the general ledger. ARR sums the contracts open on the month-end date. Each customer's change is this month-end less the last one, the company's saved definitions name the change, and CRM opportunities only check it. Bookings sum the opportunities. Headcount sums the roster. Funnel counts sum the funnel rows. A waterfall, statement pack, or other prepared total is shown only when this system compiled it from that detail and it still equals the detail. A total that was smoothed, filled in to force a tie, copied forward, or typed so a screen would balance is not a source. The platform does not keep a second number to make the first one balance. If the detail is missing, or the prepared total does not equal it, show the gap. |
| P23 | **Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped.** |
| P24 | **GL detail is the actuals source, and the classification is the same every month.** Statements, the cash flow, and the cash forecast read that ledger. A side file does not fill one month. A month that was posted differently is recorded in `OPEN_ITEMS.md`. It is not given a one-month workaround. |
| P25 | **A mismatch is a finding, not a shortcut.** If the cash forecast is zero where the cash flow statement has the activity, if those two tabs disagree, or if ARR customer events are in the wrong waterfall bucket, name it and list it. Do not type a number, split a row, or read another file so the screen looks right. |
| P26 | **Commentary: one section, one subject, one dollar voice.** The opening is one paragraph. ARR stays with ARR. Named dollars foot. Do not repeat a fact in a second section or a second format (`$11.07M` and `$11.07m` are not both allowed in one discussion). |
| P27 | **Our goal is standardization. Not making things work with new sources and pasting over old ones. We need to find the key/core data that we can run our platform on.** We cannot switch sources on a monthly basis, pull from another location to make one of our tabs work. |
| P28 | **One source, the same fields, every month.** Headcount actuals are the payroll register: the people, every closed month. The forecast's people are that register at the close plus the open requisitions, one list for the Forecast Engine, the Budget Engine, and the board. Annual salary, bonus target, commission target, and territory are columns on those two monthly files. No separate employee file is read when there is a register. A saved forecast or budget carries its own people and its own headcount plan, and the two are equal. Payroll dollars are the GL, every month. A column that is filled for one month is not a source for that column. |
| P29 | **If it is not what we want, we do not build it and we do not suggest it.** The chart, the table, and the sentence are one comparison. When they are not, stop and name the comparison. A pull request is only for a result we would stand behind in review. |
| P33 | **A P&L team row is one department and one account.** Engineering and Product stay separate even when the account name is the same. Each department is its own block, with that department's labor total, discretionary total, and department total. The group totals stay at the bottom. Labor rows start with base salaries and wages. Employee benefits and 401(k) sit together. Stock-based compensation is last. A forecast edit stays on the row that was edited. The forecast cell is millions. A forecast discretionary cell stays editable when that month has no GL amount. The cell starts at zero until a value is entered. |
| P34 | **A saved forecast income statement keeps subscription, recurring services, and implementation.** Total revenue is those three lines. A saved row that stored only the total does not put that total on subscription. The open draft rebuilds the three lines from that version's forecast rules when they equal the saved total. If they do not, the split stays blank and the gap is shown. |
| P35 | **A line label links to where the assumption was built. The number opens the records for that month.** Subscription, recurring services, and implementation keep the Services or rate link. Cost of revenue, S&M, R&D, and G&A do not carry a Source tag. Click the amount for the month you want. |
| P36 | **A forecast version is a draft, locked, approved, or loaded.** A draft can be changed, and nothing saves until Save Draft. Lock stops changes, and Unlock allows them again. Approve locks the version and lets it be loaded. Unlocking an approved version clears the approval. Load into warehouse writes the version's own copy, named `Forecast:<id>`, beside every version already in reporting, and the version can never be changed again. Only loaded versions, and the original forecast, can be picked outside the forecast engine. A loaded version can be deleted unless it is in use or a closed month was finalized on it, and only its own copy is removed. Loading does not change the book in use. The budget engine still writes its copy, `Budget:<id>`, on Approve. |
| P37 | **The dropdown in the forecast engine decides what is on screen.** Live is first: actuals to date, the newest opportunities imported, and the forecast in use for the rest. Every saved version follows with its state, then the original forecast. Live and drafts can be changed. Everything else is locked on every tab. A new version starts from what is on screen. The engine reopens on the last pick, and that pick does not change the board's. The original shows its own book, the same as the board. The budget engine reopens on the version last shown or saved there. |
| P38 | **A saved forecast marketing pipeline keeps the GTM MQLs on that version.** The saved rows use the same `marketing_channel` names as the actual marketing pipeline. The previously loaded marketing pipeline file does not replace the counts on that version. A missing MQL stays blank. |
| P39 | **A saved forecast version keeps the full GL on that version.** That includes subscription, implementation, and recurring services, depreciation, interest, tax, department and account operating expense and cost of revenue, and every balance sheet and cash account. Approve and Load write those rows onto the reporting copy. Every income statement row carries its department, account number, account name, account group, and expense type. A save stops, and names the line, when the account rows do not equal the income statement or a field is blank. Approve and Load refuse a version with the same problem. A version already in reporting keeps the copy it has. |
| P40 | **Closed-month commissions are the GL. Forecast months open on that close and roll forward.** Deferred commissions, commission expense, and commissions paid on a closed month are the ledger. Commissions paid are the GL cash line. The next month begins at the prior month's ending balance. The opening runoff is compiled from GL commission activity and the plan amortization months. Open forecast months use the comp plan: past deals keep running off, this forecast's new business and expansion are spread over the plan's months at the plan's rate, and renewals are the plan's rate on the ARR renewing that month. Sales and Customer Success are calculated separately, and those amounts are the commission accounts in the GL and the income statement. The most recently imported plan is used, from its start date. The plan decides capitalize or expense, months, payout delay and payroll tax in both engines, and onboarding answers are only checked against it. A month no plan covers, or a term the plan leaves blank, is named, and the forecast ledger's amount stands. The budget uses the same plan and the same calculation, and its December opening is the forecast in use. A commission schedule, a payout file, or a deferred-commission roll-forward file does not fill a missing cash line. A saved forecast balance sheet keeps those amounts, and Load writes them onto that version's ledger. Board forecast reads that engine ledger. |
| P41 | **Open forecast months on the forecast engine roll the close by the Forecast GL.** The balance sheet and cash flow for those months open on the close balances and continue with Forecast GL activity. Other assets stay on that roll. Each cash-flow month begins at the prior month's ending cash. The reporting copy is not the source for those open months. The income statement for those months comes from the same Forecast GL rows plus that version's own inputs, each counted once. The statements are the sum of the department and account rows. Every edit is measured against that same base ledger and the base requisitions, so a reopened version and a copy of it return the same numbers. |

---

## Guardrails (agent / human failure modes)

| # | Don’t | Do instead |
|---|---|---|
| G1 | Reset / rebuild everything / restore old June close zip | Move forward from current DW + close month |
| G2 | Substitute a new plan for a settled ordered list | Work the settled list / current spine rung |
| G3 | Generate Actuals in the platform | Load Actuals into DW; platform reads DW |
| G4 | Call a transform “copied data” | State **source + transform**; rebased ≠ source |
| G5 | Formula-fill Actual while calling it books | Actual = loaded DW or flagged generated (prefer load) |
| G6 | Invent subledgers the product doesn’t read | Customer-handed inputs the platform consumes |
| G7 | Unrequested long / background agent runs | Stop; ask or stay on current goal |
| G8 | Overwrite named reference artifacts | Leave owner references intact |
| G9 | Invent fill-ins when data is missing | Flag / blank / open item |
| G10 | Multi-goal commentary PRs / jump spine rungs | Only `CURRENT.md` done-when |
| G11 | Patch Neon/GL (e.g. tax) to make UI look right | Leave hole; list in `OPEN_ITEMS.md` |
| G12 | Publish `$X` / dollar-X placeholders in board Why | StandardPackage prose; foot named + other-accounts |
| G13 | Call M1 “the product is done” | M2 product gate closes variance commentary product |
| G14 | Demo paint, cash plugs, SMPL stamps on **real customer** closes | Customer profile + that org’s DW only |
| G15 | Salvage paths that invent numbers | Prefer loaded sources; inventing salvage is debt |
| G16 | Build the statements while a file or an API load is still coming in | Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped. |
| G17 | Switch sources by month, or pull another file so one tab has a number | One core input set. Actuals stay on GL detail. |
| G18 | Give one month its own actuals method, or fill a zero from a side file | Same classification as every other month. Record the break in `OPEN_ITEMS.md`. |
| G19 | Restate a fact in a second commentary section, or in a second dollar format | One section, one subject, one voice. |
| G20 | Use a file because one month on it is complete, and leave the other months blank or fill them from somewhere else | The source has to carry the same fields every month. Headcount actuals stay on the payroll register. Payroll dollars stay on the GL. A month missing those fields is a missing load in `OPEN_ITEMS.md`. |
| G21 | Build or suggest a comparison we would not want to review | Stop. Name the comparison first. The people chart is one labor walk from budget to actual (`OPEN_ITEMS.md` D24). Do not put a different walk in the pull request and then decide it was the wrong one. |
| G22 | Park winback in New Business, or show Reactivation from Customer Success reactivation only | Use the movement lines in P30 on the board, both engines, and every saved version. |
| G23 | Let a saved version, or an overview chart, read a different book than the one on screen | Show that version’s own plan and statements. Leave the warehouse book in use until promote. |
| G24 | Fix a line or a version rule and leave the living docs on the old reading | Write the operating rule into `PRINCIPLES.md`, `DECISIONS.md`, and `data/DATA_MAP.md` in the same pass. |
| G25 | Treat `Forecast:<id>` or `Budget:<id>` as a scenario name when writing the approved copy | Read that copy as its own ledger version. `Actual`, `Forecast`, and `Budget` stay the scenario names. |
| G26 | Reopen the forecast or budget engine on the warehouse book after a version was shown or saved in that engine | Open the version last shown or saved in that engine. Leave the board on the book in use until reporting selects another version. |
| G27 | Write a loaded forecast or budget over a version already in reporting | Keep each approved load as its own warehouse version. Reporting selects which version is on screen. |

---

## Related living docs

| Doc | Role |
|---|---|
| [DECISIONS.md](./DECISIONS.md) | Dated decisions |
| [GLOSSARY.md](./GLOSSARY.md) | Shared terms |
| [OPEN_ITEMS.md](./OPEN_ITEMS.md) | Holes and deferred work |
| [DOC_STATUS.md](./DOC_STATUS.md) | Which older docs are current vs stale |
| [data/DATA_MAP.md](./data/DATA_MAP.md) | Feed → DW → surface (starter) |
| [commentary/CURRENT.md](./commentary/CURRENT.md) | Active commentary rung |
| [commentary/SPINE.md](./commentary/SPINE.md) | Commentary program |
