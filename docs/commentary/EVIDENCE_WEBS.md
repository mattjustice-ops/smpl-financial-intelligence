# Evidence webs (m2-g0)

Registry that maps **feeds** → **driver kinds** commentary may cite beyond the Campfire ledger floor.

**Code:** `backend/app/services/commentary/evidence_webs.py`  
**Rule:** Cite an M2 driver only when its feed is **attached** on the evidence pack. Otherwise queue `kind=missing_feed` with **`feed_id`** — never invent.

Ledger / Campfire-floor Why (`driver=ledger`) does **not** require an extra web.

## Done-when (this rung)

- [x] Registry maps feeds → driver kinds
- [x] `cite_or_queue` / attach path queues precise missing `feed_id`
- [x] Tests in `backend/tests/test_evidence_webs.py`

Next: `spine/m2-g1-labor-why` uses labor bridge / roster webs (or queues them).
