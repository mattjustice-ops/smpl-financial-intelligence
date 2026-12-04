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
    TXN_CREDIT,
    TXN_DOWN,
    TXN_GONE,
    TXN_NEW,
    TXN_OTHER,
    TXN_UP,
    classify_txn_move,
    detect_bs_pl_pairs,
    detect_matching_amount_pairs,
    detect_multiline_counterparty,
    txn_comparison,
    txn_comparison_bit,
    volume_rate_timing_split,
)
from app.services.commentary.standard_package import (
    DRIVER_SHARE_OF_LINE,
    UNCODED_COUNTERPARTY,
    assign_events_to_lines,
    is_placeholder_counterparty,
    line_change_id_for,
    line_is_relevant,
    normalize_counterparty,
    score_event_for_line,
)
from app.services.commentary.standard_records import Event
from app.services.commentary.why_rank import trips_materiality
from app.services.commentary.standard_records import (
    Driver,
    Event,
    LineChange,
    Link,
    OwnerQuestion,
    StandardPackage,
)
from app.services.commentary.standard_writer import (
    board_line_label,
    ending_balance_bit,
    finalize_standard_prose,
    others_phrase,
    write_standard_paragraph,
)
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
    # Immaterial children are not their own detail sentences, but parent names every department.
    detail = [ln for ln in paragraph.splitlines() if ln.strip()][1:]
    assert all(not ln.strip().startswith("Product ") for ln in detail)
    assert all(not ln.strip().startswith("Support ") for ln in detail)
    first = paragraph.splitlines()[0]
    assert "Product" in first and "Support" in first
    assert "other accounts" not in first.casefold()
    product = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Product")
    support = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Support")
    assert product["relevant"] is False
    assert support["relevant"] is False
    assert line_is_relevant(-194.77, comparison_amount=71_000) is False
    assert line_is_relevant(731.56, comparison_amount=147_000) is False
    # Campfire XOR: $10k or 10% of prior — not 1% of parent.
    assert line_is_relevant(5_000, comparison_amount=40_000) is True
    assert line_is_relevant(5_000, comparison_amount=200_000) is False
    assert line_is_relevant(12_000, comparison_amount=200_000) is True
    assert trips_materiality(12_000, base=200_000) is True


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
    # Never publish dept-as-vendor; m1-g4 maps those to uncoded (or drops dwarf grain).
    assert "Vendor Engineering" not in paragraph
    flags = evidence.get("reviewer_flags") or []
    assert any(f.get("kind") == "unmapped_vendor" for f in flags)


def test_flux_event_attaches_to_one_account_line_not_every_dept_gl():
    """Metro-style bug: dept 'G&A' must not land on every label containing G&A."""
    rent = {
        "label": "6510 Rent and Facilities",
        "department": "G&A",
        "account_number": "6510",
        "variance": -20_720,
    }
    other = {
        "label": "6530 Other G&A",
        "department": "G&A",
        "account_number": "6530",
        "variance": 2_400,
    }
    evt = Event(
        id="evt_metro",
        counterparty="Metro Facility Services",
        department="G&A",
        account_label="6510 Rent and Facilities",
        account_number="6510",
        amount=-14_440,
        bucket="Vendor",
        event_kind="vendor_spend",
    )
    assert score_event_for_line(evt, rent) > score_event_for_line(evt, other)
    assigned = assign_events_to_lines(
        [evt],
        [
            (line_change_id_for("ga", rent["label"], rent["department"]), rent),
            (line_change_id_for("ga", other["label"], other["department"]), other),
        ],
    )
    rent_id = line_change_id_for("ga", rent["label"], rent["department"])
    other_id = line_change_id_for("ga", other["label"], other["department"])
    assert [e.counterparty for e in assigned[rent_id]] == ["Metro Facility Services"]
    assert assigned[other_id] == []


