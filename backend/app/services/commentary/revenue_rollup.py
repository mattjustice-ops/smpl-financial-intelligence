"""Revenue roll-up analysis.

The engine marks the relationships that are true inside the revenue section.
The model may say those relationships. A paragraph that adds a cause, a
"largely," or a number from outside the section is rejected, and the row
keeps the calculated sentence.
"""

from __future__ import annotations

import copy
import json
import math
import re
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.services.commentary.attribution_verify import verify_text_attribution
from app.services.commentary.customer_events import brief_movements, pipeline_review
from app.services.commentary.openai_client import LLMError
from app.services.commentary.standard_package import (
    DRIVER_SHARE_OF_LINE,
    attach_standard_package,
    is_placeholder_counterparty,
    normalize_counterparty,
)
from app.services.commentary.standard_writer import finalize_standard_prose, others_phrase, write_standard_paragraph
from app.services.commentary.why_rank import (
    MEASURE_LABOR_BRIDGE,
    MEASURE_VARIANCE_DOLLARS,
    REMAINDER_MEASURES,
    coverage_metrics,
    detect_reclassification_pairs,
    materiality_months_for_kind,
    rank_why,
    scaled_materiality,
    tag_driver_measure,
)

MATERIALITY_DEFAULT = 10_000
COST_SECTION_IDS = frozenset({"sm", "rd", "ga", "cogs", "unmapped", "total_opex"})

ROLLUP_SYSTEM = """You write one paragraph of analysis for the section named by parent.label.

Use only the JSON evidence. Name every line and its variance. When there is more than one line, write one sentence for each line and put a line break between those sentences. Begin each of those sentences with the line's label and a colon, then that line's dollar change (What), then facts, drivers, and events (Why). Do not join the lines into one sentence.
- with_total: state that line's own dollar change and its facts. Do not say it moved with revenue or with the total. Do not write the word with_total.
- offset: say that line was lower or higher against the section change, and cite its facts. When partly is true, say the offset is partial. Do not call that offset large, and do not call the section flat, unless largely is true. Do not write "offsetting the total" or treat the total increase as a cause.
- other_accounts: this is the remainder of the line's variance after the named drivers. Write the exact dollar amount from evidence (for example "with $12.40k in other accounts") and name the accounts listed in other_accounts_parts when present. Never write the characters $X or any other placeholder. Do not call it unexplained. Do not invent a reason for it.
- unexplained: only when the evidence marks a true plug or unresolved gap (not a truncated driver list). Name that amount, say it is unexplained, and keep the resolve hint so the reader can investigate. Do not invent a reason.
- drivers / events: after the dollar change, name the top drivers and the events already on that line. Put each event only on its matching department or account line. Do not dump another department's vendors or payroll onto Sales, Marketing, or any other line.

If a line has no facts and no drivers and no events, state its dollar change only. Do not give it a reason, and do not call that change unexplained or other accounts. An account number at the start of a label is part of that label. You may write an account number only when it is already on a label in the evidence. It is not a dollar amount. Do not write an account number from these instructions. Budget and Forecast name the comparison. They are not a cause. Do not write because, due to, driven by, led by, or offset by unless the words that follow are a label or a fact already in the evidence.

Write every dollar amount with the phrase already on that field. A dollar amount has a dollar sign. From $1,000 it uses a lowercase k and two decimals, such as $94.65k or $4.25k. From $1,000,000 it uses a lowercase m and two decimals, such as $7.40m. Below $1,000 it is two decimals with a dollar sign, such as $868.00. Do not write the word thousand or million, and do not use an uppercase K. An average fee and average revenue are dollar amounts, so they use that form. A count, including customers and implementations, stays a whole number with no dollar sign and no k. Do not add a future period, or a cause whose name is not a label in the evidence. Do not mention hiring, pipeline, a customer, or anything absent from the evidence.

When events is empty, do not name a customer, a segment, a vendor, or a deal, and do not say a deal came in or did not come in. When events is present and an event has department, put that event only on the line whose label matches that department. When an event has account_label or account_number, put that event only on the matching account line's sentence (the line whose label contains that account number or account_label). Do not dump another department's payroll or vendors onto Sales, Marketing, or any other dept line. Do not dump vendor or payroll names after the last child line. When events is present without department/account_label and the section is revenue, put those ARR names only on the subscription line's sentence (the line whose label includes Subscription). After that line's dollar change and facts, add the event sentences on the same line block — still starting from the subscription label's sentence, before any recurring or implementation sentence. You may write the event's bucket and you must write its customer and amount. Event amount is the MoM change (or ARR for revenue names), not a period spend level — do not write absolute payroll or vendor stock beside the variance. If others is above zero, include that count and others_amount. If an event has tag, you may name that tag as a fact already on the event (service, driver, commit, or usage). Do not invent a usage method. On revenue these amounts are ARR beside recognized subscription revenue. If events already name a bucket (New Business, Expansion, Contraction, Churn, Reactivation), do not also restate that bucket's ARR fact totals. Never write empty ranges such as "from to". A fact with current and base must name both amounts or omit the fact. Do not say a customer or vendor caused the variance. Do not put New Business, Expansion, Contraction, Churn, or Reactivation names on implementation or recurring services. On a forecast comparison, the outcome says which expected customers came in and which did not. A budget comparison has no events. Do not write the word pipeline.

Return only JSON: {"paragraph": "..."}"""


class RevenueFactIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = ""
    current: float | None = None
    base: float | None = None
    amount: float | None = None
    heads: float | None = None
    paid: float | None = None
    quota: float | None = None


class RevenueDriverIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = ""
    variance: float | None = None
    measure: str = MEASURE_VARIANCE_DOLLARS
    id: str = ""
    entry_type: str = ""


class RevenueLineIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str
    account_number: str = ""
    department: str = ""
    current: float | None = None
    comparison_amount: float | None = None
    variance: float | None = None
    contribution: float | None = None
    facts: list[RevenueFactIn] = Field(default_factory=list)
    drivers: list[RevenueDriverIn] = Field(default_factory=list)


class CustomerEventIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bucket: str = ""
    customer: str = ""
    amount: float | None = None
    others: int = 0
    others_amount: float = 0
    outcome: str = ""
    account_number: str = ""
    account_label: str = ""
    department: str = ""
    event_kind: str = ""
    tag: str = ""
    prior_amount: float | None = None
    current_amount: float | None = None
    entry_type: str = ""
    measure: str = ""
    tx_count: int | None = None
    prior_tx_count: int | None = None


class FeedGapIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source: str = ""
    amount: float | None = None
    reason: str = ""


FLUX_SECTION_IDS = frozenset({"sm", "rd", "ga", "cogs", "unmapped"})
FLUX_SECTION_BY_ID = {
    "sm": "opex",
    "rd": "opex",
    "ga": "opex",
    "unmapped": "opex",
    "cogs": "cogs",
}
# Mirror board dept → function map so sm/rd/ga do not share the full opex dump.
OPEX_DEPARTMENTS_BY_SECTION: dict[str, frozenset[str]] = {
    "sm": frozenset({"sales", "customer success", "marketing"}),
    "rd": frozenset({"r&d", "rd", "product", "engineering"}),
    "ga": frozenset({"g&a", "ga", "finance", "support"}),
}
FLUX_EVENT_CAP = 5


class RevenueParentIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = "Revenue"
    current: float | None = None
    comparison_amount: float | None = None
    variance: float | None = None


class RevenueSectionIn(BaseModel):
    comparison: str = ""
    comparison_kind: str = ""
    section_id: str = "revenue"
    period: str = ""
    organization_id: str = ""
    materiality: float = MATERIALITY_DEFAULT
    materiality_months: int | None = None
    ytd_months: int | None = None
    parent: RevenueParentIn
    lines: list[RevenueLineIn] = Field(default_factory=list)
    events: list[CustomerEventIn] = Field(default_factory=list)
    feed_gaps: list[FeedGapIn] = Field(default_factory=list)
    # m2-g1: stamped when a labor bridge ships so evidence webs mark the feed attached.
    labor_cost_bridge: dict[str, Any] | None = None
    # m2-g2: top software/vendor counterparties (+ usage meters when loaded).
    vendor_counterparties: dict[str, Any] | None = None
    vendor_usage: dict[str, Any] | None = None
    # m2-g3: customer ARR history + waterfall when they ship (else feed queue).
    customer_arr_history: dict[str, Any] | None = None
    # m2-g9: ending ARR this period vs the same month last year (YoY and YTD).
    customer_comparison: dict[str, Any] | None = None
    # Budget, year-to-date, and a closed quarter: operating facts, no customer names.
    operating_window: dict[str, Any] | None = None
    arr_waterfall: dict[str, Any] | None = None
    # m2-g4: counts/rates/usage/HC when loaded and supporting dollars.
    operational_volumes: dict[str, Any] | None = None
    headcount_roster: dict[str, Any] | None = None
    # m2-g5: hist vs close continuity (disclose rewritten history; never invent ops).
    integrity_continuity: dict[str, Any] | None = None
    # m2-g7: grouped customer × product × meter. Empty until a customer loads it.
    product_usage: dict[str, Any] | None = None


class RevenueRollupResult(BaseModel):
    status: str
    paragraph: str = ""
    reason: str = ""
    evidence: dict[str, Any]


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _sign(value: float) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _aliases(label: str) -> list[str]:
    text = label.lower()
    aliases = [label]
    if "subscription" in text:
        aliases.extend(["subscription", "subscription revenue"])
    if "recurring" in text or "service" in text:
        aliases.extend(["recurring services", "services", "services revenue"])
    if "implementation" in text or "onboarding" in text:
        aliases.extend(["implementation", "onboarding", "implementation and onboarding"])
    return list(dict.fromkeys(aliases))


def _fact_payload(fact: RevenueFactIn) -> dict[str, Any]:
    payload: dict[str, Any] = {"label": fact.label}
    for key in ("current", "base", "amount", "heads", "paid", "quota"):
        value = _number(getattr(fact, key))
        if value is not None:
            payload[key] = value
    return payload


def _remember(allowed: set[float], value: Any) -> None:
    number = _number(value)
    if number is None:
        return
    allowed.add(round(abs(number), 4))
    allowed.add(float(abs(round(number))))


_MONEY_FACT = re.compile(r"average|fee|salary|cost|wage|price|\bsize\b", re.IGNORECASE)
_COUNT_FACT = re.compile(
    r"customer|implementation|employee|hire|departure|head|people|person|hour|\bgb\b|"
    r"contract|deal|seat|logo|mau|sms|email|contact|commit|unit",
    re.IGNORECASE,
)
_EVENT_BUCKET_START = re.compile(
    r"^(?:New Business|Expansion|Contraction|Churn|Reactivation|expected)\b",
    re.IGNORECASE,
)


def _is_count_fact(label: str) -> bool:
    if _MONEY_FACT.search(label or ""):
        return False
    return _COUNT_FACT.search(label or "") is not None


def _track_statement_money(allowed: set[float], plain: set[float], value: Any) -> None:
    """Dollar amounts are checked as $ amounts. Counts stay in plain."""
    del plain
    number = _number(value)
    if number is None:
        return
    _remember(allowed, number)


