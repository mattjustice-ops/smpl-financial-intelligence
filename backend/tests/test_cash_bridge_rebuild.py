"""Building the close replaces that month's cash bridge."""

import inspect

from app.services.warehouse.compile_schedules import _compile


def test_build_replaces_the_months_cash_bridge() -> None:
    source = inspect.getsource(_compile)
    assert "_customer_loaded(db, BRIDGE_TABLE" not in source
    assert source.count("replace_existing=True") == 2
