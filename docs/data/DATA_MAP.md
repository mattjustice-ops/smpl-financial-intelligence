# Data map (starter)

**Status:** Starter — settled routes only. Expand as feeds are verified.  
**Rule:** Board / Reporting / Commentary read the **DW**. Engines may formula, then **write DW**.  
**Last updated:** 2026-12-07.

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
| Actual GL detail (customer / demo load) | `gl_actuals` (Actual) | Financial statements, Management P&L, MD&A, Board, marketing **spend** | GL is SoT for booked spend and statement construction |
| Forecast / Budget GL detail | `gl_actuals` and/or `forecast_gl_detail` (as loaded/synced) | Drilldown / engines | Scenario-tagged; not a substitute for Actual books |
| ARR / MRR movements | Opportunities and the subscription book. The waterfall is the compiled schedule | Board ARR, commentary, Forecast/Budget bridges | Show the schedule only when each movement equals the matching deals and the ending equals the contracts open that day. A smoothed or gap-filled waterfall is not the source |
| Marketing volumes (funnel, MQLs, channels) | Marketing / funnel tables | GTM, commentary volumes | **Volumes only** — dollars from GL 6300–6340 |
| Vendor usage meters | Vendor usage marts | CoR bottom-up where metered | Display when loaded; don’t invent usage |
| Customer / product usage (ARR labels, usage revenue, and cost of revenue) | `actual_product_usage`: period × customer × product × meter. Qty, contracted qty, rates, commit, overage, nullable unit cost. No per-user events. | Revenue facts rung after G6. ARR dollars stay on the waterfall. | See OPEN_ITEMS **F8** |
| Workforce roster / HC plan | Roster / headcount plan tables | Board HC, Budget/Forecast HC | One HC source direction; overview uses loaded sources |
| Commission plans / schedules / roll-forwards | `*_commission_plans`, `*_commission_schedule`, `*_deferred_commissions_rollforward` | Budget promote (strong); Forecast (**must generate** post-M2); Board via DW | Actual completeness = data item |
| Cash bridge / CFS mapping | Compiled close schedules + GL classifications | Board cash, tie-outs | GL-led; **no** Other-operating auto-plug |
| Close month setting | `organizations.close_month` | All modules | = loaded Actual close (demo July 2026) |
| Commentary grains / freeze packs | Close insight / freeze artifacts | Board Why, MD&A | Evidence-only; other-accounts foots |

---

## Engine write paths

| Engine | Writes | Board reads |
|---|---|---|
| Close / GL load | Actual GL rows. Schedules are not written here. | Yes — primary Actual path. Import only saves the files or loads data. Table Update is the step that builds the statements, and the screen already says import does not build them. You press Build the statements when the load is finished and the accounts are mapped. |
| Forecast engine | Forecast scenario tables / GL lines for **open months** | Yes — after write to DW. Must also generate commission-related outputs from bookings/pipeline/quotas (**F2** in OPEN_ITEMS) |
| Budget engine | Budget scenario tables including commission schedule + deferred roll-forward | Yes — after write to DW |

---

## Explicit non-sources for Board

- Live recalculation of Actual tax, cash plugs, or MQLs from spend÷CPL
- Marketing channel $ as booked spend
- Summary P&L that disagrees with GL
- Stale typed assumption files presented as books
- rXX seed folder names (historical only)

---

## Gaps to map next (not blocking this starter)

- Exact table list per close-domain CSV name → ORM table (generate from loader registry when prioritized)
- July+ Neon load inventory vs Dec 2023–June history
- Forecast version export manifest (what promote/create writes) — with Forecast commission work
