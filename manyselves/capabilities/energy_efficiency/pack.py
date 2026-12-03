"""Energy efficiency as a pack.

energy-candidates, energy-diagnosis and energy-diagnosis-report are written
in Python (``flows/``); energy-report and the item workflows of
energy-candidates not yet moved (the looks, the residual rounds, the
judging and what to look at first) are still the YAML of ``legacy.yaml``,
energy-report with its own start and rerun hooks.  In this phase of the
migration the model sees what it saw: the tasks, the agents, the
contracts they read and submit and their Tools are the YAML ones.
"""

from manyselves.packkit import LegacyYaml, Pack

from .adapters import runtime as legacy_runtime
from .adapters.runtime import FROZEN
from .flows.candidates import energy_candidates
from .flows.diagnosis import energy_diagnosis
from .flows.diagnosis_report import energy_diagnosis_report
from .roles import CANDIDATE_REGISTER, DIAGNOSIS, DIAGNOSIS_REPORT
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
    entrypoints=[energy_candidates, energy_diagnosis, energy_diagnosis_report],
    outputs=[CANDIDATE_REGISTER, DIAGNOSIS, DIAGNOSIS_REPORT],
    start=start,
    frozen_inputs=FROZEN,
    legacy=LegacyYaml(
        capability_file="legacy.yaml",
        tool_implementations=tools,
        start_input=legacy_runtime.start_input,
        rerun_input=legacy_runtime.rerun_input,
        entrypoints=("energy-report",),
        frozen_inputs=FROZEN,
    ),
)
