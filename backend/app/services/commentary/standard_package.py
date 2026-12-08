"""Build the five-record StandardPackage from a rollup evidence stamp."""

from __future__ import annotations

import re
from typing import Any

from app.services.commentary.standard_records import (
    Driver,
    Event,
    LineChange,
    Link,
    OwnerQuestion,
    ReviewerFlag,
    StandardPackage,
)
from app.services.commentary.evidence_webs import (
    enrich_evidence_webs,
    queue_missing_m2_webs_for_line,
)
from app.services.commentary.material_escalation import ESCALATION_WEB, escalation_for_line
from app.services.commentary.standard_checks import classify_account_kind, checks_for_kind
from app.services.commentary.standard_events import classify_txn_move, txn_comparison
from app.services.commentary.why_rank import (
    MEASURE_ARR,
    MEASURE_VARIANCE_DOLLARS,
    BASE_FLOOR,
    COVERAGE_FLOOR_SHARE,
    trips_materiality,
)

# Company relative defaults (standard settings).
LINE_SHARE_OF_PARENT = COVERAGE_FLOOR_SHARE  # Campfire: 10% of prior/base (legacy name kept)
DRIVER_SHARE_OF_LINE = COVERAGE_FLOOR_SHARE  # name when ≥10% of line (or $10k)
ARR_RUNRATE_GAP_SHARE = 0.10


_PLACEHOLDER_VENDOR = re.compile(
    r"^vendor\s+(engineering|product|sales|marketing|support|finance|customer\s+success|r&d|g&a|legal)\s*$",
    re.IGNORECASE,
)


_DEPT_ONLY = re.compile(
    r"^(engineering|product|sales|marketing|support|finance|customer\s+success|r&d|g&a|legal)$",
    re.IGNORECASE,
)


UNCODED_COUNTERPARTY = "uncoded"


def is_placeholder_counterparty(name: str, *, bucket: str = "") -> bool:
    """True for fallback labels like 'Vendor Engineering' or dept-as-vendor.

    Empty names are not placeholders here — use normalize_counterparty so blanks
    become the explicit uncoded bucket instead of silent omission.
    """
    text = (name or "").strip()
    if not text:
        return False
    if text.casefold() == UNCODED_COUNTERPARTY:
        return False
    if _PLACEHOLDER_VENDOR.match(text):
        return True
    # Bucket "Vendor" + counterparty that is only a department name.
    if bucket and bucket.strip().casefold() == "vendor" and _DEPT_ONLY.match(text):
        return True
    # Combined form already in the customer field.
    if _PLACEHOLDER_VENDOR.match(f"Vendor {text}"):
        return True
    # Channel rollups as "vendors" are not real payees.
    if bucket and bucket.strip().casefold() == "channel" and _DEPT_ONLY.match(text):
        return True
    return False


def normalize_counterparty(name: str, *, bucket: str = "") -> tuple[str, bool]:
    """Real payee, or explicit uncoded — never invent a vendor from department/channel.

    Returns (display_name, is_uncoded).
    """
    text = (name or "").strip()
    if not text:
        return UNCODED_COUNTERPARTY, True
    if text.casefold() == UNCODED_COUNTERPARTY:
        return UNCODED_COUNTERPARTY, True
    if text.casefold() in {"unnamed vendor", "unknown", "unknown vendor", "n/a", "na"}:
        return UNCODED_COUNTERPARTY, True
    if is_placeholder_counterparty(text, bucket=bucket):
        return UNCODED_COUNTERPARTY, True
    return text, False


_ARR_BUCKETS = frozenset(
    {"new business", "expansion", "churn", "contraction", "reactivation"}
)


def is_gl_account_line(line: dict[str, Any]) -> bool:
    """True for GL / account×dept grain — not a bare department rollup row."""
    label = str(line.get("label") or "").strip()
    dept = str(line.get("department") or "").strip()
    acct = str(line.get("account_number") or "").strip()
    if acct:
        return True
    if re.match(r"^\d{3,}\b", label):
        return True
    # g2 account×dept: department stamped separately from the GL label.
    if dept and label and dept.casefold() != label.casefold():
        return True
    return False


