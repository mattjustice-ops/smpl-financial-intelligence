"""m2-g7: grouped product usage. One row is period × customer × product × meter.

ARR waterfall dollars stay the book. These rows explain quantity, commit versus
overage, and unit cost only when that cost is stored on the row. An average
cost is not spread back onto customers. No demo rows.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

TABLE = "actual_product_usage"
FEED_PRODUCT_USAGE = "product_usage"
ROLES = frozenset({"staple", "new"})
_RAW_EVENT_KEYS = frozenset({"user_id", "event_id", "event_ts", "event_time"})


class ProductUsageRejected(ValueError):
    """A row is not a grouped meter. Nothing from the batch is written."""


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _text(value: Any) -> str:
    return str(value or "").strip()


def _period(value: Any) -> str:
    text_value = _text(value)
    return text_value[:7] if len(text_value) >= 7 else text_value


def _money(amount: float) -> str:
    sign = "-" if amount < 0 else ""
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000_000) + "m"
    elif abs_amt >= 1_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000) + "k"
    elif abs_amt < 100:
        body = "$" + "{:.2f}".format(abs_amt)
    else:
        body = "$" + "{:.0f}".format(abs_amt)
    return sign + body if amount < 0 else body


def _count(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def normalize_product_usage_row(raw: dict[str, Any], *, period: str | None = None) -> dict[str, Any]:
    """Return one grouped row, or raise ProductUsageRejected."""
    if not isinstance(raw, dict):
        raise ProductUsageRejected("Each product usage row must be a grouped record.")
    for key in _RAW_EVENT_KEYS:
        if _text(raw.get(key)):
            raise ProductUsageRejected(
                "Product usage is grouped by customer and product. Do not load one row per user event."
            )
    row_period = _period(period or raw.get("period"))
    if len(row_period) != 7 or row_period[4] != "-":
        raise ProductUsageRejected("Product usage needs a period as YYYY-MM.")
    customer_id = _text(raw.get("customer_id"))
    customer_name = _text(raw.get("customer_name") or raw.get("customer"))
    if not customer_id and not customer_name:
        raise ProductUsageRejected("Product usage needs a customer id or customer name.")
    product_code = _text(raw.get("product_code"))
    product_name = _text(raw.get("product_name") or raw.get("product"))
    if not product_code and not product_name:
        raise ProductUsageRejected("Product usage needs a product code or product name.")
    meter = _text(raw.get("meter") or raw.get("uom"))
    if not meter:
        raise ProductUsageRejected("Product usage needs a meter (seats, messages, sends).")
    role = _text(raw.get("product_role")).casefold()
    if role and role not in ROLES:
        raise ProductUsageRejected("product_role must be staple, new, or blank.")
    qty = _num(raw.get("qty") if "qty" in raw else raw.get("qty_this_month"))
    qty_prior = _num(raw.get("qty_prior") if "qty_prior" in raw else raw.get("qty_last_month"))
    included = _num(raw.get("included_qty"))
    price_rate = _num(raw.get("price_rate") if "price_rate" in raw else raw.get("rate"))
    overage_rate = _num(raw.get("overage_rate"))
    commit_amount = _num(raw.get("commit_amount"))
    overage_amount = _num(raw.get("overage_amount"))
    unit_cost = _num(raw.get("unit_cost"))
    cost_amount = _num(raw.get("cost_amount"))
    if qty is None and commit_amount is None and overage_amount is None:
        raise ProductUsageRejected("Product usage needs a quantity or a commit or overage amount.")
    if cost_amount is not None and unit_cost is None:
        raise ProductUsageRejected("Cost amount requires a unit cost on the same row. Do not spread an average.")
    if qty is not None and unit_cost is not None and cost_amount is not None:
        expected = qty * unit_cost
        if abs(expected - cost_amount) > 0.05:
            raise ProductUsageRejected("Cost amount does not equal quantity times unit cost.")
    return {
        "period": row_period,
        "customer_id": customer_id,
        "customer_name": customer_name,
        "product_code": product_code,
        "product_name": product_name,
        "product_role": role,
        "meter": meter,
        "qty": qty,
        "qty_prior": qty_prior,
        "included_qty": included,
        "price_rate": price_rate,
        "overage_rate": overage_rate,
        "commit_amount": commit_amount,
        "overage_amount": overage_amount,
        "unit_cost": unit_cost,
        "cost_amount": cost_amount,
    }


def stamp_product_usage(rows: list[dict[str, Any]] | None) -> dict[str, Any]:
    loaded = list(rows or [])
    if not loaded:
        return {"ships": False, "status": "empty", "feed_id": FEED_PRODUCT_USAGE, "rows": []}
    return {"ships": True, "status": "pass", "feed_id": FEED_PRODUCT_USAGE, "rows": loaded}


# A monthly meter matches MoM, and YoY when the other side is the same month last year.
# Budget, forecast, and a quarter or year-to-date window are a different comparison.
_UNMATCHED_WINDOWS = {"qoq", "qtd", "ytd", "budget", "forecast"}


def usage_rows_for_comparison(
    kind: str,
    current: list[dict[str, Any]] | None,
    prior: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Rows this comparison may cite. An unmatched window cites nothing."""
    name = (kind or "mom").strip().lower()
    loaded = [row for row in (current or []) if isinstance(row, dict)]
    if name in _UNMATCHED_WINDOWS:
        return []
    if name == "yoy":
        return _against_prior_period(loaded, [row for row in (prior or []) if isinstance(row, dict)])
    return loaded


