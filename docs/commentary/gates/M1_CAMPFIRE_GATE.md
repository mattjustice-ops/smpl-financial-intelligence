# Milestone 1 — Campfire quality gate

**Reference:** [../reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx](../reference/Flux_Analysis_Sep_2026_vs_Oct_2026_Campfire_LLC_USD.xlsx)  
Campfire, LLC — Sep 2026 vs Oct 2026. Sheet header threshold: **`$10,000.00 or 10%`**.

**Branch that closes M1:** `spine/m1-g7-campfire-gate`

## Checklist (must pass on two of our closes, IS first)

- [ ] Coverage XOR: every line that trips `$10k or 10%` has a comment; every line that trips neither has none.
- [ ] Foot: every comment’s named pieces + remainder add exactly to the line change.
- [ ] Counterparties are real payees/customers, or an explicit **uncoded** bucket (never dept/channel as vendor).
- [ ] Transaction findings use new / gone / up / down / credit where the journal feed supports them, with amounts and counts when available.
- [ ] Tagged/classed events can be named with amount (and count when available).
- [ ] Uncoded / missing mapping is stated, never guessed.
- [ ] Board prose contains no questions and no speculative hedges (“may reflect…”, “confirm whether…”).
- [ ] Automated regression (when added under this gate) is green against the Campfire reference patterns and a second close.

## Campfire patterns to match (quality), not copy (voice)

From the reference workbook, good signals include:

- Ledger-specific names and amounts (e.g. CloudSpire Hosting, Meridian Advisory Group).
- Period comparison language (did not recur; credit/reversal; transaction counts such as 12 vs 34).
- Proportion language tied to amounts (partially offset by; drove the reduction).
- Honest Unknown/uncoded payee callouts.

**Do not** treat Campfire’s speculative hedges or “Confirm whether…” prompts as a feature of our board prose — those belong on the review queue only.

## Exit

When this checklist is green on two closes, Milestone 1 is closed. Climb to `spine/m2-g0-evidence-webs`.
