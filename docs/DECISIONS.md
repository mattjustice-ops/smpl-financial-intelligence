# Decisions log

Dated product / architecture decisions that bind the platform.  
Supersessions state the reason. Do not delete rows — mark **superseded**.

Source pack: principles-layer handoff Part 1 (2026-10-05→15) + Part 1B (through 2026-12-07) + owner answers C1–C14 / C6.

| Date | Decision | Why | Replaced / note |
|---|---|---|---|
| 2026-10-05 | Three statements from GL everywhere shown | Summary ≠ GL | Summary-driven P&L display |
| 2026-10-06 | Marketing spend = GL 6300–6340 only | Channel $ ≠ books | Channel-table spend as SoT |
| 2026-10-06 | Workforce/payroll from loaded roster + GL (direction) | Typed / tiny roster | Hard-coded HC |
| ~2026-10 | Demo cash story targeted ~**$30M** June (EquityAdj in rebuild) | Demo model / year-end cash intent | Prior higher June cash. **Not** a Board formula rule (C11). Residual DW cash plugs → `OPEN_ITEMS.md` |
| 2026-10-07+ | ASC 340-40 commission capitalization via **data + engines → DW** | GL vs bridge mismatch | Expense-as-paid with no asset. Design doc header “nothing built” is **stale** (C6) |
| 2026-10-14 | Usage meters; CoR bottom-up for metered accounts | End fixed CoR % | Share-of-revenue CoR for those accounts |
| 2026-10-15 | Do **not** restore June 2026 close zip | Old company; bad June GL | Zip as June SoT |
| 2026-10-15 | Continue from then-current rebuild; no full reset | Finish without teardown | Reset proposals |
| 2026-10-15 | Seed **r64** loaded (last clear numbered seed in git) | Continue past r60 | **rXX naming retired** for ongoing SoT (C12) — use org + close month + DW |
| 2026-10-15 | June 2026 close booked from **source ledger** into books where that path ran | Keep month on loaded financials | “Generate June” for that close path |
| 2026-10-16 | Forecast assumptions / operating-model snapshots from Actual / pipeline; forecast files limited to months after close | Kill typed stale plugs | — |
| 2026-10-24 | Board-deck metrics computed once | No second margin / invented ask | — |
| 2026-11-16 | Headcount from uploaded plan (same file board bridge uses) | One HC source | — |
| 2026-11-20 | Real customer closes: no demo paint, cash plugs, or SMPL stamps; identity from company profile | Multi-tenant honesty | — |
| 2026-11-21 | Cash bridge **GL-led**; no Other-operating auto-plug | Mapping honesty | — |
| 2026-11-21 | HC + MQLs from loaded sources; **no invent MQLs from spend÷CPL** | Anti-invent | — |
| 2026-11-19…25 | **July** Actual close spine / ties / packs for demo | Close simulation | “Current close = June” |
| 2026-11-24…12-02 | Commentary: other-accounts foots; five-record standard; no board questions | Campfire-quality Why | — |
| 2026-12-03…04 | Commentary spine + Cursor rule; M1 gate closed; M1 baseline frozen; active M2 climb | Controllable climb | Multi-goal commentary dumps |
| 2026-12-04 | Context layers vocabulary without jumping spine | Honesty before richer Why | — |
| 2026-12-06/07 | **No formula tax** into platform/DW; leave Jan–Jun tax hole; Board = DW only | Owner hard rule | Tax overlays / calculated Actual tax |
| 2026-12-07 | Principles layer Part 2 files are living SoT for agents | Stop re-litigating / shortcuts | Chat-only memory |
| 2026-12-07 | **C1–C14** owner resolutions (see handoff / `PRINCIPLES.md`) | Align docs and practice | Conflicting stale docs |
| 2026-12-07 | Forecast must **generate** commission (etc.) DW outputs from bookings/pipeline/quotas; inventory forecast-version exports; **after M2** | Board needs Forecast-written DW | Forecast-only-as-consumer of preloaded lines |
| 2026-12-07 | SOC2/controls docs to be refreshed for Type I + Type II readiness (~6 months to audit) | Compliance | Stale “authoritative” June-era maps |
| 2026-12-09 | Every surface shows a total only as the sum of the loaded detail (P22). Statements already sum the general ledger. ARR, and any other prepared schedule, follows the same test. | The stored waterfall and the old statement packs had been smoothed and plugged so the screens balanced | Prepared totals as a second set of books |
| 2026-12-09 | Extra ledger batches are folded into the original month. The month total does not change. | Actual, budget, and forecast each had later edits sitting beside the original lines. The board was already adding them. | A second labeled copy of the same month |
| 2026-12-10 | Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped. | A file load was rebuilding ARR, deferred revenue, the cash bridge, and the insight packs before the operator said the load was finished. | Building the close on every CSV and every API load |
| 2026-12-10 | Accrued expenses (2050) are a liability. | The account is already on the file. The balance sheet was dropping that credit, so a file that sums to zero still showed Does not tie. | A formula that invents the other side of a revenue or expense change |
| 2026-12-14 | Board commentary pauses after goal 10. Executive tabs use the reporting sources. The MD&A deck, the variance workbook, and the product gate wait until the climb is picked up. | The board the customer sits in is the commentary product for now. The deck and the workbook are a later leave-behind, not a second story. | Treating G11–G13 as part of the current climb |

## Owner conflict resolutions (2026-12-07) — index

| ID | Ruling (short) |
|---|---|
| C1 | Build principles/guardrails; DW-traced reporting; formulas only in Forecast/Budget engines |
| C2 | Keep and update `Data_Model.md` as living |
| C3 | Engines formula → DW; Board reads DW |
| C4 | Keep old docs; mark status / outstanding via `DOC_STATUS.md` |
| C5 | June was load state; no formula fallbacks that hide holes |
| C6 | Platform=DW; Forecast commission generation post-M2; design doc status stale |
| C7 | No platform plugs; DW plugs deferred + documented |
| C8 | Close month = loaded Actuals (now July) |
| C9 | No tax formula; Board from DW only |
| C10 | Platform does not generate Actuals; Dec 2023–June + July in DW |
| C11 | $30M/EquityAdj = demo-data story; label plugs DW vs platform |
| C12 | Drop ongoing rXX labeling |
| C13 | Update SOC2/controls for impending audit prep |
| C14 | Finish M2 → MD&A export quality in scope after M2 gate |
