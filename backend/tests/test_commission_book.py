"""Loaded commission schedule stays on the amounts in the warehouse."""

from app.services.reporting.commission_book import _rollforward_by_period, _schedule_by_period


def test_schedule_keeps_loaded_earned_and_does_not_fill_a_missing_plan() -> None:
    plans = {
        "PLAN-AE-NEW": {"plan_id": "PLAN-AE-NEW", "label": "New business"},
        "PLAN-AM-EXP": {"plan_id": "PLAN-AM-EXP", "label": "Expansion"},
    }
    months = _schedule_by_period(
        [
            {
                "period": "2026-10",
                "plan_id": "PLAN-AE-NEW",
                "commission_base_arr": "1062991.08",
                "commission_rate": "0.13403",
                "commission_payout": "142474.28",
                "capitalized_amount": "142474.28",
                "expensed_amount": "0",
            },
            {
                "period": "2026-10",
                "plan_id": "PLAN-AM-EXP",
                "commission_base_arr": "546999.02",
                "commission_rate": "0.06345",
                "commission_payout": None,
            },
        ],
        plans,
    )

    october = months["2026-10"]
    assert october["plans"]["PLAN-AE-NEW"]["earned"] == 142474.28
    assert october["plans"]["PLAN-AM-EXP"]["earned"] is None
    assert october["earned"] is None


def test_rollforward_keeps_a_missing_payout_blank() -> None:
    months = _rollforward_by_period(
        [
            {
                "period": "2026-10-01",
                "beginning_deferred_commissions": "3759176.89",
                "capitalized_commissions": "177179.97",
                "commission_amortization": "113884.23",
                "ending_deferred_commissions": "3822472.63",
                "current_portion": "1266980.34",
                "noncurrent_portion": "2555492.29",
                "total_commission_payouts": "",
            }
        ]
    )

    october = months["2026-10"]
    assert october["ending"] == 3822472.63
    assert october["current"] == 1266980.34
    assert october["payouts"] is None
