# Commentary spine — Campfire floor → complete Why product

Variance commentary in the reporting engine that is Why-outcome driven and founded in truth. It is the single source for **Executive Discussion**, **Executive Summary**, the MD&A deck, and the variance workbook.

| Milestone | Meaning |
|---|---|
| **M1** | Campfire-equivalent floor — necessary, not sufficient |
| **M2** | Completed product — desired Why outcome |

**Process:** one goal = one branch. Build only the current rung. Merge (or abandon) before climbing. Full branch set exists from day one so the climb is visible.

**Discussion shape:** one comparison, one opening paragraph, then one section per subject (ARR and customers, retention, revenue, spending and profit, cash, go to market, workforce). A fact lives in one section. ARR movements stay with ARR and retention. Every dollar in that discussion uses one voice. Named dollars foot. A missing feed is left out. The rule is P26 in `docs/PRINCIPLES.md`.

**Active rung:** see [CURRENT.md](CURRENT.md).

**Context layers (vocabulary, not a shortcut):** [CONTEXT_LAYERS.md](CONTEXT_LAYERS.md) — ledger honesty (M1) vs volume/contract/policy layers when feeds exist (M2); account families, chains, link keys. Honesty first; do not jump rungs to use that vocabulary in code.

```mermaid
flowchart TD
  subgraph m1 [Milestone1_CampfireFloor]
    a0[m1_g0_ties]
    a1[m1_g1_coverage]
    a2[m1_g2_gl_level]
    a3[m1_g3_txn_comparison]
    a4[m1_g4_counterparty_tags]
    a5[m1_g5_sentence_patterns]
    a6[m1_g6_direction_honesty]
    a7[m1_g7_campfire_gate]
    a0 --> a1 --> a2 --> a3 --> a4 --> a5 --> a6 --> a7
  end
  subgraph m2 [Milestone2_CompleteWhyProduct]
    b0[m2_g0_evidence_webs]
    b1[m2_g1_labor_why]
    b2[m2_g2_opex_vendor_why]
    b3[m2_g3_revenue_arr_why]
    b4[m2_g4_operational_facts]
    b5[m2_g5_integrity_continuity]
    b6[m2_g6_material_escalation]
    b7[m2_g7_revenue_facts]
    b8[m2_g8_review_queue]
    b9[m2_g9_multi_comparison]
    b10[m2_g10_exec_tabs]
    b11[m2_g11_mda_presentation]
    b12[m2_g12_variance_workbook]
    b13[m2_g13_product_gate]
    b0 --> b1 --> b2 --> b3 --> b4 --> b5 --> b6 --> b7 --> b8 --> b9 --> b10 --> b11 --> b12 --> b13
  end
  m1 --> m2
```

---

## Milestone 1 done-when (Campfire floor)

On **two closes**, income statement first:

1. Flag rule `$10,000 or 10%`: every line that trips either has a comment; every line that trips neither has none.
2. Named pieces + remainder foot the line change exactly.
3. Counterparties are real payees/customers, or an explicit **uncoded** bucket — never department/channel strings as vendors.
4. Transaction labels where they apply: **new / gone / up / down / credit**, with amounts and counts when journals exist.
5. Tags/events nameable across accounts when present.
6. Uncoded / missing mapping is stated, never guessed.
7. Board prose: no questions, no speculative hedges (queue only).
8. Automated Campfire gate green — see [gates/M1_CAMPFIRE_GATE.md](gates/M1_CAMPFIRE_GATE.md). Reference workbook: [reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx](reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx).

Do **not** copy Campfire’s “may reflect…” / “Confirm whether…” hedges into board prose.

## Milestone 2 done-when (completed product)

1. Every material driver on a flagged line has a Why from an attached evidence web, or a precise review-queue item naming the missing feed — never silence, never invention.
2. Compensation/labor, software/vendor OpEx, and subscription/ARR each have a defined Why path that foots.
3. Operational facts appear only when loaded and tied to the dollars.
4. Close vs rewritten-history mismatches are integrity/continuity, not fake ops narrative.
5. Same engine on MoM, budget, and quarter over quarter (forecast and YoY when those comparisons are in the pack).
6. Executive Discussion + Summary consume this commentary only.
7. Product gate green on two closes — see [gates/M2_PRODUCT_GATE.md](gates/M2_PRODUCT_GATE.md).

---

## Milestone 1 branches

