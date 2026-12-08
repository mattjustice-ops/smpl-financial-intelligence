# Context layers for Why (vocabulary + honesty)

Companion to [SPINE.md](SPINE.md). This is **program vocabulary**, not a license to jump rungs.

Honesty is always first: no shortcuts, no invented drivers, no narrative from a feed that is not loaded and tied. Extra context improves prose only when it is present.

Source framing (account families, business chains, engine inputs): Matt’s note *How changes flow through the financials* (Dec 2026). That note is reference vocabulary; implementation still climbs [SPINE.md](SPINE.md) one rung at a time.

---

## The sharp connection

| Layer | What we tell | When |
|---|---|---|
| **Campfire floor (M1)** | The **ledger chain**, honestly: who (or **uncoded**), tags, new/gone/up/down/credit, amounts that foot | Always on flagged lines |
| **Complete Why (M2)** | When volumes, contracts, policies, and link keys are loaded, split *why the ledger moved* into volume vs rate vs terms vs mix vs one-time | Only with attached evidence webs — else precise review-queue, never invention |

M1 does not wait for M2 feeds. M2 does not rewrite M1 honesty rules.

---

## Vocabulary (keep these words)

### 1. Three layers under every number

Any line can move because one of these changed while the others stayed put:

| Layer | Examples |
|---|---|
| **Operational driver** | Users, messages, seats, hours, tokens, tickets |
| **Contract** | Rate card, tiers, minimums, start/end dates |
| **Accounting policy** | Gross vs net, cost classification, capitalization |

Ledger commentary (M1) can be true without naming a layer. Naming a layer in board prose requires that layer’s feed to be loaded and tied (M2).

### 2. Account families (“moves together”)

A **family** is a set of accounts that move together, plus the **identity** that ties them. If the identity does not hold to the cent, that is a **data issue before any story** (same spirit as m1-g0 ties).

Families are listed once under the statement where commentary is usually written; “moves together” names the other statements they touch. A durable catalog of families → feeds is the draft shape of **m2-g0 evidence webs**, not an M1 build.

### 3. Chains (event → entries → knock-ons → where it lands)

| Step | Meaning |
|---|---|
| **Event** | Decision or outside change |
| **First entries** | What is booked right away |
| **Knock-ons** | Accruals that unwind, amortization, allocations, related costs |
| **Where it lands** | Each statement, over time, and the measures |

Chains link: one chain’s outcome can be the next chain’s trigger. **Now / Later** matters (this period vs unwind later). Recurrence/timing questions stay on the **review queue** in M1; two-period footprints deepen in M2.

### 4. Forward vs backward

| Direction | Meaning | Spine home |
|---|---|---|
| **Forward** | An entry found in the data (severance, capitalization, tagged spend) points to the rest of its chain; tell the chain together | M2 evidence webs; shared drivers |
| **Backward** | A change with no obvious cause (opex up, headcount flat) is walked down until the event is found — or queued with the missing feed | M2 webs + review queue; never invent |

### 5. Link keys (join, don’t invent)

Commentary joins on keys the ledger/subledgers already carry, for example:

entry id, reversing flag, tag/project, **counterparty**, employee, asset, contract, payroll run, lease, allocation type.

Blank or unmapped payee → explicit **uncoded** (m1-g4). Missing key → queue with feed id (M2), not a guessed story.

### Mix

Each customer or channel group can hold a steady margin while **blended** margin moves because **share** changed. Mix claims need source/segment facts loaded (M2 operational / revenue webs).

---

## Part 4 inputs — look for on implementation

These are what the engine needs to *see* the layers above. We do **not** invent them; we wire them when available and map them onto webs at M2.

| Input | Holds | Lets commentary say |
|---|---|---|
| Operational volumes | Users, messages, tokens, seats, tickets, hours by month | Volume vs rate |
| Contract terms | Rate cards, tiers, minimums, dates | Rate changes, minimums/shortfalls, renewal timing |
| Accounting policies | Gross/net; where fees/hosting sit; capitalization | Which line a chain lands on |
| Customer source | Direct / partner / marketplace | Mix: margin by source |
| External event calendar | Dated events (seasonality, one-offs) | One-time/seasonal vs trend |
| Link keys on transactions | Counterparty, tag, entry id, employee, contract, … | Connect a chain across accounts and departments |

Until an input is loaded and tied, board prose stays on the ledger floor (or queue). No workaround narratives.

---

## How this sits on the spine

| Idea | Consumed by (do not build early) |
|---|---|
| Ties / identities first | m1-g0, gates |
| Ledger grain, txn labels, uncoded, tags | m1-g2 … m1-g4 |
| Sentence patterns / direction honesty | m1-g5, m1-g6 |
| Campfire gate | m1-g7 |
| Families → feeds (evidence webs) | **m2-g0** — see [EVIDENCE_WEBS.md](EVIDENCE_WEBS.md) |
| Labor / vendor / ARR Why paths | m2-g1 … m2-g3 |
| Volumes/rates only when loaded | **m2-g4** (headcount and other ops) |
| Product qty, commit vs overage, same qty for cost | **m2-g7** after G6. Neon table first. See F8. |
| When ledger comment is enough vs webs must fire | **m2-g6** |
| Missing feed → actionable queue | m2-g8 |

**Rule:** enrich the spine’s *map* here; climb only the active rung in [CURRENT.md](CURRENT.md).