def test_metro_gone_only_on_rent_not_other_ga_prose():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "ga",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "General and administrative",
                "current": 903_480,
                "comparison_amount": 999_220,
                "variance": -95_740,
            },
            "lines": [
                {
                    "label": "6510 Rent and Facilities",
                    "department": "G&A",
                    "account_number": "6510",
                    "current": 82_870,
                    "comparison_amount": 103_590,
                    "variance": -20_720,
                    "drivers": [{"label": "6510 Rent and Facilities", "variance": -20_720}],
                },
                {
                    "label": "6530 Other G&A",
                    "department": "G&A",
                    "account_number": "6530",
                    "current": 5_130,
                    "comparison_amount": 2_730,
                    "variance": 2_400,
                    "drivers": [{"label": "6530 Other G&A", "variance": 2_400}],
                },
            ],
            "events": [
                {
                    "bucket": "Vendor",
                    "customer": "Metro Facility Services",
                    "amount": -14_440,
                    "department": "G&A",
                    "account_number": "6510",
                    "account_label": "6510 Rent and Facilities",
                    "event_kind": "vendor_spend",
                    "prior_amount": 14_440,
                    "current_amount": 0,
                    "tx_count": 0,
                    "prior_tx_count": 1,
                }
            ],
        }
    )
    paragraph, _evidence = _paragraph(section)
    # account×dept publish: one G&A department sentence — not a per-GL dump.
    assert not any(ln.startswith("6510 Rent") for ln in paragraph.splitlines())
    assert not any(ln.startswith("6530 Other") for ln in paragraph.splitlines())
    ga_line = next(ln for ln in paragraph.splitlines() if ln.startswith("G&A "))
    assert "Metro Facility Services" in ga_line
    assert paragraph.casefold().count("metro facility services") == 1
    assert "Rent and Facilities" in ga_line
    # Finding nests under Rent, not under Other G&A.
    rent_i = ga_line.index("Rent and Facilities")
    metro_i = ga_line.index("Metro Facility Services")
    other_i = ga_line.index("Other G&A") if "Other G&A" in ga_line else len(ga_line)
    assert rent_i < metro_i
    assert "[" in ga_line[rent_i:metro_i + 40] or metro_i < other_i


def test_account_x_dept_line_ids_do_not_collide():
    a = line_change_id_for("sm", "6140 Stock-Based Compensation", "Sales")
    b = line_change_id_for("sm", "6140 Stock-Based Compensation", "Marketing")
    assert a != b


def test_m1_g4_normalize_counterparty_blanks_and_placeholders():
    assert normalize_counterparty("") == (UNCODED_COUNTERPARTY, True)
    assert normalize_counterparty("Unnamed vendor") == (UNCODED_COUNTERPARTY, True)
    assert normalize_counterparty("Engineering", bucket="Vendor") == (UNCODED_COUNTERPARTY, True)
    assert normalize_counterparty("CloudSpire Hosting", bucket="Vendor") == ("CloudSpire Hosting", False)


