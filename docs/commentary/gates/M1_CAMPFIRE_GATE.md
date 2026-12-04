# Milestone 1 — Campfire quality gate

**Reference:** [../reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx](../reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx)  
Campfire, LLC — Sep 2026 vs Oct 2026. Sheet header threshold: **`$10,000.00 or 10%`**.

**Branch that closes M1:** `spine/m1-g7-campfire-gate`

**Automation:** `backend/tests/test_m1_campfire_gate.py` (helpers in `backend/app/services/commentary/campfire_gate.py`)  
Closes under test: **July** fixtures + **Close B** (Aug) fixtures in `backend/tests/fixtures/commentary/`.

## Checklist (must pass on two of our closes, IS first)

- [x] Coverage XOR: every line that trips `$10k or 10%` has a comment; every line that trips neither has none. *(gate: `check_coverage_xor`)*
- [x] Foot: every comment’s named pieces + remainder add exactly to the line change. *(gate: parent tie_gap + writer foot)*
- [x] Counterparties are real payees/customers, or an explicit **uncoded** bucket (never dept/channel as vendor). *(gate: `check_counterparties`)*
- [x] Transaction findings use new / gone / up / down / credit where the journal feed supports them, with amounts and counts when available. *(gate: `check_txn_findings_when_present`)*
- [x] Tagged/classed events can be named with amount (and count when available). *(covered with txn findings / standard writer)*
- [x] Uncoded / missing mapping is stated, never guessed. *(gate: `check_counterparties`)*
- [x] Board prose contains no questions and no speculative hedges (“may reflect…”, “confirm whether…”). *(gate: `check_prose_board_safe`)*
- [x] Automated regression is green against two closes. *(pytest `test_m1_campfire_gate_*`)*
- [x] Identity / sum lines (GP, OpEx, EBITDA, …) share Campfire-floor **voice** (`$k`, driven by / partly offset by, ending honesty) — not CoR dept depth. *(board `reportParagraph` + MDA `_paragraph`)*

## Campfire patterns to match (quality), not copy (voice)

From the reference workbook, good signals include:

- Ledger-specific names and amounts (e.g. CloudSpire Hosting, Meridian Advisory Group).
- Period comparison language (did not recur; credit/reversal; transaction counts such as 12 vs 34).
- Proportion language tied to amounts (partially offset by; drove the reduction).
- Honest Unknown/uncoded payee callouts.

**Do not** treat Campfire’s speculative hedges or “Confirm whether…” prompts as a feature of our board prose — those belong on the review queue only.

## MVP note

Section detail (Revenue / CoR / S&M / R&D / G&A) may nest departments and drivers. Identity bridges stay one footed sentence in the **same voice**. Depth varies by line kind; companies vary in which lines exist. Milestone 2 deepens major moves.

## Exit

When this checklist is green on two closes, Milestone 1 is closed. Climb to `spine/m2-g0-evidence-webs`.
