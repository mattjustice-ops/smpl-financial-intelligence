# Principles & guardrails

**Status:** Living operating foundation (Part 2 — authored 2026-12-07 from principles-layer pack + owner conflict answers C1–C14 / C6).  
**Authority:** Prefer this file over stale domain docs when they disagree. Update `DOC_STATUS.md` when a doc is refreshed.  
**Open holes:** `OPEN_ITEMS.md`. **Data paths:** `docs/data/DATA_MAP.md`.

---

## Operating model (non-negotiable)

```
GL + base feeds                    →  DW (Actual as loaded)
Forecast engine (forecast months)  →  formulas → writes DW
Budget engine                      →  always formulaic → writes DW
Board / Reporting / Commentary / Close surfaces  →  read DW only
```

- **Close month** = whatever Actuals are loaded for that org (**demo now: July 2026**).
- **Missing data** is flagged or left blank — **never** invented, never hidden behind a formula fallback.
- **Data problems** → document in `OPEN_ITEMS.md` and fix later. **Do not** work around them in the platform.
- **Platform plugs are forbidden.** If a plug lives **in the DW**, leave it for now and list it as future data work; always say **DW vs platform** when calling something a plug.

## Import and Table Update

Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped.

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