def test_m1_g4_uncoded_stated_in_prose_and_queued():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "ga",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "General and administrative",
                "current": 900_000,
                "comparison_amount": 880_000,
                "variance": 20_000,
            },
            "lines": [
                {
                    "label": "G&A",
                    "department": "G&A",
                    "current": 900_000,
                    "comparison_amount": 880_000,
                    "variance": 20_000,
                    "drivers": [{"label": "6510 Rent and Facilities", "variance": 20_000}],
                }
            ],
            "events": [
                {
                    "bucket": "Vendor",
                    "customer": "",
                    "amount": 14_440,
                    "department": "G&A",
                    "account_label": "6510 Rent and Facilities",
                    "event_kind": "vendor_spend",
                    "prior_amount": 14_440,
                    "current_amount": 0,
                    "tag": "facilities",
                    "tx_count": 0,
                    "prior_tx_count": 1,
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    low = paragraph.casefold()
    assert "uncoded" in low
    assert "vendor engineering" not in low
    assert "facilities" in low
    assert any(f.get("kind") == "unmapped_vendor" for f in (evidence.get("reviewer_flags") or []))


def test_m1_g4_txn_bit_includes_flux_tag():
    bit = txn_comparison_bit(
        {
            "counterparty": "CloudSpire Hosting",
            "kind": "new",
            "amount": 45_000,
            "tag": "hosting",
            "tx_count": 12,
            "prior_tx_count": 0,
        }
    )
    assert "CloudSpire Hosting new $45.00k" in bit
    assert "hosting" in bit
    assert "[" not in bit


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
            "parent": {"label": "Sales and marketing", "current": 2_000_000, "comparison_amount": 1_900_000, "variance": 100_000},
            "section_id": "sm",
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
    # Child explanation withheld; parent may still count it as held for review (case 34).
    assert "Compensation rising" not in paragraph
    assert "1386" not in paragraph  # no wild % on negative prior
    flags = evidence.get("reviewer_flags") or []
    assert any(f.get("kind") == "negative_prior" for f in flags)
    lc = evidence["standard_package"]["line_changes"][0]
    assert lc["blocked"] is True
    assert lc.get("held") is True
    assert lc.get("ready") is False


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


# --- Case 8: ARR context + run-rate gap → review queue (not prose) ---
def test_case_08_arr_does_not_reduce_remainder_and_asks_runrate_gap():
    paragraph, evidence = _paragraph(_load_section("july_revenue_section.json"))
    sub = next(line for line in evidence["lines"] if "Subscription" in line["label"])
    for drv in (sub.get("ranked") or {}).get("named") or []:
        assert "arr" not in str(drv.get("label") or "").casefold() or drv.get("measure") == "arr_movement"
    questions = evidence.get("owner_questions") or []
    assert any(str(q.get("id") or "").startswith("oq_arr_") for q in questions)
    assert any("run-rate" in str(q.get("question") or "").casefold() for q in questions)
    assert "?" not in paragraph
    # m1-g5 may nest named counterparties in finding brackets; questions stay off the board.
    from app.services.commentary.standard_checks import prose_has_forbidden_markers

    assert not prose_has_forbidden_markers(paragraph)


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
    # Said once; every department part appears with its amount (m1-g5 driven-by pattern).
    assert re.search(r"compensation\s+fell\s+\$642\.00k,\s*driven by", paragraph, flags=re.IGNORECASE)
    assert "Engineering" in paragraph and "Support" in paragraph


# --- Case 10: volume × rate (only on flagged lines) ---
def test_case_10_volume_rate_sentence():
    paragraph, evidence = _paragraph(_load_section("july_revenue_section.json"))
    # July I&O +$3k is under $10k and under 10% of prior → comment XOR silence.
    detail = [ln for ln in paragraph.splitlines() if ln.strip()][1:]
    assert all("Implementation" not in ln.split(":")[0] for ln in detail)
    io_line = next(lc for lc in evidence["standard_package"]["line_changes"] if "Implementation" in lc["account"])
    assert io_line["relevant"] is False
    # Helper still foots volume × rate when a flagged line needs it later.
    split = volume_rate_timing_split(actual_volume=12, plan_volume=12, actual_rate=3500, plan_rate=3250)
    assert abs(split["total"] - 3000) < 1


def test_case_10b_volume_rate_on_flagged_line():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "parent": {
                "label": "Revenue",
                "current": 50_000,
                "comparison_amount": 30_000,
                "variance": 20_000,
            },
            "lines": [
                {
                    "label": "Implementation & Onboarding Revenue",
                    "current": 50_000,
                    "comparison_amount": 30_000,
                    "variance": 20_000,
                    "facts": [
                        {"label": "implementations", "current": 12, "base": 12},
                        {"label": "average fee", "current": 4166.67, "base": 2500},
                    ],
                    "drivers": [],
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    assert evidence["standard_package"]["line_changes"][0]["relevant"] is True
    assert re.search(r"12\s+implementations", paragraph, flags=re.IGNORECASE)
    assert re.search(r"average fee|higher average", paragraph, flags=re.IGNORECASE)


# --- Case 11: recurrence unknown → review queue, not prose ---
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
    paragraph, evidence = _paragraph(section)
    queue = evidence.get("review_queue") or evidence.get("owner_questions") or []
    assert any(
        "one-time" in str(q.get("question") or q.get("message") or "").casefold()
        or "run-rate" in str(q.get("question") or q.get("message") or "").casefold()
        for q in queue
    )
    assert "?" not in paragraph


# --- Case 12: data checks / queue when only Where; board prose stays question-free ---
def test_case_12_owner_question_for_where_only_line():
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    questions = evidence.get("owner_questions") or []
    eng_qs = [
        q
        for q in questions
        if "Engineering" in str(q.get("question") or "") or "lc_cogs_engineering" in str(q.get("line_change_id") or "")
    ]
    assert eng_qs
    assert "?" not in paragraph
    assert "Cloud Hosting" in paragraph
    assert "driven by" in paragraph.casefold()


# --- Case 13: top-down section prose ---
def test_case_13_section_opens_with_largest_drivers():
    paragraph, _evidence = _paragraph(_load_section("july_cogs_section.json"))
    lines = [ln.strip() for ln in paragraph.splitlines() if ln.strip()]
    assert lines, "expected section prose"
    first = lines[0].casefold()
    assert "cost of revenue" in first
    assert "engineering" in first
    # Detail sentences skip Product/Support; parent names every department.
    assert all(not ln.casefold().startswith("product ") for ln in lines[1:])
    assert "other accounts" not in first
    assert "product" in first and "support" in first


# --- Case 14: no invented cause; What only + review queue ---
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
    assert "because" not in paragraph.casefold()
    assert "driven by" not in paragraph.casefold()
    questions = evidence.get("owner_questions") or []
    assert questions
    assert "[" not in paragraph and "?" not in paragraph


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
    assert evidence.get("review_queue") is not None
    assert _text


# --- Cases 25–35 (standard v2) ---
def test_case_25_no_questions_or_placeholders_in_prose():
    from app.services.commentary.standard_checks import prose_has_forbidden_markers

    frozen = (FIXTURES / "july_after_cogs.txt").read_text(encoding="utf-8")
    assert prose_has_forbidden_markers(frozen)  # documents the #700 failure mode
    paragraph, _ = _paragraph(_load_section("july_cogs_section.json"))
    assert not prose_has_forbidden_markers(paragraph)
    assert "?" not in paragraph
    paragraph_r, _ = _paragraph(_load_section("july_revenue_section.json"))
    assert not prose_has_forbidden_markers(paragraph_r)


def test_case_26_checks_fit_account_kind():
    from app.services.commentary.standard_checks import (
        KIND_COMPENSATION,
        KIND_HOSTING,
        classify_account_kind,
        hosting_options_misapplied,
    )

    assert classify_account_kind("Customer Success", driver_label="Compensation") == KIND_COMPENSATION
    assert classify_account_kind("Engineering", driver_label="Cloud Hosting") == KIND_HOSTING
    paragraph, evidence = _paragraph(_load_section("july_cogs_section.json"))
    for q in evidence.get("owner_questions") or []:
        qtext = str(q.get("question") or "")
        if "Compensation" in qtext or "compensation" in qtext.casefold():
            assert not hosting_options_misapplied(qtext, kind=KIND_COMPENSATION)
    assert "usage growth" not in paragraph.casefold()


def test_case_27_lead_with_same_direction_driver():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "parent": {"label": "Sales and marketing", "current": 2_000_000, "comparison_amount": 1_800_000, "variance": 200000},
            "lines": [
                {
                    "label": "Customer Success",
                    "current": 304380,
                    "comparison_amount": 103420,
                    "variance": 200960,
                    "drivers": [
                        {"label": "Compensation", "variance": 374370},
                        {"label": "Software", "variance": -173410},
                    ],
                }
            ],
        }
    )
    paragraph, _ = _paragraph(section)
    # Same-direction driver leads after "driven by"; offsets follow "partly offset by".
    child = next(ln for ln in paragraph.splitlines() if ln.startswith("Customer Success increased"))
    assert "Compensation +" in child or "Compensation +$" in child.replace(" ", " ")
    assert "driven by" in child
    assert "partly offset by" in child
    assert child.index("driven by") < child.index("Compensation")
    assert child.index("Compensation") < child.index("Software")
    assert child.index("Compensation") < child.index("partly offset by")


def test_case_28_unexplained_noise_what_only_bad_debt_not_in_dept():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "ga",
            "parent": {"label": "G&A", "current": 900_000, "comparison_amount": 926150, "variance": -26150},
            "lines": [
                {
                    "label": "Finance",
                    "current": 224340,
                    "comparison_amount": 250490,
                    "variance": -26150,
                    "drivers": [
                        {"label": "Compensation", "variance": -42260},
                        {"label": "Bad Debt", "variance": 16110},
                    ],
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    # Amount stays in the sentence; a review note may still be queued.
    assert "Bad Debt" in paragraph
    assert "Finance" in paragraph
    assert "$16.11k" in paragraph
    queue = evidence.get("review_queue") or evidence.get("standard_package", {}).get("review_queue") or []
    assert any(
        "Bad Debt" in str(item.get("message") or item.get("question") or "")
        for item in queue
    )


def test_case_29_shared_led_by_same_direction_only():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "parent": {"label": "Sales and marketing", "current": 2_100_000, "comparison_amount": 1_850_000, "variance": 250000},
            "lines": [
                {"label": "Customer Success", "current": 500000, "comparison_amount": 74300, "variance": 425720, "drivers": [{"label": "Compensation", "variance": 425720}]},
                {"label": "Sales", "current": 800000, "comparison_amount": 937800, "variance": -137800, "drivers": [{"label": "Compensation", "variance": -137800}]},
                {"label": "Marketing", "current": 700000, "comparison_amount": 737920, "variance": -37920, "drivers": [{"label": "Compensation", "variance": -37920}]},
            ],
        }
    )
    paragraph, _ = _paragraph(section)
    # Every department part is named; driven by same-direction, then partly offset by.
    shared_line = next(ln for ln in paragraph.splitlines() if ln.lower().startswith("compensation rose"))
    assert "Customer Success" in shared_line
    assert "driven by" in shared_line
    assert "partly offset by" in shared_line
    assert "Sales" in shared_line and "Marketing" in shared_line
    # Same-direction leader comes before the offset clause.
    assert shared_line.index("driven by") < shared_line.index("Customer Success")
    assert shared_line.index("Customer Success") < shared_line.index("partly offset by")


def test_case_30_churn_not_adding_and_no_record_ids():
    from app.services.commentary.standard_checks import strip_record_id_suffix

    assert strip_record_id_suffix("Evergreen Solutions 603") == "Evergreen Solutions"
    paragraph, _ = _paragraph(_load_section("july_revenue_section.json"))
    assert "603" not in paragraph
    assert "245" not in paragraph
    assert not re.search(r"Churn included .* adding", paragraph, flags=re.IGNORECASE)


def test_case_31_other_accounts_is_sum_of_unnamed():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "sm",
                "materiality": 10000,
                "parent": {"label": "Sales", "variance": -119470, "current": 862980},
                "lines": [
                    {
                        "label": "Sales",
                        "variance": -119470,
                        "current": 862980,
                        "drivers": [
                            {"label": "Compensation", "variance": -137800},
                            {"label": "Software", "variance": 18300},
                            {"label": "Travel", "variance": 15},
                            {"label": "Supplies", "variance": 15},
                        ],
                    }
                ],
            }
        )
    )
    line = evidence["lines"][0]
    named = {(d.get("label") or "") for d in (line.get("ranked") or {}).get("named") or line.get("drivers") or []}
    parts = line.get("other_accounts_parts") or (line.get("ranked") or {}).get("unnamed") or []
    for part in parts:
        assert part["label"] not in named
    if parts:
        assert abs(float(line["other_accounts"]) - sum(float(p["variance"]) for p in parts)) < 1e-6


