"""Pure definition entrypoint for the distribution-reporting Capability.

The capability is a pack (``pack.py``); full-report and what it calls are
still the YAML of ``legacy.yaml``, which full-report's own binding loads.
The package does not import its pack, so editing a flow does not change
the code digest of every program step.
"""

from pathlib import Path

from manyselves.kernel.definitions import (
    CapabilityDefinition,
    DefinitionRegistry,
    load_capability,
)

CAPABILITY_ROOT = Path(__file__).resolve().parent
# The YAML the pack still uses (``pack.py``, ``LegacyYaml``): full-report.
CAPABILITY_FILE = CAPABILITY_ROOT / "legacy.yaml"


def load_distribution_reporting_capability(
) -> tuple[CapabilityDefinition, DefinitionRegistry]:
    """Load the YAML part of the definition graph (full-report); the whole capability is ``pack.PACK.load()``."""

    return load_capability(CAPABILITY_FILE)


__all__ = [
    "CAPABILITY_FILE",
    "CAPABILITY_ROOT",
    "load_distribution_reporting_capability",
]
