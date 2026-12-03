"""Installed production capability bundles."""

import os
from pathlib import Path

from manyselves.kernel.definitions import CapabilityCatalog

CAPABILITY_ROOT = Path(__file__).resolve().parent


def load_builtin_capability_catalog() -> CapabilityCatalog:
    """Discover the capability bundles shipped by the application.

    A bundle is either written as YAML (``capability.yaml``) or as a pack
    (``pack.py`` with ``PACK = Pack(...)``, compiled by packkit).
    """

    catalog = CapabilityCatalog.discover([CAPABILITY_ROOT])
    add_packs(catalog, CAPABILITY_ROOT, __name__)
    return catalog


def add_packs(catalog: CapabilityCatalog, root: Path, package: str) -> None:
    """Compile and add every ``<root>/*/pack.py`` (module ``<package>.<dir>.pack``)."""

    from importlib import import_module

    from manyselves.kernel.definitions.catalog import CapabilityCatalogError

    for pack_file in sorted(Path(root).glob("*/pack.py")):
        if (pack_file.parent / "capability.yaml").exists():
            raise CapabilityCatalogError(
                f"{pack_file.parent.name} has both pack.py and capability.yaml; "
                "rename the YAML entry to legacy.yaml and name it in Pack.legacy"
            )
        module = import_module(f"{package}.{pack_file.parent.name}.pack")
        definition, registry = module.PACK.load()
        catalog.add(definition, registry, source=pack_file)


def load_installed_capability_catalog() -> CapabilityCatalog:
    """Include the operator-selected external capability, when configured."""
    catalog = load_builtin_capability_catalog()
    external = os.environ.get("MANYSELVES_CAPABILITY_DIR")
    if external:
        catalog.load(Path(external).resolve() / "capability.yaml")
    return catalog


__all__ = ["CAPABILITY_ROOT", "add_packs", "load_builtin_capability_catalog", "load_installed_capability_catalog"]