def score_event_for_line(evt: Event, line: dict[str, Any]) -> int:
    """Higher score = better attach. Department never wins over account keys on GL lines."""
    label = str(line.get("label") or "").strip()
    if not label:
        return 0
    label_cf = label.casefold()
    line_dept = str(line.get("department") or "").strip()
    line_acct = str(line.get("account_number") or "").strip()
    evt_dept = (evt.department or "").strip()
    evt_acct = (evt.account_number or "").strip()
    evt_alabel = (evt.account_label or "").strip()
    bucket_cf = (evt.bucket or "").casefold()
    score = 0

    if evt_acct and (
        evt_acct == line_acct or re.search(rf"\b{re.escape(evt_acct)}\b", label) is not None
    ):
        score = max(score, 100)
    if evt_alabel:
        al = evt_alabel.casefold()
        if al == label_cf:
            score = max(score, 95)
        elif al in label_cf or label_cf in al:
            score = max(score, 80)

    gl_grain = is_gl_account_line(line)
    if evt_dept and not gl_grain:
        # Department rollup rows only — never "G&A" substring inside "Other G&A" GL labels.
        if evt_dept.casefold() == label_cf or (
            line_dept and evt_dept.casefold() == line_dept.casefold()
        ):
            score = max(score, 40)
    elif evt_dept and gl_grain and not evt_acct and not evt_alabel:
        # Dept-only flux (e.g. payroll): stick to GL lines in that department.
        if line_dept and evt_dept.casefold() == line_dept.casefold():
            score = max(score, 30)
        elif evt_dept.casefold() == label_cf:
            score = max(score, 30)

    if "subscription" in label_cf and bucket_cf in _ARR_BUCKETS:
        if not evt_acct and not evt_alabel and not evt_dept:
            score = max(score, 50)
        elif not evt_acct and not evt_alabel:
            score = max(score, 45)

    return score


def assign_events_to_lines(
    events: list[Event],
    line_specs: list[tuple[str, dict[str, Any]]],
) -> dict[str, list[Event]]:
    """Each event attaches to at most one line (best score; ties → closer $ to line variance)."""
    out: dict[str, list[Event]] = {lid: [] for lid, _ in line_specs}
    for evt in events:
        if evt.placeholder:
            continue
        best_id = ""
        best_score = 0
        best_gap = float("inf")
        for line_id, line in line_specs:
            score = score_event_for_line(evt, line)
            if score <= 0:
                continue
            variance = _num(line.get("variance"))
            amt = evt.amount
            gap = (
                abs(abs(amt) - abs(variance))
                if amt is not None and variance is not None
                else float("inf")
            )
            if score > best_score or (score == best_score and gap < best_gap):
                best_score = score
                best_gap = gap
                best_id = line_id
        if best_id:
            out[best_id].append(evt)
    return out


def line_change_id_for(section_id: str, label: str, department: str = "") -> str:
    """Stable id — include department when account×dept grain would otherwise collide."""
    dept = (department or "").strip()
    lab = (label or "").strip()
    if dept and dept.casefold() != lab.casefold():
        return f"lc_{_slug(section_id, lab, dept)}"
    return f"lc_{_slug(section_id, lab)}"


def line_is_relevant(
    variance: float | None,
    *,
    parent_variance: float | None = None,
    comparison_amount: float | None = None,
    has_story_link: bool = False,
    line_share: float = LINE_SHARE_OF_PARENT,
    materiality: float = BASE_FLOOR,
) -> bool:
    """Comment XOR silence: Campfire `$10k or 10%` shared flag only.

    `has_story_link` does not force a comment on an unflagged line — that broke
    coverage XOR. Parent share is ignored; base is the line's own prior/comparison
    when present, else the parent move as a fallback base.
    """
    del has_story_link  # retained for call-site compatibility; never overrides the flag
    if variance is None:
        return False
    base = comparison_amount if comparison_amount is not None else parent_variance
    return trips_materiality(
        variance,
        base=base,
        floor=materiality,
        pct=line_share,
    )


def anomaly_flags_for_line(
    *,
    line_id: str,
    label: str,
    variance: float | None,
    current: float | None,
    comparison_amount: float | None,
) -> list[ReviewerFlag]:
    flags: list[ReviewerFlag] = []
    if comparison_amount is not None and comparison_amount < 0:
        flags.append(
            ReviewerFlag(
                kind="negative_prior",
                line_change_id=line_id,
                message=(
                    f"{label} was {_fmt_short(comparison_amount)} last period; "
                    "confirm the entry before comparing."
                ),
                amount=comparison_amount,
            )
        )
    # Only when prior is known and negative (or near-zero) so the change cannot be a normal MoM.
    if (
        variance is not None
        and current is not None
        and comparison_amount is not None
        and comparison_amount < 0
        and abs(current) >= 1
        and abs(variance) > abs(current) + 1
    ):
        flags.append(
            ReviewerFlag(
                kind="change_exceeds_ending",
                line_change_id=line_id,
                message=f"{label} change {_fmt_short(variance)} exceeds ending {_fmt_short(current)}.",
                amount=variance,
            )
        )
    return flags


