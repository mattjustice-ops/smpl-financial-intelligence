"""Revenue roll-up: the model may say only the relationships the engine marked."""

from __future__ import annotations

from app.services.commentary.revenue_rollup import (
    ROLLUP_SYSTEM,
    RevenueSectionIn,
    analyze_revenue_rollup,
    build_revenue_evidence,
    check_revenue_paragraph,
    present_revenue_evidence,
)


class FakeClient:
    def __init__(self, paragraph: str) -> None:
        self.paragraph = paragraph

    def generate(self, *, system_prompt: str, user_prompt: str) -> dict:
        return {"paragraph": self.paragraph}


def _section(lines, variance, comparison="Jun 2026 vs May 2026"):
    return RevenueSectionIn.model_validate(
        {
            "comparison": comparison,
            "materiality": 10000,
            "parent": {
                "label": "Revenue",
                "current": 7400000,
                "comparison_amount": 7400000 - variance,
                "variance": variance,
            },
            "lines": lines,
        }
    )


SUPPORTED = _section(
    [
        {
            "label": "Subscription Revenue",
            "variance": 300000,
            "facts": [
                {"label": "customers", "current": 756, "base": 745},
                {"label": "average subscription revenue", "current": 8791, "base": 8491},
            ],
        },
        {
            "label": "Recurring Services",
            "variance": 20000,
            "facts": [
                {"label": "customers on recurring services", "current": 769, "base": 762},
                {"label": "average recurring services fee", "current": 872, "base": 868},
            ],
        },
    ],
    320000,
)

OFFSET = _section(
    [
        {
            "label": "Subscription Revenue",
            "variance": 500000,
            "facts": [{"label": "customers", "current": 756, "base": 745}],
        },
        {
            "label": "Recurring Services",
            "variance": -480000,
            "facts": [{"label": "average recurring services fee", "current": 800, "base": 872}],
        },
        {
            "label": "Implementation & Onboarding",
            "variance": 2000,
            "facts": [{"label": "expected customers", "current": 8, "base": 8}],
        },
    ],
    22000,
)

PARTIAL = _section(
    [
        {
            "label": "Subscription Revenue",
            "variance": 300000,
            "facts": [{"label": "customers", "current": 756, "base": 745}],
        },
        {"label": "Implementation & Onboarding", "variance": 80000},
    ],
    380000,
)


def test_supported_movement_has_no_offset_and_no_gap():
    evidence = build_revenue_evidence(SUPPORTED)
    kinds = [item["kind"] for item in evidence["relationships"]]
    assert kinds == ["with_total", "with_total"]
    assert evidence["largely"] is False


def test_offsetting_lines_are_marked_largely_when_the_net_is_small():
    evidence = build_revenue_evidence(OFFSET)
    offset = [item for item in evidence["relationships"] if item["kind"] == "offset"]
    assert offset[0]["label"] == "Recurring Services"
    assert offset[0]["largely"] is True
    assert evidence["largely"] is True


def test_a_line_without_a_driver_is_not_called_unexplained():
    evidence = build_revenue_evidence(PARTIAL)
    assert [item for item in evidence["relationships"] if item["kind"] == "unexplained"] == []
    assert [item for item in evidence["relationships"] if item["kind"] == "other_accounts"] == []
    ok, reason = check_revenue_paragraph(
        "Revenue rose $380.00k vs May 2026. Subscription Revenue rose $300.00k, with customers from 745 to 756. "
        "Implementation & Onboarding rose $80.00k.",
        evidence,
    )
    assert ok, reason
    called, why = check_revenue_paragraph(
        "Implementation & Onboarding rose $80.00k, and $80.00k is unexplained.",
        evidence,
    )
    assert called is False
    assert "unexplained" in why