| Branch | Goal | Done-when (short) |
|---|---|---|
| `spine/m1-g0-ties` | Numbers foot | Sentences foot; contribution on identity walks; Missing/Tied accepts `$k` and whole dollars. **Done — #704 + #706.** |
| `spine/m1-g1-coverage-materiality` | Coverage `$10k or 10%` | Shared flag; other-accounts = sum of sub-threshold parts; comment XOR silence. **Done — #707.** |
| `spine/m1-g2-gl-working-level` | GL working level | Author at GL (or account×dept); rollups sum upward. **Done — #708.** |
| `spine/m1-g3-txn-comparison` | Transaction comparison | new/gone/up/down/credit + counts; foots by construction. **Done — #709.** |
| `spine/m1-g4-counterparty-tags` | Counterparty + tags | Real payees; blanks→uncoded; tags on flux. **Done — #714.** |
| `spine/m1-g5-sentence-patterns` | Sentence patterns | Finding patterns; driven by / partially offset by; vendors in brackets; section→dept→drivers (no CoA dump). **Done — #717 + #718.** |
| `spine/m1-g6-direction-honesty` | Direction honesty | No false `increased $X to $Y`. **Done — #719.** |
| `spine/m1-g7-campfire-gate` | Campfire gate | Fixture + two-close regression; identity bridges share floor voice. **Done — #720.** M1 floor snapshot: [baselines/m1-campfire-floor/](baselines/m1-campfire-floor/README.md). |

M1 is closed. Goal 11 is done (`m2-g0` … `m2-g11`). Active climb is **`spine/m2-g12-variance-workbook`**. Diff M2 prose against the M1 baseline above.

## Milestone 2 branches

| Branch | Goal | Done-when (short) |
|---|---|---|
| `spine/m2-g0-evidence-webs` | Evidence webs registry | Map feeds → driver kinds; cite only attached webs; else queue with feed id. **Done — registry + missing_feed queue.** |
| `spine/m2-g1-labor-why` | Labor / compensation Why | Bridge bars that foot, or precise queue. **Done — attach from compensation bridges or queue `labor_cost_bridge`.** |
| `spine/m2-g2-opex-vendor-why` | OpEx vendor / software Why | Top counterparties (+ usage when loaded). **Done — stamp CPs / usage or queue `gl_flux_events`.** |
| `spine/m2-g3-revenue-arr-why` | Revenue / ARR / customer Why | ARR foots or clear queue; customers on right lines. **Done — stamp history/waterfall or queue; publish ARR context on subscription.** |
| `spine/m2-g4-operational-facts` | Operational facts | Counts/rates/HC only when loaded and supporting dollars. **Done — stamp ops/HC or queue.** Product usage is the next revenue rung, not a reopen of this one. |
| `spine/m2-g5-integrity-continuity` | Integrity / continuity | Hist vs close mismatches disclosed honestly. **Done — disclose rewritten/compiled history + foot breaks.** |
| `spine/m2-g6-material-escalation` | Material escalation | Material family line cites its web or queues the feed. Every other material line keeps the Campfire txn comment. Immaterial stays silent. **Done — cite attached usage/labor/funnel/counts, else queue.** |
| `spine/m2-g7-revenue-facts` | Revenue facts | Grouped `actual_product_usage` plus loader. Cite quantity, commit vs overage, and unit cost only when loaded. Empty feed queues. No demo rows. **Done — #734.** See F8. |
| `spine/m2-g8-review-queue` | Review queue as product | Missing feeds and tie breaks are a list on the reporting screen. Choosing one opens that line. None of that text is in board prose. The screen does not ask an owner. **Done — #735.** |
| `spine/m2-g9-multi-comparison` | Multi-comparison | Same escalation and webs on MoM, budget, and quarter over quarter. Forecast and YoY use that engine when those comparisons are in the pack. A monthly meter is not pasted onto another window. **Done — #753, #754, #756.** |
| `spine/m2-g10-exec-tabs` | Exec Discussion + Summary | The existing sections keep their layout. The opening is one paragraph, and each section is a short summation of the same loaded facts. **Done — #758, #759, #760, #762.** |
| `spine/m2-g11-mda-presentation` | MD&A presentation | Slides quote the discussion sections. A sentence stays only when its dollars are already on that slide. **Done — #766.** |
| `spine/m2-g12-variance-workbook` | Variance commentary workbook | Excel leave-behind. Same engine, same feet, Campfire-style flux layout. **Active.** |
| `spine/m2-g13-product-gate` | Product acceptance gate | Checklist green on two closes, including the deck and the workbook. **Closes M2.** |

---

The board the customer sits in stays G10. The MD&A deck is G11. The variance workbook is G12. G13 checks all three against two closes.
