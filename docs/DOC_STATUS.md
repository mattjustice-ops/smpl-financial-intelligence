# Documentation status

Which docs are **current**, **needs update**, **historical**, or **archive**.  
Keep older files in the repo (C4); use this file so agents don’t treat stale text as SoT.  
**Living SoT for operations:** [PRINCIPLES.md](./PRINCIPLES.md), [OPEN_ITEMS.md](./OPEN_ITEMS.md), [commentary/CURRENT.md](./commentary/CURRENT.md).

Last verified pass: **2026-12-07** (principles-layer Part 2). **2026-12-15:** principles P24–P27, open items D8–D19, the data map, and the decisions log record GL detail as the actuals source, one method every month, and the discussion shape. **2026-12-28:** P33, P34, P35, P36, P37, P38, the decisions log, and the data map record that a forecast P&L row is one department and one account, each department is its own block with its own totals, labor rows start with base pay and end with stock compensation, a forecast discretionary cell stays editable when that month has no GL amount, a saved forecast income statement keeps subscription, recurring services, and implementation, a saved forecast marketing pipeline keeps the GTM MQLs on that version, a saved forecast version keeps the department and account GL on that version, a line label links to the assumption while the number opens that month's records, approving a saved forecast or budget writes that version's reporting copy beside the versions already in reporting, the forecast and budget engines reopen on the version last shown or saved in that engine, Approve says the version is approved and still not the book in use, Load into warehouse keeps that copy as its own warehouse version, and the forecast engine header names the version on screen. **2026-12-29:** P38, the decisions log, the data map, and the glossary record that forecast MQLs stay on the marketing pipeline channels, the same names as the actual marketing pipeline. P40 records that closed-month commissions are the GL, that commissions paid are the GL cash line, that forecast months open on that close and roll this forecast's bookings, plans, and payouts, and that a commission schedule, a payout file, or a deferred-commission roll-forward file does not fill a missing cash line. The outlook commission book reads the ledger. **2026-12-29:** P39, the decisions log, the data map, and the glossary record that a saved forecast version keeps the full GL, including revenue, depreciation, interest, tax, and every balance sheet and cash account. P41 records that open forecast months on the forecast engine roll the close balance sheet and cash flow by the Forecast GL. **2026-12-30:** P39, P41, the decisions log, the data map, and the glossary record that the engine generates every department and account row in an open month, that the statements are the sum of those rows, and that a version whose rows do not add up cannot be saved, approved, or loaded. P19, the decisions log, the data map, and the glossary record that the cash walk is the GL account activity for actual, budget, and forecast. P41, W26, the decisions log, the data map, and the glossary record that a reopened forecast starts from the base ledger and base requisitions. The decisions log and the data map record that a saved forecast keeps SQLs, opportunities created, and the opportunity snapshot date. P40, the decisions log, the data map, and the glossary record that forecast commissions follow the most recently imported comp plan, by team. W21, the decisions log, the data map, and the glossary record the estimated remaining on contract events. P22, D19, the decisions log, the data map, and the glossary record that contracts write customer ARR and the CRM checks it. The decisions log, the data map, and the glossary record that headcount is read one version at a time and that a saved budget carries its people, requisitions and quotas. P40, the decisions log, the data map, and the glossary record that the comp plan runs commissions in both engines and onboarding answers are checked against it. Dates below are last known git touches where noted — re-verify when editing.

| Status | Meaning |
|---|---|
| **current** | Safe to follow |
| **needs update** | Still useful; drift vs practice — refresh |
| **historical** | Keep for context; not operating SoT |
| **archive** | Superseded; see pointer |

---

## Principles layer (new)

| Path | Status | Notes |
|---|---|---|
| [PRINCIPLES.md](./PRINCIPLES.md) | **current** | Operating foundation |
| [DECISIONS.md](./DECISIONS.md) | **current** | Dated decisions |
| [GLOSSARY.md](./GLOSSARY.md) | **current** | Internal terms |
| [OPEN_ITEMS.md](./OPEN_ITEMS.md) | **current** | Holes + deferred work. **2026-12-28:** W19–W22 record forecast opportunity review, pipeline usability and the ARR gap, entered churn and contraction, and a later what-if on those same inputs. |
| [DOC_STATUS.md](./DOC_STATUS.md) | **current** | This file |
| [data/DATA_MAP.md](./data/DATA_MAP.md) | **current** (starter) | Expand with verified feeds |
| [data/FIELDS.md](./data/FIELDS.md) | **current** (starter) | Expand with schemas |

---

## Commentary program

| Path | Status | Notes |
|---|---|---|
| [commentary/CURRENT.md](./commentary/CURRENT.md) | **current** | Active rung |
| [commentary/SPINE.md](./commentary/SPINE.md) | **current** | M1 done; M2 climb |
| [commentary/CONTEXT_LAYERS.md](./commentary/CONTEXT_LAYERS.md) | **current** | Vocabulary; don’t jump rungs |
| [commentary/gates/](./commentary/gates/) | **current** | M1 green; M2 stub/active |
| [commentary/baselines/m1-campfire-floor/](./commentary/baselines/m1-campfire-floor/) | **current** | M1 freeze |