def _fmt_short(amount: float) -> str:
    abs_amt = abs(amount)
    sign = "-" if amount < 0 else ""
    if abs_amt >= 1_000_000:
        return f"{sign}${abs_amt / 1_000_000:.2f}M"
    if abs_amt >= 1_000:
        return f"{sign}${abs_amt / 1_000:.0f}K"
    return f"{sign}${abs_amt:.0f}"


def _slug(*parts: str) -> str:
    raw = "|".join(p.strip() for p in parts if p and str(p).strip())
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", raw).strip("_").lower()
    return cleaned or "row"


def build_standard_package(evidence: dict[str, Any], *, settings: dict[str, Any] | None = None) -> StandardPackage:
    """Map rollup evidence into LineChange / Driver / Event / Link / OwnerQuestion."""
    enrich_evidence_webs(evidence)
    cfg = {
        "line_share_of_parent": LINE_SHARE_OF_PARENT,
        "driver_share_of_line": DRIVER_SHARE_OF_LINE,
        "arr_runrate_gap_share": ARR_RUNRATE_GAP_SHARE,
        **(settings or {}),
        **(evidence.get("standard_settings") or {}),
    }
    parent = evidence.get("parent") or {}
    parent_variance = _num(parent.get("variance"))
    materiality = _num(evidence.get("materiality")) or BASE_FLOOR
    period = str(evidence.get("period") or "")
    comparison = str(evidence.get("comparison") or "")
    comparison_kind = str(evidence.get("comparison_kind") or "")
    section_id = str(evidence.get("section_id") or "")

    line_changes: list[LineChange] = []
    drivers: list[Driver] = []
    events: list[Event] = []
    links: list[Link] = []
    questions: list[OwnerQuestion] = []
    flags: list[ReviewerFlag] = []

    feed_gaps = list(evidence.get("feed_gaps") or [])
    blocked_by_tie: set[str] = set()
    for gap in feed_gaps:
        source = str(gap.get("source") or "feed")
        amount = _num(gap.get("amount"))
        reason = str(gap.get("reason") or "sources disagree")
        flag = ReviewerFlag(
            kind="absolute_tie",
            line_change_id="",
            message=f"{source}: {reason}" + (f" ({_fmt_short(amount)})" if amount is not None else ""),
            amount=amount,
        )
        flags.append(flag)

    # Uncoded / former placeholders need reviewer flags; uncoded still may appear in prose.
    for raw in list(evidence.get("unmapped_placeholders") or []):
        customer = str(raw.get("customer") or UNCODED_COUNTERPARTY).strip() or UNCODED_COUNTERPARTY
        amount = _num(raw.get("amount"))
        flags.append(
            ReviewerFlag(
                kind="unmapped_vendor",
                line_change_id="",
                message=(
                    f"Uncoded counterparty ({_fmt_short(amount) if amount is not None else 'n/a'}); "
                    "map to a real payee before naming."
                ),
                amount=amount,
            )
        )

    # Pre-index events for story links / uncoded tags.
    raw_events = list(evidence.get("events") or [])
    for idx, raw in enumerate(raw_events):
        bucket = str(raw.get("bucket") or "").strip()
        customer, uncoded = normalize_counterparty(
            str(raw.get("customer") or ""),
            bucket=bucket,
        )
        if raw.get("uncoded"):
            uncoded = True
            customer = UNCODED_COUNTERPARTY
        amount = _num(raw.get("amount"))
        # Uncoded is board-stating missing mapping; not a silent placeholder omit.
        placeholder = bool(raw.get("placeholder")) and not uncoded
        event_id = f"evt_{_slug(customer or str(idx), bucket, str(amount or 0))}"
        measure = str(raw.get("measure") or "")
        event_kind = str(raw.get("event_kind") or "").strip()
        entry_type = str(raw.get("entry_type") or "").strip()
        tag = str(raw.get("tag") or "").strip()
        prior_amount = _num(raw.get("prior_amount"))
        current_amount = _num(raw.get("current_amount"))
        discovery = "customer_arr" if measure == MEASURE_ARR or not event_kind else event_kind
        if event_kind == "payroll_batch":
            discovery = "flux_payroll"
        elif event_kind == "vendor_spend":
            discovery = "flux_vendor"
        elif event_kind == "credit_reversal":
            discovery = "flux_vendor"
        move_label = classify_txn_move(
            prior_amount=prior_amount,
            current_amount=current_amount,
            entry_type=entry_type,
            event_kind=event_kind,
            amount=amount,
        )
        tx_count_raw = _num(raw.get("tx_count"))
        prior_tx_raw = _num(raw.get("prior_tx_count"))
        evt = Event(
            id=event_id,
            description=customer,
            discovery=discovery,
            periods=[period] if period else [],
            recurrence=str(raw.get("recurrence") or "unknown"),
            evidence=[str(raw.get("account_number") or ""), tag],
            status="waiting" if (placeholder or uncoded) else "confirmed",
            amount=amount,
            bucket=bucket,
            counterparty=customer,
            department=str(raw.get("department") or ""),
            account_number=str(raw.get("account_number") or ""),
            account_label=str(raw.get("account_label") or ""),
            placeholder=placeholder,
            prior_amount=prior_amount,
            current_amount=current_amount,
            move_label=move_label,
            tx_count=int(tx_count_raw) if tx_count_raw is not None else None,
            prior_tx_count=int(prior_tx_raw) if prior_tx_raw is not None else None,
            entry_type=entry_type,
            event_kind=event_kind,
            tag=tag,
            uncoded=uncoded,
        )
        events.append(evt)
        if uncoded and amount is not None and not any(
            f.kind == "unmapped_vendor" and f.amount == amount for f in flags
        ):
            flags.append(
                ReviewerFlag(
                    kind="unmapped_vendor",
                    line_change_id="",
                    message=f"Uncoded counterparty ({_fmt_short(amount)}); map to a real payee before naming.",
                    amount=amount,
                )
            )

    # Compensation / shared-driver detection across lines.
    driver_label_lines: dict[str, list[tuple[str, float]]] = {}

    # Pass 1: stable line ids + unique event attach (one event → one line).
    line_rows: list[dict[str, Any]] = []
    line_specs: list[tuple[str, dict[str, Any]]] = []
    for line in evidence.get("lines") or []:
        label = str(line.get("label") or "").strip()
        if not label:
            continue
        department = str(line.get("department") or "").strip()
        line_id = line_change_id_for(section_id, label, department)
        line_rows.append(line)
        line_specs.append((line_id, line))
    events_by_line = assign_events_to_lines(events, line_specs)

    for line, (line_id, _) in zip(line_rows, line_specs):
        label = str(line.get("label") or "").strip()
        variance = _num(line.get("variance"))
        current = _num(line.get("current"))
        prior = _num(line.get("comparison_amount"))
        named = list((line.get("ranked") or {}).get("named") or line.get("drivers") or [])
        has_link = bool(named) or bool(line.get("facts"))
        line_events = list(events_by_line.get(line_id) or [])
        relevant = line_is_relevant(
            variance,
            parent_variance=parent_variance,
            comparison_amount=prior,
            has_story_link=has_link or bool(line_events),
            line_share=float(cfg["line_share_of_parent"]),
            materiality=materiality,
        )
        anomaly = anomaly_flags_for_line(
            line_id=line_id,
            label=label,
            variance=variance,
            current=current,
            comparison_amount=prior,
        )
        blocked = bool(anomaly)
        block_reason = anomaly[0].message if anomaly else ""
        flags.extend(anomaly)

        # Absolute tie: only block a line when the gap names this department/account,
        # or when inline payroll vs GL compensation disagrees (below). Soft feed_gaps
        # alone no longer silence every line in the section.
        for gap in feed_gaps:
            gap_src = str(gap.get("source") or "").casefold()
            gap_reason = str(gap.get("reason") or "").casefold()
            targets_line = label.casefold() in gap_src or label.casefold() in gap_reason
            if not targets_line:
                continue
            if "payroll" in gap_src or "labor" in gap_src or "compensation" in gap_src or "tie" in gap_src:
                blocked = True
                blocked_by_tie.add(line_id)
                if not block_reason:
                    block_reason = str(gap.get("reason") or "sources disagree")
                flags.append(
                    ReviewerFlag(
                        kind="absolute_tie",
                        line_change_id=line_id,
                        message=f"{label}: {block_reason}",
                        amount=_num(gap.get("amount")),
                    )
                )

        # Detect inline payroll vs GL compensation disagreement from drivers+events.
        comp_driver = next(
            (
                d
                for d in named
                if "compensat" in str(d.get("label") or "").casefold()
                or str(d.get("label") or "").casefold() in {"payroll", "salaries", "wages"}
            ),
            None,
        )
        payroll_evt = next(
            (e for e in line_events if e.discovery == "flux_payroll" or "payroll" in e.counterparty.casefold()),
            None,
        )
        if comp_driver and payroll_evt:
            gl_amt = _num(comp_driver.get("variance"))
            pay_amt = payroll_evt.amount
            if gl_amt is not None and pay_amt is not None and abs(gl_amt - pay_amt) >= 1:
                blocked = True
                blocked_by_tie.add(line_id)
                msg = (
                    f"{label} GL compensation {_fmt_short(gl_amt)} against payroll "
                    f"{_fmt_short(pay_amt)}: {_fmt_short(gl_amt - pay_amt)} unresolved."
                )
                block_reason = msg
                flags.append(
                    ReviewerFlag(kind="absolute_tie", line_change_id=line_id, message=msg, amount=gl_amt - pay_amt)
                )

        held = bool(blocked)
        escalation = escalation_for_line(
            label=label,
            amount=variance,
            base=prior,
            floor=materiality,
        )
        # Relevant for relative tests stays true so held lines remain in parent math (case 34).
        lc = LineChange(
            id=line_id,
            account=label,
            account_number=str(line.get("account_number") or ""),
            # account×dept grain stamps department separately; dept lines use own label.
            department=str(line.get("department") or label),
            period=period,
            comparison=comparison,
            comparison_kind=comparison_kind,
            amount=variance,
            current=current,
            comparison_amount=prior,
            owner=str(line.get("owner") or ""),
            section_id=section_id,
            relevant=relevant,
            blocked=blocked,
            held=held,
            block_reason=block_reason,
            ready=not held,
            escalation=escalation,
        )
        line_changes.append(lc)
        line["line_change_id"] = line_id
        line["relevant"] = lc.relevant
        line["blocked"] = blocked
        line["held"] = held
        line["ready"] = not held
        line["escalation"] = escalation

        # m1-g3: counterparty moves labeled new/gone/up/down/credit; foots by construction.
        txn_rows = [
            {
                "counterparty": evt.counterparty,
                "amount": evt.amount,
                "prior_amount": evt.prior_amount,
                "current_amount": evt.current_amount,
                "event_kind": evt.event_kind,
                "entry_type": evt.entry_type,
                "tx_count": evt.tx_count,
                "prior_tx_count": evt.prior_tx_count,
                "account_number": evt.account_number,
                "department": evt.department,
            }
            for evt in line_events
            if not evt.placeholder
        ]
        if txn_rows:
            line["txn_comparison"] = txn_comparison(
                txn_rows,
                materiality=materiality,
                line_variance=variance,
            )
        else:
            line["txn_comparison"] = None

        # Tie gap from ranker → review queue (cases 33/35).
        tie_gap = (line.get("ranked") or {}).get("tie_gap")
        if tie_gap is not None and abs(float(tie_gap)) >= 1:
            named_labels = {
                str(d.get("label") or "").strip()
                for d in (named or [])
                if str(d.get("label") or "").strip()
            }
            unnamed_labels = {
                str(p.get("label") or "").strip()
                for p in (line.get("other_accounts_parts") or (line.get("ranked") or {}).get("unnamed") or [])
                if str(p.get("label") or "").strip()
            }
            line_labels = {
                str(d.get("label") or "").strip()
                for d in (line.get("drivers") or [])
                if str(d.get("label") or "").strip()
            }
            neither = sorted(
                lab for lab in line_labels if lab not in named_labels and lab not in unnamed_labels
            )
            flags.append(
                ReviewerFlag(
                    kind="tie_gap",
                    line_change_id=line_id,
                    message=(
                        label
                        + ": named amounts plus other accounts miss the line by "
                        + _fmt_short(float(tie_gap))
                        + (
                            "; accounts in neither list: " + ", ".join(neither)
                            if neither
                            else "; no account in the line covers this gap"
                        )
                    ),
                    amount=float(tie_gap),
                )
            )

        linked_sum = 0.0
        for d_idx, raw_d in enumerate(named):
            d_label = str(raw_d.get("label") or "").strip()
            d_amt = _num(raw_d.get("variance"))
            if not d_label or d_amt is None:
                continue
            # Placeholder drivers never become named Drivers for prose.
            if is_placeholder_counterparty(d_label) or d_label.casefold().startswith("vendor ") and is_placeholder_counterparty(
                d_label
            ):
                flags.append(
                    ReviewerFlag(
                        kind="unmapped_vendor",
                        line_change_id=line_id,
                        message=f"Unmapped placeholder driver '{d_label}' ({_fmt_short(d_amt)}).",
                        amount=d_amt,
                    )
                )
                continue
            if _PLACEHOLDER_VENDOR.match(d_label):
                flags.append(
                    ReviewerFlag(
                        kind="unmapped_vendor",
                        line_change_id=line_id,
                        message=f"Unmapped placeholder driver '{d_label}' ({_fmt_short(d_amt)}).",
                        amount=d_amt,
                    )
                )
                continue
            share = (abs(d_amt) / abs(variance)) if variance and abs(variance) >= 1 else None
            # Share setting: keep if ≥ share of line even under dollar floor.
            measure = str(raw_d.get("measure") or MEASURE_VARIANCE_DOLLARS)
            driver_id = f"drv_{_slug(line_id, d_label, str(d_idx))}"
            recurrence = str(raw_d.get("recurrence") or "unknown")
            if not recurrence or recurrence == "unknown":
                entry = str(raw_d.get("entry_type") or "").casefold()
                if "revers" in entry or "one" in entry:
                    recurrence = "one-time"
                elif "accrual" in entry or "timing" in entry:
                    recurrence = "timing"
            drv = Driver(
                id=driver_id,
                name=d_label,
                unit="usd",
                measure=measure,
                amount=d_amt,
                accounts=[label],
                source="gl_child",
                recurrence=recurrence,
            )
            drivers.append(drv)
            link = Link(
                id=f"lnk_{driver_id}",
                line_change_id=line_id,
                driver_id=driver_id,
                amount=d_amt,
                how_found="gl_child",
                share=share,
            )
            links.append(link)
            if measure == MEASURE_VARIANCE_DOLLARS:
                linked_sum += d_amt
            key = d_label.casefold()
            driver_label_lines.setdefault(key, []).append((line_id, d_amt))

            # Recurrence unknown → owner question (case 11).
            if recurrence == "unknown" and lc.relevant and not blocked:
                questions.append(
                    OwnerQuestion(
                        id=f"oq_rec_{driver_id}",
                        line_change_id=line_id,
                        owner=lc.owner or label,
                        question=f"{d_label}: one-time last period, timing that will reverse, or a new run-rate?",
                        status="open",
                    )
                )

        for evt in line_events:
            if evt.placeholder:
                continue
            amt = evt.amount
            share = (abs(amt) / abs(variance)) if amt is not None and variance and abs(variance) >= 1 else None
            links.append(
                Link(
                    id=f"lnk_{evt.id}_{line_id}",
                    line_change_id=line_id,
                    event_id=evt.id,
                    amount=amt,
                    how_found=evt.discovery,
                    share=share,
                )
            )

        remainder = None if variance is None else variance - linked_sum
        if remainder is not None and abs(remainder) < 1:
            remainder = 0.0
        line["standard_remainder"] = remainder

        # Review-queue item when data can't explain (never appears in board prose).
        has_event = bool(line_events)
        has_volume_rate = _has_volume_rate_facts(line.get("facts") or [])
        if lc.relevant and not blocked:
            if not has_event and not has_volume_rate:
                named_ok = [
                    d
                    for d in named
                    if not is_placeholder_counterparty(str(d.get("label") or ""))
                    and not _PLACEHOLDER_VENDOR.match(str(d.get("label") or ""))
                ]
                top = str(named_ok[0].get("label") or label) if named_ok else label
                kind = classify_account_kind(label, driver_label=top)
                checks = ", ".join(checks_for_kind(kind))
                questions.append(
                    OwnerQuestion(
                        id=f"oq_why_{line_id}",
                        line_change_id=line_id,
                        owner=lc.owner or label,
                        question=(
                            "For "
                            + label
                            + " ("
                            + kind
                            + "/"
                            + top
                            + "): data checks still open — "
                            + checks
                            + "."
                        ),
                        status="open",
                    )
                )

    # ARR honesty on revenue sections (case 8).
    if section_id in {"", "revenue"} or "revenue" in section_id:
        _attach_arr_runrate_question(
            evidence,
            line_changes=line_changes,
            events=events,
            links=links,
            questions=questions,
            drivers=drivers,
            cfg=cfg,
            materiality=materiality,
        )

    # Shared driver story ids (case 9): mark multi-line drivers.
    shared: dict[str, list[tuple[str, float]]] = {
        k: v for k, v in driver_label_lines.items() if len(v) >= 2 and abs(sum(a for _, a in v)) >= materiality
    }
    for key, rows in shared.items():
        total = sum(a for _, a in rows)
        del total
        for drv in drivers:
            if drv.name.casefold() == key:
                drv.accounts = sorted({*(drv.accounts or []), *[lc.account for lc in line_changes if lc.id in {r[0] for r in rows}]})
        # One question per shared story (not per line).
        story_line_ids = {r[0] for r in rows}
        per_line = [q for q in questions if q.line_change_id in story_line_ids]
        if per_line:
            questions = [q for q in questions if q.line_change_id not in story_line_ids]
            display = key.title() if key.islower() else key
            questions.append(
                OwnerQuestion(
                    id="oq_story_" + key.replace(" ", "_"),
                    line_change_id=rows[0][0],
                    owner=display,
                    question=(
                        "Shared "
                        + display
                        + " across "
                        + str(len(rows))
                        + " departments: check pay dates, bonus/commission accruals, and headcount."
                    ),
                    status="open",
                )
            )

    deduped_q = _dedupe_questions(questions)
    package = StandardPackage(
        line_changes=line_changes,
        drivers=drivers,
        events=[e for e in events if not e.placeholder],
        links=links,
        owner_questions=deduped_q,
        reviewer_flags=_dedupe_flags(flags),
        settings={
            **cfg,
            "shared_drivers": {k: [{"line_change_id": lid, "amount": amt} for lid, amt in rows] for k, rows in shared.items()},
            "blocked_tie_count": float(len(blocked_by_tie)),
            "open_question_count": float(len([q for q in deduped_q if q.status == "open"])),
            "story_coverage": _story_coverage(line_changes, links),
        },
    )
    return package


