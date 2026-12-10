"""Import writes the load. Table Update is the build."""

from __future__ import annotations

import inspect

from app.services.workspace import ingest_service


def test_import_does_not_build_the_statements() -> None:
    source = inspect.getsource(ingest_service)
    assert "compile_close_month" not in source
    assert "_compile_loaded_month" not in source