def _against_prior_period(
    current: list[dict[str, Any]],
    prior: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """This period's quantity against the comparison period. Drop the row's own prior month."""
    current_groups = _usage_groups(current)
    prior_groups = _usage_groups(prior)
    rows: list[dict[str, Any]] = []
    for key, slot in current_groups.items():
        row: dict[str, Any] = {
            "product_name": slot["product"],
            "product_role": slot["role"],
            "meter": slot["meter"],
        }
        if slot["qty"] is not None:
            row["qty"] = slot["qty"]
        prior_slot = prior_groups.get(key)
        if prior_slot is not None and prior_slot["qty"] is not None:
            row["qty_prior"] = prior_slot["qty"]
        if slot["commit"] is not None:
            row["commit_amount"] = slot["commit"]
        if slot["overage"] is not None:
            row["overage_amount"] = slot["overage"]
        if len(slot["costs"]) == 1:
            row["unit_cost"] = next(iter(slot["costs"]))
            if slot["cost"] is not None:
                row["cost_amount"] = slot["cost"]
        if len(slot["rates"]) == 1:
            row["price_rate"] = next(iter(slot["rates"]))
        rows.append(row)
    return rows


def _usage_groups(rows: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in rows:
        product = _text(raw.get("product_name") or raw.get("product_code")) or "product"
        meter = _text(raw.get("meter")) or "units"
        role = _text(raw.get("product_role")).casefold()
        key = (role, product.casefold(), meter.casefold())
        slot = groups.setdefault(
            key,
            {
                "product": product,
                "meter": meter,
                "role": role,
                "qty": None,
                "commit": None,
                "overage": None,
                "rates": set(),
                "costs": set(),
                "cost": None,
            },
        )
        qty = _num(raw.get("qty"))
        if qty is not None:
            slot["qty"] = qty if slot["qty"] is None else slot["qty"] + qty
        commit = _num(raw.get("commit_amount"))
        if commit is not None:
            slot["commit"] = commit if slot["commit"] is None else slot["commit"] + commit
        overage = _num(raw.get("overage_amount"))
        if overage is not None:
            slot["overage"] = overage if slot["overage"] is None else slot["overage"] + overage
        rate = _num(raw.get("price_rate"))
        if rate is not None:
            slot["rates"].add(round(rate, 6))
        cost = _num(raw.get("unit_cost"))
        amount = _num(raw.get("cost_amount"))
        if cost is not None:
            slot["costs"].add(round(cost, 6))
            if amount is not None:
                slot["cost"] = amount if slot["cost"] is None else slot["cost"] + amount
    return groups


def product_usage_clause(stamp: dict[str, Any] | None, *, side: str = "revenue") -> str:
    """Board sentence from loaded groups. Empty when the feed did not ship.

    Revenue cites quantity, price, commit, and overage. Cost of revenue cites the
    same quantity and the unit cost only when that cost is stored on the row.
    """
    if not isinstance(stamp, dict) or not stamp.get("ships"):
        return ""
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in stamp.get("rows") or []:
        if not isinstance(raw, dict):
            continue
        product = _text(raw.get("product_name") or raw.get("product_code")) or "product"
        meter = _text(raw.get("meter")) or "units"
        role = _text(raw.get("product_role")).casefold()
        key = (role, product.casefold(), meter.casefold())
        bucket = groups.setdefault(
            key,
            {
                "role": role,
                "product": product,
                "meter": meter,
                "qty": 0.0,
                "qty_seen": False,
                "qty_prior": 0.0,
                "prior_seen": False,
                "included": None,
                "commit": None,
                "overage": None,
                "rates": set(),
                "costs": set(),
                "cost_total": None,
            },
        )
        qty = _num(raw.get("qty"))
        if qty is not None:
            bucket["qty"] += qty
            bucket["qty_seen"] = True
        prior = _num(raw.get("qty_prior"))
        if prior is not None:
            bucket["qty_prior"] += prior
            bucket["prior_seen"] = True
        included = _num(raw.get("included_qty"))
        if included is not None:
            bucket["included"] = included if bucket["included"] is None else bucket["included"] + included
        commit = _num(raw.get("commit_amount"))
        if commit is not None:
            bucket["commit"] = commit if bucket["commit"] is None else bucket["commit"] + commit
        overage = _num(raw.get("overage_amount"))
        if overage is not None:
            bucket["overage"] = overage if bucket["overage"] is None else bucket["overage"] + overage
        rate = _num(raw.get("price_rate"))
        if rate is not None:
            bucket["rates"].add(round(rate, 6))
        cost = _num(raw.get("unit_cost"))
        cost_amount = _num(raw.get("cost_amount"))
        if cost is not None:
            bucket["costs"].add(round(cost, 6))
            if cost_amount is not None:
                bucket["cost_total"] = cost_amount if bucket["cost_total"] is None else bucket["cost_total"] + cost_amount

    bits: list[str] = []
    ordered = sorted(groups.values(), key=lambda item: (item["role"] != "staple", item["product"].casefold()))
    for bucket in ordered:
        product = bucket["product"]
        meter = bucket["meter"]
        if bucket["role"] == "new" and bucket["qty_seen"]:
            bit = f"{product} adopted, {_count(bucket['qty'])} {meter}"
        elif bucket["qty_seen"] and bucket["prior_seen"]:
            bit = f"{product} {meter} {_count(bucket['qty_prior'])} to {_count(bucket['qty'])}"
        elif bucket["qty_seen"]:
            bit = f"{product} {meter} {_count(bucket['qty'])}"
        else:
            bit = product
        if side == "cogs":
            if not bucket["costs"] and bucket["cost_total"] is None:
                continue
            if len(bucket["costs"]) == 1:
                bit += ", unit cost " + _money(next(iter(bucket["costs"])))
            if bucket["cost_total"] is not None:
                bit += ", cost " + _money(bucket["cost_total"])
            bits.append(bit)
            continue
        if bucket["included"] is not None:
            bit += f", {_count(bucket['included'])} contracted"
        if len(bucket["rates"]) == 1:
            bit += " at " + _money(next(iter(bucket["rates"])))
        money_bits: list[str] = []
        if bucket["commit"] is not None:
            money_bits.append("commit " + _money(bucket["commit"]))
        if bucket["overage"] is not None:
            money_bits.append("overage " + _money(bucket["overage"]))
        if money_bits:
            bit += ", " + " and ".join(money_bits)
        bits.append(bit)
    if not bits:
        return ""
    return ". ".join(bits) + "."


def _table_exists(db: Any) -> bool:
    try:
        db.execute(text(f"select 1 from {TABLE} limit 1"))
        return True
    except Exception:
        rollback = getattr(db, "rollback", None)
        if callable(rollback):
            try:
                rollback()
            except Exception:
                pass
        return False


def product_usage_for_period(db: Any, org: Any, period: str) -> list[dict[str, Any]]:
    """Read loaded rows. Missing table or a failed read is an empty feed, not a guess."""
    if db is None or org is None:
        return []
    if not _table_exists(db):
        return []
    try:
        result = db.execute(
            text(
                f"""
                select period, customer_id, customer_name, product_code, product_name,
                       product_role, meter, qty, qty_prior, included_qty, price_rate,
                       overage_rate, commit_amount, overage_amount, unit_cost, cost_amount
                from {TABLE}
                where organization_id = :org and period = :period
                order by source_row_number
                """
            ),
            {"org": str(org), "period": _period(period)},
        )
        keys = list(result.keys())
        return [dict(zip(keys, row)) for row in result]
    except Exception:
        rollback = getattr(db, "rollback", None)
        if callable(rollback):
            try:
                rollback()
            except Exception:
                pass
        return []


def replace_product_usage(
    db: Any,
    org: Any,
    period: str,
    rows: list[dict[str, Any]],
    *,
    source_filename: str = "",
) -> int:
    """Replace one period with validated grouped rows. Raises before any write if a row is rejected."""
    row_period = _period(period)
    normalized = [normalize_product_usage_row(row, period=row_period) for row in rows]
    if not _table_exists(db):
        raise ProductUsageRejected(f"{TABLE} is not in the warehouse yet.")
    db.execute(
        text(f"delete from {TABLE} where organization_id = :org and period = :period"),
        {"org": str(org), "period": row_period},
    )
    for index, row in enumerate(normalized, start=1):
        db.execute(
            text(
                f"""
                insert into {TABLE} (
                    organization_id, source_row_number, source_filename, version, period,
                    customer_id, customer_name, product_code, product_name, product_role,
                    meter, qty, qty_prior, included_qty, price_rate, overage_rate,
                    commit_amount, overage_amount, unit_cost, cost_amount
                ) values (
                    :organization_id, :source_row_number, :source_filename, 'Actual', :period,
                    :customer_id, :customer_name, :product_code, :product_name, :product_role,
                    :meter, :qty, :qty_prior, :included_qty, :price_rate, :overage_rate,
                    :commit_amount, :overage_amount, :unit_cost, :cost_amount
                )
                """
            ),
            {"organization_id": str(org), "source_row_number": index, "source_filename": source_filename, **row},
        )
    commit = getattr(db, "commit", None)
    if callable(commit):
        commit()
    return len(normalized)
