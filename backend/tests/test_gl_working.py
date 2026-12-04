"""GL working level — account leaves and upward foot."""

from __future__ import annotations

from app.services.commentary.gl_working import (
    account_leaves,
    drivers_at_working_level,
    is_account_leaf,
    rollup_foots,
)


def _mkt_tree():
    return {
        "id": "dept:Marketing",
        "label": "Marketing",
        "role": "department",
        "amount": 100_000,
        "children": [
            {
                "id": "comp",
                "label": "Compensation",
                "role": "compensation",
                "amount": 40_000,
                "children": [
                    {
                        "id": "labor:base",
                        "label": "Base salaries",
                        "role": "labor",
                        "amount": 40_000,
                        "children": [
                            {
                                "id": "acct:6100",
                                "label": "Base Salaries",
                                "role": "account",
                                "account_number": "6100",
                                "amount": 40_000,
                                "children": [],
                            }
                        ],
                    }
                ],
            },
            {
                "id": "programs",
                "label": "Marketing Programs",
                "role": "expense_type",
                "amount": 60_000,
                "children": [
                    {
                        "id": "acct:6300",
                        "label": "Paid Search",
                        "role": "account",
                        "account_number": "6300",
                        "amount": 25_000,
                        "children": [],
                    },
                    {
                        "id": "acct:6330",
                        "label": "Content and Syndication",
                        "role": "account",
                        "account_number": "6330",
                        "amount": 35_000,
                        "children": [],
                    },
                ],
            },
        ],
    }


def test_account_leaves_drill_past_expense_type():
    leaves = account_leaves(_mkt_tree())
    assert [leaf["account_number"] for leaf in leaves] == ["6100", "6300", "6330"]
    assert all(is_account_leaf(leaf) for leaf in leaves)


def test_rollup_foots_from_gl_leaves():
    ok, gap = rollup_foots(_mkt_tree())
    assert ok is True
    assert abs(gap or 0.0) < 0.01


def test_drivers_at_working_level_are_gl_accounts():
    current = _mkt_tree()
    base = {
        "id": "dept:Marketing",
        "label": "Marketing",
        "role": "department",
        "amount": 80_000,
        "children": [
            {
                "id": "comp",
                "label": "Compensation",
                "role": "compensation",
                "amount": 45_000,
                "children": [
                    {
                        "id": "labor:base",
                        "label": "Base salaries",
                        "role": "labor",
                        "amount": 45_000,
                        "children": [
                            {
                                "id": "acct:6100",
                                "label": "Base Salaries",
                                "role": "account",
                                "account_number": "6100",
                                "amount": 45_000,
                                "children": [],
                            }
                        ],
                    }
                ],
            },
            {
                "id": "programs",
                "label": "Marketing Programs",
                "role": "expense_type",
                "amount": 35_000,
                "children": [
                    {
                        "id": "acct:6300",
                        "label": "Paid Search",
                        "role": "account",
                        "account_number": "6300",
                        "amount": 20_000,
                        "children": [],
                    },
                    {
                        "id": "acct:6330",
                        "label": "Content and Syndication",
                        "role": "account",
                        "account_number": "6330",
                        "amount": 15_000,
                        "children": [],
                    },
                ],
            },
        ],
    }
    drivers = drivers_at_working_level(current, base)
    by_acct = {d["account_number"]: d["variance"] for d in drivers}
    assert by_acct["6100"] == -5_000
    assert by_acct["6300"] == 5_000
    assert by_acct["6330"] == 20_000
    assert sum(by_acct.values()) == 20_000  # department MoM
    assert all("Compensation" != d["label"] and "Marketing Programs" != d["label"] for d in drivers)