def attach_standard_package(evidence: dict[str, Any], *, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Stamp evidence with standard_package + coverage extensions; mutate and return evidence."""
    package = build_standard_package(evidence, settings=settings)
    evidence["standard_package"] = package.model_dump_jsonable()
    coverage = dict(evidence.get("coverage") or {})
    coverage["story_coverage"] = float(package.settings.get("story_coverage") or 0.0)
    coverage["open_questions"] = float(package.settings.get("open_question_count") or 0.0)
    coverage["blocked_tie_count"] = float(package.settings.get("blocked_tie_count") or 0.0)
    evidence["coverage"] = coverage
    evidence["reviewer_flags"] = [f.model_dump() for f in package.reviewer_flags]
    evidence["owner_questions"] = [q.model_dump() for q in package.owner_questions]
    # M2-g0: material/relevant lines queue precise missing-feed ids (never invent M2 Why).
    attached = list(evidence.get("attached_feeds") or [])
    missing_feed_items: list[dict[str, Any]] = []
    for lc in package.line_changes:
        # m2-g6: only a material family line requires an M2 web. Campfire txn
        # comment is enough for every other material line. Immaterial stays silent.
        if lc.escalation != ESCALATION_WEB or lc.blocked or lc.held:
            continue
        missing_feed_items.extend(
            queue_missing_m2_webs_for_line(
                label=lc.account,
                line_change_id=lc.id,
                attached=attached,
                amount=lc.amount,
            )
        )
    evidence["missing_feed_queue"] = missing_feed_items
    # Review queue = flags + open owner questions + missing feeds; never rendered in board prose.
    evidence["review_queue"] = list(evidence["reviewer_flags"]) + [
        {**q, "kind": "owner_question"} for q in evidence["owner_questions"] if q.get("status") == "open"
    ] + missing_feed_items
    by_id = {lc.id: lc for lc in package.line_changes}
    for line in evidence.get("lines") or []:
        lid = str(line.get("line_change_id") or "")
        lc = by_id.get(lid)
        if lc:
            line["relevant"] = lc.relevant
            line["blocked"] = lc.blocked
            line["held"] = lc.held
            line["ready"] = lc.ready
            line["block_reason"] = lc.block_reason
    return evidence


def _attach_arr_runrate_question(
    evidence: dict[str, Any],
    *,
    line_changes: list[LineChange],
    events: list[Event],
    links: list[Link],
    questions: list[OwnerQuestion],
    drivers: list[Driver],
    cfg: dict[str, Any],
    materiality: float,
) -> None:
    """ARR is context only; emit run-rate gap owner question when material."""
    # Net ARR from events (new/expansion positive; churn/contraction negative magnitudes in buckets).
    net_arr = 0.0
    saw = False
    for evt in evidence.get("events") or []:
        bucket = str(evt.get("bucket") or "").casefold()
        amount = _num(evt.get("amount"))
        if amount is None:
            continue
        if bucket in {"new business", "expansion", "reactivation"}:
            net_arr += abs(amount)
            saw = True
        elif bucket in {"churn", "contraction"}:
            net_arr -= abs(amount)
            saw = True
        elif str(evt.get("measure") or "") == MEASURE_ARR:
            net_arr += amount
            saw = True
    # Also scan ARR facts on subscription line.
    sub = next(
        (
            line
            for line in evidence.get("lines") or []
            if "subscription" in str(line.get("label") or "").casefold()
        ),
        None,
    )
    if not saw:
        for fact in (sub or {}).get("facts") or []:
            label = str(fact.get("label") or "").casefold()
            if "arr" not in label:
                continue
            current = _num(fact.get("current"))
            base = _num(fact.get("base"))
            if current is None or base is None:
                continue
            delta = current - base
            if "churn" in label or "contraction" in label:
                net_arr -= abs(delta)
            else:
                net_arr += abs(delta) if delta >= 0 else delta
            saw = True
    if not saw or sub is None:
        return
    rev_var = _num(sub.get("variance"))
    if rev_var is None:
        return
    run_rate = net_arr / 12.0
    gap = rev_var - run_rate
    # Mark ARR drivers as context measure — never remainder.
    for drv in drivers:
        if "arr" in drv.name.casefold():
            drv.measure = MEASURE_ARR
    for evt in events:
        if evt.bucket.casefold() in {
            "new business",
            "expansion",
            "churn",
            "contraction",
            "reactivation",
        }:
            # keep as event; links already non-remainder via measure on drivers
            pass
    gap_share = float(cfg.get("arr_runrate_gap_share") or ARR_RUNRATE_GAP_SHARE)
    if abs(gap) < max(materiality, abs(rev_var) * gap_share):
        return
    line_id = str(sub.get("line_change_id") or "")
    if not line_id:
        label = str(sub.get("label") or "Subscription")
        lc = next((x for x in line_changes if x.account == label), None)
        line_id = lc.id if lc else f"lc_{_slug('revenue', label)}"
    questions.append(
        OwnerQuestion(
            id=f"oq_arr_{line_id}",
            line_change_id=line_id,
            owner="Revenue",
            question=(
                f"ARR run-rate is about {_fmt_short(run_rate)}/month vs subscription change "
                f"{_fmt_short(rev_var)}; what made up the {_fmt_short(gap)} gap "
                "(prior-month ramps, catch-up, or usage)?"
            ),
            status="open",
        )
    )
    # Context driver for the run-rate itself.
    drivers.append(
        Driver(
            id=f"drv_arr_runrate_{line_id}",
            name="ARR run-rate (net new ÷ 12)",
            unit="usd_per_month",
            measure=MEASURE_ARR,
            amount=run_rate,
            accounts=[str(sub.get("label") or "Subscription")],
            source="arr_waterfall",
            recurrence="run-rate",
        )
    )


def _has_volume_rate_facts(facts: list[dict[str, Any]]) -> bool:
    labels = [str(f.get("label") or "").casefold() for f in facts]
    has_count = any("implementation" in lab and "fee" not in lab for lab in labels) or any(
        lab in {"implementations", "customers", "users", "heads"} or lab.endswith(" count") for lab in labels
    )
    has_rate = any("average" in lab or "fee" in lab or "rate" in lab or "price" in lab for lab in labels)
    return has_count and has_rate


def _story_coverage(line_changes: list[LineChange], links: list[Link]) -> float:
    relevant = [lc for lc in line_changes if lc.relevant and not lc.blocked]
    if not relevant:
        return 0.0
    linked_ids = {lnk.line_change_id for lnk in links if lnk.driver_id or lnk.event_id}
    covered = sum(1 for lc in relevant if lc.id in linked_ids)
    return covered / len(relevant)


def _dedupe_questions(items: list[OwnerQuestion]) -> list[OwnerQuestion]:
    seen: set[str] = set()
    out: list[OwnerQuestion] = []
    for item in items:
        key = item.id or f"{item.line_change_id}|{item.question}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _dedupe_flags(items: list[ReviewerFlag]) -> list[ReviewerFlag]:
    seen: set[str] = set()
    out: list[ReviewerFlag] = []
    for item in items:
        key = f"{item.kind}|{item.line_change_id}|{item.message}"
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number
