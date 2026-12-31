"""The source of a number is the records that add up to it."""

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.reporting.source_trace import build_source_trace

ORG = uuid.uuid4()


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        session.execute(text(
            "create table gl_actuals (organization_id text, version text, period text, account_number text, "
            "account_name text, statement text, statement_category text, category text, account_group text, "
            "department text, expense_type text, vendor_name text, source_record_id text, notes text, amount real, "
            "source_system text)"
        ))
        session.execute(text(
            "create table actual_opportunities (organization_id text, period text, opportunity_id text, "
            "customer_name text, opportunity_type text, stage text, amount_arr text, probability text, owner text)"
        ))
        session.execute(text(
            "create table forecast_opportunities (organization_id text, version text, forecast_period text, "
            "opportunity_id text, customer_name text, opportunity_type text, stage text, amount_arr text, probability text, owner text)"
        ))
        yield session


def _gl(db: Session, number: str, name: str, category: str, vendor: str, amount: float, record: str, *, period: str = "2026-06") -> None:
    db.execute(
        text(
            "insert into gl_actuals values (:org, 'Actual', :period, :number, :name, '', :category, '', '', '', '', :vendor, :record, '', :amount, '')"
        ),
        {"org": str(ORG), "period": period, "number": number, "name": name, "category": category, "vendor": vendor, "record": record, "amount": amount},
    )


def _deal(db: Session, table: str, period_column: str, period: str, deal_id: str, deal_type: str, arr: str, stage: str, prob: str = "1") -> None:
    version = "" if table == "actual_opportunities" else ", 'Forecast'"
    columns = "organization_id, period" if table == "actual_opportunities" else "organization_id, version, forecast_period"
    db.execute(
        text(
            f"insert into {table} ({columns}, opportunity_id, customer_name, opportunity_type, stage, amount_arr, probability, owner) "
            f"values (:org{version}, :period, :id, :customer, :kind, :stage, :arr, :prob, 'Ada')"
        ),
        {"org": str(ORG), "period": period, "id": deal_id, "customer": deal_id, "kind": deal_type, "stage": stage, "arr": arr, "prob": prob},
    )


def test_a_short_account_lists_the_lines_and_the_vendors(db: Session):
    _gl(db, "6400", "Cloud Hosting", "Cost of Revenue", "Northwind", 80, "je-1")
    _gl(db, "6400", "Cloud Hosting", "Cost of Revenue", "Northwind", 20, "je-2")
    _gl(db, "6400", "Cloud Hosting", "Cost of Revenue", "Fabrikam", 50, "je-3")

    trace = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="account", account_number="6400")

    assert trace["account_total"] == 150
    assert trace["note"] == "These journal entries total the account."
    assert [row["vendor"] for row in trace["vendors"]] == ["Northwind", "Fabrikam"]
    assert sum(row["amount"] for row in trace["vendors"]) == 150
    assert [row["id"] for row in trace["entries"]] == ["je-1", "je-3", "je-2"]
    assert sum(row["amount"] for row in trace["entries"]) == 150
    assert trace["bookings"] is None


def test_a_long_journal_stays_a_count_until_someone_asks_for_the_lines(db: Session):
    for index in range(30):
        _gl(db, "4000", "Subscription Revenue", "Revenue", "", -10, f"je-{index}")

    hidden = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="account", account_number="4000")
    shown = build_source_trace(
        db, ORG, period="2026-06", close="2026-06", grain="account", account_number="4000", include_entries=True
    )

    assert hidden["account_total"] == 300
    assert hidden["entries"] is None
    assert hidden["entries_available"] is True
    assert hidden["note"] == "30 journal entries. They total the account."
    assert hidden["vendors"] is None
    assert len(shown["entries"]) == 30
    assert sum(row["amount"] for row in shown["entries"]) == 300


def test_closed_deals_sit_beside_revenue_and_do_not_add_into_it(db: Session):
    _gl(db, "4000", "Subscription Revenue", "Revenue", "", -100, "je-1")
    _deal(db, "actual_opportunities", "period", "2026-06", "Won Co", "New Business", "40", "Closed Won")
    _deal(db, "actual_opportunities", "period", "2026-06", "Lost Co", "New Business", "15", "Closed Lost")

    trace = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="sub_rev")

    assert trace["account_total"] == 100
    assert trace["bookings"]["total"] == 40
    assert trace["bookings"]["lost_total"] == 15
    assert "not added into this revenue account" in trace["bookings"]["note"]
    assert trace["bookings"]["deals"][0]["customer"] == "Won Co"
    assert trace["bookings"]["lost"][0]["customer"] == "Lost Co"