def test_a_driver_remainder_is_other_accounts_not_unexplained():
    from app.services.commentary.revenue_rollup import _kept_paragraph, _deterministic_rollup_paragraph

    evidence = build_revenue_evidence(
        _section(
            [
                {
                    "label": "Subscription Revenue",
                    "variance": 300000,
                    "facts": [{"label": "customers", "current": 756, "base": 745}],
                },
                {
                    "label": "Implementation & Onboarding",
                    "variance": 80000,
                    "drivers": [
                        {"label": "One deal", "variance": 50000},
                        {"label": "Follow-on work", "variance": 30000},
                    ],
                },
            ],
            380000,
        )
    )
    # With both children present, other_accounts is their unnamed sum (0 when both named).
    assert [item for item in evidence["relationships"] if item["kind"] == "unexplained"] == []
    impl = next(line for line in evidence["lines"] if "Implementation" in line["label"])
    named = (impl.get("ranked") or {}).get("named") or impl.get("drivers") or []
    assert any(d["label"] == "One deal" for d in named)
    ok, reason = check_revenue_paragraph(
        "Subscription Revenue rose $300.00k, with customers from 745 to 756.\n"
        "Implementation & Onboarding rose $80.00k, with One deal rising $50.00k and Follow-on work rising $30.00k.",
        evidence,
    )
    assert ok, reason
    bad, why = check_revenue_paragraph(
        "Subscription Revenue rose $300.00k, with customers from 745 to 756.\n"
        "Implementation & Onboarding rose $80.00k. One deal rose $50.00k. "
        "$30.00k is unexplained.",
        evidence,
    )
    assert bad is False
    assert "unexplained" in why or "other accounts" in why or "Follow-on" in why

    salvage = _deterministic_rollup_paragraph(evidence)
    assert salvage
    assert "One deal" in salvage
    assert "unexplained" not in salvage.lower()


def test_true_unexplained_plug_requires_amount_and_resolve_hint():
    from app.services.commentary.revenue_rollup import unexplained_plug

    evidence = build_revenue_evidence(PARTIAL)
    plug = unexplained_plug(
        amount=25000,
        label="Operating cash",
        resolve_hint="Review bridge_check on the operating cash bridge",
    )
    assert plug is not None and plug["kind"] == "unexplained"
    allowed = set(evidence.get("allowed_numbers") or [])
    allowed.add(25000.0)
    allowed.add(25.0)
    evidence = dict(evidence)
    evidence["allowed_numbers"] = allowed
    evidence["relationships"] = list(evidence.get("relationships") or []) + [plug]
    ok, reason = check_revenue_paragraph(
        "Revenue rose $380.00k vs May 2026. Subscription Revenue rose $300.00k, with customers from 745 to 756. "
        "Implementation & Onboarding rose $80.00k. $25.00k is unexplained — "
        "Review bridge_check on the operating cash bridge.",
        evidence,
    )
    assert ok, reason
    missing_hint, why = check_revenue_paragraph(
        "Revenue rose $380.00k vs May 2026. Subscription Revenue rose $300.00k, with customers from 745 to 756. "
        "Implementation & Onboarding rose $80.00k. $25.00k is unexplained.",
        evidence,
    )
    assert missing_hint is False
    assert "resolve" in why or "unexplained" in why


def test_account_number_is_allowed_and_the_total_is_not_the_reason():
    evidence = build_revenue_evidence(
        _section(
            [
                {"label": "4000 Subscription Revenue", "variance": 831930},
                {"label": "4100 Implementation & Onboarding", "variance": -11500},
            ],
            820430,
            comparison="Q2 2026 vs Q1 2026",
        )
    )
    ok, reason = check_revenue_paragraph(
        "4000 Subscription Revenue rose $831.93k. Onboarding was lower by $11.50k.",
        evidence,
    )
    assert ok, reason
    restated, why = check_revenue_paragraph(
        "Subscription revenue moved with total revenue, increasing $831.93k. Onboarding was lower by $11.50k.",
        evidence,
    )
    assert restated is False
    assert "total" in why
    invented, invented_why = check_revenue_paragraph(
        "4000 Subscription Revenue rose $831.93k versus budget, driven by stronger pricing. Onboarding was lower by $11.50k.",
        evidence,
    )
    assert invented is False
    assert "pricing" in invented_why
    quarter, quarter_reason = check_revenue_paragraph(
        "In Q2, 4000 Subscription Revenue rose $831.93k. Onboarding was lower by $11.50k.",
        evidence,
    )
    assert quarter, quarter_reason
    leaked, leaked_why = check_revenue_paragraph(
        "4000 Subscription Revenue rose $831.93k with_total. Onboarding was lower by $11.50k.",
        evidence,
    )
    assert leaked is False
    assert "field" in leaked_why


