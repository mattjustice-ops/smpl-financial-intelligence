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

## ARR movement lines

Every surface uses the same lines, every month, including a new forecast year:

| Line | What belongs there |
|---|---|
| New Business | New logo only |
| Expansion | Customer Success expansion and first-year expansion |
| Reactivation | Customer Success reactivation and winback |
| Contraction | Customer Success contraction and first-year contraction |
| Churn | Customer Success churn and no-start |

GRR and NRR stay on the Customer Success book. A saved forecast version shows these same lines. An older draft that stored Customer Success reactivation only is read back onto these lines from that version’s own opportunities. Ending ARR on that version stays the ending saved on it.

## Forecast and budget versions

Show in engine opens that saved copy on the screen. It does not load the warehouse. The board, reporting, and commentary keep reading the forecast or budget already in use until that version is approved and promoted. Save writes that version only. Save on an approved version clears the approval. Promote requires approval. More than one version for the same year can be approved. The latest approval date does not become the book in use.

The overview charts in the forecast engine and the budget engine show the version on screen. Current-year ARR, statements, cash, marketing, MQLs, and headcount follow that version. Closed forecast months stay actuals. Prior years stay loaded history. Budget overview MQLs are the plan MQLs, including a typed channel count.

## Documentation on a consistency fix

When a fix changes how a line, a version, or a comparison is supposed to work, the same pass updates `PRINCIPLES.md`, `DECISIONS.md`, and `data/DATA_MAP.md`. The operating rule is written down before the pull request.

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
| P19 | **Cash bridge is GL-led**; do not auto-plug unexplained cash into Other operating. |
| P20 | Extra Why context (ops / contract / policy) only when feeds are **loaded and tied**; else review-queue with missing feed id — never invent narrative. |
| P21 | **Forecast engine must generate** the DW outputs Board needs from forecasted bookings / pipeline / quotas (commissions and related). Simpler math is fine; “only consume pre-loaded lines” is not enough. **Post-M2** upgrade — see `OPEN_ITEMS.md`. |
| P22 | **A shown total is the sum of the loaded detail for that subject.** Statements and spend sum the general ledger. ARR sums the opportunities and the subscriptions open on the month-end date. Headcount sums the roster. Funnel counts sum the funnel rows. A waterfall, statement pack, or other prepared total is shown only when this system compiled it from that detail and it still equals the detail. A total that was smoothed, filled in to force a tie, copied forward, or typed so a screen would balance is not a source. The platform does not keep a second number to make the first one balance. If the detail is missing, or the prepared total does not equal it, show the gap. |
| P23 | **Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped.** |
| P24 | **GL detail is the actuals source, and the classification is the same every month.** Statements, the cash flow, and the cash forecast read that ledger. A side file does not fill one month. A month that was posted differently is recorded in `OPEN_ITEMS.md`. It is not given a one-month workaround. |
| P25 | **A mismatch is a finding, not a shortcut.** If the cash forecast is zero where the cash flow statement has the activity, if those two tabs disagree, or if ARR customer events are in the wrong waterfall bucket, name it and list it. Do not type a number, split a row, or read another file so the screen looks right. |
| P26 | **Commentary: one section, one subject, one dollar voice.** The opening is one paragraph. ARR stays with ARR. Named dollars foot. Do not repeat a fact in a second section or a second format (`$11.07M` and `$11.07m` are not both allowed in one discussion). |
| P27 | **Our goal is standardization. Not making things work with new sources and pasting over old ones. We need to find the key/core data that we can run our platform on.** We cannot switch sources on a monthly basis, pull from another location to make one of our tabs work. |
| P28 | **One source, the same fields, every month.** Headcount actuals are the payroll register: the people, every closed month. Budget headcount is the budget employee file and the budget headcount plan. Forecast headcount is the forecast employee file and the forecast headcount plan. Payroll dollars are the GL, every month. A column that is filled for one month is not a source for that column. |
| P29 | **If it is not what we want, we do not build it and we do not suggest it.** The chart, the table, and the sentence are one comparison. When they are not, stop and name the comparison. A pull request is only for a result we would stand behind in review. |
| P30 | **ARR movement lines are the same on every surface and every saved version.** New Business is new logo. Winback is Reactivation. First-year expansion is Expansion. First-year contraction is Contraction. No-start is Churn. GRR and NRR stay on Customer Success. |
| P31 | **Show in engine opens that saved version on the screen only.** The board keeps the book already in use until approval and promote. Overview charts follow the version on screen. |
| P32 | **A consistency fix updates the living docs in the same pass.** The operating rule goes in `PRINCIPLES.md`, `DECISIONS.md`, and `data/DATA_MAP.md`. |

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
