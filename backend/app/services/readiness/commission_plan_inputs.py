"""Commission inputs for the planning engines (ASC 340-40), read from loaded data only.

- Policy: onboarding answers 7.14–7.20, read-only, with the Commission Policy Gate status and the
  readiness checks of those answers against the books.
- Plans: each plan's opportunity type, capitalize flag, amortization months and base rate from the most
  recently imported ``*_commission_plans`` file, with its import day and start month (``plan_schedule``).
  The Forecast engine uses these rates.
- Renewals: ARR up for renewal by month from ``forecast_renewal_pipeline``, the base for renewal commissions.
- Rates: trailing 12 months of loaded commission payouts, payouts ÷ commission base, by opportunity type.
  A plan base rate is used only when that opportunity type has no loaded payout rate.
- Opening layer: capitalized payouts through ``as_of``, amortized straight-line from the payout month
  with cumulative amortization rounded half-up to the cent. The compiled balance is checked against
  the close GL deferred commissions. A commission schedule or a deferred-commission roll-forward file
  is not a source.
- Returns (7.21–7.24): how customers back after cancelling or a pause and expansion after a contraction are
  paid, the share of returned / expansion ARR above the customer's prior level measured from the customer ARR history
  (``actual_customer_arr_history``; CRM opportunities when it isn't loaded), and what the loaded payouts
  did with Reactivation opportunities.
- Clawbacks (7.41–7.42): the clawback window and amount recovered, checked against each plan's
  ``clawback_window_months`` and the loaded ``actual_commission_clawbacks`` rows.
- Sales plan (7.25–7.29): expected attainment, quota credit, attainment period, expansion owner and variable
  pay, checked against the loaded quotas, opportunities, payouts and employees (``sales_plan_inputs.py``).
- Sales team at ``as_of`` (the forecast year end the budget opens from): heads by territory and role,
  quotas, ramp curves, commission targets and attainment (``sales_team_inputs.py``).

Nothing is filled in: a missing table or field is reported in ``missing``.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.services.reporting.period_utils import period_range, to_period

CENT = Decimal("0.01")
ZERO = Decimal("0")


def _cents(amount: Decimal) -> Decimal:
    """Half-up cent, the same rounding the loaded roll-forward uses."""
    return amount.quantize(CENT, ROUND_HALF_UP)
COMMISSION_QUESTIONS = ("7.14", "7.15", "7.16", "7.17", "7.18", "7.19", "7.20")
RETURN_QUESTIONS = ("7.21", "7.22", "7.23", "7.24")
CLAWBACK_QUESTIONS = ("7.41", "7.42")
AMOUNT_LABEL = {"full": "full", "prorated": "prorated over the clawback window",
                "prorated_term": "prorated over the contract term"}
CLAWED_BACK, WRITTEN_DOWN = "clawed back", "written down"
OPPORTUNITY_TYPES = {
    "new business": "new_business", "new_business": "new_business", "new": "new_business",
    "expansion": "expansion", "upsell": "expansion",
    "renewal": "renewal",
}


def _num(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation:
        return None


def _months(value: Any) -> int | None:
    n = _num(value)
    return int(n) if n is not None and n == n.to_integral_value() else None


def _flag(value: Any) -> bool | None:
    s = str(value or "").strip().lower()
    return True if s in ("y", "yes", "true", "1") else False if s in ("n", "no", "false", "0") else None


def _padd(period: str, n: int) -> str:
    i = int(period[:4]) * 12 + int(period[5:7]) - 1 + n
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def _age(through: str, paid: str) -> int:
    return (int(through[:4]) - int(paid[:4])) * 12 + int(through[5:7]) - int(paid[5:7]) + 1


def cumulative_amortization(cohorts: dict[str, list[tuple[Decimal, int]]], through: str) -> Decimal:
    """Straight-line from the payout month (that month carries 1/n), rounded to the cent on the total."""
    total = ZERO
    for paid, layers in cohorts.items():
        age = _age(through, paid)
        if age <= 0:
            continue
        for amount, n in layers:
            total += amount * min(age, n) / n
    return _cents(total)


def opening_layer(cohorts: dict[str, list[tuple[Decimal, int]]], as_of: str) -> dict[str, Any]:
    """Balance, current portion and month-by-month runoff after ``as_of`` of cohorts paid through ``as_of``."""
    paid = {p: layers for p, layers in cohorts.items() if p <= as_of}
    if not paid:
        return {"balance": 0.0, "current_portion": 0.0, "noncurrent_portion": 0.0, "runoff": []}
    capitalized = _cents(sum((a for layers in paid.values() for a, _ in layers), ZERO))
    at = cumulative_amortization(paid, as_of)
    balance = capitalized - at
    horizon = max(n - _age(as_of, p) for p, layers in paid.items() for _, n in layers)
    runoff = []
    prev = at
    for k in range(1, max(horizon, 0) + 1):
        period = _padd(as_of, k)
        cum = cumulative_amortization(paid, period)
        runoff.append({"period": period, "amortization": float(cum - prev)})
        prev = cum
    current = cumulative_amortization(paid, _padd(as_of, 12)) - at
    return {
        "balance": float(balance),
        "current_portion": float(current),
        "noncurrent_portion": float(balance - current),
        "runoff": runoff,
    }


def clawback_removals(rows: list[dict[str, Any]], plans: dict[str, dict[str, Any]],
                      missing: list[str]) -> dict[str, list[tuple[Decimal, int]]]:
    """Negative cohort layers for capitalized commissions taken off the books by a clawback or write-down.

    The commission paid ``A`` was capitalized in its payout month (booked period + the plan's payout lag) over the
    plan's ``n`` months. From the removal month, the unamortized ``A × (n − k) / n`` (``k`` months amortized)
    runs off negatively over the ``n − k`` months left, so the original layer stops amortizing and its balance is
    zero. The loaded ``amortized_before_removal`` / ``unamortized_removed`` must agree to the cent, and the
    removal is the booked ``unamortized_removed``; a row that can't be placed or doesn't agree is reported in
    ``missing`` and not removed.
    """
    out: dict[str, list[tuple[Decimal, int]]] = defaultdict(list)
    for r in rows:
        who = f"actual_commission_clawbacks {r.get('customer_id')}"
        plan = plans.get(str(r.get("plan_id") or ""))
        if plan is not None and plan.get("capitalize") is False:
            continue
        paid, booked = _num(r.get("commission_paid")), str(r.get("booked_period") or "").strip()
        n = plan and plan.get("amortization_months")
        lag = plan and plan.get("payout_lag_months")
        if plan is None or not n or lag is None or paid is None or not booked:
            missing.append(f"{who}: needs a capitalized plan with amortization months and payout lag, the "
                           f"commission paid and the booked period to come off the commission schedule")
            continue
        removed_at = to_period(str(r["period"]))
        k = _age(removed_at, _padd(to_period(booked), lag)) - 1
        if k < 0 or k >= n:
            continue
        amortized = _cents(paid * k / n)
        # The books store the unamortized as the paid amount minus that cent, so the two add back to the commission.
        unamortized = paid - amortized
        expected = {"amortized_before_removal": amortized, "unamortized_removed": unamortized}
        off = [f"{field} {loaded:,.2f} vs {expected[field]:,.2f}"
               for field, loaded in ((field, _num(r.get(field))) for field in expected)
               if loaded is not None and abs(loaded - expected[field]) >= CENT]
        if off:
            missing.append(f"{who}: {'; '.join(off)} on the {n}-month schedule; not taken off the schedule")
            continue
        booked_off = _num(r.get("unamortized_removed"))
        out[removed_at].append((-(booked_off if booked_off is not None else unamortized), n - k))
    return out


def _rows(db: Session, table: str, org_id: uuid.UUID) -> list[dict[str, Any]] | None:
    from app.services.dashboard.query_utils import fetch_table_rows, table_exists

    if not table_exists(db, table):
        return None
    return fetch_table_rows(db, table, org_id)


PLAN_TABLES = ("forecast_commission_plans", "actual_commission_plans")
PLAN_START_FIELDS = ("effective_date", "effective_from", "effective_start_date", "start_date")


def _loaded_at(rows: list[dict[str, Any]]) -> str:
    return max((str(r.get("created_at") or "") for r in rows), default="")


def _current_plan_rows(db: Session, org_id: uuid.UUID) -> tuple[str | None, list[dict[str, Any]]]:
    """The most recently imported comp plan file. An import replaces the earlier rows in its table."""
    held = [(table, rows) for table in PLAN_TABLES if (rows := _rows(db, table, org_id))]
    if not held:
        return None, []
    newest = max(_loaded_at(rows) for _, rows in held)
    return next((table, rows) for table, rows in held if _loaded_at(rows) == newest)


def plan_schedule(db: Session, org_id: uuid.UUID, missing: list[str]) -> list[dict[str, Any]]:
    """Every row of the comp plan in use, with the month it starts and the day it was imported.

    A file can carry the old and the new terms of one plan, told apart by the start date. A row with no
    start date covers every open month.
    """
    table, rows = _current_plan_rows(db, org_id)
    if table is None:
        missing.append("No forecast_commission_plans or actual_commission_plans rows")
        return []
    out = []
    for r in rows:
        plan_id = str(r.get("plan_id") or "").strip()
        if not plan_id:
            continue
        raw_type = str(r.get("eligible_opportunity_type") or "").strip().lower()
        rate = _num(r.get("base_commission_rate"))
        start = next((str(r[k]).strip() for k in PLAN_START_FIELDS if str(r.get(k) or "").strip()), None)
        try:
            effective_from = to_period(start) if start else None
        except (TypeError, ValueError):
            missing.append(f"{table}: plan {plan_id} start date {start} is not a date; the row is not used")
            continue
        out.append({
            "plan_id": plan_id,
            "role": r.get("role"),
            "opportunity_type": OPPORTUNITY_TYPES.get(raw_type),
            "capitalize": _flag(r.get("capitalize")),
            "amortization_months": _months(r.get("amortization_months")),
            "payout_lag_months": _months(r.get("payout_lag_months")),
            "capitalize_payroll_taxes": _flag(r.get("capitalize_payroll_taxes")),
            "clawback_window_months": _months(r.get("clawback_window_months")),
            "base_commission_rate": float(rate) if rate is not None else None,
            "source_table": table,
            "effective_from": effective_from,
            "loaded_at": str(r.get("created_at"))[:10] if r.get("created_at") else None,
        })
        if out[-1]["opportunity_type"] is None:
            missing.append(f"{table}: plan {plan_id} has no recognized eligible_opportunity_type ({raw_type or 'blank'})")
    return out


def _plans(schedule: list[dict[str, Any]], as_of: str) -> dict[str, dict[str, Any]]:
    """Each plan's terms in force at ``as_of``; a plan that starts later keeps its first terms."""
    plans: dict[str, dict[str, Any]] = {}
    for row in sorted(schedule, key=lambda r: r["effective_from"] or ""):
        if row["plan_id"] not in plans or (row["effective_from"] or "") <= as_of:
            plans[row["plan_id"]] = row
    return plans


def renewing_arr(db: Session, org_id: uuid.UUID, as_of: str) -> dict[str, dict[str, float]]:
    """ARR up for renewal in each month after ``as_of``, and the same weighted by renewal probability."""
    out: dict[str, dict[str, Decimal]] = {}
    for r in _rows(db, "forecast_renewal_pipeline", org_id) or []:
        when = r.get("renewal_period") or r.get("renewal_due_date")
        arr, chance = _num(r.get("renewal_arr")), _num(r.get("renewal_probability"))
        if not when or arr is None or chance is None or to_period(str(when)) <= as_of:
            continue
        month = out.setdefault(to_period(str(when)), {"arr": ZERO, "weighted": ZERO, "count": ZERO})
        month["arr"] += arr
        month["weighted"] += arr * (chance / 100 if chance > 1 else chance)
        month["count"] += 1
    return {p: {k: float(v) for k, v in m.items()} for p, m in sorted(out.items())}


def _payout_rows(
    db: Session,
    org_id: uuid.UUID,
    as_of: str,
    missing: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Actual commission payouts and renewal commissions through ``as_of``.

    Closed-month commissions on the statements are the GL. These payout rows are
    the cash detail and the capitalized cohorts. A commission schedule or a
    deferred-commission roll-forward file is not read.
    """
    tables: list[str] = []
    rows: list[dict[str, Any]] = []
    payouts = _rows(db, "actual_commission_payouts", org_id)
    if payouts is None:
        missing.append("actual_commission_payouts is not loaded")
    else:
        tables.append("actual_commission_payouts")
        rows.extend(dict(r, period=to_period(str(r["period"])), payout_table="actual_commission_payouts")
                    for r in payouts if r.get("period"))
    renewals = _rows(db, "actual_renewal_commissions", org_id)
    if renewals is None:
        missing.append("actual_renewal_commissions is not loaded")
    else:
        tables.append("actual_renewal_commissions")
        for r in renewals:
            if not r.get("period"):
                continue
            rows.append(dict(
                r,
                period=to_period(str(r["period"])),
                plan_id=str(r.get("plan_id") or "PLAN-RENEWAL"),
                payout_table="actual_renewal_commissions",
            ))
    rows = [r for r in rows if r["period"] <= as_of]
    return rows, tables


def _gl_commission_opening(
    db: Session,
    org: Organization,
    as_of: str,
    amort_months: int,
    missing: list[str],
) -> dict[str, Any] | None:
    """Opening deferred commissions compiled from GL activity and the plan amortization months.

    The first GL commission month is the opening balance. Each later closed month
    capitalizes the deferred-commission change plus Sales Commissions amortization.
    The unamortized balance from before that first month runs off at the close
    month's residual amortization. A roll-forward file is not read.
    """
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    if not table_exists(db, "gl_actuals") or amort_months <= 0:
        return None
    try:
        rows = db.execute(
            text(
                """
                select period, account_number, amount
                from gl_actuals
                where organization_id = :org
                  and lower(version) = 'actual'
                  and account_number in ('1250', '1550', '6200')
                """
            ),
            {"org": str(org.id)},
        ).mappings()
    except Exception:  # noqa: BLE001 — an unreadable ledger leaves the payout path
        db.rollback()
        return None

    by_month: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"dc": ZERO, "amort": ZERO})
    for row in rows:
        if not row.get("period"):
            continue
        period = to_period(row["period"])
        if period > as_of:
            continue
        amount = _num(row.get("amount")) or ZERO
        if str(row.get("account_number")) == "6200":
            by_month[period]["amort"] += amount
        else:
            by_month[period]["dc"] += amount
    if not by_month:
        return None

    periods = sorted(by_month)
    cohorts: dict[str, list[tuple[Decimal, int]]] = defaultdict(list)
    ending = ZERO
    first = periods[0]
    for period in periods:
        ending += by_month[period]["dc"]
        if period == first:
            continue
        capitalized = _cents(by_month[period]["dc"] + by_month[period]["amort"])
        if capitalized < 0:
            missing.append(f"{period}: GL deferred commissions and amortization do not imply a capitalized amount")
            continue
        if capitalized:
            cohorts[period].append((capitalized, amort_months))

    opening = opening_layer(cohorts, as_of)
    gl_balance = _cents(ending)
    residual = gl_balance - Decimal(str(opening["balance"]))
    close_amort = by_month.get(as_of, {}).get("amort", ZERO)
    cohort_amort = ZERO
    for period, layers in cohorts.items():
        age = _age(as_of, period)
        for amount, n in layers:
            if 1 <= age <= n:
                cohort_amort += amount / n
    cohort_amort = _cents(cohort_amort)
    residual_amort = _cents(close_amort - cohort_amort)
    runoff = [dict(row) for row in opening["runoff"]]
    remain = residual if residual > CENT else ZERO
    if remain and residual_amort <= 0:
        missing.append(
            f"{as_of}: GL deferred commissions {float(gl_balance):,.2f} include "
            f"{float(remain):,.2f} from before {first} with no residual amortization"
        )
    elif remain:
        idx = 0
        while remain > CENT:
            period = _padd(as_of, idx + 1)
            take = residual_amort if residual_amort < remain else remain
            if idx < len(runoff):
                runoff[idx]["amortization"] = float(_cents(Decimal(str(runoff[idx]["amortization"])) + take))
            else:
                runoff.append({"period": period, "amortization": float(take)})
            remain -= take
            idx += 1
            if idx > 600:
                break

    current = _cents(sum((Decimal(str(row["amortization"])) for row in runoff[:12]), ZERO))
    if current > gl_balance:
        current = gl_balance
    return {
        "balance": float(gl_balance),
        "current_portion": float(current),
        "noncurrent_portion": float(gl_balance - current),
        "runoff": runoff,
        "as_of": as_of,
        "source_tables": ["gl_actuals"],
        "cohort_months": len(cohorts),
        "first_cohort": min(cohorts) if cohorts else first,
        "amortization_months": [amort_months],
        "complete": True,
        "gl_opening_month": first,
        "residual_before_gl_history": float(residual if residual > 0 else ZERO),
        "clawback_removals": 0,
    }


def _gl_deferred_commissions(db: Session, org: Organization, as_of: str) -> float | None:
    """Close deferred commissions from the GL. None when the ledger cannot be read."""
    try:
        from app.services.reporting.gl_balance_sheet import gl_balance_sheet_and_cash_flow_by_period

        balance, _ = gl_balance_sheet_and_cash_flow_by_period(db, org.id, "actual")
    except Exception:  # noqa: BLE001 — an unreadable ledger leaves the check unstated
        db.rollback()
        return None
    row = balance.get(as_of) or {}
    current = row.get("deferred_commissions_current")
    noncurrent = row.get("deferred_commissions_noncurrent")
    if current is None and noncurrent is None:
        return None
    return float(current or 0) + float(noncurrent or 0)


def _kind(value: Any) -> str:
    return str(value or "").strip().lower()


def customer_return_history(opportunities: list[dict[str, Any]]) -> dict[str, Any]:
    """From CRM opportunity rows: how much returned ARR was above the ARR the customer left with
    (their last Churn row), and how much expansion ARR was above the level before their
    contractions (Contraction rows, or a return below the ARR left with, not yet recovered by later
    expansion).
    """
    order = {"churn": 0, "contraction": 0}
    by_customer: dict[str, list[tuple[str, int, str, Decimal, bool]]] = defaultdict(list)
    for o in opportunities:
        if not o.get("period") or not o.get("customer_id"):
            continue
        kind = _kind(o.get("opportunity_type"))
        won = _kind(o.get("close_status")) == "closed won"
        by_customer[str(o["customer_id"])].append(
            (to_period(str(o["period"])), order.get(kind, 1), kind, _num(o.get("amount_arr")) or ZERO, won))

    returned = with_departure = above_baseline = expansion = expansion_above = ZERO
    returns = returns_with_departure = 0
    for events in by_customer.values():
        left_with: Decimal | None = None
        unrecovered = ZERO
        for _, _, kind, amount, won in sorted(events):
            if kind == "churn":
                left_with, unrecovered = amount, ZERO
            elif kind == "contraction":
                unrecovered += amount
            elif kind == "reactivation" and won:
                returns += 1
                returned += amount
                if left_with is not None:
                    returns_with_departure += 1
                    with_departure += amount
                    above_baseline += max(ZERO, amount - left_with)
                    unrecovered, left_with = max(ZERO, left_with - amount), None
            elif kind == "expansion" and won:
                recovered = min(amount, unrecovered)
                unrecovered -= recovered
                expansion += amount
                expansion_above += amount - recovered
    periods = sorted(to_period(str(o["period"])) for o in opportunities if o.get("period"))
    return {
        "source": "opportunities",
        "from": periods[0] if periods else None,
        "to": periods[-1] if periods else None,
        "reactivation": {
            "count": returns,
            "arr": float(returned),
            "with_departure": returns_with_departure,
            "arr_with_departure": float(with_departure),
            "above_baseline_arr": float(above_baseline),
            "above_baseline_share": float(above_baseline / with_departure) if with_departure else None,
        },
        "expansion": {
            "arr": float(expansion),
            "above_prior_level_arr": float(expansion_above),
            "above_prior_level_share": float(expansion_above / expansion) if expansion else None,
        },
    }


HISTORY_ORDER = {"opening balance": 0, "churn": 1, "pause": 1, "contraction": 2, "reactivation": 3,
                 "new business": 3, "expansion": 4}


def customer_arr_history_returns(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """From the customer ARR history (one row per customer movement): the same measures as
    ``customer_return_history``, with every departure on record. A Churn or Pause row is the ARR the
    customer left with; a Reactivation after a Churn is a return after cancelling (7.21), after a Pause a
    return after a pause (7.22), whatever its line in the ARR waterfall. A return below the ARR left with
    leaves the shortfall for later expansion to recover, like a contraction. New Business after a departure
    (back after the restart window, 4.10) starts the customer over.
    Each return's commissionable ARR is in ``bases`` by opportunity ID.
    """
    by_customer: dict[str, list[tuple[str, int, str, Decimal, Decimal, str]]] = defaultdict(list)
    for r in rows:
        kind = _kind(r.get("movement_type"))
        if not r.get("period") or not r.get("customer_id") or kind not in HISTORY_ORDER:
            continue
        by_customer[str(r["customer_id"])].append(
            (to_period(str(r["period"])), HISTORY_ORDER[kind], kind, abs(_num(r.get("movement_arr")) or ZERO),
             _num(r.get("beginning_arr")) or ZERO, str(r.get("opportunity_id") or "")))

    returned = with_departure = above_baseline = expansion = expansion_above = ZERO
    returns = returns_with_departure = back_as_new = 0
    split = {"churn": [0, ZERO], "pause": [0, ZERO]}
    bases: dict[str, float] = {}
    for events in by_customer.values():
        left_with: Decimal | None = None
        departed = ""
        unrecovered = ZERO
        for _, _, kind, amount, beginning, opp in sorted(events):
            if kind in ("churn", "pause"):
                left_with, departed, unrecovered = beginning, kind, ZERO
            elif kind == "contraction":
                unrecovered += amount
            elif kind == "reactivation":
                returns += 1
                returned += amount
                if left_with is not None:
                    returns_with_departure += 1
                    with_departure += amount
                    split[departed][0] += 1
                    split[departed][1] += amount
                    base = max(ZERO, amount - left_with)
                    above_baseline += base
                    if opp:
                        bases[opp] = float(base)
                    unrecovered, left_with = max(ZERO, left_with - amount), None
            elif kind == "expansion":
                recovered = min(amount, unrecovered)
                unrecovered -= recovered
                expansion += amount
                expansion_above += amount - recovered
                if opp:
                    bases[opp] = float(amount - recovered)
            elif kind == "new business":
                back_as_new += left_with is not None
                left_with, unrecovered = None, ZERO
    periods = sorted(e[0] for events in by_customer.values() for e in events)
    return {
        "source": "customer_arr_history",
        "from": periods[0] if periods else None,
        "to": periods[-1] if periods else None,
        "reactivation": {
            "count": returns,
            "arr": float(returned),
            "with_departure": returns_with_departure,
            "arr_with_departure": float(with_departure),
            "above_baseline_arr": float(above_baseline),
            "above_baseline_share": float(above_baseline / with_departure) if with_departure else None,
            "after_cancelling": {"count": split["churn"][0], "arr": float(split["churn"][1])},
            "after_pause": {"count": split["pause"][0], "arr": float(split["pause"][1])},
            "back_as_new_business": back_as_new,
        },
        "expansion": {
            "arr": float(expansion),
            "above_prior_level_arr": float(expansion_above),
            "above_prior_level_share": float(expansion_above / expansion) if expansion else None,
        },
        "bases": bases,
    }


def _returns(db: Session, org_id: uuid.UUID, answers: dict[str, str], plans: dict[str, dict[str, Any]],
             as_of: str, missing: list[str]) -> dict[str, Any]:
    """Commission policy for customer returns and expansion after contraction (7.21–7.24), the history
    that measures it, what the loaded payouts did, and checks of the answers against those payouts."""
    opps = [o for o in (_rows(db, "actual_opportunities", org_id) or [])
            if o.get("period") and to_period(str(o["period"])) <= as_of]
    arr_history = [r for r in (_rows(db, "actual_customer_arr_history", org_id) or [])
                   if r.get("period") and to_period(str(r["period"])) <= as_of]
    if arr_history:
        history = customer_arr_history_returns(arr_history)
    else:
        if not opps:
            missing.append("Neither actual_customer_arr_history nor actual_opportunities is loaded: returns and "
                           "expansion after contraction can't be measured")
        history = customer_return_history(opps)
    bases = history.pop("bases", {})

    opp_by_id = {str(o.get("opportunity_id")): o for o in opps}
    paid = {"count": 0, "booked_arr": ZERO, "opportunity_arr": ZERO, "base_arr": ZERO, "commission": ZERO,
            "plan_types": set(), "off_policy": 0, "unmatched": 0}
    for p in _rows(db, "actual_commission_payouts", org_id) or []:
        o = opp_by_id.get(str(p.get("opportunity_id")))
        if not o or _kind(o.get("opportunity_type")) != "reactivation":
            continue
        booked = _num(p.get("booked_arr")) or ZERO
        base = _num(p.get("commission_base_arr"))
        base = booked if base is None else base
        paid["count"] += 1
        paid["booked_arr"] += booked
        paid["base_arr"] += base
        paid["opportunity_arr"] += _num(o.get("amount_arr")) or ZERO
        paid["commission"] += _num(p.get("commission_amount")) or ZERO
        plan = plans.get(str(p.get("plan_id") or ""))
        paid["plan_types"].add(plan["opportunity_type"] if plan else None)
        policy_base = bases.get(str(p.get("opportunity_id")))
        if policy_base is None:
            paid["unmatched"] += 1
        elif abs(Decimal(str(policy_base)) - base) >= 1:
            paid["off_policy"] += 1
    rate_types = sorted(t for t in paid["plan_types"] if t)
    practice = {
        "payouts": paid["count"],
        "booked_arr": float(paid["booked_arr"]),
        "commission_base_arr": float(paid["base_arr"]),
        "commission": float(paid["commission"]),
        "paid_on_full_amount": paid["count"] > 0 and abs(paid["base_arr"] - paid["opportunity_arr"]) < 1,
        "paid_above_prior_arr": (paid["count"] > 0 and not paid["off_policy"] and not paid["unmatched"])
        if history["source"] == "customer_arr_history" else None,
        "rate_type": rate_types[0] if len(rate_types) == 1 else None,
    }

    checks: list[dict[str, Any]] = []
    n, amount = practice["payouts"], f"${practice['commission']:,.0f}"
    for q, cid, label in (("7.21", "cancel_returns", "customers back after cancelling"),
                          ("7.22", "pause_returns", "customers back after a pause")):
        a = answers.get(q)
        if a == "not_paid" and n:
            checks.append({"id": f"{cid}_not_paid_vs_payouts", "questions": q, "status": "conflict",
                           "finding": f"{q} says {label} are not paid, but the loaded payouts include {n} commissions "
                                      f"({amount}) on Reactivation opportunities"})
        elif a == "above_prior_arr" and practice["paid_on_full_amount"]:
            checks.append({"id": f"{cid}_above_prior_arr_vs_payouts", "questions": q, "status": "conflict",
                           "finding": f"{q} pays {label} only above the customer's prior ARR, but the {n} loaded "
                                      f"Reactivation payouts ({amount}) were paid on the full returned ARR"})
        elif a == "above_prior_arr" and practice["paid_above_prior_arr"] is False and n:
            checks.append({"id": f"{cid}_above_prior_arr_vs_payouts", "questions": q, "status": "conflict",
                           "finding": f"{q} pays {label} only above the customer's prior ARR, but "
                                      f"{paid['off_policy'] + paid['unmatched']} of the {n} loaded Reactivation payouts "
                                      f"have a commission base that isn't the ARR above the customer's prior level in "
                                      f"the customer ARR history"})
        elif a == "full_amount" and n and not practice["paid_on_full_amount"]:
            checks.append({"id": f"{cid}_full_amount_vs_payouts", "questions": q, "status": "conflict",
                           "finding": f"{q} pays {label} on the full returned ARR, but the {n} loaded Reactivation "
                                      f"payouts ({amount}) were paid on ${practice['commission_base_arr']:,.0f} of "
                                      f"${float(paid['opportunity_arr']):,.0f} returned ARR"})
    rate_answer = answers.get("7.23")
    if rate_answer and practice["rate_type"] and rate_answer != f"{practice['rate_type']}_rate":
        checks.append({"id": "return_rate_vs_payouts", "questions": "7.23", "status": "conflict",
                       "finding": f"7.23 says {rate_answer.replace('_', ' ')}, but the loaded Reactivation payouts "
                                  f"were paid under {practice['rate_type'].replace('_', ' ')} plans"})
    return {
        "answers": {q: answers.get(q) for q in RETURN_QUESTIONS},
        "history": history,
        "loaded_practice": practice,
        "checks": checks,
    }


def clawback_policy(answers: dict[str, str], plans: dict[str, dict[str, Any]],
                    clawbacks: list[dict[str, Any]] | None, missing: list[str],
                    opportunity_terms: dict[str, int] | None = None) -> dict[str, Any]:
    """Clawback policy (7.41 window, 7.42 amount) against each new-business and expansion plan's
    ``clawback_window_months`` and the loaded ``actual_commission_clawbacks`` rows.

    A row is clawed back inside the window (months paid before the customer stopped < window) and written
    down otherwise. Full recovers the commission paid; prorated recovers paid × (window − months paid) / window;
    prorated over the term recovers paid × (term − months paid) / term. The term is the row's
    ``contract_term_months``, else its opportunity's (``opportunity_terms`` by opportunity ID); a row with
    neither is reported in ``missing`` and not checked.
    """
    window_answer, amount_answer = answers.get("7.41"), answers.get("7.42")
    window = 0 if window_answer == "none" else int(window_answer) if window_answer else None
    plan_windows = {p["plan_id"]: p["clawback_window_months"] for p in plans.values()
                    if p["opportunity_type"] in ("new_business", "expansion")}
    rows = clawbacks or []
    clawed = [r for r in rows if _kind(r.get("treatment")) == CLAWED_BACK]
    written = [r for r in rows if _kind(r.get("treatment")) == WRITTEN_DOWN]
    practice = {
        "clawed_back": len(clawed),
        "clawed_back_amount": float(sum((_num(r.get("clawback_amount")) or ZERO for r in clawed), ZERO)),
        "written_down": len(written),
        "written_down_amount": float(sum((_num(r.get("unamortized_removed")) or ZERO for r in written), ZERO)),
    }
    checks: list[dict[str, Any]] = []

    def add(cid: str, questions: str, ok: bool, finding: str) -> None:
        checks.append({"id": cid, "questions": questions, "status": "pass" if ok else "conflict", "finding": finding})

    if window is not None:
        for plan_id, months in sorted(plan_windows.items()):
            if months is None:
                missing.append(f"Commission plan {plan_id} has no clawback_window_months")
        known = {p: m for p, m in plan_windows.items() if m is not None}
        if known:
            off = sorted(f"{p} ({m})" for p, m in known.items() if m != window)
            add("clawback_window_vs_plans", "7.41", not off,
                f"7.41 clawback window {window_answer}; " + (
                    f"plans with a different clawback_window_months: {', '.join(off)}" if off
                    else f"every new-business and expansion plan has {window} months"))
        if clawbacks is None:
            missing.append("actual_commission_clawbacks is not loaded: clawbacks can't be checked against 7.41")
        elif rows:
            wrong = []
            for r in rows:
                paid = _months(r.get("months_paid_before_stop"))
                if paid is None:
                    missing.append(f"actual_commission_clawbacks {r.get('customer_id')}: months_paid_before_stop "
                                   f"is blank")
                    continue
                inside = paid < window
                if (_kind(r.get("treatment")) == CLAWED_BACK) != inside:
                    wrong.append(f"{r.get('customer_id')} {r.get('treatment')} after {paid} months paid")
            policy = "with no clawback" if window == 0 else f"under a {window}-month window"
            add("clawbacks_follow_window", "7.41", not wrong,
                f"{len(clawed)} clawed back and {len(written)} written down {policy}"
                + (f"; outside the policy: {', '.join(wrong)}" if wrong else ""))

    if amount_answer and window and clawed:
        wrong, checked = [], 0
        label = AMOUNT_LABEL.get(amount_answer, amount_answer)
        for r in clawed:
            paid_amount, recovered = _num(r.get("commission_paid")), _num(r.get("clawback_amount"))
            months_paid = _months(r.get("months_paid_before_stop"))
            if paid_amount is None or recovered is None or months_paid is None:
                continue
            if amount_answer == "prorated_term":
                term = _months(r.get("contract_term_months")) or (opportunity_terms or {}).get(
                    str(r.get("opportunity_id") or ""))
                if not term:
                    missing.append(f"actual_commission_clawbacks {r.get('customer_id')}: no contract term on the row "
                                   f"(contract_term_months) or its opportunity, so the 7.42 amount can't be checked")
                    continue
                expected = paid_amount * max(0, term - months_paid) / term
            elif amount_answer == "prorated":
                expected = paid_amount * (window - months_paid) / window
            else:
                expected = paid_amount
            checked += 1
            if abs(recovered - expected.quantize(CENT)) >= 1:
                wrong.append(f"{r.get('customer_id')} recovered {float(recovered):,.2f} of {float(paid_amount):,.2f} "
                             f"paid ({label}: {float(expected):,.2f})")
        if checked:
            add("clawback_amount_vs_policy", "7.42", not wrong,
                f"7.42 says {label}; " + (f"recovered differently: {', '.join(wrong)}" if wrong
                                          else f"{checked} clawbacks recovered {label}"))
    return {
        "answers": {q: answers.get(q) for q in CLAWBACK_QUESTIONS},
        "plan_windows": plan_windows,
        "loaded_practice": practice,
        "checks": checks,
    }


def build_plan_inputs(db: Session, org: Organization, as_of: str) -> dict[str, Any]:
    from app.services.readiness.engine import _normalization_status, commission_policy_checks, normalize_answers
    from app.services.readiness.evidence import build_commission_facts
    from app.services.readiness.service import get_answers

    as_of = to_period(as_of)
    missing: list[str] = []
    row = get_answers(db, org)
    answers = normalize_answers(dict(row.answers) if row else {})
    commission_answers = {q: answers.get(q) for q in COMMISSION_QUESTIONS}
    gate = _normalization_status(answers)["commission_policy"]
    facts = build_commission_facts(db, org)
    policy = {
        "answers": commission_answers,
        "answered": any(v is not None for v in commission_answers.values()),
        "gate_resolved": gate["resolved"],
        "unresolved_questions": gate["unresolved_questions"],
        "checks": commission_policy_checks(answers, facts),
        "checks_as_of": facts.get("as_of"),
    }

    from app.services.readiness.sales_plan_inputs import sales_plan
    from app.services.readiness.sales_team_inputs import sales_team

    schedule = plan_schedule(db, org.id, missing)
    plans = _plans(schedule, as_of)
    returns = _returns(db, org.id, answers, plans, as_of, missing)
    clawback_rows = _rows(db, "actual_commission_clawbacks", org.id)
    if clawback_rows is not None:
        clawback_rows = [r for r in clawback_rows if r.get("period") and to_period(str(r["period"])) <= as_of]
    terms = None
    if answers.get("7.42") == "prorated_term":
        terms = {str(o["opportunity_id"]): t for o in _rows(db, "actual_opportunities", org.id) or []
                 if o.get("opportunity_id") and (t := _months(o.get("contract_term_months")))}
    clawbacks = clawback_policy(answers, plans, clawback_rows, missing, terms)
    sales = sales_plan(db, org.id, answers, as_of)
    team = sales_team(db, org.id, answers, as_of, sales["measured"], close=facts.get("as_of"))
    payouts, tables = _payout_rows(db, org.id, as_of, missing)
    amort_months = [p["amortization_months"] for p in plans.values()
                    if p.get("capitalize") and p.get("amortization_months")]
    window_start = _padd(as_of, 1 - max(amort_months)) if amort_months else as_of
    covered = {r["period"] for r in payouts if r.get("payout_table") == "actual_commission_payouts"}
    gap = [p for p in period_range(window_start, as_of) if p not in covered]
    if gap:
        missing.append(
            f"commission payouts have no rows for {gap[0]}–{gap[-1]}"
            if len(gap) > 1 else f"commission payouts have no rows for {gap[0]}"
        )

    cohorts: dict[str, list[tuple[Decimal, int]]] = defaultdict(list)
    for r in payouts:
        plan = plans.get(str(r.get("plan_id") or ""))
        amount = _num(r.get("commission_amount"))
        if not amount:
            continue
        if plan is None:
            missing.append(f"{r['period']} {r.get('plan_id')}: payout plan is not in the commission plans")
            continue
        if plan.get("capitalize") is False:
            continue
        n = plan.get("amortization_months")
        if not n or n <= 0:
            missing.append(f"{r['period']} {plan['plan_id']}: capitalized {amount} with no amortization months")
            continue
        cohorts[r["period"]].append((amount, n))
    cohort_meta = {
        "cohort_months": len(cohorts),
        "first_cohort": min(cohorts) if cohorts else None,
        "amortization_months": sorted({n for layers in cohorts.values() for _, n in layers}),
        "complete": not gap,
    }
    removals = clawback_removals(clawback_rows or [], plans, missing)
    for period, layers in removals.items():
        cohorts[period].extend(layers)
    opening = opening_layer(cohorts, as_of)
    opening.update({"as_of": as_of, "source_tables": tables, **cohort_meta,
                    "clawback_removals": sum(len(v) for v in removals.values())})
    gl_opening = _gl_commission_opening(
        db, org, as_of, max(amort_months) if amort_months else 0, missing
    )
    if gl_opening is not None:
        opening = gl_opening

    trailing = period_range(_padd(as_of, -11), as_of)
    by_type: dict[str, dict[str, Any]] = {}
    unplanned: set[str] = set()
    for r in payouts:
        if r["period"] not in trailing:
            continue
        plan = plans.get(str(r.get("plan_id") or ""))
        kind = plan and plan["opportunity_type"]
        if not kind:
            unplanned.add(str(r.get("plan_id")))
            continue
        t = by_type.setdefault(kind, {"base": ZERO, "payout": ZERO, "plans": set(), "by_period": defaultdict(Decimal)})
        base = _num(r.get("commission_base_arr"))
        if base is None:
            base = _num(r.get("booked_arr")) or ZERO
        payout = _num(r.get("commission_amount")) or ZERO
        t["base"] += base
        t["payout"] += payout
        t["plans"].add(plan["plan_id"])
        t["by_period"][r["period"]] += base
    for plan_id in sorted(unplanned):
        missing.append(f"Payout plan {plan_id} is not in the commission plans; its payouts are not in any rate")
    rates = {
        kind: {
            "rate": float(t["payout"] / t["base"]) if t["base"] else None,
            "base": float(t["base"]),
            "payout": float(t["payout"]),
            "plans": sorted(t["plans"]),
            "base_by_period": {p: float(v) for p, v in sorted(t["by_period"].items())},
            "source": "payouts",
        }
        for kind, t in by_type.items()
    }
    for plan in plans.values():
        kind = plan.get("opportunity_type")
        if not kind or kind in rates or plan.get("base_commission_rate") is None:
            continue
        rates[kind] = {
            "rate": plan["base_commission_rate"],
            "base": None,
            "payout": None,
            "plans": [plan["plan_id"]],
            "base_by_period": {},
            "source": "plan",
        }

    checks: list[dict[str, Any]] = []
    payroll_tax_rate = None
    from app.services.dashboard.query_utils import table_exists

    if table_exists(db, "gl_actuals"):
        gl_balance = _gl_deferred_commissions(db, org, as_of)
        if gl_balance is None:
            missing.append(f"GL deferred commissions at {as_of} are not loaded")
        else:
            diff = Decimal(str(opening["balance"])) - Decimal(str(gl_balance))
            source = "GL commission activity" if opening.get("source_tables") == ["gl_actuals"] else "Capitalized payouts"
            checks.append({
                "id": "opening_balance_vs_gl",
                "status": "pass" if abs(diff) <= CENT else "conflict",
                "finding": f"{source} at {as_of} {opening['balance']:,.2f} vs "
                           f"GL deferred commissions {gl_balance:,.2f}; difference {float(diff):,.2f}",
            })

    return {
        "organization_id": str(org.id),
        "as_of": as_of,
        "policy": policy,
        "plans": list(plans.values()),
        "plan_schedule": schedule,
        "renewals": renewing_arr(db, org.id, as_of),
        "trailing": {"start": trailing[0], "end": trailing[-1]},
        "rates": rates,
        "payroll_tax_rate": payroll_tax_rate,
        "opening": opening,
        "returns": returns,
        "clawbacks": clawbacks,
        "sales_plan": sales,
        "sales_team": team,
        "checks": checks,
        "missing": missing,
    }
