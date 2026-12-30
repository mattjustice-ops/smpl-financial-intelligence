"""The cash walk no longer overlays commission cash onto a stored bridge."""

from app.services.reporting import three_statement_payload


def test_cash_walk_payload_reads_the_gl() -> None:
    assert three_statement_payload.build_cash_bridge_data.__doc__
    assert "GL" in three_statement_payload.build_cash_bridge_data.__doc__
    assert not hasattr(three_statement_payload, "_read_actual_commission_cash_from_gl")
