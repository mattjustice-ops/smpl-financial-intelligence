"""Commentary standard cases 1–14 (Passes-when), plus shared/driver/BS helpers.

Tests check conditions, not exact prose. Fixtures freeze July MoM appendix shapes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    analyze_revenue_rollup,
    build_revenue_evidence,
)
from app.services.commentary.standard_events import (
    detect_bs_pl_pairs,
    detect_matching_amount_pairs,
    detect_multiline_counterparty,
    volume_rate_timing_split,
)
from app.services.commentary.standard_package import (
    DRIVER_SHARE_OF_LINE,
    is_placeholder_counterparty,
    line_is_relevant,
)
from app.services.commentary.standard_records import (
    Driver,
    Event,
    LineChange,
    Link,
    OwnerQuestion,
    StandardPackage,
)
from app.services.commentary.standard_writer import finalize_standard_prose, others_phrase, write_standard_paragraph
from app.services.commentary.why_rank import rank_why

FIXTURES = Path(__file__).parent / "fixtures" / "commentary"


def _load_section(name: str) -> RevenueSectionIn:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return RevenueSectionIn.model_validate(payload)


def _paragraph(section: RevenueSectionIn) -> tuple[str, dict]:
    evidence = build_revenue_evidence(section)
    result = analyze_revenue_rollup(section, client=None)
    return result.paragraph or "", evidence


def test_standard_records_round_trip():
    package = StandardPackage(
        line_changes=[LineChange(id="lc1", account="Engineering", amount=81250, relevant=True)],
        drivers=[Driver(id="d1", name="Cloud Hosting", amount=81250)],
        events=[Event(id="e1", description="outage", discovery="tag", status="confirmed")],
        links=[Link(id="l1", line_change_id="lc1", driver_id="d1", amount=81250, share=1.0)],
        owner_questions=[OwnerQuestion(id="q1", line_change_id="lc1", question="Why hosting?", status="open")],
    )
    dumped = package.model_dump_jsonable()
    assert dumped["line_changes"][0]["account"] == "Engineering"
    assert dumped["owner_questions"][0]["status"] == "open"


def test_july_appendix_fixture_exists():
    text = (FIXTURES / "july_mom_appendix_before.txt").read_text(encoding="utf-8")
    assert "Vendor Engineering up $711.22k" in text
    assert "Product decreased $194.77" in text


# --- Case 1: relevance cut ---
def test_case_01_immaterial_lines_cut():
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    assert "Product" not in paragraph
    assert "Support" not in paragraph
    product = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Product")
    support = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Support")
    assert product["relevant"] is False
    assert support["relevant"] is False
    assert line_is_relevant(-194.77, parent_variance=94190) is False
    assert line_is_relevant(731.56, parent_variance=94190) is False


# --- Case 2: detail ties / no dwarf grain ---
def test_case_02_dwarf_vendor_not_named_and_drivers_foot():
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    assert "711" not in paragraph
    assert "Vendor Engineering" not in paragraph
    eng = next(line for line in evidence["lines"] if line["label"] == "Engineering")
    named = (eng.get("ranked") or {}).get("named") or eng.get("drivers") or []
    named_sum = sum(float(d["variance"]) for d in named)
    rem = eng.get("other_accounts")
    if rem is None:
        rem = float(eng["variance"]) - named_sum
    assert abs(named_sum + (rem or 0.0) - float(eng["variance"])) < 1.0


# --- Case 3: no placeholder names ---
def test_case_03_placeholder_vendor_stripped_and_flagged():
    assert is_placeholder_counterparty("Vendor Engineering") is True
    assert is_placeholder_counterparty("Engineering", bucket="Vendor") is True
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    assert "Vendor Engineering" not in paragraph
    flags = evidence.get("reviewer_flags") or []
    assert any(f.get("kind") == "unmapped_vendor" for f in flags)


# --- Case 4: formatting / grammar ---
def test_case_04_currency_and_singular_others():
    raw = "contraction ARR 574071 to 236121; and 1 others at $32.43k"
    cleaned = finalize_standard_prose(raw)
    assert re.search(r"\$", cleaned)
    assert "1 others" not in cleaned
    assert "574071" not in cleaned or "$" in cleaned
    assert others_phrase(1, 32430).startswith("and 1 other")


# --- Case 5: change vs balance wording ---
def test_case_05_others_worded_as_change_not_at():
    phrase = others_phrase(16, 1_320_000, as_change=True)
    assert "adding" in phrase
    assert " at $" not in phrase
    paragraph, _evidence = _paragraph(_load_section("july_revenue_section.json"))
    # Revenue ARR others should not use bare "at $".
    assert not re.search(r"others at \$", paragraph, flags=re.IGNORECASE)


# --- Case 6: anomaly negative prior ---
def test_case_06_negative_prior_blocked_from_prose():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "parent": {"label": "Sales and marketing", "current": 2_000_000, "comparison_amount": 1_900_000, "variance": 100_000},
            "lines": [
                {
                    "label": "Customer Success",
                    "current": 424370,
                    "comparison_amount": -32980,
                    "variance": 457350,
                    "drivers": [{"label": "Compensation", "variance": 457350}],
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    assert "Customer Success" not in paragraph
    flags = evidence.get("reviewer_flags") or []
    assert any(f.get("kind") == "negative_prior" for f in flags)
    lc = evidence["standard_package"]["line_changes"][0]
    assert lc["blocked"] is True


# --- Case 7: absolute tie blocks line ---
def test_case_07_payroll_gl_disagreement_blocks_line():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "rd",
            "parent": {"label": "Research and development", "current": 1_410_000, "comparison_amount": 1_632_650, "variance": -222650},
            "lines": [
                {
                    "label": "Engineering",
                    "current": 1_180_000,
                    "comparison_amount": 1_353_730,
                    "variance": -173730,
                    "drivers": [{"label": "Compensation", "variance": -275900}],
                }
            ],
            "events": [
                {
                    "bucket": "Payroll",
                    "customer": "Engineering",
                    "amount": -123030,
                    "department": "Engineering",
                    "event_kind": "payroll_batch",
                }
            ],
            "feed_gaps": [
                {
                    "source": "payroll|Engineering",
                    "amount": -153000,
                    "reason": "Engineering GL compensation -$276K against payroll -$123K: $153K unresolved.",
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    # Blocked line: no Engineering board sentence (parent lede may still mention children if relevant — blocked clears relevant).
    assert "Compensation falling $275" not in paragraph
    assert "Payroll Engineering" not in paragraph
    flags = evidence.get("reviewer_flags") or []
    assert any(f.get("kind") == "absolute_tie" for f in flags)
    eng = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Engineering")
    assert eng["blocked"] is True


# --- Case 8: ARR context + run-rate gap question ---
def test_case_08_arr_does_not_reduce_remainder_and_asks_runrate_gap():
    paragraph, evidence = _paragraph(_load_section("july_revenue_section.json"))
    sub = next(line for line in evidence["lines"] if "Subscription" in line["label"])
    # ARR events must not be subtracted into other_accounts as variance_dollars.
    for drv in (sub.get("ranked") or {}).get("named") or []:
        assert "arr" not in str(drv.get("label") or "").casefold() or drv.get("measure") == "arr_movement"
    questions = evidence.get("owner_questions") or []
    assert any(str(q.get("id") or "").startswith("oq_arr_") for q in questions)
    assert "run-rate" in paragraph.casefold() or any("run-rate" in str(q.get("question") or "").casefold() for q in questions)
    # Net new ARR ≈ 757870+1320000+128880+405100-91990 = ~2.52M → /12 ≈ 210k; vs 463k gap.
    assert "[" in paragraph  # owner question bracketed


# --- Case 9: shared driver said once ---
def test_case_09_shared_compensation_said_once():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "opex",
            "parent": {"label": "Operating expenses", "current": 5_000_000, "comparison_amount": 5_642_000, "variance": -642000},
            "lines": [
                {"label": "Engineering", "current": 1_000_000, "comparison_amount": 1_276_000, "variance": -276000, "drivers": [{"label": "Compensation", "variance": -276000}]},
                {"label": "Sales", "current": 800_000, "comparison_amount": 938_000, "variance": -138000, "drivers": [{"label": "Compensation", "variance": -138000}]},
                {"label": "Marketing", "current": 700_000, "comparison_amount": 738_000, "variance": -38000, "drivers": [{"label": "Compensation", "variance": -38000}]},
                {"label": "Product", "current": 500_000, "comparison_amount": 560_000, "variance": -60000, "drivers": [{"label": "Compensation", "variance": -60000}]},
                {"label": "Customer Success", "current": 400_000, "comparison_amount": 450_000, "variance": -50000, "drivers": [{"label": "Compensation", "variance": -50000}]},
                {"label": "Finance", "current": 300_000, "comparison_amount": 340_000, "variance": -40000, "drivers": [{"label": "Compensation", "variance": -40000}]},
                {"label": "Support", "current": 200_000, "comparison_amount": 240_000, "variance": -40000, "drivers": [{"label": "Compensation", "variance": -40000}]},
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    shared = (evidence.get("standard_package") or {}).get("settings", {}).get("shared_drivers") or {}
    assert "compensation" in shared
    assert paragraph.casefold().count("compensation fell") + paragraph.casefold().count("compensation rose") <= 2
    # Said once at top with department count.
    assert re.search(r"compensation\s+(fell|rose).{0,40}7 departments", paragraph, flags=re.IGNORECASE)


# --- Case 10: volume × rate ---
def test_case_10_volume_rate_sentence():
    paragraph, _evidence = _paragraph(_load_section("july_revenue_section.json"))
    assert re.search(r"12\s+implementations", paragraph, flags=re.IGNORECASE)
    assert re.search(r"average fee|higher average", paragraph, flags=re.IGNORECASE)
    split = volume_rate_timing_split(actual_volume=12, plan_volume=12, actual_rate=3500, plan_rate=3250)
    assert abs(split["total"] - 3000) < 1


# --- Case 11: recurrence tag or question ---
def test_case_11_recurrence_question_when_unknown():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "ga",
            "parent": {"label": "G&A", "current": 900_000, "comparison_amount": 938_000, "variance": -38000},
            "lines": [
                {
                    "label": "Legal",
                    "current": 20000,
                    "comparison_amount": 58000,
                    "variance": -38000,
                    "drivers": [{"label": "Legal fees", "variance": -38000}],
                }
            ],
            "events": [
                {
                    "bucket": "Vendor",
                    "customer": "Brennan Cole LLP",
                    "amount": -38000,
                    "department": "Legal",
                    "event_kind": "vendor_spend",
                }
            ],
        }
    )
    _paragraph_text, evidence = _paragraph(section)
    questions = evidence.get("owner_questions") or []
    assert any(
        "one-time" in str(q.get("question") or "").casefold() or "run-rate" in str(q.get("question") or "").casefold()
        for q in questions
    )


# --- Case 12: owner question when only Where ---
def test_case_12_owner_question_for_where_only_line():
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    questions = evidence.get("owner_questions") or []
    eng_qs = [q for q in questions if "Engineering" in str(q.get("question") or "") or "lc_cogs_engineering" in str(q.get("line_change_id") or "")]
    assert eng_qs
    assert "[" in paragraph  # question surfaces in prose for Engineering


# --- Case 13: top-down section prose ---
def test_case_13_section_opens_with_largest_drivers():
    paragraph, _evidence = _paragraph(_load_section("july_cogs_section.json"))
    lines = [ln.strip() for ln in paragraph.splitlines() if ln.strip()]
    assert lines, "expected section prose"
    first = lines[0].casefold()
    assert "cost of revenue" in first
    assert "engineering" in first
    # Detail follows; Product/Support cut.
    assert all("product" not in ln.casefold() for ln in lines)


# --- Case 14: no invented cause ---
def test_case_14_what_plus_question_when_no_evidence():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "parent": {"label": "Revenue", "current": 7860000, "comparison_amount": 7348100, "variance": 511900},
            "lines": [
                {
                    "label": "4200 Recurring Services",
                    "current": 710900,
                    "comparison_amount": 664640,
                    "variance": 46260,
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    assert "Recurring Services" in paragraph or "4200" in paragraph
    # No invented vendor/customer cause.
    assert "because" not in paragraph.casefold()
    assert "driven by" not in paragraph.casefold()
    questions = evidence.get("owner_questions") or []
    assert any("What drove" in str(q.get("question") or "") for q in questions)
    assert "[" in paragraph


# --- Share naming (supports case 15 pattern used by ranker) ---
def test_driver_named_by_share_not_dollar_floor():
    ranked = rank_why(8000, [{"label": "Niche Vendor", "variance": 6000}], materiality=10_000, share_setting=DRIVER_SHARE_OF_LINE)
    assert any(d["label"] == "Niche Vendor" for d in ranked.named)


# --- Event / BS layers ---
def test_matching_amount_and_multiline_event_detectors():
    events = detect_matching_amount_pairs(
        [
            {"account": "Prepaid", "amount": 50000, "entry_id": "a1"},
            {"account": "Expense", "amount": -50000, "entry_id": "a2"},
        ],
        period="2026-07",
    )
    assert len(events) == 1
    assert events[0].discovery == "matching_amount"
    multi = detect_multiline_counterparty(
        [
            {"counterparty": "AWS", "account": "Cloud Hosting", "amount": 40000, "line_change_id": "lc1"},
            {"counterparty": "AWS", "account": "R&D Hosting", "amount": 20000, "line_change_id": "lc2"},
        ]
    )
    assert len(multi) == 1
    evt, links = multi[0]
    assert len(links) == 2
    assert evt.counterparty == "AWS"


def test_bs_pl_pair_and_campfire_floor_helper():
    links, flags, questions = detect_bs_pl_pairs(
        [{"id": "lc_rev", "label": "Deferred revenue release", "amount": 10000, "bs_pair": "Deferred Revenue"}],
        [{"label": "Deferred Revenue", "amount": -10000}],
    )
    assert links and not flags
    _links2, flags2, questions2 = detect_bs_pl_pairs(
        [{"id": "lc_rev", "label": "Deferred revenue release", "amount": 10000, "bs_pair": "Deferred Revenue"}],
        [{"label": "Cash", "amount": 5000}],
    )
    assert flags2 and questions2


def test_evidence_coverage_includes_standard_metrics():
    _text, evidence = _paragraph(_load_section("july_cogs_section.json"))
    coverage = evidence.get("coverage") or {}
    assert "story_coverage" in coverage
    assert "open_questions" in coverage
    assert "blocked_tie_count" in coverage
    assert evidence.get("standard_package")
    assert _text
