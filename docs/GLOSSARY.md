# Glossary (internal)

Terms as used by the platform and principles layer.  
**Not** the public marketing Glossary Hub IA (`docs/marketing/`).

| Term | Meaning |
|---|---|
| Actual | Loaded books in the DW for closed months. Not invented; not Board-formula. |
| Budget | Scenario produced by the Budget engine (formulaic) and stored in the DW. |
| Forecast | Scenario for open months produced by the Forecast engine and stored in the DW. When a month loads as Actual, DW Actual replaces that forecast month. |
| Board / Board platform | Actual-facing board and related reporting UI. **Reads DW only.** |
| Close month | Org’s current last Actual month = whatever is loaded (demo: **July 2026**). |
| DW / warehouse | Postgres (Neon) tables the platform reads: GL, statements, schedules, waterfalls, etc. |
| GL / gl_actuals | General ledger detail mart; SoT for statement construction and marketing spend dollars. |
| EquityAdj | Historical demo-rebuild cash/equity adjustment used to hit a cash target — **DW/data construction**, not a Board rule. |
| Formula / plug | Amount not from source detail. **Platform plugs forbidden.** DW plugs = documented data debt. |
| Flagged / generated | Rows/notes that admit non-source construction. Prefer loads over generation for Actual. |
| GL program accounts | Marketing program spend accounts **6300–6340**. |
| other-accounts | In commentary: sum of unnamed / sub-threshold parts that foot the line — never a plug. |
| uncoded | Explicit counterparty bucket when payee is blank — never a guessed vendor. |
| Campfire floor (M1) | Ledger-honest variance commentary bar ($10k or 10%, foot, counterparties, txn labels, no hedges in board prose). |
| Complete Why (M2) | Evidence-web Why for material drivers; else review queue with missing feed id. |
| Evidence web | Attached feed → driver map cited by commentary (m2-g0+). |
| Review queue | Owner questions / missing feeds — never board prose. |
| StandardPackage | Canonical commentary publish shape for board/MDA writers. |
| Tie-out | Checks that numbers foot; failing checks block or flag loads. |
| Usage meters / vendor usage | Unit × unit-cost feeds for metered CoR / related accounts. |
| Waterfall | ARR/MRR or pipeline roll-forward by movement type. New Business is new logo. Winback is Reactivation. First-year expansion is Expansion. First-year contraction is Contraction. No-start is Churn. |
| Book in use | The forecast or budget already loaded in the warehouse. The board reads this book until another approved version is promoted. |
| Saved version | A named forecast or budget copy. Show in engine opens it on the screen only. It is not the book in use until promote. |
| Approval | The reporting gate on a saved version. An approved version can appear on the board dropdown. Approval does not replace the book in use. Save on an approved version clears the approval. |
| Promote | Loads an approved version into the warehouse as the book in use. Promote requires approval. The latest approval date does not promote a version. |
| Movement lines | The ARR waterfall lines in P30. Customer Success columns stay the retention base for GRR and NRR. |
| Close Engine / Table Update / Freeze | Customer close compile → grain/insight packs → month freeze artifacts. |
| CURRENT.md / spine rung | Only active commentary build goal. |
| rXX (r60, r64, …) | **Retired** offline demo-rebuild version tags. Prefer org + close month + DW. |

Update this file when a principle introduces a durable term.
