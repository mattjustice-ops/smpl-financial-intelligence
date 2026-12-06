"""Fill Actual GL Tax Expense (7200) from actual_income_statement when GL is $0.

Demo Model historical loads left 7200 at zero while the income-statement pack
carried the provision. The reporting engine is GL-led, so June (and peers)
showed $0 income tax until this sync.

Usage (from backend/):

    .venv312/Scripts/python.exe scripts/sync_gl_tax_from_income_statement.py
    .venv312/Scripts/python.exe scripts/sync_gl_tax_from_income_statement.py --org <uuid>
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_ORG = "8571e520-0687-4516-bdee-379f37c58c1f"


def _load_env() -> None:
    neon = Path(
        r"C:\Users\mattj\.cursor\projects\empty-window\saas-financial-intelligence\frontend\.env.neon-production.local"
    )
    if neon.is_file():
        for line in neon.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    try:
        from scripts.local_db_url import prepare_local_database_env

        prepare_local_database_env()
    except Exception:
        pass


def sync(org: str) -> list[tuple[str, float]]:
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as cx:
        rows = cx.execute(
            text(
                """
                with src as (
                  select period, tax_expense::numeric as tax
                  from actual_income_statement
                  where organization_id = cast(:org as uuid)
                    and tax_expense is not null
                    and abs(tax_expense::numeric) > 0.005
                ),
                tgt as (
                  select g.ctid, s.tax
                  from gl_actuals g
                  join src s on s.period = to_char(g.period, 'YYYY-MM')
                  where g.organization_id = cast(:org as uuid)
                    and lower(g.version) = 'actual'
                    and g.account_number = '7200'
                    and abs(g.amount) < 0.005
                )
                update gl_actuals g
                set amount = t.tax,
                    notes = trim(both ' |' from concat_ws(
                      ' | ',
                      nullif(g.notes, ''),
                      'synced from actual_income_statement.tax_expense'
                    )),
                    updated_at = now()
                from tgt t
                where g.ctid = t.ctid
                returning to_char(g.period, 'YYYY-MM') as period, g.amount::float as amount
                """
            ),
            {"org": org},
        ).fetchall()
    return [(r[0], float(r[1])) for r in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", default=DEFAULT_ORG)
    args = parser.parse_args()
    _load_env()
    updated = sync(args.org)
    print(f"updated {len(updated)} Actual 7200 rows for {args.org}")
    for period, amount in updated:
        print(f"  {period}: {amount:,.2f}")


if __name__ == "__main__":
    main()