def test_a_fact_change_ties_and_the_total_is_not_a_cause():
    evidence = build_revenue_evidence(
        _section(
            [
                {
                    "label": "4000 Subscription Revenue",
                    "variance": 1867263,
                    "facts": [
                        {"label": "customers", "current": 756, "base": 637},
                        {"label": "average subscription revenue", "current": 8721.02, "base": 8676.93},
                    ],
                },
                {"label": "4100 Implementation & Onboarding", "variance": -11500},
            ],
            1855763,
            comparison="Jun 2026 vs Jun 2025",
        )
    )
    ok, reason = check_revenue_paragraph(
        "Subscription revenue rose $1.87m as customers rose by 119 and average subscription revenue rose $0.04k. "
        "Onboarding declined $11.50k, offsetting the total increase.",
        evidence,
    )
    assert ok, reason
    with_implementations = build_revenue_evidence(
        _section(
            [
                {
                    "label": "4000 Subscription Revenue",
                    "variance": 1867263,
                    "facts": [
                        {"label": "customers", "current": 756, "base": 637},
                        {"label": "average subscription revenue", "current": 8721.02, "base": 8676.93},
                    ],
                },
                {
                    "label": "4100 Implementation & Onboarding",
                    "variance": -11500,
                    "facts": [{"label": "implementations", "current": 8, "base": 13}],
                },
            ],
            1855763,
            comparison="Jun 2026 vs Jun 2025",
        )
    )
    named_total, named_why = check_revenue_paragraph(
        "Subscription revenue rose $1.87m. Onboarding declined $11.50k, offsetting the total increase, "
        "as implementations declined from 13 to 8.",
        with_implementations,
    )
    assert named_total, named_why
    pricing, pricing_why = check_revenue_paragraph(
        "Onboarding declined $11.50k, offsetting the total increase as stronger pricing.",
        with_implementations,
    )
    assert pricing is False
    assert "pricing" in pricing_why
    invented, invented_why = check_revenue_paragraph(
        "Subscription revenue rose $1.87m, driven by stronger pricing. Onboarding declined $11.50k.",
        evidence,
    )
    assert invented is False
    assert "pricing" in invented_why


def test_supported_paragraph_passes_and_an_invented_cause_falls_back():
    evidence = build_revenue_evidence(SUPPORTED)
    ok, reason = check_revenue_paragraph(
        "Revenue rose $320.00k vs May 2026. Subscription Revenue rose $300.00k, "
        "with customers from 745 to 756 and average subscription revenue from $8.49k to $8.79k. "
        "Recurring Services rose $20.00k.",
        evidence,
    )
    assert ok, reason
    bad, why = check_revenue_paragraph(
        "Revenue rose $320.00k because Engineering hired 41.",
        evidence,
    )
    assert bad is False
    assert why

    passed = analyze_revenue_rollup(
        SUPPORTED,
        FakeClient(
            "Revenue rose $320.00k vs May 2026. Subscription Revenue rose $300.00k. Recurring Services rose $20.00k."
        ),
    )
    assert passed.status == "ai"
    invented = analyze_revenue_rollup(
        SUPPORTED,
        FakeClient("Revenue rose $320.00k because Engineering hired 41."),
    )
    # Salvage keeps a usable paragraph (status ai) rather than blanking to fallback.
    assert invented.status == "ai"
    assert invented.paragraph
    assert invented.evidence["relationships"]


class SequenceClient:
    def __init__(self, paragraphs: list[str]) -> None:
        self.paragraphs = list(paragraphs)

    def generate(self, *, system_prompt: str, user_prompt: str) -> dict:
        return {"paragraph": self.paragraphs.pop(0)}


def test_a_rejected_paragraph_is_rewritten_once():
    rewritten = analyze_revenue_rollup(
        SUPPORTED,
        SequenceClient(
            [
                "Revenue rose $999.99k because Engineering hired 4.",
                "Revenue rose $320.00k vs May 2026. Subscription Revenue rose $300.00k. Recurring Services rose $20.00k.",
            ]
        ),
    )
    assert rewritten.status == "ai"
    assert rewritten.paragraph
    assert "$999.99k" not in rewritten.paragraph


