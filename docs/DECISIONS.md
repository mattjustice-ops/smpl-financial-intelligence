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
| 2026-12-09 | The income statement is the journal lines in `gl_actuals`. Checked Jan 2024–Jul 2026: every line equals the journals behind it, including accounts 4000, 4100, and 4200. `actual_revenue_recognition` stays in the warehouse and is not a statement source. | A customer recognition schedule was being read as if it were the books. The click on the 3-statement tab opens the journal, and that journal ties. | Comparing the recognition schedule to the income statement |
| 2026-12-09 | Revenue on the board is the general ledger only. A recognition file is loaded only when it equals that ledger. The July SMPL-actuals recognition file is $7,540,000.00 and the ledger is $7,861,901.89, so it stays out. | Two revenue totals for the same month is not a close. | A recognition schedule, or a billing compilation, standing in for ledger revenue |
| 2026-12-09 | `Actual_invoice_billing_schedule.csv` stays in the close. It is billings and collections. The rows the close engine wrote from it (`compiled:billing_recognition:2026-07`) are not a revenue source. The onboarding list is one job per file in `docs/data/DATA_MAP.md`. | The billing file was named as something to remove. The file is the billing source. The copy the engine wrote is what commentary was reading as customer revenue. | Removing the billing file from the close |
| 2026-12-09 | Revenue by customer is built only from an ERP extract that has customer, item, revenue event, and revenue plan, and that build has to equal the ledger. The ledger loaded now does not have that grain. Leave this data alone. Do not point the revenue tab at it for that cut. | A recognition schedule is not a file a customer sends, and the current journals are not the extract a real customer would give us. | Using July’s customer names, or the billing file, as that schedule |
| 2026-12-09 | Our goal is standardization. Not making things work with new sources and pasting over old ones. We need to find the key/core data that we can run our platform on. We cannot switch sources on a monthly basis, pull from another location to make one of our tabs work. | Implementation and onboarding run on one core input set. Metrics, MD&A, variance commentary, and the detail underneath them come from that set. | A new file or table brought in so one tab has something to show |
| 2026-12-09 | An expense change in the close file carries the payable. July hosting (5000) up $787,034.54 and marketing (6300–6340) down $302,238.56 are on accounts payable by vendor. Accrued expenses (2050) are a liability. A CSV load writes the rows. | The expense edits had no other side, so the balance sheet and cash flow did not tie. Rebuilding the close after every file made a 3,000-row load take an hour. | A cash plug, or compiling the close thirteen times |
| 2026-12-15 | A vendor payment is a debit to accounts payable and a credit to cash. The cash tab reads the general ledger. A vendor-payment file does not decide which lines were paid. July’s payable debits stay in Other until the source has the cash credit. Bills accrued this month are credits to accounts payable. Paying the prior month, inside the term, is the cash credit. | The July Vendors row is $0 and the payable movement is in Other. Relabeling the lines, or reading `Actual_vendor_payments.csv`, would show a payment the cash account does not have. | Using the word “payment,” or a vendor file, to fill the July cash forecast |
| 2026-12-15 | The cash forecast and the cash flow statement use the same general-ledger classification, every month. Financing, vendors, and tax on the cash tab are those GL lines. A zero on the cash tab when the statement shows the activity is a finding (`OPEN_ITEMS.md` D12–D18). Do not type the statement amount onto the tab, and do not give one month a second method. | July financing and July vendors showed $0 while the cash flow statement still had the activity. The two tabs had been allowed to drift. | A display patch, or a July-only classifier, so the cash tab matches the statement |
| 2026-12-15 | ARR waterfall trace: New Business is the new-logo amount. Winback is Reactivation. First-year expansion is Expansion. First-year contraction is Contraction. No-start is Churn. If the customer rows still do not foot the bucket, leave the gap (D19). Do not split new-logo rows to force the tie. | Jan, Apr, May, and Jun were listing the other movements under New Business, so those rows had no customer detail. | Parking winback, first-year expansion, first-year contraction, or no-start inside New Business |
| 2026-12-15 | Executive discussion: one section, one subject, one dollar voice (P26). The opening is one paragraph. ARR movements stay in ARR and retention. Revenue does not restate them. A path comparison uses the same dollar format as the rest of that discussion. | Year-to-date revenue was repeating the ARR path in a second format (`$11.07m` under a section that already said `$11.07M`). | A second writer, or a second money format, inside one discussion |
| 2026-12-16 | If a result is not what we would review, we do not build it and we do not suggest it (P29, G21). The MD&A people chart is one labor walk from budget to the close. One labor budget on the chart and the table. | PR 789 put the saved roster-to-GL bridge on the deck. That was not the walk. | A chart proposed before the comparison is agreed |
| 2026-12-17 | The people chart is four bars: heads, pay rate and mix, taxes and benefits, and variable pay. Both sides are that month’s GL payroll. Headcount is the register against the plan (D24). | The review of 789 asked for those four differences. The roster bars come off the deck. | PR 789 roster bars on the people chart |
| 2026-12-28 | Forecast P&L by team keeps one row per department and account. Engineering Software Tools and Product Software Tools are separate rows. The rows are listed by department, one department and then the next. An edit stays on that row. The forecast cell is millions. | The R&D / Product tab wrote Product over Engineering when the account name matched, so the visible amount was one department and an edit could land on the other. September Product Software Tools is $880.14, and a forecast cell of 0.880 is $880,000. | One row per account name, with the last department kept |
| 2026-12-28 | A saved forecast income statement stores subscription, recurring services, and implementation with total revenue. Showing that version keeps those three lines. A version saved with only the total rebuilds the three lines from that draft's forecast rules when they equal the saved total. If they do not, the lines stay blank. | Q4 Forecast v1 stored October revenue of $8,139,898 and no split, so the Income Statement showed subscription $8.14M and recurring services and implementation $0. The forecast ledger for October has subscription, recurring services, and implementation. | Putting the saved total on subscription when the split was not stored |
| 2026-12-28 | Forecast P&L by team puts each department in its own block. The account name stays in the line column. Each block shows that department's labor total, discretionary total, and department total. The group labor total, discretionary total, and group total stay at the bottom. Forecast amount cells do not carry a Source button. | The department name and a Source button were written onto every account row and beside every forecast amount, so the table was hard to read. | Department and Source written onto the account row and the forecast cell |
| 2026-12-28 | A statement line label links to where the assumption was built. The amount opens the records for that month. Forecast and budget engines follow the same rule as the board. | Source sat beside the line name and always opened the latest actual month, so the Services link was hard to see and the month on screen was not the month that opened. | A Source tag on the line label |
| 2026-12-28 | A forecast discretionary P&L cell stays editable when that month has no GL amount. The cell starts at zero. An entered amount is kept on that department and account. | Product Recruiting showed $0 in October and November and the cell was locked, because those months had no Recruiting row in the forecast GL. | Locking a forecast cell when the month has no GL amount |
| 2026-12-28 | P&L groupings stay on the outstanding list until they follow the customer's loaded departments (W23). The page opens on the statement function. Departments sit under that function, under the customer's own names. A subsidiary, department, or currency filter appears only when the ledger has more than one value. | The current tabs are a fixed department list. A company with offices, two businesses, or department names outside that list cannot be forced into Sales, R&D / Product, and G&A / Support. | A tab for every department, and folding an unknown department into G&A |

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
