"""Discover installed durable packs outside the kernel."""

import os
import sys
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from manyselves.kernel.definitions import CapabilityCatalog, CapabilityCatalogError

CAPABILITY_ROOT = Path(__file__).resolve().parent


def load_builtin_capability_catalog() -> CapabilityCatalog:
    catalog = CapabilityCatalog()
    for source in sorted(CAPABILITY_ROOT.glob("*/pack.py")):
        module = import_module(f"{__name__}.{source.parent.name}.pack")
        definition, registry = module.PACK.load()
        catalog.add(definition, registry, source)
    return catalog


def _add_external(catalog: CapabilityCatalog, source: Path) -> None:
    # Treat pack.py as a package so sibling modules work without changing sys.path.
    name = "_manyselves_external_" + os.fsencode(source).hex()
    if name not in sys.modules:
        spec = spec_from_file_location(name, source, submodule_search_locations=[str(source.parent)])
        if spec is None or spec.loader is None:
            raise CapabilityCatalogError(f"cannot load capability: {source}")
        module = module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    definition, registry = sys.modules[name].PACK.load()
    definition = definition.model_copy(update={"runtime": f"{name}:PACK"})
    catalog.add(definition, registry, source)


def load_installed_capability_catalog() -> CapabilityCatalog:
    catalog = load_builtin_capability_catalog()
    external = os.environ.get("MANYSELVES_CAPABILITY_DIR")
    if external:
        source = Path(external).resolve() / "pack.py"
        if not source.is_file():
            raise CapabilityCatalogError(f"missing external capability: {source}")
        _add_external(catalog, source)
    return catalog