def test_case_32_parent_uses_child_records():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "parent": {"label": "Sales and marketing", "current": 2_000_000, "comparison_amount": 2_119_470, "variance": -119470},
            "lines": [
                {
                    "label": "Sales",
                    "current": 862980,
                    "comparison_amount": 982450,
                    "variance": -119470,
                    "drivers": [
                        {"label": "Compensation", "variance": -137800},
                        {"label": "Software", "variance": 18300},
                    ],
                }
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    # Parent names every department from the child records.
    assert "Sales and marketing" in paragraph
    assert "Sales −$119.47k" in paragraph or "Sales -$119.47k" in paragraph.replace("−", "-")
    child = evidence["lines"][0]
    ranked = child.get("ranked") or {}
    # Detail publishes only when named + other accounts foot; otherwise it is queued.
    child_line = next((ln for ln in paragraph.splitlines() if ln.startswith("Sales decreased") or ln.startswith("Sales increased")), "")
    assert child_line, "What always publishes even when Why does not foot"
    if ranked.get("tie_gap") is not None and abs(float(ranked["tie_gap"])) >= 0.005:
        # What-only: no Why drivers in the sentence; gap goes to the queue.
        assert "Compensation" not in child_line
        queue = evidence.get("review_queue") or evidence.get("standard_package", {}).get("review_queue") or []
        assert any("Sales" in str(item.get("message") or "") for item in queue)
    else:
        assert "Compensation" in child_line
        assert "Software" in child_line


def test_case_33_tie_check_names_gap():
    ranked = rank_why(
        100000,
        [
            {"label": "A", "variance": 60000, "id": "a"},
            {"label": "B", "variance": 30000, "id": "b"},
        ],
        materiality=10000,
        share_setting=0.1,
    )
    # If eligible parts don't cover the variance, tie_gap is set.
    # Here A+B=90k unnamed none → gap 10k if both named... both named, unnamed empty, sum=90, gap=10.
    assert ranked.tie_gap is not None
    assert abs(ranked.tie_gap - 10000) < 1


def test_case_34_held_line_stays_in_math():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "parent": {"label": "Sales and marketing", "current": 2_140_000, "comparison_amount": 1_832_980, "variance": 307020},
            "lines": [
                {
                    "label": "Customer Success",
                    "current": 424370,
                    "comparison_amount": -32980,
                    "variance": 457350,
                    "drivers": [{"label": "Compensation", "variance": 425720}],
                },
                {
                    "label": "Sales",
                    "current": 862980,
                    "comparison_amount": 982450,
                    "variance": -119470,
                    "drivers": [{"label": "Compensation", "variance": -137800}],
                },
                # Children must foot the parent; Marketing is the unnamed remainder.
                {
                    "label": "Marketing",
                    "current": 852650,
                    "comparison_amount": 883510,
                    "variance": -30860,
                    "drivers": [],
                },
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    cs = next(lc for lc in evidence["standard_package"]["line_changes"] if lc["account"] == "Customer Success")
    assert cs["held"] is True
    assert cs["ready"] is False
    # Parent names every department; hold note stays on the queue, not in the sentence.
    assert "customer success" in paragraph.casefold()
    assert "marketing" in paragraph.casefold()
    assert "held for review" not in paragraph.casefold()
    assert "1386" not in paragraph
    queue = evidence.get("review_queue") or evidence.get("standard_package", {}).get("review_queue") or []
    assert any("Customer Success" in str(item.get("message") or "") for item in queue)


def test_case_35_other_accounts_detects_mapping_error():
    """Deliberate incomplete child set: named + unnamed sum ≠ line → tie_gap."""
    ranked = rank_why(
        50000,
        [
            {"label": "Mapped Twice", "variance": 40000, "id": "x1"},
            # Missing sibling that should exist in the department — only one eligible part.
        ],
        materiality=10000,
        share_setting=0.1,
    )
    assert ranked.named
    assert ranked.tie_gap is not None
    assert abs(abs(ranked.tie_gap) - 10000) < 1


def test_board_line_label_disambiguates_same_gl_across_depts():
    assert board_line_label(
        {"account": "6140 Stock-Based Compensation", "department": "Sales"}
    ) == "6140 Stock-Based Compensation (Sales)"
    assert board_line_label(
        {"account": "6140 Stock-Based Compensation", "department": "Marketing"}
    ) == "6140 Stock-Based Compensation (Marketing)"
    # Department-only lines stay bare.
    assert board_line_label({"account": "Sales", "department": "Sales"}) == "Sales"


# --- m1-g3: transaction comparison labels foot by construction ---
def test_m1_g3_classify_txn_move_labels():
    assert classify_txn_move(prior_amount=0, current_amount=25_000) == TXN_NEW
    assert classify_txn_move(prior_amount=18_000, current_amount=0) == TXN_GONE
    assert classify_txn_move(prior_amount=10_000, current_amount=22_000) == TXN_UP
    assert classify_txn_move(prior_amount=22_000, current_amount=10_000) == TXN_DOWN
    assert classify_txn_move(prior_amount=5_000, current_amount=1_000, event_kind="credit_reversal") == TXN_CREDIT
    assert classify_txn_move(prior_amount=None, current_amount=None, amount=-4_000) == TXN_DOWN


def test_m1_g3_txn_comparison_foots_with_other():
    rows = [
        {"counterparty": "CloudSpire Hosting", "prior_amount": 0, "current_amount": 45_000, "tx_count": 12},
        {"counterparty": "Meridian Advisory", "prior_amount": 30_000, "current_amount": 10_000, "prior_tx_count": 8, "tx_count": 3},
        {"counterparty": "Tiny Vendor A", "prior_amount": 1_000, "current_amount": 2_500},
        {"counterparty": "Tiny Vendor B", "prior_amount": 4_000, "current_amount": 1_000},
        {
            "counterparty": "Credit Co",
            "prior_amount": 0,
            "current_amount": 12_000,
            "event_kind": "credit_reversal",
            "amount": -12_000,
            "prior_amount": 12_000,
            "current_amount": 0,
        },
    ]
    # Fix credit row: gone-level with credit kind
    rows[4] = {
        "counterparty": "Credit Co",
        "prior_amount": 12_000,
        "current_amount": 0,
        "event_kind": "credit_reversal",
    }
    result = txn_comparison(rows, materiality=10_000)
    assert result["foots"] is True
    kinds = {f["kind"] for f in result["findings"]}
    assert TXN_NEW in kinds
    assert TXN_DOWN in kinds
    assert TXN_CREDIT in kinds
    assert TXN_OTHER in kinds
    claimed = sum(float(f["amount"]) for f in result["findings"])
    assert abs(claimed - result["covered"]) < 0.005
    other = next(f for f in result["findings"] if f["kind"] == TXN_OTHER)
    # Tiny A +1.5k + Tiny B -3k = -1.5k remainder
    assert abs(other["amount"] - (-1_500)) < 0.01


def test_m1_g3_txn_comparison_bit_includes_counts():
    bit = txn_comparison_bit(
        {
            "counterparty": "CloudSpire Hosting",
            "kind": TXN_NEW,
            "amount": 45_000,
            "tx_count": 12,
            "prior_tx_count": 0,
        }
    )
    assert "CloudSpire Hosting new $45.00k" in bit
    assert "0→12 txns" in bit


def test_m1_g3_package_stamps_move_labels_and_foots():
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
                    "department": "Engineering",
                }
            ],
            "events": [
                {
                    "bucket": "Vendor",
                    "customer": "CloudSpire Hosting",
                    "amount": 45_000,
                    "department": "Engineering",
                    "event_kind": "vendor_spend",
                    "prior_amount": 0,
                    "current_amount": 45_000,
                    "tx_count": 12,
                    "prior_tx_count": 0,
                },
                {
                    "bucket": "Vendor",
                    "customer": "Legacy Co",
                    "amount": -18_000,
                    "department": "Engineering",
                    "event_kind": "vendor_spend",
                    "prior_amount": 18_000,
                    "current_amount": 0,
                    "tx_count": 0,
                    "prior_tx_count": 4,
                },
                {
                    "bucket": "Vendor",
                    "customer": "Credit Co",
                    "amount": -12_000,
                    "department": "Engineering",
                    "event_kind": "credit_reversal",
                    "prior_amount": 12_000,
                    "current_amount": 0,
                    "entry_type": "credit",
                },
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    package = evidence["standard_package"]
    moves = {e["counterparty"]: e["move_label"] for e in package["events"]}
    assert moves["CloudSpire Hosting"] == TXN_NEW
    assert moves["Legacy Co"] == TXN_GONE
    assert moves["Credit Co"] == TXN_CREDIT
    eng_line = next(ln for ln in evidence["lines"] if ln["label"] == "Engineering")
    txn = eng_line.get("txn_comparison") or {}
    assert txn.get("foots") is True
    assert abs(float(txn.get("claimed") or 0) - float(txn.get("covered") or 0)) < 0.005
    low = paragraph.casefold()
    assert "cloudspire hosting new" in low
    assert "legacy co gone" in low
    assert "credit co credit" in low
    # m1-g5: findings nest in brackets under the driven-by driver.
    eng = next(ln for ln in paragraph.splitlines() if ln.startswith("Engineering increased"))
    assert "driven by" in eng
    assert "[" in eng and "]" in eng
    assert "Cloud Hosting" in eng
    assert eng.index("driven by") < eng.index("[")
    assert eng.index("Cloud Hosting") < eng.index("[")


# --- m1-g5: sentence patterns (driven by / partly offset by / vendor brackets) ---
def test_m1_g5_account_x_dept_publishes_department_not_gl_dump():
    """S&M-shaped grain: section → departments → footed GL drivers (no CoA crawl)."""
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "Sales and marketing",
                "current": 2_140_000,
                "comparison_amount": 1_833_270,
                "variance": 306_730,
            },
            "lines": [
                {
                    "label": "6140 Stock-Based Compensation",
                    "department": "Customer Success",
                    "account_number": "6140",
                    "current": 6_500,
                    "comparison_amount": -312_490,
                    "variance": 318_990,
                },
                {
                    "label": "6210 Sales Commissions - Expensed",
                    "department": "Customer Success",
                    "account_number": "6210",
                    "current": 133_860,
                    "comparison_amount": 10_590,
                    "variance": 123_270,
                },
                {
                    "label": "6100 Base Salaries",
                    "department": "Customer Success",
                    "account_number": "6100",
                    "current": 202_990,
                    "comparison_amount": 216_250,
                    "variance": -13_260,
                },
                {
                    "label": "6100 Base Salaries",
                    "department": "Sales",
                    "account_number": "6100",
                    "current": 420_330,
                    "comparison_amount": 536_880,
                    "variance": -116_550,
                },
                {
                    "label": "6140 Stock-Based Compensation",
                    "department": "Sales",
                    "account_number": "6140",
                    "current": 15_880,
                    "comparison_amount": 72_000,
                    "variance": -56_120,
                },
                {
                    "label": "6200 Sales Commissions",
                    "department": "Sales",
                    "account_number": "6200",
                    "current": 146_340,
                    "comparison_amount": 68_290,
                    "variance": 78_050,
                },
                {
                    "label": "6140 Stock-Based Compensation",
                    "department": "Marketing",
                    "account_number": "6140",
                    "current": 7_770,
                    "comparison_amount": 30_660,
                    "variance": -22_890,
                },
                {
                    "label": "6300 Paid Search",
                    "department": "Marketing",
                    "account_number": "6300",
                    "current": 126_220,
                    "comparison_amount": 106_240,
                    "variance": 19_980,
                },
                {
                    "label": "6320 Events and Webinars",
                    "department": "Marketing",
                    "account_number": "6320",
                    "current": 43_680,
                    "comparison_amount": 56_400,
                    "variance": -12_720,
                },
                {
                    "label": "6340 Partner Marketing",
                    "department": "Marketing",
                    "account_number": "6340",
                    "current": 57_540,
                    "comparison_amount": 69_560,
                    "variance": -12_020,
                },
            ],
        }
    )
    paragraph, _ = _paragraph(section)
    lines = [ln for ln in paragraph.splitlines() if ln.strip()]
    assert lines[0].startswith("Sales and marketing")
    assert "driven by" in lines[0] and "Customer Success" in lines[0]
    assert "partly offset by" in lines[0]
    # No per-GL What lines.
    assert not any(ln.startswith("6140 ") for ln in lines)
    assert not any(ln.startswith("6100 ") for ln in lines)
    assert not any(ln.startswith("6300 ") for ln in lines)
    cs = next(ln for ln in lines if ln.startswith("Customer Success "))
    sales = next(ln for ln in lines if re.match(r"^Sales (rose|fell) ", ln))
    mkt = next(ln for ln in lines if ln.startswith("Marketing "))
    assert "driven by" in cs and "Stock-Based Compensation" in cs
    assert "Sales Commissions - Expensed" in cs
    assert "driven by" in sales and "Base Salaries" in sales
    assert "partly offset by" in sales and "Sales Commissions" in sales
    assert "Paid Search" in mkt or "partly offset by" in mkt
    assert len(lines) <= 5  # parent + ≤3 departments (+ optional shared)