def test_a_statement_line_opens_to_its_accounts(db: Session):
    _gl(db, "6400", "Cloud Hosting", "Cost of Revenue", "Northwind", 80, "je-1")
    _gl(db, "6500", "Support", "Cost of Revenue", "", 20, "je-2")

    trace = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="cogs")

    assert [(row["number"], row["amount"]) for row in trace["accounts"]] == [("6400", 80), ("6500", 20)]
    assert trace["account_total"] == 100
    assert trace["entries"] is None
    assert "Open an account" in trace["note"]


def test_a_forecast_month_is_the_pipeline_and_has_no_journal(db: Session):
    _gl(db, "4000", "Subscription Revenue", "Revenue", "", -999, "je-1", period="2026-07")
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Open Co", "New Business", "80", "Proposal", "0.5")

    bookings = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="opportunities")
    revenue = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="sub_rev")
    cost = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="cogs")

    assert bookings["accounts"] is None
    assert bookings["bookings"]["total"] == 40
    assert bookings["bookings"]["deals"][0]["probability"] == 50
    assert "no journal entries" in bookings["note"]
    assert revenue["accounts"] is None
    assert revenue["bookings"]["total"] == 40
    assert "no ledger" in revenue["note"]
    assert cost["bookings"] is None
    assert "no ledger" in cost["note"]


def test_a_waterfall_line_is_only_that_movement(db: Session):
    _deal(db, "actual_opportunities", "period", "2026-06", "Won Co", "New Business", "40", "Closed Won")
    _deal(db, "actual_opportunities", "period", "2026-06", "Lost Co", "New Business", "15", "Closed Lost")
    _deal(db, "actual_opportunities", "period", "2026-06", "Grow Co", "Expansion", "10", "Closed Won")
    _deal(db, "actual_opportunities", "period", "2026-06", "Left Co", "Churn", "8", "Churn")
    _deal(db, "actual_opportunities", "period", "2026-05", "Old Co", "New Business", "99", "Closed Won")

    new_business = build_source_trace(
        db, ORG, period="2026-06", close="2026-06", grain="opportunities", deal_type="New Business"
    )
    churn = build_source_trace(
        db, ORG, period="2026-06", close="2026-06", grain="opportunities", deal_type="Churn"
    )

    assert new_business["accounts"] is None
    assert new_business["bookings"]["total"] == 40
    assert [row["customer"] for row in new_business["bookings"]["deals"]] == ["Won Co"]
    assert churn["bookings"]["total"] == -8
    assert "reduction in ARR" in churn["note"]


def test_a_closed_line_opens_to_the_customers_whose_contracts_changed(db: Session):
    """The customer table is the line. The CRM is the check beside it, and never adds a row."""
    db.execute(text(
        "create table actual_customer_arr_history (organization_id text, version text, period text, "
        "customer_id text, customer_name text, movement_type text, waterfall_line text, movement_arr text, "
        "opportunity_id text, note text)"
    ))
    for customer, kind, line, amount, note in (
        ("Shrink Co", "Contraction", "contraction", "-236", "Matches the CRM"),
        ("New Co", "New Business", "new_logo", "40", "The CRM says Reactivation"),
    ):
        db.execute(
            text("insert into actual_customer_arr_history values (:org, 'Actual', '2026-07', :c, :c, :k, :l, :a, '', :n)"),
            {"org": str(ORG), "c": customer, "k": kind, "l": line, "a": amount, "n": note},
        )
    _deal(db, "actual_opportunities", "period", "2026-07", "Only In CRM", "Contraction", "50", "Open")
    _deal(db, "actual_opportunities", "period", "2026-07", "Lost Co", "New Business", "70", "Closed Lost")

    def opened(kind):
        return build_source_trace(db, ORG, period="2026-07", close="2026-07", grain="opportunities", deal_type=kind)

    shrink = opened("Contraction")
    assert [(row["customer"], row["amount"], row["stage"]) for row in shrink["bookings"]["deals"]] == [
        ("Shrink Co", -236, "Matches the CRM")
    ]
    assert shrink["bookings"]["stage_label"] == "CRM check"
    assert "Only In CRM $50" in shrink["note"]
    new = opened("New Business")
    assert new["bookings"]["total"] == 40
    assert new["bookings"]["deals"][0]["stage"] == "The CRM says Reactivation"
    assert "Lost Co" not in new["note"]
    assert opened("Reactivation")["bookings"]["total"] is None
    assert "No customer had a reactivation" in opened("Reactivation")["note"]