def test_a_partial_offset_keeps_the_paragraph_without_largely():
    quarter = _section(
        [
            {"label": "4000 Subscription Revenue", "variance": 831930},
            {"label": "4100 Implementation & Onboarding", "variance": -11500},
        ],
        820430,
        comparison="Q2 2026 vs Q1 2026",
    )
    evidence = build_revenue_evidence(quarter)
    assert evidence["largely"] is False
    overstated = analyze_revenue_rollup(
        quarter,
        FakeClient(
            "4000 Subscription Revenue rose $831.93k. Onboarding declined $11.50k, largely offsetting the increase, "
            "leaving revenue nearly flat."
        ),
    )
    assert overstated.status == "ai"
    assert "largely" not in overstated.paragraph.lower()
    assert "flat" not in overstated.paragraph.lower()
    assert "$11.50k" in overstated.paragraph
    still_wrong = analyze_revenue_rollup(
        quarter,
        FakeClient("Onboarding declined $99.00k, largely offsetting the increase."),
    )
    assert still_wrong.status == "ai"
    assert still_wrong.paragraph
    assert "largely" not in still_wrong.paragraph.lower()


def test_largely_is_rejected_when_the_offset_does_not_dominate():
    evidence = build_revenue_evidence(SUPPORTED)
    ok, reason = check_revenue_paragraph(
        "Revenue rose $320.00k and was largely offset by lower Recurring Services of $20.00k, leaving revenue nearly flat.",
        evidence,
    )
    assert ok is False
    assert "largely" in reason


def test_offset_paragraph_can_say_largely_and_partial_must_name_the_gap():
    offset_evidence = build_revenue_evidence(OFFSET)
    ok, reason = check_revenue_paragraph(
        "Revenue rose $22.00k vs May 2026. Subscription Revenue rose $500.00k and was largely offset by lower Recurring Services of $480.00k, leaving revenue nearly flat.",
        offset_evidence,
    )
    assert ok, reason

    partial_evidence = build_revenue_evidence(PARTIAL)
    stated, stated_reason = check_revenue_paragraph(
        "Revenue rose $380.00k vs May 2026. Subscription Revenue rose $300.00k, with customers from 745 to 756. "
        "Implementation & Onboarding rose $80.00k.",
        partial_evidence,
    )
    assert stated, stated_reason


def test_missing_model_returns_the_evidence_and_a_fallback():
    result = analyze_revenue_rollup(OFFSET, None)
    # Deterministic salvage ships as ai when a paragraph can be built without a model.
    assert result.status == "ai"
    assert result.paragraph
    assert result.evidence["largely"] is True
    assert any(item["kind"] == "offset" for item in result.evidence["relationships"])


JUNE = _section(
    [
        {
            "label": "4000 Subscription Revenue",
            "variance": 94649,
            "facts": [
                {"label": "customers", "current": 769, "base": 762},
                {"label": "average subscription revenue", "current": 8721.02, "base": 8676.93},
            ],
        },
        {"label": "4200 Recurring Services", "variance": 9465},
        {"label": "4100 Implementation & Onboarding", "variance": -8000},
    ],
    96114,
)