def test_m1_g5_driven_by_and_vendor_brackets():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "cogs",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "Cost of revenue",
                "current": 1_500_000,
                "comparison_amount": 1_418_750,
                "variance": 81_250,
            },
            "lines": [
                {
                    "label": "Engineering",
                    "department": "Engineering",
                    "current": 1_500_000,
                    "comparison_amount": 1_418_750,
                    "variance": 81_250,
                    "drivers": [{"label": "Cloud Hosting", "variance": 81_250}],
                }
            ],
            "events": [
                {
                    "bucket": "Vendor",
                    "customer": "AWS",
                    "amount": 50_000,
                    "department": "Engineering",
                    "account_label": "Cloud Hosting",
                    "event_kind": "vendor_spend",
                    "prior_amount": 30_000,
                    "current_amount": 80_000,
                    "tx_count": 14,
                    "prior_tx_count": 10,
                    "tag": "hosting",
                },
                {
                    "bucket": "Vendor",
                    "customer": "Metro Fiber",
                    "amount": 31_250,
                    "department": "Engineering",
                    "account_label": "Cloud Hosting",
                    "event_kind": "vendor_spend",
                    "prior_amount": 0,
                    "current_amount": 31_250,
                    "tx_count": 2,
                    "prior_tx_count": 0,
                },
            ],
        }
    )
    paragraph, evidence = _paragraph(section)
    from app.services.commentary.standard_checks import prose_has_forbidden_markers

    assert not prose_has_forbidden_markers(paragraph)
    eng = next(ln for ln in paragraph.splitlines() if ln.startswith("Engineering"))
    assert "driven by Cloud Hosting" in eng
    assert "[AWS up" in eng or "[AWS up " in eng
    assert "Metro Fiber new" in eng
    assert "hosting" in eng.casefold()
    # Findings stay inside one bracket group under the driver.
    open_i = eng.index("[")
    close_i = eng.index("]")
    assert open_i < eng.index("AWS") < close_i
    assert open_i < eng.index("Metro Fiber") < close_i
    assert "?" not in paragraph