---

## Domain / finance (docs root)

| Path | Status | Notes |
|---|---|---|
| [Data_Model.md](./Data_Model.md) | **needs update** | C2 — keep; bring to GL/DW/July practice |
| [Forecasting_Assumptions.md](./Forecasting_Assumptions.md) | **needs update** | C3 — engines formula → DW; Board reads DW |
| [REPORTING_ARCHITECTURE.md](./REPORTING_ARCHITECTURE.md) | **needs update** | C4 — GL/close-engine world |
| [Reporting_Logic.md](./Reporting_Logic.md) | **needs update** | Verify vs GL-led reporting |
| [Architecture_Master.md](./Architecture_Master.md) | **needs update** | Still useful overview; refresh boundaries |
| [Close_Process.md](./Close_Process.md) | **needs update** | Align with Close Engine / close month |
| [CUSTOMER_CLOSE_WORKFLOW.md](./CUSTOMER_CLOSE_WORKFLOW.md) | **current** (spec) | Implementation spec — verify vs code when touching close |
| [CUSTOMER_CLOSE_DATA_READINESS.md](./CUSTOMER_CLOSE_DATA_READINESS.md) | **historical** | Superseded alignment brief → Close Workflow |
| [CLOSE_PEAK_WORKLOAD.md](./CLOSE_PEAK_WORKLOAD.md) | **historical** / ops | Peak concurrency strategy; not daily SoT |
| [COMMISSION_CAPITALIZATION_DESIGN.md](./COMMISSION_CAPITALIZATION_DESIGN.md) | **needs update** | C6 — header “nothing built” **stale**; policy still useful |
| [WORKFORCE_ARCHITECTURE.md](./WORKFORCE_ARCHITECTURE.md) | **needs update** | Verify vs uploaded plan / roster SoT |
| [AI_SKILL_PRACTICES.md](./AI_SKILL_PRACTICES.md) | **current** | Agent skill practices |

---

## Product / exec / design

| Path | Status | Notes |
|---|---|---|
| [product/](./product/) | **mixed** | PPI / Budget specs — verify before treating as SoT |
| [design-language/](./design-language/) | **historical** | Untouched since scaffold; still referenced for polish |
| [reference-decks/](./reference-decks/) | **historical** | Visual assets; INDEX is entry |
| [mda-export/](./mda-export/) | **current** (export path) | Quality bar after M2 gate (C14) |
| [BOARD_DECK_HANDOFF.md](./BOARD_DECK_HANDOFF.md) | **needs update** | Newer than peers; still verify |
| EXECUTIVE_* / CFO_OPERATING_SYSTEM_UX / VISUAL_DESIGN_WORKFLOW | **historical** | Scaffold-era |

---

## SOC 2 / compliance

| Path | Status | Notes |
|---|---|---|
| [soc2/PROGRESS.md](./soc2/PROGRESS.md) | **current** | Type I scoreboard |
| [soc2/controls/data_sources_tieout_prompt.md](./soc2/controls/data_sources_tieout_prompt.md) | **needs update** | C13 — still claims authority; June-era Board refs |
| [soc2/controls/](./soc2/controls/) | **mixed** | Refresh with Type I/II prep |
| [SMPL_SOC2_Readiness_Reference_v2.md](./SMPL_SOC2_Readiness_Reference_v2.md) | **current** (readiness ref) | Not a certification claim |
| Policies / evidence / legal under `soc2/` | **mixed** | Living compliance artifacts |

---

## Go-live / ops / marketing / other

| Path | Status | Notes |
|---|---|---|
| `GO_LIVE_*` / DEPLOYMENT / ENVIRONMENTS / integrations | **historical** | Checklists; many steps may be done |
| [marketing/](./marketing/) | **active** | SEO/AIO — out of finance SoT |
| [onboarding/](./onboarding/) | **current** (CS/sales) | Discovery sheets |
| [partners/](./partners/) | **historical** | Maxio prep |
| [video/](./video/) | **historical** | Brand film |
| [archive/](./archive/) | **archive** | Close Peak revs |
| [architecture/](./architecture/) | **historical** | Thin; overlaps Architecture_Master |
| [backend/docs/REPORTING_EXPORT.md](../backend/docs/REPORTING_EXPORT.md) | **needs update** | Cross-link; verify |
| Root README / LOCAL-DEV-START | **historical** | Dev entry; not architecture SoT |
| [README.md](./README.md) (docs index) | **needs update** | Point at principles layer (done in Part 2) |

---

## How to change status

1. Edit the doc.
2. Flip status here + set “last verified” date.
3. If principles change, update `PRINCIPLES.md` / `DECISIONS.md` first.