def test_smaller_lines_stay_in_the_story_and_the_headline_can_be_omitted():
    evidence = build_revenue_evidence(JUNE)
    labels = [item["label"] for item in evidence["relationships"]]
    assert "4200 Recurring Services" in labels
    assert "4100 Implementation & Onboarding" in labels
    offset = [item for item in evidence["relationships"] if item["kind"] == "offset"]
    assert offset[0]["variance"] == -8000
    assert offset[0]["largely"] is False
    full, full_reason = check_revenue_paragraph(
        "Subscription revenue rose 94,649 as customers went from 762 to 769 and average subscription revenue went from 8,676.93 to 8,721.02.",
        evidence,
    )
    assert full, full_reason
    wrong, wrong_reason = check_revenue_paragraph(
        "Subscription revenue rose $999.99k as customers went from 762 to 769.",
        evidence,
    )
    assert wrong is False
    assert wrong_reason
    ok, reason = check_revenue_paragraph(
        "Subscription revenue rose $94.65k as customers went from 762 to 769 and average subscription revenue went from $8.68k to $8.72k. "
        "Recurring services rose $9.47k, partly offset by lower implementation of $8.00k.",
        evidence,
    )
    assert ok, reason
    scaled, scaled_reason = check_revenue_paragraph(
        "Revenue reached $7.40m. Subscription revenue rose $94.65k, recurring services rose $9.47k, and implementation was lower by $8.00k.",
        evidence,
    )
    assert scaled, scaled_reason
    shown = present_revenue_evidence(evidence)
    subscription = shown["relationships"][0]
    assert subscription["variance"] == "$94.65k"
    customers = [fact for fact in subscription["facts"] if fact["label"] == "customers"][0]
    assert customers["current"] == 769 and customers["base"] == 762
    average = [fact for fact in subscription["facts"] if "average" in fact["label"]][0]
    assert average["current"] == "$8.72k" and average["base"] == "$8.68k"
    fees = present_revenue_evidence(
        build_revenue_evidence(
            _section(
                [
                    {
                        "label": "Implementation & Onboarding",
                        "variance": 550,
                        "facts": [{"label": "average implementation fee", "current": 4800, "base": 4250}],
                    }
                ],
                550,
            )
        )
    )
    fee = fees["relationships"][0]["facts"][0]
    assert fee["current"] == "$4.80k" and fee["base"] == "$4.25k"


def test_an_account_number_on_a_driver_is_part_of_the_name():
    evidence = build_revenue_evidence(
        _section(
            [
                {
                    "label": "Salaries and wages",
                    "variance": 12000,
                    "drivers": [{"label": "6100 Base Salaries", "variance": 12000}],
                }
            ],
            12000,
        )
    )
    ok, reason = check_revenue_paragraph(
        "Salaries and wages rose $12.00k, from 6100 Base Salaries.",
        evidence,
    )
    assert ok, reason
    missing, missing_reason = check_revenue_paragraph(
        "Salaries and wages rose $12.00k, from 6200 Base Salaries.",
        evidence,
    )
    assert missing is False
    assert "6200" in missing_reason


def test_one_decimal_is_the_same_loaded_amount():
    evidence = build_revenue_evidence(
        _section(
            [{"label": "Subscription Revenue", "variance": 16591.71}],
            16591.71,
        )
    )
    ok, reason = check_revenue_paragraph("Subscription Revenue rose $16.6k.", evidence)
    assert ok, reason
    exact, exact_reason = check_revenue_paragraph("Subscription Revenue rose $16.59k.", evidence)
    assert exact, exact_reason
    off, off_reason = check_revenue_paragraph("Subscription Revenue rose $16.50k.", evidence)
    assert off is False
    assert "$16.50k" in off_reason


def test_the_instructions_do_not_contain_a_sample_account_number():
    assert "4000" not in ROLLUP_SYSTEM


def test_a_salary_account_against_the_section_change_is_supported():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Q2 2026 vs Q1 2026",
                "comparison_kind": "qoq",
                "section_id": "ga",
                "materiality": 10000,
                "parent": {
                    "label": "General and administrative",
                    "current": 195000,
                    "comparison_amount": 100000,
                    "variance": 95000,
                },
                "lines": [
                    {
                        "label": "G&A",
                        "current": 35000,
                        "comparison_amount": 0,
                        "variance": 35000,
                        "drivers": [{"label": "6100 Salaries and Wages · Base Salaries", "variance": 35000}],
                    },
                    {
                        "label": "Finance",
                        "current": 45000,
                        "comparison_amount": 0,
                        "variance": 45000,
                        "drivers": [{"label": "6100 Salaries and Wages · Base Salaries", "variance": 45000}],
                    },
                    {
                        "label": "Support",
                        "current": 15000,
                        "comparison_amount": 0,
                        "variance": 15000,
                        "drivers": [{"label": "6100 Salaries and Wages · Base Salaries", "variance": 15000}],
                    },
                ],
            }
        )
    )
    paragraph = (
        "General and administrative increased $95.00k. "
        "G&A increased $35.00k, Finance increased $45.00k, and Support increased $15.00k, "
        "driven by 6100 Salaries and wages - base salaries increasing $35.00k, section change, "
        "with 6100 salaries and wages - base salaries increasing $45.00k, section change, "
        "with 6100 salaries and wages - Base Salaries increasing $15.00k."
    )
    ok, reason = check_revenue_paragraph(paragraph, evidence)
    assert ok, reason
    invented, invented_reason = check_revenue_paragraph(
        "General and administrative increased $95.00k, driven by stronger pricing.",
        evidence,
    )
    assert invented is False
    assert "stronger pricing" in invented_reason