def test_m1_g5_finalize_keeps_finding_brackets_strips_questions():
    kept = finalize_standard_prose(
        "Engineering increased $81.25k, driven by Cloud Hosting +$81.25k [AWS up $50.00k; Metro Fiber new $31.25k]."
    )
    assert "[AWS up $50.00k; Metro Fiber new $31.25k]" in kept
    stripped = finalize_standard_prose(
        "Engineering increased $81.25k. [What drove Cloud Hosting — usage growth?]"
    )
    assert "[" not in stripped and "?" not in stripped


# --- m1-g6: direction honesty (no false increased $X to $Y) ---
def test_m1_g6_ending_balance_bit_rules():
    # Honest path: 1.42m → 1.50m on +81.25k.
    assert ending_balance_bit(81_250, 1_500_000, 1_418_750) == " to $1.50m"
    # Verb disagrees with current vs prior.
    assert ending_balance_bit(50_000, 80_000, 100_000) == ""
    # Identity fails (prior + change ≠ current).
    assert ending_balance_bit(50_000, 90_000, 100_000) == ""
    # Zero-cross (credit balance → small debit) — the SBC false-read case.
    assert ending_balance_bit(318_990, 6_500, -312_490) == ""
    # Negative ending would print unsigned $Y — omit.
    assert ending_balance_bit(-20_000, -5_000, 15_000) == ""
    # Missing prior — omit rather than guess.
    assert ending_balance_bit(10_000, 50_000, None) == ""