def test_an_open_month_adds_the_estimate_so_the_list_foots_to_the_waterfall(db: Session):
    db.execute(text(
        "create table forecast_mrr_waterfall (organization_id text, version text, period text, "
        "new_business_arr text, churn_arr text)"
    ))
    db.execute(
        text("insert into forecast_mrr_waterfall values (:org, 'Forecast', '2026-07', '40', '480')"), {"org": str(ORG)}
    )
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Leave Co", "Churn", "480", "Renewal", "0.5")
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Open Co", "New Business", "80", "Proposal", "0.5")
    # The line an export carries is not a deal, so loading the export does not count it twice.
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "EST-2026-07-CHURN", "Churn", "240", "Estimate")

    churn = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="opportunities", deal_type="Churn")
    won = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="opportunities", deal_type="New Business")

    assert [(row["customer"], row["amount"]) for row in churn["bookings"]["deals"]] == [
        ("Leave Co", -240),
        ("Estimated, no opportunity yet", -240),
    ]
    assert churn["bookings"]["total"] == -480
    assert churn["bookings"]["deal_count"] == 1
    assert "$240" in churn["note"]
    assert [row["customer"] for row in won["bookings"]["deals"]] == ["Open Co"]


def test_an_estimate_line_is_never_read_as_a_deal():
    from app.services.forecast_waterfall_movements import _opportunity_moves
    from app.services.reporting.pipeline_deals import pipeline_from_rows

    rows = [
        {"forecast_period": "2026-10", "opportunity_id": "A", "opportunity_type": "New Business", "amount_arr": 100, "probability": 0.5, "weighted_arr": 50},
        {"forecast_period": "2026-10", "opportunity_id": "EST-2026-10-NB", "opportunity_type": "New Business", "amount_arr": 30, "probability": 1, "weighted_arr": 30},
    ]
    bucket = pipeline_from_rows([], rows, as_of="2026-09")["2026-10"]["New Business"]
    assert (bucket["count"], bucket["weighted"], bucket["expected"]) == (1, 50, 0.5)
    assert _opportunity_moves(rows)["2026-10"]["New Business"] == 50


def test_the_loaded_weighted_amount_is_used_as_loaded():
    from app.services.reporting.pipeline_deals import pipeline_from_rows

    row = {"forecast_period": "2026-10", "opportunity_id": "A", "opportunity_type": "Churn", "amount_arr": 100, "probability": 0.5, "weighted_arr": 48}
    assert pipeline_from_rows([], [row], as_of="2026-09")["2026-10"]["Churn"]["weighted"] == 48
    assert pipeline_from_rows([], [{**row, "weighted_arr": None}], as_of="2026-09")["2026-10"]["Churn"]["weighted"] == 50


def test_forecast_new_business_stays_the_pipeline_until_movements_are_loaded(db: Session):
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Open Co", "New Business", "80", "Proposal", "0.5")

    trace = build_source_trace(
        db, ORG, period="2026-07", close="2026-06", grain="opportunities", deal_type="New Business"
    )

    assert trace["bookings"]["total"] == 40
    assert trace["bookings"]["deals"][0]["customer"] == "Open Co"


def test_a_forecast_waterfall_line_is_the_open_pipeline_for_that_movement(db: Session):
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Open Co", "Churn", "80", "Renewal", "0.5")
    _deal(db, "forecast_opportunities", "forecast_period", "2026-07", "Other Co", "Expansion", "20", "Proposal", "1")

    trace = build_source_trace(
        db, ORG, period="2026-07", close="2026-06", grain="opportunities", deal_type="Churn"
    )

    assert trace["accounts"] is None
    assert trace["bookings"]["total"] == -40
    assert trace["bookings"]["deals"][0]["customer"] == "Open Co"
    assert "no journal entries" in trace["note"]


def test_the_rest_of_a_movement_stays_available_past_the_first_page(db: Session):
    for index in range(3):
        _deal(db, "actual_opportunities", "period", "2026-06", f"Co {index}", "Expansion", str(10 + index), "Closed Won")

    trace = build_source_trace(
        db, ORG, period="2026-06", close="2026-06", grain="opportunities", deal_type="Expansion", deal_offset=2
    )

    assert trace["bookings"]["deal_count"] == 3
    assert trace["bookings"]["total"] == 33
    assert len(trace["bookings"]["deals"]) == 1


def test_actual_bookings_keep_lost_deals_out_of_the_total(db: Session):
    _deal(db, "actual_opportunities", "period", "2026-06", "Won Co", "Expansion", "25", "Closed Won")
    _deal(db, "actual_opportunities", "period", "2026-06", "Lost Co", "New Business", "70", "Closed Lost")

    trace = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="opportunities")

    assert trace["bookings"]["total"] == 25
    assert trace["bookings"]["lost_total"] == 70
    assert "Recognized revenue is the ledger" in trace["note"]