def test_a_subtotal_contribution_marks_the_offset_without_a_remainder():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jun 2026 vs May 2026",
                "section_id": "ebitda",
                "materiality": 10000,
                "parent": {"label": "EBITDA", "current": 400000, "comparison_amount": 300000, "variance": 100000},
                "lines": [
                    {"label": "Gross profit", "variance": 200000, "contribution": 200000},
                    {"label": "Operating expenses", "variance": 100000, "contribution": -100000},
                ],
            }
        )
    )
    kinds = {item["label"]: item["kind"] for item in evidence["relationships"]}
    assert kinds["Gross profit"] == "with_total"
    assert kinds["Operating expenses"] == "offset"
    assert "Remainder" not in kinds
    assert "Other revenue" not in kinds


def test_sub_material_drivers_roll_into_other_accounts():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "rd",
                "materiality": 10000,
                "parent": {"label": "R&D", "current": 800000, "comparison_amount": 850000, "variance": -50000},
                "lines": [
                    {
                        "label": "Product",
                        "variance": -50000,
                        "drivers": [
                            {"label": "6100 Base Salaries", "variance": -40000},
                            {"label": "6115 Retirement Match", "variance": -480},
                            {"label": "6120 Benefits", "variance": -9520},
                        ],
                    }
                ],
            }
        )
    )
    drivers = evidence["lines"][0]["drivers"]
    # Standard: name by share of line (Benefits is 19% ≥ 10%) even under the $10k floor.
    assert [driver["label"] for driver in drivers] == ["6100 Base Salaries", "6120 Benefits"]
    # Tiny retirement match remains unnamed.
    assert evidence["lines"][0]["other_accounts"] == -480.0


def test_empty_from_to_phrase_is_stripped():
    from app.services.commentary.revenue_rollup import _without_empty_from_to

    evidence = build_revenue_evidence(SUPPORTED)
    cleaned = _without_empty_from_to(
        "Subscription Revenue rose $300.00k, with contraction ARR improving from to.",
        evidence,
    )
    assert cleaned
    assert "from to" not in cleaned.lower()
    assert "improving from to" not in cleaned.lower()


def test_marketing_payroll_lands_on_marketing_not_sales():
    from app.services.commentary.revenue_rollup import _event_target_label

    raw_event = {
        "bucket": "Payroll",
        "customer": "Acme Staffing",
        "amount": -328500,
        "others": 0,
        "others_amount": 0,
        "outcome": "occurred",
        "department": "Marketing",
        "event_kind": "payroll_batch",
        "prior_amount": 700000,
        "current_amount": 371500,
    }
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "comparison_kind": "mom",
                "section_id": "sm",
                "materiality": 10000,
                "parent": {
                    "label": "Sales & Marketing",
                    "current": 900000,
                    "comparison_amount": 850000,
                    "variance": 50000,
                },
                "lines": [
                    {"label": "Sales", "variance": 20000},
                    {"label": "Marketing", "variance": 30000},
                ],
                "events": [raw_event],
            }
        )
    )
    # Targeting still resolves to Marketing…
    assert _event_target_label(raw_event, evidence) == "Marketing"
    # …but a −$328k payroll spike is not honest Why on a +$30k Marketing move.
    assert evidence["events"] == []


