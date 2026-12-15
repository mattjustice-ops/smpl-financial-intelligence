"""The MD&A slides quote the discussion sections. They do not write another explanation."""

from app.services.commentary.discussion_sections import discussion_sections, engine_notes

_LINES = {
    "revenue": {"current": 7400000, "comparison": 7303890},
    "sub_rev": {"current": 6710000, "comparison": 6615350},
    "rec_svc_rev": {"current": 670650, "comparison": 661190},
    "impl_rev": {"current": 19000, "comparison": 27000},
    "gross_profit": {"current": 6310000, "comparison": 6218450},
    "sm": {"current": 2660000, "comparison": 2649020, "label": "Sales and marketing"},
    "rd": {"current": 1730000, "comparison": 1660290, "label": "Research and development"},
    "total_opex": {"current": 5330000, "comparison": 5241810},
    "ebitda": {"current": 984460, "comparison": 981100},
    "net_income": {"current": 637440, "comparison": 635900},
    "cash": {"current": 30000000, "comparison": 28310000},
    "ar": {"current": 5440000, "comparison": 5946340},
    "deferred_rev": {"current": 4700000, "comparison": 5750000},
    "cfo": {"current": 1820000, "comparison": 1530000},
    "cfi": {"current": -131290, "comparison": -128230},
    "cff": {"current": 1210, "comparison": 0},
}
_ARR = {
    "current": {
        "opening": 80474211, "ending": 81720000,
        "new_business": 741380, "expansion": 517500, "reactivation": 0, "contraction": 0, "churn": -13091,
    },
    "base": {
        "opening": 79306711, "ending": 80474211,
        "new_business": 937100, "expansion": 587500, "reactivation": 0, "contraction": 0, "churn": -357100,
    },
}
_EVENTS = [
    {"bucket": "Expansion", "customer": "Evergreen Solutions 603", "amount": 197020, "others": 8, "others_amount": 278360},
    {"bucket": "Churn", "customer": "Evergreen Analytics 595", "amount": 13091, "others": 0, "others_amount": 0},
]


def _sections():
    return dict(discussion_sections(
        month="June",
        base_month="May",
        point="June 2026",
        base_point="May 2026",
        lines=_LINES,
        arr=_ARR,
        events=_EVENTS,
        headcount=(222, 220),
        name_customers=True,
    ))


def test_june_discussion_matches_the_board_sections():
    sections = _sections()
    assert sections[""] == (
        "In June, ARR grew $1.25M to $81.72M, compared with May's $1.17M gain. "
        "Lower churn more than offset slower new business and expansion. "
        "New business ARR decreased $195.72k (21%) from May to $741.38k, and expansion ARR from existing customers was down $70.00k (12%) at $517.50k. "
        "Revenue increased $96.11k (1%) from May to $7.40M, driven by subscription revenue, up $94.65k at $6.71M. "
        "Operating expenses grew $88.19k from May to $5.33M, and EBITDA was $984.46k. "
        "Cash at June 2026 was $30.00M, up $1.69M from May 2026, with $1.82M of operating cash flow, up from $1.53M in May, partly offset by $131.29k of investment. "
        "Headcount grew by 2 from 220 in May 2026 to 222 in June 2026."
    )
    assert "New business ARR decreased $195.72k (21%) from May to $741.38k." in sections["ARR and customers"]
    assert "Evergreen Solutions expanded by $197.02k, 38% of June's expansion; 8 other customers expanded by $10k or more each, adding $278.36k (54%), and customers expanding by less than $10k each added the remaining $42.12k (8%)." in sections["ARR and customers"]
    assert sections["Retention"] == "Churn was $13.09k in June, all of it from Evergreen Analytics, down $344.01k from May."
    assert "Revenue increased $96.11k (1%) from May to $7.40M, driven by subscription revenue, up $94.65k at $6.71M." in sections["Revenue"]
    assert "Recurring services grew $9.46k to $670.65k, while implementation and onboarding revenue declined $8.00k to $19.00k." in sections["Revenue"]
    assert "Gross profit increased $91.55k to $6.31M, with cost of revenue up $4.56k, and gross margin was up 13bps at 85.3%." in sections["Revenue"]
    assert "R&D accounted for $69.71k of the increase, reaching $1.73M, or 23.4% of revenue against 22.7% in May; sales and marketing added $10.98k." in sections["Spending and profit"]
    assert "net income was little changed at $637.44k." in sections["Spending and profit"]
    assert "Operating cash flow was 1.8 times EBITDA, against 1.6 times in May." in sections["Cash"]
    assert "or 22 days of revenue against 24 in May" in sections["Cash"]
    assert sections["Workforce"] == "Headcount grew by 2 from 220 in May 2026 to 222 in June 2026."


def test_slide_notes_are_those_sections():
    notes = engine_notes(discussion_sections(
        month="June",
        base_month="May",
        point="June 2026",
        base_point="May 2026",
        lines=_LINES,
        arr=_ARR,
        events=_EVENTS,
        headcount=(222, 220),
        name_customers=True,
    ))
    assert notes["dash"][0].startswith("In June, ARR grew")
    assert notes["arr"][0].startswith("New business ARR")
    assert notes["pnl"][0].startswith("Revenue increased")
    assert notes["cash"][0].startswith("Cash at June 2026")
    assert notes["people"] == ["Headcount grew by 2 from 220 in May 2026 to 222 in June 2026."]


def test_a_missing_arr_side_is_left_out():
    sections = dict(discussion_sections(
        month="June",
        base_month="May",
        point="June 2026",
        base_point="May 2026",
        lines={"revenue": {"current": 100, "comparison": 90}},
        arr=None,
    ))
    assert "ARR and customers" not in sections
    assert "" not in sections
