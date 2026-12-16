"""Tests for board module payload builders."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace

import pytest

from app.services.reporting.board_modules_payload import (
    _parse_quota_period,
    build_gtm_deals,
    build_gtm_months,
    build_gtm_payload,
    build_sales_payload,
)


class _FakeMappings:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return iter(self._rows)

    def scalars(self):
        return iter([])


class _FakeSession:
    def __init__(self, *, regclass: set[str], rows_by_table: dict[str, list[dict]] | None = None):
        self.regclass = regclass
        self.rows_by_table = rows_by_table or {}

    def execute(self, statement, params=None):
        sql = str(statement)
        if "to_regclass" in sql:
            name = (params or {}).get("name", "").replace("public.", "")
            table = name.strip('"')
            found = table if table in self.regclass else None
            return type("R", (), {"scalar": lambda _self: found})()
        if "select * from" in sql:
            table = sql.split('"')[1]
            org_id = (params or {}).get("organization_id")
            rows = [
                row
                for row in self.rows_by_table.get(table, [])
                if str(row.get("organization_id", org_id)) == str(org_id)
            ]
            return _FakeMappings(rows)
        return _FakeMappings([])

    def scalars(self, _statement):
        return type("S", (), {"all": lambda self: []})()

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))


def test_parse_quota_period_variants() -> None:
    assert _parse_quota_period("2026-06") == "2026-06"
    assert _parse_quota_period(date(2026, 3, 1)) == "2026-03"
    assert _parse_quota_period("Mar 2026") == "2026-03"


def test_parse_quota_period_does_not_invent_a_month() -> None:
    assert _parse_quota_period("Q2-2026") is None
    assert _parse_quota_period("2026") is None
    assert _parse_quota_period("June") is None


def test_build_gtm_payload_aggregates_channels() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_marketing_pipeline"},
        rows_by_table={
            "actual_marketing_pipeline": [
                {
                    "organization_id": str(org_id),
                    "period": "2026-01",
                    "marketing_channel": "Paid Search",
                    "marketing_spend": "100000",
                    "pipeline_arr_created": "250000",
                    "closed_won_arr": "50000",
                    "mqls": "100",
                },
                {
                    "organization_id": str(org_id),
                    "period": "2026-02",
                    "marketing_channel": "Paid Search",
                    "marketing_spend": "50000",
                    "pipeline_arr_created": "150000",
                    "closed_won_arr": "25000",
                    "mqls": "50",
                },
                {
                    "organization_id": str(org_id),
                    "period": "2026-02",
                    "marketing_channel": "Webinar",
                    "marketing_spend": "10000",
                    "pipeline_arr_created": "14000",
                    "closed_won_arr": "4004",
                    "mqls": "5",
                },
                {
                    "organization_id": str(org_id),
                    "period": "2026-02",
                    "marketing_channel": "Partner",
                    "marketing_spend": "10000",
                    "pipeline_arr_created": "14000",
                    "closed_won_arr": "4004",
                    "mqls": "5",
                },
            ]
        },
    )
    payload = build_gtm_payload(
        db,
        org_id,
        start_period="2026-01",
        as_of_period="2026-02",
    )
    assert "Paid Search" in payload
    ch = payload["Paid Search"]
    assert "spend" not in ch and "eff" not in ch, "channel spend is never taken from the marketing tables"
    assert ch["pipe"] == 0.4
    assert ch["mqls"] == 150
    # Channels stay unrounded so they foot: two $4,004 channels are $0.008008M, not 2 x $0.00M.
    assert payload["Webinar"]["won"] == 0.004004
    assert sum(c["won"] for c in payload.values()) == pytest.approx(0.083008)


def test_gtm_months_keep_each_period() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_marketing_pipeline"},
        rows_by_table={
            "actual_marketing_pipeline": [
                {
                    "organization_id": str(org_id),
                    "period": "2026-01",
                    "marketing_channel": "Paid Search",
                    "pipeline_arr_created": "250000",
                    "closed_won_arr": "50000",
                    "mqls": "100",
                },
                {
                    "organization_id": str(org_id),
                    "period": "2026-02",
                    "marketing_channel": "Paid Search",
                    "pipeline_arr_created": "150000",
                    "closed_won_arr": "25000",
                    "mqls": "40",
                },
            ]
        },
    )
    months = build_gtm_months(
        db,
        org_id,
        start_period="2026-01",
        as_of_period="2026-02",
        end_period="2026-12",
    )
    january = months["Actual"]["2026-01"]["Paid Search"]
    february = months["Actual"]["2026-02"]["Paid Search"]
    assert january["pipe"] == 250000
    assert january["mqls"] == 100
    assert "sqls" not in january
    assert "lost" not in january
    assert february["pipe"] == 150000
    assert february["mqls"] == 40
    assert months["Budget"] == {}
    assert months["Forecast"] == {}


def test_gtm_months_keep_counts_only_when_the_file_has_them() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_marketing_pipeline"},
        rows_by_table={
            "actual_marketing_pipeline": [
                {
                    "organization_id": str(org_id),
                    "period": "2026-06",
                    "marketing_channel": "Paid Search",
                    "pipeline_arr_created": "100",
                    "closed_won_arr": "40",
                    "closed_lost_arr": "10",
                    "mqls": "8",
                    "sqls": "3",
                    "sals": "2",
                    "opportunities_created": "1",
                }
            ]
        },
    )
    cell = build_gtm_months(
        db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12"
    )["Actual"]["2026-06"]["Paid Search"]
    assert cell["sqls"] == 3
    assert "sals" not in cell
    assert cell["opps"] == 1
    assert cell["lost"] == 10


def test_gtm_deals_are_closed_won_new_business_by_channel() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_opportunities"},
        rows_by_table={
            "actual_opportunities": [
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business", "close_status": "Closed Won", "marketing_channel": "Paid Search", "amount_arr": "80000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business", "close_status": "Closed Won", "marketing_channel": "Paid Search", "amount_arr": "40000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business", "close_status": "Closed Lost", "marketing_channel": "Paid Search", "amount_arr": "90000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "Expansion", "close_status": "Closed Won", "marketing_channel": "Paid Search", "amount_arr": "15000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business", "close_status": "Open", "marketing_channel": "Partner", "amount_arr": "20000"},
                {"organization_id": str(org_id), "period": "2025-06", "opportunity_type": "New Business", "close_status": "Closed Won", "marketing_channel": "Partner", "amount_arr": "30000"},
                {"organization_id": str(org_id), "period": "2026-07", "opportunity_type": "New Business", "close_status": "Closed Won", "marketing_channel": "Paid Search", "amount_arr": "999"},
            ]
        },
    )
    deals = build_gtm_deals(db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12")
    assert deals["Actual"]["2026-06"]["Paid Search"] == {"n": 2, "arr": 120000.0}
    assert "Partner" not in deals["Actual"]["2026-06"]
    assert deals["Actual"]["2025-06"]["Partner"] == {"n": 1, "arr": 30000.0}
    assert "2026-07" not in deals["Actual"]
    assert deals["Budget"] == {}


def test_build_sales_payload_monthly_rollups() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_sales_quotas", "budget_sales_quotas"},
        rows_by_table={
            "actual_sales_quotas": [
                {
                    "organization_id": str(org_id),
                    "rep_id": "R1",
                    "rep_name": "Rep One",
                    "region": "West",
                    "role": "Account Executive",
                    "quota_period": "2026-01",
                    "quota_arr": "100000",
                    "closed_won_arr_to_date": "90000",
                },
                {
                    "organization_id": str(org_id),
                    "rep_id": "R1",
                    "rep_name": "Rep One",
                    "region": "West",
                    "role": "Account Executive",
                    "quota_period": "2026-02",
                    "quota_arr": "100000",
                    "closed_won_arr_to_date": "95000",
                },
            ],
            "budget_sales_quotas": [
                {
                    "organization_id": str(org_id),
                    "rep_id": "R1",
                    "quota_period": "2026-01",
                    "quota_arr": "110000",
                }
            ],
        },
    )
    payload = build_sales_payload(
        db,
        org_id,
        start_period="2026-01",
        as_of_period="2026-02",
        end_period="2026-12",
    )
    assert payload["monthly"]["2026-01"]["quota"] == 100000.0
    assert payload["monthly"]["2026-01"]["bud_quota"] == 110000.0
    assert payload["monthly"]["2026-02"]["attained"] == 95000.0
    assert payload["regions"]["West"]["ytd_attained"] == 185000.0
    assert len(payload["reps"]) == 1
    assert payload["reps"][0]["ytd_q"] == 200000.0
    assert payload["regions"]["West"]["close_quota"] == 100000.0
    assert payload["regions"]["West"]["close_attained"] == 95000.0
    assert "budget_fc" not in payload


def test_sales_ytd_starts_at_the_board_year() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_sales_quotas"},
        rows_by_table={
            "actual_sales_quotas": [
                _quota_row(org_id, "2025-12", emp="R1", region="West", quota="80000", attained="70000", annual="800000"),
                _quota_row(org_id, "2026-01", emp="R1", region="West", quota="66666.67", attained="50000", annual="800000"),
            ]
        },
    )
    payload = build_sales_payload(
        db, org_id, start_period="2026-01", as_of_period="2026-07", end_period="2026-12"
    )
    rep = payload["reps"][0]
    assert rep["ytd_q"] == 66666.67
    assert rep["ytd_a"] == 50000.0
    assert rep["annual_q"] == 800000.0
    assert "2025-12" not in payload["monthly"]


def _quota_row(org_id, period, *, emp, region, role="Account Executive", quota="100000", attained="90000", annual=None):
    row = {
        "organization_id": str(org_id),
        "employee_id": emp,
        "rep_name": f"Rep {emp}",
        "region": region,
        "role": role,
        "period": period,
        "monthly_quota_arr": quota,
        "quota_attainment_actual_arr": attained,
    }
    if annual is not None:
        row["annual_quota_arr"] = annual
    return row


def _pipe_row(org_id, period, otype, *, beg, created, won, lost, slipped, end, cov):
    return {
        "organization_id": str(org_id),
        "period": period,
        "opportunity_type": otype,
        "beginning_pipeline_arr": beg,
        "new_pipeline_created": created,
        "closed_won_arr": won,
        "closed_lost_arr": lost,
        "slipped_arr": slipped,
        "ending_pipeline_arr": end,
        "pipeline_coverage": cov,
    }


def test_build_sales_payload_uses_loaded_columns_regions_and_flags_missing_close() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_sales_quotas"},
        rows_by_table={
            "actual_sales_quotas": [
                _quota_row(org_id, "2026-04", emp="ASALES-1", region="EMEA", annual="1100000"),
                _quota_row(org_id, "2026-05", emp="ASALES-1", region="EMEA", annual="1100000"),
                _quota_row(org_id, "2026-05", emp="ASALES-2", region="Nordics", role="Sales Development Rep", quota="50000", attained="0"),
                _quota_row(org_id, "2026-05", emp="ASALES-3", region="EMEA", role="Sales Manager", quota="0", attained="0"),
            ]
        },
    )
    payload = build_sales_payload(db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12")
    assert payload["quota_through"] == "2026-05"
    assert "2026-06" not in payload["monthly"]
    assert payload["monthly"]["2026-05"]["attained"] == 90000.0
    assert payload["monthly"]["2026-05"]["reps"] == 2, "without quota types every quota carrier is the team"
    assert set(payload["regions"]) == {"EMEA", "Nordics"}, "regions come from the loaded rows, not a fixed list"
    assert payload["regions"]["EMEA"]["close_quota"] is None, "close-month quota not loaded is flagged, not zero"
    assert payload["regions"]["Nordics"]["ytd_pct"] == 0.0
    reps = {r["id"]: r for r in payload["reps"]}
    assert set(reps) == {"ASALES-1", "ASALES-2"}, "a row with no quota and no quota type is not a quota carrier"
    assert reps["ASALES-1"]["annual_q"] == 1100000.0
    assert reps["ASALES-2"]["annual_q"] is None
    assert reps["ASALES-2"]["region"] == "Nordics"
    assert "Sales Development Rep" in payload["roles"] and "Sales Manager" not in payload["roles"]
    assert payload["commission_loaded"] is False and reps["ASALES-1"]["comm"] is None


def test_build_sales_payload_team_is_closers_on_ramped_quota_and_commission_ties_to_reps() -> None:
    org_id = uuid.uuid4()

    def row(emp, kind, role, *, ramped, monthly, attained, region="East", period="2026-06"):
        return {**_quota_row(org_id, period, emp=emp, region=region, role=role, quota=monthly, attained=attained),
                "quota_type": kind, "ramped_monthly_quota_arr": ramped}

    def paid(table, emp, period, amount):
        return {"organization_id": str(org_id), "period": period, "rep_id": emp, "commission_amount": amount}

    db = _FakeSession(
        regclass={"actual_sales_quotas", "actual_commission_payouts", "actual_renewal_commissions"},
        rows_by_table={
            "actual_sales_quotas": [
                row("E1", "Bookings ARR", "Account Executive", ramped="50000", monthly="66666.67", attained="60000"),
                row("E2", "Pipeline ARR", "Sales Development Rep", ramped="25000", monthly="25000", attained="20000"),
                row("E3", "Expansion ARR", "Customer Success Manager", ramped="45833.33", monthly="45833.33", attained="10000",
                    region="West"),
                row("E4", "Non-Quota", "Sales Manager", ramped="0", monthly="0", attained=""),
            ],
            "actual_commission_payouts": [
                paid("actual_commission_payouts", "E1", "2026-06", "9000"),
                paid("actual_commission_payouts", "E1", "2025-12", "500"),
                paid("actual_commission_payouts", "E1", "2026-07", "700"),
            ],
            "actual_renewal_commissions": [paid("actual_renewal_commissions", "E3", "2026-03", "1200.50")],
        },
    )
    payload = build_sales_payload(db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12")
    june = payload["monthly"]["2026-06"]
    assert payload["team_quota_type"] == "Bookings ARR"
    assert (june["reps"], june["quota"], june["attained"]) == (1, 50000.0, 60000.0), \
        "team = closers on ramped quota; SDR pipeline and CSM expansion quota are not added in"
    assert set(payload["regions"]) == {"East"}
    assert payload["roles"]["Sales Development Rep"]["quota_type"] == "Pipeline ARR"
    assert payload["roles"]["Customer Success Manager"]["ytd_quota"] == 45833.33
    assert "Sales Manager" not in payload["roles"]
    reps = {r["id"]: r for r in payload["reps"]}
    assert set(reps) == {"E1", "E2", "E3"}
    assert reps["E1"]["comm"] == 9000.0, "commission paid in the year through the close only"
    assert reps["E3"]["comm"] == 1200.5 and reps["E3"]["quota_type"] == "Expansion ARR"
    assert reps["E2"]["comm"] is None, "a rep with no commission payouts has no commission, not zero"
    assert payload["commission_loaded"] is True

    # With the roster's pay plans: a closer on a commission plan with no payouts yet was paid $0;
    # the SDR on an incentive plan still has no commission.
    db.regclass.add("actual_employees")
    db.rows_by_table["actual_sales_quotas"].append(
        row("E5", "Bookings ARR", "Account Executive", ramped="0", monthly="66666.67", attained="0"))
    db.rows_by_table["actual_employees"] = [
        {"organization_id": str(org_id), "employee_id": emp, "pay_plan": plan}
        for emp, plan in (("E1", "Commission"), ("E2", "Incentive"), ("E3", "Commission"), ("E5", " commission "))
    ]
    reps = {r["id"]: r for r in build_sales_payload(
        db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12")["reps"]}
    assert (reps["E1"]["comm"], reps["E3"]["comm"], reps["E5"]["comm"], reps["E2"]["comm"]) == (9000.0, 1200.5, 0.0, None)


def test_group_attained_comes_from_closed_won_opportunities() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_sales_quotas", "actual_opportunities"},
        rows_by_table={
            "actual_sales_quotas": [
                {**_quota_row(org_id, "2026-06", emp="E1", region="East", quota="50000", attained="0"),
                 "quota_type": "Bookings ARR", "ramped_monthly_quota_arr": "50000"},
                {**_quota_row(org_id, "2026-06", emp="E2", region="East", role="Sales Development Rep", quota="25000", attained="0"),
                 "quota_type": "Pipeline ARR", "ramped_monthly_quota_arr": "25000"},
                {**_quota_row(org_id, "2026-06", emp="E3", region="West", role="Customer Success Manager", quota="40000", attained="0"),
                 "quota_type": "Expansion ARR", "ramped_monthly_quota_arr": "40000"},
            ],
            "actual_opportunities": [
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business",
                 "close_status": "Closed Won", "amount_arr": "1000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "Expansion",
                 "close_status": "Closed Won", "amount_arr": "400"},
                {"organization_id": str(org_id), "period": "2025-12", "opportunity_type": "Expansion",
                 "close_status": "Closed Won", "amount_arr": "9000"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "Expansion",
                 "close_status": "Open", "amount_arr": "50"},
                {"organization_id": str(org_id), "period": "2026-06", "opportunity_type": "New Business",
                 "close_status": "Closed Lost", "amount_arr": "80"},
            ],
        },
    )
    results = build_sales_payload(
        db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12"
    )["results"]
    assert results["Bookings ARR"]["attained"] == 1000.0
    assert results["Expansion ARR"]["attained"] == 400.0
    assert results["Pipeline ARR"]["attained"] is None
    assert results["Bookings ARR"]["measure"] == "Closed-won new business"
    assert results["Expansion ARR"]["measure"] == "Closed-won expansion"


def test_build_sales_payload_pipeline_from_loaded_waterfall() -> None:
    org_id = uuid.uuid4()
    db = _FakeSession(
        regclass={"actual_sales_quotas", "actual_pipeline_waterfall", "forecast_pipeline_waterfall"},
        rows_by_table={
            "actual_sales_quotas": [_quota_row(org_id, "2026-06", emp="ASALES-1", region="East")],
            "actual_pipeline_waterfall": [
                _pipe_row(org_id, "2026-06", "New Business", beg="100", created="50", won="20", lost="10", slipped="5", end="115", cov="3"),
                _pipe_row(org_id, "2026-06", "Expansion", beg="40", created="10", won="5", lost="2", slipped="1", end="42", cov="2.4"),
                _pipe_row(org_id, "2026-06", "Churn", beg="9", created="9", won="9", lost="0", slipped="0", end="9", cov="1"),
            ],
            "forecast_pipeline_waterfall": [
                _pipe_row(org_id, "2026-07", "New Business", beg="115", created="60", won="20", lost="10", slipped="5", end="140", cov="3"),
            ],
        },
    )
    payload = build_sales_payload(db, org_id, start_period="2026-01", as_of_period="2026-06", end_period="2026-12")
    june = payload["pipeline"]["2026-06"]
    assert june["ending"] == 157.0, "booking types only; churn rows are not pipeline"
    assert june["created"] == 60.0 and june["beginning"] == 140.0 and june["slipped"] == 6.0
    assert june["coverage"] == 3.0, "coverage is the loaded New Business value, not a computed ratio"
    assert set(june["by_type"]) == {"New Business", "Expansion", "Churn"}
    assert payload["pipeline_types"] == ["New Business", "Expansion"]
    assert payload["pipeline_fc"]["2026-07"]["created"] == 60.0