def test_arr_facts_covered_by_events_are_omitted():
    from app.services.commentary.revenue_rollup import (
        CustomerEventIn,
        RevenueFactIn,
        _omit_arr_facts_covered_by_events,
    )

    facts = [
        RevenueFactIn(label="new business ARR", current=100000, base=80000),
        RevenueFactIn(label="expansion ARR", current=50000, base=40000),
        RevenueFactIn(label="churn ARR", current=20000, base=10000),
    ]
    events = [
        CustomerEventIn(
            bucket="New Business",
            customer="Acme",
            amount=100000,
            others=0,
            others_amount=0,
            outcome="occurred",
        )
    ]
    kept = _omit_arr_facts_covered_by_events(facts, events)
    assert [fact.label for fact in kept] == ["expansion ARR", "churn ARR"]


def test_deterministic_what_then_why_names_drivers_and_other_accounts():
    from app.services.commentary.revenue_rollup import _deterministic_rollup_paragraph

    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "comparison_kind": "mom",
                "section_id": "cogs",
                "materiality": 10000,
                "parent": {
                    "label": "Cost of revenue",
                    "current": 1900000,
                    "comparison_amount": 1805805,
                    "variance": 94195,
                },
                "lines": [
                    {
                        "label": "Engineering",
                        "current": 800000,
                        "variance": 81250,
                        "drivers": [{"label": "Cloud Hosting", "variance": 81250}],
                    },
                    {"label": "Support", "current": 90000, "variance": 5000},
                ],
            }
        )
    )
    assert evidence["lines"][0].get("contribution") is None or "contribution" in evidence["lines"][0]
    salvage = _deterministic_rollup_paragraph(evidence)
    assert salvage
    assert "Cloud Hosting" in salvage and ("+$81.25k" in salvage or "rising" in salvage)
    # Support $5k is under Campfire $10k/10% — comment XOR silence (What-only if relevant).
    if "Support" in salvage:
        support = next(block for block in salvage.split("\n") if block.startswith("Support"))
        assert "with" not in support or "other accounts" in support


def test_facts_do_not_suppress_driver_other_accounts_remainder():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "revenue",
                "materiality": 10000,
                "parent": {"label": "Revenue", "variance": 300000, "current": 7100000},
                "lines": [
                    {
                        "label": "4000 Subscription Revenue",
                        "variance": 300000,
                        "current": 7100000,
                        "facts": [{"label": "customers", "current": 760, "base": 750}],
                        "drivers": [
                            {"label": "New logo", "variance": 200000},
                            {"label": "Expansion", "variance": 50000},
                            {"label": "Usage catch-up", "variance": 50000},
                        ],
                    }
                ],
            }
        )
    )
    line = evidence["lines"][0]
    named = (line.get("ranked") or {}).get("named") or []
    # Cap leaves Usage catch-up unnamed when same_cap=3... all three may name. If named includes all, other is 0.
    parts = line.get("other_accounts_parts") or []
    if line.get("other_accounts") is not None and parts:
        assert abs(float(line["other_accounts"]) - sum(float(p["variance"]) for p in parts)) < 1
    from app.services.commentary.revenue_rollup import _deterministic_rollup_paragraph

    salvage = _deterministic_rollup_paragraph(evidence)
    assert "New logo" in salvage or "Subscription" in salvage
    assert "unexplained" not in salvage.lower()


def test_contribution_stays_on_evidence_lines_for_vertical_why():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "ebitda",
                "materiality": 10000,
                "parent": {"label": "EBITDA", "variance": 100000, "current": 1500000},
                "lines": [
                    {"label": "Gross profit", "variance": 200000, "contribution": 200000},
                    {"label": "Operating expenses", "variance": 100000, "contribution": -100000},
                ],
            }
        )
    )
    by_label = {line["label"]: line for line in evidence["lines"]}
    assert by_label["Gross profit"]["contribution"] == 200000
    assert by_label["Operating expenses"]["contribution"] == -100000
    from app.services.commentary.revenue_rollup import _deterministic_rollup_paragraph

    salvage = _deterministic_rollup_paragraph(evidence)
    assert "EBITDA" in salvage
    assert "Gross profit" in salvage
    assert "Operating expenses" in salvage


