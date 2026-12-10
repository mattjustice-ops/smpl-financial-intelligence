"""July's named cash lines foot when a register does not match the ledger."""

from decimal import Decimal

from app.services.warehouse.compile_schedules import (
    prepaid_cash_outside_amortization,
    reconciled_outflow,
    unexplained_cash,
)


def test_register_is_used_when_it_matches_the_ledger() -> None:
    assert reconciled_outflow(Decimal("100.00"), Decimal("100.40")) == Decimal("100.00")


def test_ledger_is_used_when_the_register_does_not_match() -> None:
    assert reconciled_outflow(Decimal("3410506.41"), Decimal("3335106.16")) == Decimal("3335106.16")
    assert reconciled_outflow(None, Decimal("10")) == Decimal("10")


def test_july_named_lines_foot_to_ending_cash() -> None:
    payroll = reconciled_outflow(Decimal("3410506.41"), Decimal("3335106.16"))
    commission = reconciled_outflow(Decimal("288872.31"), Decimal("352642.58"))
    prepaid = prepaid_cash_outside_amortization(Decimal("154845.26"), Decimal("137595.26"))
    financing = Decimal("-17050.21")
    gap = unexplained_cash(
        Decimal("30000000.00"),
        Decimal("33207230.65"),
        Decimal("10710984.87"),
        payroll,
        commission,
        Decimal("3539821.73"),
        Decimal("85883.54"),
        Decimal("40000.00"),
        Decimal("150500.00"),
        financing,
    )
    # The prepaid remainder is cash in, so it reduces the outflow.
    gap = (gap - prepaid).quantize(Decimal("0.01"))
    assert prepaid == Decimal("17250.00")
    assert gap == Decimal("0.00")
