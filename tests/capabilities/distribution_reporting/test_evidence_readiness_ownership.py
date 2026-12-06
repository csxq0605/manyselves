"""Physical ownership characterization for Reporting evidence readiness policy."""

from __future__ import annotations

from importlib.util import find_spec


def test_old_core_readiness_module_is_absent() -> None:
    assert find_spec("manyselves.core.reporting") is None