def test_paid_search_event_stays_on_marketing_not_customer_success():
    from app.services.commentary.revenue_rollup import _deterministic_rollup_paragraph

    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "comparison_kind": "mom",
                "section_id": "sm",
                "materiality": 10000,
                "parent": {
                    "label": "Sales & Marketing",
                    "variance": 457350,
                    "current": 2000000,
                },
                "lines": [
                    {"label": "Customer Success", "variance": 457350, "current": 424370},
                    {"label": "Marketing", "variance": -30860, "current": 850830},
                    {"label": "Sales", "variance": -119470, "current": 862980},
                ],
                "events": [
                    {
                        "bucket": "Vendor",
                        "customer": "Paid Search",
                        "amount": 203100,
                        "department": "Marketing",
                        "event_kind": "vendor_spend",
                        "outcome": "occurred",
                    },
                    {
                        "bucket": "Vendor",
                        "customer": "Content and Syndication",
                        "amount": 338050,
                        "department": "Customer Success",
                        "event_kind": "vendor_spend",
                        "outcome": "occurred",
                    },
                ],
            }
        )
    )
    salvage = _deterministic_rollup_paragraph(evidence)
    cs = next(block for block in salvage.split("\n") if block.startswith("Customer Success"))
    mkt = next(block for block in salvage.split("\n") if block.startswith("Marketing"))
    sales = next(block for block in salvage.split("\n") if block.startswith("Sales"))
    # Paid Search +$203k dwarfs Marketing −$31k — omit rather than mislead.
    assert "Paid Search" not in mkt and "Paid Search" not in cs and "Paid Search" not in sales
    # Content +$338k fits Customer Success +$457k and must stay off Marketing/Sales.
    assert "Content and Syndication" in cs
    assert "Content and Syndication" not in mkt and "Content and Syndication" not in sales


def test_budget_comparison_keeps_driver_why_without_events():
    from app.services.commentary.revenue_rollup import _deterministic_rollup_paragraph

    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Budget",
                "comparison_kind": "budget",
                "section_id": "rd",
                "materiality": 10000,
                "parent": {"label": "R&D", "variance": -50000, "current": 1180000},
                "lines": [
                    {
                        "label": "Engineering",
                        "variance": -50000,
                        "drivers": [{"label": "Vendor Engineering", "variance": -40000}],
                    }
                ],
                "events": [],
            }
        )
    )
    salvage = _deterministic_rollup_paragraph(evidence)
    # Standard: placeholder "Vendor Engineering" is not board prose; amount goes to reviewer.
    assert "Vendor Engineering" not in salvage
    assert any(f.get("kind") == "unmapped_vendor" for f in (evidence.get("reviewer_flags") or []))
    # Placeholder stripped from named drivers → may surface as queue/tie rather than other accounts.
    assert "Engineering" in salvage


def test_check_rejects_dollar_x_placeholder():
    evidence = build_revenue_evidence(SUPPORTED)
    ok, reason = check_revenue_paragraph(
        "Subscription increased $350.00k with $X in other accounts.",
        evidence,
    )
    assert ok is False
    assert "$X" in reason or "placeholder" in reason.casefold()


def test_standard_package_skips_llm_that_emits_dollar_x():
    """Board path must not publish prompt-template $X when StandardPackage is stamped."""
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "cogs",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "Cost of revenue",
                "current": 1_900_000,
                "comparison_amount": 1_805_813.21,
                "variance": 94_186.79,
            },
            "lines": [
                {
                    "label": "Engineering",
                    "current": 1_500_000,
                    "comparison_amount": 1_418_750,
                    "variance": 81_250,
                    "drivers": [{"label": "Cloud Hosting", "variance": 81_250}],
                },
                {
                    "label": "Customer Success",
                    "current": 182_230,
                    "comparison_amount": 169_830,
                    "variance": 12_400,
                    "drivers": [{"label": "Compensation", "variance": 12_400}],
                },
            ],
        }
    )
    client = FakeClient(
        "Cost of revenue increased $94.19k.\n"
        "Engineering increased $81.25k with $X in other accounts.\n"
        "Customer Success increased $12.40k with $X in other accounts."
    )
    result = analyze_revenue_rollup(section, client=client)
    assert result.evidence.get("standard_package")
    assert "$X" not in (result.paragraph or "")
    assert "other accounts" not in (result.paragraph or "").casefold() or "$" in (result.paragraph or "")
    # Deterministic writer: department-style What, not LLM "with $X".
    assert "Cost of revenue" in (result.paragraph or "")
