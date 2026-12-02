"""Installed production capability bundles."""

import os
from pathlib import Path

from manyselves.kernel.definitions import CapabilityCatalog

CAPABILITY_ROOT = Path(__file__).resolve().parent


def load_builtin_capability_catalog() -> CapabilityCatalog:
    """Discover the capability bundles shipped by the application."""

    return CapabilityCatalog.discover([CAPABILITY_ROOT])


def load_installed_capability_catalog() -> CapabilityCatalog:
    """Include the operator-selected external capability, when configured."""
    catalog = load_builtin_capability_catalog()
    external = os.environ.get("MANYSELVES_CAPABILITY_DIR")
    if external:
        catalog.load(Path(external).resolve() / "capability.yaml")
    return catalog


__all__ = ["CAPABILITY_ROOT", "load_builtin_capability_catalog", "load_installed_capability_catalog"]
