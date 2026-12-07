"""m2-g2: software / vendor OpEx Why from top counterparties (+ usage when loaded).

Top payees come from flux vendor_spend events already on the section. Usage meters
attach only when ``actual_vendor_usage`` (or budget/forecast twins) has rows for the
period. Material software/hosting moves with neither counterparties nor usage queue
``gl_flux_events`` — never invent a vendor or seats×price story.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.evidence_webs import FEED_GL_FLUX, FEED_VENDOR_USAGE
from app.services.commentary.standard_checks import (
    KIND_HOSTING,
    KIND_SOFTWARE,
    classify_account_kind,
)

VENDOR_OPEX_KINDS = frozenset({KIND_SOFTWARE, KIND_HOSTING})


def is_vendor_opex_label(label: str, *, driver_label: str = "") -> bool:
    return classify_account_kind(label, driver_label=driver_label) in VENDOR_OPEX_KINDS


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def material_vendor_targets(
    lines: list[Any],
    *,
    materiality: float,
) -> list[dict[str, Any]]:
    """Department lines and nested drivers that are software/hosting and material."""
    floor = abs(float(materiality)) if materiality else 0.0
    out: list[dict[str, Any]] = []
    for line in lines or []:
        line_label = str(getattr(line, "label", None) or (line.get("label") if isinstance(line, dict) else "") or "").strip()
        line_var = _num(getattr(line, "variance", None) if not isinstance(line, dict) else line.get("variance"))
        drivers = list(getattr(line, "drivers", None) or (line.get("drivers") if isinstance(line, dict) else []) or [])
        if is_vendor_opex_label(line_label) and line_var is not None and abs(line_var) >= floor:
            out.append(
                {
                    "line_label": line_label,
                    "driver_label": line_label,
                    "variance": line_var,
                    "department": str(getattr(line, "department", None) or (line.get("department") if isinstance(line, dict) else "") or line_label).strip(),
                }
            )
        for driver in drivers:
            if isinstance(driver, dict):
                d_label = str(driver.get("label") or "").strip()
                d_var = _num(driver.get("variance"))
            else:
                d_label = str(getattr(driver, "label", "") or "").strip()
                d_var = _num(getattr(driver, "variance", None))
            if not d_label or d_var is None or abs(d_var) < floor:
                continue
            if not is_vendor_opex_label(d_label, driver_label=line_label):
                continue
            out.append(
                {
                    "line_label": line_label,
                    "driver_label": d_label,
                    "variance": d_var,
                    "department": str(getattr(line, "department", None) or (line.get("department") if isinstance(line, dict) else "") or line_label).strip(),
                }
            )
    return out


def _event_fields(event: Any) -> dict[str, Any]:
    if isinstance(event, dict):
        return event
    return {
        "customer": getattr(event, "customer", "") or "",
        "counterparty": getattr(event, "counterparty", "") or "",
        "amount": getattr(event, "amount", None),
        "account_label": getattr(event, "account_label", "") or "",
        "account_number": getattr(event, "account_number", "") or "",
        "department": getattr(event, "department", "") or "",
        "event_kind": getattr(event, "event_kind", "") or "",
        "bucket": getattr(event, "bucket", "") or "",
    }


def event_matches_vendor_target(event: Any, target: dict[str, Any]) -> bool:
    """True when a flux event is a vendor payee for this software/hosting target."""
    raw = _event_fields(event)
    kind = str(raw.get("event_kind") or "").strip().casefold()
    bucket = str(raw.get("bucket") or "").strip().casefold()
    if kind and kind not in {"vendor_spend", "credit_reversal", ""}:
        if kind == "payroll_batch":
            return False
    if bucket == "payroll":
        return False
    party = str(raw.get("customer") or raw.get("counterparty") or "").strip()
    if not party:
        return False
    acct = f"{raw.get('account_label') or ''} {raw.get('account_number') or ''}".strip()
    driver = str(target.get("driver_label") or "").strip()
    dept = str(target.get("department") or target.get("line_label") or "").strip()
    event_dept = str(raw.get("department") or "").strip()
    # Prefer account-label match to the Software / Cloud Hosting driver.
    if acct and driver:
        if driver.casefold() in acct.casefold() or acct.casefold() in driver.casefold():
            if not event_dept or not dept or event_dept.casefold() == dept.casefold() or dept.casefold() in event_dept.casefold() or event_dept.casefold() in dept.casefold():
                return True
    # Fall back: vendor event on the same department when the account classifies as software/hosting.
    if event_dept and dept and (
        event_dept.casefold() == dept.casefold()
        or dept.casefold() in event_dept.casefold()
        or event_dept.casefold() in dept.casefold()
    ):
        if is_vendor_opex_label(acct or driver, driver_label=driver):
            return True
    return False


def counterparties_for_targets(
    events: list[Any],
    targets: list[dict[str, Any]],
    *,
    cap: int = 5,
) -> list[dict[str, Any]]:
    """Deduped top counterparties (by |amount|) matched to vendor opex targets."""
    matched: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        for event in events or []:
            if not event_matches_vendor_target(event, target):
                continue
            raw = _event_fields(event)
            party = str(raw.get("customer") or raw.get("counterparty") or "").strip()
            amount = _num(raw.get("amount"))
            if not party or amount is None:
                continue
            key = (party.casefold(), str(target.get("driver_label") or "").casefold())
            if key in seen:
                continue
            seen.add(key)
            matched.append(
                {
                    "counterparty": party,
                    "amount": amount,
                    "driver_label": target.get("driver_label"),
                    "department": target.get("department"),
                    "account_label": str(raw.get("account_label") or ""),
                }
            )
    matched.sort(key=lambda row: (-abs(float(row["amount"])), str(row["counterparty"]).casefold()))
    return matched[:cap]


def stamp_vendor_counterparties(parties: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not parties:
        return None
    return {
        "ships": True,
        "status": "pass",
        "counterparties": [
            {
                "counterparty": p["counterparty"],
                "amount": p["amount"],
                "driver_label": p.get("driver_label"),
                "department": p.get("department"),
            }
            for p in parties
        ],
    }


def vendor_usage_for_period(db: Any, org: Any, period: str) -> dict[str, Any] | None:
    """Return a small stamp when usage rows exist for the period; else None."""
    period = (period or "").strip()
    if not period or db is None or org is None:
        return None
    try:
        from app.services.reporting.vendor_usage import build_vendor_usage_payload

        payload = build_vendor_usage_payload(db, org)
    except Exception:
        return None
    scenarios = (payload or {}).get("scenarios") or {}
    rows: list[dict[str, Any]] = []
    for scenario in ("Actual", "Budget", "Forecast"):
        by_period = scenarios.get(scenario) or {}
        rows.extend(list(by_period.get(period) or []))
        if rows:
            break
    if not rows:
        return None
    # Prefer software/hosting-ish accounts when classifiable; otherwise keep any loaded meter.
    kept = [
        row
        for row in rows
        if is_vendor_opex_label(
            str(row.get("account") or ""),
            driver_label=str(row.get("vendor") or row.get("service") or ""),
        )
        or str(row.get("account") or "") in {"5000", "5030", "6410", "6400"}
    ] or list(rows)
    return {
        "ships": True,
        "status": "pass",
        "period": period,
        "row_count": len(kept),
        "vendors": sorted(
            {
                str(row.get("vendor") or "").strip()
                for row in kept
                if str(row.get("vendor") or "").strip()
            }
        )[:8],
    }


def feed_gaps_for_missing_vendor_why(
    targets: list[dict[str, Any]],
    *,
    parties: list[dict[str, Any]],
    usage: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Queue precise feed ids when material software/hosting has no CP and no usage."""
    if usage and usage.get("ships"):
        return []
    covered_drivers = {
        str(p.get("driver_label") or "").strip().casefold()
        for p in parties
        if str(p.get("driver_label") or "").strip()
    }
    gaps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for target in targets:
        driver = str(target.get("driver_label") or "").strip()
        key = driver.casefold()
        if not driver or key in covered_drivers or key in seen:
            continue
        seen.add(key)
        gaps.append(
            {
                "source": FEED_GL_FLUX,
                "amount": abs(float(target.get("variance") or 0)) or None,
                "reason": (
                    f"Need feed '{FEED_GL_FLUX}' (GL flux / txn events) before citing "
                    f"top counterparties for '{driver}'. Do not invent the payee. "
                    f"(Usage feed '{FEED_VENDOR_USAGE}' also absent.)"
                ),
            }
        )
    return gaps
