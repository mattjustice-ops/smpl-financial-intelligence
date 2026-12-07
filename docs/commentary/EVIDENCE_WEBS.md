# Evidence webs (m2-g0)

Registry that maps **feeds** → **driver kinds** commentary may cite beyond the Campfire ledger floor.

**Code:** `backend/app/services/commentary/evidence_webs.py`  
**Rule:** Cite an M2 driver only when its feed is **attached** on the evidence pack. Otherwise queue `kind=missing_feed` with **`feed_id`** — never invent.

Ledger / Campfire-floor Why (`driver=ledger`) does **not** require an extra web.

## Done-when (this rung)

- [x] Registry maps feeds → driver kinds
- [x] `cite_or_queue` / attach path queues precise missing `feed_id`
- [x] Tests in `backend/tests/test_evidence_webs.py`

## m2-g1 labor attach

**Code path:** `_attach_labor_bridge_drivers` in `revenue_rollup.py` loads `compensation_bridges_by_period`, adapts department rows via `department_bridge_as_labor_result`, and calls `apply_labor_bridge_to_section`.

- Ships only when bars foot (`ties` + bar sum ≈ change) → volume/rate/timing drivers + `labor_cost_bridge` stamp on the evidence pack.
- Otherwise queues `source=labor_cost_bridge` / `feed_id=labor_cost_bridge` — never invents HC narrative.

Next: `spine/m2-g2-opex-vendor-why` uses vendor / usage webs (or queues them).
