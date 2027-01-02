"""Customer-grain compile, billing-derived feeds, and insight pack shapes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.services.mrr.engine import (
    BucketPolicy,
    MovementType,
    customer_age,
)
from app.services.warehouse.close_insight_packs import (
    _cohort_curves,
    _customer_behavior,
    _retention,
    _with_gl_revenue,
    build_and_store_insight_packs,
    money,
)
from app.services.warehouse.compile_customer_grain import money as grain_money
from app.services.warehouse.compile_schedules import _remove_billing_revenue_estimates
from app.services.warehouse.event_labels import EventLabels


def test_young_churn_is_no_start_and_winback_restarts_latest_nb() -> None:
    policy = BucketPolicy(restart_window_months=6, new_business_months=12)
    period = date(2026, 7, 1)
    # First MRR in Feb 2026 → still in New Business period in July
    young = customer_age(
        period,
        MovementType.CHURN,
        [date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1)],
        policy,
    )
    assert young is not None
    assert young.line == "no_start"
    assert young.bucket == "New Business"

    # Gone more than 6 months → winback; age clock restarts at return month
    winback = customer_age(
        period,
        MovementType.REACTIVATION,
        [date(2024, 1, 1), date(2024, 6, 1)],
        policy,
    )
    assert winback is not None
    assert winback.line == "winback"
    assert winback.first_mrr_period == period
    assert winback.age_months == 0


def test_insight_behavior_pack_shape_with_no_history() -> None:
    class _Empty:
        def execute(self, *_args, **_kwargs):
            class _R:
                def mappings(self):
                    return []

                def first(self):
                    return None

                def all(self):
                    return []

                def scalar(self):
                    return None

            return _R()

    # _customer_behavior only needs history rows; table_exists will fail open via try in callers.
    # Call the mix builder with a stub that returns no rows through the SQL path by patching.
    from unittest.mock import patch

    with patch("app.services.warehouse.close_insight_packs.table_exists", return_value=False):
        with patch("app.services.warehouse.close_insight_packs._history_rows", return_value=[]):
            pack = _customer_behavior(_Empty(), "org", "2026-07")
    assert "mix" in pack
    assert pack["upgrade_subtype_mix"] == {}
    assert pack["uom_intensity"] == {}
    assert pack["top_movers"] == []


def test_cohort_curves_empty_without_history(monkeypatch) -> None:
    class _DB:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("should not query when table missing")

    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs.table_exists",
        lambda *_a, **_k: False,
    )
    assert _cohort_curves(_DB(), "org", "2026-07") == {}
    pack = _retention(_DB(), "org", "2026-07")
    assert pack["cohort_curves"] == {}


def test_cohort_curves_from_stubbed_vintages(monkeypatch) -> None:
    class _DB:
        def execute(self, *_args, **_kwargs):
            class _R:
                def all(self):
                    # customer_id, vintage, ending_arr (post group-by)
                    return [
                        ("c1", "2025-01", Decimal("1200")),
                        ("c2", "2025-01", Decimal("800")),
                        ("c3", "2024-06", Decimal("5000")),
                    ]

                def mappings(self):
                    return []

                def first(self):
                    return None

            return _R()

    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs.table_exists",
        lambda *_a, **_k: True,
    )
    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs._table_columns",
        lambda *_a, **_k: {"ending_arr", "first_mrr_period", "customer_id", "period"},
    )
    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs._waterfall_row",
        lambda *_a, **_k: None,
    )
    curves = _cohort_curves(_DB(), "org", "2026-07")
    assert curves["as_of_period"] == "2026-07"
    assert curves["vintages"] == [
        {"vintage": "2024-06", "logos": 1, "ending_arr": 5000.0},
        {"vintage": "2025-01", "logos": 2, "ending_arr": 2000.0},
    ]
    pack = _retention(_DB(), "org", "2026-07")
    assert pack["cohort_curves"] == curves


def test_upgrade_and_uom_keys_remain_empty(monkeypatch) -> None:
    class _DB:
        def execute(self, *_args, **_kwargs):
            class _R:
                def mappings(self):
                    return []

                def first(self):
                    return None

                def all(self):
                    return []

                def scalar(self):
                    return None

            return _R()

    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs.table_exists",
        lambda *_a, **_k: False,
    )
    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs._history_rows",
        lambda *_a, **_k: [],
    )
    behavior = _customer_behavior(_DB(), "org", "2026-07")
    assert behavior["upgrade_subtype_mix"] == {}
    assert behavior["uom_intensity"] == {}


def test_recognized_revenue_is_the_gl_even_when_an_older_pack_stored_billings() -> None:
    stored = {
        "arr_vs_revenue_deferred": {
            "net_new_arr": 1_200_000.0,
            "recognized_revenue": 8_063_148.28,
            "asc606_elements": {"basis": "actual_revenue_recognition.revenue_type"},
        },
        "meta": {"period": "2026-08"},
    }
    bridge = _with_gl_revenue(stored, 7_650_062.98)["arr_vs_revenue_deferred"]
    assert bridge["recognized_revenue"] == 7_650_062.98
    assert bridge["arr_vs_recognized_gap"] == 100_000.0 - 7_650_062.98
    assert "asc606_elements" not in bridge


def test_recognized_revenue_is_blank_when_the_gl_has_no_month() -> None:
    bridge = _with_gl_revenue({"arr_vs_revenue_deferred": {"net_new_arr": 1.0, "recognized_revenue": 5.0}}, None)
    assert bridge["arr_vs_revenue_deferred"]["recognized_revenue"] is None
    assert bridge["arr_vs_revenue_deferred"]["arr_vs_recognized_gap"] is None


def test_build_removes_only_the_billing_estimates(monkeypatch) -> None:
    ran: list[tuple[str, dict]] = []

    class _DB:
        def execute(self, statement, params):
            ran.append((str(statement), params))

            class _R:
                rowcount = 2

            return _R()

    monkeypatch.setattr("app.services.warehouse.compile_schedules.table_exists", lambda *_a, **_k: True)
    assert _remove_billing_revenue_estimates(_DB(), "org") is True
    assert all(sql.startswith("delete from ") and "source_filename like :name" in sql for sql, _ in ran)
    assert {params["name"] for _, params in ran} == {
        "compiled:billing_recognition:%",
        "compiled:billing_rsvc:%",
        "compiled:billing_impl:%",
    }


def test_build_insight_packs_returns_all_six_keys(monkeypatch) -> None:
    class _DB:
        def execute(self, *_args, **_kwargs):
            class _R:
                def mappings(self):
                    return []

                def first(self):
                    return None

                def all(self):
                    return []

                def scalar(self):
                    return 1

            return _R()

    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs.table_exists",
        lambda *_a, **_k: False,
    )
    packs = build_and_store_insight_packs(_DB(), __import__("uuid").uuid4(), "2026-07")
    for key in (
        "customer_behavior",
        "arr_vs_revenue_deferred",
        "billings_cash",
        "forecast_miss",
        "gtm_capacity",
        "retention",
    ):
        assert key in packs
    assert packs["meta"]["period"] == "2026-07"
    assert packs["retention"]["cohort_curves"] == {}
    assert packs["customer_behavior"]["upgrade_subtype_mix"] == {}
    assert packs["customer_behavior"]["uom_intensity"] == {}
    assert packs["arr_vs_revenue_deferred"]["recognized_revenue"] is None


def test_event_labels_map_opportunity_words() -> None:
    labels = EventLabels()
    assert labels.movement("New Business") == "new"
    assert labels.movement("Expansion") == "expansion"
    assert labels.movement("Churn") == "churn"


def test_money_helpers_round_half_up() -> None:
    assert grain_money(Decimal("1.005")) == "1.01"
    assert money(Decimal("10")) == 10.0


def test_stored_commentary_cash_is_replaced_by_the_gl_walk(monkeypatch) -> None:
    """A month stored before the GL walk must not keep its old collections or cash gap."""
    from app.services.warehouse import close_insight_packs as packs_mod

    old = {"billings_cash": {"billings_by_cadence": {"annual": 5.0}, "collections": 11728852.36, "bridge_check": -710821.94}}
    monkeypatch.setattr("app.services.warehouse.close_insight_packs._gl_revenue_by_period", lambda *_a: {})
    monkeypatch.setattr(packs_mod, "_stored_packs", lambda _db, _org, period: old if period != "2026-07" else None)
    monkeypatch.setattr(
        packs_mod,
        "_gl_cash_by_period",
        lambda *_a: {"2026-05": {"beginning_cash": 100.0, "collections": 50.0, "ending_cash": 150.0}},
    )
    monkeypatch.setattr("app.services.reporting.cash_walk_gl.walk_gap", lambda _walk: 0.0)
    out = packs_mod.load_insight_packs_by_period(None, None, ["2026-05", "2026-06", "2026-07"])
    assert out["2026-05"]["billings_cash"]["collections"] == 50.0
    assert out["2026-05"]["billings_cash"]["bridge_check"] == 0.0
    assert out["2026-05"]["billings_cash"]["billings_by_cadence"] == {"annual": 5.0}
    assert out["2026-06"]["billings_cash"]["collections"] is None
    assert out["2026-06"]["billings_cash"]["bridge_check"] is None
    assert "2026-07" not in out
    assert packs_mod.load_insight_packs(None, None, "2026-05")["billings_cash"]["collections"] == 50.0