def _money_amount(value: float, scale: int) -> Decimal:
    return (Decimal(str(abs(value))) / Decimal(scale)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _track_stated_fact(plain: set[float], value: Any) -> None:
    number = _number(value)
    if number is None:
        return
    plain.add(float(abs(round(number))))


def _track_label_numbers(plain: set[float], label: str) -> None:
    """An account number on a label is the line's name, not a dollar amount."""
    for token in re.findall(r"\b\d{3,6}\b", label or ""):
        plain.add(float(token))


def _money_phrase(value: float) -> str:
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if amount >= 1_000_000:
        return sign + f"${_money_amount(amount, 1_000_000)}m"
    if amount >= 1_000:
        return sign + f"${_money_amount(amount, 1_000)}k"
    return sign + f"${_money_amount(amount, 1)}"


def build_revenue_evidence(section: RevenueSectionIn) -> dict[str, Any]:
    kind = (section.comparison_kind or "").strip().lower()
    months = (
        int(section.materiality_months)
        if section.materiality_months and int(section.materiality_months) > 0
        else materiality_months_for_kind(kind, ytd_months=section.ytd_months)
    )
    base_floor = float(section.materiality) if section.materiality and section.materiality > 0 else float(MATERIALITY_DEFAULT)
    materiality = scaled_materiality(base_floor, materiality_months=months)
    parent_variance = _number(section.parent.variance)
    lines_out: list[dict[str, Any]] = []
    allowed: set[float] = set()
    plain: set[float] = set()
    _track_statement_money(allowed, plain, section.parent.current)
    _track_statement_money(allowed, plain, section.parent.comparison_amount)
    _track_statement_money(allowed, plain, parent_variance)
    _track_label_numbers(plain, section.parent.label or "Revenue")
    for year in re.findall(r"\d{4}", section.comparison or ""):
        plain.add(float(year))
    for quarter in re.findall(r"\b[QqHh]([1-4])\b", section.comparison or ""):
        plain.add(float(quarter))

    prepared: list[dict[str, Any]] = []
    child_sum = 0.0
    counted = 0
    for line in section.lines:
        variance = _number(line.variance)
        facts = [_fact_payload(fact) for fact in line.facts if fact.label]
        raw_drivers: list[dict[str, Any]] = []
        for driver in line.drivers:
            driver_variance = _number(driver.variance)
            if not driver.label or driver_variance is None:
                continue
            measure = tag_driver_measure(driver.label, explicit=(driver.measure or None))
            raw_drivers.append(
                {
                    "label": driver.label,
                    "variance": driver_variance,
                    "measure": measure,
                    "id": (driver.id or driver.label).strip(),
                    "entry_type": (driver.entry_type or "").strip(),
                    "kind": "driver",
                }
            )
            _track_statement_money(allowed, plain, driver_variance)
            _track_label_numbers(plain, driver.label)
        reclasses, kept_drivers = detect_reclassification_pairs(raw_drivers)
        for node in reclasses:
            _track_statement_money(allowed, plain, node.get("variance"))
            _track_label_numbers(plain, str(node.get("label") or ""))
        ranked = rank_why(
            variance,
            list(kept_drivers) + list(reclasses),
            materiality=materiality,
            materiality_months=months,
            share_setting=DRIVER_SHARE_OF_LINE,
        )
        drivers = [
            {
                "label": item["label"],
                "variance": item["variance"],
                "measure": item.get("measure") or MEASURE_VARIANCE_DOLLARS,
                "id": item.get("id") or item["label"],
                "kind": item.get("kind") or "driver",
                **(
                    {"entry_type": item["entry_type"]}
                    if item.get("entry_type")
                    else {}
                ),
            }
            for item in ranked.named
        ]
        for fact in facts:
            _track_label_numbers(plain, str(fact.get("label") or ""))
            count = _is_count_fact(str(fact.get("label") or ""))
            current_value = _number(fact.get("current"))
            base_value = _number(fact.get("base"))
            for key in ("current", "base", "amount", "heads", "paid", "quota"):
                if key not in fact:
                    continue
                if count or key == "heads":
                    _track_stated_fact(plain, fact[key])
                else:
                    _remember(allowed, fact[key])
            if current_value is not None and base_value is not None:
                change = current_value - base_value
                if count:
                    _track_stated_fact(plain, change)
                else:
                    _remember(allowed, change)
        _track_statement_money(allowed, plain, line.current)
        _track_statement_money(allowed, plain, line.comparison_amount)
        _track_statement_money(allowed, plain, variance)
        base_amount = _number(line.comparison_amount)
        if variance is not None and base_amount:
            plain.add(float(round(abs(variance / base_amount) * 100, 1)))
        other_accounts = ranked.remainder
        if other_accounts is not None and abs(other_accounts) < 1e-9:
            other_accounts = 0.0
        other_parts = [
            {
                "label": str(item.get("label") or ""),
                "variance": item.get("variance"),
                "id": str(item.get("id") or ""),
            }
            for item in (ranked.unnamed or [])
            if str(item.get("label") or "").strip()
        ]
        _track_label_numbers(plain, line.label)
        for alias in _aliases(line.label):
            _track_label_numbers(plain, alias)
        contribution = _number(line.contribution)
        added = contribution if contribution is not None else variance
        if added is not None:
            child_sum += added
            counted += 1
        if other_accounts is not None:
            _track_statement_money(allowed, plain, other_accounts)
        prepared.append(
            {
                "label": line.label,
                "aliases": _aliases(line.label),
                "account_number": str(getattr(line, "account_number", "") or ""),
                "department": str(getattr(line, "department", "") or ""),
                "current": _number(line.current),
                "comparison_amount": _number(line.comparison_amount),
                "variance": variance,
                "contribution": contribution,
                "material": variance is not None and abs(variance) >= materiality,
                "facts": facts,
                "drivers": drivers,
                "ranked_drivers": drivers,
                "ranked": {
                    "coverage_share": ranked.coverage_share,
                    "low_coverage": ranked.low_coverage,
                    "named": drivers,
                    "unnamed": other_parts,
                    "remainder_offsets": ranked.remainder_offsets,
                    "omit_remainder_in_prose": ranked.omit_remainder_in_prose,
                    "tie_gap": ranked.tie_gap,
                },
                "other_accounts": other_accounts,
                "other_accounts_parts": other_parts,
                "materiality": materiality,
                "reclassifications": reclasses,
            }
        )

    story = [line for line in prepared if line["variance"] is not None and abs(line["variance"]) >= 1]
    primary = 0
    if story:
        primary = _sign(max(story, key=lambda line: abs(line["variance"]))["variance"])
    elif parent_variance:
        primary = _sign(parent_variance)

    uses_contribution = any(item.get("contribution") is not None for item in story)

    def _with_section(item: dict) -> bool:
        if uses_contribution and parent_variance is not None:
            effect = item["contribution"] if item.get("contribution") is not None else item["variance"]
            return _sign(effect) in (0, _sign(parent_variance))
        return _sign(item["variance"]) in (0, primary)

    offset_abs = sum(abs(line["variance"]) for line in story if not _with_section(line))
    largely = bool(offset_abs >= materiality and parent_variance is not None and abs(parent_variance) <= offset_abs * 0.25)
    partly = bool(offset_abs >= 1 and not largely)

    relationships: list[dict[str, Any]] = []
    for line in sorted(story, key=lambda item: abs(item["variance"]), reverse=True):
        # Do not reuse `kind` — that name is the comparison window (mom, yoy, …).
        relation = "with_total" if _with_section(line) else "offset"
        item = {
            "kind": relation,
            "label": line["label"],
            "variance": line["variance"],
            "facts": line["facts"],
        }
        if relation == "offset":
            item["largely"] = largely
            item["partly"] = partly
        relationships.append(item)
        ranked_meta = line.get("ranked") or {}
        # Standard: state other accounts whenever it isn't zero (no dollar floor).
        if (
            line["other_accounts"] is not None
            and abs(line["other_accounts"]) >= 1e-9
            and not ranked_meta.get("omit_remainder_in_prose")
        ):
            relationships.append(
                {
                    "kind": "other_accounts",
                    "label": line["label"],
                    "amount": line["other_accounts"],
                    "must_name": True,
                    "offsets": bool(ranked_meta.get("remainder_offsets")),
                    "parts": line.get("other_accounts_parts") or [],
                }
            )
        if ranked_meta.get("tie_gap") is not None and abs(float(ranked_meta["tie_gap"])) >= 1:
            relationships.append(
                {
                    "kind": "tie_gap",
                    "label": line["label"],
                    "amount": ranked_meta["tie_gap"],
                    "must_name": False,
                }
            )

    if parent_variance is not None and counted:
        gap = parent_variance - child_sum
        _track_statement_money(allowed, plain, gap)
        # Never publish a plug (parent − children). A real gap is a tie failure.
        if abs(gap) >= 1:
            relationships.append(
                {
                    "kind": "tie_gap",
                    "label": str((section.parent.label if section.parent else None) or section.section_id or "parent"),
                    "amount": gap,
                    "must_name": False,
                }
            )

    events_out = _events(section, allowed, plain)
    # m1-g4: blanks / dept-as-vendor → explicit uncoded (stated in prose, queued to map).
    # Never invent a payee; never leave a department string as the vendor name.
    unmapped_placeholders: list[dict[str, Any]] = []
    normalized_events: list[dict[str, Any]] = []
    for event in events_out:
        customer = str(event.get("customer") or "").strip()
        bucket = str(event.get("bucket") or "").strip()
        display, uncoded = normalize_counterparty(customer, bucket=bucket)
        stamped = {**event, "customer": display, "uncoded": uncoded}
        if uncoded:
            unmapped_placeholders.append(stamped)
        normalized_events.append(stamped)
    events_out = normalized_events
    # Drop flux grain that dwarfs every candidate line — keeps must-name honest.
    kept_events: list[dict[str, Any]] = []
    for event in events_out:
        grain = str(event.get("event_kind") or "").strip()
        if grain not in {"payroll_batch", "vendor_spend", "credit_reversal"}:
            kept_events.append(event)
            continue
        fits = False
        for line in prepared:
            target = str(line.get("label") or "")
            account_label = str(event.get("account_label") or "").strip()
            account_number = str(event.get("account_number") or "").strip()
            line_dept = str(line.get("department") or "").strip()
            dept = str(event.get("department") or "").strip()
            # Account keys first; dept only as equality on the line's department field
            # (never "G&A" substring inside "Other G&A").
            on_line = bool(
                (account_number and re.search(rf"\b{re.escape(account_number)}\b", target))
                or (
                    account_label
                    and (
                        account_label.casefold() in target.casefold()
                        or target.casefold() in account_label.casefold()
                    )
                )
                or (
                    dept
                    and not account_number
                    and not account_label
                    and line_dept
                    and dept.casefold() == line_dept.casefold()
                )
                or (dept and dept.casefold() == target.casefold())
            )
            if on_line and _flux_event_fits_line(event, line, materiality=materiality):
                fits = True
                break
        if fits:
            kept_events.append(event)
    events_out = kept_events

    if parent_variance is not None and section.parent.comparison_amount:
        base = _number(section.parent.comparison_amount)
        if base:
            plain.add(float(round(abs(parent_variance / base) * 100, 1)))

    for line in prepared:
        lines_out.append(
            {
                key: value
                for key, value in line.items()
                # Keep contribution so vertical Why can name child effects.
                if key != "other_accounts" or value is not None
            }
        )

    feed_gaps = [
        {
            "source": gap.source,
            "amount": _number(gap.amount),
            "reason": gap.reason,
        }
        for gap in (section.feed_gaps or [])
        if (gap.source or gap.reason)
    ]
    for gap in feed_gaps:
        _track_statement_money(allowed, plain, gap.get("amount"))

    package = {
        "comparison": section.comparison,
        "period": (section.period or "").strip(),
        "materiality": materiality,
        "materiality_months": months,
        "parent": {
            "label": section.parent.label or "Revenue",
            "current": _number(section.parent.current),
            "comparison_amount": _number(section.parent.comparison_amount),
            "variance": parent_variance,
        },
        "lines": lines_out,
        "comparison_kind": kind,
        "relationships": relationships,
        "events": events_out,
        "feed_gaps": feed_gaps,
        "unmapped_placeholders": unmapped_placeholders,
        "coverage": coverage_metrics(prepared),
        "largely": largely,
        "allowed_numbers": sorted(allowed),
        "plain_numbers": sorted(plain),
        "section_id": (section.section_id or "revenue").strip().lower(),
        "organization_id": (section.organization_id or "").strip(),
    }
    if isinstance(section.labor_cost_bridge, dict) and section.labor_cost_bridge:
        package["labor_cost_bridge"] = section.labor_cost_bridge
    if isinstance(section.vendor_counterparties, dict) and section.vendor_counterparties:
        package["vendor_counterparties"] = section.vendor_counterparties
    if isinstance(section.vendor_usage, dict) and section.vendor_usage:
        package["vendor_usage"] = section.vendor_usage
    if isinstance(section.customer_arr_history, dict) and section.customer_arr_history:
        package["customer_arr_history"] = section.customer_arr_history
    if isinstance(section.customer_comparison, dict) and section.customer_comparison:
        package["customer_comparison"] = section.customer_comparison
    if isinstance(section.operating_window, dict) and section.operating_window:
        package["operating_window"] = section.operating_window
    if isinstance(section.arr_waterfall, dict) and section.arr_waterfall:
        package["arr_waterfall"] = section.arr_waterfall
    if isinstance(section.operational_volumes, dict) and section.operational_volumes:
        package["operational_volumes"] = section.operational_volumes
    if isinstance(section.headcount_roster, dict) and section.headcount_roster:
        package["headcount_roster"] = section.headcount_roster
    if isinstance(section.integrity_continuity, dict) and section.integrity_continuity:
        package["integrity_continuity"] = section.integrity_continuity
    if isinstance(section.product_usage, dict) and section.product_usage:
        package["product_usage"] = section.product_usage
    return attach_standard_package(package)


def _events(section: RevenueSectionIn, allowed: set[float], plain: set[float]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for event in section.events:
        amount = _number(event.amount)
        customer = (event.customer or "").strip()
        if amount is None or abs(amount) < 1:
            continue
        # Blank payee stays in evidence as uncoded (normalized after _events).
        if not customer:
            customer = ""
        others = int(event.others or 0)
        others_amount = _number(event.others_amount) or 0.0
        if others > 0 and abs(others_amount) < 1:
            others = 0
            others_amount = 0.0
        _remember(allowed, abs(amount))
        for token in re.findall(r"\b\d+\b", customer):
            plain.add(float(token))
        if others > 0:
            _track_stated_fact(plain, others)
            _remember(allowed, abs(others_amount))
        event_kind = (event.event_kind or "").strip()
        # OpEx/CoR events carry signed MoM deltas; revenue ARR stays magnitude.
        reported_amount = (
            amount
            if event_kind in {"payroll_batch", "vendor_spend", "credit_reversal"}
            else abs(amount)
        )
        payload = {
            "bucket": event.bucket,
            "customer": customer,
            "amount": reported_amount,
            "others": others,
            "others_amount": abs(others_amount) if others else 0.0,
            "outcome": event.outcome,
        }
        account_number = (event.account_number or "").strip()
        account_label = (event.account_label or "").strip()
        department = (event.department or "").strip()
        tag = (event.tag or "").strip()
        prior_amount = _number(event.prior_amount)
        current_amount = _number(event.current_amount)
        entry_type = (event.entry_type or "").strip()
        tx_count = event.tx_count
        prior_tx_count = event.prior_tx_count
        if account_number:
            payload["account_number"] = account_number
        if account_label:
            payload["account_label"] = account_label
        if department:
            payload["department"] = department
        if event_kind:
            payload["event_kind"] = event_kind
        if tag:
            payload["tag"] = tag
        if entry_type:
            payload["entry_type"] = entry_type
        if prior_amount is not None:
            payload["prior_amount"] = abs(prior_amount)
        if current_amount is not None:
            payload["current_amount"] = abs(current_amount)
        if tx_count is not None:
            payload["tx_count"] = int(tx_count)
        if prior_tx_count is not None:
            payload["prior_tx_count"] = int(prior_tx_count)
        events.append(payload)
    return events


def _is_subscription_label(label: str) -> bool:
    text = (label or "").lower()
    if "implementation" in text or "onboarding" in text or "professional" in text:
        return False
    if "recurring" in text and "service" in text:
        return False
    if "subscription" in text:
        return True
    return False


def _subscription_line_label(evidence_or_section: Any) -> str:
    lines = getattr(evidence_or_section, "lines", None)
    if lines is None and isinstance(evidence_or_section, dict):
        lines = evidence_or_section.get("lines") or []
    for line in lines or []:
        label = str(getattr(line, "label", None) or (line.get("label") if isinstance(line, dict) else "") or "")
        if _is_subscription_label(label):
            return label
    return ""


def _waterfall_arr_totals(db: Any, org: str, period: str) -> dict[str, float]:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    table = "actual_mrr_waterfall"
    if not table_exists(db, table):
        table = "actual_arr_waterfall"
        if not table_exists(db, table):
            return {}
    cols = db.execute(
        text(
            """
            select column_name from information_schema.columns
            where table_schema = 'public' and table_name = :table
            """
        ),
        {"table": table},
    ).all()
    available = {str(name) for (name,) in cols}
    wanted = [
        name
        for name in (
            "new_business_arr",
            "expansion_arr",
            "contraction_arr",
            "churn_arr",
            "reactivation_arr",
        )
        if name in available
    ]
    if not wanted:
        return {}
    found = db.execute(
        text(
            f"""
            select {", ".join(wanted)}
            from "{table}"
            where organization_id = :org and left(cast(period as text), 7) = :period
            limit 1
            """
        ),
        {"org": org, "period": period},
    ).mappings().first()
    if not found:
        return {}
    out: dict[str, float] = {}
    for key in wanted:
        value = _number(found.get(key))
        if value is not None:
            out[key] = abs(value)
    return out


def _arr_mom_facts(db: Any, org: uuid.UUID, period: str) -> list[RevenueFactIn]:
    from app.services.reporting.period_utils import prior_period, to_period

    current = to_period(period)
    prior = prior_period(current)
    now = _waterfall_arr_totals(db, str(org), current)
    then = _waterfall_arr_totals(db, str(org), prior)
    if not now or not then:
        return []
    labels = {
        "new_business_arr": "new business ARR",
        "expansion_arr": "expansion ARR",
        "contraction_arr": "contraction ARR",
        "churn_arr": "churn ARR",
        "reactivation_arr": "reactivation ARR",
    }
    facts: list[RevenueFactIn] = []
    for key, label in labels.items():
        if key not in now or key not in then:
            continue
        current = _number(now.get(key))
        base = _number(then.get(key))
        # Both sides required — otherwise the model invents empty "from to" ranges.
        if current is None or base is None:
            continue
        facts.append(RevenueFactIn(label=label, current=current, base=base))
    return facts


_ARR_FACT_BY_BUCKET = {
    "new business": "new business arr",
    "expansion": "expansion arr",
    "contraction": "contraction arr",
    "churn": "churn arr",
    "reactivation": "reactivation arr",
}


def _omit_arr_facts_covered_by_events(
    facts: list[RevenueFactIn],
    events: list[CustomerEventIn],
) -> list[RevenueFactIn]:
    """When named ARR events cover a bucket, skip that bucket's ARR total fact."""
    covered = {
        _ARR_FACT_BY_BUCKET[str(event.bucket or "").strip().casefold()]
        for event in events
        if str(event.bucket or "").strip().casefold() in _ARR_FACT_BY_BUCKET
    }
    if not covered:
        return facts
    return [
        fact
        for fact in facts
        if str(fact.label or "").strip().casefold() not in covered
    ]


def _with_subscription_arr_facts(section: RevenueSectionIn, facts: list[RevenueFactIn]) -> RevenueSectionIn:
    facts = _omit_arr_facts_covered_by_events(facts, list(section.events or []))
    if not facts:
        return section
    lines: list[RevenueLineIn] = []
    placed = False
    for line in section.lines:
        if not placed and _is_subscription_label(line.label):
            existing = list(line.facts)
            known = {str(fact.label or "").casefold() for fact in existing}
            merged = existing + [fact for fact in facts if str(fact.label or "").casefold() not in known]
            lines.append(line.model_copy(update={"facts": merged}))
            placed = True
        else:
            lines.append(line)
    if not placed and lines:
        first = lines[0]
        lines[0] = first.model_copy(update={"facts": list(first.facts) + facts})
    return section.model_copy(update={"lines": lines})


def attach_why_tree(section: RevenueSectionIn, db: Any) -> RevenueSectionIn:
    """Assemble the Why tree: scoped events + headcount/channel grains on the section skeleton."""
    return attach_stored_events(section, db)


def attach_stored_events(section: RevenueSectionIn, db: Any) -> RevenueSectionIn:
    """Load customers (revenue) or flux counterparties (OpEx/CoR), then grain adapters.

    Budget comparisons keep drivers from the client tree and may gain headcount
    / labor-bridge volume-rate-timing; customer/vendor events stay MoM/forecast
    (and QTD/YTD aggregates) only where those grains exist.
    """
    kind = (section.comparison_kind or "").strip().lower()
    section_id = (section.section_id or "revenue").strip().lower()
    months = (
        int(section.materiality_months)
        if section.materiality_months and int(section.materiality_months) > 0
        else materiality_months_for_kind(kind, ytd_months=section.ytd_months)
    )
    stamped = section.model_copy(update={"materiality_months": months})
    if not section.organization_id or not section.period or db is None:
        # Still clear seeded customers on budget/non-event kinds when no DB.
        if kind not in {"mom", "forecast", "qtd", "ytd", "qoq"} or (
            section_id != "revenue" and kind != "mom"
        ):
            if section_id == "revenue" and kind in {"mom", "forecast", "qtd", "ytd", "qoq"}:
                return stamped
            return stamped.model_copy(update={"events": []})
        return stamped.model_copy(update={"events": list(section.events or [])})
    try:
        org = uuid.UUID(str(section.organization_id))
    except (ValueError, TypeError, AttributeError):
        return stamped.model_copy(update={"events": list(section.events or [])})
    materiality = scaled_materiality(
        section.materiality if section.materiality and section.materiality > 0 else MATERIALITY_DEFAULT,
        materiality_months=months,
    )
    updated = stamped
    feed_gaps = list(section.feed_gaps or [])

    if section_id == "revenue" and kind in {"mom", "forecast"}:
        try:
            loaded = _load_revenue_events(updated, db, org, materiality)
        except Exception:
            loaded = []
        updated = updated.model_copy(update={"events": [CustomerEventIn.model_validate(item) for item in loaded]})
        if kind in {"mom", "qtd", "ytd", "qoq"}:
            try:
                updated = _with_subscription_arr_facts(updated, _arr_mom_facts(db, org, section.period))
            except Exception:
                pass
        try:
            updated, arr_gaps = _attach_arr_revenue_why(updated, db, org, materiality)
            feed_gaps.extend(arr_gaps)
        except Exception:
            pass
    elif section_id in FLUX_SECTION_IDS and kind in {"mom", "qtd", "ytd", "qoq"}:
        updated = _attach_flux_events(updated, db, org, materiality)
        if kind != "mom":
            updated = _aggregate_events_across_window(updated, db, org, materiality)
    else:
        # Budget, year-to-date, and quarter are operating comparisons. Customer
        # names stay on month-over-month and forecast.
        updated = updated.model_copy(update={"events": []})

    try:
        updated = _attach_customer_stock(updated, db, org, materiality)
    except Exception:
        pass
    try:
        updated = _attach_operating_window(updated, db, org, materiality)
    except Exception:
        pass
    try:
        updated = _attach_headcount_facts(updated, db, org)
    except Exception:
        pass
    try:
        updated, labor_gaps = _attach_labor_bridge_drivers(updated, db, org, materiality)
        feed_gaps.extend(labor_gaps)
    except Exception:
        pass
    try:
        updated = _attach_marketing_channel_events(updated, db, org, materiality)
    except Exception:
        pass
    try:
        updated = _attach_prior_unusual_events(updated, db, org, materiality)
    except Exception:
        pass
    try:
        updated, vendor_gaps = _attach_vendor_opex_why(updated, db, org, materiality)
        feed_gaps.extend(vendor_gaps)
    except Exception:
        pass
    try:
        updated, ops_gaps = _attach_operational_facts(updated, db, org, materiality)
        feed_gaps.extend(ops_gaps)
    except Exception:
        pass
    try:
        updated, continuity_gaps = _attach_integrity_continuity(updated, db, org, materiality)
        feed_gaps.extend(continuity_gaps)
    except Exception:
        pass
    try:
        updated = _attach_product_usage(updated, db, org)
    except Exception:
        pass
    try:
        updated = _attach_section_story(updated, db, org, materiality)
    except Exception:
        pass
    if feed_gaps:
        updated = updated.model_copy(update={"feed_gaps": feed_gaps})
    return updated


def _attach_operating_window(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """Budget versus plan, year-to-date versus last year, or a closed quarter.

    An open quarter is left untouched. A missing side is omitted, not estimated.
    """
    kind = (section.comparison_kind or "").strip().lower()
    if (section.section_id or "").strip().lower() != "revenue" or kind not in {"budget", "ytd", "qoq"}:
        return section
    period = (section.period or "").strip()[:7]
    if kind == "budget":
        stamp = _budget_operating_stamp(db, org, period, section, materiality)
    elif kind == "ytd":
        stamp = _ytd_operating_stamp(db, org, period, materiality)
    else:
        stamp = _qoq_operating_stamp(db, org, period, materiality)
    if not stamp:
        return section
    return section.model_copy(update={"operating_window": stamp})


def _attach_section_story(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """Cost sections use their own lines. Revenue keeps the subscription story."""
    from app.services.commentary.operating_window import build_section_stamp, closed_quarter_months

    kind = (section.comparison_kind or "").strip().lower()
    section_id = (section.section_id or "").strip().lower()
    if section_id not in {"cogs", "sm", "rd", "ga"} or kind not in {"budget", "yoy", "ytd", "qoq"}:
        return section
    if kind == "qoq" and not closed_quarter_months((section.period or "").strip()[:7]):
        return section
    lines = []
    heads = []
    for line in section.lines:
        label = str(line.label or "").strip()
        if not label:
            continue
        lines.append(
            {
                "label": label,
                "actual": _number(line.current),
                "compared": _number(line.comparison_amount),
            }
        )
        for fact in line.facts:
            if str(fact.label or "").strip().casefold() != "headcount":
                continue
            current = _number(fact.current)
            compared = _number(fact.base)
            if current is None or compared is None:
                continue
            department = str(line.department or "").strip() or label
            heads.append({"department": department, "current": current, "compared": compared})
    parent = section.parent
    stamp = build_section_stamp(
        section_id=section_id,
        comparison=kind,
        parent_actual=_number(parent.current) if parent else None,
        parent_compared=_number(parent.comparison_amount) if parent else None,
        lines=lines,
        heads=heads,
        materiality=materiality,
    )
    if not stamp:
        return section
    if section_id == "sm":
        marketing = _section_marketing(db, org, (section.period or "").strip()[:7], kind, materiality)
        if marketing:
            stamp = {**stamp, "marketing": marketing}
    return section.model_copy(update={"operating_window": stamp})


def _section_marketing(
    db: Any, org: uuid.UUID, period: str, kind: str, materiality: float
) -> dict[str, Any] | None:
    from app.services.commentary.operating_window import closed_quarter_months, year_to_date_months
    from app.services.reporting.period_utils import prior_period

    if kind == "budget":
        return _marketing_versus(db, org, period, materiality)
    if kind == "yoy":
        return _marketing_efficiency(
            db, org, [period], [_year_ago(period)], materiality, compared_with=_month_label(_year_ago(period)) or "last year"
        )
    if kind == "ytd":
        months = year_to_date_months(period)
        return _marketing_efficiency(
            db, org, months, [_shift_year(month, -1) for month in months], materiality, compared_with="last year"
        )
    months = closed_quarter_months(period)
    if len(months) != 3:
        return None
    cursor = prior_period(months[0])
    prior_months: list[str] = []
    for _ in range(3):
        if not cursor:
            return None
        prior_months.append(cursor)
        cursor = prior_period(cursor)
    prior_months.reverse()
    return _marketing_efficiency(db, org, months, prior_months, materiality, compared_with="the prior quarter")


def _budget_operating_stamp(
    db: Any,
    org: uuid.UUID,
    period: str,
    section: RevenueSectionIn,
    materiality: float,
) -> dict[str, Any] | None:
    actual = _movement_sum(db, org, "actual_mrr_waterfall", [period], "Actual")
    budget = _movement_sum(db, org, "budget_mrr_waterfall", [period], "Budget")
    movements = []
    for key, label in (
        ("new_business", "New business"),
        ("expansion", "Expansion"),
        ("contraction", "Contraction"),
        ("churn", "Churn"),
    ):
        if not actual or not budget or key not in actual or key not in budget:
            continue
        movements.append({"label": label, "actual": actual[key], "budget": budget[key]})
    retention = None
    current_rate = _scenario_rate(db, org, "actual_mrr_waterfall", period, "Actual")
    budget_rate = _scenario_rate(db, org, "budget_mrr_waterfall", period, "Budget")
    if current_rate is not None and budget_rate is not None:
        retention = {"current": current_rate, "budget": budget_rate}
    lines = _budget_revenue_lines(section)
    marketing = _marketing_versus(db, org, period, materiality)
    missing = []
    if marketing is None:
        missing.append(
            {
                "feed_id": "marketing_funnel",
                "message": (
                    f"Marketing pipeline and MQL conversion are not loaded for {period}, "
                    "so they are not compared with budget."
                ),
            }
        )
    season = _revenue_seasonality(db, org, period, baseline_version="Budget", compared_with="in the budget")
    if not movements and retention is None and not lines and marketing is None and not season:
        return None
    stamp: dict[str, Any] = {"ships": True, "kind": "budget", "materiality": materiality}
    if movements:
        stamp["movements"] = movements
    if retention:
        stamp["retention"] = retention
    if lines:
        stamp["lines"] = lines
    if marketing:
        stamp["marketing"] = marketing
    if missing:
        stamp["missing"] = missing
    if season:
        stamp["seasonality"] = season
    return stamp


def _ytd_operating_stamp(db: Any, org: uuid.UUID, period: str, materiality: float) -> dict[str, Any] | None:
    from app.services.commentary.operating_window import complete_quarters, year_to_date_months
    from app.services.commentary.why_rank import scaled_materiality

    months = year_to_date_months(period)
    prior_months = [_shift_year(month, -1) for month in months]
    current = _movement_sum(db, org, "actual_mrr_waterfall", months, "Actual")
    prior = _movement_sum(db, org, "actual_mrr_waterfall", prior_months, "Actual")
    quarters = []
    for quarter, quarter_months in complete_quarters(period):
        now = _movement_sum(db, org, "actual_mrr_waterfall", quarter_months, "Actual")
        then = _movement_sum(
            db, org, "actual_mrr_waterfall", [_shift_year(month, -1) for month in quarter_months], "Actual"
        )
        if not now or not then or "net_new" not in now or "net_new" not in then:
            continue
        quarters.append(
            {
                "name": ("First", "Second", "Third", "Fourth")[quarter - 1] + "-quarter",
                "net_new": now["net_new"],
                "net_new_prior": then["net_new"],
                "materiality": scaled_materiality(10_000, materiality_months=3),
            }
        )
    pipeline = _pipeline_trend(db, org, period)
    season = _ytd_paths(db, org, period, movements=current, prior_movements=prior)
    marketing = _marketing_efficiency(
        db,
        org,
        months,
        prior_months,
        materiality,
        compared_with="last year",
    )
    if not current or not prior:
        current = current or {}
        prior = prior or {}
    if not current and not prior and not quarters and not pipeline and not season and not marketing:
        return None
    stamp: dict[str, Any] = {
        "ships": True,
        "kind": "ytd",
        "lead": "Year to date",
        "compared_with": "last year",
        "materiality": materiality,
        "current": current,
        "prior": prior,
    }
    if quarters:
        stamp["quarters"] = quarters
    if pipeline:
        stamp["pipeline"] = pipeline
    if season:
        stamp["seasonality"] = season
    if marketing:
        stamp["marketing"] = marketing
    return stamp


def _qoq_operating_stamp(db: Any, org: uuid.UUID, period: str, materiality: float) -> dict[str, Any] | None:
    from app.services.commentary.operating_window import closed_quarter_months
    from app.services.reporting.period_utils import prior_period

    months = closed_quarter_months(period)
    if not months:
        return None
    cursor = prior_period(months[0])
    prior_months: list[str] = []
    for _ in range(3):
        if not cursor:
            return None
        prior_months.append(cursor)
        cursor = prior_period(cursor)
    prior_months.reverse()
    current = _movement_sum(db, org, "actual_mrr_waterfall", months, "Actual")
    prior = _movement_sum(db, org, "actual_mrr_waterfall", prior_months, "Actual")
    if not current or not prior:
        return None
    return {
        "ships": True,
        "kind": "qoq",
        "lead": "This quarter",
        "compared_with": "in the prior quarter",
        "materiality": materiality,
        "current": current,
        "prior": prior,
    }


def _ytd_paths(
    db: Any,
    org: uuid.UUID,
    period: str,
    *,
    movements: dict[str, float] | None = None,
    prior_movements: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    paths = []
    revenue = _revenue_seasonality(
        db, org, period, baseline_version="Actual", compared_with="last year", prior_year=True, subject="Revenue"
    )
    if revenue:
        paths.append(revenue)
    net_new = _revenue_seasonality(
        db,
        org,
        period,
        baseline_version="Actual",
        compared_with="last year",
        prior_year=True,
        subject="Net new ARR",
        series="net_new",
    )
    if net_new:
        drivers = _path_movement_drivers(movements, prior_movements)
        if drivers:
            net_new["drivers"] = drivers
        paths.append(net_new)
    return paths


def _path_movement_drivers(
    current: dict[str, float] | None,
    prior: dict[str, float] | None,
) -> list[dict[str, float | str]]:
    if not current or not prior:
        return []
    rows: list[dict[str, float | str]] = []
    for key, label in (
        ("new_business", "New business"),
        ("expansion", "Expansion"),
        ("contraction", "Contraction"),
        ("churn", "Churn"),
    ):
        if key not in current or key not in prior:
            continue
        rows.append({"label": label, "current": current[key], "baseline": prior[key]})
    return rows


def _revenue_seasonality(
    db: Any,
    org: uuid.UUID,
    period: str,
    *,
    baseline_version: str,
    compared_with: str,
    prior_year: bool = False,
    subject: str = "Revenue",
    series: str = "revenue",
) -> dict[str, Any] | None:
    import calendar

    from app.services.commentary.operating_window import describe_seasonality, year_to_date_months

    months = year_to_date_months(period)
    if prior_year:
        baseline_months = [_shift_year(month, -1) for month in months]
    else:
        baseline_months = list(months)
    if series == "net_new":
        current = _monthly_net_new(db, org, months, "Actual")
        baseline = _monthly_net_new(db, org, baseline_months, baseline_version)
    else:
        current = _monthly_revenue(db, org, months, "Actual")
        baseline = _monthly_revenue(db, org, baseline_months, baseline_version)
    if not current or not baseline:
        return None
    labels = [calendar.month_name[int(month[5:7])] for month in months]
    return describe_seasonality(current, baseline, labels, compared_with=compared_with, subject=subject)


def _monthly_revenue(db: Any, org: uuid.UUID, periods: list[str], version: str) -> list[float] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    periods = [period for period in periods if period]
    if not periods:
        return None
    try:
        if not table_exists(db, "gl_actuals"):
            return None
        rows = db.execute(
            text(
                """
                select left(cast(period as text), 7) as period,
                       abs(sum(amount)) as revenue
                from gl_actuals
                where organization_id = :org
                  and lower(version) = :version
                  and account_number like '4%'
                  and left(cast(period as text), 7) = any(:periods)
                group by 1
                """
            ),
            {"org": str(org), "version": version.lower(), "periods": periods},
        ).mappings()
        found: dict[str, float] = {}
        for row in rows:
            key = str(row.get("period") or "")[:7]
            value = _number(row.get("revenue"))
            if key and value is not None:
                found[key] = value
        if any(month not in found for month in periods):
            return None
        return [found[month] for month in periods]
    except Exception:
        return None


def _monthly_net_new(db: Any, org: uuid.UUID, periods: list[str], version: str) -> list[float] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    periods = [period for period in periods if period]
    if not periods:
        return None
    try:
        if not table_exists(db, "actual_mrr_waterfall"):
            return None
        rows = db.execute(
            text(
                """
                select left(cast(period as text), 7) as period,
                       sum(cast(net_new_arr as numeric)) as net_new
                from actual_mrr_waterfall
                where organization_id = :org
                  and lower(version) = :version
                  and left(cast(period as text), 7) = any(:periods)
                group by 1
                """
            ),
            {"org": str(org), "version": version.lower(), "periods": periods},
        ).mappings()
        found: dict[str, float] = {}
        for row in rows:
            key = str(row.get("period") or "")[:7]
            value = _number(row.get("net_new"))
            if key and value is not None:
                found[key] = value
        if any(month not in found for month in periods):
            return None
        return [found[month] for month in periods]
    except Exception:
        return None


def _budget_revenue_lines(section: RevenueSectionIn) -> list[dict[str, float | str]]:
    lines: list[dict[str, float | str]] = []
    for line in section.lines or []:
        label = str(line.label or "")
        low = label.casefold()
        if "implementation" in low or "onboarding" in low:
            title = "Implementation revenue"
        elif "recurring" in low and "service" in low:
            title = "Recurring services revenue"
        else:
            continue
        current = _number(line.current)
        budget = _number(line.comparison_amount)
        if current is None or budget is None:
            continue
        lines.append({"label": title, "actual": current, "budget": budget})
    return lines


def _movement_sum(
    db: Any,
    org: uuid.UUID,
    table: str,
    periods: list[str],
    version: str,
) -> dict[str, float] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    periods = [period for period in periods if period]
    if not periods:
        return None
    try:
        if not table_exists(db, table):
            return None
        columns = {
            str(name)
            for (name,) in db.execute(
                text(
                    """
                    select column_name from information_schema.columns
                    where table_schema = 'public' and table_name = :table
                    """
                ),
                {"table": table},
            ).all()
        }
        wanted = [
            name
            for name in ("new_business_arr", "expansion_arr", "contraction_arr", "churn_arr", "net_new_arr")
            if name in columns
        ]
        if not wanted or "period" not in columns:
            return None
        version_sql = "and lower(version) = :version" if "version" in columns else ""
        rows = db.execute(
            text(
                f"""
                select left(cast(period as text), 7) as period, {", ".join(wanted)}
                from "{table}"
                where organization_id = :org
                  and left(cast(period as text), 7) = any(:periods)
                  {version_sql}
                """
            ),
            {"org": str(org), "periods": periods, "version": version.lower()},
        ).mappings()
        by_period: dict[str, dict[str, float]] = {}
        for row in rows:
            key = str(row.get("period") or "")[:7]
            if not key:
                continue
            slot = by_period.setdefault(key, {})
            for name in wanted:
                value = _number(row.get(name))
                if value is None:
                    continue
                slot[name] = slot.get(name, 0.0) + abs(value)
        if any(month not in by_period for month in periods):
            return None
        totals: dict[str, float] = {}
        for name in wanted:
            if any(name not in by_period[month] for month in periods):
                continue
            totals[name.removesuffix("_arr")] = round(sum(by_period[month][name] for month in periods), 2)
        if "net_new" not in totals and {"new_business", "expansion", "contraction", "churn"} <= set(totals):
            totals["net_new"] = round(
                totals["new_business"] + totals["expansion"] - totals["contraction"] - totals["churn"],
                2,
            )
        return totals or None
    except Exception:
        return None


def _scenario_rate(db: Any, org: uuid.UUID, table: str, period: str, version: str) -> float | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        if not table_exists(db, table):
            return None
        found = db.execute(
            text(
                f"""
                select net_dollar_retention_rate
                from "{table}"
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                  and lower(version) = :version
                limit 1
                """
            ),
            {"org": str(org), "period": period, "version": version.lower()},
        ).first()
    except Exception:
        return None
    if not found:
        return None
    return _number(found[0])


def _marketing_versus(db: Any, org: uuid.UUID, period: str, materiality: float) -> dict[str, Any] | None:
    actual = _marketing_month(db, org, "actual_marketing_pipeline", period, "Actual")
    budget = _marketing_month(db, org, "budget_marketing_pipeline", period, "Budget")
    if not actual or not budget:
        return None
    renamed: dict[str, float] = {}
    if "pipeline" in actual and "pipeline" in budget:
        renamed["pipeline_actual"] = actual["pipeline"]
        renamed["pipeline_budget"] = budget["pipeline"]
    if "mqls" in actual and "mqls" in budget:
        renamed["mql_actual"] = actual["mqls"]
        renamed["mql_budget"] = budget["mqls"]
    if "sqls" in actual and "sqls" in budget:
        renamed["sql_actual"] = actual["sqls"]
        renamed["sql_budget"] = budget["sqls"]
    spend_actual = _program_spend(db, org, period, "Actual")
    spend_budget = _program_spend(db, org, period, "Budget")
    if spend_actual is not None and spend_budget is not None:
        renamed["spend_actual"] = spend_actual
        renamed["spend_budget"] = spend_budget
    channel = _channel_gap(
        db,
        org,
        [period],
        [period],
        "actual_marketing_pipeline",
        "budget_marketing_pipeline",
        "Actual",
        "Budget",
        materiality,
    )
    if channel:
        renamed["channel"] = channel
    return renamed or None


def _program_spend(db: Any, org: uuid.UUID, period: str, scenario: str) -> float | None:
    """GL marketing program spend for one month. A missing month stays missing."""
    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        from app.services.reporting.gl_income_statement import gl_program_spend

        accounts = gl_program_spend(db, org, scenario).get(period)
    except Exception:
        return None
    if not accounts:
        return None
    return round(sum(float(amount) for amount in accounts.values()), 2)


def _program_spend_window(db: Any, org: uuid.UUID, months: list[str], scenario: str) -> float | None:
    total = 0.0
    for month in months:
        amount = _program_spend(db, org, month, scenario)
        if amount is None:
            return None
        total += amount
    return round(total, 2)


def _marketing_efficiency(
    db: Any,
    org: uuid.UUID,
    months: list[str],
    compared_months: list[str],
    materiality: float,
    *,
    compared_with: str,
) -> dict[str, Any] | None:
    """Pipeline, conversion, spend, and one channel close rate. Both windows are required."""
    if not months or not compared_months or len(months) != len(compared_months):
        return None
    current = _sum_marketing(db, org, "actual_marketing_pipeline", months, "Actual") or {}
    prior = _sum_marketing(db, org, "actual_marketing_pipeline", compared_months, "Actual") or {}
    out: dict[str, Any] = {"compared_with": compared_with}
    if "pipeline" in current and "pipeline" in prior:
        out["pipeline"] = current["pipeline"]
        out["pipeline_compared"] = prior["pipeline"]
    if "mqls" in current and "sqls" in current and "mqls" in prior and "sqls" in prior:
        out["mql"] = current["mqls"]
        out["sql"] = current["sqls"]
        out["mql_compared"] = prior["mqls"]
        out["sql_compared"] = prior["sqls"]
    spend = _program_spend_window(db, org, months, "Actual")
    spend_prior = _program_spend_window(db, org, compared_months, "Actual")
    if spend is not None and spend_prior is not None:
        out["spend"] = spend
        out["spend_compared"] = spend_prior
    channel = _channel_gap(
        db,
        org,
        months,
        compared_months,
        "actual_marketing_pipeline",
        "actual_marketing_pipeline",
        "Actual",
        "Actual",
        materiality,
    )
    if channel:
        out["channel"] = channel
    if len(out) == 1:
        return None
    return out


def _sum_marketing(
    db: Any, org: uuid.UUID, table: str, months: list[str], version: str
) -> dict[str, float] | None:
    have = {"pipeline": True, "mqls": True, "sqls": True}
    totals = {key: 0.0 for key in have}
    for month in months:
        row = _marketing_month(db, org, table, month, version)
        if row is None:
            return None
        for key in have:
            if key not in row:
                have[key] = False
            elif have[key]:
                totals[key] += row[key]
    return {key: round(value, 2) for key, value in totals.items() if have[key]} or None


def _channel_gap(
    db: Any,
    org: uuid.UUID,
    months: list[str],
    compared_months: list[str],
    table: str,
    compared_table: str,
    version: str,
    compared_version: str,
    materiality: float,
) -> dict[str, Any] | None:
    current = _channel_window(db, org, table, months, version)
    compared = _channel_window(db, org, compared_table, compared_months, compared_version)
    if not current or not compared:
        return None
    best: dict[str, Any] | None = None
    floor = max(float(materiality or 0.0), 1.0)
    for name, row in current.items():
        other = compared.get(name)
        if not other:
            continue
        pipeline = float(row.get("pipeline") or 0.0)
        other_pipeline = float(other.get("pipeline") or 0.0)
        if pipeline < floor or other_pipeline < floor:
            continue
        rate = float(row.get("won") or 0.0) / pipeline
        other_rate = float(other.get("won") or 0.0) / other_pipeline
        gap = abs(rate - other_rate)
        if gap < 0.05:
            continue
        if best is None or gap > float(best["gap"]) or (
            abs(gap - float(best["gap"])) < 1e-9 and pipeline > float(best["pipeline"])
        ):
            best = {
                "name": name,
                "rate": rate,
                "rate_compared": other_rate,
                "gap": gap,
                "pipeline": pipeline,
            }
    if not best:
        return None
    return {"name": best["name"], "rate": best["rate"], "rate_compared": best["rate_compared"]}


def _channel_window(
    db: Any, org: uuid.UUID, table: str, months: list[str], version: str
) -> dict[str, dict[str, float]] | None:
    totals: dict[str, dict[str, float]] = {}
    for month in months:
        rows = _channel_volumes(db, org, table, month, version)
        if rows is None:
            return None
        for name, slot in rows.items():
            acc = totals.setdefault(name, {"pipeline": 0.0, "won": 0.0})
            acc["pipeline"] += slot["pipeline"]
            acc["won"] += slot["won"]
    return totals


def _channel_volumes(
    db: Any, org: uuid.UUID, table: str, period: str, version: str
) -> dict[str, dict[str, float]] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        if not table_exists(db, table):
            return None
        columns = {
            str(name)
            for (name,) in db.execute(
                text(
                    """
                    select column_name from information_schema.columns
                    where table_schema = 'public' and table_name = :table
                    """
                ),
                {"table": table},
            ).all()
        }
        if "marketing_channel" not in columns or "pipeline_arr_created" not in columns or "closed_won_arr" not in columns:
            return None
        version_sql = "and lower(version) = :version" if "version" in columns else ""
        rows = db.execute(
            text(
                f"""
                select marketing_channel, pipeline_arr_created, closed_won_arr
                from "{table}"
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                  {version_sql}
                """
            ),
            {"org": str(org), "period": period, "version": version.lower()},
        ).mappings()
        out: dict[str, dict[str, float]] = {}
        for row in rows:
            name = str(row.get("marketing_channel") or "").strip()
            if not name or name.upper().startswith("GL:"):
                continue
            pipeline = _number(row.get("pipeline_arr_created"))
            won = _number(row.get("closed_won_arr"))
            if pipeline is None or won is None:
                continue
            slot = out.setdefault(name, {"pipeline": 0.0, "won": 0.0})
            slot["pipeline"] += pipeline
            slot["won"] += abs(won)
        return out
    except Exception:
        return None


def _marketing_month(db: Any, org: uuid.UUID, table: str, period: str, version: str) -> dict[str, float] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        if not table_exists(db, table):
            return None
        columns = {
            str(name)
            for (name,) in db.execute(
                text(
                    """
                    select column_name from information_schema.columns
                    where table_schema = 'public' and table_name = :table
                    """
                ),
                {"table": table},
            ).all()
        }
        wanted = [
            name
            for name in ("mqls", "sqls", "pipeline_arr_created", "ending_pipeline_arr")
            if name in columns
        ]
        if not wanted:
            return None
        version_sql = "and lower(version) = :version" if "version" in columns else ""
        rows = db.execute(
            text(
                f"""
                select {", ".join(wanted)}
                from "{table}"
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                  {version_sql}
                """
            ),
            {"org": str(org), "period": period, "version": version.lower()},
        ).mappings()
        totals: dict[str, float] = {}
        found = False
        for row in rows:
            found = True
            for name in wanted:
                value = _number(row.get(name))
                if value is None:
                    continue
                totals[name] = totals.get(name, 0.0) + value
        if not found:
            return None
        out: dict[str, float] = {}
        if "pipeline_arr_created" in totals:
            out["pipeline"] = round(totals["pipeline_arr_created"], 2)
        if "ending_pipeline_arr" in totals:
            out["ending"] = round(totals["ending_pipeline_arr"], 2)
        if "mqls" in totals:
            out["mqls"] = round(totals["mqls"], 2)
        if "sqls" in totals:
            out["sqls"] = round(totals["sqls"], 2)
        return out or None
    except Exception:
        return None


def _pipeline_trend(db: Any, org: uuid.UUID, period: str) -> dict[str, float | str] | None:
    import calendar

    from app.services.reporting.period_utils import prior_period

    cursor = (period or "").strip()[:7]
    for _ in range(8):
        if not cursor:
            return None
        current = _marketing_month(db, org, "actual_marketing_pipeline", cursor, "Actual")
        prior = _marketing_month(db, org, "actual_marketing_pipeline", _shift_year(cursor, -1), "Actual")
        if current and prior and "ending" in current and "ending" in prior:
            month = int(cursor[5:7])
            return {"month": calendar.month_name[month], "current": current["ending"], "prior": prior["ending"]}
        cursor = prior_period(cursor)
    return None


def _shift_year(period: str, years: int) -> str:
    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return ""
    year, month = text.split("-")
    return f"{int(year) + years}-{month}"


def yoy_customer_stamp(db: Any, org: uuid.UUID, period: str, materiality: float) -> dict[str, Any] | None:
    """Year-over-year customer ending ARR. The same stamp the revenue section cites.

    A missing side, or a stock that does not foot ending ARR, does not become a
    customer count. Monthly waterfall movements are not substituted.
    """
    from app.services.commentary.customer_comparison import compare_customer_stocks

    period = (period or "").strip()[:7]
    year_ago = _year_ago(period)
    if not period or not year_ago:
        return None
    book_now = _subscription_book_rows(db, org, period)
    book_then = _subscription_book_rows(db, org, year_ago)
    if book_now and book_then:
        current, prior, source = book_now, book_then, "subscription_book"
    else:
        current = _load_customer_ending_rows(db, org, period)
        prior = _load_customer_ending_rows(db, org, year_ago)
        source = "ending_arr_stock"
    stamp = compare_customer_stocks(current, prior, materiality=materiality)
    if stamp and source != "subscription_book" and not _stock_foots_waterfall(db, org, period, year_ago, stamp):
        # A movement extract that does not foot ending ARR is not a customer count.
        stamp = None
    if stamp:
        stamp = {**stamp, "source": source}
        if source != "subscription_book":
            older_period = _year_ago(year_ago)
            if older_period:
                older_rows = _load_customer_ending_rows(db, org, older_period)
                older = compare_customer_stocks(prior, older_rows, materiality=materiality)
                if older and older.get("bridge_foots"):
                    stamp = {**stamp, "prior_growth": older.get("buckets") or {}}
    else:
        stamp = {"ships": True, "customers": 0, "customers_prior": 0}
    compared = _new_business_compare(db, org, period, year_ago)
    if compared:
        stamp = {**stamp, "new_business_compare": compared}
    cohort = _renewal_cohort(db, org, period, year_ago)
    if cohort:
        stamp = {**stamp, "renewal_cohort": cohort}
    retention = _retention_pair(db, org, period, year_ago)
    if retention and stamp.get("customers"):
        stamp = {**stamp, "retention": retention}
        mix = _retention_mix(db, org, period, year_ago)
        if mix:
            stamp = {**stamp, "retention_mix": mix}
    marketing = _marketing_efficiency(db, org, [period], [year_ago], materiality, compared_with=_month_label(year_ago) or "last year")
    if marketing:
        stamp = {**stamp, "marketing": marketing}
    if not stamp.get("customers") and not compared and not cohort and not marketing:
        return None
    return stamp


def _attach_customer_stock(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """YoY: cite ending ARR by customer against the same month last year.

    Year to date uses the movement trend, not this month's stock. A missing
    side leaves the stamp empty so the sentence does not invent a customer count.
    """
    kind = (section.comparison_kind or "").strip().lower()
    if (section.section_id or "").strip().lower() != "revenue" or kind != "yoy":
        return section
    period = (section.period or "").strip()[:7]
    stamp = yoy_customer_stamp(db, org, period, materiality)
    if not stamp:
        return section
    update: dict[str, Any] = {"customer_comparison": stamp}
    if stamp.get("customers"):
        update["customer_arr_history"] = {
            "ships": True,
            "status": "pass",
            "source": stamp.get("source") or "ending_arr_stock",
        }
    return section.model_copy(update=update)


def _stock_foots_waterfall(db: Any, org: uuid.UUID, period: str, year_ago: str, stamp: dict[str, Any]) -> bool:
    """True when both ending stocks match the waterfall, or the waterfall cannot be read."""
    current = _waterfall_amount(db, org, period, "ending_arr")
    prior = _waterfall_amount(db, org, year_ago, "ending_arr")
    if current is None or prior is None:
        return True
    ending = _number(stamp.get("ending_arr"))
    ending_prior = _number(stamp.get("ending_arr_prior"))
    if ending is None or ending_prior is None:
        return False
    return abs(ending - current) < 1 and abs(ending_prior - prior) < 1


def _month_end(period: str) -> str:
    import calendar

    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return ""
    year, month = int(text[:4]), int(text[5:7])
    return f"{text}-{calendar.monthrange(year, month)[1]:02d}"


def _month_label(period: str) -> str:
    import calendar

    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return ""
    year, month = int(text[:4]), int(text[5:7])
    if month < 1 or month > 12:
        return ""
    return f"{calendar.month_name[month]} {year}"


def _waterfall_amount(db: Any, org: uuid.UUID, period: str, column: str) -> float | None:
    """Actual ending ARR from open subscriptions, or new business from the opportunities."""
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period or column not in {"ending_arr", "new_business_arr"}:
        return None
    try:
        if column == "ending_arr":
            if not table_exists(db, "actual_subscriptions"):
                return None
            end = _month_end(period)
            found = db.execute(
                text(
                    """
                    select coalesce(sum(cast(current_arr as numeric)), 0), count(*)
                    from actual_subscriptions
                    where organization_id = :org
                      and left(contract_start_date::text, 10) <= :end
                      and (
                        contract_end_date is null
                        or contract_end_date::text = ''
                        or left(contract_end_date::text, 10) >= :end
                      )
                    """
                ),
                {"org": str(org), "end": end},
            ).first()
        else:
            if not table_exists(db, "actual_opportunities"):
                return None
            found = db.execute(
                text(
                    """
                    select coalesce(sum(abs(cast(amount_arr as numeric))), 0), count(*)
                    from actual_opportunities
                    where organization_id = :org
                      and left(cast(period as text), 7) = :period
                      and opportunity_type = 'New Business'
                      and waterfall_type = 'Closed Won'
                    """
                ),
                {"org": str(org), "period": period},
            ).first()
    except Exception:
        return None
    if not found or int(found[1] or 0) < 1:
        return None
    return _number(found[0])


def _subscription_book_rows(db: Any, org: uuid.UUID, period: str) -> list[dict[str, Any]] | None:
    """Customers active on the last day of the month, when their ARR equals the waterfall ending.

    A book that does not foot is not a customer count. The caller keeps the history extract.
    """
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    end = _month_end(period)
    ending = _waterfall_amount(db, org, period, "ending_arr")
    if not end or ending is None:
        return None
    try:
        if not table_exists(db, "actual_subscriptions"):
            return None
        rows = db.execute(
            text(
                """
                select customer_id as customer,
                       sum(cast(current_arr as numeric)) as ending_arr
                from actual_subscriptions
                where organization_id = :org
                  and contract_start_date <= :end
                  and (
                    contract_end_date is null
                    or contract_end_date = ''
                    or contract_end_date >= :end
                  )
                group by customer_id
                """
            ),
            {"org": str(org), "end": end},
        ).mappings()
        loaded = [dict(row) for row in rows if _number(row.get("ending_arr")) is not None]
    except Exception:
        return None
    if not loaded:
        return None
    total = round(sum(_number(row.get("ending_arr")) or 0.0 for row in loaded), 2)
    if abs(total - ending) >= 1:
        return None
    return loaded


def _closed_new_business(db: Any, org: uuid.UUID, period: str) -> dict[str, float] | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        if not table_exists(db, "actual_opportunities"):
            return None
        found = db.execute(
            text(
                """
                select count(distinct customer_id),
                       coalesce(sum(abs(cast(amount_arr as numeric))), 0)
                from actual_opportunities
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                  and opportunity_type = 'New Business'
                  and waterfall_type = 'Closed Won'
                """
            ),
            {"org": str(org), "period": period},
        ).first()
    except Exception:
        return None
    if not found or int(found[0] or 0) < 1:
        return None
    return {"customers": float(found[0]), "amount": round(float(found[1] or 0), 2)}


def _new_business_compare(db: Any, org: uuid.UUID, period: str, year_ago: str) -> dict[str, Any] | None:
    """Cite new business from the closed opportunities in each month."""
    current = _closed_new_business(db, org, period)
    prior = _closed_new_business(db, org, year_ago)
    if not current or not prior:
        return None
    return {
        "customers": int(current["customers"]),
        "amount": current["amount"],
        "customers_prior": int(prior["customers"]),
        "amount_prior": prior["amount"],
        "prior_month": _month_label(year_ago),
    }


def _renewal_cohort(db: Any, org: uuid.UUID, period: str, year_ago: str) -> dict[str, Any] | None:
    """Of the customers who started a year ago, how many renewed this month and how many were flat.

    A month with no renewal rows is omitted. The step, when present, is expansion or contraction.
    """
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    year_ago = (year_ago or "").strip()[:7]
    if not period or not year_ago:
        return None
    try:
        if not table_exists(db, "actual_opportunities"):
            return None
        renewal_rows = db.execute(
            text(
                """
                select count(*)
                from actual_opportunities
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                  and opportunity_type = 'Renewal'
                  and waterfall_type = 'Renewed'
                """
            ),
            {"org": str(org), "period": period},
        ).scalar()
        if int(renewal_rows or 0) < 1:
            return None
        rows = db.execute(
            text(
                """
                with logos as (
                  select distinct customer_id
                  from actual_opportunities
                  where organization_id = :org
                    and left(cast(period as text), 7) = :start
                    and opportunity_type = 'New Business'
                    and waterfall_type = 'Closed Won'
                ),
                renewed as (
                  select customer_id, sum(abs(cast(amount_arr as numeric))) as renewal_arr
                  from actual_opportunities
                  where organization_id = :org
                    and left(cast(period as text), 7) = :period
                    and opportunity_type = 'Renewal'
                    and waterfall_type = 'Renewed'
                  group by customer_id
                ),
                moved as (
                  select customer_id,
                         sum(abs(cast(amount_arr as numeric))) filter (where opportunity_type = 'Expansion') as expansion,
                         sum(abs(cast(amount_arr as numeric))) filter (where opportunity_type = 'Contraction') as contraction
                  from actual_opportunities
                  where organization_id = :org
                    and left(cast(period as text), 7) = :period
                    and opportunity_type in ('Expansion', 'Contraction')
                  group by customer_id
                )
                select l.customer_id,
                       r.renewal_arr,
                       coalesce(m.expansion, 0) as expansion,
                       coalesce(m.contraction, 0) as contraction
                from logos l
                left join renewed r on r.customer_id = l.customer_id
                left join moved m on m.customer_id = l.customer_id
                """
            ),
            {"org": str(org), "period": period, "start": year_ago},
        ).mappings().all()
    except Exception:
        return None
    if not rows:
        return None
    renewed = [row for row in rows if _number(row.get("renewal_arr")) is not None]
    if not renewed:
        return None
    flat = 0
    lifts: list[float] = []
    for row in renewed:
        expansion = _number(row.get("expansion")) or 0.0
        contraction = _number(row.get("contraction")) or 0.0
        base = _number(row.get("renewal_arr")) or 0.0
        if abs(expansion) < 0.5 and abs(contraction) < 0.5:
            flat += 1
            continue
        if base > 0:
            lifts.append((expansion - contraction) / base)
    stepped = len(renewed) - flat
    cohort: dict[str, Any] = {
        "started": len(rows),
        "renewed": len(renewed),
        "flat": flat,
        "stepped": stepped,
        "started_month": _month_label(year_ago),
        "renewed_month": _month_label(period),
    }
    if lifts:
        cohort["average_step"] = round(sum(lifts) / len(lifts) * 100, 1)
    return cohort


def _load_customer_ending_rows(db: Any, org: uuid.UUID, period: str) -> list[dict[str, Any]]:
    """Ending ARR by customer (and product, when the column exists) for one month."""
    period = (period or "").strip()[:7]
    if not period or db is None or org is None:
        return []
    try:
        from sqlalchemy import text

        from app.services.dashboard.query_utils import table_exists

        if not table_exists(db, "actual_customer_arr_history"):
            return []
        columns = {
            str(name)
            for (name,) in db.execute(
                text(
                    """
                    select column_name
                    from information_schema.columns
                    where table_schema = 'public' and table_name = 'actual_customer_arr_history'
                    """
                )
            ).all()
        }
        if "ending_arr" not in columns:
            return []
        name_sql = "customer_name" if "customer_name" in columns else "''"
        id_sql = "customer_id" if "customer_id" in columns else "''"
        product_sql = "product_name" if "product_name" in columns else "''"
        qty_sql = "qty_this_month" if "qty_this_month" in columns else "null"
        uom_sql = "uom" if "uom" in columns else "''"
        rows = db.execute(
            text(
                f"""
                select coalesce(nullif({name_sql}, ''), {id_sql}) as customer,
                       {product_sql} as product,
                       ending_arr,
                       {qty_sql} as qty,
                       {uom_sql} as uom
                from actual_customer_arr_history
                where organization_id = :org
                  and left(cast(period as text), 7) = :period
                """
            ),
            {"org": str(org), "period": period},
        ).mappings()
        return [dict(row) for row in rows]
    except Exception:
        return []


def _retention_mix(db: Any, org: uuid.UUID, period: str, year_ago: str) -> dict[str, Any] | None:
    """One month's book against the month before it, for this year and last year."""
    current = _book_mix(db, org, period)
    prior = _book_mix(db, org, year_ago)
    if not current or not prior:
        return None
    return {"current": current, "prior": prior, "prior_label": _month_label(year_ago) or "last year"}


def _book_mix(db: Any, org: uuid.UUID, period: str) -> dict[str, Any] | None:
    from app.services.commentary.customer_comparison import compare_customer_stocks
    from app.services.reporting.period_utils import prior_period

    period = (period or "").strip()[:7]
    if not period:
        return None
    try:
        previous = prior_period(period)
    except Exception:
        return None
    now = _subscription_book_rows(db, org, period)
    then = _subscription_book_rows(db, org, previous)
    if not now or not then:
        return None
    stamp = compare_customer_stocks(now, then, materiality=1)
    if not stamp or not stamp.get("bridge_foots"):
        return None
    buckets = stamp.get("buckets") or {}
    mix: dict[str, Any] = {}
    for key in ("new_customers", "expansion", "contraction", "churn"):
        amount = _number((buckets.get(key) or {}).get("amount"))
        if amount is None:
            return None
        mix[key] = {"amount": amount}
    beginning = _number(stamp.get("ending_arr_prior"))
    if beginning is None:
        return None
    mix["beginning"] = {"amount": beginning}
    return mix


def _retention_pair(db: Any, org: uuid.UUID, period: str, year_ago: str) -> dict[str, float] | None:
    """Net dollar retention this close and the same month last year. Both sides required."""
    current = _waterfall_rate(db, org, period, "net_dollar_retention_rate")
    prior = _waterfall_rate(db, org, year_ago, "net_dollar_retention_rate")
    if current is None or prior is None:
        return None
    return {"current": current, "prior": prior}


def _waterfall_rate(db: Any, org: uuid.UUID, period: str, column: str) -> float | None:
    from sqlalchemy import text

    from app.services.dashboard.query_utils import table_exists

    period = (period or "").strip()[:7]
    if not period:
        return None
    table = "actual_mrr_waterfall"
    try:
        if not table_exists(db, table):
            table = "actual_arr_waterfall"
            if not table_exists(db, table):
                return None
        found = db.execute(
            text(
                f"""
                select {column}
                from "{table}"
                where organization_id = :org and left(cast(period as text), 7) = :period
                limit 1
                """
            ),
            {"org": str(org), "period": period},
        ).first()
    except Exception:
        return None
    if not found:
        return None
    return _number(found[0])


def _year_ago(period: str) -> str:
    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return ""
    year, month = text.split("-")
    try:
        return f"{int(year) - 1:04d}-{month}"
    except ValueError:
        return ""


def _attach_product_usage(section: RevenueSectionIn, db: Any, org: uuid.UUID) -> RevenueSectionIn:
    """m2-g7 / m2-g9: cite meters only when they match the comparison window."""
    from app.services.commentary.product_usage import (
        product_usage_for_period,
        stamp_product_usage,
        usage_rows_for_comparison,
    )

    if (section.section_id or "").strip().lower() not in {"revenue", "cogs"}:
        return section
    kind = (section.comparison_kind or "").strip().lower()
    current = product_usage_for_period(db, org, section.period or "")
    prior: list[dict[str, Any]] = []
    if kind == "yoy":
        prior = product_usage_for_period(db, org, _year_ago(section.period or ""))
    rows = usage_rows_for_comparison(kind, current, prior)
    return section.model_copy(update={"product_usage": stamp_product_usage(rows)})


def _load_revenue_events(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> list[dict[str, Any]]:
    from app.services.reporting.period_utils import to_period
    from app.services.reporting.source_trace import customer_movements, forecast_month_deals

    kind = (section.comparison_kind or "").strip().lower()
    period = to_period(section.period)
    if kind == "forecast":
        expected, closed = forecast_month_deals(db, org, period)
        loaded = pipeline_review(expected, closed, materiality)
    elif kind in {"qtd", "ytd", "qoq"}:
        loaded = _aggregate_customer_movements(db, org, period, kind, materiality, ytd_months=section.ytd_months)
    else:
        loaded = brief_movements(customer_movements(db, org, period), materiality)
    return sorted(
        loaded,
        key=lambda item: (-abs(float(item.get("amount") or 0)), str(item.get("customer") or "")),
    )[:FLUX_EVENT_CAP]


def _window_periods(period: str, kind: str, *, ytd_months: int | None = None) -> list[str]:
    from app.services.reporting.period_utils import prior_period, to_period

    end = to_period(period)
    if kind == "qoq" or kind == "qtd":
        count = 3
    elif kind == "ytd":
        count = max(1, int(ytd_months or materiality_months_for_kind("ytd", ytd_months=ytd_months)))
    else:
        return [end]
    periods = [end]
    cursor = end
    for _ in range(count - 1):
        cursor = prior_period(cursor)
        periods.append(cursor)
    periods.reverse()
    return periods


def _aggregate_customer_movements(
    db: Any,
    org: uuid.UUID,
    period: str,
    kind: str,
    materiality: float,
    *,
    ytd_months: int | None = None,
) -> list[dict[str, Any]]:
    from app.services.reporting.source_trace import customer_movements

    totals: dict[tuple[str, str], dict[str, Any]] = {}
    for month in _window_periods(period, kind, ytd_months=ytd_months):
        for row in customer_movements(db, org, month) or []:
            customer = str(row.get("customer") or "").strip()
            bucket = str(row.get("type") or row.get("bucket") or "").strip() or "Movement"
            if not customer:
                continue
            amount = float(row.get("amount") or 0)
            key = (bucket, customer)
            slot = totals.setdefault(
                key,
                {"bucket": bucket, "customer": customer, "amount": 0.0, "outcome": "occurred", "measure": "arr_movement"},
            )
            slot["amount"] = float(slot["amount"]) + amount
    rows = [
        {"type": item["bucket"], "customer": item["customer"], "amount": item["amount"], "outcome": "occurred"}
        for item in totals.values()
    ]
    return brief_movements(rows, materiality)


def _aggregate_events_across_window(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """Sum MoM flux counterparties across QTD/YTD months; name once with the total."""
    kind = (section.comparison_kind or "").strip().lower()
    if kind not in {"qtd", "ytd", "qoq"} or not section.period:
        return section
    try:
        from app.services.reporting.period_utils import to_period
        from app.services.warehouse.compile_flux_events import brief_flux_for_rollup, load_flux_events

        section_id = (section.section_id or "").strip().lower()
        flux_section = FLUX_SECTION_BY_ID.get(section_id, "opex")
        account_numbers = _account_numbers_from_lines(section.lines)
        totals: dict[tuple[str, str, str], dict[str, Any]] = {}
        for month in _window_periods(section.period, kind, ytd_months=section.ytd_months):
            rows = load_flux_events(db, org, to_period(month), section=flux_section, account_numbers=None)
            rows = _filter_flux_rows_for_section(rows, section_id=section_id, account_numbers=account_numbers)
            for row in brief_flux_for_rollup(rows, materiality=materiality):
                customer = str(row.get("customer") or "").strip()
                if not customer:
                    continue
                key = (
                    str(row.get("department") or ""),
                    str(row.get("account_number") or ""),
                    customer,
                )
                slot = totals.setdefault(key, dict(row))
                slot["amount"] = float(slot.get("amount") or 0) + float(row.get("amount") or 0)
        loaded = sorted(
            totals.values(),
            key=lambda item: (-abs(float(item.get("amount") or 0)), str(item.get("customer") or "")),
        )[:FLUX_EVENT_CAP]
        return section.model_copy(update={"events": [CustomerEventIn.model_validate(item) for item in loaded]})
    except Exception:
        return section


def labor_drivers_from_bridge(
    bridge_result: dict[str, Any],
    *,
    department: str = "",
    materiality: float = MATERIALITY_DEFAULT,
) -> tuple[list[RevenueDriverIn], FeedGapIn | None]:
    """Map labor_cost_bridge printed bars to same-measure Why drivers (volume/rate/timing)."""
    from app.services.commentary.labor_cost_bridge import CATEGORY

    if not bridge_result.get("ships"):
        reason = str(bridge_result.get("reason") or "labor bridge withheld")
        amount = None
        for check in bridge_result.get("checks") or []:
            if check.get("check") == "bars foot to the labor change" and not check.get("ok"):
                amount = abs(float(check.get("bars") or 0) - float(check.get("change") or 0))
        return [], FeedGapIn(
            source="labor_bridge",
            amount=amount,
            reason=reason if "tie" in reason.lower() or "foot" in reason.lower()
            else f"{reason} — labor detail was not used",
        )
    drivers: list[RevenueDriverIn] = []
    dept = (department or "").strip()
    for bar in bridge_result.get("printed_bars") or []:
        key = str(bar.get("key") or "")
        amount = _number(bar.get("amount"))
        if amount is None or abs(amount) < materiality:
            continue
        base_label = str(bar.get("label") or CATEGORY.get(key) or key)
        if key in {"hires", "departures"}:
            label = f"volume ({base_label})"
        elif key == "rate":
            label = f"rate ({base_label})"
        elif key == "timing":
            label = f"timing ({base_label})"
        else:
            label = base_label
        drivers.append(
            RevenueDriverIn(
                label=label,
                variance=amount,
                measure=MEASURE_LABOR_BRIDGE,
                id=f"labor:{dept}:{key}" if dept else f"labor:{key}",
                entry_type=key,
            )
        )
    return drivers, None


def _line_matches_labor_department(line: RevenueLineIn, department: str) -> bool:
    """Match a commentary line to a labor-bridge department (label, department field, or comp+dept)."""
    from app.services.commentary.standard_checks import KIND_COMPENSATION, classify_account_kind

    target = (department or "").strip().casefold()
    if not target:
        return False
    label = str(line.label or "").strip()
    line_dept = str(line.department or "").strip()
    if label.casefold() == target:
        return True
    if line_dept and line_dept.casefold() == target:
        return True
    if target in label.casefold() and classify_account_kind(label, driver_label=line_dept) == KIND_COMPENSATION:
        return True
    return False


def department_bridge_as_labor_result(dept_row: dict[str, Any]) -> dict[str, Any]:
    """Adapt workforce MoM department bridge rows into labor_cost_bridge ships shape."""
    ties = bool(dept_row.get("ties"))
    bars_in = list(dept_row.get("bars") or [])
    printed = []
    for bar in bars_in:
        key = str(bar.get("key") or "").strip() or "reconciling"
        amount = _number(bar.get("amount"))
        if amount is None:
            continue
        printed.append(
            {
                "key": key,
                "amount": amount,
                "label": str(bar.get("label") or key),
                "display": None,
                "privacy": False,
            }
        )
    begin = _number(dept_row.get("beginning"))
    end = _number(dept_row.get("ending"))
    change = _number(dept_row.get("change"))
    if change is None and begin is not None and end is not None:
        change = end - begin
    bar_sum = sum(float(b["amount"]) for b in printed)
    footed = change is None or abs(bar_sum - float(change)) <= 1.0
    if not ties or not footed:
        return {
            "ships": False,
            "status": "withheld",
            "reason": (
                "labor bridge does not tie to GL compensation"
                if not ties or not footed
                else "labor bridge withheld"
            ),
            "checks": [
                {
                    "check": "bars foot to the labor change",
                    "bars": bar_sum,
                    "change": change,
                    "ok": bool(ties and footed),
                }
            ],
            "printed_bars": [],
        }
    return {
        "ships": True,
        "status": "pass",
        "printed_bars": printed,
        "checks": [
            {
                "check": "bars foot to the labor change",
                "bars": bar_sum,
                "change": change,
                "ok": True,
            }
        ],
        "facts": {
            "labor_cost": {
                "prior": begin,
                "current": end,
                "change": change,
            }
        },
    }


def apply_labor_bridge_to_section(
    section: RevenueSectionIn,
    *,
    department: str,
    bridge_result: dict[str, Any],
    materiality: float | None = None,
) -> RevenueSectionIn:
    """Attach volume/rate/timing drivers (or a feed_gap) from one labor_cost_bridge result."""
    floor = materiality if materiality is not None else (
        section.materiality if section.materiality and section.materiality > 0 else MATERIALITY_DEFAULT
    )
    drivers, gap = labor_drivers_from_bridge(bridge_result, department=department, materiality=floor)
    feed_gaps = list(section.feed_gaps or [])
    if gap is not None:
        # Normalize source to the evidence-web feed id.
        feed_gaps.append(
            FeedGapIn(
                source="labor_cost_bridge",
                amount=gap.amount,
                reason=gap.reason or "labor bridge withheld — labor detail was not used",
            )
        )
        return section.model_copy(update={"feed_gaps": feed_gaps})
    if not drivers:
        return section
    lines: list[RevenueLineIn] = []
    matched = False
    for line in section.lines:
        if not _line_matches_labor_department(line, department):
            lines.append(line)
            continue
        matched = True
        existing = list(line.drivers)
        labels = {str(item.label or "").casefold() for item in existing}
        for driver in drivers:
            if driver.label.casefold() in labels:
                continue
            existing.append(driver)
        lines.append(line.model_copy(update={"drivers": existing}))
    if not matched:
        return section.model_copy(update={"feed_gaps": feed_gaps})
    # Stamp feed so evidence webs mark labor_cost_bridge attached (m2-g1).
    stamp = {
        "ships": True,
        "status": "pass",
        "department": department,
        "printed_bars": list(bridge_result.get("printed_bars") or []),
    }
    existing_stamp = section.labor_cost_bridge if isinstance(section.labor_cost_bridge, dict) else None
    if existing_stamp and existing_stamp.get("ships"):
        depts = list(existing_stamp.get("departments") or [])
        if department and department not in depts:
            depts.append(department)
        stamp = {
            **existing_stamp,
            "ships": True,
            "departments": depts or [department],
            "printed_bars": existing_stamp.get("printed_bars") or stamp["printed_bars"],
        }
    else:
        stamp = {**stamp, "departments": [department] if department else []}
    return section.model_copy(
        update={"lines": lines, "feed_gaps": feed_gaps, "labor_cost_bridge": stamp}
    )


def _attach_labor_bridge_drivers(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> tuple[RevenueSectionIn, list[FeedGapIn]]:
    """MoM/Budget/Forecast: attach labor-bridge bars when roster+GL payroll load and foot.

    m2-g1: cite labor volume/rate/timing only from an attached bridge that ships; otherwise
    queue a precise labor_cost_bridge feed gap — never invent HC narrative.
    """
    kind = (section.comparison_kind or "").strip().lower()
    section_id = (section.section_id or "").strip().lower()
    gaps: list[FeedGapIn] = []
    if kind not in {"budget", "forecast", "mom"} or section_id not in FLUX_SECTION_IDS | {"revenue", "total_opex"}:
        return section, gaps
    gaps.extend(section.feed_gaps or [])

    period = (section.period or "").strip()
    if not period:
        return section, gaps

    try:
        from app.services.reporting.account_activity import compensation_bridges_by_period

        by_period = compensation_bridges_by_period(db, org, [period])
        departments = list(by_period.get(period) or [])
    except Exception:
        departments = []

    if not departments:
        gaps.append(
            FeedGapIn(
                source="labor_cost_bridge",
                amount=None,
                reason=(
                    "Need feed 'labor_cost_bridge' (Labor cost bridge) before citing "
                    "driver 'labor_bridge_bars'. Do not invent the cause."
                ),
            )
        )
        return section.model_copy(update={"feed_gaps": gaps}), gaps

    allowed_depts = OPEX_DEPARTMENTS_BY_SECTION.get(section_id)
    updated = section
    shipped: list[dict[str, Any]] = []
    for row in departments:
        name = str(row.get("department") or "").strip()
        if not name:
            continue
        if allowed_depts is not None and name.casefold() not in allowed_depts:
            # Allow exact labels that appear on section lines even when outside the map.
            if not any(_line_matches_labor_department(line, name) for line in section.lines):
                continue
        bridge_result = department_bridge_as_labor_result(row)
        if bridge_result.get("ships"):
            shipped.append({"department": name, **bridge_result})
        updated = apply_labor_bridge_to_section(
            updated,
            department=name,
            bridge_result=bridge_result,
            materiality=materiality,
        )

    if shipped:
        # Company snapshot for evidence-web attachment (any shipping dept is enough).
        stamp = {
            "ships": True,
            "status": "pass",
            "departments": [s.get("department") for s in shipped],
            "printed_bars": shipped[0].get("printed_bars") or [],
        }
        updated = updated.model_copy(update={"labor_cost_bridge": stamp, "feed_gaps": list(updated.feed_gaps or [])})
    else:
        # Bridges loaded but none tied — already queued per-dept via apply_labor_bridge.
        updated = updated.model_copy(update={"feed_gaps": list(updated.feed_gaps or [])})

    # Refresh gaps from section after applies.
    gaps = list(updated.feed_gaps or [])
    return updated, gaps


def _attach_prior_unusual_events(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """Tag prior-period reversals / one-time offsets when flux carries entry types."""
    kind = (section.comparison_kind or "").strip().lower()
    if kind != "mom" or (section.section_id or "").strip().lower() not in FLUX_SECTION_IDS:
        return section
    events = list(section.events or [])
    changed = False
    for index, event in enumerate(events):
        entry = (event.entry_type or event.tag or "").strip().lower()
        event_kind = (event.event_kind or "").strip()
        if event_kind == "credit_reversal" and not entry:
            events[index] = event.model_copy(
                update={"entry_type": "reversal", "tag": event.tag or "reversal"}
            )
            changed = True
        elif entry in {"accrual", "reversal", "reclassification", "true-up", "true_up", "one-time", "one_time"}:
            if not event.tag:
                events[index] = event.model_copy(update={"tag": entry.replace("_", "-")})
                changed = True
    return section.model_copy(update={"events": events}) if changed else section


def _attach_headcount_facts(section: RevenueSectionIn, db: Any, org: uuid.UUID) -> RevenueSectionIn:
    """Actual headcount is the payroll register. Budget and forecast stay on their own files."""
    if (section.section_id or "").strip().lower() not in FLUX_SECTION_IDS | {"revenue"}:
        return section
    if not section.period:
        return section
    from app.services.commentary.operating_window import closed_quarter_months
    from app.services.reporting.period_utils import prior_period, to_period
    from app.services.workforce.register_headcount import section_headcount

    period = to_period(section.period)
    kind = (section.comparison_kind or "").strip().lower()
    if kind not in {"mom", "yoy", "ytd", "qoq", "qtd", "budget", "forecast"}:
        return section
    if kind == "qoq" and not closed_quarter_months(period):
        return section
    if kind == "mom":
        other = prior_period(period)
    elif kind in {"yoy", "ytd"}:
        other = _year_ago(period)
    elif kind == "qoq":
        other = prior_period(closed_quarter_months(period)[0])
    elif kind == "qtd":
        other = _shift_months(period, -3)
    else:
        other = period
    section_id = (section.section_id or "").strip().lower()
    current_counts = section_headcount(db, org, period, section_id)
    if current_counts is None or not other:
        return section
    if kind in {"budget", "forecast"}:
        other_counts = _scenario_headcount(db, org, period, "Budget" if kind == "budget" else "Forecast")
    else:
        other_counts = section_headcount(db, org, other, section_id) or {}
    names = set(current_counts) | set(other_counts)
    by_dept = {
        dept.casefold(): {
            "department": dept,
            "current": current_counts.get(dept, 0),
            "base": other_counts.get(dept) if kind in {"budget", "forecast"} else other_counts.get(dept, 0),
        }
        for dept in names
    }
    if not by_dept:
        return section
    lines: list[RevenueLineIn] = []
    for line in section.lines:
        label = str(line.label or "").strip()
        match = None
        for key, bucket in by_dept.items():
            if key == label.casefold() or key in label.casefold() or label.casefold() in key:
                match = bucket
                break
        facts = [fact for fact in line.facts if str(fact.label or "").strip().casefold() != "headcount"]
        if match is None or match.get("base") is None:
            lines.append(line.model_copy(update={"facts": facts}))
            continue
        facts.append(
            RevenueFactIn(
                label="headcount",
                current=match["current"],
                base=match["base"],
            )
        )
        lines.append(line.model_copy(update={"facts": facts}))
    return section.model_copy(update={"lines": lines})


def _shift_months(period: str, offset: int) -> str:
    year, month = int(period[:4]), int(period[5:7])
    month += offset
    while month < 1:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


def _scenario_headcount(db: Any, org: uuid.UUID, period: str, scenario: str) -> dict[str, int]:
    """Heads from the budget file or the forecast file. A missing department stays missing."""
    from app.services.reporting.export.data_collector import _load_headcount
    from app.services.reporting.period_utils import to_period

    counts: dict[str, int] = {}
    for row in _load_headcount(db, org, period, period):
        if str(getattr(row, "scenario", "") or "") != scenario:
            continue
        if to_period(str(row.period)[:7]) != period:
            continue
        department = str(row.department or "").strip()
        if department and row.headcount is not None:
            counts[department] = int(row.headcount)
    return counts


def _attach_marketing_channel_events(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    """Channel spend MoM grain on the Marketing line (S&M), evidence-only."""
    if (section.section_id or "").strip().lower() != "sm":
        return section
    if (section.comparison_kind or "").strip().lower() != "mom" or not section.period:
        return section
    from app.services.reporting.export.multi_scenario import collect_marketing_channel_comparison
    from app.services.reporting.period_utils import prior_period, to_period

    period = to_period(section.period)
    prior = prior_period(period)
    block = collect_marketing_channel_comparison(
        db, org, start_period=prior, end_period=period
    )
    if block is None:
        return section
    actual = list(getattr(block, "actual", None) or [])
    by_channel: dict[str, dict[str, float]] = {}
    for row in actual:
        name = str(getattr(row, "marketing_channel", "") or "").strip()
        if not name or name.upper().startswith("GL:"):
            continue
        row_period = to_period(str(getattr(row, "period", "") or "")[:7])
        spend = _number(getattr(row, "marketing_spend", None))
        if spend is None:
            continue
        slot = by_channel.setdefault(name, {})
        if row_period == period:
            slot["current"] = spend
        elif row_period == prior:
            slot["base"] = spend
    deltas: list[tuple[str, float, float, float]] = []
    for name, slot in by_channel.items():
        current = slot.get("current")
        base = slot.get("base")
        if current is None or base is None:
            continue
        delta = current - base
        if abs(delta) < materiality:
            continue
        deltas.append((name, delta, base, current))
    deltas.sort(key=lambda item: abs(item[1]), reverse=True)
    if not deltas:
        return section
    existing = list(section.events or [])
    for name, delta, base, current in deltas[:3]:
        existing.append(
            CustomerEventIn(
                bucket="Channel",
                customer=name,
                amount=delta,
                others=0,
                others_amount=0,
                outcome="occurred",
                department="Marketing",
                event_kind="vendor_spend",
                prior_amount=base,
                current_amount=current,
                tag="campaign",
            )
        )
    return section.model_copy(update={"events": existing[: FLUX_EVENT_CAP + 3]})


def _account_numbers_from_lines(lines: list[RevenueLineIn]) -> set[str]:
    found: set[str] = set()
    for line in lines:
        explicit = str(getattr(line, "account_number", "") or "").strip()
        if explicit:
            found.add(explicit)
        match = re.match(r"^(\d+)\b", str(line.label or "").strip())
        if match:
            found.add(match.group(1))
    return found


def _department_allowed(department: str, allow: frozenset[str]) -> bool:
    text = str(department or "").strip().lower()
    if not text:
        return False
    if text in allow:
        return True
    return any(token in text or text in token for token in allow)


def _filter_flux_rows_for_section(
    rows: list[dict[str, Any]],
    *,
    section_id: str,
    account_numbers: set[str],
) -> list[dict[str, Any]]:
    """Scope opex rows to the function card. Never fail-open to the full opex table."""
    filtered = list(rows)
    if account_numbers:
        wanted = {str(a).strip() for a in account_numbers if str(a).strip()}
        filtered = [
            row
            for row in filtered
            if str(row.get("account_number") or "").strip() in wanted
        ]
    if section_id == "cogs":
        # Warehouse load is already section=cogs; keep those rows (optionally account-narrowed).
        return filtered
    dept_allow = OPEX_DEPARTMENTS_BY_SECTION.get(section_id)
    if dept_allow is not None:
        return [
            row
            for row in filtered
            if _department_allowed(str(row.get("department") or ""), dept_allow)
        ]
    # unmapped / unknown without accounts → empty (do not dump all opex).
    if account_numbers:
        return filtered
    return []


def _attach_integrity_continuity(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> tuple[RevenueSectionIn, list[FeedGapIn]]:
    """m2-g5: disclose hist vs close / rewritten-history breaks; never invent ops for them."""
    from app.services.commentary.integrity_continuity import (
        feed_gaps_for_continuity,
        load_arr_history_status,
        mismatch_from_arr_history_status,
        mismatch_from_waterfall_foot_fail,
        stamp_integrity_continuity,
    )

    del materiality
    gaps: list[FeedGapIn] = []
    section_id = (section.section_id or "").strip().lower()
    kind = (section.comparison_kind or "").strip().lower()
    # Continuity matters most on MoM Actual close commentary (revenue + opex cards).
    if kind not in {"mom", "qtd", "ytd", "qoq"}:
        return section, gaps
    if section_id not in FLUX_SECTION_IDS | {"revenue", "total_opex"}:
        return section, gaps

    mismatches: list[dict[str, Any]] = []
    checked = False
    # Prefer an explicit stamp already on the section (tests / upstream).
    existing = section.integrity_continuity if isinstance(section.integrity_continuity, dict) else None
    if existing and existing.get("ships") and existing.get("mismatches") is not None:
        stamp = existing
        checked = True
    else:
        if section_id == "revenue" and (section.period or "").strip():
            status = load_arr_history_status(db, org, section.period or "")
            # Only mark checked when DB answered (or period empty skipped).
            if db is not None and org is not None:
                checked = True
                mismatch = mismatch_from_arr_history_status(period=section.period or "", status=status)
                if mismatch:
                    mismatches.append(mismatch)
            elif status is not None:
                checked = True
                mismatch = mismatch_from_arr_history_status(period=section.period or "", status=status)
                if mismatch:
                    mismatches.append(mismatch)
        foot = mismatch_from_waterfall_foot_fail(
            section.arr_waterfall if isinstance(section.arr_waterfall, dict) else None
        )
        if foot:
            checked = True
            mismatches.append(foot)
        stamp = stamp_integrity_continuity(mismatches, checked=checked)

    if not stamp:
        return section, gaps
    for raw in feed_gaps_for_continuity(stamp):
        gaps.append(
            FeedGapIn(
                source=str(raw.get("source") or "integrity_continuity"),
                amount=_number(raw.get("amount")),
                reason=str(raw.get("reason") or ""),
            )
        )
    return section.model_copy(update={"integrity_continuity": stamp}), gaps


def _attach_operational_facts(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> tuple[RevenueSectionIn, list[FeedGapIn]]:
    """m2-g4: stamp loaded counts/rates/HC, or queue ops/roster feeds — never invent."""
    from app.services.commentary.operational_facts import (
        collect_ops_fact_rows,
        feed_gaps_for_missing_ops,
        material_ops_targets,
        stamp_headcount_roster,
        stamp_operational_volumes,
    )

    del db, org  # Facts already attached on lines (HC / implementations / usage).
    gaps: list[FeedGapIn] = []
    kind = (section.comparison_kind or "").strip().lower()
    if kind not in {"mom", "budget", "forecast", "qtd", "ytd", "qoq", "yoy"}:
        return section, gaps

    targets = material_ops_targets(section.lines, materiality=materiality)
    rows = collect_ops_fact_rows(targets)
    ops_stamp = stamp_operational_volumes(rows)
    hc_stamp = stamp_headcount_roster(targets)
    for raw in feed_gaps_for_missing_ops(targets):
        gaps.append(
            FeedGapIn(
                source=str(raw.get("source") or ""),
                amount=_number(raw.get("amount")),
                reason=str(raw.get("reason") or ""),
            )
        )
    updates: dict[str, Any] = {}
    if ops_stamp:
        updates["operational_volumes"] = ops_stamp
    if hc_stamp:
        updates["headcount_roster"] = hc_stamp
    if not updates:
        return section, gaps
    return section.model_copy(update=updates), gaps


def _attach_arr_revenue_why(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> tuple[RevenueSectionIn, list[FeedGapIn]]:
    """m2-g3: stamp customer ARR + waterfall when present/footing; else queue missing feeds."""
    from app.services.commentary.arr_revenue_why import (
        arr_customer_events,
        feed_gaps_for_missing_arr_why,
        material_subscription_targets,
        scope_arr_events_to_subscription,
        stamp_arr_waterfall,
        stamp_customer_arr_history,
        subscription_has_arr_facts,
    )

    del db, org  # Bridge input from DW is optional; facts/events already on the section.
    gaps: list[FeedGapIn] = []
    if (section.section_id or "").strip().lower() != "revenue":
        return section, gaps
    if (section.comparison_kind or "").strip().lower() not in {"mom", "forecast", "qtd", "ytd", "qoq"}:
        return section, gaps

    sub_label = _subscription_line_label(section)
    scoped_events = scope_arr_events_to_subscription(list(section.events or []), subscription_label=sub_label)
    # Re-validate scoped dicts back into models when needed.
    normalized: list[CustomerEventIn] = []
    for item in scoped_events:
        if isinstance(item, CustomerEventIn):
            normalized.append(item)
        else:
            normalized.append(CustomerEventIn.model_validate(item))

    customers = arr_customer_events(normalized)
    history = stamp_customer_arr_history(customers)
    existing_wf = section.arr_waterfall if isinstance(section.arr_waterfall, dict) else None
    if existing_wf and existing_wf.get("source") == "net_new_arr_bridge":
        waterfall = existing_wf
    else:
        waterfall = stamp_arr_waterfall(has_arr_facts=subscription_has_arr_facts(section.lines))

    targets = material_subscription_targets(section.lines, materiality=materiality)
    for raw in feed_gaps_for_missing_arr_why(targets, history_stamp=history, waterfall_stamp=waterfall):
        gaps.append(
            FeedGapIn(
                source=str(raw.get("source") or ""),
                amount=_number(raw.get("amount")),
                reason=str(raw.get("reason") or ""),
            )
        )

    updates: dict[str, Any] = {"events": normalized}
    if history:
        updates["customer_arr_history"] = history
    if waterfall:
        updates["arr_waterfall"] = waterfall
    return section.model_copy(update=updates), gaps


def _attach_vendor_opex_why(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> tuple[RevenueSectionIn, list[FeedGapIn]]:
    """m2-g2: stamp top software/vendor counterparties (and usage), or queue the flux feed."""
    from app.services.commentary.vendor_opex_why import (
        counterparties_for_targets,
        feed_gaps_for_missing_vendor_why,
        material_vendor_targets,
        stamp_vendor_counterparties,
        vendor_usage_for_period,
    )

    kind = (section.comparison_kind or "").strip().lower()
    section_id = (section.section_id or "").strip().lower()
    gaps: list[FeedGapIn] = []
    if kind not in {"mom", "budget", "forecast", "qtd", "ytd", "qoq"}:
        return section, gaps
    if section_id not in FLUX_SECTION_IDS | {"total_opex"}:
        return section, gaps

    targets = material_vendor_targets(section.lines, materiality=materiality)
    parties = counterparties_for_targets(list(section.events or []), targets)
    usage = None
    try:
        usage = vendor_usage_for_period(db, org, section.period or "")
    except Exception:
        usage = None

    updates: dict[str, Any] = {}
    stamp = stamp_vendor_counterparties(parties)
    if stamp:
        updates["vendor_counterparties"] = stamp
    if usage:
        updates["vendor_usage"] = usage

    for raw in feed_gaps_for_missing_vendor_why(targets, parties=parties, usage=usage):
        gaps.append(
            FeedGapIn(
                source=str(raw.get("source") or "gl_flux_events"),
                amount=_number(raw.get("amount")),
                reason=str(raw.get("reason") or ""),
            )
        )
    if not updates:
        return section, gaps
    return section.model_copy(update=updates), gaps


def _attach_flux_events(
    section: RevenueSectionIn,
    db: Any,
    org: uuid.UUID,
    materiality: float,
) -> RevenueSectionIn:
    try:
        from app.services.reporting.period_utils import to_period
        from app.services.warehouse.compile_flux_events import brief_flux_for_rollup, load_flux_events

        section_id = (section.section_id or "").strip().lower()
        flux_section = FLUX_SECTION_BY_ID.get(section_id, "opex")
        account_numbers = _account_numbers_from_lines(section.lines)
        # Load the warehouse section, then narrow in-process (dept + accounts).
        # Passing account_numbers into load_flux_events also admits blank-account rows.
        rows = load_flux_events(
            db,
            org,
            to_period(section.period),
            section=flux_section,
            account_numbers=None,
        )
        rows = _filter_flux_rows_for_section(
            rows,
            section_id=section_id,
            account_numbers=account_numbers,
        )
        loaded = brief_flux_for_rollup(rows, materiality=materiality)[:FLUX_EVENT_CAP]
    except Exception:
        loaded = []
    return section.model_copy(update={"events": [CustomerEventIn.model_validate(item) for item in loaded]})


def _other_accounts_remainder(
    variance: float | None,
    facts: list[dict[str, Any]],
    drivers: list[dict[str, Any]],
    *,
    materiality: float = MATERIALITY_DEFAULT,
    materiality_months: int = 1,
) -> float | None:
    """Driver-list remainder — other accounts, not an unresolved plug.

    Facts and non-variance measures never reduce the remainder. Only
    same-measure variance_dollars (and labor/allocation/reclass) drivers do.
    """
    del facts  # Facts are display context, not variance attribution.
    same_measure = [
        driver
        for driver in drivers
        if str(driver.get("measure") or MEASURE_VARIANCE_DOLLARS) in REMAINDER_MEASURES
    ]
    ranked = rank_why(
        variance,
        same_measure,
        materiality=materiality,
        materiality_months=materiality_months,
    )
    rest = ranked.remainder
    if rest is None or abs(rest) < 1e-9:
        return None
    return rest


def unexplained_plug(
    *,
    amount: float | None,
    label: str,
    resolve_hint: str,
) -> dict[str, Any] | None:
    """True unresolved gap — call out the dollars and point the reader at follow-up work."""
    value = _number(amount)
    hint = str(resolve_hint or "").strip()
    if value is None or abs(value) < 1 or not hint:
        return None
    return {
        "kind": "unexplained",
        "label": str(label or "Unresolved").strip() or "Unresolved",
        "amount": value,
        "must_name": True,
        "resolve_hint": hint,
    }


_NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_LARGELY_RE = re.compile(r"\b(?:largely|nearly flat|almost flat)\b", re.IGNORECASE)
_RESTATE_RE = re.compile(r"moved with (?:the )?(?:total|revenue)|with total revenue", re.IGNORECASE)
_UNEXPLAINED_WORD = re.compile(r"\bunexplained\b", re.IGNORECASE)
_OTHER_ACCOUNTS_WORD = re.compile(r"\bother accounts?\b", re.IGNORECASE)
_EFFECT_PHRASE = re.compile(
    r"^(?:the |a |an )?(?:overall |total |revenue |parent )?"
    r"(?:increase|decrease|decline|growth|change|variance|gain|drop)$",
    re.IGNORECASE,
)
_EFFECT_HEAD = re.compile(
    r"^(?:the |a |an )?(?:overall |total |revenue |parent )?"
    r"(?:increase|decrease|decline|growth|change|variance|gain|drop)\b",
    re.IGNORECASE,
)
_FACT_CONTINUATION = re.compile(
    r"^(?:,?\s*)?(?:as|while|with)\s+\S.+\b(?:rose|fell|declined|increased|decreased|dropped|grew|unchanged)\b",
    re.IGNORECASE,
)


def _stated_numbers(paragraph: str) -> list[float]:
    cleaned = paragraph.replace("−", "-").replace("–", "-")
    found = []
    for match in _NUMBER_RE.finditer(cleaned):
        raw = match.group(0).replace(",", "")
        try:
            found.append(abs(float(raw)))
        except ValueError:
            continue
    return found


def _scaled_amount(stated: float, allowed: set[float]) -> bool:
    """94.65, 94.6, and 95 can all be the same evidence amount in thousands."""
    if stated <= 0 or stated >= 10000:
        return False
    for scale, floor in ((1_000, 1_000), (1_000_000, 100_000)):
        for item in allowed:
            if item < floor:
                continue
            for digits in (0, 1, 2):
                if abs(round(item / scale, digits) - stated) <= 0.05:
                    return True
    return False


def _number_allowed(stated: float, allowed: set[float]) -> bool:
    for item in allowed:
        gap = 0.51 if stated >= 100 or item >= 100 else 0.05
        if abs(stated - item) <= gap:
            return True
    return False


_CURRENCY_RE = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)(?:\s*([kmKM]))?")


def _amount_named(paragraph: str, amount: float) -> bool:
    text = paragraph.replace("−", "-").replace("–", "-")
    if _money_phrase(amount).lstrip("-") in text:
        return True
    compact = text.replace(",", "")
    whole = int(abs(round(amount)))
    return re.search(rf"(?<!\d){whole}(?!\d)", compact) is not None


def _names_only_the_total(phrase: str) -> bool:
    """The total's own movement is not a cause, even when a loaded fact follows it."""
    text = (phrase or "").strip()
    if _EFFECT_PHRASE.match(text):
        return True
    head = _EFFECT_HEAD.match(text)
    if not head:
        return False
    rest = text[head.end() :].strip()
    return bool(rest) and _FACT_CONTINUATION.match(rest) is not None


def _label_words(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _cause_is_supported(phrase: str, evidence: dict[str, Any]) -> bool:
    """Naming a loaded account, then the section change, is not a new cause."""
    labels: list[str] = []
    parent = str((evidence.get("parent") or {}).get("label") or "")
    if parent:
        labels.append(parent)
    for line in evidence.get("lines") or []:
        for label in [line.get("label"), *(line.get("aliases") or [])]:
            if label:
                labels.append(str(label))
        for fact in line.get("facts") or []:
            if fact.get("label"):
                labels.append(str(fact["label"]))
        for driver in line.get("drivers") or []:
            if driver.get("label"):
                labels.append(str(driver["label"]))
    normalized = _label_words(phrase)
    names = []
    for label in labels:
        text = _label_words(label)
        if len(text) < 3:
            continue
        names.append(text)
        without_number = re.sub(r"^\d{3,6}\s+", "", text)
        if without_number and without_number != text:
            names.append(without_number)
    names.sort(key=len, reverse=True)
    removed = False
    for name in names:
        if name and name in normalized:
            normalized = normalized.replace(name, " ")
            removed = True
    normalized = re.sub(
        r"\b(?:section|change|total|overall|parent|with|against|versus|increasing|decreasing|higher|lower|increase|decrease|offset|offsetting|partial|partially)\b",
        " ",
        normalized,
    )
    normalized = re.sub(r"\b\d+(?:\.\d+)?\b", " ", normalized)
    leftover = [word for word in normalized.split() if len(word) >= 3]
    return removed and not leftover


def _currency_matches(stated: float, suffix: str | None, allowed: set[float], decimals: int) -> bool:
    if suffix == "k":
        scale, floor = 1_000, 0.0
    elif suffix == "m":
        scale, floor = 1_000_000, 1_000_000.0
    else:
        scale, floor = 1, 0.0
    tolerance = 0.051 if suffix else 0.51
    for item in allowed:
        if item < floor:
            continue
        shown = float(_money_amount(item, scale))
        if abs(shown - stated) <= tolerance:
            return True
        # $16.6k is $16.59k with the second decimal left off, or rounded to one decimal.
        if suffix and decimals == 1:
            rounded = float(Decimal(str(shown)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
            truncated = math.floor(shown * 10 + 1e-6) / 10
            if abs(rounded - stated) <= 0.001 or abs(truncated - stated) <= 0.001:
                return True
    return False


_CUSTOMER_CLAIM = re.compile(
    r"\b(?:included|customer|logo)\s+([A-Z][\w&.'’-]*(?:\s+[A-Z][\w&.'’-]*)*)"
)
_DEAL_OUTCOME = re.compile(r"\b(?:did not come in|came in)\b", re.IGNORECASE)


def _evidence_labels(evidence: dict[str, Any]) -> tuple[set[str], str]:
    labels: set[str] = set()
    parent = str((evidence.get("parent") or {}).get("label") or "").strip().lower()
    if parent:
        labels.add(parent)
    for line in evidence.get("lines") or []:
        for label in [line.get("label"), *(line.get("aliases") or [])]:
            text = str(label or "").strip().lower()
            if text:
                labels.add(text)
        for fact in line.get("facts") or []:
            text = str(fact.get("label") or "").strip().lower()
            if text:
                labels.add(text)
        for driver in line.get("drivers") or []:
            text = str(driver.get("label") or "").strip().lower()
            if text:
                labels.add(text)
    return labels, str(evidence.get("comparison") or "").strip().lower()


def _is_listed_name(captured: str, labels: set[str], comparison: str) -> bool:
    """A line, a fact, or the comparison period is not a customer name."""
    name = captured.strip().lower()
    if not name:
        return True
    if name in labels or name in comparison:
        return True
    return any(label.startswith(name + " ") or name.startswith(label) for label in labels)


def _customer_aliases(customer: str) -> list[str]:
    """The stored name, and that name without a trailing id such as 166."""
    name = customer.strip()
    if not name:
        return []
    aliases = [name]
    trimmed = re.sub(r"\s+\d+$", "", name).strip()
    if trimmed and trimmed.casefold() != name.casefold():
        aliases.append(trimmed)
    return aliases


def _customer_named(text: str, customer: str) -> bool:
    haystack = text.casefold()
    return any(alias.casefold() in haystack for alias in _customer_aliases(customer))


def _matches_event(captured: str, events: list[dict[str, Any]]) -> bool:
    """The event bucket and the customer name are allowed, including a longer phrase that starts with either."""
    name = captured.strip().lower()
    if not name:
        return False
    for event in events:
        for raw in (event.get("customer"), event.get("bucket")):
            label = str(raw or "").strip().lower()
            if not label:
                continue
            if name == label or name.startswith(label + " ") or label.startswith(name + " "):
                return True
    return False


def _named_drivers_retained(paragraph: str, evidence: dict[str, Any]) -> tuple[bool, str]:
    """Model polish must keep every deterministic-named driver and its direction."""
    text = paragraph or ""
    for line in evidence.get("lines") or []:
        ranked = (line.get("ranked") or {}).get("named") or line.get("ranked_drivers") or []
        for driver in ranked:
            driver_label = str(driver.get("label") or "").strip()
            amount = _number(driver.get("variance"))
            if not driver_label or amount is None:
                continue
            if driver_label.casefold() not in text.casefold():
                return False, f"The analysis drops the named driver {driver_label}."
            rising = re.search(
                re.escape(driver_label) + r".{0,40}\b(rising|higher|up|increased|favorable)\b",
                text,
                re.IGNORECASE,
            )
            falling = re.search(
                re.escape(driver_label) + r".{0,40}\b(falling|lower|down|decreased|unfavorable)\b",
                text,
                re.IGNORECASE,
            )
            if amount >= 0 and falling and not rising:
                return False, f"The analysis flips the direction of {driver_label}."
            if amount < 0 and rising and not falling:
                return False, f"The analysis flips the direction of {driver_label}."
    return True, ""


def check_revenue_paragraph(paragraph: str, evidence: dict[str, Any]) -> tuple[bool, str]:
    text = (paragraph or "").strip()
    if not text:
        return False, "The analysis did not return a paragraph."
    if _MONEY_PLACEHOLDER.search(text):
        return False, "The analysis left a dollar placeholder ($X) instead of an evidence amount."
    allowed = {float(item) for item in evidence.get("allowed_numbers") or []}
    plain = {float(item) for item in evidence.get("plain_numbers") or []}
    for match in _CURRENCY_RE.finditer(text):
        raw = match.group(1).replace(",", "")
        suffix = match.group(2)
        stated = abs(float(raw))
        decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
        kind = suffix.lower() if suffix else None
        if _currency_matches(stated, kind, allowed, decimals):
            continue
        # $6,100 can be the account on the label, not a dollar amount.
        if not kind and _number_allowed(stated, plain):
            continue
        return False, f"The analysis uses {match.group(0)}, which is not in the revenue evidence."
    bare = _CURRENCY_RE.sub(" ", text)
    for stated in _stated_numbers(bare):
        if _number_allowed(stated, plain) or _number_allowed(stated, allowed) or _scaled_amount(stated, allowed):
            continue
        return False, f"The analysis uses {stated:g}, which is not in the revenue evidence."
    if _RESTATE_RE.search(text):
        return False, "The analysis restates the total instead of the line's own change."
    if re.search(r"\bwith_total\b", text):
        return False, "The analysis quotes a field name. State the line's own change."
    relationships = evidence.get("relationships") or []
    has_unexplained = any(
        item.get("kind") == "unexplained" and item.get("must_name") for item in relationships
    )
    if _UNEXPLAINED_WORD.search(text) and not has_unexplained:
        return False, "The analysis calls a known change unexplained."
    if not evidence.get("largely") and _LARGELY_RE.search(text):
        return False, "The analysis calls the move largely offset, and the evidence does not."
    for relationship in relationships:
        kind = relationship.get("kind")
        if not relationship.get("must_name"):
            continue
        amount = _number(relationship.get("amount"))
        if amount is None or abs(amount) < 1:
            continue
        if kind == "other_accounts":
            if not _amount_named(text, amount):
                return False, f"The analysis leaves out the other-accounts {abs(round(amount)):,.0f}."
            if not _OTHER_ACCOUNTS_WORD.search(text):
                return False, "The analysis leaves out other accounts for the driver remainder."
            if _UNEXPLAINED_WORD.search(text):
                return False, "The analysis calls other accounts unexplained."
        elif kind == "unexplained":
            if not _amount_named(text, amount):
                return False, f"The analysis leaves out the unexplained {abs(round(amount)):,.0f}."
            if not _UNEXPLAINED_WORD.search(text):
                return False, "The analysis leaves out unexplained for an unresolved plug."
            hint = str(relationship.get("resolve_hint") or "").strip()
            if hint and hint.lower() not in text.lower():
                return False, "The analysis leaves out how to resolve the unexplained amount."
    events = evidence.get("events") or []
    known = {str(event.get("customer") or "").strip().lower() for event in events}
    known.discard("")
    labels, comparison = _evidence_labels(evidence)
    if not events and _DEAL_OUTCOME.search(text):
        return False, "The analysis names a customer the evidence does not list."
    for match in _CUSTOMER_CLAIM.finditer(text):
        captured = match.group(1).strip()
        if _is_listed_name(captured, labels, comparison) or _matches_event(captured, events):
            continue
        if captured.lower() not in known:
            return False, "The analysis names a customer the evidence does not list."
    # When feed_gaps are recorded, event grain was intentionally omitted — do not
    # require naming those customers/vendors.
    require_events = not (evidence.get("feed_gaps") or [])
    if require_events:
        for event in events:
            customer = str(event.get("customer") or "").strip()
            if customer and not _customer_named(text, customer):
                return False, f"The analysis leaves out {customer}."
            others = int(event.get("others") or 0)
            others_amount = _number(event.get("others_amount"))
            if others > 0 and others_amount is not None and abs(others_amount) >= 1 and not _amount_named(text, others_amount):
                return False, f"The analysis leaves out the other {event.get('bucket') or 'customers'}."
    if evidence.get("require_named_drivers"):
        ok_drivers, driver_reason = _named_drivers_retained(text, evidence)
        if not ok_drivers:
            return False, driver_reason
    drivers = []
    for line in evidence.get("lines") or []:
        label = str(line.get("label") or "")
        if label:
            drivers.append({"id": label, "label": label, "aliases": line.get("aliases") or []})
        for fact in line.get("facts") or []:
            fact_label = str(fact.get("label") or "")
            if fact_label:
                drivers.append({"id": fact_label, "label": fact_label, "aliases": []})
        for driver in line.get("drivers") or []:
            driver_label = str(driver.get("label") or "")
            if driver_label:
                drivers.append({"id": driver_label, "label": driver_label, "aliases": []})
    attribution = verify_text_attribution(text, {"allowed_drivers": drivers})
    if not attribution.ok:
        blocking = []
        for check in attribution.failures:
            phrase = (check.claim.phrase or "").strip() if check.claim else ""
            if phrase and (_names_only_the_total(phrase) or _cause_is_supported(phrase, evidence)):
                continue
            blocking.append(phrase or "an unnamed cause")
        if blocking:
            named = ", ".join(blocking[:3])
            return False, f"The analysis names a cause the revenue evidence does not support: {named}."
    return True, ""


def _display_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    shown = copy.deepcopy(evidence)
    shown.pop("allowed_numbers", None)
    shown.pop("plain_numbers", None)
    for line in shown.get("lines") or []:
        line.pop("aliases", None)
    return shown


def _phrase_value(value: Any, *, per_unit: bool) -> Any:
    del per_unit
    number = _number(value)
    if number is None:
        return value
    return _money_phrase(number)


def _phrase_fact(fact: dict[str, Any]) -> dict[str, Any] | None:
    """Counts stay whole numbers. Fees and average revenue use $ and k."""
    label = str(fact.get("label") or "")
    count = _is_count_fact(label)
    current = _number(fact.get("current")) if "current" in fact else None
    base = _number(fact.get("base")) if "base" in fact else None
    # Money from/to facts need both sides or the model writes empty "from to".
    if not count and ("current" in fact or "base" in fact):
        if current is None or base is None:
            if "amount" not in fact and "heads" not in fact and "paid" not in fact:
                return None
    phrased: dict[str, Any] = {"label": label}
    for key in ("current", "base", "amount", "heads", "paid", "quota"):
        if key not in fact:
            continue
        number = _number(fact[key])
        if number is None:
            continue
        if count or key == "heads":
            phrased[key] = int(round(number))
        else:
            phrased[key] = _money_phrase(number)
    return phrased


def present_revenue_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    """The copy the model reads. Statement dollars are already in thousands or millions."""
    shown = _display_evidence(evidence)
    for key in ("current", "comparison_amount", "variance"):
        if key in (shown.get("parent") or {}):
            shown["parent"][key] = _phrase_value(shown["parent"][key], per_unit=False)
    for line in shown.get("lines") or []:
        for key in ("current", "comparison_amount", "variance", "contribution"):
            if key in line and line.get(key) is not None:
                line[key] = _phrase_value(line[key], per_unit=False)
        line["facts"] = [
            phrased
            for phrased in (_phrase_fact(fact) for fact in line.get("facts") or [])
            if phrased
        ]
        for driver in line.get("drivers") or []:
            if "variance" in driver:
                driver["variance"] = _phrase_value(driver["variance"], per_unit=False)
        for driver in line.get("ranked_drivers") or []:
            if "variance" in driver and not isinstance(driver.get("variance"), str):
                driver["variance"] = _phrase_value(driver["variance"], per_unit=False)
        ranked = line.get("ranked")
        if isinstance(ranked, dict):
            for driver in ranked.get("named") or []:
                if "variance" in driver and not isinstance(driver.get("variance"), str):
                    driver["variance"] = _phrase_value(driver["variance"], per_unit=False)
    for item in shown.get("relationships") or []:
        if "variance" in item:
            item["variance"] = _phrase_value(item["variance"], per_unit=False)
        if "amount" in item:
            item["amount"] = _phrase_value(item["amount"], per_unit=False)
        if item.get("facts"):
            item["facts"] = [_phrase_fact(fact) for fact in item["facts"]]
    for event in shown.get("events") or []:
        if "amount" in event:
            # Keep the sign on MoM deltas so the model can say up/down.
            amount = _number(event.get("amount"))
            if amount is not None:
                event["amount"] = _money_phrase(amount) if amount < 0 else _phrase_value(amount, per_unit=False)
        if event.get("others_amount"):
            event["others_amount"] = _phrase_value(event["others_amount"], per_unit=False)
        for key in ("prior_amount", "current_amount"):
            if key in event:
                event[key] = _phrase_value(event[key], per_unit=False)
    return shown


def _drop_unearned_largely(text: str) -> str:
    """A partial offset is still an offset. Drop the word that overstates it."""
    cleaned = re.sub(
        r",?\s*leaving\b[^.]*?\b(?:nearly|almost) flat\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b(?:largely|nearly flat|almost flat)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;])", r"\1", cleaned)
    return cleaned.strip()


def _without_unearned_largely(paragraph: str, evidence: dict[str, Any]) -> str:
    if evidence.get("largely"):
        return ""
    cleaned = _drop_unearned_largely(paragraph)
    if not cleaned or cleaned == paragraph.strip():
        return ""
    ok, _reason = check_revenue_paragraph(cleaned, evidence)
    return cleaned if ok else ""


def _drop_unknown_customers(text: str, evidence: dict[str, Any]) -> str:
    """Drop a name that is not a line and not an event. Keep the rest of the sentence."""
    events = evidence.get("events") or []
    known = {str(event.get("customer") or "").strip().lower() for event in events}
    known.discard("")
    labels, comparison = _evidence_labels(evidence)

    def replacer(match: re.Match[str]) -> str:
        captured = match.group(1).strip()
        if _is_listed_name(captured, labels, comparison) or _matches_event(captured, events) or captured.lower() in known:
            return match.group(0)
        return ""

    cleaned = _CUSTOMER_CLAIM.sub(replacer, text)
    if not events:
        cleaned = _DEAL_OUTCOME.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;])", r"\1", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    return cleaned.strip()


def _without_unknown_customers(paragraph: str, evidence: dict[str, Any]) -> str:
    cleaned = _drop_unknown_customers(paragraph, evidence)
    if not cleaned or cleaned == paragraph.strip():
        return ""
    ok, _reason = check_revenue_paragraph(cleaned, evidence)
    return cleaned if ok else ""


def _other_accounts_clause(
    amount: float,
    *,
    offsets: bool = False,
    parts: list[dict[str, Any]] | None = None,
) -> str:
    """Remainder phrase — sum of unnamed parts, listing what is inside."""
    from app.services.commentary.standard_writer import other_accounts_prose

    clause = other_accounts_prose(amount, parts, offsets=offsets)
    if clause:
        return clause
    money = _money_phrase(abs(amount)).lstrip("-")
    if offsets:
        return f"partly offset by {money} in other accounts"
    return f"{money} in other accounts"


def _direction_word(
    variance: float,
    *,
    comparison_kind: str = "",
    section_id: str = "",
    line_label: str = "",
) -> str:
    """MoM uses increased/decreased; budget/forecast uses favorable/unfavorable by line nature."""
    kind = (comparison_kind or "").strip().lower()
    if kind not in {"budget", "forecast"}:
        return "increased" if variance >= 0 else "decreased"
    cost_like = (section_id or "").strip().lower() in COST_SECTION_IDS
    label = (line_label or "").casefold()
    if not cost_like and any(token in label for token in ("expense", "cost", "opex", "cogs")):
        cost_like = True
    if cost_like:
        # Cost under budget (negative variance) is favorable.
        return "favorable" if variance <= 0 else "unfavorable"
    # Revenue under budget is unfavorable.
    return "favorable" if variance >= 0 else "unfavorable"


_MONEY_PLACEHOLDER = re.compile(
    r"\$X\b|\$Y\b|\$Z\b|\$N\b|\bTBD\b|\bTODO\b",
    re.IGNORECASE,
)


def _without_money_placeholders(paragraph: str, evidence: dict[str, Any]) -> str:
    """Strip prompt-template dollars like $X; fill other-accounts from evidence when possible."""
    text = (paragraph or "").strip()
    if not text or not _MONEY_PLACEHOLDER.search(text):
        return ""
    # Prefer replacing "with $X in other accounts" using the line's remainder.
    blocks = [block.strip() for block in text.split("\n") if block.strip()]
    needed = {
        str(item.get("label") or "").strip().casefold(): item
        for item in evidence.get("relationships") or []
        if item.get("kind") == "other_accounts"
        and item.get("must_name")
        and _number(item.get("amount")) is not None
    }
    for index, block in enumerate(blocks):
        if not _MONEY_PLACEHOLDER.search(block):
            continue
        match_item = None
        for line in evidence.get("lines") or []:
            label = str(line.get("label") or "").strip()
            if label and _line_starts_with_label(block, label):
                match_item = needed.get(label.casefold())
                if match_item is None:
                    other = _number(line.get("other_accounts"))
                    if other is not None and abs(other) >= 1e-9:
                        match_item = {
                            "amount": other,
                            "parts": list(line.get("other_accounts_parts") or []),
                            "offsets": bool((line.get("ranked") or {}).get("remainder_offsets")),
                        }
                break
        if match_item is not None:
            amount = _number(match_item.get("amount")) or 0.0
            clause = _other_accounts_clause(
                amount,
                offsets=bool(match_item.get("offsets")),
                parts=list(match_item.get("parts") or []),
            )
            cleaned = re.sub(
                r"(?:,\s*)?(?:with\s+)?\$[XYZN]\b\s+in other accounts?",
                "",
                block,
                flags=re.IGNORECASE,
            ).rstrip(" ,.")
            prefix = ", " if clause.startswith("partly offset") else ", with "
            blocks[index] = cleaned + f"{prefix}{clause}."
        else:
            # Unknown placeholder — drop the clause rather than publish $X.
            blocks[index] = re.sub(
                r"(?:,\s*)?(?:with\s+)?\$[XYZN]\b\s+in other accounts?",
                "",
                block,
                flags=re.IGNORECASE,
            )
            blocks[index] = re.sub(_MONEY_PLACEHOLDER, "", blocks[index])
            blocks[index] = re.sub(r"\s{2,}", " ", blocks[index]).strip(" ,.")
            if blocks[index] and not blocks[index].endswith("."):
                blocks[index] += "."
    cleaned = "\n".join(b for b in blocks if b.strip())
    if cleaned == text:
        return ""
    return cleaned


def _rewrite_unexplained_as_other_accounts(paragraph: str, evidence: dict[str, Any]) -> str:
    """When evidence has other_accounts remainders, never leave the red-flag word in prose."""
    has_other = any(
        item.get("kind") == "other_accounts" and item.get("must_name")
        for item in evidence.get("relationships") or []
    )
    has_true_plug = any(
        item.get("kind") == "unexplained" and item.get("must_name")
        for item in evidence.get("relationships") or []
    )
    text = (paragraph or "").strip()
    if not text or not has_other or has_true_plug:
        return ""
    cleaned = text
    # Common model phrasings → other accounts.
    cleaned = re.sub(
        r"\ban?\s+unexplained\s+amount\s+of\s+(\$[\d,]+(?:\.\d+)?[km]?)\s+remains(?:\s+on\s+[^.]+)?",
        r"\1 is in other accounts",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bwhile\s+(\$[\d,]+(?:\.\d+)?[km]?)\s+(?:is|remained|remains)\s+unexplained\b",
        r"with \1 in other accounts",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bwith\s+(\$[\d,]+(?:\.\d+)?[km]?)\s+unexplained\b",
        r"with \1 in other accounts",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(\$[\d,]+(?:\.\d+)?[km]?)\s+is\s+unexplained\b",
        r"\1 is in other accounts",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(?:is|was|remains|remained)\s+unexplained\b",
        "is in other accounts",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Drop any leftover unexplained token rather than inventing awkward grammar.
    cleaned = re.sub(r"\bunexplained\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = cleaned.strip(" ,;:")
    if not cleaned or cleaned == text:
        return ""
    # Return even when verify still fails — later repair fills missing other-accounts clauses.
    return cleaned


def _with_missing_other_accounts(paragraph: str, evidence: dict[str, Any]) -> str:
    """Append missing other-accounts remainders onto the matching line sentence."""
    text = (paragraph or "").strip()
    if not text:
        return ""
    needed = [
        item
        for item in evidence.get("relationships") or []
        if item.get("kind") == "other_accounts"
        and item.get("must_name")
        and _number(item.get("amount")) is not None
        and abs(_number(item.get("amount")) or 0) >= 1
    ]
    if not needed:
        return ""
    if _OTHER_ACCOUNTS_WORD.search(text) and all(
        _amount_named(text, _number(item.get("amount")) or 0) for item in needed
    ):
        return ""
    blocks = [block.strip() for block in text.split("\n") if block.strip()]
    if not blocks:
        return ""
    for item in needed:
        amount = _number(item.get("amount")) or 0.0
        if _amount_named(text, amount) and _OTHER_ACCOUNTS_WORD.search(text):
            continue
        clause = _other_accounts_clause(amount, parts=list(item.get("parts") or []))
        label = str(item.get("label") or "").strip()
        placed = False
        for index, block in enumerate(blocks):
            if label and _line_starts_with_label(block, label):
                if _amount_named(block, amount) and _OTHER_ACCOUNTS_WORD.search(block):
                    placed = True
                    break
                prefix = ", " if clause.startswith("partly offset") else ", with "
                blocks[index] = block.rstrip(".") + f"{prefix}{clause}."
                placed = True
                break
        if not placed:
            # Parent residual plugs are not allowed; only attach to a matching child line.
            if label.casefold() in {"other revenue", "remainder"}:
                continue
            prefix = ", " if clause.startswith("partly offset") else ", with "
            blocks[0] = blocks[0].rstrip(".") + f"{prefix}{clause}."
        text = "\n".join(blocks)
    ok, _reason = check_revenue_paragraph(text, evidence)
    return _finalize_paragraph(text, evidence) if ok else ""


def _event_sentence(event: dict[str, Any]) -> str:
    """One sentence that names the stored customer and MoM (or ARR) amount."""
    customer = _customer_aliases(str(event.get("customer") or ""))
    alias = customer[-1] if customer else ""
    amount = _number(event.get("amount"))
    if not alias or amount is None or abs(amount) < 1:
        return ""
    bucket = str(event.get("bucket") or "").strip()
    # Placeholder "Vendor Engineering" never enters board prose.
    if is_placeholder_counterparty(alias, bucket=bucket):
        return ""
    money = _money_phrase(abs(amount)).lstrip("-")
    outcome = str(event.get("outcome") or "")
    event_kind = str(event.get("event_kind") or "").strip()
    if outcome in {"came in", "did not come in"}:
        sentence = f"{alias} {outcome} adding {money}"
    elif event_kind in {"payroll_batch", "vendor_spend", "credit_reversal"}:
        # OpEx/CoR event amount is MoM change, not period stock.
        direction = "up" if amount >= 0 else "down"
        bucket_label = bucket or "Activity"
        sentence = f"{bucket_label} {alias} {direction} {money}"
    else:
        bucket_label = bucket or "The month"
        sentence = f"{bucket_label} included {alias} adding {money}"
    others = int(event.get("others") or 0)
    others_amount = _number(event.get("others_amount"))
    if others > 0 and others_amount is not None and abs(others_amount) >= 1:
        sentence += f", {others_phrase(others, others_amount, as_change=True)}"
    return sentence + "."


def _line_starts_with_label(block: str, label: str) -> bool:
    text = block.lstrip()
    if not label:
        return False
    if text.startswith(label):
        return True
    for alias in _aliases(label):
        if text.lower().startswith(alias.lower()):
            return True
    return _is_subscription_label(label) and text.lower().find("subscription") == 0


def _event_target_label(event: dict[str, Any], evidence: dict[str, Any]) -> str:
    """Prefer account keys, then one best line — never spray a dept across every GL label."""
    from app.services.commentary.standard_package import assign_events_to_lines, line_change_id_for
    from app.services.commentary.standard_records import Event as PackageEvent

    section_id = str(evidence.get("section_id") or "")
    specs: list[tuple[str, dict[str, Any]]] = []
    by_id: dict[str, str] = {}
    for line in evidence.get("lines") or []:
        label = str(line.get("label") or "").strip()
        if not label:
            continue
        dept = str(line.get("department") or "").strip()
        lid = line_change_id_for(section_id, label, dept)
        specs.append((lid, line))
        by_id[lid] = label
    evt = PackageEvent(
        department=str(event.get("department") or ""),
        account_number=str(event.get("account_number") or ""),
        account_label=str(event.get("account_label") or ""),
        bucket=str(event.get("bucket") or ""),
        amount=_number(event.get("amount")),
        counterparty=str(event.get("customer") or event.get("counterparty") or ""),
    )
    assigned = assign_events_to_lines([evt], specs)
    for lid, rows in assigned.items():
        if rows:
            return by_id.get(lid) or ""
    # OpEx/CoR flux without a match must not fall through to subscription.
    event_kind = str(event.get("event_kind") or "").strip()
    if event_kind in {"payroll_batch", "vendor_spend", "credit_reversal"}:
        return ""
    return _subscription_line_label(evidence)


def _insert_on_line(paragraph: str, evidence: dict[str, Any], additions: list[str], target_label: str) -> str:
    """Append event sentences onto the matching account (or subscription) block."""
    addition = " ".join(sentence for sentence in additions if sentence).strip()
    if not addition:
        return paragraph
    text = separate_lines(paragraph, evidence).rstrip()
    if not text:
        return addition
    blocks = text.split("\n")
    if target_label:
        for index, block in enumerate(blocks):
            if _line_starts_with_label(block, target_label):
                blocks[index] = block.rstrip() + " " + addition
                return "\n".join(blocks)
        if "subscription" in target_label.lower():
            for index, block in enumerate(blocks):
                if "subscription" in block[:120].lower():
                    blocks[index] = block.rstrip() + " " + addition
                    return "\n".join(blocks)
    # No matched dept/account — do not dump onto the first OpEx line (e.g. Sales).
    if len(blocks) == 1 and _subscription_line_label(evidence):
        return text + " " + addition
    if not target_label:
        return text + "\n" + addition
    if len(blocks) == 1:
        return text + " " + addition
    return text + "\n" + addition


def _insert_after_subscription(paragraph: str, evidence: dict[str, Any], additions: list[str]) -> str:
    """Put event sentences on the subscription block, not after the last account."""
    return _insert_on_line(paragraph, evidence, additions, _subscription_line_label(evidence))


def _relocate_orphan_events(paragraph: str, evidence: dict[str, Any]) -> str:
    """Move bucket-included trailers onto the matching account or subscription line."""
    text = separate_lines(paragraph, evidence)
    events = evidence.get("events") or []
    if not events:
        return text
    blocks = text.split("\n")
    if len(blocks) < 2:
        return text
    labels = [str(line.get("label") or "") for line in evidence.get("lines") or []]
    kept: list[str] = []
    orphans: list[str] = []
    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        on_account = any(_line_starts_with_label(stripped, label) for label in labels if label)
        if on_account:
            kept.append(stripped)
            continue
        if _EVENT_BUCKET_START.match(stripped) or " included " in stripped.lower():
            orphans.append(stripped)
        else:
            kept.append(stripped)
    if not orphans:
        return "\n".join(kept)
    # Prefer account-scoped placement when events carry account_label.
    account_events = [event for event in events if event.get("account_label") or event.get("account_number")]
    if account_events:
        joined = "\n".join(kept)
        # Match each orphan to a named counterparty when possible; else first account event.
        remaining = list(orphans)
        for event in account_events:
            customer = str(event.get("customer") or "").strip()
            matched = [item for item in remaining if customer and customer.casefold() in item.casefold()]
            if not matched and len(account_events) == 1 and remaining:
                matched = list(remaining)
            if not matched:
                continue
            for item in matched:
                remaining.remove(item)
            joined = _insert_on_line(joined, evidence, matched, _event_target_label(event, evidence))
        if remaining:
            joined = _insert_on_line(joined, evidence, remaining, _event_target_label(account_events[0], evidence))
        return joined
    return _insert_after_subscription("\n".join(kept), evidence, orphans)


def _with_missing_customers(paragraph: str, evidence: dict[str, Any]) -> str:
    """Drop a name that is not stored, then add any stored customer the paragraph still omits."""
    text = _drop_unknown_customers(paragraph, evidence)
    missing_events = [
        event
        for event in evidence.get("events") or []
        if str(event.get("customer") or "").strip() and not _customer_named(text, str(event.get("customer") or ""))
    ]
    if not missing_events:
        return "" if text == paragraph.strip() else text
    # Place each missing event on its account line when labeled; otherwise subscription.
    by_target: dict[str, list[str]] = {}
    order: list[str] = []
    for event in missing_events:
        sentence = _event_sentence(event)
        if not sentence:
            continue
        target = _event_target_label(event, evidence) or _subscription_line_label(evidence)
        if target not in by_target:
            by_target[target] = []
            order.append(target)
        by_target[target].append(sentence)
    updated = text
    for target in order:
        updated = _insert_on_line(updated, evidence, by_target[target], target)
    return updated


def _without_customer_gap(paragraph: str, evidence: dict[str, Any]) -> str:
    repaired = _with_missing_customers(paragraph, evidence)
    if not repaired or repaired == paragraph.strip():
        return ""
    ok, _reason = check_revenue_paragraph(repaired, evidence)
    return repaired if ok else ""


def _without_unknown_amounts(paragraph: str, evidence: dict[str, Any]) -> str:
    """Drop dollar/bare amounts the evidence does not allow so customer repair can succeed."""
    allowed = {float(item) for item in evidence.get("allowed_numbers") or []}
    plain = {float(item) for item in evidence.get("plain_numbers") or []}
    text = (paragraph or "").strip()
    if not text:
        return ""

    def replace_currency(match: re.Match[str]) -> str:
        raw = match.group(1).replace(",", "")
        suffix = match.group(2)
        stated = abs(float(raw))
        decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
        kind = suffix.lower() if suffix else None
        if _currency_matches(stated, kind, allowed, decimals):
            return match.group(0)
        if not kind and _number_allowed(stated, plain):
            return match.group(0)
        return ""

    cleaned = _CURRENCY_RE.sub(replace_currency, text)
    # Drop invented percent callouts; evidence already carries the MoM rate in plain numbers.
    cleaned = re.sub(r"\s*\(\s*-?\d+(?:\.\d+)?\s*%\s*\)", "", cleaned)

    out_parts: list[str] = []
    last = 0
    for match in _NUMBER_RE.finditer(cleaned):
        out_parts.append(cleaned[last : match.start()])
        start = match.start()
        window = cleaned[max(0, start - 3) : start]
        if "$" in window:
            out_parts.append(match.group(0))
        else:
            raw = match.group(0).replace(",", "")
            try:
                stated = abs(float(raw))
            except ValueError:
                out_parts.append(match.group(0))
                last = match.end()
                continue
            if (
                _number_allowed(stated, plain)
                or _number_allowed(stated, allowed)
                or _scaled_amount(stated, allowed)
            ):
                out_parts.append(match.group(0))
        last = match.end()
    out_parts.append(cleaned[last:])
    cleaned = "".join(out_parts)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = cleaned.strip(" ,;:")
    if not cleaned or cleaned == paragraph.strip():
        return ""
    return cleaned


def _joined_phrases(parts: list[str]) -> str:
    cleaned = [part for part in parts if part]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]}"
    return ", ".join(cleaned[:-1]) + f", and {cleaned[-1]}"


def _driver_why_clause(line: dict[str, Any], *, materiality: float = MATERIALITY_DEFAULT) -> str:
    """Use shared ranker output already stamped on the line (same-measure only)."""
    ranked = line.get("ranked") or {}
    drivers = list(ranked.get("named") or line.get("ranked_drivers") or line.get("drivers") or [])
    drivers = [
        driver
        for driver in drivers
        if str(driver.get("label") or "").strip() and _number(driver.get("variance")) is not None
    ]
    if not drivers:
        return ""
    if ranked.get("low_coverage"):
        other = _number(line.get("other_accounts"))
        if other is not None and abs(other) >= materiality:
            return f"most of the change spread across other accounts ({_money_phrase(abs(other)).lstrip('-')})"
        return "most of the change spread across other accounts"
    phrases: list[str] = []
    for driver in drivers:
        amount = _number(driver.get("variance")) or 0.0
        label = str(driver.get("label") or "").strip()
        if driver.get("kind") == "reclassification" or driver.get("measure") == "reclassification":
            phrases.append(f"reclassification {label} {_money_phrase(abs(amount)).lstrip('-')}")
            continue
        direction = "rising" if amount >= 0 else "falling"
        phrases.append(f"{label} {direction} {_money_phrase(abs(amount)).lstrip('-')}")
    return _joined_phrases(phrases)


def _flux_event_fits_line(event: dict[str, Any], line: dict[str, Any], *, materiality: float) -> bool:
    """OpEx/CoR vendor/payroll grain must not dwarf the line's own variance."""
    kind = str(event.get("event_kind") or "").strip()
    if kind not in {"payroll_batch", "vendor_spend", "credit_reversal"}:
        return True
    variance = _number(line.get("variance"))
    amount = _number(event.get("amount"))
    if variance is None or amount is None:
        return True
    if abs(variance) < 1:
        return abs(amount) < max(materiality, 1.0)
    # Same honesty rule as flux brief: a spike far above the net line move is not Why.
    return abs(amount) <= abs(variance) * 1.25 + max(materiality, 0.0)


def _events_for_line(line: dict[str, Any], evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Intra-row grain that belongs on this line only (no cross-dept dump)."""
    label = str(line.get("label") or "").strip()
    if not label:
        return []
    materiality = _number(evidence.get("materiality")) or MATERIALITY_DEFAULT
    matched: list[dict[str, Any]] = []
    for event in evidence.get("events") or []:
        target = _event_target_label(event, evidence)
        if not target:
            continue
        on_line = False
        if target.casefold() == label.casefold() or _line_starts_with_label(label, target):
            on_line = True
        elif _is_subscription_label(label) and _is_subscription_label(target):
            on_line = True
        if not on_line:
            continue
        if not _flux_event_fits_line(event, line, materiality=materiality):
            continue
        matched.append(event)
    return matched


def _parent_why_sentence(evidence: dict[str, Any]) -> str:
    """Vertical Why: parent What plus top child contributions from relationships."""
    parent = evidence.get("parent") or {}
    label = str(parent.get("label") or "").strip()
    variance = _number(parent.get("variance"))
    current = _number(parent.get("current"))
    if not label or variance is None:
        return ""
    direction = _direction_word(
        variance,
        comparison_kind=str(evidence.get("comparison_kind") or ""),
        section_id=str(evidence.get("section_id") or ""),
        line_label=label,
    )
    sentence = f"{label} {direction} {_money_phrase(abs(variance)).lstrip('-')}"
    if current is not None and direction in {"increased", "decreased"}:
        sentence += f" to {_money_phrase(current).lstrip('-')}"
    # Rank children through the shared ranker (contribution when present, else variance).
    lines_by_label = {str(l.get("label") or ""): l for l in evidence.get("lines") or []}
    child_parts = []
    for item in evidence.get("relationships") or []:
        if item.get("kind") not in {"with_total", "offset"}:
            continue
        child = str(item.get("label") or "").strip()
        if not child:
            continue
        line = lines_by_label.get(child) or {}
        amount = _number(line.get("contribution"))
        if amount is None:
            amount = _number(item.get("variance"))
        if amount is None:
            continue
        child_parts.append(
            {
                "label": child,
                "variance": amount,
                "measure": MEASURE_VARIANCE_DOLLARS,
                "id": child,
                "kind": item.get("kind"),
                "partly": item.get("partly"),
            }
        )
    ranked = rank_why(
        variance,
        child_parts,
        materiality=_number(evidence.get("materiality")) or MATERIALITY_DEFAULT,
        materiality_months=int(evidence.get("materiality_months") or 1),
    )
    if ranked.tie_gap is not None and abs(float(ranked.tie_gap)) >= 1:
        # Don't publish when named + other_accounts ≠ parent change.
        return ""
    phrases: list[str] = []
    for item in ranked.named:
        amount = _number(item.get("variance")) or 0.0
        child = str(item.get("label") or "").strip()
        raw = next((part for part in child_parts if part["label"] == child), {})
        if raw.get("kind") == "offset":
            phrases.append(
                f"{child} {'higher' if amount >= 0 else 'lower'} "
                f"({_money_phrase(abs(amount)).lstrip('-')}) partially offset the move"
                if raw.get("partly")
                else f"{child} {'higher' if amount >= 0 else 'lower'} ({_money_phrase(abs(amount)).lstrip('-')})"
            )
        else:
            phrases.append(
                f"{child} {'higher' if amount >= 0 else 'lower'} ({_money_phrase(abs(amount)).lstrip('-')})"
            )
    if phrases:
        sentence += ", with " + _joined_phrases(phrases)
    other = ranked.remainder
    omit = bool(ranked.omit_remainder_in_prose)
    if other is not None and abs(other) >= 1e-9 and not omit and ranked.named:
        clause = _other_accounts_clause(
            other,
            offsets=bool(ranked.remainder_offsets),
            parts=list(ranked.unnamed or []),
        )
        if ranked.remainder_offsets:
            sentence += f", {clause}"
        else:
            sentence += f", with {clause}"
    return sentence + "."


def _line_change_sentence(
    line: dict[str, Any],
    *,
    events: list[dict[str, Any]] | None = None,
    evidence: dict[str, Any] | None = None,
    what_only: bool = False,
) -> str:
    """What then Why: variance, facts, drivers, scoped events, other accounts."""
    label = str(line.get("label") or "").strip()
    variance = _number(line.get("variance"))
    current = _number(line.get("current"))
    if not label or variance is None:
        return ""
    meta = evidence or {}
    materiality = _number(line.get("materiality")) or _number(meta.get("materiality")) or MATERIALITY_DEFAULT
    direction = _direction_word(
        variance,
        comparison_kind=str(meta.get("comparison_kind") or ""),
        section_id=str(meta.get("section_id") or ""),
        line_label=label,
    )
    sentence = f"{label} {direction} {_money_phrase(abs(variance)).lstrip('-')}"
    if current is not None and direction in {"increased", "decreased"}:
        sentence += f" to {_money_phrase(current).lstrip('-')}"
    if what_only:
        return sentence + "."
    facts = line.get("facts") or []
    for fact in facts[:2]:
        fact_label = str(fact.get("label") or "").strip()
        if not fact_label:
            continue
        current_value = _number(fact.get("current"))
        base_value = _number(fact.get("base"))
        if current_value is None:
            continue
        if _is_count_fact(fact_label):
            if base_value is not None and base_value != current_value:
                sentence += f"; {fact_label} {int(round(base_value))} to {int(round(current_value))}"
            else:
                sentence += f"; {fact_label} {int(round(current_value))}"
        else:
            sentence += f"; {fact_label} {_money_phrase(current_value).lstrip('-')}"
            if base_value is not None:
                sentence += f" from {_money_phrase(base_value).lstrip('-')}"
    driver_why = _driver_why_clause(line, materiality=materiality)
    ranked = line.get("ranked") or {}
    if ranked.get("tie_gap") is not None and abs(float(ranked["tie_gap"])) >= 1:
        # Named + other_accounts must equal the line; otherwise withhold the sentence.
        return ""
    if driver_why:
        if ranked.get("low_coverage"):
            sentence += f", with {driver_why}"
        else:
            sentence += f", with {driver_why}"
    event_bits = [_event_sentence(event) for event in (events or [])]
    event_bits = [bit for bit in event_bits if bit]
    if event_bits:
        sentence = sentence.rstrip(".") + ". " + " ".join(event_bits)
        if not sentence.endswith("."):
            sentence += "."
        sentence = sentence.rstrip(".")
    other = _number(line.get("other_accounts"))
    omit = bool(ranked.get("omit_remainder_in_prose"))
    # State whenever non-zero; list the accounts inside the sum.
    if other is not None and abs(other) >= 1e-9 and not omit and not ranked.get("low_coverage"):
        clause = _other_accounts_clause(
            other,
            offsets=bool(ranked.get("remainder_offsets")),
            parts=list(line.get("other_accounts_parts") or ranked.get("unnamed") or []),
        )
        if ranked.get("remainder_offsets"):
            sentence += f", {clause}"
        else:
            sentence += f", with {clause}"
    return sentence + "."


def _deterministic_rollup_paragraph(evidence: dict[str, Any]) -> str:
    """Account-line commentary from evidence only — What then Why, no invented causes."""
    # Prefer the standard top-down writer when the five-record package is stamped.
    if evidence.get("standard_package"):
        standard = write_standard_paragraph(evidence)
        if standard:
            return _finalize_paragraph(finalize_standard_prose(standard), evidence)

    blocks: list[str] = []
    feed_gaps = evidence.get("feed_gaps") or []
    # Untied payroll/labor feeds: omit that grain (events from the failed feed) and
    # leave feed_gaps on the package. Same-measure GL drivers may still narrate Why.
    suppress_feed_grain = bool(feed_gaps)
    parent_line = _parent_why_sentence(evidence)
    lines = [
        line
        for line in evidence.get("lines") or []
        if _number(line.get("variance")) is not None
        and line.get("relevant", True)
        and not line.get("blocked")
    ]
    if parent_line and not (
        len(lines) == 1
        and str((lines[0] or {}).get("label") or "").strip().casefold()
        == str((evidence.get("parent") or {}).get("label") or "").strip().casefold()
    ):
        rels = [
            item
            for item in evidence.get("relationships") or []
            if item.get("kind") in {"with_total", "offset"}
        ]
        if len(rels) >= 2 or len(lines) >= 2:
            blocks.append(parent_line)

    for line in evidence.get("lines") or []:
        if line.get("blocked"):
            continue
        if line.get("relevant") is False:
            continue
        # When a feed does not tie, do not narrate flux/customer grain from it.
        scoped = [] if suppress_feed_grain else _events_for_line(line, evidence)
        has_drivers = bool((line.get("ranked") or {}).get("named") or line.get("drivers"))
        what_only = suppress_feed_grain and not has_drivers
        sentence = _line_change_sentence(line, events=scoped, evidence=evidence, what_only=what_only)
        if sentence:
            blocks.append(sentence)

    text = "\n".join(blocks).strip()
    if not text:
        return ""
    finalized = _finalize_paragraph(finalize_standard_prose(text), evidence)
    # Evidence-built salvage is the source of truth; return it even if event
    # must-name checks fail on a partial tree (scoping already applied).
    return finalized


def separate_lines(paragraph: str, evidence: dict[str, Any]) -> str:
    """A department starts a new line only when that name starts its own sentence."""
    text = paragraph.replace("\r\n", "\n")
    text = re.sub(r"([^.!?\n])[ \t]*\n+[ \t]*", r"\1 ", text)
    labels = [str(line.get("label") or "").strip() for line in evidence.get("lines") or []]
    labels = sorted((label for label in labels if label), key=len, reverse=True)
    for label in labels:
        pattern = re.compile(r"([.!?])[ \t]+(?=" + re.escape(label) + r"(?!\w))")
        text = pattern.sub(r"\1\n", text)
    return text


def _finalize_paragraph(paragraph: str, evidence: dict[str, Any]) -> str:
    return _relocate_orphan_events(separate_lines(paragraph, evidence), evidence)


def _without_empty_from_to(paragraph: str, evidence: dict[str, Any]) -> str:
    """Drop blank ARR ranges the model invents when a side is missing."""
    del evidence
    text = (paragraph or "").strip()
    if not text:
        return ""
    cleaned = re.sub(
        r"\b(?:improving|worsening|declining|increasing|decreasing)\s+from\s+to\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\bfrom\s+to\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = cleaned.strip(" ,;:")
    if not cleaned or cleaned == text:
        return ""
    return cleaned


def _repair_paragraph(paragraph: str, evidence: dict[str, Any]) -> str:
    """Strip unsupported wording/numbers, then place missing named events on the right line."""
    text = paragraph
    for step in (
        _without_money_placeholders,
        _without_unearned_largely,
        _without_unknown_customers,
        _without_unknown_amounts,
        _without_empty_from_to,
        _rewrite_unexplained_as_other_accounts,
    ):
        cleaned = step(text, evidence)
        if cleaned:
            text = cleaned
    filled = _with_missing_customers(text, evidence)
    if filled:
        text = filled
    remainder = _with_missing_other_accounts(text, evidence)
    if remainder:
        return remainder
    ok, _reason = check_revenue_paragraph(text, evidence)
    return _finalize_paragraph(text, evidence) if ok else ""


def _kept_paragraph(paragraph: str, evidence: dict[str, Any]) -> str:
    ok, _reason = check_revenue_paragraph(paragraph, evidence)
    if ok:
        return _finalize_paragraph(paragraph, evidence)
    repaired = _repair_paragraph(paragraph, evidence)
    if repaired:
        return repaired
    return _deterministic_rollup_paragraph(evidence)


def analyze_revenue_rollup(section: RevenueSectionIn, client: Any | None) -> RevenueRollupResult:
    evidence = build_revenue_evidence(section)
    shown = present_revenue_evidence(evidence)

    def _result(status: str, paragraph: str = "", reason: str = "") -> RevenueRollupResult:
        # Re-present after writers mutate review_queue / standard_package.
        final_shown = present_revenue_evidence(evidence)
        # Preserve any queue attached on the numeric package for the reporting engine.
        if evidence.get("standard_package"):
            final_shown["standard_package"] = evidence["standard_package"]
        if evidence.get("review_queue") is not None:
            final_shown["review_queue"] = evidence["review_queue"]
        if evidence.get("reporting_queue") is not None:
            final_shown["reporting_queue"] = evidence["reporting_queue"]
        return RevenueRollupResult(status=status, paragraph=paragraph, reason=reason, evidence=final_shown)

    # When the StandardPackage is stamped, board prose comes from evidence only —
    # never an LLM draft that can leave "$X" placeholders or prompt-template voice.
    if evidence.get("standard_package"):
        salvaged = _deterministic_rollup_paragraph(evidence)
        if salvaged:
            return _result("ai", salvaged)

    if client is None:
        salvaged = _deterministic_rollup_paragraph(evidence)
        if salvaged:
            return _result("ai", salvaged)
        return _result("fallback", reason="No analysis model is configured. Showing the calculated sentence.")
    try:
        raw = client.generate(system_prompt=ROLLUP_SYSTEM, user_prompt=json.dumps(shown, default=str))
    except (LLMError, Exception):
        salvaged = _deterministic_rollup_paragraph(evidence)
        if salvaged:
            return _result("ai", salvaged)
        return _result("fallback", reason="The analysis is unavailable. Showing the calculated sentence.")
    paragraph = str(raw.get("paragraph") or "").strip() if isinstance(raw, dict) else ""
    paragraph = _without_money_placeholders(paragraph, evidence) or paragraph
    polish_evidence = {**evidence, "require_named_drivers": True}
    ok, reason = check_revenue_paragraph(paragraph, polish_evidence)
    if not ok and paragraph:
        kept = _kept_paragraph(paragraph, evidence)
        if kept:
            return _result("ai", kept)
    if not ok and paragraph:
        correction = (
            "The previous paragraph was rejected.\n"
            f"Reason: {reason}\n"
            "Rejected paragraph:\n"
            f"{paragraph}\n"
            "Rewrite it from the evidence below. Keep every number and every cause inside that evidence.\n"
            "Never write $X or any placeholder for a dollar amount.\n"
            + json.dumps(shown, default=str)
        )
        try:
            rewritten = client.generate(system_prompt=ROLLUP_SYSTEM, user_prompt=correction)
        except (LLMError, Exception):
            rewritten = None
        if isinstance(rewritten, dict):
            second = str(rewritten.get("paragraph") or "").strip()
            second = _without_money_placeholders(second, evidence) or second
            second_ok, second_reason = check_revenue_paragraph(second, polish_evidence)
            if second_ok:
                return _result("ai", _finalize_paragraph(second, evidence))
            kept = _kept_paragraph(second, evidence)
            if kept:
                return _result("ai", kept)
            reason = second_reason or reason
    if not ok:
        salvaged = _deterministic_rollup_paragraph(evidence)
        if salvaged:
            return _result("ai", salvaged)
        return _result("fallback", reason=reason)
    return _result("ai", _finalize_paragraph(paragraph, evidence))