def test_m1_g6_prose_omits_misleading_to_ending():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10000,
            "parent": {
                "label": "Sales and marketing",
                "current": 500_000,
                "comparison_amount": 181_010,
                "variance": 318_990,
            },
            "lines": [
                {
                    "label": "6140 Stock-Based Compensation",
                    "department": "Customer Success",
                    "account_number": "6140",
                    "current": 6_500,
                    "comparison_amount": -312_490,
                    "variance": 318_990,
                    "drivers": [{"label": "SBC grant true-up", "variance": 318_990}],
                }
            ],
        }
    )
    paragraph, _ = _paragraph(section)
    # Department rollup has no "to $Y"; change still stated.
    cs = next(ln for ln in paragraph.splitlines() if ln.startswith("Customer Success"))
    assert "rose $318.99k" in cs or "increased $318.99k" in cs
    assert " to $" not in cs
    # Honest parent ending still allowed when prior and current agree with the verb.
    parent = next(ln for ln in paragraph.splitlines() if ln.startswith("Sales and marketing"))
    assert "to $500.00k" in parent or "to $500k" in parent or "increased $318.99k" in parent


def test_m1_g6_honest_to_ending_still_stated():
    paragraph, _ = _paragraph(_load_section("july_cogs_section.json"))
    first = paragraph.splitlines()[0]
    assert "Cost of revenue increased $94.19k to $1.90m" in first
    eng = next(ln for ln in paragraph.splitlines() if ln.startswith("Engineering"))
    assert "increased $81.25k to $1.50m" in eng
    assert "driven by" in eng
