"""Pure definition entrypoint for the distribution-reporting Capability.

The capability is a pack (``pack.py``); full-report and its judgment
ledger are still the YAML of ``legacy.yaml``, and its front half
(preparation, evidence readiness, photo reading) is written in the pack.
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
# The YAML the pack still uses (``pack.py``, ``LegacyYaml``): full-report and its ledger.
CAPABILITY_FILE = CAPABILITY_ROOT / "legacy.yaml"


def load_distribution_reporting_capability(
) -> tuple[CapabilityDefinition, DefinitionRegistry]:
    """Load the YAML part of the definition graph (full-report and its ledger).

    It no longer compiles full-report alone, whose front half is in the
    pack; the whole capability is ``pack.PACK.load()``.
    """

    return load_capability(CAPABILITY_FILE)


__all__ = [
    "CAPABILITY_FILE",
    "CAPABILITY_ROOT",
    "load_distribution_reporting_capability",
]