def _sheet(
    db: Session,
    number: str,
    name: str,
    expense_type: str,
    amount: float,
    record: str,
    *,
    period: str = "2026-06",
    source: str = "Journal Entry",
    statement: str = "Balance Sheet",
) -> None:
    db.execute(
        text(
            "insert into gl_actuals values (:org, 'Actual', :period, :number, :name, :statement, '', '', "
            ":expense, '', :expense, '', :record, '', :amount, :source)"
        ),
        {
            "org": str(ORG),
            "period": period,
            "number": number,
            "name": name,
            "statement": statement,
            "expense": expense_type,
            "record": record,
            "amount": amount,
            "source": source,
        },
    )


def test_depreciation_and_interest_open_to_their_journal_entries(db: Session):
    _gl(db, "6500", "Depreciation", "Depreciation and Amortization", "", 15, "je-da")
    _gl(db, "6600", "Interest", "Interest Expense", "", 40, "je-int")
    _gl(db, "6400", "Cloud Hosting", "Cost of Revenue", "", 9, "je-cogs")

    depreciation = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="da")
    interest = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="interest")
    later = build_source_trace(db, ORG, period="2026-07", close="2026-06", grain="interest")

    assert depreciation["account_total"] == 15
    assert depreciation["entries"][0]["id"] == "je-da"
    assert interest["account_total"] == 40
    assert interest["entries"][0]["id"] == "je-int"
    assert later["accounts"] is None
    assert "no ledger" in later["note"]


def test_a_balance_sheet_line_is_the_balance_through_the_month(db: Session):
    _sheet(db, "1000", "Cash", "cash", 100, "je-may", period="2026-05")
    _sheet(db, "1000", "Cash", "cash", 40, "je-jun")
    _sheet(db, "1000", "Cash", "cash", 999, "je-jul", period="2026-07")
    _sheet(db, "2000", "Accounts Payable", "accounts payable", -80, "je-ap")
    _sheet(db, "1500", "Equipment", "fixed assets", 100, "je-ppe")
    _sheet(db, "1510", "Accumulated Depreciation", "accumulated depreciation", -30, "je-accum")

    cash = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="cash")
    payable = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="ap")
    equipment = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="ppe")
    account = build_source_trace(
        db, ORG, period="2026-06", close="2026-06", grain="cash", account_number="1000"
    )

    assert cash["account_total"] == 140
    assert [row["id"] for row in cash["entries"]] == ["je-may", "je-jun"]
    assert payable["account_total"] == 80
    assert equipment["account_total"] == 70
    assert {row["number"] for row in equipment["accounts"]} == {"1500", "1510"}
    assert account["account_total"] == 140
    assert [row["id"] for row in account["entries"]] == ["je-may", "je-jun"]


def test_equity_journals_keep_net_income_from_the_income_statement(db: Session):
    _sheet(db, "3000", "Common Stock", "equity", -500, "je-stock")
    _sheet(
        db,
        "3200",
        "Retained Earnings",
        "equity",
        -40,
        "je-open",
        period="2026-01",
        source="Opening Balance",
    )
    _sheet(db, "3200", "Retained Earnings", "equity", -20, "je-close")
    _gl(db, "4000", "Subscription", "Revenue", "", -100, "je-rev")

    equity = build_source_trace(db, ORG, period="2026-06", close="2026-06", grain="equity")

    by_name = {row["name"]: row for row in equity["accounts"]}
    assert by_name["Common Stock"]["amount"] == 500
    assert by_name["Retained Earnings"]["amount"] == 40
    assert by_name["Net income, from the income statement"]["amount"] == 100
    assert by_name["Net income, from the income statement"]["ledger"] is False
    assert equity["account_total"] == 640
    assert "je-close" not in {row["id"] for row in (equity["entries"] or [])}
    assert "income statement" in equity["note"]


def test_a_forecast_account_opens_to_that_department_forecast_ledger(db: Session):
    db.execute(
        text(
            "insert into gl_actuals values (:org, 'Forecast', '2026-10', '6100', 'Software Tools', '', "
            "'Operating Expense', '', '', 'Engineering', '', '', 'fc-eng', '', 4488.35, '')"
        ),
        {"org": str(ORG)},
    )
    db.execute(
        text(
            "insert into gl_actuals values (:org, 'Forecast', '2026-10', '6100', 'Software Tools', '', "
            "'Operating Expense', '', '', 'Product', '', '', 'fc-prd', '', 793.76, '')"
        ),
        {"org": str(ORG)},
    )

    product = build_source_trace(
        db,
        ORG,
        period="2026-10",
        close="2026-09",
        grain="account",
        account_name="Software Tools",
        department="Product",
    )

    assert product["forecast"] is True
    assert product["account_total"] == 793.76
    assert product["entries"] is None
    assert [row["amount"] for row in product["accounts"]] == [793.76]
    assert "no journal entries" in product["note"]
