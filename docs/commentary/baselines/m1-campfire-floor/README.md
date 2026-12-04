# M1 Campfire-floor baseline

Frozen when Milestone 1 closed ([#720](https://github.com/mattjustice-ops/smpl-financial-intelligence/pull/720)).

**Purpose:** Compare M2 commentary against this floor so we can tell if the product is getting better — not just different.

## Contents

| Path | What it is |
|---|---|
| [july_live_why.md](july_live_why.md) | Owner-accepted July Why paste (section + identity bridges) |
| [fixtures/](fixtures/) | Deterministic StandardPackage paragraphs for July + Close B gate fixtures |
| [identity_bridges_mda.txt](identity_bridges_mda.txt) | MDA `_paragraph` identity-bridge voice samples |
| [MANIFEST.json](MANIFEST.json) | Fixture metadata (period, section_id, sizes) |

Gate automation that must stay green: `backend/tests/test_m1_campfire_gate.py`.

## How to compare during M2

1. Keep board prose at least as good as `july_live_why.md` (voice, foot, no questions).
2. Re-freeze fixture paragraphs after writer changes:

```bash
cd backend
.venv312/Scripts/python.exe scripts/freeze_m1_campfire_baseline.py
```

3. Diff `fixtures/*.txt` and `identity_bridges_mda.txt`. Regressions in honesty/voice fail the climb; deeper Why on major moves (with attached webs) is progress.
4. Do **not** treat missing HC / volume×mix here as an M1 gap — that is `spine/m2-g1-labor-why` and later rungs.

## Explicitly out of this baseline

- Evidence webs / ops-contract-policy layers
- Headcount +/− or volume × rate × mix on labor
- Matching CoR dept nesting on every IS identity line
