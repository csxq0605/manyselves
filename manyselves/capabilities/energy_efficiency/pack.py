"""Energy efficiency as a pack.

energy-diagnosis is written in Python (``flows/diagnosis.py``); the other
entrypoints (energy-candidates, energy-report, energy-diagnosis-report) are
still the YAML of ``legacy.yaml``, with their own start and rerun hooks.  In
this phase of the migration the model sees what it saw: the tasks, the
agent, the contracts it reads and submits and its Tools are the YAML ones.
"""

from manyselves.packkit import LegacyYaml, Pack

from .adapters import runtime as legacy_runtime
from .adapters.runtime import FROZEN
from .flows.diagnosis import energy_diagnosis
from .roles import DIAGNOSIS
from .start import start
from .steps.diagnosis import tools

_DESCRIPTION = (
    "Find energy-loss items in meter data by program lenses (loss = actual − reference), let the analyst look "
    "where the lenses cannot see and judge causes, screen the items by the preference rules; a person or the "
    "person's rules choose what the report keeps"
)

PACK = Pack(
    id="energy-efficiency",
    version="0.1.0",
    description=_DESCRIPTION,
    entrypoints=[energy_diagnosis],
    outputs=[DIAGNOSIS],
    start=start,
    frozen_inputs=FROZEN,
    legacy=LegacyYaml(
        capability_file="legacy.yaml",
        tool_implementations=tools,
        start_input=legacy_runtime.start_input,
        rerun_input=legacy_runtime.rerun_input,
        entrypoints=("energy-candidates", "energy-report", "energy-diagnosis-report"),
        frozen_inputs=FROZEN,
    ),
)
