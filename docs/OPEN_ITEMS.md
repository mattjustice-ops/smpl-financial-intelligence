# Open items

Living list of holes, deferred work, and known data debt.  
**Rule:** Platform stays honest. Data fixes happen later unless Matt prioritizes them.  
Last updated: **2026-12-14**.

---

## P0 — platform honesty (do not workaround)

| ID | Item | Notes |
|---|---|---|
| O1 | **No Actual tax formula** anywhere that feeds Board/DW | The demo rebuild keeps the loaded tax line and does not calculate one. Board shows GL as loaded. |
| O2 | **No platform plugs** | If something looks plugged, state **DW vs platform**. Fix platform immediately; DW can wait. |
| O3 | Stale docs that still teach the old path | Tracked in `DOC_STATUS.md`; refresh per owner (esp. Data_Model, Forecasting_Assumptions, SOC2 controls map). |

---

## Data holes (document now; fix later)

| ID | Item | Location | Notes |
|---|---|---|---|
| D1 | Income tax is the loaded 7200 line for every month. Do not calculate it. | DW / GL 7200 | Jan 2024–Jun 2026 tax is the dollar amount on account 7200. Account 2300 is the credit, so the statements tie. July 2026 stays its own 7200 amount. Do not recalculate. |
| D2 | Cash / EquityAdj-style targeting residual | DW (demo data construction) | ~$30M was demo/year-end intent. Leave DW for now; list for future source update. |
| D3 | Actual **Aug 2026–Feb 2027** not loaded | DW | Do not present as Actual. |
| D4 | SBC sign / negative display issues | DW / display — **unconfirmed** fix state | Called out Dec 2026 session. |
| D5 | Opening ARR **$52.0M** documentation | Data / docs | Still **unconfirmed** whether documented like $75M. |
| D6 | Commission Actual ASC 340-40 completeness | DW | Budget path richer than Actual verification; no DW audit yet (deferred with Forecast work). |
| D7 | Loan schedule / full asset register completeness | DW | **Unconfirmed** vs journal progress Oct 15. |
| D8 | **Channel pipeline, closed won, and MQLs are loaded for July 2026 only** | DW / `actual_marketing_pipeline` | July is $3.08M pipeline, $914.04k closed won, 348 MQLs, 86 opportunities, across 11 channels. No earlier actual month is in that file. Year-to-date pipeline uses the pipeline waterfall. Do not repeat July's MQLs as the year. |

---

## Product / engine follow-ups

| ID | Item | When |
|---|---|---|
| F1 | Commentary **M2** board climb is paused after goal 10 (`CURRENT.md`). Deck is G11, workbook is G12, gate is G13. | When the climb resumes |
| F2 | **Forecast engine** must **generate** commission (and related) DW outputs from forecasted bookings / pipeline / quotas; simpler OK | **After M2** |
| F3 | Inventory what a **new forecast version** exports/creates into DW | With F2 |
| F4 | Update `COMMISSION_CAPITALIZATION_DESIGN.md` status header (stale “nothing built”) | With DOC_STATUS / Part 2 hygiene |
| F5 | Refresh SOC2/controls data-source docs for Type I + Type II (~6 months to audit) | Compliance track |
| F6 | **MD&A deck is `m2-g11`. Variance workbook is `m2-g12`.** Same sentences as the engine. Board tabs stay G10. No second Why writer. | On those rungs, before `m2-g13` |
| F7 | HC +/− / labor Why **board prose** | `m2-g1` attach/queue is done (#727); `m2-g4` surfaces headcount/hires facts in prose when loaded. Deeper volume×rate×mix labor bars still need footed bridge. |
| F8 | **Revenue facts in Neon before the next customer** | **Schema now. Commentary is `m2-g7-revenue-facts`, after G6.** One Actual table, `actual_product_usage`: period × customer × product × meter. Users are already grouped. Columns: product role (staple or new), qty, prior qty, included qty (contracted level), price rate, overage rate, commit amount, overage amount, and a nullable unit cost plus cost amount. The ARR book is the opportunities and the subscriptions open at month-end. Expansion and contraction are labeled by joining this row (more users of a staple, or adoption of a new product). Usage revenue is commit versus overage. CoR uses the same qty × unit cost only when unit cost is filled in. An average cost spread across the company is not written back onto customers. No demo rows. Budget and Forecast twins only when those engines need them. |
| F9 | **Watch compiled history and put dropped months back** | **Future.** Not this rung. A compiled schedule month can disappear while the source book is still loaded (2026-12-08: FY25 Nov–Dec ending ARR and net new were gone from `actual_mrr_waterfall`; Jan–Oct and the subscription book were intact, and the Dec book still ended at $75M). The Forecast/Budget “missing history” banner only shows after someone opens the page. **Done:** a check notices when a previously complete compiled series loses months, rebuilds those months from the still-loaded source (subscription book for ARR — same compile path, no invented amount), and raises an alert only when the source itself is gone. Do not formula-fill. Do not wait for the customer to report it. |
| F10 | **Problem reporting, resolution, and a help center** | **Future.** Not G8. G8 only lists the gap. Three different breaks, three different fixes. Do not formula-fill. Do not make the customer email us to diagnose and ship a patch. **(1) Edited comment.** The analyst’s own sentence dropped a driver or the line change. The grid already says “Doesn’t tie” and blocks review until that comment cites the number. The analyst fixes the comment. **(2) Engine foot.** Our math: named accounts plus other accounts miss the line, departments miss the section, or two sources for the same dollars disagree (GL compensation vs the payroll register). The customer did not type this. Rewriting the sentence does not fix it. The queue already names the gap and, when we know them, the accounts in neither list. Resolution is correct the source or fix our build once, then every customer gets it. **(3) Missing explanation table.** The dollars are on the books. Compensation, hosting, software, subscription, implementation, or marketing is missing the labor bridge, usage meters, contract, ARR waterfall, funnel, or product usage. The customer loads or corrects that table in the product. The next close cites it. We do not invent the Why. **Done:** one report classifies each item as edited comment, engine foot, or missing feed, with the line and the dollars, visible to the customer and to us across customers. A repeated engine foot is one defect. The help center documents the same three cases so the first two are resolved without us. |
| F11 | **Prepared totals still shown without the detail tie** | The income statement, balance sheet, and cash flow sum `gl_actuals`. Actual ARR on the board, the history block, retention, and the forecast engine's closed months reads `actual_mrr_waterfall`. The close builds that waterfall from the opportunities. Budget and Forecast ARR read their own waterfall files. The outlook does not substitute an embedded demo statement, waterfall, headcount, funnel, pipeline book, or Monte Carlo fit when the live payload is absent. A missing month stays blank. F8 must not treat a waterfall as the ARR book. |
| F12 | **Unmapped actual deal: show the gap and let the user map it** | An actual month that does not tie is a deal, or a subscription, that is not on a named line. The board shows that amount as Unmapped or Tie gap. It does not copy a waterfall or a bridge over the detail. The user opens the record, sets the movement type (new business, expansion, reactivation, contraction, or churn) or the contract dates, and the next refresh reads the row. No warehouse edit to force the tie. The same path is the one in F10 for a missing feed: the customer fixes the source in the product. |

---

## How to add an item

1. Give it an ID and say **platform vs DW**.
2. One line on what “done” means.
3. Do **not** add a platform formula fallback to clear it.
